"""Business rules for expenses attached to employee-owned claims."""

import re
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.expense import Expense
from app.models.expense import ExpenseApprovalStatus
from app.models.expense_claim import ClaimStatus
from app.models.user import User
from app.repositories import expense as expense_repository, expense_claim as claim_repository
from app.schemas.expense import ExpenseCreate, ExpenseUpdate

EDITABLE_CLAIM_STATUSES = {
    ClaimStatus.DRAFT.value,
    ClaimStatus.NEEDS_CLARIFICATION.value,
}


def add_expense(
    db: Session,
    employee: User,
    claim_id: UUID,
    payload: ExpenseCreate,
) -> Expense:
    try:
        claim = claim_repository.get_employee_claim_for_update(
            db,
            claim_id,
            employee.id,
        )
        if claim is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="The expense claim was not found.",
            )
        if claim.status not in EDITABLE_CLAIM_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Expenses can be added only to editable claims.",
            )
        if payload.amount <= 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Expense amount must be positive.",
            )
        if re.fullmatch(r"[A-Z]{3}", payload.currency) is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Currency must be an uppercase three-letter code.",
            )
        if payload.currency != claim.currency:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Expense currency must match the claim currency.",
            )

        expense = Expense(
            claim_id=claim.id,
            category=payload.category,
            vendor_name=payload.vendor_name,
            amount=payload.amount,
            currency=payload.currency,
            transaction_date=payload.transaction_date,
            description=payload.description,
            payment_method=payload.payment_method,
            tax_amount=payload.tax_amount,
            invoice_number=payload.invoice_number,
        )
        expense_repository.add_expense(db, expense)
        db.flush()
        db.add(
            AuditLog(
                actor_id=employee.id,
                entity_type="expense_claim",
                entity_id=claim.id,
                action="EXPENSE_ADDED",
                new_values={
                    "expense_id": str(expense.id),
                    "category": expense.category,
                    "amount": str(expense.amount),
                    "currency": expense.currency,
                    "verification_run_number_at_edit":
                        claim_repository.latest_verification_run_number(db, claim.id),
                },
            )
        )
        db.commit()
        db.refresh(expense)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The expense conflicts with a database rule.",
        ) from None
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The expense could not be saved.",
        ) from None
    return expense


def update_expense(
    db: Session,
    employee: User,
    claim_id: UUID,
    expense_id: UUID,
    payload: ExpenseUpdate,
) -> Expense:
    if not payload.model_fields_set:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one expense field must be provided.",
        )
    try:
        claim = claim_repository.get_employee_claim_for_update(
            db,
            claim_id,
            employee.id,
        )
        if claim is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="The expense claim was not found.",
            )
        if claim.status not in EDITABLE_CLAIM_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Expenses can be changed only on draft or clarification claims.",
            )
        expense = claim_repository.get_expense_in_claim_for_update(
            db,
            expense_id,
            claim.id,
        )
        if expense is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="The expense was not found in this claim.",
            )

        updates = payload.model_dump(exclude_unset=True)
        for field in ("category", "vendor_name", "amount", "currency", "transaction_date", "tax_amount"):
            if field in updates and updates[field] is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"{field} cannot be null.",
                )
        if updates.get("currency", expense.currency) != claim.currency:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Expense currency must match the claim currency.",
            )
        next_amount = updates.get("amount", expense.amount)
        next_tax = updates.get("tax_amount", expense.tax_amount)
        if next_tax > next_amount:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Tax amount cannot exceed the expense amount.",
            )

        old_values = {
            field: _audit_value(getattr(expense, field))
            for field in updates
        }
        for field, value in updates.items():
            setattr(expense, field, value)
        expense.approval_status = ExpenseApprovalStatus.PENDING.value
        expense.approved_amount = None
        expense.review_note = None
        db.add(
            AuditLog(
                actor_id=employee.id,
                entity_type="expense_claim",
                entity_id=claim.id,
                action="EXPENSE_UPDATED",
                old_values={"expense_id": str(expense.id), "fields": old_values},
                new_values={
                    "expense_id": str(expense.id),
                    "fields": {
                        field: _audit_value(getattr(expense, field))
                        for field in updates
                    },
                    "verification_run_number_at_edit":
                        claim_repository.latest_verification_run_number(db, claim.id),
                },
            )
        )
        db.commit()
        db.refresh(expense)
        return expense
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The expense conflicts with a database rule.",
        ) from None
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The expense could not be saved.",
        ) from None


def _audit_value(value: object) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else (
        str(value) if value is not None else None
    )
