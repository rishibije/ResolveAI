"""Live PostgreSQL integration tests for Group 2 models (`expense_claims`, `expenses`, `receipts`).

Uses the disposable `resolveai_test_db` database via `pg_session` inside an
isolated temporary schema with per-test transaction rollback. Never touches
`resolveai_db` and never prints credentials.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    ClaimStatus,
    Department,
    Event,
    EventStatus,
    Expense,
    ExpenseApprovalStatus,
    ExpenseClaim,
    FundingType,
    Receipt,
    ReceiptOcrStatus,
    User,
    UserRole,
)


def _constraint_name(exc_info: pytest.ExceptionInfo[IntegrityError]) -> str:
    diag = getattr(exc_info.value.orig, "diag", None)
    return getattr(diag, "constraint_name", None) or ""


def _seed_context(session: Session) -> tuple[User, Event]:
    dept = Department(name="Engineering", code="ENG")
    session.add(dept)
    session.flush()
    user = User(
        employee_code="EMP-G2-1",
        full_name="Grace Hopper",
        email="grace.g2@example.com",
        department_id=dept.id,
        role=UserRole.EMPLOYEE.value,
    )
    session.add(user)
    session.flush()
    event = Event(
        event_code="EVT-G2-1",
        name="Tech Conference",
        start_date=date(2026, 9, 1),
        end_date=date(2026, 9, 3),
        owner_id=user.id,
        status=EventStatus.ACTIVE.value,
    )
    session.add(event)
    session.flush()
    return user, event


def _seed_claim(
    session: Session,
    employee: User,
    *,
    claim_number: str = "CLM-2026-0001",
    funding_type: str = FundingType.PERSONAL.value,
    event_id: uuid.UUID | None = None,
    status: str = ClaimStatus.DRAFT.value,
    currency: str = "INR",
    submitted_at: datetime | None = None,
) -> ExpenseClaim:
    claim = ExpenseClaim(
        claim_number=claim_number,
        employee_id=employee.id,
        event_id=event_id,
        funding_type=funding_type,
        status=status,
        currency=currency,
        submitted_at=submitted_at,
    )
    session.add(claim)
    session.flush()
    return claim


def _seed_expense(
    session: Session,
    claim: ExpenseClaim,
    *,
    amount: Decimal = Decimal("1000.00"),
    tax_amount: Decimal = Decimal("100.00"),
    currency: str = "INR",
    approval_status: str = ExpenseApprovalStatus.PENDING.value,
    approved_amount: Decimal | None = None,
    category: str = "TRAVEL",
) -> Expense:
    expense = Expense(
        claim_id=claim.id,
        category=category,
        vendor_name="Acme Travel",
        amount=amount,
        tax_amount=tax_amount,
        currency=currency,
        transaction_date=date(2026, 9, 2),
        approval_status=approval_status,
        approved_amount=approved_amount,
    )
    session.add(expense)
    session.flush()
    return expense


# ---------------------------------------------------------------------------
# ExpenseClaim constraints
# ---------------------------------------------------------------------------


def test_personal_claim_allows_null_event_id(pg_session: Session) -> None:
    user, _ = _seed_context(pg_session)
    claim = _seed_claim(pg_session, user, funding_type=FundingType.PERSONAL.value, event_id=None)
    assert claim.status == ClaimStatus.DRAFT.value
    assert claim.event_id is None
    assert claim.created_at.tzinfo is not None
    assert claim.updated_at.tzinfo is not None


def test_company_advance_claim_requires_event_id(pg_session: Session) -> None:
    user, event = _seed_context(pg_session)

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_claim(
                pg_session,
                user,
                claim_number="CLM-ADV-NO-EVT",
                funding_type=FundingType.COMPANY_ADVANCE.value,
                event_id=None,
            )
    assert _constraint_name(exc_info) == "ck_expense_claims_company_advance_requires_event"

    # Valid with event_id
    valid = _seed_claim(
        pg_session,
        user,
        claim_number="CLM-ADV-OK",
        funding_type=FundingType.COMPANY_ADVANCE.value,
        event_id=event.id,
    )
    assert valid.event_id == event.id


def test_invalid_claim_funding_type_and_status_rejected(pg_session: Session) -> None:
    user, _ = _seed_context(pg_session)

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_claim(pg_session, user, claim_number="CLM-BAD-FT", funding_type="CORPORATE_CARD")
    assert _constraint_name(exc_info) == "ck_expense_claims_funding_type_valid"

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_claim(pg_session, user, claim_number="CLM-BAD-ST", status="CANCELLED")
    assert _constraint_name(exc_info) == "ck_expense_claims_status_valid"


def test_submitted_claim_requires_submitted_at_and_unique_claim_number(pg_session: Session) -> None:
    user, _ = _seed_context(pg_session)

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_claim(
                pg_session,
                user,
                claim_number="CLM-NO-TS",
                status=ClaimStatus.SUBMITTED.value,
                submitted_at=None,
            )
    assert _constraint_name(exc_info) == "ck_expense_claims_submitted_at_required"

    _seed_claim(
        pg_session,
        user,
        claim_number="CLM-DUP",
        status=ClaimStatus.SUBMITTED.value,
        submitted_at=datetime.now(timezone.utc),
    )
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_claim(pg_session, user, claim_number="CLM-DUP")
    assert _constraint_name(exc_info) == "uq_expense_claims_claim_number"


def test_invalid_claim_currency_format_rejected(pg_session: Session) -> None:
    user, _ = _seed_context(pg_session)
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_claim(pg_session, user, claim_number="CLM-BAD-CUR", currency="inr")
    assert _constraint_name(exc_info) == "ck_expense_claims_currency_format"


# ---------------------------------------------------------------------------
# Expense amount, tax & partial-approval constraints
# ---------------------------------------------------------------------------


def test_expense_amount_and_tax_constraints(pg_session: Session) -> None:
    user, _ = _seed_context(pg_session)
    claim = _seed_claim(pg_session, user)

    # Zero / negative amount rejected
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_expense(pg_session, claim, amount=Decimal("0.00"), tax_amount=Decimal("0.00"))
    assert _constraint_name(exc_info) == "ck_expenses_amount_positive"

    # Negative tax rejected
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_expense(pg_session, claim, amount=Decimal("100.00"), tax_amount=Decimal("-1.00"))
    assert _constraint_name(exc_info) == "ck_expenses_tax_amount_within_amount"

    # Tax exceeding amount rejected
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_expense(pg_session, claim, amount=Decimal("100.00"), tax_amount=Decimal("100.01"))
    assert _constraint_name(exc_info) == "ck_expenses_tax_amount_within_amount"

    # Tax equal to amount (edge) allowed
    ok = _seed_expense(pg_session, claim, amount=Decimal("50.00"), tax_amount=Decimal("50.00"))
    assert ok.tax_amount == Decimal("50.00")


def test_expense_approval_status_and_approved_amount_constraints(pg_session: Session) -> None:
    user, _ = _seed_context(pg_session)
    claim = _seed_claim(pg_session, user)

    # Valid states
    e_pending = _seed_expense(pg_session, claim, amount=Decimal("100.00"))
    assert e_pending.approval_status == ExpenseApprovalStatus.PENDING.value
    assert e_pending.approved_amount is None

    e_approved = _seed_expense(
        pg_session,
        claim,
        amount=Decimal("200.00"),
        approval_status=ExpenseApprovalStatus.APPROVED.value,
        approved_amount=Decimal("200.00"),
    )
    assert e_approved.approved_amount == Decimal("200.00")

    e_rejected = _seed_expense(
        pg_session,
        claim,
        amount=Decimal("300.00"),
        approval_status=ExpenseApprovalStatus.REJECTED.value,
        approved_amount=Decimal("0.00"),
    )
    assert e_rejected.approved_amount == Decimal("0.00")

    e_partial = _seed_expense(
        pg_session,
        claim,
        amount=Decimal("400.00"),
        approval_status=ExpenseApprovalStatus.PARTIALLY_APPROVED.value,
        approved_amount=Decimal("250.00"),
    )
    assert e_partial.approved_amount == Decimal("250.00")

    # Invalid combos must fail
    invalid_cases = [
        (ExpenseApprovalStatus.PENDING.value, Decimal("10.00")),
        (ExpenseApprovalStatus.APPROVED.value, None),
        (ExpenseApprovalStatus.APPROVED.value, Decimal("99.99")),
        (ExpenseApprovalStatus.REJECTED.value, None),
        (ExpenseApprovalStatus.REJECTED.value, Decimal("1.00")),
        (ExpenseApprovalStatus.PARTIALLY_APPROVED.value, None),
        (ExpenseApprovalStatus.PARTIALLY_APPROVED.value, Decimal("0.00")),
        (ExpenseApprovalStatus.PARTIALLY_APPROVED.value, Decimal("100.00")),
        (ExpenseApprovalStatus.PARTIALLY_APPROVED.value, Decimal("120.00")),
    ]
    for status, approved_amt in invalid_cases:
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError) as exc_info:
                _seed_expense(
                    pg_session,
                    claim,
                    amount=Decimal("100.00"),
                    approval_status=status,
                    approved_amount=approved_amt,
                )
        assert _constraint_name(exc_info) == "ck_expenses_approved_amount_matches_status"

    # Invalid approval_status string rejected
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_expense(pg_session, claim, approval_status="WAIVED")
    assert _constraint_name(exc_info) == "ck_expenses_approval_status_valid"


# ---------------------------------------------------------------------------
# Receipt multiplicity, hash validation & duplicate-hash behavior
# ---------------------------------------------------------------------------


def test_multiple_receipts_and_duplicate_hash_allowed_for_flagging(pg_session: Session) -> None:
    user, _ = _seed_context(pg_session)
    claim = _seed_claim(pg_session, user)
    expense = _seed_expense(pg_session, claim)

    dup_hash = "0123456789abcdef" * 4
    r1 = Receipt(
        expense_id=expense.id,
        file_name="invoice.pdf",
        file_path="receipts/key-1.pdf",
        mime_type="application/pdf",
        file_hash=dup_hash,
    )
    r2 = Receipt(
        expense_id=expense.id,
        file_name="payment_slip.png",
        file_path="receipts/key-2.png",
        mime_type="image/png",
        file_hash="f" * 64,
    )
    # Same hash inserted again is ALLOWED (flagged during verification, not blocked by UNIQUE)
    r3 = Receipt(
        expense_id=expense.id,
        file_name="invoice_copy.pdf",
        file_path="receipts/key-3.pdf",
        mime_type="application/pdf",
        file_hash=dup_hash,
    )
    pg_session.add_all([r1, r2, r3])
    pg_session.flush()
    assert r1.ocr_status == ReceiptOcrStatus.UPLOADED.value

    pg_session.refresh(expense)
    assert len(expense.receipts) == 3


def test_invalid_receipt_hash_and_ocr_status_rejected(pg_session: Session) -> None:
    user, _ = _seed_context(pg_session)
    claim = _seed_claim(pg_session, user)
    expense = _seed_expense(pg_session, claim)

    for bad_hash in ("A" * 64, "abc123", "g" * 64):
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError) as exc_info:
                pg_session.add(
                    Receipt(
                        expense_id=expense.id,
                        file_name="bad.pdf",
                        file_path="receipts/bad.pdf",
                        mime_type="application/pdf",
                        file_hash=bad_hash,
                    )
                )
                pg_session.flush()
        assert _constraint_name(exc_info) == "ck_receipts_file_hash_sha256_lower"

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                Receipt(
                    expense_id=expense.id,
                    file_name="bad_ocr.pdf",
                    file_path="receipts/bad_ocr.pdf",
                    mime_type="application/pdf",
                    file_hash="a" * 64,
                    ocr_status="DONE",
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "ck_receipts_ocr_status_valid"


# ---------------------------------------------------------------------------
# Foreign-key ON DELETE RESTRICT behaviors (all 4 Group 2 FKs)
# ---------------------------------------------------------------------------


def test_fk_delete_behaviors_all_restrict(pg_session: Session) -> None:
    user, event = _seed_context(pg_session)
    # Use a separate submitter who does not own `event` so PostgreSQL reports
    # `fk_expense_claims_employee_id_users` rather than `fk_events_owner_id_users`.
    submitter = User(
        employee_code="EMP-G2-SUB",
        full_name="Submitter User",
        email="submitter.g2@example.com",
        department_id=user.department_id,
        role=UserRole.EMPLOYEE.value,
    )
    pg_session.add(submitter)
    pg_session.flush()

    claim = _seed_claim(
        pg_session,
        submitter,
        funding_type=FundingType.COMPANY_ADVANCE.value,
        event_id=event.id,
    )
    expense = _seed_expense(pg_session, claim)
    pg_session.add(
        Receipt(
            expense_id=expense.id,
            file_name="r.pdf",
            file_path="receipts/r.pdf",
            mime_type="application/pdf",
            file_hash="c" * 64,
        )
    )
    pg_session.flush()

    with pytest.raises(IntegrityError) as exc_info:
        with pg_session.begin_nested():
            pg_session.execute(text("DELETE FROM users WHERE id = :id"), {"id": submitter.id})
    assert _constraint_name(exc_info) == "fk_expense_claims_employee_id_users"

    with pytest.raises(IntegrityError) as exc_info:
        with pg_session.begin_nested():
            pg_session.execute(text("DELETE FROM events WHERE id = :id"), {"id": event.id})
    assert _constraint_name(exc_info) == "fk_expense_claims_event_id_events"

    with pytest.raises(IntegrityError) as exc_info:
        with pg_session.begin_nested():
            pg_session.execute(text("DELETE FROM expense_claims WHERE id = :id"), {"id": claim.id})
    assert _constraint_name(exc_info) == "fk_expenses_claim_id_expense_claims"

    with pytest.raises(IntegrityError) as exc_info:
        with pg_session.begin_nested():
            pg_session.execute(text("DELETE FROM expenses WHERE id = :id"), {"id": expense.id})
    assert _constraint_name(exc_info) == "fk_receipts_expense_id_expenses"
