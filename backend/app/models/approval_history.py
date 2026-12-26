"""ApprovalHistory SQLAlchemy model (`approval_history`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4D, 5, 8.6, 9.1, 9.2, and 10.
"""

from __future__ import annotations

from datetime import datetime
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
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.approval import _VALID_APPROVAL_STATUSES_SQL

if TYPE_CHECKING:
    from app.models.approval import Approval
    from app.models.user import User


class ApprovalHistory(Base):
    """Append-only record of a human-triggered approval status transition.

    Trigger/role-layer invariant (added with Alembic migrations, not yet created):
    runtime access is restricted to `INSERT` and `SELECT`, with database triggers
    blocking updates and deletes.
    """

    __tablename__ = "approval_history"
    __table_args__ = (
        CheckConstraint(
            f"new_status IN ({_VALID_APPROVAL_STATUSES_SQL})",
            name="new_status_valid",
        ),
        CheckConstraint(
            "previous_status IS NULL OR "
            f"previous_status IN ({_VALID_APPROVAL_STATUSES_SQL})",
            name="previous_status_valid",
        ),
        Index(
            "ix_approval_history_approval_id_created_at",
            "approval_id",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    approval_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("approvals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    previous_status: Mapped[Optional[str]] = mapped_column(
        String(40),
        nullable=True,
    )
    new_status: Mapped[str] = mapped_column(String(40), nullable=False)
    changed_by: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    comments: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    approval: Mapped[Approval] = relationship(
        "Approval",
        back_populates="history",
    )
    changed_by_user: Mapped[User] = relationship(
        "User",
        back_populates="approval_history",
        foreign_keys=[changed_by],
    )

    def __repr__(self) -> str:
        return (
            f"<ApprovalHistory id={self.id} approval_id={self.approval_id} "
            f"new_status={self.new_status!r}>"
        )
