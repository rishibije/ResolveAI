from collections.abc import Generator
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token
from app.db.session import get_db
from app.main import create_app
from app.models.audit_log import AuditLog
from app.models.department import Department
from app.models.expense import Expense
from app.models.expense_claim import ExpenseClaim
from app.models.exception import Exception as ExceptionModel
from app.models.policy import Policy
from app.models.policy_rule import PolicyRule
from app.models.policy_version import PolicyVersion
from app.models.user import User, UserRole
from app.models.verification_run import VerificationRun
from app.services.compliance_engine import (
    DEMO_POLICY_DOCUMENT_PATH,
    DEMO_POLICY_NAME,
    ExpenseFacts,
    RuleOutcome,
    aggregate_outcome,
    evaluate_expenses,
    parse_policy_rules,
)

_API = "/api/v1/expense-claims"
_TRANSACTION_DATE = date(2026, 3, 1)


def _conditions() -> dict[str, dict[str, object]]:
    return {
        "MEAL-001": {
            "kind": "AMOUNT_CAP",
            "limit": "50.00",
            "currency": "USD",
            "basis": "GROSS",
            "unit": "ONE_PERSON_MEAL",
        },
        "HOTEL-001": {
            "kind": "AMOUNT_CAP",
            "limit": "250.00",
            "currency": "USD",
            "basis": "NET_OF_TAX",
            "unit": "ONE_ROOM_NIGHT",
        },
        "TRANSIT-001": {
            "kind": "TRANSPORT_MODE",
            "eligible_categories": [
                "PUBLIC_TRANSIT",
                "STANDARD_TAXI",
                "STANDARD_RIDESHARE",
            ],
            "prohibited_categories": ["PREMIUM_VEHICLE", "COMMUTING"],
            "review_categories": [
                "LOCAL_TRANSPORTATION",
                "TRANSPORTATION",
                "TAXI",
                "RIDESHARE",
                "TRAVEL",
            ],
        },
        "RECEIPT-001": {
            "kind": "RECEIPT_ATTACHMENT",
            "required": True,
        },
        "DEADLINE-001": {
            "kind": "SUBMISSION_DEADLINE",
            "max_calendar_days": 30,
        },
        "PROHIBITED-001": {
            "kind": "CATEGORY_PROHIBITION",
            "prohibited_categories": [
                "PERSONAL_PURCHASE",
                "PERSONAL_PURCHASES",
                "COMMUTING",
                "ORDINARY_COMMUTING",
                "ALCOHOL",
                "TRAFFIC_FINE",
                "LEGAL_FINE",
                "GIFT",
                "GIFTS",
                "PERSONAL_ENTERTAINMENT",
            ],
            "recognized_categories": [
                "MEAL",
                "MEALS",
                "HOTEL",
                "ACCOMMODATION",
                "PREMIUM_ROOM_UPGRADE",
                "PREMIUM_HOTEL_UPGRADE",
                "PUBLIC_TRANSIT",
                "STANDARD_TAXI",
                "STANDARD_RIDESHARE",
                "PREMIUM_VEHICLE",
                "COMMUTING",
                "ORDINARY_COMMUTING",
                "LOCAL_TRANSPORTATION",
                "TRANSPORTATION",
                "TAXI",
                "RIDESHARE",
                "TRAVEL",
                "PERSONAL_PURCHASE",
                "PERSONAL_PURCHASES",
                "ALCOHOL",
                "TRAFFIC_FINE",
                "LEGAL_FINE",
                "GIFT",
                "GIFTS",
                "PERSONAL_ENTERTAINMENT",
            ],
        },
    }


