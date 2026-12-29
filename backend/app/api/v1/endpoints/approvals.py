"""Manager-only human approval endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies import require_roles
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.approval import (
    ApprovalDecisionRead,
    ApprovalDecisionRequest,
    ApprovalPendingRead,
    ApprovalReviewRead,
)
from app.services.approval import (
    decide_manager_approval,
    get_claim_review,
    list_pending_approvals,
)

router = APIRouter(prefix="/approvals", tags=["approvals"])
DatabaseSession = Annotated[Session, Depends(get_db)]
Manager = Annotated[User, Depends(require_roles(UserRole.MANAGER))]


@router.get("/pending", response_model=list[ApprovalPendingRead])
def get_pending_approvals(
    db: DatabaseSession,
    manager: Manager,
) -> list[ApprovalPendingRead]:
    return list_pending_approvals(db, manager)


@router.get("/{claim_id}", response_model=ApprovalReviewRead)
def get_approval_review(
    claim_id: UUID,
    db: DatabaseSession,
    manager: Manager,
) -> ApprovalReviewRead:
    return get_claim_review(db, manager, claim_id)


@router.post(
    "/{claim_id}/decision",
    response_model=ApprovalDecisionRead,
)
def post_approval_decision(
    claim_id: UUID,
    payload: ApprovalDecisionRequest,
    db: DatabaseSession,
    manager: Manager,
) -> ApprovalDecisionRead:
    return decide_manager_approval(db, manager, claim_id, payload)
