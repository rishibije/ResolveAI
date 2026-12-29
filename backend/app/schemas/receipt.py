"""Receipt upload and extraction response schemas."""

from datetime import date, datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ReceiptRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    expense_id: UUID
    file_name: str
    mime_type: str
    file_hash: str
    uploaded_at: datetime
    ocr_status: str


class ReceiptExtractionRead(BaseModel):
    engine_name: str
    merchant_name: Optional[str]
    transaction_date: Optional[date]
    total_amount: Optional[Decimal]
    confidence_score: Optional[Decimal]
    validation_status: str
    manual_review_required: bool
    note: Optional[str]


class ReceiptUploadResponse(BaseModel):
    receipt: ReceiptRead
    extraction: ReceiptExtractionRead
