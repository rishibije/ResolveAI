from typing import Optional
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.audit_log import AuditLog
from app.models.approval import Approval, ApprovalStage, ApprovalStatus
from app.models.approval_history import ApprovalHistory
from app.models.expense import Expense
from app.models.expense_claim import ClaimStatus, ExpenseClaim
from app.models.user import User
from app.models.verification_run import VerificationRun


def list_pending_manager_approvals(
    db: Session,
    manager_id: UUID,
) -> list[Approval]:
    statement = (
        select(Approval)
        .join(ExpenseClaim, Approval.claim_id == ExpenseClaim.id)
        .where(
            Approval.approver_id == manager_id,
            Approval.approval_stage == ApprovalStage.MANAGER.value,
            Approval.status == ApprovalStatus.PENDING.value,
            ExpenseClaim.status == ClaimStatus.PENDING_APPROVAL.value,
            ExpenseClaim.employee_id != manager_id,
        )
        .options(
            joinedload(Approval.claim)
            .joinedload(ExpenseClaim.employee)
            .joinedload(User.department),
            joinedload(Approval.claim).selectinload(ExpenseClaim.expenses),
            joinedload(Approval.verification_run).selectinload(
                VerificationRun.exceptions
            ),
        )
        .order_by(ExpenseClaim.submitted_at, Approval.updated_at, Approval.id)
    )
    return list(db.scalars(statement).unique())


def get_claim_for_manager_review(
    db: Session,
    claim_id: UUID,
    manager_id: UUID,
) -> Optional[ExpenseClaim]:
    statement = (
        select(ExpenseClaim)
        .join(Approval, Approval.claim_id == ExpenseClaim.id)
        .where(
            ExpenseClaim.id == claim_id,
            ExpenseClaim.employee_id != manager_id,
            Approval.approver_id == manager_id,
            Approval.approval_stage == ApprovalStage.MANAGER.value,
        )
        .options(
            joinedload(ExpenseClaim.employee).joinedload(User.department),
            joinedload(ExpenseClaim.event),
            selectinload(ExpenseClaim.expenses).selectinload(Expense.receipts),
            selectinload(ExpenseClaim.verification_runs).selectinload(
                VerificationRun.exceptions
            ),
        )
    )
    return db.scalars(statement).unique().first()


def list_manager_approval_history(
    db: Session,
    claim_id: UUID,
    manager_id: UUID,
) -> list[Approval]:
    statement = (
        select(Approval)
        .where(
            Approval.claim_id == claim_id,
            Approval.approver_id == manager_id,
            Approval.approval_stage == ApprovalStage.MANAGER.value,
        )
        .options(
            selectinload(Approval.history).joinedload(
                ApprovalHistory.changed_by_user
            )
        )
        .order_by(
            Approval.acted_at.asc().nullslast(),
            Approval.updated_at,
            Approval.id,
        )
    )
    return list(db.scalars(statement).unique())


def list_claim_audit_history(
    db: Session,
    claim_id: UUID,
) -> list[AuditLog]:
    statement = (
        select(AuditLog)
        .where(
            AuditLog.entity_type == "expense_claim",
            AuditLog.entity_id == claim_id,
        )
        .options(joinedload(AuditLog.actor))
        .order_by(AuditLog.created_at, AuditLog.id)
    )
    return list(db.scalars(statement).unique())


def latest_verification_run_number(db: Session, claim_id: UUID) -> int:
    number = db.scalar(
        select(func.coalesce(func.max(VerificationRun.run_number), 0)).where(
            VerificationRun.claim_id == claim_id
        )
    )
    return int(number or 0)


def lock_claim_for_manager_decision(
    db: Session,
    claim_id: UUID,
    manager_id: UUID,
) -> Optional[ExpenseClaim]:
    statement = (
        select(ExpenseClaim)
        .join(Approval, Approval.claim_id == ExpenseClaim.id)
        .where(ExpenseClaim.id == claim_id)
        .where(
            Approval.approver_id == manager_id,
            Approval.approval_stage == ApprovalStage.MANAGER.value,
        )
        .with_for_update(of=ExpenseClaim)
    )
    return db.scalars(statement).unique().first()


def get_latest_manager_approval_for_update(
    db: Session,
    claim_id: UUID,
    manager_id: UUID,
) -> Optional[Approval]:
    statement = (
        select(Approval)
        .where(
            Approval.claim_id == claim_id,
            Approval.approver_id == manager_id,
            Approval.approval_stage == ApprovalStage.MANAGER.value,
        )
        .order_by(
            case(
                (Approval.status == ApprovalStatus.PENDING.value, 0),
                else_=1,
            ),
            Approval.acted_at.desc().nullsfirst(),
            Approval.updated_at.desc(),
            Approval.id.desc(),
        )
        .limit(1)
        .with_for_update()
    )
    return db.scalar(statement)
