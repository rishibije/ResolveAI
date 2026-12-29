"""Metadata, relationship, and PostgreSQL DDL tests for Group 4 models."""

from __future__ import annotations

from datetime import date

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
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

import app.models  # noqa: F401 - register Groups 1–4 on Base.metadata
from app.db.base import Base
from app.models import (
    Policy,
    PolicyRule,
    PolicyRuleSeverity,
    PolicyVersion,
    PolicyVersionStatus,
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


def test_all_19_core_tables_registered() -> None:
    core_tables = {
        "departments",
        "users",
        "events",
        "event_participants",
        "expense_claims",
        "expenses",
        "receipts",
        "extraction_results",
        "policies",
        "policy_versions",
        "policy_rules",
        "verification_runs",
        "exceptions",
        "approvals",
        "approval_history",
        "employee_advances",
        "advance_transactions",
        "reimbursements",
        "audit_logs",
    }
    assert core_tables.issubset(Base.metadata.tables.keys())
    assert set(Base.metadata.tables.keys()) - core_tables == {"user_identities"}


def test_mappers_configure_without_errors() -> None:
    configure_mappers()


def test_policy_columns_and_types() -> None:
    table = _table("policies")
    assert set(table.columns.keys()) == {
        "id",
        "policy_name",
        "description",
        "is_active",
        "updated_at",
    }
    assert isinstance(table.c.id.type, Uuid)
    assert table.c.policy_name.nullable is False
    assert table.c.policy_name.type.length == 200
    assert isinstance(table.c.description.type, Text)
    assert table.c.description.nullable is True
    assert isinstance(table.c.is_active.type, Boolean)
    assert table.c.is_active.nullable is False
    assert isinstance(table.c.updated_at.type, DateTime) and table.c.updated_at.type.timezone


def test_policy_version_columns_and_types() -> None:
    table = _table("policy_versions")
    assert set(table.columns.keys()) == {
        "id",
        "policy_id",
        "version_number",
        "document_path",
        "effective_from",
        "effective_to",
        "status",
        "updated_at",
    }
    assert isinstance(table.c.id.type, Uuid)
    assert table.c.policy_id.nullable is False
    assert isinstance(table.c.version_number.type, Integer)
    assert table.c.version_number.nullable is False
    assert isinstance(table.c.document_path.type, Text)
    assert table.c.document_path.nullable is False
    assert isinstance(table.c.effective_from.type, Date)
    assert table.c.effective_from.nullable is False
    assert isinstance(table.c.effective_to.type, Date)
    assert table.c.effective_to.nullable is True
    assert isinstance(table.c.status.type, String)
    assert table.c.status.type.length == 40
    assert table.c.status.server_default is None
    assert isinstance(table.c.updated_at.type, DateTime) and table.c.updated_at.type.timezone


def test_policy_rule_columns_and_types() -> None:
    table = _table("policy_rules")
    assert set(table.columns.keys()) == {
        "id",
        "policy_version_id",
        "rule_code",
        "category",
        "condition_json",
        "severity",
        "description",
    }
    assert "updated_at" not in table.columns
    assert isinstance(table.c.id.type, Uuid)
    assert table.c.policy_version_id.nullable is False
    assert table.c.rule_code.type.length == 80
    assert table.c.rule_code.nullable is False
    assert table.c.category.type.length == 100
    assert table.c.category.nullable is True
    assert isinstance(table.c.condition_json.type, JSONB)
    assert table.c.condition_json.type.none_as_null is True
    assert table.c.condition_json.nullable is False
    assert table.c.severity.type.length == 30
    assert table.c.severity.nullable is False
    assert isinstance(table.c.description.type, Text)
    assert table.c.description.nullable is False


def test_foreign_keys_and_relationships() -> None:
    assert _fk_map("policy_versions") == {"policy_id": ("policies", "id", "RESTRICT")}
    assert _fk_map("policy_rules") == {"policy_version_id": ("policy_versions", "id", "RESTRICT")}

    p_m = inspect(Policy)
    pv_m = inspect(PolicyVersion)
    pr_m = inspect(PolicyRule)

    assert p_m.relationships["versions"].back_populates == "policy"
    assert pv_m.relationships["policy"].back_populates == "versions"
    assert pv_m.relationships["rules"].back_populates == "policy_version"
    assert pr_m.relationships["policy_version"].back_populates == "rules"

    # In-memory wiring
    policy = Policy(policy_name="ResolveAI Master Expense Policy")
    pv = PolicyVersion(
        policy=policy,
        version_number=1,
        document_path="policies/master-v1.pdf",
        effective_from=date(2026, 1, 1),
        status=PolicyVersionStatus.ACTIVE.value,
    )
    rule = PolicyRule(
        policy_version=pv,
        rule_code="MEAL_DAILY_CAP",
        category="MEALS",
        condition_json={"max_amount": "1500.00", "currency": "INR"},
        severity=PolicyRuleSeverity.ERROR.value,
        description="Daily meal expenses must not exceed INR 1,500.",
    )
    assert pv in policy.versions
    assert rule in pv.rules


def test_unique_and_check_constraints_match_design() -> None:
    assert _unique_constraints("policy_versions") == {
        "uq_policy_versions_policy_id_version_number": ["policy_id", "version_number"],
    }
    assert _unique_constraints("policy_rules") == {
        "uq_policy_rules_policy_version_id_rule_code": ["policy_version_id", "rule_code"],
    }

    pv_checks = _check_constraints("policy_versions")
    assert pv_checks["ck_policy_versions_version_number_positive"] == "version_number > 0"
    assert pv_checks["ck_policy_versions_effective_to_gte_effective_from"] == (
        "effective_to IS NULL OR effective_to >= effective_from"
    )
    for st in PolicyVersionStatus:
        assert f"'{st.value}'" in pv_checks["ck_policy_versions_status_valid"]

    pr_checks = _check_constraints("policy_rules")
    for sev in PolicyRuleSeverity:
        assert f"'{sev.value}'" in pr_checks["ck_policy_rules_severity_valid"]


def test_postgresql_indexes_and_ddl_compile() -> None:
    p_idx = _compiled_indexes("policies")
    assert "UNIQUE INDEX uq_policies_name_lower ON policies (lower(policy_name))" in p_idx["uq_policies_name_lower"]
    assert "UNIQUE INDEX uq_policies_single_active ON policies (is_active) WHERE is_active = TRUE" in p_idx["uq_policies_single_active"]

    pv_idx = _compiled_indexes("policy_versions")
    assert "UNIQUE INDEX uq_policy_versions_single_active ON policy_versions (policy_id) WHERE status = 'ACTIVE'" in pv_idx["uq_policy_versions_single_active"]
    assert "ix_policy_versions_status_effective" in pv_idx

    pr_idx = _compiled_indexes("policy_rules")
    assert "ix_policy_rules_policy_version_id_category" in pr_idx

    for tname in ("policies", "policy_versions", "policy_rules"):
        ddl = str(CreateTable(_table(tname)).compile(dialect=PG_DIALECT))
        assert "UUID DEFAULT gen_random_uuid() NOT NULL" in ddl
        if tname in ("policies", "policy_versions"):
            assert "TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in ddl
            assert "AT TIME ZONE" not in ddl
        if tname == "policy_rules":
            assert "JSONB NOT NULL" in ddl
