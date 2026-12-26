"""Expense SQLAlchemy model (`expenses`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4B, 5, 8.2, 9.1, and 10.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING, Optional
import uuid

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import UpdatedAtMixin

if TYPE_CHECKING:
    from app.models.expense_claim import ExpenseClaim
    from app.models.exception import Exception
    from app.models.advance_transaction import AdvanceTransaction
    from app.models.receipt import Receipt


class ExpenseApprovalStatus(str, Enum):
    """Allowed line-item approval statuses for `expenses.approval_status`."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    PARTIALLY_APPROVED = "PARTIALLY_APPROVED"


_VALID_EXPENSE_APPROVAL_STATUSES_SQL = ", ".join(
    f"'{st.value}'" for st in ExpenseApprovalStatus
)


class Expense(UpdatedAtMixin, Base):
    """Individual employee-confirmed expense line item and line-level approval outcome.

    Database-enforced invariants:
    - `amount` is tax-inclusive total paid and must be strictly positive (`amount > 0`).
    - `tax_amount` must satisfy `0.00 <= tax_amount <= amount`.
    - `currency` matches ISO 4217 uppercase 3-letter format (`^[A-Z]{3}$`).
    - `approval_status` constrained to `PENDING`, `APPROVED`, `REJECTED`, `PARTIALLY_APPROVED`.
    - `approved_amount` aligns strictly with `approval_status`
      (`NULL` when `PENDING`, `= amount` when `APPROVED`, `= 0.00` when `REJECTED`,
      `0.00 < approved_amount < amount` when `PARTIALLY_APPROVED`).
    - `claim_id` FK uses `ON DELETE RESTRICT`.

    Service-layer invariants (NOT enforceable by simple PostgreSQL CHECK constraints):
    - `expenses.currency` must equal parent `expense_claims.currency` (MVP single currency).
    - Edits (including overriding auto-detected `category`) are allowed only when parent
      claim status is `DRAFT` or `NEEDS_CLARIFICATION`.
    - On resubmission from `NEEDS_CLARIFICATION`, edited items reset to `PENDING` / `NULL`.
    - Zero attached `receipts` is permitted at submission but flagged during verification.
    - Individual approval decisions must be emitted to `audit_logs` (`EXPENSE_DECIDED`).

    Note: `docs/DATABASE_DESIGN.md` does not define a closed enum for `category` or
    `payment_method`, so neither column has a restrictive CHECK constraint.
    `expenses` does not include `created_at` per Section 4B.
    """

    __tablename__ = "expenses"
    __table_args__ = (
        CheckConstraint(
            "amount > 0",
            name="amount_positive",
        ),
        CheckConstraint(
            "tax_amount >= 0 AND tax_amount <= amount",
            name="tax_amount_within_amount",
        ),
        CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="currency_format",
        ),
        CheckConstraint(
            f"approval_status IN ({_VALID_EXPENSE_APPROVAL_STATUSES_SQL})",
            name="approval_status_valid",
        ),
        CheckConstraint(
            "(approval_status = 'PENDING' AND approved_amount IS NULL) "
            "OR (approval_status = 'APPROVED' AND approved_amount IS NOT NULL AND approved_amount = amount) "
            "OR (approval_status = 'REJECTED' AND approved_amount IS NOT NULL AND approved_amount = 0.00) "
            "OR (approval_status = 'PARTIALLY_APPROVED' AND approved_amount IS NOT NULL "
            "AND approved_amount > 0 AND approved_amount < amount)",
            name="approved_amount_matches_status",
        ),
        Index("ix_expenses_claim_id_category", "claim_id", "category"),
        Index("ix_expenses_transaction_date", "transaction_date"),
        Index("ix_expenses_category", "category"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    claim_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("expense_claims.id", ondelete="RESTRICT"),
        nullable=False,
    )
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    vendor_name: Mapped[str] = mapped_column(String(200), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    transaction_date: Mapped[date] = mapped_column(Date, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    payment_method: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default=text("0.00"),
    )
    invoice_number: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    approval_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default=ExpenseApprovalStatus.PENDING.value,
        server_default=text("'PENDING'"),
    )
    approved_amount: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2),
        nullable=True,
    )
    review_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Relationships
    claim: Mapped[ExpenseClaim] = relationship(
        "ExpenseClaim",
        back_populates="expenses",
    )
    receipts: Mapped[list[Receipt]] = relationship(
        "Receipt",
        back_populates="expense",
    )
    exceptions: Mapped[list[Exception]] = relationship(
        "Exception",
        back_populates="expense",
    )
    advance_transactions: Mapped[list[AdvanceTransaction]] = relationship(
        "AdvanceTransaction",
        back_populates="expense",
    )

    def __repr__(self) -> str:
        return (
            f"<Expense id={self.id} claim_id={self.claim_id} "
            f"amount={self.amount} approval_status={self.approval_status!r}>"
        )
