"""Shared pytest fixtures for ResolveAI backend tests."""

from __future__ import annotations

from collections.abc import Generator
import os
from pathlib import Path
from typing import Optional
import uuid

from dotenv import dotenv_values
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import app.models  # noqa: F401 - register models on Base.metadata
from app.db.base import Base
from app.main import create_app

_BACKEND_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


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
    """Guard against accidentally connecting tests to resolveai_db or non-test DBs."""
    try:
        parsed = make_url(raw_url)
    except Exception as exc:
        raise pytest.UsageError(
            f"Invalid TEST_DATABASE_URL format ({type(exc).__name__})."
        ) from None

    if not parsed.drivername.startswith("postgresql"):
        pytest.skip("TEST_DATABASE_URL is not a PostgreSQL URL.")

    db_name = (parsed.database or "").lower()
    if db_name == "resolveai_db" or not (
        db_name == "resolveai_test_db" or db_name.endswith("_test_db")
    ):
        raise pytest.UsageError(
            f"Refusing to run integration tests against non-disposable database {db_name!r}. "
            "Use resolveai_test_db (or a *_test_db database)."
        )
    return raw_url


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
    engine = create_engine(
        safe_url,
        connect_args={"options": "-c timezone=utc", "connect_timeout": 5},
    )

    try:
        with engine.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
            conn.execute(text(f'SET search_path TO "{schema_name}"'))
            Base.metadata.create_all(bind=conn)
    except SQLAlchemyError as exc:
        engine.dispose()
        pytest.fail(
            f"Could not initialize disposable PostgreSQL test schema ({type(exc).__name__})."
        )

    try:
        yield engine, schema_name
    finally:
        try:
            with engine.begin() as conn:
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
