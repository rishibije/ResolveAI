"""Live PostgreSQL integration tests for Group 5 verification models.

Runs in the guarded isolated temporary schema configured by `TEST_DATABASE_URL`.
"""

from __future__ import annotations

from datetime import date, timezone
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Department,
    Exception,
    ExceptionSeverity,
    ExceptionStatus,
    Expense,
    ExpenseClaim,
    Policy,
    PolicyVersion,
    PolicyVersionStatus,
    User,
    UserRole,
    VerificationRun,
    VerificationStatus,
)


def _constraint_name(exc_info: pytest.ExceptionInfo[IntegrityError]) -> str:
    diag = getattr(exc_info.value.orig, "diag", None)
    return getattr(diag, "constraint_name", None) or ""


def _seed_context(session: Session) -> tuple[ExpenseClaim, PolicyVersion, Expense]:
    department = Department(name="Engineering", code="G5")
    session.add(department)
    session.flush()
    employee = User(
        employee_code="EMP-G5-1",
        full_name="Grace Hopper",
        email="grace.g5@example.com",
        department_id=department.id,
        role=UserRole.EMPLOYEE.value,
    )
    session.add(employee)
    session.flush()
    claim = ExpenseClaim(
        claim_number="CLM-G5-0001",
        employee_id=employee.id,
        funding_type="PERSONAL",
        currency="INR",
    )
    policy = Policy(policy_name="G5 Policy", is_active=False)
    session.add_all([claim, policy])
    session.flush()
    policy_version = PolicyVersion(
        policy_id=policy.id,
        version_number=1,
        document_path="policies/g5-v1.pdf",
        effective_from=date(2026, 1, 1),
        status=PolicyVersionStatus.DRAFT.value,
    )
    session.add(policy_version)
    session.flush()
    expense = Expense(
        claim_id=claim.id,
        category="MEALS",
        vendor_name="Cafe G5",
        amount="125.00",
        currency="INR",
        transaction_date=date(2026, 11, 12),
    )
    session.add(expense)
    session.flush()
    return claim, policy_version, expense


def _seed_run(
    session: Session,
    claim: ExpenseClaim,
    policy_version: PolicyVersion,
    *,
    run_number: int = 1,
    status: str = VerificationStatus.PASSED.value,
    results: dict[str, object] | None = None,
) -> VerificationRun:
    run = VerificationRun(
        claim_id=claim.id,
        policy_version_id=policy_version.id,
        run_number=run_number,
        overall_status=status,
        results_json=results or {"evaluations": [], "approval_recommendation": "MANAGER"},
    )
    session.add(run)
    session.flush()
    return run


def _seed_exception(
    session: Session,
    run: VerificationRun,
    *,
    expense_id: uuid.UUID | None = None,
    exception_type: str = "MISSING_RECEIPT",
    severity: str = ExceptionSeverity.MEDIUM.value,
    status: str = ExceptionStatus.OPEN.value,
) -> Exception:
    exception = Exception(
        verification_run_id=run.id,
        expense_id=expense_id,
        exception_type=exception_type,
        severity=severity,
        description="Receipt evidence was not attached.",
        status=status,
    )
    session.add(exception)
    session.flush()
    return exception


def test_verification_run_jsonb_defaults_and_required_fields(pg_session: Session) -> None:
    claim, policy_version, _ = _seed_context(pg_session)
    run = _seed_run(
        pg_session,
        claim,
        policy_version,
        results={"evaluations": [{"rule_code": "MEAL_CAP", "passed": True}]},
    )
    pg_session.refresh(run)
    assert isinstance(run.id, uuid.UUID)
    assert run.results_json == {"evaluations": [{"rule_code": "MEAL_CAP", "passed": True}]}
    assert run.created_at.tzinfo is not None
    assert run.created_at.utcoffset() == timezone.utc.utcoffset(run.created_at)

    for missing in ("claim_id", "policy_version_id", "run_number", "overall_status", "results_json"):
        values = {
            "claim_id": claim.id,
            "policy_version_id": policy_version.id,
            "run_number": 10,
            "overall_status": VerificationStatus.PASSED.value,
            "results_json": {},
        }
        values[missing] = None
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError):
                pg_session.add(VerificationRun(**values))  # type: ignore[arg-type]
                pg_session.flush()


def test_verification_status_run_number_and_history(pg_session: Session) -> None:
    claim, policy_version, _ = _seed_context(pg_session)
    first = _seed_run(
        pg_session,
        claim,
        policy_version,
        run_number=1,
        status=VerificationStatus.NEEDS_REVIEW.value,
        results={"snapshot": "first"},
    )
    second = _seed_run(
        pg_session,
        claim,
        policy_version,
        run_number=2,
        status=VerificationStatus.PASSED.value,
        results={"snapshot": "second"},
    )
    for index, status in enumerate(VerificationStatus, start=3):
        _seed_run(pg_session, claim, policy_version, run_number=index, status=status.value)

    pg_session.refresh(claim)
    assert {run.run_number for run in claim.verification_runs} == {1, 2, 3, 4, 5, 6}
    assert first.results_json == {"snapshot": "first"}
    assert second.results_json == {"snapshot": "second"}

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_run(pg_session, claim, policy_version, run_number=1)
    assert _constraint_name(exc_info) == "uq_verification_runs_claim_id_run_number"

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_run(pg_session, claim, policy_version, run_number=0)
    assert _constraint_name(exc_info) == "ck_verification_runs_run_number_positive"

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_run(pg_session, claim, policy_version, run_number=20, status="APPROVED")
    assert _constraint_name(exc_info) == "ck_verification_runs_overall_status_valid"


