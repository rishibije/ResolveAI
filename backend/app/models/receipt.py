"""Receipt SQLAlchemy model (`receipts`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4B, 5, 8.3, 9.1, 10, and 11.3.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING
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
from app.db.mixins import UpdatedAtMixin

if TYPE_CHECKING:
    from app.models.expense import Expense
    from app.models.extraction_result import ExtractionResult


class ReceiptOcrStatus(str, Enum):
    """Allowed OCR processing statuses for `receipts.ocr_status`."""

    UPLOADED = "UPLOADED"
    PROCESSING = "PROCESSING"
    PROCESSED = "PROCESSED"
    FAILED = "FAILED"
    NEEDS_REVIEW = "NEEDS_REVIEW"


_VALID_RECEIPT_OCR_STATUSES_SQL = ", ".join(
    f"'{st.value}'" for st in ReceiptOcrStatus
)


class Receipt(UpdatedAtMixin, Base):
    """Metadata registry for supporting receipt files stored outside PostgreSQL.

    Database-enforced invariants:
    - `file_hash` must be a lowercase 64-character SHA-256 hex digest (`^[a-f0-9]{64}$`).
    - `ocr_status` constrained to `UPLOADED`, `PROCESSING`, `PROCESSED`, `FAILED`, `NEEDS_REVIEW`.
    - `expense_id` FK uses `ON DELETE RESTRICT`.
    - Non-unique B-tree index on `file_hash` supports duplicate receipt detection
      (duplicate hashes are intentionally permitted in the table so verification
      can record and flag `DUPLICATE_RECEIPT` exceptions).

    Service-layer invariants:
    - Binary files reside in private external storage under opaque server-generated keys.
    - MIME type, size limits, and file magic bytes are validated on upload.
    - Duplicate `file_hash` flags shown to employees must not expose another employee's
      claim/receipt metadata (Section 11.3).
    """

    __tablename__ = "receipts"
    __table_args__ = (
        CheckConstraint(
            "file_hash ~ '^[a-f0-9]{64}$'",
            name="file_hash_sha256_lower",
        ),
        CheckConstraint(
            f"ocr_status IN ({_VALID_RECEIPT_OCR_STATUSES_SQL})",
            name="ocr_status_valid",
        ),
        Index("ix_receipts_expense_id", "expense_id"),
        Index("ix_receipts_file_hash", "file_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    expense_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("expenses.id", ondelete="RESTRICT"),
        nullable=False,
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    ocr_status: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default=ReceiptOcrStatus.UPLOADED.value,
        server_default=text("'UPLOADED'"),
    )

    # Relationships
    expense: Mapped[Expense] = relationship(
        "Expense",
        back_populates="receipts",
    )
    extraction_results: Mapped[list[ExtractionResult]] = relationship(
        "ExtractionResult",
        back_populates="receipt",
    )

    def __repr__(self) -> str:
        return (
            f"<Receipt id={self.id} expense_id={self.expense_id} "
            f"ocr_status={self.ocr_status!r}>"
        )
