"""Policy SQLAlchemy model (`policies`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4C, 5, 9.1, and 10.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional
import uuid

from sqlalchemy import Boolean, Index, String, Text, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import UpdatedAtMixin

if TYPE_CHECKING:
    from app.models.policy_version import PolicyVersion


class Policy(UpdatedAtMixin, Base):
    """Logical catalog of company expense policies.

    MVP enforces a single active master Expense Policy (`is_active = TRUE`) via
    partial unique index `uq_policies_single_active`, grouping sub-policies
    (travel, meals, accommodation, etc.) under `policy_rules.category`.

    Database-enforced invariants:
    - Case-insensitive unique `policy_name` (`uq_policies_name_lower`).
    - At most one active policy (`uq_policies_single_active` where `is_active = TRUE`).
    """

    __tablename__ = "policies"
    __table_args__ = (
        Index(
            "uq_policies_name_lower",
            func.lower(text("policy_name")),
            unique=True,
        ),
        Index(
            "uq_policies_single_active",
            "is_active",
            unique=True,
            postgresql_where=text("is_active = TRUE"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    policy_name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )

    # Relationships
    versions: Mapped[list[PolicyVersion]] = relationship(
        "PolicyVersion",
        back_populates="policy",
    )

    def __repr__(self) -> str:
        return (
            f"<Policy id={self.id} policy_name={self.policy_name!r} "
            f"is_active={self.is_active}>"
        )