def _seed_demo_policy(db: Session) -> PolicyVersion:
    policy = Policy(
        policy_name=DEMO_POLICY_NAME,
        description="Fictional, unapproved demonstration policy.",
        is_active=False,
    )
    db.add(policy)
    db.flush()
    version = PolicyVersion(
        policy_id=policy.id,
        version_number=1,
        document_path=DEMO_POLICY_DOCUMENT_PATH,
        effective_from=date(2026, 1, 1),
        effective_to=None,
        status="DRAFT",
    )
    db.add(version)
    db.flush()

    descriptions = {
        "MEAL-001": "Meals up to USD 50 per person per meal, including taxes and tip.",
        "HOTEL-001": "Standard hotel up to USD 250 per room per night before taxes.",
        "TRANSIT-001": "Standard public transit or taxi/rideshare at actual fare.",
        "RECEIPT-001": "An itemized receipt is required for every claimed expense.",
        "DEADLINE-001": "Submit within 30 calendar days of each transaction date.",
        "PROHIBITED-001": "Personal purchases, commuting, alcohol, fines, gifts, and entertainment are prohibited.",
    }
    categories = {
        "MEAL-001": "MEALS",
        "HOTEL-001": "ACCOMMODATION",
        "TRANSIT-001": None,
        "RECEIPT-001": None,
        "DEADLINE-001": None,
        "PROHIBITED-001": None,
    }
    severities = {
        "MEAL-001": "ERROR",
        "HOTEL-001": "ERROR",
        "TRANSIT-001": "ERROR",
        "RECEIPT-001": "WARNING",
        "DEADLINE-001": "ERROR",
        "PROHIBITED-001": "ERROR",
    }
    db.add_all(
        [
            PolicyRule(
                policy_version_id=version.id,
                rule_code=code,
                category=categories[code],
                condition_json=condition,
                severity=severities[code],
                description=descriptions[code],
            )
            for code, condition in _conditions().items()
        ]
    )
    db.flush()
    return version


def _create_employee(db: Session, suffix: str = "ONE") -> User:
    department = Department(
        name=f"Verification Test {suffix}",
        code=f"VERIFY-{suffix}-{uuid.uuid4().hex[:8].upper()}",
    )
    db.add(department)
    db.flush()
    employee = User(
        employee_code=f"VERIFY-{suffix}-{uuid.uuid4().hex[:8].upper()}",
        full_name="Verification Test Employee",
        email=f"verify-{suffix.lower()}-{uuid.uuid4().hex}@example.test",
        department_id=department.id,
        role=UserRole.EMPLOYEE.value,
        is_active=True,
    )
    db.add(employee)
    db.flush()
    return employee


def _create_claim(
    db: Session,
    employee: User,
    *,
    category: str = "MEALS",
    amount: Decimal = Decimal("25.00"),
    currency: str = "USD",
    tax_amount: Decimal = Decimal("0.00"),
    transaction_date: date = _TRANSACTION_DATE,
    submission_delay_days: int | None = 14,
    receipt_present: bool = True,
) -> tuple[ExpenseClaim, Expense]:
    submitted_at = (
        datetime.combine(
            transaction_date + timedelta(days=submission_delay_days),
            datetime.min.time(),
            tzinfo=timezone.utc,
        )
        if submission_delay_days is not None
        else None
    )
    claim = ExpenseClaim(
        claim_number=f"CLM-{uuid.uuid4()}",
        employee_id=employee.id,
        funding_type="PERSONAL",
        status="SUBMITTED" if submitted_at is not None else "DRAFT",
        currency=currency,
        submitted_at=submitted_at,
    )
    db.add(claim)
    db.flush()
    expense = Expense(
        claim_id=claim.id,
        category=category,
        vendor_name="Demo Vendor",
        amount=amount,
        currency=currency,
        transaction_date=transaction_date,
        description="Disposable verification test expense",
        tax_amount=tax_amount,
    )
    db.add(expense)
    db.flush()
    if receipt_present:
        from app.models.receipt import Receipt

        db.add(
            Receipt(
                expense_id=expense.id,
                file_name="demo-receipt.pdf",
                file_path="private/test-only/demo-receipt.pdf",
                mime_type="application/pdf",
                file_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                ocr_status="NEEDS_REVIEW",
            )
        )
        db.flush()
    return claim, expense


@pytest.fixture
def demo_employee(pg_session: Session) -> User:
    return _create_employee(pg_session)


