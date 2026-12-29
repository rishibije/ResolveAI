"""Metadata and PostgreSQL DDL tests for the user identity mapping."""

from sqlalchemy import CheckConstraint, DateTime, UniqueConstraint, Uuid, inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

import app.models  # noqa: F401 - register every model on Base.metadata
from app.db.base import Base
from app.models import User, UserIdentity


def test_user_identity_columns_constraints_and_foreign_key() -> None:
    table = Base.metadata.tables["user_identities"]

    assert set(table.columns.keys()) == {
        "id",
        "user_id",
        "issuer",
        "subject",
        "created_at",
    }
    assert isinstance(table.c.id.type, Uuid)
    assert table.c.id.primary_key
    assert table.c.user_id.nullable is False
    assert table.c.issuer.type.length == 255
    assert table.c.issuer.nullable is False
    assert table.c.subject.type.length == 255
    assert table.c.subject.nullable is False
    assert isinstance(table.c.created_at.type, DateTime)
    assert table.c.created_at.type.timezone is True
    assert table.c.created_at.server_default is not None

    unique_constraints = {
        constraint.name: [column.name for column in constraint.columns]
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert unique_constraints == {
        "uq_user_identities_issuer_subject": ["issuer", "subject"],
        "uq_user_identities_user_id_issuer": ["user_id", "issuer"],
    }

    checks = {
        constraint.name: str(constraint.sqltext)
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }
    assert checks == {
        "ck_user_identities_issuer_not_blank": "issuer ~ '[^[:space:]]'",
        "ck_user_identities_subject_not_blank": "subject ~ '[^[:space:]]'",
    }

    foreign_key = next(iter(table.c.user_id.foreign_keys))
    assert foreign_key.target_fullname == "users.id"
    assert foreign_key.ondelete == "CASCADE"


def test_user_identity_relationship_is_bidirectional_and_uses_database_cascade() -> None:
    user_relationship = inspect(User).relationships["identities"]
    identity_relationship = inspect(UserIdentity).relationships["user"]

    assert user_relationship.back_populates == "user"
    assert user_relationship.cascade.delete_orphan
    assert user_relationship.passive_deletes is True
    assert identity_relationship.back_populates == "identities"


def test_user_identity_ddl_uses_postgresql_uuid_and_timestamptz() -> None:
    ddl = str(
        CreateTable(Base.metadata.tables["user_identities"]).compile(
            dialect=postgresql.dialect()
        )
    )

    assert "UUID" in ddl
    assert "TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in ddl
    assert "gen_random_uuid()" in ddl
    assert "email" not in Base.metadata.tables["user_identities"].columns
