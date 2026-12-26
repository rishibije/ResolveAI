"""Metadata, relationship, and PostgreSQL DDL tests for Group 5 models."""

from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    inspect,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateIndex, CreateTable

import app.models  # noqa: F401 - register Groups 1–5 on Base.metadata
from app.db.base import Base
from app.models import (
    Exception,
    ExceptionSeverity,
    ExceptionStatus,
    Expense,
    ExpenseClaim,
    PolicyVersion,
    VerificationRun,
    VerificationStatus,
)

PG_DIALECT = postgresql.dialect()


def _table(name: str):
    return Base.metadata.tables[name]


def test_group5_tables_and_columns() -> None:
    assert {"verification_runs", "exceptions"}.issubset(Base.metadata.tables.keys())

    verification_runs = _table("verification_runs")
    assert set(verification_runs.columns.keys()) == {
        "id",
        "claim_id",
        "policy_version_id",
        "run_number",
        "overall_status",
        "results_json",
        "created_at",
    }
    assert isinstance(verification_runs.c.id.type, Uuid)
    assert isinstance(verification_runs.c.run_number.type, Integer)
    assert verification_runs.c.run_number.nullable is False
    assert isinstance(verification_runs.c.overall_status.type, String)
    assert verification_runs.c.overall_status.type.length == 40
    assert verification_runs.c.overall_status.nullable is False
    assert isinstance(verification_runs.c.results_json.type, JSONB)
    assert verification_runs.c.results_json.nullable is False
    assert isinstance(verification_runs.c.created_at.type, DateTime)
    assert verification_runs.c.created_at.type.timezone is True
    assert verification_runs.c.created_at.server_default is not None
    assert "updated_at" not in verification_runs.columns

    exceptions = _table("exceptions")
    assert set(exceptions.columns.keys()) == {
        "id",
        "verification_run_id",
        "expense_id",
        "exception_type",
        "severity",
        "description",
        "status",
        "resolution_note",
        "updated_at",
    }
    assert isinstance(exceptions.c.id.type, Uuid)
    assert exceptions.c.verification_run_id.nullable is False
    assert exceptions.c.expense_id.nullable is True
    assert exceptions.c.exception_type.type.length == 80
    assert exceptions.c.exception_type.nullable is False
    assert exceptions.c.severity.type.length == 30
    assert exceptions.c.severity.nullable is False
    assert isinstance(exceptions.c.description.type, Text)
    assert exceptions.c.description.nullable is False
    assert exceptions.c.status.type.length == 40
    assert exceptions.c.status.nullable is False
    assert str(exceptions.c.status.server_default.arg) == "'OPEN'"
    assert isinstance(exceptions.c.resolution_note.type, Text)
    assert exceptions.c.resolution_note.nullable is True
    assert isinstance(exceptions.c.updated_at.type, DateTime)
    assert exceptions.c.updated_at.type.timezone is True


def test_group5_foreign_keys_and_bidirectional_relationships() -> None:
    run_fks = {
        (fk.parent.name, fk.column.table.name, fk.column.name, fk.ondelete)
        for fk in _table("verification_runs").foreign_keys
    }
    assert run_fks == {
        ("claim_id", "expense_claims", "id", "RESTRICT"),
        ("policy_version_id", "policy_versions", "id", "RESTRICT"),
    }
    exception_fks = {
        (fk.parent.name, fk.column.table.name, fk.column.name, fk.ondelete)
        for fk in _table("exceptions").foreign_keys
    }
    assert exception_fks == {
        ("verification_run_id", "verification_runs", "id", "RESTRICT"),
        ("expense_id", "expenses", "id", "RESTRICT"),
    }

    configure_mappers()
    assert inspect(ExpenseClaim).relationships["verification_runs"].back_populates == "claim"
    assert inspect(PolicyVersion).relationships["verification_runs"].back_populates == "policy_version"
    assert inspect(VerificationRun).relationships["claim"].back_populates == "verification_runs"
    assert inspect(VerificationRun).relationships["policy_version"].back_populates == "verification_runs"
    assert inspect(VerificationRun).relationships["exceptions"].back_populates == "verification_run"
    assert inspect(Exception).relationships["verification_run"].back_populates == "exceptions"
    assert inspect(Exception).relationships["expense"].back_populates == "exceptions"
    assert inspect(Expense).relationships["exceptions"].back_populates == "expense"


def test_group5_constraints_and_indexes_match_design() -> None:
    verification_runs = _table("verification_runs")
    uniques = {
        constraint.name: [column.name for column in constraint.columns]
        for constraint in verification_runs.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert uniques == {
        "uq_verification_runs_claim_id_run_number": ["claim_id", "run_number"]
    }
    checks = {
        constraint.name: str(constraint.sqltext)
        for constraint in verification_runs.constraints
        if isinstance(constraint, CheckConstraint)
    }
    assert checks["ck_verification_runs_run_number_positive"] == "run_number > 0"
    for status in VerificationStatus:
        assert f"'{status.value}'" in checks["ck_verification_runs_overall_status_valid"]

    exceptions = _table("exceptions")
    exception_checks = {
        constraint.name: str(constraint.sqltext)
        for constraint in exceptions.constraints
        if isinstance(constraint, CheckConstraint)
    }
    for severity in ExceptionSeverity:
        assert f"'{severity.value}'" in exception_checks["ck_exceptions_severity_valid"]
    for status in ExceptionStatus:
        assert f"'{status.value}'" in exception_checks["ck_exceptions_status_valid"]

    run_indexes = {
        index.name: str(CreateIndex(index).compile(dialect=PG_DIALECT))
        for index in verification_runs.indexes
    }
    assert "ix_verification_runs_policy_version_id" in run_indexes
    exception_indexes = {
        index.name: str(CreateIndex(index).compile(dialect=PG_DIALECT))
        for index in exceptions.indexes
    }
    assert "ix_exceptions_verification_run_id" in exception_indexes
    assert "status IN ('OPEN', 'UNDER_REVIEW')" in exception_indexes["ix_exceptions_active_status"]
    assert "expense_id IS NOT NULL" in exception_indexes["ix_exceptions_expense_id_not_null"]

    for table_name in ("verification_runs", "exceptions"):
        ddl = str(CreateTable(_table(table_name)).compile(dialect=PG_DIALECT))
        assert "UUID DEFAULT gen_random_uuid() NOT NULL" in ddl
    assert "JSONB NOT NULL" in str(
        CreateTable(verification_runs).compile(dialect=PG_DIALECT)
    )
