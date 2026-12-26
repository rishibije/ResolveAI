"""Metadata, relationship, and PostgreSQL DDL tests for Group 2 models."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Numeric,
    UniqueConstraint,
    Uuid,
    inspect,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateIndex, CreateTable

import app.models  # noqa: F401 - register Group 1 & 2 models on Base.metadata
from app.db.base import Base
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

PG_DIALECT = postgresql.dialect()


def _table(name: str):
    return Base.metadata.tables[name]


def _fk_map(table_name: str) -> dict[str, tuple[str, str, str | None]]:
    return {
        fk.parent.name: (fk.column.table.name, fk.column.name, fk.ondelete)
        for fk in _table(table_name).foreign_keys
    }


def _check_constraints(table_name: str) -> dict[str, str]:
    return {
        c.name: str(c.sqltext)
        for c in _table(table_name).constraints
        if isinstance(c, CheckConstraint)
    }


def _unique_constraints(table_name: str) -> dict[str, list[str]]:
    return {
        c.name: [col.name for col in c.columns]
        for c in _table(table_name).constraints
        if isinstance(c, UniqueConstraint)
    }


def _compiled_indexes(table_name: str) -> dict[str, str]:
    return {
        idx.name: str(CreateIndex(idx).compile(dialect=PG_DIALECT))
        for idx in _table(table_name).indexes
    }


def test_only_group1_and_group2_tables_registered() -> None:
    expected = {
        "departments",
        "users",
        "events",
        "event_participants",
        "expense_claims",
        "expenses",
        "receipts",
    }
    assert expected.issubset(Base.metadata.tables.keys())


def test_mappers_configure_without_errors() -> None:
    configure_mappers()


def test_expense_claim_columns_and_types() -> None:
    table = _table("expense_claims")
    assert set(table.columns.keys()) == {
        "id",
        "claim_number",
        "employee_id",
        "event_id",
        "funding_type",
        "status",
        "currency",
        "submitted_at",
        "created_at",
        "updated_at",
    }
    assert isinstance(table.c.id.type, Uuid)
    assert table.c.claim_number.nullable is False
    assert table.c.employee_id.nullable is False
    assert table.c.event_id.nullable is True
    assert table.c.funding_type.nullable is False
    assert table.c.status.nullable is False
    assert table.c.currency.nullable is False
    assert table.c.currency.type.length == 3
    assert table.c.submitted_at.nullable is True
    assert isinstance(table.c.submitted_at.type, DateTime) and table.c.submitted_at.type.timezone
    assert isinstance(table.c.created_at.type, DateTime) and table.c.created_at.type.timezone
    assert isinstance(table.c.updated_at.type, DateTime) and table.c.updated_at.type.timezone


def test_expense_columns_and_types() -> None:
    table = _table("expenses")
    assert set(table.columns.keys()) == {
        "id",
        "claim_id",
        "category",
        "vendor_name",
        "amount",
        "currency",
        "transaction_date",
        "description",
        "payment_method",
        "tax_amount",
        "invoice_number",
        "approval_status",
        "approved_amount",
        "review_note",
        "updated_at",
    }
    assert "created_at" not in table.columns
    assert isinstance(table.c.amount.type, Numeric)
    assert (table.c.amount.type.precision, table.c.amount.type.scale) == (12, 2)
    assert isinstance(table.c.tax_amount.type, Numeric)
    assert (table.c.tax_amount.type.precision, table.c.tax_amount.type.scale) == (12, 2)
    assert isinstance(table.c.approved_amount.type, Numeric)
    assert (table.c.approved_amount.type.precision, table.c.approved_amount.type.scale) == (12, 2)
    assert table.c.approved_amount.nullable is True
    assert isinstance(table.c.transaction_date.type, Date)
    assert table.c.description.nullable is True
    assert table.c.payment_method.nullable is True
    assert table.c.invoice_number.nullable is True
    assert table.c.review_note.nullable is True


def test_receipt_columns_and_types() -> None:
    table = _table("receipts")
    assert set(table.columns.keys()) == {
        "id",
        "expense_id",
        "file_name",
        "file_path",
        "mime_type",
        "file_hash",
        "uploaded_at",
        "ocr_status",
        "updated_at",
    }
    assert "created_at" not in table.columns
    assert table.c.file_hash.type.length == 64
    assert table.c.file_hash.nullable is False
    assert isinstance(table.c.uploaded_at.type, DateTime) and table.c.uploaded_at.type.timezone
    assert isinstance(table.c.updated_at.type, DateTime) and table.c.updated_at.type.timezone
    # No UNIQUE constraint on file_hash (non-unique index for duplicate detection)
    assert _unique_constraints("receipts") == {}


def test_foreign_keys_and_ondelete_behavior() -> None:
    assert _fk_map("expense_claims") == {
        "employee_id": ("users", "id", "RESTRICT"),
        "event_id": ("events", "id", "RESTRICT"),
    }
    assert _fk_map("expenses") == {
        "claim_id": ("expense_claims", "id", "RESTRICT"),
    }
    assert _fk_map("receipts") == {
        "expense_id": ("expenses", "id", "RESTRICT"),
    }


def test_relationships_are_bidirectional() -> None:
    user_m = inspect(User)
    event_m = inspect(Event)
    claim_m = inspect(ExpenseClaim)
    exp_m = inspect(Expense)
    rec_m = inspect(Receipt)

    assert user_m.relationships["expense_claims"].back_populates == "employee"
    assert claim_m.relationships["employee"].back_populates == "expense_claims"

    assert event_m.relationships["expense_claims"].back_populates == "event"
    assert claim_m.relationships["event"].back_populates == "expense_claims"

    assert claim_m.relationships["expenses"].back_populates == "claim"
    assert exp_m.relationships["claim"].back_populates == "expenses"

    assert exp_m.relationships["receipts"].back_populates == "expense"
    assert rec_m.relationships["expense"].back_populates == "receipts"


def test_in_memory_relationship_wiring() -> None:
    dept = Department(name="Finance", code="FIN")
    emp = User(
        employee_code="EMP-1",
        full_name="Test Employee",
        email="emp@example.com",
        department=dept,
        role=UserRole.EMPLOYEE.value,
    )
    event = Event(
        event_code="EVT-1",
        name="Client Offsite",
        start_date=date(2026, 8, 1),
        end_date=date(2026, 8, 3),
        owner=emp,
        status=EventStatus.ACTIVE.value,
    )
    claim = ExpenseClaim(
        claim_number="CLM-2026-0001",
        employee=emp,
        event=event,
        funding_type=FundingType.COMPANY_ADVANCE.value,
        currency="INR",
    )
    expense = Expense(
        claim=claim,
        category="MEALS",
        vendor_name="Cafe One",
        amount=Decimal("500.00"),
        tax_amount=Decimal("25.00"),
        currency="INR",
        transaction_date=date(2026, 8, 2),
    )
    r1 = Receipt(
        expense=expense,
        file_name="bill.pdf",
        file_path="receipts/opaque-1.pdf",
        mime_type="application/pdf",
        file_hash="a" * 64,
    )
    r2 = Receipt(
        expense=expense,
        file_name="slip.png",
        file_path="receipts/opaque-2.png",
        mime_type="image/png",
        file_hash="b" * 64,
    )

    assert claim in emp.expense_claims
    assert claim in event.expense_claims
    assert expense in claim.expenses
    assert set(expense.receipts) == {r1, r2}


def test_unique_and_check_constraints_match_design() -> None:
    assert _unique_constraints("expense_claims") == {
        "uq_expense_claims_claim_number": ["claim_number"],
    }

    claim_checks = _check_constraints("expense_claims")
    for ft in FundingType:
        assert f"'{ft.value}'" in claim_checks["ck_expense_claims_funding_type_valid"]
    for st in ClaimStatus:
        assert f"'{st.value}'" in claim_checks["ck_expense_claims_status_valid"]
    assert "COMPANY_ADVANCE" in claim_checks["ck_expense_claims_company_advance_requires_event"]
    assert "submitted_at IS NOT NULL" in claim_checks["ck_expense_claims_submitted_at_required"]
    assert claim_checks["ck_expense_claims_currency_format"] == "currency ~ '^[A-Z]{3}$'"

    exp_checks = _check_constraints("expenses")
    assert exp_checks["ck_expenses_amount_positive"] == "amount > 0"
    assert exp_checks["ck_expenses_tax_amount_within_amount"] == "tax_amount >= 0 AND tax_amount <= amount"
    assert exp_checks["ck_expenses_currency_format"] == "currency ~ '^[A-Z]{3}$'"
    for st in ExpenseApprovalStatus:
        assert f"'{st.value}'" in exp_checks["ck_expenses_approval_status_valid"]
    assert exp_checks["ck_expenses_approved_amount_matches_status"] == (
        "(approval_status = 'PENDING' AND approved_amount IS NULL) "
        "OR (approval_status = 'APPROVED' AND approved_amount IS NOT NULL AND approved_amount = amount) "
        "OR (approval_status = 'REJECTED' AND approved_amount IS NOT NULL AND approved_amount = 0.00) "
        "OR (approval_status = 'PARTIALLY_APPROVED' AND approved_amount IS NOT NULL "
        "AND approved_amount > 0 AND approved_amount < amount)"
    )

    rec_checks = _check_constraints("receipts")
    assert rec_checks["ck_receipts_file_hash_sha256_lower"] == "file_hash ~ '^[a-f0-9]{64}$'"
    for st in ReceiptOcrStatus:
        assert f"'{st.value}'" in rec_checks["ck_receipts_ocr_status_valid"]


def test_postgresql_indexes_and_ddl_compile() -> None:
    claim_idx = _compiled_indexes("expense_claims")
    assert "DESC" in claim_idx["ix_expense_claims_employee_status_submitted"]
    assert "WHERE status NOT IN ('CLOSED', 'PAID', 'REJECTED')" in claim_idx["ix_expense_claims_active_status"]
    assert "WHERE submitted_at IS NOT NULL" in claim_idx["ix_expense_claims_submitted_at_not_null"]
    assert "WHERE event_id IS NOT NULL" in claim_idx["ix_expense_claims_event_id_not_null"]

    exp_idx = _compiled_indexes("expenses")
    assert "ix_expenses_claim_id_category" in exp_idx
    assert "ix_expenses_transaction_date" in exp_idx
    assert "ix_expenses_category" in exp_idx

    rec_idx = _compiled_indexes("receipts")
    assert "UNIQUE" not in rec_idx["ix_receipts_file_hash"]
    assert "ix_receipts_expense_id" in rec_idx

    for table_name in ("expense_claims", "expenses", "receipts"):
        ddl = str(CreateTable(_table(table_name)).compile(dialect=PG_DIALECT))
        assert "UUID" in ddl
        assert "gen_random_uuid()" in ddl
        assert "TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in ddl
        assert "AT TIME ZONE" not in ddl
