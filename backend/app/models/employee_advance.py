"""EmployeeAdvance SQLAlchemy model (`employee_advances`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4D, 5, 7.1, 8.7, 9.1, and 10.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING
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
from app.db.mixins import UpdatedAtMixin

if TYPE_CHECKING:
    from app.models.advance_transaction import AdvanceTransaction
    from app.models.event import Event
    from app.models.user import User


class EmployeeAdvanceStatus(str, Enum):
    """Allowed lifecycle statuses for `employee_advances.status`."""

    ACTIVE = "ACTIVE"
    RECONCILIATION_PENDING = "RECONCILIATION_PENDING"
    SETTLED = "SETTLED"
    CANCELLED = "CANCELLED"


_VALID_EMPLOYEE_ADVANCE_STATUSES_SQL = ", ".join(
    f"'{status.value}'" for status in EmployeeAdvanceStatus
)


class EmployeeAdvance(UpdatedAtMixin, Base):
    """Company advance account with initial funding held in `allocated_amount`.

    Ledger transactions represent only movements after allocation; no `ALLOCATION`
    transaction is created or accepted. The balance is derived from the initial
    amount plus `TOP_UP` and `ADJUSTMENT_CREDIT`, less deductions, returns, and
    `ADJUSTMENT_DEBIT` movements.
    """

    __tablename__ = "employee_advances"
    __table_args__ = (
        CheckConstraint(
            "allocated_amount > 0",
            name="allocated_amount_positive",
        ),
        CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="currency_format",
        ),
        CheckConstraint(
            f"status IN ({_VALID_EMPLOYEE_ADVANCE_STATUSES_SQL})",
            name="status_valid",
        ),
        Index(
            "ix_employee_advances_employee_id_event_id",
            "employee_id",
            "event_id",
        ),
        Index(
            "ix_employee_advances_event_id",
            "event_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    employee_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("events.id", ondelete="RESTRICT"),
        nullable=False,
    )
    allocated_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    allocated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    status: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default=EmployeeAdvanceStatus.ACTIVE.value,
        server_default=text("'ACTIVE'"),
    )

    employee: Mapped[User] = relationship(
        "User",
        back_populates="employee_advances",
    )
    event: Mapped[Event] = relationship(
        "Event",
        back_populates="employee_advances",
    )
    transactions: Mapped[list[AdvanceTransaction]] = relationship(
        "AdvanceTransaction",
        back_populates="advance",
    )

    def __repr__(self) -> str:
        return (
            f"<EmployeeAdvance id={self.id} employee_id={self.employee_id} "
            f"event_id={self.event_id} status={self.status!r}>"
        )
