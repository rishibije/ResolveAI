"""API tests for employee-scoped expense claims and expenses."""

from datetime import date, datetime, timezone
from decimal import Decimal
from threading import Event as ThreadingEvent, Thread
import uuid

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token
from app.db.session import get_db
from app.main import create_app
from app.models.department import Department
from app.models.event import Event
from app.models.expense import Expense
from app.models.expense_claim import ClaimStatus, ExpenseClaim
from app.models.approval import Approval, ApprovalStage, ApprovalStatus
from app.models.policy import Policy
from app.models.policy_version import PolicyVersion, PolicyVersionStatus
from app.models.user import User, UserRole
from app.models.verification_run import VerificationRun, VerificationStatus
from app.repositories import expense_claim as claim_repository
from app.services import expense as expense_service
from app.services import expense_claim as claim_service
from app.schemas.expense import ExpenseCreate

_API = "/api/v1/expense-claims"


def _create_employee(db: Session) -> User:
    token = uuid.uuid4().hex
    department = Department(
        name=f"Test Department {token[:8]}",
        code=f"TEST-{token[:12].upper()}",
    )
    db.add(department)
    db.flush()

    employee = User(
        employee_code=f"TEST-{token[:12].upper()}",
        full_name="Isolated API Test Employee",
        email=f"employee-{token}@example.test",
        department_id=department.id,
        role=UserRole.EMPLOYEE.value,
        is_active=True,
    )
    db.add(employee)
    db.flush()
    return employee


@pytest.fixture
def demo_employee(pg_session: Session) -> User:
    return _create_employee(pg_session)


@pytest.fixture
def api_client(
    pg_session: Session,
    demo_employee: User,
) -> TestClient:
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


def _claim_payload(**overrides: object) -> dict[str, object]:
    return {
        "funding_type": "PERSONAL",
        "currency": "USD",
        **overrides,
    }


def _expense_payload(**overrides: object) -> dict[str, object]:
    return {
        "category": "MEALS",
        "vendor_name": "Example Vendor",
        "amount": "25.50",
        "currency": "USD",
        "transaction_date": "2026-02-15",
        "description": "Business meal",
        **overrides,
    }


def test_create_claim_returns_draft_without_client_owned_employee_id(
    api_client: TestClient,
) -> None:
    response = api_client.post(_API, json=_claim_payload())

    assert response.status_code == 201
    body = response.json()
    assert body["claim_number"].startswith("CLM-")
    assert len(body["claim_number"]) == 36
    assert body["status"] == "DRAFT"
    assert body["funding_type"] == "PERSONAL"
    assert "employee_id" not in body


def test_client_cannot_supply_claim_owner(
    api_client: TestClient,
    demo_employee: User,
) -> None:
    response = api_client.post(
        _API,
        json=_claim_payload(employee_id=str(demo_employee.id)),
    )

    assert response.status_code == 422


def test_company_advance_requires_existing_event(
    api_client: TestClient,
    pg_session: Session,
    demo_employee: User,
) -> None:
    missing_event = api_client.post(
        _API,
        json=_claim_payload(funding_type="COMPANY_ADVANCE"),
    )
    assert missing_event.status_code == 422

    event = Event(
        event_code=f"TEST-{uuid.uuid4().hex[:12].upper()}",
        name="API Test Event",
        start_date=date(2026, 2, 1),
        end_date=date(2026, 2, 3),
        owner_id=demo_employee.id,
        status="PLANNED",
    )
    pg_session.add(event)
    pg_session.flush()
    valid_claim = api_client.post(
        _API,
        json=_claim_payload(funding_type="COMPANY_ADVANCE", event_id=str(event.id)),
    )

    assert valid_claim.status_code == 201
    assert valid_claim.json()["event_id"] == str(event.id)


