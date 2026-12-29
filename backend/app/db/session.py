"""Lazy SQLAlchemy 2.x engine creation and FastAPI session dependency."""

from collections.abc import Generator
import logging
from typing import Optional

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_engine: Optional[Engine] = None
_session_factory: Optional[sessionmaker[Session]] = None


def _build_engine() -> Engine:
    settings = get_settings()
    if not settings.DATABASE_URL:
        raise RuntimeError(
            "DATABASE_URL is not configured. Set DATABASE_URL in backend/.env "
            "or the environment before opening a database connection."
        )

    database_url = settings.DATABASE_URL
    if not database_url.startswith("postgresql"):
        raise RuntimeError("DATABASE_URL must configure a PostgreSQL connection.")

    # Enforce UTC session timezone and fail fast on unreachable hosts.
    connect_args: dict[str, object] = {
        "options": "-c timezone=utc",
        "connect_timeout": 5,
    }
    engine_kwargs: dict[str, object] = {
        "echo": settings.DB_ECHO,
        "pool_pre_ping": True,
        "future": True,
        "hide_parameters": True,
    }
    engine_kwargs.update(
        {
            "pool_size": settings.DB_POOL_SIZE,
            "max_overflow": settings.DB_MAX_OVERFLOW,
            "pool_recycle": settings.DB_POOL_RECYCLE,
            "connect_args": connect_args,
        }
    )

    engine: Optional[Engine] = None
    try:
        engine = create_engine(database_url, **engine_kwargs)
        with engine.connect() as connection:
            identity = connection.execute(
                text(
                    "SELECT current_user, role.rolsuper "
                    "FROM pg_catalog.pg_roles AS role "
                    "WHERE role.rolname = current_user"
                )
            ).one_or_none()
    except SQLAlchemyError as exc:
        if engine is not None:
            engine.dispose()
        logger.error(
            "Runtime database identity verification failed (%s).",
            type(exc).__name__,
        )
        raise RuntimeError(
            "Unable to verify the runtime database identity."
        ) from None

    if engine is None:
        raise RuntimeError("Unable to initialize the runtime database connection.")

    if (
        identity is None
        or identity[0] != "resolveai_app"
        or bool(identity[1])
    ):
        engine.dispose()
        raise RuntimeError(
            "Runtime database connection must use the non-superuser "
            "resolveai_app role."
        )

    return engine


def get_engine() -> Engine:
    """Return the lazily initialized singleton SQLAlchemy engine."""
    global _engine
    if _engine is None:
        _engine = _build_engine()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the lazily initialized session factory bound to the engine."""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
    return _session_factory


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a transactional database session."""
    session = get_session_factory()()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_database_connection() -> bool:
    """Execute a lightweight `SELECT 1` probe against PostgreSQL.

    Returns False without leaking credentials or DSN details on failure.
    """
    settings = get_settings()
    if not settings.DATABASE_URL:
        return False

    try:
        with get_engine().connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except (SQLAlchemyError, RuntimeError):
        logger.warning("Database connectivity check failed.")
        return False


def dispose_engine() -> None:
    """Dispose the active SQLAlchemy engine pool on application shutdown."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
        _engine = None
    _session_factory = None