@pytest.fixture
def api_client(
    pg_session: Session,
    demo_employee: User,
) -> Generator[TestClient, None, None]:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: pg_session
    token = create_access_token(demo_employee.id, get_settings())
    try:
        with TestClient(
            app,
            raise_server_exceptions=False,
            headers={"Authorization": f"Bearer {token}"},
        ) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        (Decimal("49.99"), "PASS"),
        (Decimal("50.00"), "PASS"),
        (Decimal("50.01"), "FAIL"),
    ],
)
def test_meal_limit_is_inclusive_and_uses_decimal(
    pg_session: Session,
    api_client: TestClient,
    demo_employee: User,
    amount: Decimal,
    expected: str,
) -> None:
    _seed_demo_policy(pg_session)
    claim, expense = _create_claim(pg_session, demo_employee, amount=amount)

    response = api_client.post(f"{_API}/{claim.id}/verify", json={})

    assert response.status_code == 201
    body = response.json()
    assert body["overall_outcome"] == expected
    meal_rule = next(
        item for item in body["rule_results"] if item["rule_id"] == "MEAL-001"
    )
    assert meal_rule["outcome"] == expected
    assert meal_rule["expense_id"] == str(expense.id)
    assert meal_rule["section_id"] == "MEAL-001"
    assert meal_rule["page"] == 1
    assert body["policy_version"] == "DEMO-1.0"
    assert body["source_document"] == "resolveai_fictional_expense_policy.md"
    assert body["is_demo_policy"] is True
    assert "fictional, unapproved" in body["demonstration_notice"]
    assert "does not record those unit counts" in body["demonstration_notice"]


@pytest.mark.parametrize(
    ("pre_tax", "expected"),
    [
        (Decimal("249.99"), "PASS"),
        (Decimal("250.00"), "PASS"),
        (Decimal("250.01"), "FAIL"),
    ],
)
def test_hotel_limit_uses_pre_tax_amount(
    pg_session: Session,
    api_client: TestClient,
    demo_employee: User,
    pre_tax: Decimal,
    expected: str,
) -> None:
    _seed_demo_policy(pg_session)
    claim, _ = _create_claim(
        pg_session,
        demo_employee,
        category="ACCOMMODATION",
        amount=pre_tax + Decimal("20.00"),
        tax_amount=Decimal("20.00"),
    )

    response = api_client.post(f"{_API}/{claim.id}/verify", json={})

    assert response.status_code == 201
    body = response.json()
    assert body["overall_outcome"] == expected
    hotel_rule = next(
        item for item in body["rule_results"] if item["rule_id"] == "HOTEL-001"
    )
    assert hotel_rule["outcome"] == expected
    assert hotel_rule["section_id"] == "HOTEL-001"
    assert hotel_rule["page"] == 2


@pytest.mark.parametrize(
    ("category", "expected"),
    [
        ("PUBLIC_TRANSIT", "PASS"),
        ("STANDARD_TAXI", "PASS"),
        ("TAXI", "NEEDS_REVIEW"),
        ("PREMIUM_VEHICLE", "FAIL"),
    ],
)
def test_transportation_modes_are_allowed_prohibited_or_reviewed(
    pg_session: Session,
    api_client: TestClient,
    demo_employee: User,
    category: str,
    expected: str,
) -> None:
    _seed_demo_policy(pg_session)
    claim, _ = _create_claim(
        pg_session,
        demo_employee,
        category=category,
        amount=Decimal("18.00"),
    )

    response = api_client.post(f"{_API}/{claim.id}/verify", json={})

    assert response.status_code == 201
    body = response.json()
    assert body["overall_outcome"] == expected
    transit_rule = next(
        item for item in body["rule_results"] if item["rule_id"] == "TRANSIT-001"
    )
    assert transit_rule["outcome"] == expected
    assert transit_rule["section_id"] == "TRANSIT-001"
    assert transit_rule["page"] == 3


@pytest.mark.parametrize(
    ("receipt_present", "expected"),
    [(True, "PASS"), (False, "NEEDS_REVIEW")],
)
def test_receipt_presence_and_missing_receipt(
    pg_session: Session,
    api_client: TestClient,
    demo_employee: User,
    receipt_present: bool,
    expected: str,
) -> None:
    _seed_demo_policy(pg_session)
    claim, _ = _create_claim(
        pg_session,
        demo_employee,
        receipt_present=receipt_present,
    )

    response = api_client.post(f"{_API}/{claim.id}/verify", json={})

    assert response.status_code == 201
    result = next(
        item
        for item in response.json()["rule_results"]
        if item["rule_id"] == "RECEIPT-001"
    )
    assert result["outcome"] == expected
    assert result["section_id"] == "RECEIPT-001"
    assert result["page"] == 4
    if receipt_present:
        assert "does not validate itemization" in result["explanation"]