def test_list_and_detail_are_isolated_to_current_employee(
    api_client: TestClient,
    pg_session: Session,
    demo_employee: User,
) -> None:
    own_response = api_client.post(_API, json=_claim_payload())
    other_employee = _create_employee(pg_session)
    other_claim = ExpenseClaim(
        id=uuid.uuid4(),
        claim_number=f"CLM-{uuid.uuid4().hex.upper()}",
        employee_id=other_employee.id,
        funding_type="PERSONAL",
        currency="USD",
    )
    pg_session.add(other_claim)
    pg_session.flush()

    listed = api_client.get(_API)
    hidden_detail = api_client.get(f"{_API}/{other_claim.id}")
    own_detail = api_client.get(f"{_API}/{own_response.json()['id']}")

    assert own_response.status_code == 201
    assert listed.status_code == 200
    assert [claim["id"] for claim in listed.json()] == [own_response.json()["id"]]
    assert hidden_detail.status_code == 404
    assert own_detail.status_code == 200
    assert own_detail.json()["expenses"] == []


def test_nonexistent_claim_and_invalid_claim_uuid(
    api_client: TestClient,
) -> None:
    missing = api_client.get(f"{_API}/{uuid.uuid4()}")
    invalid = api_client.get(f"{_API}/not-a-uuid")

    assert missing.status_code == 404
    assert invalid.status_code == 422


def test_add_expense_and_retrieve_claim_details(
    api_client: TestClient,
) -> None:
    claim = api_client.post(_API, json=_claim_payload())
    created = api_client.post(
        f"{_API}/{claim.json()['id']}/expenses",
        json=_expense_payload(),
    )
    detail = api_client.get(f"{_API}/{claim.json()['id']}")

    assert claim.status_code == 201
    assert created.status_code == 201
    assert Decimal(str(created.json()["amount"])) == Decimal("25.50")
    assert detail.status_code == 200
    assert len(detail.json()["expenses"]) == 1
    assert detail.json()["expenses"][0]["vendor_name"] == "Example Vendor"


@pytest.mark.parametrize(
    ("field", "value"),
    [("amount", "0"), ("amount", "-0.01"), ("currency", "usd"), ("currency", "US")],
)
def test_invalid_amount_and_currency_are_rejected(
    api_client: TestClient,
    field: str,
    value: str,
) -> None:
    claim = api_client.post(_API, json=_claim_payload())
    invalid_expense = api_client.post(
        f"{_API}/{claim.json()['id']}/expenses",
        json=_expense_payload(**{field: value}),
    )

    assert claim.status_code == 201
    assert invalid_expense.status_code == 422


def test_currency_mismatch_is_rejected(
    api_client: TestClient,
) -> None:
    claim = api_client.post(_API, json=_claim_payload(currency="USD"))
    response = api_client.post(
        f"{_API}/{claim.json()['id']}/expenses",
        json=_expense_payload(currency="EUR"),
    )

    assert response.status_code == 422


def test_expense_requires_owned_claim_and_editable_status(
    api_client: TestClient,
    pg_session: Session,
    demo_employee: User,
) -> None:
    other_employee = _create_employee(pg_session)
    other_claim = ExpenseClaim(
        id=uuid.uuid4(),
        claim_number=f"CLM-{uuid.uuid4().hex.upper()}",
        employee_id=other_employee.id,
        funding_type="PERSONAL",
        currency="USD",
    )
    submitted_claim = ExpenseClaim(
        id=uuid.uuid4(),
        claim_number=f"CLM-{uuid.uuid4().hex.upper()}",
        employee_id=demo_employee.id,
        funding_type="PERSONAL",
        status="SUBMITTED",
        currency="USD",
        submitted_at=datetime.now(timezone.utc),
    )
    pg_session.add_all([other_claim, submitted_claim])
    pg_session.flush()

    other_result = api_client.post(
        f"{_API}/{other_claim.id}/expenses",
        json=_expense_payload(),
    )
    submitted_result = api_client.post(
        f"{_API}/{submitted_claim.id}/expenses",
        json=_expense_payload(),
    )

    assert other_result.status_code == 404
    assert submitted_result.status_code == 409


def test_database_failure_rolls_back_expense_insert(
    api_client: TestClient,
    pg_session: Session,
) -> None:
    claim = api_client.post(_API, json=_claim_payload())
    response = api_client.post(
        f"{_API}/{claim.json()['id']}/expenses",
        json=_expense_payload(tax_amount="30.00"),
    )

    assert response.status_code == 409
    assert (
        pg_session.scalar(
            select(func.count()).select_from(Expense).where(
                Expense.claim_id == uuid.UUID(claim.json()["id"])
            )
        )
        == 0
    )


