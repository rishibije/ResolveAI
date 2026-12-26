"""Reimbursement SQLAlchemy model (`reimbursements`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4D, 5, 7.2, 8.8, 8.9, 9.1, and 10.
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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import UpdatedAtMixin

if TYPE_CHECKING:
    from app.models.expense_claim import ExpenseClaim
    from app.models.user import User


class ReimbursementType(str, Enum):
    """Allowed funding-specific reimbursement types."""

    STANDARD_PERSONAL = "STANDARD_PERSONAL"
    ADVANCE_EXCESS = "ADVANCE_EXCESS"


class ReimbursementStatus(str, Enum):
    """Allowed payout lifecycle statuses for reimbursements."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    PROCESSING = "PROCESSING"
    PARTIALLY_PAID = "PARTIALLY_PAID"
    PAID = "PAID"
    FAILED = "FAILED"


_VALID_REIMBURSEMENT_TYPES_SQL = ", ".join(
    f"'{reimbursement_type.value}'" for reimbursement_type in ReimbursementType
)
_VALID_REIMBURSEMENT_STATUSES_SQL = ", ".join(
    f"'{status.value}'" for status in ReimbursementStatus
)
_ACTIVE_REIMBURSEMENT_STATUSES_SQL = ", ".join(
    f"'{status.value}'"
    for status in ReimbursementStatus
    if status is not ReimbursementStatus.PAID
)


class Reimbursement(UpdatedAtMixin, Base):
    """One human-approved payout record per expense claim.

    `approved_amount` is the human-approved payable, not a policy-derived estimate.
    The default `PENDING` payout status ensures it is not represented as a released
    payment before the human approval workflow has completed.
    """

    __tablename__ = "reimbursements"
    __table_args__ = (
        CheckConstraint(
            f"reimbursement_type IN ({_VALID_REIMBURSEMENT_TYPES_SQL})",
            name="reimbursement_type_valid",
        ),
        CheckConstraint(
            f"status IN ({_VALID_REIMBURSEMENT_STATUSES_SQL})",
            name="status_valid",
        ),
        CheckConstraint(
            "approved_amount > 0 AND paid_amount >= 0 AND paid_amount <= approved_amount",
            name="amounts_within_bounds",
        ),
        CheckConstraint(
            "(status IN ('PENDING', 'APPROVED') AND paid_amount = 0.00 AND paid_at IS NULL) "
            "OR (status = 'PARTIALLY_PAID' AND paid_amount > 0.00 "
            "AND paid_amount < approved_amount AND paid_at IS NOT NULL) "
            "OR (status = 'PAID' AND paid_amount = approved_amount AND paid_at IS NOT NULL) "
            "OR (status IN ('PROCESSING', 'FAILED') AND paid_amount >= 0.00 "
            "AND paid_amount <= approved_amount)",
            name="status_matches_payment",
        ),
        Index(
            "ix_reimbursements_employee_id",
            "employee_id",
        ),
        Index(
            "ix_reimbursements_active_status",
            "status",
            postgresql_where=text(f"status IN ({_ACTIVE_REIMBURSEMENT_STATUSES_SQL})"),
        ),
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
        unique=True,
    )
    employee_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reimbursement_type: Mapped[str] = mapped_column(String(30), nullable=False)
    approved_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    paid_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default=text("0.00"),
    )
    status: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default=ReimbursementStatus.PENDING.value,
        server_default=text("'PENDING'"),
    )
    payment_reference: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    paid_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    claim: Mapped[ExpenseClaim] = relationship(
        "ExpenseClaim",
        back_populates="reimbursement",
    )
    employee: Mapped[User] = relationship(
        "User",
        back_populates="reimbursements",
    )

    def __repr__(self) -> str:
        return (
            f"<Reimbursement id={self.id} claim_id={self.claim_id} "
            f"reimbursement_type={self.reimbursement_type!r} status={self.status!r}>"
        )
