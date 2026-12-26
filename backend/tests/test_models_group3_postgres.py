"""Live PostgreSQL integration tests for Group 3 (`extraction_results`).

Runs inside an isolated temporary schema in `resolveai_test_db` with per-test
transaction rollback. Never touches `resolveai_db` and never prints credentials.
"""

from __future__ import annotations

from datetime import date, timezone
from decimal import Decimal
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Department,
    Expense,
    ExpenseClaim,
    ExtractionResult,
    ExtractionValidationStatus,
    FundingType,
    Receipt,
    User,
    UserRole,
)


def _constraint_name(exc_info: pytest.ExceptionInfo[IntegrityError]) -> str:
    diag = getattr(exc_info.value.orig, "diag", None)
    return getattr(diag, "constraint_name", None) or ""


def _seed_receipt(session: Session) -> Receipt:
    dept = Department(name="Engineering", code="ENG")
    session.add(dept)
    session.flush()
    user = User(
        employee_code="EMP-G3-1",
        full_name="Ada Lovelace",
        email="ada.g3@example.com",
        department_id=dept.id,
        role=UserRole.EMPLOYEE.value,
    )
    session.add(user)
    session.flush()
    claim = ExpenseClaim(
        claim_number="CLM-G3-0001",
        employee_id=user.id,
        funding_type=FundingType.PERSONAL.value,
        currency="INR",
    )
    session.add(claim)
    session.flush()
    expense = Expense(
        claim_id=claim.id,
        category="MEALS",
        vendor_name="Cafe Alpha",
        amount=Decimal("450.00"),
        tax_amount=Decimal("20.00"),
        currency="INR",
        transaction_date=date(2026, 10, 5),
    )
    session.add(expense)
    session.flush()
    receipt = Receipt(
        expense_id=expense.id,
        file_name="cafe.jpg",
        file_path="receipts/g3-opaque.jpg",
        mime_type="image/jpeg",
        file_hash="a" * 64,
    )
    session.add(receipt)
    session.flush()
    return receipt


def test_required_fields_and_jsonb_round_trip(pg_session: Session) -> None:
    receipt = _seed_receipt(pg_session)
    payload = {
        "vendor_name": "Cafe Alpha",
        "transaction_date": "2026-10-05",
        "amount": "450.00",
        "tax_amount": "20.00",
        "suggested_category": "MEALS",
        "line_items": [{"desc": "Lunch", "qty": 1, "total": "450.00"}],
    }
    row = ExtractionResult(
        receipt_id=receipt.id,
        engine_name="ocr-pipeline-v1",
        raw_text="CAFE ALPHA TOTAL 450.00",
        extracted_data=payload,
        confidence_score=Decimal("0.9425"),
        validation_status=ExtractionValidationStatus.VALID.value,
    )
    pg_session.add(row)
    pg_session.flush()
    pg_session.refresh(row)

    assert isinstance(row.id, uuid.UUID)
    assert row.extracted_data == payload
    assert row.confidence_score == Decimal("0.9425")
    assert row.created_at.tzinfo is not None
    assert row.created_at.utcoffset() == timezone.utc.utcoffset(row.created_at)

    # Missing required fields (extracted_data, engine_name, validation_status) must fail NOT NULL
    for col in ("engine_name", "extracted_data", "validation_status"):
        kwargs = {
            "receipt_id": receipt.id,
            "engine_name": "ocr-v1",
            "extracted_data": {},
            "validation_status": ExtractionValidationStatus.VALID.value,
        }
        kwargs[col] = None
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError):
                pg_session.add(ExtractionResult(**kwargs))
                pg_session.flush()


