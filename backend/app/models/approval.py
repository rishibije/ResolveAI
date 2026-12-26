"""Approval SQLAlchemy model (`approvals`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4D, 5, 8.6, 8.9, 9.1, 9.2, and 10.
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
    Text,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import UpdatedAtMixin

if TYPE_CHECKING:
    from app.models.approval_history import ApprovalHistory
    from app.models.expense_claim import ExpenseClaim
    from app.models.user import User
    from app.models.verification_run import VerificationRun


class ApprovalStage(str, Enum):
    """Allowed workflow stages for `approvals.approval_stage`."""

    MANAGER = "MANAGER"
    FINANCE = "FINANCE"


class ApprovalStatus(str, Enum):
    """Allowed human decision and workflow statuses for approvals."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    RETURNED_FOR_CLARIFICATION = "RETURNED_FOR_CLARIFICATION"
    CANCELLED = "CANCELLED"


_VALID_APPROVAL_STAGES_SQL = ", ".join(
    f"'{stage.value}'" for stage in ApprovalStage
)
_VALID_APPROVAL_STATUSES_SQL = ", ".join(
    f"'{status.value}'" for status in ApprovalStatus
)


class Approval(UpdatedAtMixin, Base):
    """Human approval task pinned to a claim and its exact verification snapshot.

    Database-enforced invariants:
    - Only one `PENDING` approval per `(claim_id, approval_stage)`.
    - Stage and status values are constrained to the documented sets.
    - `acted_at` is null exactly while the approval remains `PENDING`.
    - All foreign keys use `ON DELETE RESTRICT`.

    Trigger/service invariants (to be implemented outside these model definitions):
    - The approver must not be the employee who owns the claim.
    - The verification run must belong to the referenced claim.
    - Status changes emit an `approval_history` row atomically.
    """

    __tablename__ = "approvals"
    __table_args__ = (
        CheckConstraint(
            f"approval_stage IN ({_VALID_APPROVAL_STAGES_SQL})",
            name="approval_stage_valid",
        ),
        CheckConstraint(
            f"status IN ({_VALID_APPROVAL_STATUSES_SQL})",
            name="status_valid",
        ),
        CheckConstraint(
            "(status = 'PENDING' AND acted_at IS NULL) "
            "OR (status <> 'PENDING' AND acted_at IS NOT NULL)",
            name="acted_at_matches_status",
        ),
        Index(
            "uq_approvals_pending_stage",
            "claim_id",
            "approval_stage",
            unique=True,
            postgresql_where=text("status = 'PENDING'"),
        ),
        Index(
            "ix_approvals_approver_status",
            "approver_id",
            "status",
        ),
        Index(
            "ix_approvals_verification_run_id",
            "verification_run_id",
        ),
        Index(
            "ix_approvals_pending_status",
            "status",
            postgresql_where=text("status = 'PENDING'"),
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
    )
    verification_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("verification_runs.id", ondelete="RESTRICT"),
        nullable=False,
    )
    approver_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    approval_stage: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default=ApprovalStatus.PENDING.value,
        server_default=text("'PENDING'"),
    )
    comments: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    acted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    claim: Mapped[ExpenseClaim] = relationship(
        "ExpenseClaim",
        back_populates="approvals",
    )
    verification_run: Mapped[VerificationRun] = relationship(
        "VerificationRun",
        back_populates="approvals",
    )
    approver: Mapped[User] = relationship(
        "User",
        back_populates="approvals",
        foreign_keys=[approver_id],
    )
    history: Mapped[list[ApprovalHistory]] = relationship(
        "ApprovalHistory",
        back_populates="approval",
    )

    def __repr__(self) -> str:
        return (
            f"<Approval id={self.id} claim_id={self.claim_id} "
            f"approval_stage={self.approval_stage!r} status={self.status!r}>"
        )
