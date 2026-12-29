"""Receipt upload validation, storage, and metadata persistence."""

import logging
import uuid
from uuid import UUID

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.audit_log import AuditLog
from app.models.extraction_result import ExtractionResult
from app.models.receipt import Receipt
from app.models.user import User
from app.repositories import expense as expense_repository
from app.repositories import expense_claim as claim_repository
from app.repositories import receipt as receipt_repository
from app.schemas.receipt import (
    ReceiptExtractionRead,
    ReceiptRead,
    ReceiptUploadResponse,
)
from app.services.expense import EDITABLE_CLAIM_STATUSES
from app.services.receipt_ocr import process_receipt
from app.services.receipt_storage import (
    InvalidReceiptFile,
    ReceiptUploadTooLarge,
    StoredReceipt,
    UnsafeStorageLocation,
    remove_stored_receipt,
    store_receipt_upload,
)

logger = logging.getLogger(__name__)


def _remove_orphaned_file(stored: StoredReceipt) -> bool:
    try:
        remove_stored_receipt(stored)
    except OSError as exc:
        logger.error(
            "Could not remove unreferenced receipt file (%s).",
            type(exc).__name__,
        )
        return False
    return True


async def upload_receipt(
    db: Session,
    employee: User,
    claim_id: UUID,
    expense_id: UUID,
    upload: UploadFile,
) -> ReceiptUploadResponse:
    claim = claim_repository.get_employee_claim_for_update(
        db,
        claim_id,
        employee.id,
    )
    if claim is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The expense claim was not found.",
        )
    if claim.status not in EDITABLE_CLAIM_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Receipts can be added only to editable claims.",
        )
    expense = expense_repository.get_expense_in_claim(db, expense_id, claim.id)
    if expense is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The expense was not found in this claim.",
        )

    try:
        stored = await store_receipt_upload(upload, get_settings())
    except InvalidReceiptFile:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Receipt must be a non-empty JPEG, PNG, or PDF file.",
        ) from None
    except ReceiptUploadTooLarge:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Receipt exceeds the configured upload limit.",
        ) from None
    except UnsafeStorageLocation:
        db.rollback()
        logger.error("Receipt storage configuration is unsafe.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Receipt storage is not configured safely.",
        ) from None
    except OSError as exc:
        db.rollback()
        logger.error("Receipt storage failed (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Receipt could not be stored.",
        ) from None

    try:
        ocr_result = process_receipt(stored.absolute_path, stored.mime_type)
        receipt = Receipt(
            id=uuid.uuid4(),
            expense_id=expense.id,
            file_name=stored.file_name,
            file_path=stored.relative_path,
            mime_type=stored.mime_type,
            file_hash=stored.file_hash,
            ocr_status=ocr_result.receipt_status.value,
        )
        extraction = ExtractionResult(
            receipt_id=receipt.id,
            engine_name=ocr_result.engine_name,
            raw_text=ocr_result.raw_text,
            extracted_data=ocr_result.to_json(),
            confidence_score=ocr_result.confidence_score,
            validation_status=ocr_result.validation_status.value,
        )
        receipt_repository.add_receipt_with_extraction(db, receipt, extraction)
        db.flush()
        db.add(
            AuditLog(
                actor_id=employee.id,
                entity_type="expense_claim",
                entity_id=claim.id,
                action="RECEIPT_ADDED",
                new_values={
                    "receipt_id": str(receipt.id),
                    "expense_id": str(expense.id),
                    "verification_run_number_at_edit":
                        claim_repository.latest_verification_run_number(db, claim.id),
                },
            )
        )
        db.flush()
        db.refresh(receipt)
        response = ReceiptUploadResponse(
            receipt=ReceiptRead.model_validate(receipt),
            extraction=ReceiptExtractionRead(
                engine_name=ocr_result.engine_name,
                merchant_name=ocr_result.merchant_name,
                transaction_date=ocr_result.transaction_date,
                total_amount=ocr_result.total_amount,
                confidence_score=ocr_result.confidence_score,
                validation_status=ocr_result.validation_status.value,
                manual_review_required=ocr_result.manual_review_required,
                note=ocr_result.note,
            ),
        )
        db.commit()
        return response
    except IntegrityError:
        db.rollback()
        if not _remove_orphaned_file(stored):
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Receipt persistence failed and file cleanup was incomplete.",
            ) from None
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Receipt metadata conflicts with a database rule.",
        ) from None
    except SQLAlchemyError as exc:
        db.rollback()
        if not _remove_orphaned_file(stored):
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Receipt persistence failed and file cleanup was incomplete.",
            ) from None
        logger.error("Receipt metadata persistence failed (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Receipt metadata could not be saved.",
        ) from None
    except Exception:
        db.rollback()
        _remove_orphaned_file(stored)
        raise