def test_prohibited_category_and_overdue_submission_fail(
    pg_session: Session,
    api_client: TestClient,
    demo_employee: User,
) -> None:
    _seed_demo_policy(pg_session)
    claim, _ = _create_claim(
        pg_session,
        demo_employee,
        category="ALCOHOL",
        submission_delay_days=31,
    )

    response = api_client.post(f"{_API}/{claim.id}/verify", json={})

    assert response.status_code == 201
    body = response.json()
    assert body["overall_outcome"] == "FAIL"
    results = {item["rule_id"]: item for item in body["rule_results"]}
    assert results["PROHIBITED-001"]["outcome"] == "FAIL"
    assert results["DEADLINE-001"]["outcome"] == "FAIL"
    assert results["DEADLINE-001"]["section_id"] == "DEADLINE-001"
    assert results["DEADLINE-001"]["page"] == 5


def test_ambiguous_entertainment_category_requires_review(
    pg_session: Session,
    api_client: TestClient,
    demo_employee: User,
) -> None:
    _seed_demo_policy(pg_session)
    claim, _ = _create_claim(
        pg_session,
        demo_employee,
        category="ENTERTAINMENT",
    )

    response = api_client.post(f"{_API}/{claim.id}/verify", json={})

    assert response.status_code == 201
    body = response.json()
    result = next(
        item
        for item in body["rule_results"]
        if item["rule_id"] == "PROHIBITED-001"
    )
    assert result["outcome"] == "NEEDS_REVIEW"
    assert body["overall_outcome"] == "NEEDS_REVIEW"


def test_draft_claim_without_submission_date_needs_review(
    pg_session: Session,
    api_client: TestClient,
    demo_employee: User,
) -> None:
    _seed_demo_policy(pg_session)
    claim, _ = _create_claim(
        pg_session,
        demo_employee,
        submission_delay_days=None,
    )

    response = api_client.post(f"{_API}/{claim.id}/verify", json={})

    assert response.status_code == 201
    body = response.json()
    assert body["overall_outcome"] == "NEEDS_REVIEW"
    deadline = next(
        item for item in body["rule_results"] if item["rule_id"] == "DEADLINE-001"
    )
    assert deadline["outcome"] == "NEEDS_REVIEW"


def test_unknown_category_and_missing_amount_need_review_without_float_math() -> None:
    rules = parse_policy_rules(
        [
            PolicyRule(
                rule_code=code,
                category=(
                    "MEALS"
                    if code == "MEAL-001"
                    else "ACCOMMODATION"
                    if code == "HOTEL-001"
                    else None
                ),
                condition_json=condition,
                severity=(
                    "WARNING"
                    if code == "RECEIPT-001"
                    else "ERROR"
                ),
                description=f"Demo rule {code}",
            )
            for code, condition in _conditions().items()
        ]
    )
    facts = ExpenseFacts(
        expense_id=uuid.uuid4(),
        category="MEALS",
        amount=None,
        currency="USD",
        transaction_date=_TRANSACTION_DATE,
        tax_amount=Decimal("0.00"),
        has_receipt=True,
    )
    results = evaluate_expenses(
        [facts],
        submitted_at=datetime(2026, 3, 15, tzinfo=timezone.utc),
        rules=rules,
        source_document="resolveai_fictional_expense_policy.md",
        policy_version="DEMO-1.0",
        effective_from=date(2026, 1, 1),
        effective_to=None,
    )

    by_code = {result.rule_id: result for result in results}
    assert by_code["MEAL-001"].outcome == RuleOutcome.NEEDS_REVIEW
    assert aggregate_outcome(results) == RuleOutcome.NEEDS_REVIEW


def test_missing_date_currency_and_hotel_tax_require_review() -> None:
    rules = parse_policy_rules(
        [
            PolicyRule(
                rule_code=code,
                category=(
                    "MEALS"
                    if code == "MEAL-001"
                    else "ACCOMMODATION"
                    if code == "HOTEL-001"
                    else None
                ),
                condition_json=condition,
                severity="WARNING" if code == "RECEIPT-001" else "ERROR",
                description=f"Demo rule {code}",
            )
            for code, condition in _conditions().items()
        ]
    )
    facts = [
        ExpenseFacts(
            expense_id=uuid.uuid4(),
            category="MEALS",
            amount=Decimal("20.00"),
            currency="EUR",
            transaction_date=None,
            tax_amount=Decimal("0.00"),
            has_receipt=False,
        ),
        ExpenseFacts(
            expense_id=uuid.uuid4(),
            category="ACCOMMODATION",
            amount=Decimal("250.00"),
            currency="USD",
            transaction_date=_TRANSACTION_DATE,
            tax_amount=None,
            has_receipt=True,
        ),
    ]

    results = evaluate_expenses(
        facts,
        submitted_at=datetime(2026, 3, 15, tzinfo=timezone.utc),
        rules=rules,
        source_document="resolveai_fictional_expense_policy.md",
        policy_version="DEMO-1.0",
        effective_from=date(2026, 1, 1),
        effective_to=None,
    )

    by_expense_and_rule = {
        (result.expense_id, result.rule_id): result.outcome for result in results
    }
    assert (
        by_expense_and_rule[(facts[0].expense_id, "MEAL-001")]
        == RuleOutcome.NEEDS_REVIEW
    )
    assert (
        by_expense_and_rule[(facts[0].expense_id, "DEADLINE-001")]
        == RuleOutcome.NEEDS_REVIEW
    )
    assert (
        by_expense_and_rule[(facts[1].expense_id, "HOTEL-001")]
        == RuleOutcome.NEEDS_REVIEW
    )


