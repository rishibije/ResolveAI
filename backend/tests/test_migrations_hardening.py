"""Migration-layer integrity tests using the isolated TEST_DATABASE_URL schema."""

from __future__ import annotations

from collections.abc import Generator
from datetime import date
import importlib.util
from pathlib import Path
import uuid

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.db.base import Base


_MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "alembic"
    / "versions"
    / "de8e120f5857_database_hardening.py"
)
_MIGRATION_SPEC = importlib.util.spec_from_file_location(
    "resolveai_database_hardening",
    _MIGRATION_PATH,
)
assert _MIGRATION_SPEC is not None and _MIGRATION_SPEC.loader is not None
hardening = importlib.util.module_from_spec(_MIGRATION_SPEC)
_MIGRATION_SPEC.loader.exec_module(hardening)


@pytest.fixture()
def hardened_connection(
    pg_schema_engine: tuple[object, str],
) -> Generator[Connection, None, None]:
    engine, schema_name = pg_schema_engine
    connection = engine.connect()  # type: ignore[attr-defined]
    transaction = connection.begin()
    connection.execute(text(f'SET LOCAL search_path TO "{schema_name}"'))
    with Operations.context(MigrationContext.configure(connection)):
        hardening.upgrade()
    try:
        yield connection
    finally:
        if transaction.is_active:
            transaction.rollback()
        connection.close()


def _insert(connection: Connection, table: str, **values: object) -> object:
    columns = ", ".join(values)
    parameters = ", ".join(
        f"CAST(:{column} AS jsonb)"
        if column in {"condition_json", "extracted_data", "results_json"}
        else f":{column}"
        for column in values
    )
    return connection.execute(
        text(f"INSERT INTO {table} ({columns}) VALUES ({parameters}) RETURNING id"),
        values,
    ).scalar_one()


def _seed_records(connection: Connection) -> dict[str, object]:
    department_id = _insert(
        connection,
        "departments",
        name="Hardening Tests",
        code=f"H{uuid.uuid4().hex[:6].upper()}",
    )
    employee_id = _insert(
        connection,
        "users",
        employee_code=f"EMP-{uuid.uuid4().hex[:8]}",
        full_name="Claim Employee",
        email=f"employee-{uuid.uuid4().hex}@example.test",
        department_id=department_id,
        role="EMPLOYEE",
    )
    approver_id = _insert(
        connection,
        "users",
        employee_code=f"EMP-{uuid.uuid4().hex[:8]}",
        full_name="Independent Approver",
        email=f"approver-{uuid.uuid4().hex}@example.test",
        department_id=department_id,
        role="MANAGER",
    )
    policy_id = _insert(
        connection,
        "policies",
        policy_name=f"Hardening Policy {uuid.uuid4()}",
    )
    version_id = _insert(
        connection,
        "policy_versions",
        policy_id=policy_id,
        version_number=1,
        document_path="policies/draft.pdf",
        effective_from=date(2026, 1, 1),
        status="DRAFT",
    )
    claim_id = _insert(
        connection,
        "expense_claims",
        claim_number=f"CLM-{uuid.uuid4().hex[:10]}",
        employee_id=employee_id,
        funding_type="PERSONAL",
        currency="USD",
    )
    expense_id = _insert(
        connection,
        "expenses",
        claim_id=claim_id,
        category="MEALS",
        vendor_name="Test Vendor",
        amount=12.50,
        currency="USD",
        transaction_date=date(2026, 1, 2),
    )
    receipt_id = _insert(
        connection,
        "receipts",
        expense_id=expense_id,
        file_name="receipt.jpg",
        file_path="receipts/receipt.jpg",
        mime_type="image/jpeg",
        file_hash="a" * 64,
    )
    extraction_id = _insert(
        connection,
        "extraction_results",
        receipt_id=receipt_id,
        engine_name="test-engine",
        extracted_data="{}",
        validation_status="VALID",
    )
    verification_id = _insert(
        connection,
        "verification_runs",
        claim_id=claim_id,
        policy_version_id=version_id,
        run_number=1,
        overall_status="PASSED",
        results_json="{}",
    )
    approval_id = _insert(
        connection,
        "approvals",
        claim_id=claim_id,
        verification_run_id=verification_id,
        approver_id=approver_id,
        approval_stage="MANAGER",
    )
    history_id = _insert(
        connection,
        "approval_history",
        approval_id=approval_id,
        new_status="APPROVED",
        changed_by=approver_id,
    )
    event_id = _insert(
        connection,
        "events",
        event_code=f"EVT-{uuid.uuid4().hex[:8]}",
        name="Hardening Test Event",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 2),
        owner_id=approver_id,
        status="PLANNED",
    )
    advance_id = _insert(
        connection,
        "employee_advances",
        employee_id=employee_id,
        event_id=event_id,
        allocated_amount=100.00,
        currency="USD",
    )
    transaction_id = _insert(
        connection,
        "advance_transactions",
        advance_id=advance_id,
        transaction_type="TOP_UP",
        amount=10.00,
    )
    audit_id = _insert(
        connection,
        "audit_logs",
        actor_id=employee_id,
        entity_type="expense_claim",
        entity_id=claim_id,
        action="CLAIM_CREATED",
    )
    return {
        "department_id": department_id,
        "employee_id": employee_id,
        "approver_id": approver_id,
        "policy_id": policy_id,
        "version_id": version_id,
        "claim_id": claim_id,
        "expense_id": expense_id,
        "receipt_id": receipt_id,
        "extraction_results": extraction_id,
        "verification_runs": verification_id,
        "approvals": approval_id,
        "approval_history": history_id,
        "events": event_id,
        "employee_advances": advance_id,
        "advance_transactions": transaction_id,
        "audit_logs": audit_id,
    }


