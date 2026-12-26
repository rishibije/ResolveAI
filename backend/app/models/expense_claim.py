"""ExpenseClaim SQLAlchemy model (`expense_claims`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4B, 5, 8.1, 8.9, 9.1, and 10.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING, Optional
import uuid

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Uuid,
    desc,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import UpdatedAtMixin

if TYPE_CHECKING:
    from app.models.event import Event
    from app.models.reimbursement import Reimbursement
    from app.models.expense import Expense
    from app.models.approval import Approval
    from app.models.user import User
    from app.models.verification_run import VerificationRun


class FundingType(str, Enum):
    """Allowed funding models for `expense_claims.funding_type`."""

    COMPANY_ADVANCE = "COMPANY_ADVANCE"
    PERSONAL = "PERSONAL"


class ClaimStatus(str, Enum):
    """Allowed lifecycle statuses for `expense_claims.status`."""

    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    PROCESSING = "PROCESSING"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    PARTIALLY_APPROVED = "PARTIALLY_APPROVED"
    PAID = "PAID"
    CLOSED = "CLOSED"


_VALID_FUNDING_TYPES_SQL = ", ".join(f"'{ft.value}'" for ft in FundingType)
_VALID_CLAIM_STATUSES_SQL = ", ".join(f"'{st.value}'" for st in ClaimStatus)


class ExpenseClaim(UpdatedAtMixin, Base):
    """Header record grouping one or more expenses submitted under a single funding type.

    Database-enforced invariants:
    - Unique `claim_number` (`uq_expense_claims_claim_number`).
    - Allowed `funding_type` and `status` values enforced via `CHECK`.
    - `COMPANY_ADVANCE` claims require a non-null `event_id`
      (`ck_expense_claims_company_advance_requires_event`).
    - Non-`DRAFT` claims require a non-null `submitted_at`
      (`ck_expense_claims_submitted_at_required`).
    - `currency` matches ISO 4217 uppercase 3-letter format (`^[A-Z]{3}$`).
    - `employee_id` and `event_id` FKs use `ON DELETE RESTRICT`.

    Trigger/migration-layer invariants (added with Alembic migrations, not yet created):
    - `employee_id` immutability after creation (`BEFORE UPDATE OF employee_id` trigger).
    - `updated_at` maintenance on raw SQL updates (`BEFORE UPDATE` trigger).

    Service-layer invariants (NOT enforceable by simple PostgreSQL CHECK constraints):
    - Submitted claims must contain at least one `expenses` row.
    - `currency` must be a valid ISO 4217 code and match all child `expenses` and any
      reconciled `employee_advances` (MVP single-currency rule).
    - Original `submitted_at` must be preserved when resubmitting after clarification.
    """

    __tablename__ = "expense_claims"
    __table_args__ = (
        CheckConstraint(
            f"funding_type IN ({_VALID_FUNDING_TYPES_SQL})",
            name="funding_type_valid",
        ),
        CheckConstraint(
            f"status IN ({_VALID_CLAIM_STATUSES_SQL})",
            name="status_valid",
        ),
        CheckConstraint(
            "funding_type <> 'COMPANY_ADVANCE' OR event_id IS NOT NULL",
            name="company_advance_requires_event",
        ),
        CheckConstraint(
            "status = 'DRAFT' OR submitted_at IS NOT NULL",
            name="submitted_at_required",
        ),
        CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="currency_format",
        ),
        Index(
            "ix_expense_claims_employee_status_submitted",
            "employee_id",
            "status",
            desc("submitted_at"),
        ),
        Index(
            "ix_expense_claims_active_status",
            "status",
            postgresql_where=text("status NOT IN ('CLOSED', 'PAID', 'REJECTED')"),
        ),
        Index(
            "ix_expense_claims_submitted_at_not_null",
            "submitted_at",
            postgresql_where=text("submitted_at IS NOT NULL"),
        ),
        Index(
            "ix_expense_claims_event_id_not_null",
            "event_id",
            postgresql_where=text("event_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    claim_number: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    employee_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    event_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("events.id", ondelete="RESTRICT"),
        nullable=True,
    )
    funding_type: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default=ClaimStatus.DRAFT.value,
        server_default=text("'DRAFT'"),
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    # Relationships
    employee: Mapped[User] = relationship(
        "User",
        back_populates="expense_claims",
    )
    event: Mapped[Optional[Event]] = relationship(
        "Event",
        back_populates="expense_claims",
    )
    expenses: Mapped[list[Expense]] = relationship(
        "Expense",
        back_populates="claim",
    )
    verification_runs: Mapped[list[VerificationRun]] = relationship(
        "VerificationRun",
        back_populates="claim",
    )
    approvals: Mapped[list[Approval]] = relationship(
        "Approval",
        back_populates="claim",
    )
    reimbursement: Mapped[Optional[Reimbursement]] = relationship(
        "Reimbursement",
        back_populates="claim",
    )

    def __repr__(self) -> str:
        return (
            f"<ExpenseClaim id={self.id} claim_number={self.claim_number!r} "
            f"funding_type={self.funding_type!r} status={self.status!r}>"
        )
