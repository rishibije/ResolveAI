"""Metadata, relationship, and PostgreSQL DDL tests for Group 7 models."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, DateTime, Numeric, String, UniqueConstraint, Uuid, inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateIndex, CreateTable

import app.models  # noqa: F401 - register Groups 1–7 on Base.metadata
from app.db.base import Base
from app.models import (
    AdvanceTransaction,
    AdvanceTransactionType,
    EmployeeAdvance,
    EmployeeAdvanceStatus,
    Event,
    Expense,
    ExpenseClaim,
    Reimbursement,
    ReimbursementStatus,
    ReimbursementType,
    User,
)

PG_DIALECT = postgresql.dialect()


def _table(name: str):
    return Base.metadata.tables[name]


def test_group7_columns_types_and_defaults() -> None:
    advances = _table("employee_advances")
    assert set(advances.columns.keys()) == {
        "id",
        "employee_id",
        "event_id",
        "allocated_amount",
        "currency",
        "allocated_at",
        "status",
        "updated_at",
    }
    assert isinstance(advances.c.id.type, Uuid)
    assert advances.c.employee_id.nullable is False
    assert advances.c.event_id.nullable is False
    assert isinstance(advances.c.allocated_amount.type, Numeric)
    assert (advances.c.allocated_amount.type.precision, advances.c.allocated_amount.type.scale) == (12, 2)
    assert advances.c.allocated_amount.nullable is False
    assert advances.c.currency.type.length == 3
    assert advances.c.currency.nullable is False
    assert isinstance(advances.c.allocated_at.type, DateTime)
    assert advances.c.allocated_at.type.timezone is True
    assert advances.c.allocated_at.server_default is not None
    assert advances.c.status.type.length == 40
    assert str(advances.c.status.server_default.arg) == "'ACTIVE'"
    assert isinstance(advances.c.updated_at.type, DateTime)
    assert advances.c.updated_at.type.timezone is True

    transactions = _table("advance_transactions")
    assert set(transactions.columns.keys()) == {
        "id",
        "advance_id",
        "expense_id",
        "transaction_type",
        "amount",
        "reference",
        "created_at",
    }
    assert isinstance(transactions.c.id.type, Uuid)
    assert transactions.c.advance_id.nullable is False
    assert transactions.c.expense_id.nullable is True
    assert transactions.c.transaction_type.type.length == 40
    assert transactions.c.transaction_type.nullable is False
    assert isinstance(transactions.c.amount.type, Numeric)
    assert (transactions.c.amount.type.precision, transactions.c.amount.type.scale) == (12, 2)
    assert transactions.c.amount.nullable is False
    assert transactions.c.reference.type.length == 120
    assert transactions.c.reference.nullable is True
    assert isinstance(transactions.c.created_at.type, DateTime)
    assert transactions.c.created_at.type.timezone is True
    assert "updated_at" not in transactions.columns

    reimbursements = _table("reimbursements")
    assert set(reimbursements.columns.keys()) == {
        "id",
        "claim_id",
        "employee_id",
        "reimbursement_type",
        "approved_amount",
        "paid_amount",
        "status",
        "payment_reference",
        "paid_at",
        "updated_at",
    }
    assert isinstance(reimbursements.c.id.type, Uuid)
    assert reimbursements.c.claim_id.nullable is False
    assert reimbursements.c.employee_id.nullable is False
    assert reimbursements.c.reimbursement_type.type.length == 30
    for column_name in ("approved_amount", "paid_amount"):
        assert isinstance(reimbursements.c[column_name].type, Numeric)
        assert (
            reimbursements.c[column_name].type.precision,
            reimbursements.c[column_name].type.scale,
        ) == (12, 2)
        assert reimbursements.c[column_name].nullable is False
    assert str(reimbursements.c.paid_amount.server_default.arg) == "0.00"
    assert reimbursements.c.status.type.length == 40
    assert str(reimbursements.c.status.server_default.arg) == "'PENDING'"
    assert reimbursements.c.payment_reference.type.length == 120
    assert reimbursements.c.payment_reference.nullable is True
    assert isinstance(reimbursements.c.paid_at.type, DateTime)
    assert reimbursements.c.paid_at.type.timezone is True
    assert reimbursements.c.paid_at.nullable is True
    assert isinstance(reimbursements.c.updated_at.type, DateTime)


def test_group7_foreign_keys_and_relationships() -> None:
    expected_foreign_keys = {
        "employee_advances": {
            ("employee_id", "users", "id", "RESTRICT"),
            ("event_id", "events", "id", "RESTRICT"),
        },
        "advance_transactions": {
            ("advance_id", "employee_advances", "id", "RESTRICT"),
            ("expense_id", "expenses", "id", "RESTRICT"),
        },
        "reimbursements": {
            ("claim_id", "expense_claims", "id", "RESTRICT"),
            ("employee_id", "users", "id", "RESTRICT"),
        },
    }
    for table_name, expected in expected_foreign_keys.items():
        actual = {
            (fk.parent.name, fk.column.table.name, fk.column.name, fk.ondelete)
            for fk in _table(table_name).foreign_keys
        }
        assert actual == expected

    configure_mappers()
    assert inspect(User).relationships["employee_advances"].back_populates == "employee"
    assert inspect(Event).relationships["employee_advances"].back_populates == "event"
    assert inspect(EmployeeAdvance).relationships["transactions"].back_populates == "advance"
    assert inspect(AdvanceTransaction).relationships["advance"].back_populates == "transactions"
    assert inspect(AdvanceTransaction).relationships["expense"].back_populates == "advance_transactions"
    assert inspect(Expense).relationships["advance_transactions"].back_populates == "expense"
    assert inspect(ExpenseClaim).relationships["reimbursement"].back_populates == "claim"
    assert inspect(Reimbursement).relationships["claim"].back_populates == "reimbursement"
    assert inspect(Reimbursement).relationships["employee"].back_populates == "reimbursements"
    assert inspect(User).relationships["reimbursements"].back_populates == "employee"

    assert "ALLOCATION" not in {transaction_type.value for transaction_type in AdvanceTransactionType}


def test_group7_checks_unique_constraints_indexes_and_ddl() -> None:
    advance_checks = {
        constraint.name: str(constraint.sqltext)
        for constraint in _table("employee_advances").constraints
        if isinstance(constraint, CheckConstraint)
    }
    assert advance_checks["ck_employee_advances_allocated_amount_positive"] == "allocated_amount > 0"
    assert advance_checks["ck_employee_advances_currency_format"] == "currency ~ '^[A-Z]{3}$'"
    for status in EmployeeAdvanceStatus:
        assert f"'{status.value}'" in advance_checks["ck_employee_advances_status_valid"]

    transaction_checks = {
        constraint.name: str(constraint.sqltext)
        for constraint in _table("advance_transactions").constraints
        if isinstance(constraint, CheckConstraint)
    }
    for transaction_type in AdvanceTransactionType:
        assert f"'{transaction_type.value}'" in transaction_checks[
            "ck_advance_transactions_transaction_type_valid"
        ]
    assert transaction_checks["ck_advance_transactions_amount_positive"] == "amount > 0"
    assert transaction_checks["ck_advance_transactions_expense_deduction_requires_expense"] == (
        "transaction_type <> 'EXPENSE_DEDUCTION' OR expense_id IS NOT NULL"
    )

    reimbursement_table = _table("reimbursements")
    unique_constraints = {
        constraint.name: [column.name for column in constraint.columns]
        for constraint in reimbursement_table.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert unique_constraints == {"uq_reimbursements_claim_id": ["claim_id"]}
    reimbursement_checks = {
        constraint.name: str(constraint.sqltext)
        for constraint in reimbursement_table.constraints
        if isinstance(constraint, CheckConstraint)
    }
    for reimbursement_type in ReimbursementType:
        assert f"'{reimbursement_type.value}'" in reimbursement_checks[
            "ck_reimbursements_reimbursement_type_valid"
        ]
    for status in ReimbursementStatus:
        assert f"'{status.value}'" in reimbursement_checks["ck_reimbursements_status_valid"]
    assert reimbursement_checks["ck_reimbursements_amounts_within_bounds"] == (
        "approved_amount > 0 AND paid_amount >= 0 AND paid_amount <= approved_amount"
    )

    advance_indexes = {
        index.name: str(CreateIndex(index).compile(dialect=PG_DIALECT))
        for index in _table("employee_advances").indexes
    }
    assert "ix_employee_advances_employee_id_event_id" in advance_indexes
    assert "ix_employee_advances_event_id" in advance_indexes

    transaction_indexes = {
        index.name: str(CreateIndex(index).compile(dialect=PG_DIALECT))
        for index in _table("advance_transactions").indexes
    }
    assert "advance_id, created_at" in transaction_indexes[
        "ix_advance_transactions_advance_id_created_at"
    ]
    assert "UNIQUE INDEX uq_advance_tx_expense_deduction ON advance_transactions (expense_id) " \
        "WHERE expense_id IS NOT NULL AND transaction_type = 'EXPENSE_DEDUCTION'" \
        in transaction_indexes["uq_advance_tx_expense_deduction"]

    reimbursement_indexes = {
        index.name: str(CreateIndex(index).compile(dialect=PG_DIALECT))
        for index in reimbursement_table.indexes
    }
    assert "ix_reimbursements_employee_id" in reimbursement_indexes
    for status in ("PENDING", "APPROVED", "PROCESSING", "PARTIALLY_PAID", "FAILED"):
        assert f"'{status}'" in reimbursement_indexes["ix_reimbursements_active_status"]
    assert "'PAID'" not in reimbursement_indexes["ix_reimbursements_active_status"]

    for name in ("employee_advances", "advance_transactions", "reimbursements"):
        ddl = str(CreateTable(_table(name)).compile(dialect=PG_DIALECT))
        assert "UUID DEFAULT gen_random_uuid() NOT NULL" in ddl
    assert "NUMERIC(12, 2)" in str(
        CreateTable(_table("employee_advances")).compile(dialect=PG_DIALECT)
    )
