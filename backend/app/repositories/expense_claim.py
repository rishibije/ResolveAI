"""Database queries for employee-scoped expense claims."""

from typing import Optional
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.audit_log import AuditLog
from app.models.event import Event
from app.models.expense import Expense
from app.models.expense_claim import ExpenseClaim
from app.models.user import User
from app.models.verification_run import VerificationRun


def event_exists(db: Session, event_id: UUID) -> bool:
    return db.get(Event, event_id) is not None


def add_claim(db: Session, claim: ExpenseClaim) -> None:
    db.add(claim)


def list_employee_claims(
    db: Session,
    employee_id: UUID,
    *,
    limit: int,
    offset: int,
) -> list[ExpenseClaim]:
    statement = (
        select(ExpenseClaim)
        .where(ExpenseClaim.employee_id == employee_id)
        .order_by(ExpenseClaim.created_at.desc(), ExpenseClaim.id)
        .limit(limit)
        .offset(offset)
    )
    return list(db.scalars(statement))


def get_employee_claim(
    db: Session,
    claim_id: UUID,
    employee_id: UUID,
    *,
    include_expenses: bool = False,
) -> Optional[ExpenseClaim]:
    statement = select(ExpenseClaim).where(
        ExpenseClaim.id == claim_id,
        ExpenseClaim.employee_id == employee_id,
    )
    if include_expenses:
        statement = statement.options(selectinload(ExpenseClaim.expenses))
    return db.scalar(statement)


def get_employee_claim_for_update(
    db: Session,
    claim_id: UUID,
    employee_id: UUID,
) -> Optional[ExpenseClaim]:
    statement = (
        select(ExpenseClaim)
        .where(
            ExpenseClaim.id == claim_id,
            ExpenseClaim.employee_id == employee_id,
        )
        .options(selectinload(ExpenseClaim.expenses))
        .with_for_update(of=ExpenseClaim)
    )
    return db.scalar(statement)


def list_claim_workflow_audit(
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


def get_latest_verification_run(
    db: Session,
    claim_id: UUID,
) -> Optional[VerificationRun]:
    statement = (
        select(VerificationRun)
        .where(VerificationRun.claim_id == claim_id)
        .order_by(VerificationRun.run_number.desc(), VerificationRun.id.desc())
        .limit(1)
    )
    return db.scalar(statement)


def latest_verification_run_number(db: Session, claim_id: UUID) -> int:
    number = db.scalar(
        select(func.coalesce(func.max(VerificationRun.run_number), 0)).where(
            VerificationRun.claim_id == claim_id
        )
    )
    return int(number or 0)


def get_expense_in_claim_for_update(
    db: Session,
    expense_id: UUID,
    claim_id: UUID,
) -> Optional[Expense]:
    statement = (
        select(Expense)
        .where(Expense.id == expense_id, Expense.claim_id == claim_id)
        .with_for_update()
    )
    return db.scalar(statement)


def get_employee_for_update(
    db: Session,
    employee_id: UUID,
) -> Optional[User]:
    return db.scalar(
        select(User).where(User.id == employee_id).with_for_update()
    )


def get_active_manager_for_update(
    db: Session,
    manager_id: UUID,
) -> Optional[User]:
    return db.scalar(
        select(User)
        .where(
            User.id == manager_id,
            User.role == "MANAGER",
            User.is_active.is_(True),
        )
        .with_for_update()
    )
