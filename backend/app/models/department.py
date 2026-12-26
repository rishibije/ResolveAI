"""Department SQLAlchemy model (`departments`).

Source of truth: docs/DATABASE_DESIGN.md Section 4A.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
import uuid

from sqlalchemy import String, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.user import User


class Department(Base):
    """Organizational department used for reporting, cost attribution, and policy scoping.

    Note: Per docs/DATABASE_DESIGN.md, `departments` does not include `updated_at`.
    """

    __tablename__ = "departments"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    code: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)

    # Relationships
    users: Mapped[list[User]] = relationship(
        "User",
        back_populates="department",
    )

    def __repr__(self) -> str:
        return f"<Department id={self.id} code={self.code!r}>"
