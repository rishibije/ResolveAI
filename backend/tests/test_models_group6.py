"""Metadata, relationship, and PostgreSQL DDL tests for Group 6 models."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, DateTime, String, Text, UniqueConstraint, Uuid, inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateIndex, CreateTable

import app.models  # noqa: F401 - register Groups 1–6 on Base.metadata
from app.db.base import Base
from app.models import (
    Approval,
    ApprovalHistory,
    ApprovalStage,
    ApprovalStatus,
    ExpenseClaim,
    User,
    VerificationRun,
)

PG_DIALECT = postgresql.dialect()


def _table(name: str):
    return Base.metadata.tables[name]


def test_group6_table_columns_and_defaults() -> None:
    approvals = _table("approvals")
    assert set(approvals.columns.keys()) == {
        "id",
        "claim_id",
        "verification_run_id",
        "approver_id",
        "approval_stage",
        "status",
        "comments",
        "acted_at",
        "updated_at",
    }
    assert isinstance(approvals.c.id.type, Uuid)
    for column_name in ("claim_id", "verification_run_id", "approver_id"):
        assert isinstance(approvals.c[column_name].type, Uuid)
        assert approvals.c[column_name].nullable is False
    assert approvals.c.approval_stage.type.length == 40
    assert approvals.c.approval_stage.nullable is False
    assert approvals.c.status.type.length == 40
    assert approvals.c.status.nullable is False
    assert str(approvals.c.status.server_default.arg) == "'PENDING'"
    assert isinstance(approvals.c.comments.type, Text)
    assert approvals.c.comments.nullable is True
    assert isinstance(approvals.c.acted_at.type, DateTime)
    assert approvals.c.acted_at.type.timezone is True
    assert approvals.c.acted_at.nullable is True
    assert isinstance(approvals.c.updated_at.type, DateTime)
    assert approvals.c.updated_at.type.timezone is True

    history = _table("approval_history")
    assert set(history.columns.keys()) == {
        "id",
        "approval_id",
        "previous_status",
        "new_status",
        "changed_by",
        "comments",
        "created_at",
    }
    assert isinstance(history.c.id.type, Uuid)
    assert isinstance(history.c.approval_id.type, Uuid)
    assert history.c.approval_id.nullable is False
    assert history.c.previous_status.type.length == 40
    assert history.c.previous_status.nullable is True
    assert history.c.new_status.type.length == 40
    assert history.c.new_status.nullable is False
    assert isinstance(history.c.changed_by.type, Uuid)
    assert history.c.changed_by.nullable is False
    assert isinstance(history.c.comments.type, Text)
    assert history.c.comments.nullable is True
    assert isinstance(history.c.created_at.type, DateTime)
    assert history.c.created_at.type.timezone is True
    assert history.c.created_at.server_default is not None
    assert "updated_at" not in history.columns


def test_group6_foreign_keys_and_relationships() -> None:
    approval_fks = {
        (fk.parent.name, fk.column.table.name, fk.column.name, fk.ondelete)
        for fk in _table("approvals").foreign_keys
    }
    assert approval_fks == {
        ("claim_id", "expense_claims", "id", "RESTRICT"),
        ("verification_run_id", "verification_runs", "id", "RESTRICT"),
        ("approver_id", "users", "id", "RESTRICT"),
    }
    history_fks = {
        (fk.parent.name, fk.column.table.name, fk.column.name, fk.ondelete)
        for fk in _table("approval_history").foreign_keys
    }
    assert history_fks == {
        ("approval_id", "approvals", "id", "RESTRICT"),
        ("changed_by", "users", "id", "RESTRICT"),
    }

    configure_mappers()
    assert inspect(ExpenseClaim).relationships["approvals"].back_populates == "claim"
    assert inspect(VerificationRun).relationships["approvals"].back_populates == "verification_run"
    assert inspect(User).relationships["approvals"].back_populates == "approver"
    assert inspect(Approval).relationships["history"].back_populates == "approval"
    assert inspect(ApprovalHistory).relationships["approval"].back_populates == "history"
    assert inspect(ApprovalHistory).relationships["changed_by_user"].back_populates == "approval_history"
    assert inspect(User).relationships["approval_history"].back_populates == "changed_by_user"


def test_group6_constraints_indexes_and_ddl_match_design() -> None:
    approvals = _table("approvals")
    approval_checks = {
        check.name: str(check.sqltext)
        for check in approvals.constraints
        if isinstance(check, CheckConstraint)
    }
    assert approval_checks["ck_approvals_approval_stage_valid"] == (
        "approval_stage IN ('MANAGER', 'FINANCE')"
    )
    for status in ApprovalStatus:
        assert f"'{status.value}'" in approval_checks["ck_approvals_status_valid"]
    assert approval_checks["ck_approvals_acted_at_matches_status"] == (
        "(status = 'PENDING' AND acted_at IS NULL) "
        "OR (status <> 'PENDING' AND acted_at IS NOT NULL)"
    )
    approval_indexes = {
        index.name: str(CreateIndex(index).compile(dialect=PG_DIALECT))
        for index in approvals.indexes
    }
    assert "UNIQUE INDEX uq_approvals_pending_stage ON approvals (claim_id, approval_stage) WHERE status = 'PENDING'" in approval_indexes["uq_approvals_pending_stage"]
    assert "ix_approvals_approver_status" in approval_indexes
    assert "ix_approvals_verification_run_id" in approval_indexes
    assert "WHERE status = 'PENDING'" in approval_indexes["ix_approvals_pending_status"]

    history = _table("approval_history")
    history_checks = {
        check.name: str(check.sqltext)
        for check in history.constraints
        if isinstance(check, CheckConstraint)
    }
    for status in ApprovalStatus:
        assert f"'{status.value}'" in history_checks["ck_approval_history_new_status_valid"]
        assert f"'{status.value}'" in history_checks["ck_approval_history_previous_status_valid"]
    assert "previous_status IS NULL OR" in history_checks["ck_approval_history_previous_status_valid"]
    history_indexes = {
        index.name: str(CreateIndex(index).compile(dialect=PG_DIALECT))
        for index in history.indexes
    }
    assert "approval_id, created_at" in history_indexes[
        "ix_approval_history_approval_id_created_at"
    ]

    for name in ("approvals", "approval_history"):
        ddl = str(CreateTable(_table(name)).compile(dialect=PG_DIALECT))
        assert "UUID DEFAULT gen_random_uuid() NOT NULL" in ddl
