from typing import Optional
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.expense import Expense
from app.models.expense_claim import ExpenseClaim
from app.models.policy import Policy
from app.models.policy_version import PolicyVersion, PolicyVersionStatus
from app.models.verification_run import VerificationRun
from app.services.compliance_engine import (
    DEMO_POLICY_NAME,
    DEMO_POLICY_VERSION_NUMBER,
)


def get_owned_claim_for_update(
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
        .options(
            selectinload(ExpenseClaim.expenses).selectinload(Expense.receipts)
        )
        .with_for_update()
    )
    return db.scalar(statement)


def get_demo_policy_version(db: Session) -> Optional[PolicyVersion]:
    statement = (
        select(PolicyVersion)
        .join(Policy)
        .where(
            Policy.policy_name == DEMO_POLICY_NAME,
            Policy.is_active.is_(False),
            PolicyVersion.version_number == DEMO_POLICY_VERSION_NUMBER,
            PolicyVersion.status == PolicyVersionStatus.DRAFT.value,
        )
        .options(
            joinedload(PolicyVersion.policy),
            selectinload(PolicyVersion.rules),
        )
    )
    return db.scalar(statement)


def next_run_number(db: Session, claim_id: UUID) -> int:
    current_max = db.scalar(
        select(func.coalesce(func.max(VerificationRun.run_number), 0)).where(
            VerificationRun.claim_id == claim_id
        )
    )
    return int(current_max or 0) + 1
