"""Exception SQLAlchemy model (`exceptions`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4C, 5, 8.5, 8.9, 9.1, and 10.
"""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Optional
import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import UpdatedAtMixin

if TYPE_CHECKING:
    from app.models.expense import Expense
    from app.models.verification_run import VerificationRun


class ExceptionSeverity(str, Enum):
    """Allowed severity levels for `exceptions.severity`."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class ExceptionStatus(str, Enum):
    """Allowed resolution statuses for `exceptions.status`."""

    OPEN = "OPEN"
    UNDER_REVIEW = "UNDER_REVIEW"
    RESOLVED = "RESOLVED"
    WAIVED = "WAIVED"


_VALID_EXCEPTION_SEVERITIES_SQL = ", ".join(
    f"'{severity.value}'" for severity in ExceptionSeverity
)
_VALID_EXCEPTION_STATUSES_SQL = ", ".join(
    f"'{status.value}'" for status in ExceptionStatus
)


class Exception(UpdatedAtMixin, Base):
    """A compliance finding linked to a verification and optionally an expense.

    `expense_id` is nullable for claim-level findings. The service layer verifies
    that a non-null expense belongs to the claim evaluated by the verification run.
    Finding types remain open strings so the system can represent the complete and
    evolving set of verification findings.
    """

    __tablename__ = "exceptions"
    __table_args__ = (
        CheckConstraint(
            f"severity IN ({_VALID_EXCEPTION_SEVERITIES_SQL})",
            name="severity_valid",
        ),
        CheckConstraint(
            f"status IN ({_VALID_EXCEPTION_STATUSES_SQL})",
            name="status_valid",
        ),
        Index(
            "ix_exceptions_verification_run_id",
            "verification_run_id",
        ),
        Index(
            "ix_exceptions_active_status",
            "status",
            postgresql_where=text("status IN ('OPEN', 'UNDER_REVIEW')"),
        ),
        Index(
            "ix_exceptions_expense_id_not_null",
            "expense_id",
            postgresql_where=text("expense_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    verification_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("verification_runs.id", ondelete="RESTRICT"),
        nullable=False,
    )
    expense_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("expenses.id", ondelete="RESTRICT"),
        nullable=True,
    )
    exception_type: Mapped[str] = mapped_column(String(80), nullable=False)
    severity: Mapped[str] = mapped_column(String(30), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default=ExceptionStatus.OPEN.value,
        server_default=text("'OPEN'"),
    )
    resolution_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    verification_run: Mapped[VerificationRun] = relationship(
        "VerificationRun",
        back_populates="exceptions",
    )
    expense: Mapped[Optional[Expense]] = relationship(
        "Expense",
        back_populates="exceptions",
    )

    def __repr__(self) -> str:
        return (
            f"<Exception id={self.id} verification_run_id={self.verification_run_id} "
            f"exception_type={self.exception_type!r} status={self.status!r}>"
        )
