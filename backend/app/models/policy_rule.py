"""PolicyRule SQLAlchemy model (`policy_rules`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4C, 5, 8.9, 9.1, 9.2, and 10.
"""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Any, Optional
import uuid

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.policy_version import PolicyVersion


class PolicyRuleSeverity(str, Enum):
    """Allowed severity levels for `policy_rules.severity`."""

    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


_VALID_POLICY_RULE_SEVERITIES_SQL = ", ".join(
    f"'{sev.value}'" for sev in PolicyRuleSeverity
)


class PolicyRule(Base):
    """Deterministic machine-readable rule belonging to a specific policy version.

    Sub-policies (travel, meals, accommodation, etc.) are represented via `category`
    (`NULL` denotes claim-wide rules). Parameters stored in `condition_json` are
    evaluated deterministically in Python — LLMs must never invent policy rules.

    Database-enforced invariants:
    - Unique `(policy_version_id, rule_code)` (`uq_policy_rules_policy_version_id_rule_code`).
    - `condition_json` uses PostgreSQL `JSONB(none_as_null=True)` and is `NOT NULL`.
    - `severity` constrained to `INFO`, `WARNING`, `ERROR`, `CRITICAL`.
    - `policy_version_id` FK uses `ON DELETE RESTRICT`.
    - Composite index `(policy_version_id, category)` supports rule loading by version/category.

    Trigger/migration-layer invariants (added with Alembic migrations, not yet created):
    - `BEFORE INSERT OR UPDATE OR DELETE` trigger blocking modifications whenever
      parent `policy_versions.status <> 'DRAFT'`.

    Note: Per docs/DATABASE_DESIGN.md, `policy_rules` does not include `updated_at`
    and does not define a closed enum for `category`.
    """

    __tablename__ = "policy_rules"
    __table_args__ = (
        UniqueConstraint(
            "policy_version_id",
            "rule_code",
            name="uq_policy_rules_policy_version_id_rule_code",
        ),
        CheckConstraint(
            f"severity IN ({_VALID_POLICY_RULE_SEVERITIES_SQL})",
            name="severity_valid",
        ),
        Index(
            "ix_policy_rules_policy_version_id_category",
            "policy_version_id",
            "category",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    policy_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("policy_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    rule_code: Mapped[str] = mapped_column(String(80), nullable=False)
    category: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    condition_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
    )
    severity: Mapped[str] = mapped_column(String(30), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)

    # Relationships
    policy_version: Mapped[PolicyVersion] = relationship(
        "PolicyVersion",
        back_populates="rules",
    )

    def __repr__(self) -> str:
        return (
            f"<PolicyRule id={self.id} rule_code={self.rule_code!r} "
            f"category={self.category!r} severity={self.severity!r}>"
        )
