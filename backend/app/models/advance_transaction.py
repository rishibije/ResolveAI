"""AdvanceTransaction SQLAlchemy model (`advance_transactions`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4D, 5, 7.1, 8.9, 9.1, 9.2, and 10.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING, Optional
import uuid

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.employee_advance import EmployeeAdvance
    from app.models.expense import Expense


class AdvanceTransactionType(str, Enum):
    """Allowed post-allocation advance ledger movements."""

    EXPENSE_DEDUCTION = "EXPENSE_DEDUCTION"
    RETURN_FROM_EMPLOYEE = "RETURN_FROM_EMPLOYEE"
    TOP_UP = "TOP_UP"
    ADJUSTMENT_CREDIT = "ADJUSTMENT_CREDIT"
    ADJUSTMENT_DEBIT = "ADJUSTMENT_DEBIT"


_VALID_ADVANCE_TRANSACTION_TYPES_SQL = ", ".join(
    f"'{transaction_type.value}'" for transaction_type in AdvanceTransactionType
)


class AdvanceTransaction(Base):
    """Append-only financial movement recorded after an advance's initial allocation.

    PostgreSQL immutability triggers and runtime role restrictions are migration-layer
    protections and are not installed by this model definition.
    """

    __tablename__ = "advance_transactions"
    __table_args__ = (
        CheckConstraint(
            f"transaction_type IN ({_VALID_ADVANCE_TRANSACTION_TYPES_SQL})",
            name="transaction_type_valid",
        ),
        CheckConstraint(
            "amount > 0",
            name="amount_positive",
        ),
        CheckConstraint(
            "transaction_type <> 'EXPENSE_DEDUCTION' OR expense_id IS NOT NULL",
            name="expense_deduction_requires_expense",
        ),
        Index(
            "ix_advance_transactions_advance_id_created_at",
            "advance_id",
            "created_at",
        ),
        Index(
            "uq_advance_tx_expense_deduction",
            "expense_id",
            unique=True,
            postgresql_where=text(
                "expense_id IS NOT NULL AND transaction_type = 'EXPENSE_DEDUCTION'"
            ),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    advance_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("employee_advances.id", ondelete="RESTRICT"),
        nullable=False,
    )
    expense_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("expenses.id", ondelete="RESTRICT"),
        nullable=True,
    )
    transaction_type: Mapped[str] = mapped_column(String(40), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    reference: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    advance: Mapped[EmployeeAdvance] = relationship(
        "EmployeeAdvance",
        back_populates="transactions",
    )
    expense: Mapped[Optional[Expense]] = relationship(
        "Expense",
        back_populates="advance_transactions",
    )

    def __repr__(self) -> str:
        return (
            f"<AdvanceTransaction id={self.id} advance_id={self.advance_id} "
            f"transaction_type={self.transaction_type!r} amount={self.amount}>"
        )
