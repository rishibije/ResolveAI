"""Local OCR interface with an explicit manual-review fallback."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Optional, Protocol

from app.models.extraction_result import ExtractionValidationStatus
from app.models.receipt import ReceiptOcrStatus


class OCRProcessingError(Exception):
    """A local OCR backend could not process a receipt."""


@dataclass(frozen=True)
class ExtractedReceiptFields:
    raw_text: Optional[str] = None
    merchant_name: Optional[str] = None
    transaction_date: Optional[date] = None
    total_amount: Optional[Decimal] = None
    confidence_score: Optional[Decimal] = None


class ReceiptOCREngine(Protocol):
    name: str

    def extract(self, path: Path, mime_type: str) -> ExtractedReceiptFields:
        """Return fields actually detected by a local OCR engine."""


@dataclass(frozen=True)
class ReceiptOCRResult:
    engine_name: str
    raw_text: Optional[str]
    merchant_name: Optional[str]
    transaction_date: Optional[date]
    total_amount: Optional[Decimal]
    confidence_score: Optional[Decimal]
    validation_status: ExtractionValidationStatus
    receipt_status: ReceiptOcrStatus
    manual_review_required: bool
    note: Optional[str]

    def to_json(self) -> dict[str, object]:
        return {
            "merchant_name": self.merchant_name,
            "transaction_date": (
                self.transaction_date.isoformat()
                if self.transaction_date is not None
                else None
            ),
            "total_amount": (
                format(self.total_amount, "f")
                if self.total_amount is not None
                else None
            ),
            "confidence_score": (
                format(self.confidence_score, "f")
                if self.confidence_score is not None
                else None
            ),
            "manual_review_required": self.manual_review_required,
            "note": self.note,
        }


def get_ocr_engine() -> Optional[ReceiptOCREngine]:
    """Return no engine until a compatible local OCR backend is configured."""
    return None


def _manual_review_result(
    engine_name: str,
    note: str,
) -> ReceiptOCRResult:
    return ReceiptOCRResult(
        engine_name=engine_name,
        raw_text=None,
        merchant_name=None,
        transaction_date=None,
        total_amount=None,
        confidence_score=None,
        validation_status=ExtractionValidationStatus.NEEDS_REVIEW,
        receipt_status=ReceiptOcrStatus.NEEDS_REVIEW,
        manual_review_required=True,
        note=note,
    )


def process_receipt(
    path: Path,
    mime_type: str,
) -> ReceiptOCRResult:
    engine = get_ocr_engine()
    if engine is None:
        return _manual_review_result(
            "manual-review",
            "No compatible local OCR engine or model is installed.",
        )

    try:
        fields = engine.extract(path, mime_type)
    except OCRProcessingError:
        return _manual_review_result(
            engine.name,
            "Local OCR could not read this receipt; manual review is required.",
        )

    confidence = fields.confidence_score
    if confidence is not None and not Decimal("0") <= confidence <= Decimal("1"):
        confidence = None
    total = fields.total_amount
    if total is not None and total <= 0:
        total = None

    complete = all(
        (
            fields.merchant_name,
            fields.transaction_date,
            total is not None,
            confidence is not None,
        )
    )
    validation_status = (
        ExtractionValidationStatus.VALID
        if complete
        else ExtractionValidationStatus.NEEDS_REVIEW
    )
    receipt_status = (
        ReceiptOcrStatus.PROCESSED
        if complete
        else ReceiptOcrStatus.NEEDS_REVIEW
    )
    return ReceiptOCRResult(
        engine_name=engine.name,
        raw_text=fields.raw_text,
        merchant_name=fields.merchant_name or None,
        transaction_date=fields.transaction_date,
        total_amount=total,
        confidence_score=confidence,
        validation_status=validation_status,
        receipt_status=receipt_status,
        manual_review_required=not complete,
        note=None if complete else "Some receipt fields require manual review.",
    )
