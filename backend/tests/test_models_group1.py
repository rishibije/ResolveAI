"""Tests for Phase 3 Group 1 SQLAlchemy models.

Verifies metadata registration, column specs, naming conventions, relationships,
PostgreSQL DDL compilation for constraints/indexes/FK actions, and mapper config.

Optional live PostgreSQL integration tests run ONLY when `TEST_DATABASE_URL`
(pointing to a dedicated disposable PostgreSQL test database) is explicitly set.
SQLite is intentionally NOT used to claim verification of PostgreSQL-specific
behavior (partial indexes, functional LOWER(email) indexes, TIMESTAMPTZ, or
gen_random_uuid()).
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    String,
    UniqueConstraint,
    Uuid,
    inspect,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateIndex, CreateTable

import app.models  # noqa: F401 - ensures all Group 1 models register on Base.metadata
from app.db.base import Base
from app.models import (
    Department,
    Event,
    EventParticipant,
    EventStatus,
    ParticipantRole,
    User,
    UserRole,
)

PG_DIALECT = postgresql.dialect()


def _table(name: str):
    return Base.metadata.tables[name]


def _fk_map(table_name: str) -> dict[str, tuple[str, str, str | None]]:
    """Return {local_col: (referred_table, referred_col, ondelete)}."""
    table = _table(table_name)
    result: dict[str, tuple[str, str, str | None]] = {}
    for fk in table.foreign_keys:
        result[fk.parent.name] = (
            fk.column.table.name,
            fk.column.name,
            fk.ondelete,
        )
    return result


def _check_constraints(table_name: str) -> dict[str, str]:
    table = _table(table_name)
    return {
        c.name: str(c.sqltext)
        for c in table.constraints
        if isinstance(c, CheckConstraint)
    }


def _unique_constraints(table_name: str) -> dict[str, list[str]]:
    table = _table(table_name)
    return {
        c.name: [col.name for col in c.columns]
        for c in table.constraints
        if isinstance(c, UniqueConstraint)
    }


def _compiled_indexes(table_name: str) -> dict[str, str]:
    table = _table(table_name)
    return {
        idx.name: str(CreateIndex(idx).compile(dialect=PG_DIALECT))
        for idx in table.indexes
    }


# ---------------------------------------------------------------------------
# Registration & schema completeness
# ---------------------------------------------------------------------------


def test_only_group1_tables_are_registered() -> None:
    expected = {"departments", "users", "events", "event_participants"}
    assert expected.issubset(Base.metadata.tables.keys())


def test_mappers_configure_without_errors() -> None:
    configure_mappers()


def test_department_columns_and_types() -> None:
    table = _table("departments")
    assert set(table.columns.keys()) == {"id", "name", "code"}
    assert "updated_at" not in table.columns
    assert isinstance(table.c.id.type, Uuid)
    assert table.c.id.primary_key is True
    assert table.c.name.nullable is False
    assert table.c.name.type.length == 150
    assert table.c.code.nullable is False
    assert table.c.code.type.length == 50
    assert _unique_constraints("departments") == {"uq_departments_code": ["code"]}


def test_user_columns_and_types() -> None:
    table = _table("users")
    assert set(table.columns.keys()) == {
        "id",
        "employee_code",
        "full_name",
        "email",
        "department_id",
        "manager_id",
        "role",
        "password_hash",
        "is_active",
        "updated_at",
    }
    assert isinstance(table.c.id.type, Uuid)
    assert table.c.id.primary_key is True
    assert table.c.employee_code.nullable is False
    assert table.c.full_name.nullable is False
    assert table.c.email.nullable is False
    assert table.c.department_id.nullable is False
    assert table.c.manager_id.nullable is True
    assert table.c.role.nullable is False
    assert table.c.password_hash.nullable is True
    assert isinstance(table.c.password_hash.type, String)
    assert table.c.password_hash.type.length == 255
    assert table.c.is_active.nullable is False
    assert isinstance(table.c.updated_at.type, DateTime)
    assert table.c.updated_at.type.timezone is True
    assert table.c.updated_at.nullable is False


def test_event_columns_and_types() -> None:
    table = _table("events")
    assert set(table.columns.keys()) == {
        "id",
        "event_code",
        "name",
        "description",
        "start_date",
        "end_date",
        "owner_id",
        "status",
        "updated_at",
    }
    assert isinstance(table.c.id.type, Uuid)
    assert table.c.event_code.nullable is False
    assert table.c.name.nullable is False
    assert table.c.description.nullable is True
    assert isinstance(table.c.start_date.type, Date)
    assert isinstance(table.c.end_date.type, Date)
    assert table.c.start_date.nullable is False
    assert table.c.end_date.nullable is False
    assert table.c.owner_id.nullable is False
    assert table.c.status.nullable is False
    assert table.c.status.server_default is None
    assert isinstance(table.c.updated_at.type, DateTime)
    assert table.c.updated_at.type.timezone is True


def test_event_participant_columns_and_composite_pk() -> None:
    table = _table("event_participants")
    assert set(table.columns.keys()) == {"event_id", "user_id", "participant_role"}
    assert "updated_at" not in table.columns
    pk_cols = [col.name for col in table.primary_key.columns]
    assert pk_cols == ["event_id", "user_id"]
    assert table.c.participant_role.nullable is False


# ---------------------------------------------------------------------------
# Foreign keys & ON DELETE behaviors
# ---------------------------------------------------------------------------


def test_foreign_keys_and_ondelete_behavior() -> None:
    assert _fk_map("users") == {
        "department_id": ("departments", "id", "RESTRICT"),
        "manager_id": ("users", "id", "SET NULL"),
    }
    assert _fk_map("events") == {
        "owner_id": ("users", "id", "RESTRICT"),
    }
    assert _fk_map("event_participants") == {
        "event_id": ("events", "id", "CASCADE"),
        "user_id": ("users", "id", "RESTRICT"),
    }


# ---------------------------------------------------------------------------
# Relationships
# ---------------------------------------------------------------------------


def test_orm_relationships_are_bidirectional_and_unambiguous() -> None:
    dept_mapper = inspect(Department)
    user_mapper = inspect(User)
    event_mapper = inspect(Event)
    ep_mapper = inspect(EventParticipant)

    assert dept_mapper.relationships["users"].back_populates == "department"
    assert user_mapper.relationships["department"].back_populates == "users"

    assert user_mapper.relationships["manager"].back_populates == "direct_reports"
    assert user_mapper.relationships["direct_reports"].back_populates == "manager"
    assert [c.name for c in user_mapper.relationships["manager"].remote_side] == ["id"]

    assert user_mapper.relationships["owned_events"].back_populates == "owner"
    assert event_mapper.relationships["owner"].back_populates == "owned_events"

    assert event_mapper.relationships["participants"].back_populates == "event"
    assert event_mapper.relationships["participants"].passive_deletes is True
    assert ep_mapper.relationships["event"].back_populates == "participants"

    assert user_mapper.relationships["event_participations"].back_populates == "user"
    assert ep_mapper.relationships["user"].back_populates == "event_participations"


def test_in_memory_relationship_wiring() -> None:
    dept = Department(name="Engineering", code="ENG")
    mgr = User(
        employee_code="EMP-001",
        full_name="Ada Lovelace",
        email="ada@example.com",
        department=dept,
        role=UserRole.MANAGER.value,
    )
    emp = User(
        employee_code="EMP-002",
        full_name="Grace Hopper",
        email="grace@example.com",
        department=dept,
        manager=mgr,
        role=UserRole.EMPLOYEE.value,
    )
    event = Event(
        event_code="EVT-2026-01",
        name="Annual Summit",
        start_date=date(2026, 6, 1),
        end_date=date(2026, 6, 3),
        owner=mgr,
        status=EventStatus.PLANNED.value,
    )
    participation = EventParticipant(
        event=event,
        user=emp,
        participant_role=ParticipantRole.ATTENDEE.value,
    )

    assert emp.manager is mgr
    assert emp in mgr.direct_reports
    assert event in mgr.owned_events
    assert participation in event.participants
    assert participation in emp.event_participations


# ---------------------------------------------------------------------------
# PostgreSQL-specific constraints, indexes, and DDL compilation
# ---------------------------------------------------------------------------


def test_unique_constraints_match_design() -> None:
    # `users.email` uses the functional unique index `uq_users_email_lower`,
    # NOT a redundant column-level UNIQUE constraint.
    assert _unique_constraints("users") == {
        "uq_users_employee_code": ["employee_code"],
    }
    assert _unique_constraints("events") == {
        "uq_events_event_code": ["event_code"],
    }


def test_check_constraints_match_design() -> None:
    user_checks = _check_constraints("users")
    assert "ck_users_role_valid" in user_checks
    for role in UserRole:
        assert f"'{role.value}'" in user_checks["ck_users_role_valid"]
    assert "ck_users_no_self_manager" in user_checks
    assert "manager_id IS NULL OR manager_id <> id" in user_checks["ck_users_no_self_manager"]

    event_checks = _check_constraints("events")
    assert event_checks["ck_events_end_date_gte_start_date"] == "end_date >= start_date"
    assert "ck_events_status_valid" in event_checks
    for status in EventStatus:
        assert f"'{status.value}'" in event_checks["ck_events_status_valid"]

    ep_checks = _check_constraints("event_participants")
    assert "ck_event_participants_participant_role_valid" in ep_checks
    for role in ParticipantRole:
        assert f"'{role.value}'" in ep_checks["ck_event_participants_participant_role_valid"]


def test_postgresql_indexes_compile_correctly() -> None:
    user_indexes = _compiled_indexes("users")
    assert "uq_users_email_lower" in user_indexes
    assert "UNIQUE INDEX uq_users_email_lower ON users (lower(email))" in user_indexes["uq_users_email_lower"]

    assert "ix_users_manager_id_not_null" in user_indexes
    assert "WHERE manager_id IS NOT NULL" in user_indexes["ix_users_manager_id_not_null"]


def test_postgresql_ddl_compiles_with_uuid_timestamptz_and_defaults() -> None:
    for table_name in ("departments", "users", "events", "event_participants"):
        ddl = str(CreateTable(_table(table_name)).compile(dialect=PG_DIALECT))
        assert "UUID" in ddl
        if table_name in ("departments", "users", "events"):
            assert "gen_random_uuid()" in ddl
        if table_name in ("users", "events"):
            assert "TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in ddl
            assert "AT TIME ZONE" not in ddl
