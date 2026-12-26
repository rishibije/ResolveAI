"""Live PostgreSQL integration tests for the append-only audit log table."""

from __future__ import annotations

from datetime import datetime, timezone
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import AuditLog, Department, User, UserRole


def _constraint_name(exc_info: pytest.ExceptionInfo[IntegrityError]) -> str:
    diag = getattr(exc_info.value.orig, "diag", None)
    return getattr(diag, "constraint_name", None) or ""


def _seed_actor(session: Session) -> User:
    department = Department(name="Engineering", code="G8")
    session.add(department)
    session.flush()
    actor = User(
        employee_code="EMP-G8-1",
        full_name="Audited Actor",
        email="actor.g8@example.com",
        department_id=department.id,
        role=UserRole.MANAGER.value,
    )
    session.add(actor)
    session.flush()
    return actor


def _add_log(
    session: Session,
    *,
    actor_id: uuid.UUID | None,
    entity_id: uuid.UUID,
    entity_type: str = "expense_claim",
    action: str = "CLAIM_SUBMITTED",
    old_values: dict[str, object] | None = None,
    new_values: dict[str, object] | None = None,
    created_at: datetime | None = None,
) -> AuditLog:
    log = AuditLog(
        actor_id=actor_id,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        old_values=old_values,
        new_values=new_values,
        created_at=created_at,
    )
    session.add(log)
    session.flush()
    return log


def test_audit_log_required_fields_defaults_and_jsonb_round_trip(
    pg_session: Session,
) -> None:
    actor = _seed_actor(pg_session)
    entity_id = uuid.uuid4()
    old_values = {"status": "DRAFT", "amount": "125.00"}
    new_values = {"status": "SUBMITTED", "amount": "125.00", "metadata": {"source": "web"}}
    log = _add_log(
        pg_session,
        actor_id=actor.id,
        entity_id=entity_id,
        old_values=old_values,
        new_values=new_values,
    )
    pg_session.refresh(log)
    assert isinstance(log.id, uuid.UUID)
    assert log.created_at.tzinfo is not None
    assert log.created_at.utcoffset() == timezone.utc.utcoffset(log.created_at)
    assert log.old_values == old_values
    assert log.new_values == new_values
    assert log.actor.id == actor.id
    assert log.entity_id == entity_id

    system_log = _add_log(
        pg_session,
        actor_id=None,
        entity_id=entity_id,
        action="BACKGROUND_RECONCILIATION",
        entity_type="advance_transaction",
        old_values=None,
        new_values=None,
    )
    assert system_log.actor_id is None
    assert system_log.old_values is None
    assert system_log.new_values is None

    raw = pg_session.execute(
        text(
            "INSERT INTO audit_logs (entity_type, entity_id, action) "
            "VALUES ('system_job', :entity_id, 'JOB_COMPLETED') "
            "RETURNING id, actor_id, created_at"
        ),
        {"entity_id": uuid.uuid4()},
    ).one()
    assert isinstance(raw.id, uuid.UUID)
    assert raw.actor_id is None
    assert raw.created_at.tzinfo is not None

    for missing in ("entity_type", "entity_id", "action"):
        values = {
            "entity_type": "expense",
            "entity_id": uuid.uuid4(),
            "action": "EXPENSE_UPDATED",
            "actor_id": None,
        }
        values[missing] = None
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError):
                pg_session.add(AuditLog(**values))  # type: ignore[arg-type]
                pg_session.flush()


def test_audit_action_and_entity_are_open_strings(pg_session: Session) -> None:
    entity_id = uuid.uuid4()
    record = _add_log(
        pg_session,
        actor_id=None,
        entity_id=entity_id,
        entity_type="future_domain_entity",
        action="FUTURE_ACTION_NAME",
    )
    assert record.entity_type == "future_domain_entity"
    assert record.action == "FUTURE_ACTION_NAME"


def test_actor_foreign_key_rejects_unknown_user(pg_session: Session) -> None:
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _add_log(
                pg_session,
                actor_id=uuid.uuid4(),
                entity_id=uuid.uuid4(),
            )
    assert _constraint_name(exc_info) == "fk_audit_logs_actor_id_users"


def test_actor_delete_sets_null_and_preserves_audit_history(pg_session: Session) -> None:
    actor = _seed_actor(pg_session)
    entity_id = uuid.uuid4()
    first = _add_log(
        pg_session,
        actor_id=actor.id,
        entity_id=entity_id,
        action="CLAIM_CREATED",
        new_values={"status": "DRAFT"},
        created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )
    second = _add_log(
        pg_session,
        actor_id=actor.id,
        entity_id=entity_id,
        action="CLAIM_SUBMITTED",
        old_values={"status": "DRAFT"},
        new_values={"status": "SUBMITTED"},
        created_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
    )

    pg_session.execute(text("DELETE FROM users WHERE id = :id"), {"id": actor.id})
    pg_session.expire_all()
    history = (
        pg_session.query(AuditLog)
        .filter(AuditLog.entity_id == entity_id)
        .order_by(AuditLog.created_at)
        .all()
    )
    assert [row.id for row in history] == [first.id, second.id]
    assert [row.action for row in history] == ["CLAIM_CREATED", "CLAIM_SUBMITTED"]
    assert all(row.actor_id is None for row in history)
    assert history[0].new_values == {"status": "DRAFT"}
    assert history[1].old_values == {"status": "DRAFT"}
    assert history[1].new_values == {"status": "SUBMITTED"}
