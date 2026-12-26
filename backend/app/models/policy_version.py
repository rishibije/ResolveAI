"""PolicyVersion SQLAlchemy model (`policy_versions`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4C, 5, 8.9, 9.1, 9.2, and 10.
"""

from __future__ import annotations

from datetime import date
from enum import Enum
from typing import TYPE_CHECKING, Optional
import uuid

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import UpdatedAtMixin

if TYPE_CHECKING:
    from app.models.policy import Policy
    from app.models.policy_rule import PolicyRule
    from app.models.verification_run import VerificationRun


class PolicyVersionStatus(str, Enum):
    """Allowed lifecycle statuses for `policy_versions.status`."""

    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"
    ARCHIVED = "ARCHIVED"


_VALID_POLICY_VERSION_STATUSES_SQL = ", ".join(
    f"'{st.value}'" for st in PolicyVersionStatus
)


class PolicyVersion(UpdatedAtMixin, Base):
    """Versioned snapshot of a policy document and its effective date window.

    Database-enforced invariants:
    - Unique `(policy_id, version_number)` (`uq_policy_versions_policy_id_version_number`).
    - Positive `version_number > 0` (`ck_policy_versions_version_number_positive`).
    - Valid effective window `effective_to IS NULL OR effective_to >= effective_from`.
    - Allowed `status` values (`DRAFT`, `ACTIVE`, `SUPERSEDED`, `ARCHIVED`).
    - At most one `ACTIVE` version per policy (`uq_policy_versions_single_active`),
      preventing overlapping active versions.
    - `policy_id` FK uses `ON DELETE RESTRICT`.

    Trigger/migration-layer invariants (added with Alembic migrations, not yet created):
    - `BEFORE UPDATE OR DELETE` trigger blocking deletion and preventing edits to content
      columns once `OLD.status <> 'DRAFT'` (only forward lifecycle transitions
      `ACTIVE -> SUPERSEDED -> ARCHIVED`, closing `effective_to`, and `updated_at` allowed).

    Note: `docs/DATABASE_DESIGN.md` does not specify a DB default for `status`,
    so callers must supply a valid `PolicyVersionStatus` explicitly.
    """

    __tablename__ = "policy_versions"
    __table_args__ = (
        UniqueConstraint(
            "policy_id",
            "version_number",
            name="uq_policy_versions_policy_id_version_number",
        ),
        CheckConstraint(
            "version_number > 0",
            name="version_number_positive",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="effective_to_gte_effective_from",
        ),
        CheckConstraint(
            f"status IN ({_VALID_POLICY_VERSION_STATUSES_SQL})",
            name="status_valid",
        ),
        Index(
            "uq_policy_versions_single_active",
            "policy_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
        Index(
            "ix_policy_versions_status_effective",
            "status",
            "effective_from",
            "effective_to",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    policy_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("policies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    document_path: Mapped[str] = mapped_column(Text, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False)

    # Relationships
    policy: Mapped[Policy] = relationship(
        "Policy",
        back_populates="versions",
    )
    rules: Mapped[list[PolicyRule]] = relationship(
        "PolicyRule",
        back_populates="policy_version",
    )
    verification_runs: Mapped[list[VerificationRun]] = relationship(
        "VerificationRun",
        back_populates="policy_version",
    )

    def __repr__(self) -> str:
        return (
            f"<PolicyVersion id={self.id} policy_id={self.policy_id} "
            f"version_number={self.version_number} status={self.status!r}>"
        )
