"""Persistence operations for receipt metadata and OCR history."""

from sqlalchemy.orm import Session

from app.models.extraction_result import ExtractionResult
from app.models.receipt import Receipt


def add_receipt_with_extraction(
    db: Session,
    receipt: Receipt,
    extraction: ExtractionResult,
) -> None:
    db.add_all([receipt, extraction])
