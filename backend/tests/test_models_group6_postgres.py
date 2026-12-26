"""Live PostgreSQL integration tests for Group 6 approval models."""

from __future__ import annotations

from datetime import date, datetime, timezone
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Approval,
    ApprovalHistory,
    ApprovalStage,
    ApprovalStatus,
    Department,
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


def _seed_context(
    session: Session,
) -> tuple[ExpenseClaim, VerificationRun, User, User, PolicyVersion]:
    department = Department(name="Engineering", code="G6")
    session.add(department)
    session.flush()
    employee = User(
        employee_code="EMP-G6-1",
        full_name="Katherine Johnson",
        email="katherine.g6@example.com",
        department_id=department.id,
        role=UserRole.EMPLOYEE.value,
    )
    manager = User(
        employee_code="EMP-G6-2",
        full_name="Dorothy Vaughan",
        email="dorothy.g6@example.com",
        department_id=department.id,
        role=UserRole.MANAGER.value,
    )
    session.add_all([employee, manager])
    session.flush()
    claim = ExpenseClaim(
        claim_number="CLM-G6-0001",
        employee_id=employee.id,
        funding_type="PERSONAL",
        currency="INR",
    )
    policy = Policy(policy_name="G6 Policy", is_active=False)
    session.add_all([claim, policy])
    session.flush()
    policy_version = PolicyVersion(
        policy_id=policy.id,
        version_number=1,
        document_path="policies/g6-v1.pdf",
        effective_from=date(2026, 1, 1),
        status=PolicyVersionStatus.DRAFT.value,
    )
    session.add(policy_version)
    session.flush()
    verification_run = VerificationRun(
        claim_id=claim.id,
        policy_version_id=policy_version.id,
        run_number=1,
        overall_status=VerificationStatus.PASSED.value,
        results_json={"evaluations": [], "approval_recommendation": "MANAGER"},
    )
    session.add(verification_run)
    session.flush()
    return claim, verification_run, employee, manager, policy_version


def _seed_approval(
    session: Session,
    claim: ExpenseClaim,
    verification_run: VerificationRun,
    approver: User,
    *,
    stage: str = ApprovalStage.MANAGER.value,
    status: str = ApprovalStatus.PENDING.value,
    acted_at: datetime | None = None,
    comments: str | None = None,
) -> Approval:
    approval = Approval(
        claim_id=claim.id,
        verification_run_id=verification_run.id,
        approver_id=approver.id,
        approval_stage=stage,
        status=status,
        acted_at=acted_at,
        comments=comments,
    )
    session.add(approval)
    session.flush()
    return approval


def _seed_history(
    session: Session,
    approval: Approval,
    actor: User,
    *,
    previous_status: str | None,
    new_status: str,
    comments: str | None = None,
) -> ApprovalHistory:
    history = ApprovalHistory(
        approval_id=approval.id,
        previous_status=previous_status,
        new_status=new_status,
        changed_by=actor.id,
        comments=comments,
    )
    session.add(history)
    session.flush()
    return history


def test_approval_defaults_required_fields_and_associations(pg_session: Session) -> None:
    claim, run, employee, manager, _ = _seed_context(pg_session)
    approval = _seed_approval(pg_session, claim, run, manager)
    pg_session.refresh(approval)
    assert isinstance(approval.id, uuid.UUID)
    assert approval.status == ApprovalStatus.PENDING.value
    assert approval.acted_at is None
    assert approval.updated_at.tzinfo is not None
    assert approval.updated_at.utcoffset() == timezone.utc.utcoffset(approval.updated_at)
    assert approval.claim_id == claim.id
    assert approval.verification_run_id == run.id
    assert approval.approver_id == manager.id
    assert approval.claim.id == claim.id
    assert approval.verification_run.id == run.id
    assert approval.approver.id == manager.id
    assert employee.id != approval.approver_id

    raw = pg_session.execute(
        text(
            "INSERT INTO approvals "
            "(claim_id, verification_run_id, approver_id, approval_stage) "
            "VALUES (:claim_id, :run_id, :approver_id, 'FINANCE') "
            "RETURNING id, status, acted_at, updated_at"
        ),
        {
            "claim_id": claim.id,
            "run_id": run.id,
            "approver_id": manager.id,
        },
    ).one()
    assert isinstance(raw.id, uuid.UUID)
    assert raw.status == ApprovalStatus.PENDING.value
    assert raw.acted_at is None
    assert raw.updated_at.tzinfo is not None

    for missing in ("claim_id", "verification_run_id", "approver_id", "approval_stage"):
        values = {
            "claim_id": claim.id,
            "verification_run_id": run.id,
            "approver_id": manager.id,
            "approval_stage": "FINANCE",
        }
        values[missing] = None
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError):
                pg_session.add(Approval(**values))  # type: ignore[arg-type]
                pg_session.flush()


