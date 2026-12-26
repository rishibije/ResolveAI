"""Metadata, relationship, and PostgreSQL DDL tests for the AuditLog model."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, DateTime, UniqueConstraint, Uuid, inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateIndex, CreateTable

import app.models  # noqa: F401 - register all 19 core models on Base.metadata
from app.db.base import Base
from app.models import AuditLog, User

PG_DIALECT = postgresql.dialect()


def test_audit_log_columns_types_and_nullability() -> None:
    table = Base.metadata.tables["audit_logs"]
    assert set(table.columns.keys()) == {
        "id",
        "actor_id",
        "entity_type",
        "entity_id",
        "action",
        "old_values",
        "new_values",
        "created_at",
    }

    assert isinstance(table.c.id.type, Uuid)
    assert table.c.id.primary_key is True
    assert isinstance(table.c.actor_id.type, Uuid)
    assert table.c.actor_id.nullable is True
    assert table.c.entity_type.type.length == 80
    assert table.c.entity_type.nullable is False
    assert isinstance(table.c.entity_id.type, Uuid)
    assert table.c.entity_id.nullable is False
    assert not table.c.entity_id.foreign_keys
    assert table.c.action.type.length == 80
    assert table.c.action.nullable is False
    for column_name in ("old_values", "new_values"):
        assert isinstance(table.c[column_name].type, JSONB)
        assert table.c[column_name].type.none_as_null is True
        assert table.c[column_name].nullable is True
    assert isinstance(table.c.created_at.type, DateTime)
    assert table.c.created_at.type.timezone is True
    assert table.c.created_at.nullable is False
    assert table.c.created_at.server_default is not None
    assert "updated_at" not in table.columns


def test_audit_log_actor_foreign_key_and_relationship() -> None:
    table = Base.metadata.tables["audit_logs"]
    assert len(table.foreign_keys) == 1
    foreign_key = next(iter(table.foreign_keys))
    assert foreign_key.parent.name == "actor_id"
    assert foreign_key.column.table.name == "users"
    assert foreign_key.column.name == "id"
    assert foreign_key.ondelete == "SET NULL"

    configure_mappers()
    assert inspect(AuditLog).relationships["actor"].back_populates == "audit_logs"
    assert inspect(User).relationships["audit_logs"].back_populates == "actor"


def test_audit_log_has_only_design_indexes_and_compiles_postgresql_ddl() -> None:
    table = Base.metadata.tables["audit_logs"]
    assert not [
        constraint
        for constraint in table.constraints
        if isinstance(constraint, (CheckConstraint, UniqueConstraint))
    ]
    indexes = {
        index.name: str(CreateIndex(index).compile(dialect=PG_DIALECT))
        for index in table.indexes
    }
    assert set(indexes) == {
        "ix_audit_logs_entity_type_entity_id_created_at",
        "ix_audit_logs_actor_id_created_at_not_null",
    }
    assert "entity_type, entity_id, created_at DESC" in indexes[
        "ix_audit_logs_entity_type_entity_id_created_at"
    ]
    assert "actor_id, created_at DESC" in indexes[
        "ix_audit_logs_actor_id_created_at_not_null"
    ]
    assert "WHERE actor_id IS NOT NULL" in indexes[
        "ix_audit_logs_actor_id_created_at_not_null"
    ]

    ddl = str(CreateTable(table).compile(dialect=PG_DIALECT))
    assert "UUID DEFAULT gen_random_uuid() NOT NULL" in ddl
    assert "actor_id UUID" in ddl
    assert "entity_id UUID NOT NULL" in ddl
    assert "old_values JSONB" in ddl
    assert "new_values JSONB" in ddl
    assert "TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in ddl