def test_confidence_score_constraints(pg_session: Session) -> None:
    receipt = _seed_receipt(pg_session)

    # Valid boundaries: NULL, 0.0000, 1.0000
    for score in (None, Decimal("0.0000"), Decimal("1.0000")):
        er = ExtractionResult(
            receipt_id=receipt.id,
            engine_name="ocr-boundary",
            extracted_data={"ok": True},
            confidence_score=score,
            validation_status=ExtractionValidationStatus.VALID.value,
        )
        pg_session.add(er)
        pg_session.flush()

    # Out-of-range scores rejected
    for bad_score in (Decimal("-0.0001"), Decimal("1.0001"), Decimal("2.5000")):
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError) as exc_info:
                pg_session.add(
                    ExtractionResult(
                        receipt_id=receipt.id,
                        engine_name="ocr-bad",
                        extracted_data={},
                        confidence_score=bad_score,
                        validation_status=ExtractionValidationStatus.NEEDS_REVIEW.value,
                    )
                )
                pg_session.flush()
        assert _constraint_name(exc_info) == "ck_extraction_results_confidence_score_range"


def test_validation_status_constraint(pg_session: Session) -> None:
    receipt = _seed_receipt(pg_session)

    for status in ExtractionValidationStatus:
        pg_session.add(
            ExtractionResult(
                receipt_id=receipt.id,
                engine_name="ocr-status",
                extracted_data={},
                validation_status=status.value,
            )
        )
        pg_session.flush()

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                ExtractionResult(
                    receipt_id=receipt.id,
                    engine_name="ocr-status-bad",
                    extracted_data={},
                    validation_status="APPROVED",
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "ck_extraction_results_validation_status_valid"


def test_multiple_extraction_results_preserve_history_per_receipt(pg_session: Session) -> None:
    receipt = _seed_receipt(pg_session)
    first = ExtractionResult(
        receipt_id=receipt.id,
        engine_name="engine-v1",
        raw_text="draft text",
        extracted_data={"amount": "440.00"},
        confidence_score=Decimal("0.6500"),
        validation_status=ExtractionValidationStatus.NEEDS_REVIEW.value,
    )
    second = ExtractionResult(
        receipt_id=receipt.id,
        engine_name="engine-v2",
        raw_text="refined text",
        extracted_data={"amount": "450.00"},
        confidence_score=Decimal("0.9800"),
        validation_status=ExtractionValidationStatus.VALID.value,
    )
    pg_session.add_all([first, second])
    pg_session.flush()

    pg_session.refresh(receipt)
    assert len(receipt.extraction_results) == 2
    assert {er.engine_name for er in receipt.extraction_results} == {"engine-v1", "engine-v2"}


def test_fk_receipt_delete_restricted_and_invalid_receipt_rejected(pg_session: Session) -> None:
    receipt = _seed_receipt(pg_session)
    pg_session.add(
        ExtractionResult(
            receipt_id=receipt.id,
            engine_name="engine-fk",
            extracted_data={},
            validation_status=ExtractionValidationStatus.VALID.value,
        )
    )
    pg_session.flush()

    # Deleting receipt with extraction history must fail ON DELETE RESTRICT
    with pytest.raises(IntegrityError) as exc_info:
        with pg_session.begin_nested():
            pg_session.execute(text("DELETE FROM receipts WHERE id = :id"), {"id": receipt.id})
    assert _constraint_name(exc_info) == "fk_extraction_results_receipt_id_receipts"

    # Non-existent receipt_id must fail FK constraint
    with pytest.raises(IntegrityError) as exc_info:
        with pg_session.begin_nested():
            pg_session.add(
                ExtractionResult(
                    receipt_id=uuid.uuid4(),
                    engine_name="engine-orphan",
                    extracted_data={},
                    validation_status=ExtractionValidationStatus.INVALID.value,
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "fk_extraction_results_receipt_id_receipts"


def test_server_defaults_gen_random_uuid_and_utc_created_at(pg_session: Session) -> None:
    receipt = _seed_receipt(pg_session)
    row = pg_session.execute(
        text(
            "INSERT INTO extraction_results "
            "(receipt_id, engine_name, extracted_data, validation_status) "
            "VALUES (:receipt_id, 'raw-sql-engine', '{\"k\": 1}'::jsonb, 'VALID') "
            "RETURNING id, created_at"
        ),
        {"receipt_id": receipt.id},
    ).one()
    assert isinstance(row.id, uuid.UUID)
    assert row.created_at.tzinfo is not None
    assert row.created_at.utcoffset() == timezone.utc.utcoffset(row.created_at)
