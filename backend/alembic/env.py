"""Alembic migration environment wired to ResolveAI settings and Base metadata."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import Connection, engine_from_config, pool, text

import app.models  # noqa: F401 - register all model tables on Base.metadata
from app.core.config import get_settings
from app.db.base import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _get_migration_url() -> str:
    settings = get_settings()
    url = settings.ALEMBIC_DATABASE_URL
    if not url:
        raise RuntimeError(
            "ALEMBIC_DATABASE_URL is required for Alembic. "
            "Configure a dedicated migration connection."
        )
    return url


def _validate_migration_identity(connection: Connection) -> None:
    identity = connection.execute(
        text(
            "SELECT current_user, "
            "has_schema_privilege(current_user, 'public', 'CREATE')"
        )
    ).one_or_none()
    if (
        identity is None
        or identity[0] == "resolveai_app"
        or not identity[1]
    ):
        raise RuntimeError(
            "Alembic requires a separate migration role with CREATE permission "
            "on the public schema."
        )


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode without opening a DB connection."""
    url = _get_migration_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode using the configured schema-owner role."""
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = _get_migration_url()

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args={"options": "-c timezone=utc"},
        hide_parameters=True,
    )

    try:
        with connectable.connect() as validation_connection:
            _validate_migration_identity(validation_connection)
            validation_connection.rollback()

        with connectable.connect() as connection:
            if connection.in_transaction():
                raise RuntimeError(
                    "Alembic execution connection must not have an active "
                    "transaction before configuration."
                )
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                compare_server_default=True,
            )

            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
