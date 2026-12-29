"""Shared pytest fixtures for ResolveAI backend tests."""

from __future__ import annotations

from collections.abc import Generator
import os
from pathlib import Path
import re
import secrets
from typing import Optional
import uuid

from dotenv import dotenv_values
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

# Tests use a process-local signing secret, never a secret from backend/.env.
os.environ["JWT_SECRET_KEY"] = f"test-only-{secrets.token_urlsafe(48)}"

import app.models  # noqa: F401 - register models on Base.metadata
from app.db.base import Base
from app.main import create_app

_BACKEND_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
_APPROVED_TEST_DATABASE = "resolveai_test_db"
_APPROVED_TEST_ROLE = "resolveai_test_app"
_APPROVED_TEST_DRIVER = "postgresql+psycopg2"
_APPROVED_TEST_HOST = "localhost"
_APPROVED_TEST_PORT = 5433
_TEST_SCHEMA_PATTERN = re.compile(r"test_resolveai_g1_[0-9a-f]{10}")


def _resolve_test_database_url() -> Optional[str]:
    """Read TEST_DATABASE_URL from env (preferred) or only that key from backend/.env."""
    env_value = os.getenv("TEST_DATABASE_URL", "").strip()
    if env_value:
        return env_value
    if _BACKEND_ENV_PATH.exists():
        file_value = (dotenv_values(_BACKEND_ENV_PATH).get("TEST_DATABASE_URL") or "").strip()
        if file_value:
            return file_value
    return None


def _validate_disposable_pg_url(raw_url: str) -> str:
    """Require the exact local disposable database target before connecting."""
    try:
        parsed = make_url(raw_url)
    except Exception as exc:
        raise pytest.UsageError(
            f"Invalid TEST_DATABASE_URL format ({type(exc).__name__})."
        ) from None

    if (
        parsed.drivername != _APPROVED_TEST_DRIVER
        or parsed.username != _APPROVED_TEST_ROLE
    ):
        raise pytest.UsageError(
            "TEST_DATABASE_URL must use the dedicated psycopg2 test connection."
        )
    if (
        (parsed.host or "").lower() != _APPROVED_TEST_HOST
        or parsed.port != _APPROVED_TEST_PORT
        or parsed.database != _APPROVED_TEST_DATABASE
    ):
        raise pytest.UsageError(
            "Refusing database operations: TEST_DATABASE_URL must target "
            "localhost:5433/resolveai_test_db."
        )
    return raw_url


def _validate_test_database_identity(connection: Connection) -> None:
    """Require the approved database and dedicated non-superuser test role."""
    identity = connection.execute(
        text(
            "SELECT current_database() AS database_name, "
            "current_user AS role_name, role.rolcanlogin, role.rolsuper, "
            "role.rolcreatedb, role.rolcreaterole, role.rolreplication, "
            "role.rolbypassrls, role.rolinherit, "
            "EXISTS (SELECT 1 FROM pg_catalog.pg_roles "
            "WHERE rolname = :expected_role) AS test_role_exists, "
            "has_database_privilege(current_user, current_database(), "
            "'CONNECT') AS can_connect, "
            "has_database_privilege(current_user, current_database(), "
            "'CREATE') AS can_create, "
            "has_schema_privilege(current_user, 'public', "
            "'CREATE') AS public_create, "
            "EXISTS (SELECT 1 FROM pg_catalog.pg_class AS c "
            "JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') "
            "AND (has_table_privilege(current_user, c.oid, 'SELECT') "
            "OR has_table_privilege(current_user, c.oid, 'INSERT') "
            "OR has_table_privilege(current_user, c.oid, 'UPDATE') "
            "OR has_table_privilege(current_user, c.oid, 'DELETE'))) "
            "AS public_table_dml, "
            "pg_get_userbyid(database.datdba) AS database_owner, "
            "pg_get_userbyid(public_schema.nspowner) AS public_schema_owner "
            "FROM pg_catalog.pg_roles AS role "
            "JOIN pg_catalog.pg_database AS database "
            "ON database.datname = current_database() "
            "JOIN pg_catalog.pg_namespace AS public_schema "
            "ON public_schema.nspname = 'public' "
            "WHERE role.rolname = current_user"
        ),
        {"expected_role": _APPROVED_TEST_ROLE},
    ).one_or_none()

    if identity is None:
        raise pytest.UsageError(
            "Unable to verify the PostgreSQL test connection identity."
        )

    if not identity.test_role_exists:
        raise pytest.UsageError(
            "The dedicated test role is not provisioned; refusing test database operations."
        )
    if (
        identity.database_name != _APPROVED_TEST_DATABASE
        or identity.role_name != _APPROVED_TEST_ROLE
    ):
        raise pytest.UsageError(
            "Refusing test database operations: use the dedicated "
            "non-superuser test role on resolveai_test_db."
        )
    if (
        not identity.rolcanlogin
        or identity.rolsuper
        or identity.rolcreatedb
        or identity.rolcreaterole
        or identity.rolreplication
        or identity.rolbypassrls
        or identity.rolinherit
    ):
        raise pytest.UsageError(
            "Refusing test database operations: the test role must have "
            "restricted login attributes."
        )
    if not identity.can_connect or not identity.can_create:
        raise pytest.UsageError(
            "Refusing test database operations: the test role requires "
            "CONNECT and CREATE on resolveai_test_db."
        )
    if identity.public_create or identity.public_table_dml:
        raise pytest.UsageError(
            "Refusing test database operations: the test role must not create "
            "objects in public or access public tables."
        )
    if (
        identity.database_owner != "postgres"
        or identity.public_schema_owner != "pg_database_owner"
    ):
        raise pytest.UsageError(
            "Refusing test database operations: database or public schema "
            "ownership differs from the approved configuration."
        )