def test_premium_hotel_upgrade_fails_under_hotel_section(
    pg_session: Session,
    api_client: TestClient,
    demo_employee: User,
) -> None:
    _seed_demo_policy(pg_session)
    claim, _ = _create_claim(
        pg_session,
        demo_employee,
        category="PREMIUM_ROOM_UPGRADE",
    )

    response = api_client.post(f"{_API}/{claim.id}/verify", json={})

    assert response.status_code == 201
    body = response.json()
    hotel_rule = next(
        item for item in body["rule_results"] if item["rule_id"] == "HOTEL-001"
    )
    assert hotel_rule["outcome"] == "FAIL"
    assert hotel_rule["section_id"] == "HOTEL-001"
    assert body["overall_outcome"] == "FAIL"


def test_response_persists_exceptions_audit_and_multiple_rule_results(
    pg_session: Session,
    api_client: TestClient,
    demo_employee: User,
) -> None:
    _seed_demo_policy(pg_session)
    claim, expense = _create_claim(
        pg_session,
        demo_employee,
        amount=Decimal("51.00"),
    )

    response = api_client.post(f"{_API}/{claim.id}/verify", json={})

    assert response.status_code == 201
    body = response.json()
    assert body["overall_outcome"] == "FAIL"
    assert body["persisted_status"] == "FAILED"
    assert body["run_number"] == 1
    assert body["claim_id"] == str(claim.id)
    assert body["verification_run_id"]
    assert len(body["rule_results"]) == 4
    assert {item["rule_id"] for item in body["rule_results"]} == {
        "MEAL-001",
        "RECEIPT-001",
        "DEADLINE-001",
        "PROHIBITED-001",
    }
    assert len(body["exceptions"]) == 1
    finding = body["exceptions"][0]
    assert finding["rule_id"] == "MEAL-001"
    assert finding["expense_id"] == str(expense.id)
    assert finding["severity"] == "HIGH"
    assert finding["status"] == "OPEN"
    assert "section MEAL-001, page 1" in finding["description"]

    run = pg_session.get(VerificationRun, uuid.UUID(body["verification_run_id"]))
    assert run is not None
    assert run.results_json["is_demo_policy"] is True
    assert run.results_json["policy_version"] == "DEMO-1.0"
    assert len(run.results_json["rule_results"]) == 4
    assert (
        pg_session.scalar(
            select(func.count()).select_from(ExceptionModel).where(
                ExceptionModel.verification_run_id == run.id
            )
        )
        == 1
    )
    audit = pg_session.scalar(
        select(AuditLog).where(
            AuditLog.entity_id == claim.id,
            AuditLog.action == "VERIFICATION_COMPLETED",
        )
    )
    assert audit is not None
    assert audit.actor_id == demo_employee.id
    assert audit.new_values["verification_run_id"] == str(run.id)
    assert audit.new_values["is_demo_policy"] is True