def test_approval_status_stage_and_pending_uniqueness(pg_session: Session) -> None:
    claim, run, _, manager, _ = _seed_context(pg_session)
    pending = _seed_approval(pg_session, claim, run, manager)
    finance_pending = _seed_approval(
        pg_session,
        claim,
        run,
        manager,
        stage=ApprovalStage.FINANCE.value,
    )
    assert pending.status == finance_pending.status == ApprovalStatus.PENDING.value

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_approval(pg_session, claim, run, manager)
    assert _constraint_name(exc_info) == "uq_approvals_pending_stage"

    for status in ApprovalStatus:
        if status is ApprovalStatus.PENDING:
            continue
        _seed_approval(
            pg_session,
            claim,
            run,
            manager,
            status=status.value,
            acted_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )

    for stage, status, acted_at, expected_constraint in (
        ("ADMIN", ApprovalStatus.PENDING.value, None, "ck_approvals_approval_stage_valid"),
        (ApprovalStage.MANAGER.value, "NEEDS_CLARIFICATION", datetime.now(timezone.utc), "ck_approvals_status_valid"),
        (ApprovalStage.MANAGER.value, ApprovalStatus.APPROVED.value, None, "ck_approvals_acted_at_matches_status"),
        (ApprovalStage.MANAGER.value, ApprovalStatus.PENDING.value, datetime.now(timezone.utc), "ck_approvals_acted_at_matches_status"),
    ):
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError) as exc_info:
                _seed_approval(
                    pg_session,
                    claim,
                    run,
                    manager,
                    stage=stage,
                    status=status,
                    acted_at=acted_at,
                )
        assert _constraint_name(exc_info) == expected_constraint

    pending.status = ApprovalStatus.CANCELLED.value
    pending.acted_at = datetime(2026, 12, 2, tzinfo=timezone.utc)
    pg_session.flush()
    replacement = _seed_approval(pg_session, claim, run, manager)
    assert pending.status == ApprovalStatus.CANCELLED.value
    assert replacement.status == ApprovalStatus.PENDING.value


def test_approval_history_preserves_transitions_and_relationships(
    pg_session: Session,
) -> None:
    claim, run, _, manager, _ = _seed_context(pg_session)
    approval = _seed_approval(pg_session, claim, run, manager)
    initial = _seed_history(
        pg_session,
        approval,
        manager,
        previous_status=None,
        new_status=ApprovalStatus.PENDING.value,
        comments="Approval task created.",
    )
    approval.status = ApprovalStatus.RETURNED_FOR_CLARIFICATION.value
    approval.acted_at = datetime(2026, 12, 3, tzinfo=timezone.utc)
    approval.comments = "Please attach the missing receipt."
    pg_session.flush()
    changed = _seed_history(
        pg_session,
        approval,
        manager,
        previous_status=ApprovalStatus.PENDING.value,
        new_status=ApprovalStatus.RETURNED_FOR_CLARIFICATION.value,
        comments=approval.comments,
    )

    pg_session.expire_all()
    loaded = pg_session.get(Approval, approval.id)
    assert loaded is not None
    assert loaded.status == ApprovalStatus.RETURNED_FOR_CLARIFICATION.value
    assert loaded.claim.id == claim.id
    assert loaded.verification_run.id == run.id
    assert loaded.approver.id == manager.id
    assert len(loaded.history) == 2
    assert {entry.id for entry in loaded.history} == {initial.id, changed.id}
    assert loaded.history[0].approval.id == approval.id
    assert loaded.history[0].changed_by_user.id == manager.id
    assert loaded.history[0].previous_status is None
    assert loaded.history[1].previous_status == ApprovalStatus.PENDING.value
    assert loaded.history[1].new_status == ApprovalStatus.RETURNED_FOR_CLARIFICATION.value


def test_approval_history_status_validation_and_defaults(pg_session: Session) -> None:
    claim, run, _, manager, _ = _seed_context(pg_session)
    approval = _seed_approval(pg_session, claim, run, manager)
    row = pg_session.execute(
        text(
            "INSERT INTO approval_history (approval_id, new_status, changed_by) "
            "VALUES (:approval_id, 'PENDING', :changed_by) "
            "RETURNING id, created_at"
        ),
        {"approval_id": approval.id, "changed_by": manager.id},
    ).one()
    assert isinstance(row.id, uuid.UUID)
    assert row.created_at.tzinfo is not None
    assert row.created_at.utcoffset() == timezone.utc.utcoffset(row.created_at)

    for previous_status, new_status, expected in (
        ("INVALID", ApprovalStatus.APPROVED.value, "ck_approval_history_previous_status_valid"),
        (None, "INVALID", "ck_approval_history_new_status_valid"),
    ):
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError) as exc_info:
                _seed_history(
                    pg_session,
                    approval,
                    manager,
                    previous_status=previous_status,
                    new_status=new_status,
                )
        assert _constraint_name(exc_info) == expected


def test_approval_and_history_foreign_keys_restrict_deletes(pg_session: Session) -> None:
    claim, run, _, manager, _ = _seed_context(pg_session)
    approval = _seed_approval(pg_session, claim, run, manager)
    _seed_history(
        pg_session,
        approval,
        manager,
        previous_status=None,
        new_status=ApprovalStatus.PENDING.value,
    )

    for table, identifier in (
        ("expense_claims", claim.id),
        ("verification_runs", run.id),
        ("users", manager.id),
        ("approvals", approval.id),
    ):
        with pytest.raises(IntegrityError):
            with pg_session.begin_nested():
                pg_session.execute(
                    text(f"DELETE FROM {table} WHERE id = :id"),
                    {"id": identifier},
                )

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                Approval(
                    claim_id=uuid.uuid4(),
                    verification_run_id=run.id,
                    approver_id=manager.id,
                    approval_stage=ApprovalStage.FINANCE.value,
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "fk_approvals_claim_id_expense_claims"

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                ApprovalHistory(
                    approval_id=approval.id,
                    new_status=ApprovalStatus.APPROVED.value,
                    changed_by=uuid.uuid4(),
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "fk_approval_history_changed_by_users"
