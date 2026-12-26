"""VerificationRun SQLAlchemy model (`verification_runs`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4C, 5, 8.4, 9.1, 9.2, and 10.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING, Any
import uuid

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.expense_claim import ExpenseClaim
    from app.models.exception import Exception
    from app.models.policy_version import PolicyVersion
    from app.models.approval import Approval


class VerificationStatus(str, Enum):
    """Allowed aggregate outcomes for `verification_runs.overall_status`."""

    PASSED = "PASSED"
    WARNING = "WARNING"
    FAILED = "FAILED"
    NEEDS_REVIEW = "NEEDS_REVIEW"


_VALID_VERIFICATION_STATUSES_SQL = ", ".join(
    f"'{status.value}'" for status in VerificationStatus
)


class VerificationRun(Base):
    """Append-only policy-verification result pinned to a claim and policy version.

    Database-enforced invariants:
    - Unique `(claim_id, run_number)` and positive run numbers.
    - `overall_status` constrained to the documented verification outcomes.
    - Claim and policy-version foreign keys use `ON DELETE RESTRICT`.

    Trigger/role-layer invariant (added with Alembic migrations, not yet created):
    - Append-only immutability via `BEFORE UPDATE OR DELETE` trigger and runtime
      role grants restricted to `INSERT` and `SELECT`.
    """

    __tablename__ = "verification_runs"
    __table_args__ = (
        UniqueConstraint(
            "claim_id",
            "run_number",
            name="uq_verification_runs_claim_id_run_number",
        ),
        CheckConstraint(
            "run_number > 0",
            name="run_number_positive",
        ),
        CheckConstraint(
            f"overall_status IN ({_VALID_VERIFICATION_STATUSES_SQL})",
            name="overall_status_valid",
        ),
        Index(
            "ix_verification_runs_policy_version_id",
            "policy_version_id",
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
    policy_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("policy_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    run_number: Mapped[int] = mapped_column(Integer, nullable=False)
    overall_status: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
    )
    results_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    claim: Mapped[ExpenseClaim] = relationship(
        "ExpenseClaim",
        back_populates="verification_runs",
    )
    policy_version: Mapped[PolicyVersion] = relationship(
        "PolicyVersion",
        back_populates="verification_runs",
    )
    exceptions: Mapped[list[Exception]] = relationship(
        "Exception",
        back_populates="verification_run",
    )
    approvals: Mapped[list[Approval]] = relationship(
        "Approval",
        back_populates="verification_run",
    )

    def __repr__(self) -> str:
        return (
            f"<VerificationRun id={self.id} claim_id={self.claim_id} "
            f"run_number={self.run_number} overall_status={self.overall_status!r}>"
        )
