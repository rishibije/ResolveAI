"""ExtractionResult SQLAlchemy model (`extraction_results`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4B, 5, 8.9, 9.1, 9.2, 10, and 11.1.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING, Any, Optional
import uuid

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    Uuid,
    desc,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.receipt import Receipt


class ExtractionValidationStatus(str, Enum):
    """Allowed automated validation statuses for `extraction_results.validation_status`."""

    VALID = "VALID"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    INVALID = "INVALID"


_VALID_VALIDATION_STATUSES_SQL = ", ".join(
    f"'{st.value}'" for st in ExtractionValidationStatus
)


class ExtractionResult(Base):
    """Append-only OCR and document-extraction history for each receipt.

    Database-enforced invariants:
    - `extracted_data` uses PostgreSQL `JSONB` and is `NOT NULL`.
    - `confidence_score`, when present, must be between `0.0000` and `1.0000` inclusive
      (`ck_extraction_results_confidence_score_range`).
    - `validation_status` constrained to `VALID`, `NEEDS_REVIEW`, `INVALID`
      (`ck_extraction_results_validation_status_valid`).
    - `receipt_id` FK uses `ON DELETE RESTRICT`.
    - Composite index `(receipt_id, created_at DESC)` supports latest-result lookup
      and full extraction history traversal.
    - Multiple extraction records per receipt are allowed to preserve retry/engine history.

    Trigger/role-layer invariants (added with Alembic migrations / DB hardening, not yet created):
    - Append-only immutability via `BEFORE UPDATE OR DELETE` trigger and runtime role
      grants restricted to `INSERT` and `SELECT` only (Sections 9.2 and 11.1).

    Note: Per docs/DATABASE_DESIGN.md, `extraction_results` is append-only and
    intentionally omits `updated_at`.
    """

    __tablename__ = "extraction_results"
    __table_args__ = (
        CheckConstraint(
            "confidence_score IS NULL OR (confidence_score >= 0 AND confidence_score <= 1)",
            name="confidence_score_range",
        ),
        CheckConstraint(
            f"validation_status IN ({_VALID_VALIDATION_STATUSES_SQL})",
            name="validation_status_valid",
        ),
        Index(
            "ix_extraction_results_receipt_id_created_at",
            "receipt_id",
            desc("created_at"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    receipt_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("receipts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    engine_name: Mapped[str] = mapped_column(String(100), nullable=False)
    raw_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    extracted_data: Mapped[dict[str, Any]] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
    )
    confidence_score: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(5, 4),
        nullable=True,
    )
    validation_status: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    # Relationships
    receipt: Mapped[Receipt] = relationship(
        "Receipt",
        back_populates="extraction_results",
    )

    def __repr__(self) -> str:
        return (
            f"<ExtractionResult id={self.id} receipt_id={self.receipt_id} "
            f"engine_name={self.engine_name!r} validation_status={self.validation_status!r}>"
        )
