"""Receipt upload and OCR fallback API tests."""

from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.config import get_settings
from app.core.security import create_access_token
from app.db.session import get_db
from app.main import create_app
from app.models.audit_log import AuditLog
from app.models.department import Department
from app.models.expense import Expense
from app.models.expense_claim import ExpenseClaim
from app.models.extraction_result import ExtractionResult
from app.models.receipt import Receipt
from app.models.user import User, UserRole
from app.services import receipt as receipt_service
from app.services import receipt_ocr
from app.services.receipt_ocr import ExtractedReceiptFields, OCRProcessingError

_API = "/api/v1/expense-claims"
_SAMPLES = (
    ("image/jpeg", "receipt.jpg", b"\xff\xd8\xfffake-jpeg"),
    ("image/png", "receipt.png", b"\x89PNG\r\n\x1a\nfake-png"),
    ("application/pdf", "receipt.pdf", b"%PDF-1.7\nfake-pdf"),
)


def _create_employee(db: Session) -> User:
    token = uuid.uuid4().hex
    department = Department(
        name=f"Receipt Test Department {token[:8]}",
        code=f"RCP-{token[:12].upper()}",
    )
    db.add(department)
    db.flush()
    employee = User(
        employee_code=f"RCP-{token[:12].upper()}",
        full_name="Isolated Receipt Test Employee",
        email=f"receipt-{token}@example.test",
        department_id=department.id,
        role=UserRole.EMPLOYEE.value,
        is_active=True,
    )
    db.add(employee)
    db.flush()
    return employee


def _create_claim_and_expense(
    db: Session,
    employee: User,
    *,
    status: str = "DRAFT",
) -> tuple[ExpenseClaim, Expense]:
    claim_id = uuid.uuid4()
    claim = ExpenseClaim(
        id=claim_id,
        claim_number=f"CLM-{claim_id.hex.upper()}",
        employee_id=employee.id,
        funding_type="PERSONAL",
        status=status,
        currency="USD",
        submitted_at=(
            datetime.now(timezone.utc) if status == "SUBMITTED" else None
        ),
    )
    db.add(claim)
    db.flush()
    expense = Expense(
        claim_id=claim.id,
        category="MEALS",
        vendor_name="Receipt Test Vendor",
        amount=Decimal("25.00"),
        currency="USD",
        transaction_date=date(2026, 3, 5),
        tax_amount=Decimal("0.00"),
    )
    db.add(expense)
    db.flush()
    return claim, expense


@pytest.fixture
def demo_employee(pg_session: Session) -> User:
    return _create_employee(pg_session)


