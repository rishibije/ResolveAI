"""Expense claim and nested expense endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from app.api.dependencies import require_roles
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.expense import ExpenseCreate, ExpenseRead, ExpenseUpdate
from app.schemas.expense_claim import (
    ClarificationResponseRequest,
    ClaimWorkflowHistoryRead,
    ExpenseClaimCreate,
    ExpenseClaimDetail,
    ExpenseClaimRead,
)
from app.schemas.receipt import ReceiptUploadResponse
from app.schemas.verification import VerificationRequest, VerificationResponse
from app.services import expense as expense_service
from app.services import expense_claim as claim_service
from app.services import receipt as receipt_service
from app.services import verification as verification_service

router = APIRouter(prefix="/expense-claims", tags=["Expense claims"])
DatabaseSession = Annotated[Session, Depends(get_db)]
Employee = Annotated[User, Depends(require_roles(UserRole.EMPLOYEE))]


@router.post(
    "",
    response_model=ExpenseClaimRead,
    status_code=status.HTTP_201_CREATED,
)
def create_expense_claim(
    payload: ExpenseClaimCreate,
    db: DatabaseSession,
    employee: Employee,
) -> ExpenseClaimRead:
    return claim_service.create_claim(db, employee, payload)


@router.get("", response_model=list[ExpenseClaimRead])
def list_expense_claims(
    db: DatabaseSession,
    employee: Employee,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[ExpenseClaimRead]:
    return claim_service.list_claims(
        db,
        employee,
        limit=limit,
        offset=offset,
    )


@router.get("/{claim_id}", response_model=ExpenseClaimDetail)
def get_expense_claim(
    claim_id: UUID,
    db: DatabaseSession,
    employee: Employee,
) -> ExpenseClaimDetail:
    return claim_service.get_claim_detail(db, employee, claim_id)


@router.post("/{claim_id}/submit", response_model=ExpenseClaimRead)
def submit_expense_claim(
    claim_id: UUID,
    db: DatabaseSession,
    employee: Employee,
) -> ExpenseClaimRead:
    return claim_service.submit_claim(db, employee, claim_id)


@router.post("/{claim_id}/route-to-manager", response_model=ExpenseClaimRead)
def route_expense_claim_to_manager(
    claim_id: UUID,
    db: DatabaseSession,
    employee: Employee,
) -> ExpenseClaimRead:
    return claim_service.route_submitted_claim(db, employee, claim_id)


@router.post(
    "/{claim_id}/clarification-response",
    response_model=ClaimWorkflowHistoryRead,
    status_code=status.HTTP_201_CREATED,
)
def respond_to_claim_clarification(
    claim_id: UUID,
    payload: ClarificationResponseRequest,
    db: DatabaseSession,
    employee: Employee,
) -> ClaimWorkflowHistoryRead:
    return claim_service.respond_to_clarification(
        db,
        employee,
        claim_id,
        payload,
    )


@router.post("/{claim_id}/resubmit", response_model=ExpenseClaimRead)
def resubmit_expense_claim(
    claim_id: UUID,
    db: DatabaseSession,
    employee: Employee,
) -> ExpenseClaimRead:
    return claim_service.resubmit_claim(db, employee, claim_id)


@router.post(
    "/{claim_id}/expenses",
    response_model=ExpenseRead,
    status_code=status.HTTP_201_CREATED,
)
def create_claim_expense(
    claim_id: UUID,
    payload: ExpenseCreate,
    db: DatabaseSession,
    employee: Employee,
) -> ExpenseRead:
    return expense_service.add_expense(db, employee, claim_id, payload)


@router.patch(
    "/{claim_id}/expenses/{expense_id}",
    response_model=ExpenseRead,
)
def update_claim_expense(
    claim_id: UUID,
    expense_id: UUID,
    payload: ExpenseUpdate,
    db: DatabaseSession,
    employee: Employee,
) -> ExpenseRead:
    return expense_service.update_expense(
        db,
        employee,
        claim_id,
        expense_id,
        payload,
    )


@router.post(
    "/{claim_id}/receipts",
    response_model=ReceiptUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_claim_receipt(
    claim_id: UUID,
    expense_id: Annotated[UUID, Form()],
    file: Annotated[UploadFile, File()],
    db: DatabaseSession,
    employee: Employee,
) -> ReceiptUploadResponse:
    return await receipt_service.upload_receipt(
        db,
        employee,
        claim_id,
        expense_id,
        file,
    )


@router.post(
    "/{claim_id}/verify",
    response_model=VerificationResponse,
    status_code=status.HTTP_201_CREATED,
)
def verify_expense_claim(
    claim_id: UUID,
    payload: VerificationRequest,
    db: DatabaseSession,
    employee: Employee,
) -> VerificationResponse:
    if payload.model_fields_set:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Verification accepts no client-supplied policy data.",
        )
    return verification_service.verify_claim(db, employee, claim_id)