def _expect_rejected(
    connection: Connection,
    statement: str,
    parameters: dict[str, object],
) -> None:
    with pytest.raises(DBAPIError):
        with connection.begin_nested():
            connection.execute(text(statement), parameters)


def test_hardening_revision_is_linear_and_targets_registered_tables() -> None:
    assert hardening.revision == "de8e120f5857"
    assert hardening.down_revision == "c35f18eec32c"
    assert len(Base.metadata.tables) == 20
    assert "user_identities" in Base.metadata.tables


def test_upgrade_installs_expected_triggers_and_safe_downgrade_removes_them(
    hardened_connection: Connection,
) -> None:
    triggers = set(
        hardened_connection.execute(
            text(
                "SELECT tgname FROM pg_trigger "
                "WHERE NOT tgisinternal "
                "AND tgrelid IN (SELECT oid FROM pg_class "
                "WHERE relnamespace = current_schema()::regnamespace)"
            )
        ).scalars()
    )
    expected = {
        *(f"trg_{table}_updated_at" for table in (
            "users", "events", "expense_claims", "expenses", "receipts",
            "policies", "policy_versions", "exceptions", "approvals",
            "employee_advances", "reimbursements",
        )),
        *(f"trg_{table}_append_only" for table in (
            "audit_logs", "approval_history", "extraction_results",
            "advance_transactions", "verification_runs",
        )),
        "trg_expense_claims_employee_immutable",
        "trg_approvals_no_self_approval",
        "trg_policy_versions_lifecycle",
        "trg_policy_rules_draft_only",
    }
    assert triggers == expected

    with Operations.context(MigrationContext.configure(hardened_connection)):
        hardening.downgrade()
    assert hardened_connection.execute(
        text(
            "SELECT count(*) FROM pg_trigger "
            "WHERE NOT tgisinternal "
            "AND tgrelid IN (SELECT oid FROM pg_class "
            "WHERE relnamespace = current_schema()::regnamespace)"
        )
    ).scalar_one() == 0
    assert hardened_connection.execute(
        text(
            "SELECT count(*) FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = current_schema() "
            "AND p.proname LIKE 'resolveai_%'"
        )
    ).scalar_one() == 0