def test_exception_severity_status_default_and_multiple_findings(
    pg_session: Session,
) -> None:
    claim, policy_version, expense = _seed_context(pg_session)
    run = _seed_run(pg_session, claim, policy_version)
    first = _seed_exception(
        pg_session,
        run,
        expense_id=expense.id,
        exception_type="AMOUNT_LIMIT_EXCEEDED",
        severity=ExceptionSeverity.HIGH.value,
        status=ExceptionStatus.UNDER_REVIEW.value,
    )
    second = _seed_exception(
        pg_session,
        run,
        exception_type="DUPLICATE_RECEIPT",
        severity=ExceptionSeverity.CRITICAL.value,
        status=ExceptionStatus.WAIVED.value,
    )
    second.resolution_note = "Finance approved a documented waiver."
    pg_session.flush()
    pg_session.refresh(run)
    assert len(run.exceptions) == 2
    assert first.expense_id == expense.id
    assert second.expense_id is None
    assert second.resolution_note == "Finance approved a documented waiver."
    assert {item.exception_type for item in run.exceptions} == {
        "AMOUNT_LIMIT_EXCEEDED",
        "DUPLICATE_RECEIPT",
    }

    for severity in ExceptionSeverity:
        _seed_exception(pg_session, run, exception_type=f"SEVERITY_{severity.value}", severity=severity.value)
    for status in ExceptionStatus:
        _seed_exception(
            pg_session,
            run,
            exception_type=f"STATUS_{status.value}",
            status=status.value,
        )

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_exception(pg_session, run, exception_type="INVALID_SEVERITY", severity="INFO")
    assert _constraint_name(exc_info) == "ck_exceptions_severity_valid"

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_exception(pg_session, run, exception_type="INVALID_STATUS", status="CLOSED")
    assert _constraint_name(exc_info) == "ck_exceptions_status_valid"


def test_exception_required_fields_and_server_default(pg_session: Session) -> None:
    claim, policy_version, _ = _seed_context(pg_session)
    run = _seed_run(pg_session, claim, policy_version)
    row = pg_session.execute(
        text(
            "INSERT INTO exceptions "
            "(verification_run_id, exception_type, severity, description) "
            "VALUES (:run_id, 'MISSING_RECEIPT', 'MEDIUM', 'Receipt missing') "
            "RETURNING id, status, updated_at"
        ),
        {"run_id": run.id},
    ).one()
    assert isinstance(row.id, uuid.UUID)
    assert row.status == ExceptionStatus.OPEN.value
    assert row.updated_at.tzinfo is not None
    assert row.updated_at.utcoffset() == timezone.utc.utcoffset(row.updated_at)

    for missing in ("verification_run_id", "exception_type", "severity", "description"):
        values = {
            "verification_run_id": run.id,
            "exception_type": "MISSING_RECEIPT",
            "severity": ExceptionSeverity.MEDIUM.value,
            "description": "Receipt missing",
        }
        values[missing] = None
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError):
                pg_session.add(Exception(**values))  # type: ignore[arg-type]
                pg_session.flush()


def test_foreign_keys_are_restricted_and_invalid_references_rejected(
    pg_session: Session,
) -> None:
    claim, policy_version, expense = _seed_context(pg_session)
    run = _seed_run(pg_session, claim, policy_version)
    _seed_exception(pg_session, run, expense_id=expense.id)
    claim_without_expenses = ExpenseClaim(
        claim_number="CLM-G5-0002",
        employee_id=claim.employee_id,
        funding_type="PERSONAL",
        currency="INR",
    )
    pg_session.add(claim_without_expenses)
    pg_session.flush()
    _seed_run(pg_session, claim_without_expenses, policy_version, run_number=1)

    for table, identifier, expected in (
        ("expense_claims", claim_without_expenses.id, "fk_verification_runs_claim_id_expense_claims"),
        ("policy_versions", policy_version.id, "fk_verification_runs_policy_version_id_policy_versions"),
        ("verification_runs", run.id, "fk_exceptions_verification_run_id_verification_runs"),
        ("expenses", expense.id, "fk_exceptions_expense_id_expenses"),
    ):
        with pytest.raises(IntegrityError) as exc_info:
            with pg_session.begin_nested():
                pg_session.execute(
                    text(f"DELETE FROM {table} WHERE id = :id"),
                    {"id": identifier},
                )
        assert _constraint_name(exc_info) == expected

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                VerificationRun(
                    claim_id=uuid.uuid4(),
                    policy_version_id=policy_version.id,
                    run_number=50,
                    overall_status=VerificationStatus.PASSED.value,
                    results_json={},
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "fk_verification_runs_claim_id_expense_claims"

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                Exception(
                    verification_run_id=run.id,
                    expense_id=uuid.uuid4(),
                    exception_type="ORPHAN_EXPENSE",
                    severity=ExceptionSeverity.LOW.value,
                    description="Invalid expense reference.",
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "fk_exceptions_expense_id_expenses"