def test_repeated_verification_appends_history_and_exceptions(
    pg_session: Session,
    api_client: TestClient,
    demo_employee: User,
) -> None:
    _seed_demo_policy(pg_session)
    claim, _ = _create_claim(
        pg_session,
        demo_employee,
        amount=Decimal("51.00"),
    )

    first = api_client.post(f"{_API}/{claim.id}/verify", json={})
    second = api_client.post(f"{_API}/{claim.id}/verify", json={})

    assert first.status_code == second.status_code == 201
    assert first.json()["verification_run_id"] != second.json()["verification_run_id"]
    assert [first.json()["run_number"], second.json()["run_number"]] == [1, 2]
    assert (
        pg_session.scalar(
            select(func.count()).select_from(VerificationRun).where(
                VerificationRun.claim_id == claim.id
            )
        )
        == 2
    )
    assert (
        pg_session.scalar(
            select(func.count()).select_from(ExceptionModel).where(
                ExceptionModel.exception_type == "MEAL-001"
            )
        )
        == 2
    )
    assert (
        pg_session.scalar(
            select(func.count()).select_from(AuditLog).where(
                AuditLog.entity_id == claim.id,
                AuditLog.action == "VERIFICATION_COMPLETED",
            )
        )
        == 2
    )


def test_claim_ownership_empty_claim_and_invalid_ids(
    pg_session: Session,
    api_client: TestClient,
    demo_employee: User,
) -> None:
    other_employee = _create_employee(pg_session, suffix="OTHER")
    other_claim = ExpenseClaim(
        claim_number=f"CLM-{uuid.uuid4()}",
        employee_id=other_employee.id,
        funding_type="PERSONAL",
        currency="USD",
    )
    empty_claim = ExpenseClaim(
        claim_number=f"CLM-{uuid.uuid4()}",
        employee_id=demo_employee.id,
        funding_type="PERSONAL",
        currency="USD",
    )
    pg_session.add_all([other_claim, empty_claim])
    pg_session.flush()

    other = api_client.post(f"{_API}/{other_claim.id}/verify", json={})
    empty = api_client.post(f"{_API}/{empty_claim.id}/verify", json={})
    missing = api_client.post(f"{_API}/{uuid.uuid4()}/verify", json={})
    invalid = api_client.post(f"{_API}/not-a-uuid/verify", json={})

    assert other.status_code == 404
    assert empty.status_code == 422
    assert missing.status_code == 404
    assert invalid.status_code == 422


def test_policy_configuration_is_required_and_client_cannot_choose_outcome(
    pg_session: Session,
    api_client: TestClient,
    demo_employee: User,
) -> None:
    claim, _ = _create_claim(pg_session, demo_employee)

    unconfigured = api_client.post(f"{_API}/{claim.id}/verify", json={})
    forged = api_client.post(
        f"{_API}/{claim.id}/verify",
        json={"overall_outcome": "PASS"},
    )

    assert unconfigured.status_code == 503
    assert "not configured" in unconfigured.json()["error"]["message"]
    assert forged.status_code == 422
    assert (
        pg_session.scalar(
            select(func.count()).select_from(VerificationRun).where(
                VerificationRun.claim_id == claim.id
            )
        )
        == 0
    )


def test_changed_demo_rule_fails_closed_without_a_verification_run(
    pg_session: Session,
    api_client: TestClient,
    demo_employee: User,
) -> None:
    version = _seed_demo_policy(pg_session)
    meal_rule = pg_session.scalar(
        select(PolicyRule).where(
            PolicyRule.policy_version_id == version.id,
            PolicyRule.rule_code == "MEAL-001",
        )
    )
    assert meal_rule is not None
    meal_rule.condition_json = {
        **meal_rule.condition_json,
        "limit": "75.00",
    }
    claim, _ = _create_claim(pg_session, demo_employee)

    response = api_client.post(f"{_API}/{claim.id}/verify", json={})

    assert response.status_code == 503
    assert (
        pg_session.scalar(
            select(func.count()).select_from(VerificationRun).where(
                VerificationRun.claim_id == claim.id
            )
        )
        == 0
    )


def test_demo_policy_version_dates_are_enforced(
    pg_session: Session,
    api_client: TestClient,
    demo_employee: User,
) -> None:
    _seed_demo_policy(pg_session)
    claim, _ = _create_claim(
        pg_session,
        demo_employee,
        transaction_date=date(2025, 12, 31),
    )

    response = api_client.post(f"{_API}/{claim.id}/verify", json={})

    assert response.status_code == 201
    body = response.json()
    assert body["overall_outcome"] == "NEEDS_REVIEW"
    assert len(body["rule_results"]) == 1
    scope_result = body["rule_results"][0]
    assert scope_result["rule_id"] == "DEMO-POLICY-SCOPE"
    assert scope_result["outcome"] == "NEEDS_REVIEW"
    assert scope_result["section_id"] is None
    assert scope_result["page"] is None
