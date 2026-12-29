"""Test the additive identity revision inside an isolated PostgreSQL schema."""

from __future__ import annotations

from collections.abc import Generator
import importlib.util
from pathlib import Path
import uuid

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Connection, create_engine, inspect, text
from sqlalchemy.exc import IntegrityError


_VERSIONS_PATH = Path(__file__).resolve().parents[1] / "alembic" / "versions"


def _load_revision(filename: str, module_name: str):
    spec = importlib.util.spec_from_file_location(
        module_name,
        _VERSIONS_PATH / filename,
    )
    assert spec is not None and spec.loader is not None
    revision = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(revision)
    return revision


identity_revision = _load_revision(
    "309e129d35aa_add_user_identities.py",
    "resolveai_add_user_identities",
)
hardening_revision = _load_revision(
    "de8e120f5857_database_hardening.py",
    "resolveai_database_hardening_for_identity_test",
)


def _names(connection: Connection, statement: str) -> set[str]:
    return set(connection.execute(text(statement)).scalars())


def _constraint_name(exc_info: pytest.ExceptionInfo[IntegrityError]) -> str:
    diagnostic = getattr(exc_info.value.orig, "diag", None)
    return getattr(diagnostic, "constraint_name", None) or ""


@pytest.fixture()
def migration_connection(
    pg_schema_engine: tuple[object, str],
) -> Generator[Connection, None, None]:
    engine, schema_name = pg_schema_engine
    connection = engine.connect()  # type: ignore[attr-defined]
    transaction = connection.begin()
    connection.execute(text(f'SET LOCAL search_path TO "{schema_name}"'))
    try:
        yield connection
    finally:
        if transaction.is_active:
            transaction.rollback()
        connection.close()


def test_identity_revision_is_additive_and_reversible(
    migration_connection: Connection,
) -> None:
    assert identity_revision.revision == "309e129d35aa"
    assert identity_revision.down_revision == "de8e120f5857"

    with Operations.context(MigrationContext.configure(migration_connection)):
        hardening_revision.upgrade()

    core_tables = _names(
        migration_connection,
        "SELECT tablename FROM pg_catalog.pg_tables "
        "WHERE schemaname = current_schema()",
    ) - {"user_identities"}
    original_triggers = _names(
        migration_connection,
        "SELECT tgname FROM pg_catalog.pg_trigger "
        "WHERE NOT tgisinternal "
        "AND tgrelid IN (SELECT oid FROM pg_catalog.pg_class "
        "WHERE relnamespace = current_schema()::regnamespace)",
    )
    original_functions = _names(
        migration_connection,
        "SELECT proname FROM pg_catalog.pg_proc "
        "WHERE pronamespace = current_schema()::regnamespace "
        "AND proname LIKE 'resolveai_%'",
    )
    assert len(core_tables) == 19
    assert len(original_triggers) == 20
    assert len(original_functions) == 6

    migration_connection.execute(text("DROP TABLE user_identities"))
    with Operations.context(MigrationContext.configure(migration_connection)):
        identity_revision.upgrade()

    table_names = _names(
        migration_connection,
        "SELECT tablename FROM pg_catalog.pg_tables "
        "WHERE schemaname = current_schema()",
    )
    assert table_names == core_tables | {"user_identities"}

    columns = {
        column["name"]: column
        for column in inspect(migration_connection).get_columns("user_identities")
    }
    assert set(columns) == {"id", "user_id", "issuer", "subject", "created_at"}
    assert "gen_random_uuid()" in str(columns["id"]["default"])
    assert columns["created_at"]["type"].timezone is True
    assert "now()" in str(columns["created_at"]["default"]).lower()

    inspector = inspect(migration_connection)
    primary_key = inspector.get_pk_constraint("user_identities")
    assert primary_key["constrained_columns"] == ["id"]
    assert primary_key["name"] == "pk_user_identities"

    unique_constraints = {
        constraint["name"]: constraint["column_names"]
        for constraint in inspector.get_unique_constraints("user_identities")
    }
    assert unique_constraints == {
        "uq_user_identities_issuer_subject": ["issuer", "subject"],
        "uq_user_identities_user_id_issuer": ["user_id", "issuer"],
    }

    foreign_keys = inspector.get_foreign_keys("user_identities")
    assert len(foreign_keys) == 1
    assert foreign_keys[0]["constrained_columns"] == ["user_id"]
    assert foreign_keys[0]["referred_table"] == "users"
    assert foreign_keys[0]["referred_columns"] == ["id"]
    assert foreign_keys[0]["options"]["ondelete"] == "CASCADE"

    checks = {
        constraint["name"]: constraint["sqltext"]
        for constraint in inspector.get_check_constraints("user_identities")
    }
    assert set(checks) == {
        "ck_user_identities_issuer_not_blank",
        "ck_user_identities_subject_not_blank",
    }
    assert all("[^[:space:]]" in expression for expression in checks.values())

    assert _names(
        migration_connection,
        "SELECT tgname FROM pg_catalog.pg_trigger "
        "WHERE NOT tgisinternal "
        "AND tgrelid IN (SELECT oid FROM pg_catalog.pg_class "
        "WHERE relnamespace = current_schema()::regnamespace)",
    ) == original_triggers
    assert _names(
        migration_connection,
        "SELECT proname FROM pg_catalog.pg_proc "
        "WHERE pronamespace = current_schema()::regnamespace "
        "AND proname LIKE 'resolveai_%'",
    ) == original_functions

    with Operations.context(MigrationContext.configure(migration_connection)):
        identity_revision.downgrade()

    assert not inspect(migration_connection).has_table("user_identities")
    assert _names(
        migration_connection,
        "SELECT tablename FROM pg_catalog.pg_tables "
        "WHERE schemaname = current_schema()",
    ) == core_tables


