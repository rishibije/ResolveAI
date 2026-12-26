"""AuditLog SQLAlchemy model (`audit_logs`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4E, 5, 9.2, 10, and 11.1.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Optional
import uuid

from sqlalchemy import DateTime, ForeignKey, Index, String, Uuid, desc, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.user import User


class AuditLog(Base):
    """Append-only chronological record of platform security and business events.

    Action and entity names remain open strings because the design provides examples
    rather than closed value sets. Database immutability and runtime insert/select-only
    permissions are migration-layer protections not installed by this model.
    """

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index(
            "ix_audit_logs_entity_type_entity_id_created_at",
            "entity_type",
            "entity_id",
            desc("created_at"),
        ),
        Index(
            "ix_audit_logs_actor_id_created_at_not_null",
            "actor_id",
            desc("created_at"),
            postgresql_where=text("actor_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    old_values: Mapped[Optional[dict[str, Any]]] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )
    new_values: Mapped[Optional[dict[str, Any]]] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    actor: Mapped[Optional[User]] = relationship(
        "User",
        back_populates="audit_logs",
    )

    def __repr__(self) -> str:
        return (
            f"<AuditLog id={self.id} actor_id={self.actor_id} "
            f"entity_type={self.entity_type!r} action={self.action!r}>"
        )