def test_claim_routes_require_a_bearer_token(
    pg_session: Session,
) -> None:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: pg_session
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get(_API)
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
    finally:
        app.dependency_overrides.clear()


def test_submission_requires_expenses_and_active_assigned_manager(
    api_client: TestClient,
) -> None:
    claim = api_client.post(_API, json=_claim_payload())
    assert claim.status_code == 201
    no_expenses = api_client.post(f"{_API}/{claim.json()['id']}/submit")
    assert no_expenses.status_code == 422
    api_client.post(
        f"{_API}/{claim.json()['id']}/expenses",
        json=_expense_payload(),
    )
    no_manager = api_client.post(f"{_API}/{claim.json()['id']}/submit")
    assert no_manager.status_code == 409


def test_submission_verification_and_manager_routing(
    api_client: TestClient,
    pg_session: Session,
    demo_employee: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = User(
        employee_code=f"MGR-{uuid.uuid4().hex[:12]}",
        full_name="Assigned Test Manager",
        email=f"manager-{uuid.uuid4().hex}@example.com",
        department_id=demo_employee.department_id,
        role=UserRole.MANAGER.value,
        is_active=True,
    )
    pg_session.add(manager)
    pg_session.flush()
    demo_employee.manager_id = manager.id
    pg_session.flush()

    claim = api_client.post(_API, json=_claim_payload())
    api_client.post(
        f"{_API}/{claim.json()['id']}/expenses",
        json=_expense_payload(),
    )
    policy = Policy(policy_name=f"Test policy {uuid.uuid4().hex}", is_active=False)
    pg_session.add(policy)
    pg_session.flush()
    version = PolicyVersion(
        policy_id=policy.id,
        version_number=1,
        document_path="test-policy.md",
        effective_from=date(2026, 1, 1),
        status=PolicyVersionStatus.DRAFT.value,
    )
    pg_session.add(version)
    pg_session.flush()
    verification = VerificationRun(
        claim_id=uuid.UUID(claim.json()["id"]),
        policy_version_id=version.id,
        run_number=1,
        overall_status=VerificationStatus.NEEDS_REVIEW.value,
        results_json={"rule_results": []},
    )
    pg_session.add(verification)
    pg_session.flush()

    submitted = api_client.post(f"{_API}/{claim.json()['id']}/submit")
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "SUBMITTED"
    stale_route = api_client.post(
        f"{_API}/{claim.json()['id']}/route-to-manager"
    )
    assert stale_route.status_code == 409

    other_claim = api_client.post(_API, json=_claim_payload())
    foreign_verification = VerificationRun(
        claim_id=uuid.UUID(other_claim.json()["id"]),
        policy_version_id=version.id,
        run_number=99,
        overall_status=VerificationStatus.NEEDS_REVIEW.value,
        results_json={"rule_results": []},
    )
    pg_session.add(foreign_verification)
    pg_session.flush()
    monkeypatch.setattr(
        claim_service.claim_repository,
        "get_latest_verification_run",
        lambda _db, _claim_id: foreign_verification,
    )
    cross_claim_route = api_client.post(
        f"{_API}/{claim.json()['id']}/route-to-manager"
    )
    assert cross_claim_route.status_code == 409
    monkeypatch.undo()

    verification.run_number = 2
    pg_session.flush()
    routed = api_client.post(
        f"{_API}/{claim.json()['id']}/route-to-manager"
    )
    assert routed.status_code == 200, routed.text
    assert routed.json()["status"] == "PENDING_APPROVAL"
    task = pg_session.query(Approval).filter_by(claim_id=uuid.UUID(claim.json()["id"])).one()
    assert task.approver_id == manager.id
    assert task.approval_stage == ApprovalStage.MANAGER.value
    assert task.status == ApprovalStatus.PENDING.value
    assert task.verification_run_id == verification.id
    duplicate_route = api_client.post(
        f"{_API}/{claim.json()['id']}/route-to-manager"
    )
    assert duplicate_route.status_code == 409


def test_latest_verification_query_does_not_lock_append_only_rows(
    pg_session: Session,
) -> None:
    statements: list[str] = []
    connection = pg_session.connection()

    def capture_statement(
        _connection: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        if "verification_runs" in statement.lower():
            statements.append(statement)

    event.listen(connection, "before_cursor_execute", capture_statement)
    try:
        run = claim_repository.get_latest_verification_run(
            pg_session,
            uuid.uuid4(),
        )
    finally:
        event.remove(connection, "before_cursor_execute", capture_statement)

    assert run is None
    assert len(statements) == 1
    assert "FOR UPDATE" not in statements[0].upper()
    assert "WHERE verification_runs.claim_id" in statements[0]


def test_concurrent_expense_add_cannot_cross_claim_submission(
    pg_schema_engine: tuple[object, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine, schema_name = pg_schema_engine
    assert isinstance(engine, Engine)

    connection = engine.connect()
    connection.execute(text(f'SET search_path TO "{schema_name}"'))
    connection.commit()
    db = Session(bind=connection)
    token = uuid.uuid4().hex
    department = Department(
        name=f"Concurrency Department {token[:8]}",
        code=f"CON-{token[:12].upper()}",
    )
    employee = User(
        employee_code=f"CON-{token[:12].upper()}",
        full_name="Concurrency Test Employee",
        email=f"concurrency-{token}@example.test",
        department=department,
        role=UserRole.EMPLOYEE.value,
        is_active=True,
    )
    claim_id = uuid.uuid4()
    claim = ExpenseClaim(
        id=claim_id,
        claim_number=f"CLM-{claim_id.hex.upper()}",
        employee=employee,
        funding_type="PERSONAL",
        status=ClaimStatus.DRAFT.value,
        currency="USD",
    )
    db.add_all(
        [
            department,
            employee,
            claim,
            Expense(
                claim=claim,
                category="MEALS",
                vendor_name="Existing Vendor",
                amount=Decimal("10.00"),
                currency="USD",
                transaction_date=date(2026, 3, 5),
            ),
        ]
    )
    db.commit()
    assert db.execute(text("SHOW transaction_isolation")).scalar_one() == "read committed"
    locked_claim = claim_repository.get_employee_claim_for_update(
        db,
        claim_id,
        employee.id,
    )
    assert locked_claim is not None

    employee_id = employee.id
    lock_attempted = ThreadingEvent()
    worker_done = ThreadingEvent()
    worker_results: list[int] = []
    original_lock_query = claim_repository.get_employee_claim_for_update

    def signal_lock_attempt(
        session: Session,
        target_claim_id: uuid.UUID,
        employee_id: uuid.UUID,
    ) -> ExpenseClaim | None:
        lock_attempted.set()
        return original_lock_query(session, target_claim_id, employee_id)

    monkeypatch.setattr(
        claim_repository,
        "get_employee_claim_for_update",
        signal_lock_attempt,
    )

    def add_expense_in_second_transaction() -> None:
        second_connection = engine.connect()
        try:
            second_connection.execute(text(f'SET search_path TO "{schema_name}"'))
            second_connection.commit()
            with Session(bind=second_connection) as second_db:
                second_employee = second_db.get(User, employee_id)
                assert second_employee is not None
                try:
                    expense_service.add_expense(
                        second_db,
                        second_employee,
                        claim_id,
                        ExpenseCreate(
                            category="MEALS",
                            vendor_name="Concurrent Vendor",
                            amount=Decimal("20.00"),
                            currency="USD",
                            transaction_date=date(2026, 3, 6),
                            description="Concurrent edit",
                        ),
                    )
                except HTTPException as exc:
                    worker_results.append(exc.status_code)
                else:
                    worker_results.append(201)
        finally:
            second_connection.close()
            worker_done.set()

    worker = Thread(target=add_expense_in_second_transaction)
    worker.start()
    try:
        assert lock_attempted.wait(timeout=5)
        assert not worker_done.wait(timeout=0.2)
        locked_claim.status = ClaimStatus.SUBMITTED.value
        locked_claim.submitted_at = datetime.now(timezone.utc)
        db.commit()
        assert worker_done.wait(timeout=5)
        remaining_expenses = db.scalar(
            select(func.count()).select_from(Expense).where(
                Expense.claim_id == claim_id
            )
        )
    finally:
        if db.in_transaction():
            db.rollback()
        worker.join(timeout=5)
        db.close()
        connection.close()

    assert not worker.is_alive()
    assert worker_results == [409]
    assert remaining_expenses == 1
