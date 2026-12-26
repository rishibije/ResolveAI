"""Metadata, relationship, and PostgreSQL DDL tests for Group 3 (`extraction_results`)."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, DateTime, Numeric, String, Text, Uuid, inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateIndex, CreateTable

import app.models  # noqa: F401 - register Group 1, 2, and 3 models on Base.metadata
from app.db.base import Base
from app.models import ExtractionResult, ExtractionValidationStatus, Receipt

PG_DIALECT = postgresql.dialect()


def _table(name: str):
    return Base.metadata.tables[name]


def test_only_groups_1_to_3_tables_registered() -> None:
    expected = {
        "departments",
        "users",
        "events",
        "event_participants",
        "expense_claims",
        "expenses",
        "receipts",
        "extraction_results",
    }
    assert expected.issubset(Base.metadata.tables.keys())


def test_mappers_configure_without_errors() -> None:
    configure_mappers()


def test_extraction_result_columns_and_types() -> None:
    table = _table("extraction_results")
    assert set(table.columns.keys()) == {
        "id",
        "receipt_id",
        "engine_name",
        "raw_text",
        "extracted_data",
        "confidence_score",
        "validation_status",
        "created_at",
    }
    # Append-only table must not include updated_at
    assert "updated_at" not in table.columns

    assert isinstance(table.c.id.type, Uuid)
    assert table.c.id.primary_key is True
    assert table.c.receipt_id.nullable is False
    assert isinstance(table.c.engine_name.type, String)
    assert table.c.engine_name.type.length == 100
    assert table.c.engine_name.nullable is False
    assert isinstance(table.c.raw_text.type, Text)
    assert table.c.raw_text.nullable is True
    assert isinstance(table.c.extracted_data.type, JSONB)
    assert table.c.extracted_data.nullable is False
    assert isinstance(table.c.confidence_score.type, Numeric)
    assert (table.c.confidence_score.type.precision, table.c.confidence_score.type.scale) == (5, 4)
    assert table.c.confidence_score.nullable is True
    assert isinstance(table.c.validation_status.type, String)
    assert table.c.validation_status.type.length == 40
    assert table.c.validation_status.nullable is False
    assert isinstance(table.c.created_at.type, DateTime)
    assert table.c.created_at.type.timezone is True
    assert table.c.created_at.nullable is False


def test_foreign_key_and_bidirectional_relationship() -> None:
    table = _table("extraction_results")
    fk_map = {
        fk.parent.name: (fk.column.table.name, fk.column.name, fk.ondelete)
        for fk in table.foreign_keys
    }
    assert fk_map == {"receipt_id": ("receipts", "id", "RESTRICT")}

    receipt_mapper = inspect(Receipt)
    er_mapper = inspect(ExtractionResult)
    assert receipt_mapper.relationships["extraction_results"].back_populates == "receipt"
    assert er_mapper.relationships["receipt"].back_populates == "extraction_results"


def test_check_constraints_match_design() -> None:
    checks = {
        c.name: str(c.sqltext)
        for c in _table("extraction_results").constraints
        if isinstance(c, CheckConstraint)
    }
    assert checks["ck_extraction_results_confidence_score_range"] == (
        "confidence_score IS NULL OR (confidence_score >= 0 AND confidence_score <= 1)"
    )
    assert "ck_extraction_results_validation_status_valid" in checks
    for status in ExtractionValidationStatus:
        assert f"'{status.value}'" in checks["ck_extraction_results_validation_status_valid"]


def test_postgresql_index_and_ddl_compile() -> None:
    table = _table("extraction_results")
    indexes = {
        idx.name: str(CreateIndex(idx).compile(dialect=PG_DIALECT))
        for idx in table.indexes
    }
    assert "ix_extraction_results_receipt_id_created_at" in indexes
    assert "receipt_id, created_at DESC" in indexes["ix_extraction_results_receipt_id_created_at"]

    ddl = str(CreateTable(table).compile(dialect=PG_DIALECT))
    assert "UUID DEFAULT gen_random_uuid() NOT NULL" in ddl
    assert "JSONB NOT NULL" in ddl
    assert "NUMERIC(5, 4)" in ddl
    assert "TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in ddl
    assert "AT TIME ZONE" not in ddl