@pytest.fixture
def receipt_client(
    pg_session: Session,
    demo_employee: User,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> TestClient:
    settings = Settings(
        ENVIRONMENT="development",
        LOCAL_STORAGE_PATH=str(tmp_path),
        RECEIPT_MAX_UPLOAD_BYTES=1024 * 1024,
    )
    monkeypatch.setattr(receipt_service, "get_settings", lambda: settings)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: pg_session
    token = create_access_token(demo_employee.id, get_settings())
    try:
        with TestClient(
            app,
            raise_server_exceptions=False,
            headers={"Authorization": f"Bearer {token}"},
        ) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


def _upload(
    client: TestClient,
    claim_id: uuid.UUID,
    expense_id: uuid.UUID,
    mime_type: str,
    filename: str,
    content: bytes,
):
    return client.post(
        f"{_API}/{claim_id}/receipts",
        data={"expense_id": str(expense_id)},
        files={"file": (filename, content, mime_type)},
    )


def test_valid_receipt_upload_persists_metadata_and_manual_review_fallback(
    receipt_client: TestClient,
    pg_session: Session,
    demo_employee: User,
    tmp_path: Path,
) -> None:
    claim, expense = _create_claim_and_expense(pg_session, demo_employee)
    mime_type, original_name, content = _SAMPLES[0]
    response = _upload(
        receipt_client,
        claim.id,
        expense.id,
        mime_type,
        "../../unsafe-name.jpg",
        content,
    )

    assert response.status_code == 201
    body = response.json()
    assert body["receipt"]["expense_id"] == str(expense.id)
    assert body["receipt"]["mime_type"] == mime_type
    assert body["receipt"]["ocr_status"] == "NEEDS_REVIEW"
    assert body["extraction"]["manual_review_required"] is True
    assert body["extraction"]["merchant_name"] is None
    assert body["extraction"]["total_amount"] is None
    assert "/" not in body["receipt"]["file_name"]
    assert "\\" not in body["receipt"]["file_name"]
    assert body["receipt"]["file_name"] != original_name

    receipt = pg_session.get(Receipt, uuid.UUID(body["receipt"]["id"]))
    assert receipt is not None
    assert receipt.file_path == f"receipts/{receipt.file_name}"
    assert not Path(receipt.file_path).is_absolute()
    assert (tmp_path / receipt.file_path).is_file()
    extraction = pg_session.scalar(
        select(ExtractionResult).where(
            ExtractionResult.receipt_id == receipt.id
        )
    )
    assert extraction is not None
    assert extraction.validation_status == "NEEDS_REVIEW"
    assert extraction.extracted_data["manual_review_required"] is True
    receipt_audit = pg_session.scalar(
        select(AuditLog).where(
            AuditLog.entity_id == claim.id,
            AuditLog.action == "RECEIPT_ADDED",
        )
    )
    assert receipt_audit is not None
    assert receipt_audit.new_values["receipt_id"] == body["receipt"]["id"]
    assert receipt_audit.new_values["verification_run_number_at_edit"] == 0


@pytest.mark.parametrize(("mime_type", "filename", "content"), _SAMPLES)
def test_supported_receipt_formats_are_accepted(
    receipt_client: TestClient,
    pg_session: Session,
    demo_employee: User,
    mime_type: str,
    filename: str,
    content: bytes,
) -> None:
    claim, expense = _create_claim_and_expense(pg_session, demo_employee)

    response = _upload(
        receipt_client,
        claim.id,
        expense.id,
        mime_type,
        filename,
        content,
    )

    assert response.status_code == 201
    assert response.json()["receipt"]["mime_type"] == mime_type


def test_invalid_receipt_media_type_is_rejected_without_storage(
    receipt_client: TestClient,
    pg_session: Session,
    demo_employee: User,
    tmp_path: Path,
) -> None:
    claim, expense = _create_claim_and_expense(pg_session, demo_employee)
    response = _upload(
        receipt_client,
        claim.id,
        expense.id,
        "text/plain",
        "notes.txt",
        b"not a receipt",
    )

    assert response.status_code == 415
    assert not list((tmp_path / "receipts").glob("*"))
    assert pg_session.scalar(select(func.count()).select_from(Receipt)) == 0


def test_receipt_signature_must_match_declared_media_type(
    receipt_client: TestClient,
    pg_session: Session,
    demo_employee: User,
    tmp_path: Path,
) -> None:
    claim, expense = _create_claim_and_expense(pg_session, demo_employee)
    response = _upload(
        receipt_client,
        claim.id,
        expense.id,
        "image/png",
        "spoofed.png",
        b"%PDF-1.7\nnot a png",
    )

    assert response.status_code == 415
    assert not list((tmp_path / "receipts").glob("*"))


def test_oversized_receipt_is_rejected(
    receipt_client: TestClient,
    pg_session: Session,
    demo_employee: User,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        receipt_service,
        "get_settings",
        lambda: Settings(
            ENVIRONMENT="development",
            LOCAL_STORAGE_PATH=str(tmp_path),
            RECEIPT_MAX_UPLOAD_BYTES=8,
        ),
    )
    claim, expense = _create_claim_and_expense(pg_session, demo_employee)
    response = _upload(
        receipt_client,
        claim.id,
        expense.id,
        "image/jpeg",
        "large.jpg",
        b"\xff\xd8\xff" + b"x" * 20,
    )

    assert response.status_code == 413
    assert not list((tmp_path / "receipts").glob("*"))
    assert pg_session.scalar(select(func.count()).select_from(Receipt)) == 0


def test_claim_ownership_and_expense_association_are_enforced(
    receipt_client: TestClient,
    pg_session: Session,
    demo_employee: User,
    tmp_path: Path,
) -> None:
    other_employee = _create_employee(pg_session)
    other_claim, other_expense = _create_claim_and_expense(
        pg_session,
        other_employee,
    )
    own_claim, _ = _create_claim_and_expense(pg_session, demo_employee)

    hidden = _upload(
        receipt_client,
        other_claim.id,
        other_expense.id,
        *_SAMPLES[0],
    )
    wrong_parent = _upload(
        receipt_client,
        own_claim.id,
        other_expense.id,
        *_SAMPLES[0],
    )

    assert hidden.status_code == 404
    assert wrong_parent.status_code == 404
    assert not list((tmp_path / "receipts").glob("*"))


def test_receipt_upload_requires_existing_claim_and_editable_status(
    receipt_client: TestClient,
    pg_session: Session,
    demo_employee: User,
    tmp_path: Path,
) -> None:
    submitted_claim, submitted_expense = _create_claim_and_expense(
        pg_session,
        demo_employee,
        status="SUBMITTED",
    )
    missing = _upload(
        receipt_client,
        uuid.uuid4(),
        submitted_expense.id,
        *_SAMPLES[0],
    )
    submitted = _upload(
        receipt_client,
        submitted_claim.id,
        submitted_expense.id,
        *_SAMPLES[0],
    )

    assert missing.status_code == 404
    assert submitted.status_code == 409
    assert not list((tmp_path / "receipts").glob("*"))


def test_storage_failure_does_not_create_receipt_metadata(
    receipt_client: TestClient,
    pg_session: Session,
    demo_employee: User,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    not_a_directory = tmp_path / "file"
    not_a_directory.write_text("block storage directory creation")
    monkeypatch.setattr(
        receipt_service,
        "get_settings",
        lambda: Settings(
            ENVIRONMENT="development",
            LOCAL_STORAGE_PATH=str(not_a_directory),
        ),
    )
    claim, expense = _create_claim_and_expense(pg_session, demo_employee)
    response = _upload(
        receipt_client,
        claim.id,
        expense.id,
        *_SAMPLES[0],
    )

    assert response.status_code == 500
    assert pg_session.scalar(select(func.count()).select_from(Receipt)) == 0


def test_database_failure_removes_stored_file(
    receipt_client: TestClient,
    pg_session: Session,
    demo_employee: User,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claim, expense = _create_claim_and_expense(pg_session, demo_employee)

    def fail_commit(_session: Session) -> None:
        raise IntegrityError("receipt insert", {}, RuntimeError("controlled failure"))

    monkeypatch.setattr(Session, "commit", fail_commit)
    response = _upload(
        receipt_client,
        claim.id,
        expense.id,
        *_SAMPLES[0],
    )

    assert response.status_code == 409
    assert not list((tmp_path / "receipts").glob("*"))
    assert pg_session.scalar(select(func.count()).select_from(Receipt)) == 0


def test_local_ocr_engine_success_is_persisted(
    receipt_client: TestClient,
    pg_session: Session,
    demo_employee: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeOCR:
        name = "controlled-fixture"

        def extract(self, path: Path, mime_type: str) -> ExtractedReceiptFields:
            assert path.is_file()
            assert mime_type == "image/jpeg"
            return ExtractedReceiptFields(
                raw_text="Example Cafe\nTotal 18.50",
                merchant_name="Example Cafe",
                transaction_date=date(2026, 3, 5),
                total_amount=Decimal("18.50"),
                confidence_score=Decimal("0.9500"),
            )

    monkeypatch.setattr(receipt_ocr, "get_ocr_engine", lambda: FakeOCR())
    claim, expense = _create_claim_and_expense(pg_session, demo_employee)
    response = _upload(
        receipt_client,
        claim.id,
        expense.id,
        *_SAMPLES[0],
    )

    assert response.status_code == 201
    body = response.json()
    assert body["receipt"]["ocr_status"] == "PROCESSED"
    assert body["extraction"]["merchant_name"] == "Example Cafe"
    assert body["extraction"]["transaction_date"] == "2026-03-05"
    assert Decimal(str(body["extraction"]["total_amount"])) == Decimal("18.50")
    assert body["extraction"]["manual_review_required"] is False


def test_ocr_failure_falls_back_to_manual_review(
    receipt_client: TestClient,
    pg_session: Session,
    demo_employee: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FailedOCR:
        name = "controlled-failure"

        def extract(self, path: Path, mime_type: str) -> ExtractedReceiptFields:
            raise OCRProcessingError("controlled OCR failure")

    monkeypatch.setattr(receipt_ocr, "get_ocr_engine", lambda: FailedOCR())
    claim, expense = _create_claim_and_expense(pg_session, demo_employee)
    response = _upload(
        receipt_client,
        claim.id,
        expense.id,
        *_SAMPLES[0],
    )

    assert response.status_code == 201
    body = response.json()
    assert body["receipt"]["ocr_status"] == "NEEDS_REVIEW"
    assert body["extraction"]["validation_status"] == "NEEDS_REVIEW"
    assert body["extraction"]["manual_review_required"] is True
    assert body["extraction"]["merchant_name"] is None
