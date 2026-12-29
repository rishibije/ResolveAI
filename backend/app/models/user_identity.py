"""External OIDC identity mapping (`user_identities`)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
import uuid

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.user import User


class UserIdentity(Base):
    """Map one issuer/subject pair to one authoritative ResolveAI user."""

    __tablename__ = "user_identities"
    __table_args__ = (
        UniqueConstraint(
            "issuer",
            "subject",
            name="uq_user_identities_issuer_subject",
        ),
        UniqueConstraint(
            "user_id",
            "issuer",
            name="uq_user_identities_user_id_issuer",
        ),
        CheckConstraint(
            "issuer ~ '[^[:space:]]'",
            name="issuer_not_blank",
        ),
        CheckConstraint(
            "subject ~ '[^[:space:]]'",
            name="subject_not_blank",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    issuer: Mapped[str] = mapped_column(String(255), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    user: Mapped[User] = relationship(
        "User",
        back_populates="identities",
    )

    def __repr__(self) -> str:
        return (
            f"<UserIdentity id={self.id} user_id={self.user_id} "
            f"issuer={self.issuer!r}>"
        )