def test_published_policy_versions_and_rules_are_protected(
    hardened_connection: Connection,
) -> None:
    records = _seed_records(hardened_connection)
    version_id = records["version_id"]
    rule_id = _insert(
        hardened_connection,
        "policy_rules",
        policy_version_id=version_id,
        rule_code="MEAL_LIMIT",
        condition_json="{}",
        severity="WARNING",
        description="Deterministic test rule",
    )

    hardened_connection.execute(
        text("UPDATE policy_versions SET document_path='policies/revised.pdf' WHERE id=:id"),
        {"id": version_id},
    )
    hardened_connection.execute(
        text("UPDATE policy_versions SET status='ACTIVE' WHERE id=:id"),
        {"id": version_id},
    )

    _expect_rejected(
        hardened_connection,
        "UPDATE policy_versions SET document_path='policies/changed.pdf' WHERE id=:id",
        {"id": version_id},
    )
    _expect_rejected(
        hardened_connection,
        "DELETE FROM policy_versions WHERE id=:id",
        {"id": version_id},
    )
    _expect_rejected(
        hardened_connection,
        "INSERT INTO policy_rules "
        "(policy_version_id, rule_code, condition_json, severity, description) "
        "VALUES (:id, 'NEW_RULE', '{}', 'INFO', 'New rule')",
        {"id": version_id},
    )
    _expect_rejected(
        hardened_connection,
        "UPDATE policy_rules SET description='changed' WHERE id=:id",
        {"id": rule_id},
    )
    _expect_rejected(
        hardened_connection,
        "DELETE FROM policy_rules WHERE id=:id",
        {"id": rule_id},
    )
    _expect_rejected(
        hardened_connection,
        "UPDATE policy_versions SET status='ARCHIVED' WHERE id=:id",
        {"id": version_id},
    )

    hardened_connection.execute(
        text(
            "UPDATE policy_versions SET status='SUPERSEDED', "
            "effective_to='2026-12-31' WHERE id=:id"
        ),
        {"id": version_id},
    )
    hardened_connection.execute(
        text("UPDATE policy_versions SET status='ARCHIVED' WHERE id=:id"),
        {"id": version_id},
    )
    assert hardened_connection.execute(
        text("SELECT status FROM policy_versions WHERE id=:id"),
        {"id": version_id},
    ).scalar_one() == "ARCHIVED"


def test_self_approval_and_claim_owner_changes_are_rejected(
    hardened_connection: Connection,
) -> None:
    records = _seed_records(hardened_connection)
    claim_id = records["claim_id"]
    verification_id = records["verification_runs"]
    employee_id = records["employee_id"]
    approver_id = records["approver_id"]

    _expect_rejected(
        hardened_connection,
        "INSERT INTO approvals "
        "(claim_id, verification_run_id, approver_id, approval_stage) "
        "VALUES (:claim_id, :run_id, :employee_id, 'FINANCE')",
        {"claim_id": claim_id, "run_id": verification_id, "employee_id": employee_id},
    )
    _expect_rejected(
        hardened_connection,
        "UPDATE approvals SET approver_id=:employee_id WHERE id=:approval_id",
        {
            "employee_id": employee_id,
            "approval_id": records["approvals"],
        },
    )
    _expect_rejected(
        hardened_connection,
        "UPDATE expense_claims SET employee_id=:approver_id WHERE id=:claim_id",
        {"approver_id": approver_id, "claim_id": claim_id},
    )
    assert hardened_connection.execute(
        text("SELECT employee_id FROM expense_claims WHERE id=:id"),
        {"id": claim_id},
    ).scalar_one() == employee_id


def test_all_append_only_tables_reject_update_and_delete(
    hardened_connection: Connection,
) -> None:
    records = _seed_records(hardened_connection)
    tables = (
        "audit_logs",
        "approval_history",
        "extraction_results",
        "advance_transactions",
        "verification_runs",
    )
    for table in tables:
        record_id = records[table]
        _expect_rejected(
            hardened_connection,
            f"UPDATE {table} SET id=id WHERE id=:id",
            {"id": record_id},
        )
        _expect_rejected(
            hardened_connection,
            f"DELETE FROM {table} WHERE id=:id",
            {"id": record_id},
        )
        assert hardened_connection.execute(
            text(f"SELECT count(*) FROM {table} WHERE id=:id"),
            {"id": record_id},
        ).scalar_one() == 1


def test_raw_sql_updates_refresh_updated_at(
    hardened_connection: Connection,
) -> None:
    records = _seed_records(hardened_connection)
    employee_id = records["employee_id"]
    hardened_connection.execute(
        text(
            "UPDATE users SET updated_at='2000-01-01T00:00:00Z' "
            "WHERE id=:id"
        ),
        {"id": employee_id},
    )
    updated_at = hardened_connection.execute(
        text("SELECT updated_at FROM users WHERE id=:id"),
        {"id": employee_id},
    ).scalar_one()
    assert updated_at.year > 2000

    updated_trigger_count = hardened_connection.execute(
        text(
            "SELECT count(*) FROM pg_trigger "
            "WHERE NOT tgisinternal AND tgname LIKE 'trg%updated_at' "
            "AND tgrelid IN (SELECT oid FROM pg_class "
            "WHERE relnamespace = current_schema()::regnamespace)"
        )
    ).scalar_one()
    assert updated_trigger_count == 11
