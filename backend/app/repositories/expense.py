"""Database writes for expense line items."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.expense import Expense


def add_expense(db: Session, expense: Expense) -> None:
    db.add(expense)


def get_expense_in_claim(
    db: Session,
    expense_id: UUID,
    claim_id: UUID,
) -> Expense | None:
    return db.scalar(
        select(Expense).where(
            Expense.id == expense_id,
            Expense.claim_id == claim_id,
        )
    )