def test_migration_constraints_reject_blank_values_without_poisoning_transaction(
    migration_connection: Connection,
) -> None:
    assert identity_revision.down_revision == "de8e120f5857"

    migration_connection.execute(text("DROP TABLE user_identities"))
    with Operations.context(MigrationContext.configure(migration_connection)):
        identity_revision.upgrade()

    department_id = uuid.uuid4()
    user_id = uuid.uuid4()
    migration_connection.execute(
        text(
            "INSERT INTO departments (id, name, code) "
            "VALUES (:id, :name, :code)"
        ),
        {
            "id": department_id,
            "name": "Identity Migration Test",
            "code": f"IM-{uuid.uuid4().hex[:10].upper()}",
        },
    )
    migration_connection.execute(
        text(
            "INSERT INTO users "
            "(id, employee_code, full_name, email, department_id, role) "
            "VALUES (:id, :employee_code, :full_name, :email, :department_id, :role)"
        ),
        {
            "id": user_id,
            "employee_code": f"IM-{uuid.uuid4().hex[:10].upper()}",
            "full_name": "Identity Migration Test",
            "email": f"im-{uuid.uuid4().hex}@example.test",
            "department_id": department_id,
            "role": "EMPLOYEE",
        },
    )

    invalid_values = (
        ("", "empty-issuer-subject", "ck_user_identities_issuer_not_blank"),
        ("empty-subject-issuer", "", "ck_user_identities_subject_not_blank"),
        ("   ", "spaces-issuer-subject", "ck_user_identities_issuer_not_blank"),
        ("\t\t", "tabs-issuer-subject", "ck_user_identities_issuer_not_blank"),
        ("\n\r", "newlines-issuer-subject", "ck_user_identities_issuer_not_blank"),
        ("spaces-subject-issuer", "   ", "ck_user_identities_subject_not_blank"),
        ("tabs-subject-issuer", "\t\t", "ck_user_identities_subject_not_blank"),
        ("newlines-subject-issuer", "\n\r", "ck_user_identities_subject_not_blank"),
    )
    for issuer, subject, expected_constraint in invalid_values:
        with pytest.raises(IntegrityError) as exc_info:
            with migration_connection.begin_nested():
                migration_connection.execute(
                    text(
                        "INSERT INTO user_identities (user_id, issuer, subject) "
                        "VALUES (:user_id, :issuer, :subject)"
                    ),
                    {
                        "user_id": user_id,
                        "issuer": issuer,
                        "subject": subject,
                    },
                )
        assert _constraint_name(exc_info) == expected_constraint
        assert migration_connection.in_transaction()
        assert migration_connection.execute(
            text("SELECT count(*) FROM user_identities")
        ).scalar_one() == 0

    accepted = migration_connection.execute(
        text(
            "INSERT INTO user_identities (user_id, issuer, subject) "
            "VALUES (:user_id, :issuer, :subject) "
            "RETURNING id, user_id, issuer, subject, created_at"
        ),
        {
            "user_id": user_id,
            "issuer": "https://accounts.google.com",
            "subject": f"valid-subject-{uuid.uuid4()}",
        },
    ).one()
    assert accepted.id is not None
    assert accepted.user_id == user_id
    assert accepted.issuer == "https://accounts.google.com"
    assert accepted.subject.strip()
    assert accepted.created_at.tzinfo is not None
    assert migration_connection.execute(
        text("SELECT count(*) FROM user_identities")
    ).scalar_one() == 1


def test_preflight_transaction_is_not_shared_with_alembic_execution(
    pg_schema_engine: tuple[object, str],
) -> None:
    engine, schema_name = pg_schema_engine
    migration_engine = create_engine(
        engine.url,  # type: ignore[attr-defined]
        connect_args={
            "options": f"-c timezone=utc -c search_path={schema_name}",
            "connect_timeout": 5,
        },
        hide_parameters=True,
    )
    try:
        with migration_engine.connect() as validation_connection:
            validation_connection.execute(text("SELECT 1")).scalar_one()
            assert validation_connection.in_transaction()
            validation_connection.rollback()

        with migration_engine.connect() as execution_connection:
            assert not execution_connection.in_transaction()
            migration_context = MigrationContext.configure(execution_connection)
            with migration_context.begin_transaction():
                assert execution_connection.in_transaction()
                with Operations.context(migration_context):
                    execution_connection.execute(text("DROP TABLE user_identities"))
                    identity_revision.upgrade()
            assert not execution_connection.in_transaction()

        with migration_engine.connect() as verification_connection:
            assert inspect(verification_connection).has_table("user_identities")
    finally:
        migration_engine.dispose()
