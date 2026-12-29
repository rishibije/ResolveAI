"""Verify the password-hash migration preserves existing user records."""

from __future__ import annotations
import importlib.util
from pathlib import Path
import uuid

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Connection, inspect, text


_MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "alembic"
    / "versions"
    / "a8f4c20e791b_add_local_password_hash.py"
)
_MIGRATION_SPEC = importlib.util.spec_from_file_location(
    "resolveai_add_local_password_hash",
    _MIGRATION_PATH,
)
assert _MIGRATION_SPEC is not None and _MIGRATION_SPEC.loader is not None
password_migration = importlib.util.module_from_spec(_MIGRATION_SPEC)
_MIGRATION_SPEC.loader.exec_module(password_migration)


def test_password_hash_migration_is_nullable_and_keeps_existing_users(
    pg_schema_engine: tuple[object, str],
) -> None:
    engine, schema_name = pg_schema_engine
    connection: Connection = engine.connect()  # type: ignore[attr-defined]
    transaction = connection.begin()
    connection.execute(text(f'SET LOCAL search_path TO "{schema_name}"'))
    try:
        connection.execute(text("ALTER TABLE users DROP COLUMN password_hash"))
        department_id = uuid.uuid4()
        user_id = uuid.uuid4()
        connection.execute(
            text(
                "INSERT INTO departments (id, name, code) "
                "VALUES (:id, 'Existing Department', :code)"
            ),
            {"id": department_id, "code": f"AUTH-{uuid.uuid4().hex[:8]}"},
        )
        connection.execute(
            text(
                "INSERT INTO users "
                "(id, employee_code, full_name, email, department_id, role) "
                "VALUES (:id, :employee_code, 'Existing User', :email, "
                ":department_id, 'EMPLOYEE')"
            ),
            {
                "id": user_id,
                "employee_code": f"AUTH-{uuid.uuid4().hex[:8]}",
                "email": f"old-{uuid.uuid4().hex}@example.com",
                "department_id": department_id,
            },
        )

        assert password_migration.revision == "a8f4c20e791b"
        assert password_migration.down_revision == "309e129d35aa"
        with Operations.context(MigrationContext.configure(connection)):
            password_migration.upgrade()

        password_column = next(
            column
            for column in inspect(connection).get_columns("users")
            if column["name"] == "password_hash"
        )
        assert password_column["nullable"] is True
        assert connection.execute(
            text("SELECT full_name, password_hash FROM users WHERE id=:id"),
            {"id": user_id},
        ).one() == ("Existing User", None)
    finally:
        if transaction.is_active:
            transaction.rollback()
        connection.close()