def _validate_test_schema_name(schema_name: str) -> None:
    if _TEST_SCHEMA_PATTERN.fullmatch(schema_name) is None:
        raise pytest.UsageError(
            "Refusing to create or remove an unrecognized temporary test schema."
        )


@pytest.fixture()
def client() -> Generator[TestClient, None, None]:
    """Return a TestClient bound to a fresh FastAPI app instance."""
    app = create_app()
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def pg_schema_engine() -> Generator[tuple[object, str], None, None]:
    """Create an isolated temporary schema inside resolveai_test_db for a test module.

    Never touches resolveai_db and never logs or prints database credentials.
    Drops only the randomly named temporary schema during teardown.
    """
    raw_url = _resolve_test_database_url()
    if not raw_url:
        pytest.skip("TEST_DATABASE_URL is not configured.")

    safe_url = _validate_disposable_pg_url(raw_url)
    schema_name = f"test_resolveai_g1_{uuid.uuid4().hex[:10]}"
    _validate_test_schema_name(schema_name)
    engine = create_engine(
        safe_url,
        connect_args={
            "options": "-c timezone=utc",
            "connect_timeout": 5,
        },
        hide_parameters=True,
    )

    try:
        with engine.begin() as conn:
            _validate_test_database_identity(conn)
            conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
            conn.execute(text(f'SET LOCAL search_path TO "{schema_name}"'))
            Base.metadata.create_all(bind=conn)
    except SQLAlchemyError as exc:
        engine.dispose()
        pytest.fail(
            f"Could not initialize disposable PostgreSQL test schema ({type(exc).__name__})."
        )
    except pytest.UsageError:
        engine.dispose()
        raise

    try:
        yield engine, schema_name
    finally:
        try:
            _validate_test_schema_name(schema_name)
            with engine.begin() as conn:
                _validate_test_database_identity(conn)
                conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            engine.dispose()


@pytest.fixture()
def pg_session(pg_schema_engine: tuple[object, str]) -> Generator[Session, None, None]:
    """Yield a PostgreSQL Session wrapped in a rolled-back outer transaction.

    Uses `join_transaction_mode="create_savepoint"` so tests can call
    `session.commit()` or `session.begin_nested()` and assert `IntegrityError`
    safely while every test rolls back completely on teardown.
    """
    engine, schema_name = pg_schema_engine
    connection: Connection = engine.connect()  # type: ignore[attr-defined]
    outer_tx = connection.begin()
    connection.execute(text(f'SET LOCAL search_path TO "{schema_name}"'))
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        if outer_tx.is_active:
            outer_tx.rollback()
        connection.close()
