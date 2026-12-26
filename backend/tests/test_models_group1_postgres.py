"""Live PostgreSQL integration tests for Group 1 models.

Runs exclusively against the disposable `resolveai_test_db` database configured
via `TEST_DATABASE_URL`, inside an isolated temporary schema where every test
rolls back its outer transaction. Never touches `resolveai_db` and never prints
connection credentials.
"""

from __future__ import annotations

from datetime import date, timezone
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Department,
    Event,
    EventParticipant,
    EventStatus,
    ParticipantRole,
    User,
    UserRole,
)


def _seed_department(session: Session, code: str = "ENG", name: str = "Engineering") -> Department:
    dept = Department(name=name, code=code)
    session.add(dept)
    session.flush()
    return dept


def _seed_user(
    session: Session,
    department: Department,
    *,
    employee_code: str,
    email: str,
    role: str = UserRole.EMPLOYEE.value,
    manager_id: uuid.UUID | None = None,
    full_name: str = "Test User",
) -> User:
    user = User(
        employee_code=employee_code,
        full_name=full_name,
        email=email,
        department_id=department.id,
        manager_id=manager_id,
        role=role,
    )
    session.add(user)
    session.flush()
    return user


def _seed_event(
    session: Session,
    owner: User,
    *,
    event_code: str = "EVT-2026-01",
    start_date: date = date(2026, 6, 1),
    end_date: date = date(2026, 6, 3),
    status: str = EventStatus.PLANNED.value,
) -> Event:
    event = Event(
        event_code=event_code,
        name="Annual Summit",
        start_date=start_date,
        end_date=end_date,
        owner_id=owner.id,
        status=status,
    )
    session.add(event)
    session.flush()
    return event


def _constraint_name(exc_info: pytest.ExceptionInfo[IntegrityError]) -> str:
    diag = getattr(exc_info.value.orig, "diag", None)
    return (getattr(diag, "constraint_name", None) or "")


# ---------------------------------------------------------------------------
# PostgreSQL uniqueness & CHECK constraints
# ---------------------------------------------------------------------------


def test_unique_department_code(pg_session: Session) -> None:
    _seed_department(pg_session, code="FIN", name="Finance")
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_department(pg_session, code="FIN", name="Finance Duplicate")
    assert _constraint_name(exc_info) == "uq_departments_code"


def test_unique_employee_code(pg_session: Session) -> None:
    dept = _seed_department(pg_session)
    _seed_user(pg_session, dept, employee_code="EMP-100", email="one@example.com")

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_user(pg_session, dept, employee_code="EMP-100", email="two@example.com")
    assert _constraint_name(exc_info) == "uq_users_employee_code"


def test_case_insensitive_email_uniqueness(pg_session: Session) -> None:
    dept = _seed_department(pg_session)
    _seed_user(pg_session, dept, employee_code="EMP-101", email="Alice.Smith@Example.com")

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_user(pg_session, dept, employee_code="EMP-102", email="alice.smith@example.com")
    assert _constraint_name(exc_info) == "uq_users_email_lower"


def test_invalid_user_role_rejected(pg_session: Session) -> None:
    dept = _seed_department(pg_session)
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_user(
                pg_session,
                dept,
                employee_code="EMP-103",
                email="badrole@example.com",
                role="SUPERUSER",
            )
    assert _constraint_name(exc_info) == "ck_users_role_valid"


def test_user_cannot_be_own_manager(pg_session: Session) -> None:
    dept = _seed_department(pg_session)
    self_id = uuid.uuid4()
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            user = User(
                id=self_id,
                employee_code="EMP-104",
                full_name="Self Manager",
                email="selfmgr@example.com",
                department_id=dept.id,
                manager_id=self_id,
                role=UserRole.MANAGER.value,
            )
            pg_session.add(user)
            pg_session.flush()
    assert _constraint_name(exc_info) == "ck_users_no_self_manager"


def test_invalid_event_date_range_rejected_and_same_day_allowed(pg_session: Session) -> None:
    dept = _seed_department(pg_session)
    owner = _seed_user(
        pg_session, dept, employee_code="EMP-105", email="owner@example.com", role=UserRole.MANAGER.value
    )

    # Same-day event (end_date == start_date) is valid
    same_day = _seed_event(
        pg_session,
        owner,
        event_code="EVT-SAME-DAY",
        start_date=date(2026, 7, 10),
        end_date=date(2026, 7, 10),
    )
    assert same_day.id is not None

    # end_date < start_date must fail
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_event(
                pg_session,
                owner,
                event_code="EVT-BAD-DATE",
                start_date=date(2026, 7, 10),
                end_date=date(2026, 7, 9),
            )
    assert _constraint_name(exc_info) == "ck_events_end_date_gte_start_date"


def test_invalid_event_status_rejected(pg_session: Session) -> None:
    dept = _seed_department(pg_session)
    owner = _seed_user(
        pg_session, dept, employee_code="EMP-106", email="evstatus@example.com", role=UserRole.MANAGER.value
    )
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_event(pg_session, owner, event_code="EVT-BAD-ST", status="ARCHIVED")
    assert _constraint_name(exc_info) == "ck_events_status_valid"


def test_duplicate_event_participant_rejected(pg_session: Session) -> None:
    dept = _seed_department(pg_session)
    owner = _seed_user(
        pg_session, dept, employee_code="EMP-107", email="evowner@example.com", role=UserRole.MANAGER.value
    )
    attendee = _seed_user(pg_session, dept, employee_code="EMP-108", email="att@example.com")
    event = _seed_event(pg_session, owner, event_code="EVT-DUP-PART")

    pg_session.add(
        EventParticipant(
            event_id=event.id,
            user_id=attendee.id,
            participant_role=ParticipantRole.ATTENDEE.value,
        )
    )
    pg_session.flush()

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                EventParticipant(
                    event_id=event.id,
                    user_id=attendee.id,
                    participant_role=ParticipantRole.ORGANIZER.value,
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "pk_event_participants"


def test_invalid_participant_role_rejected(pg_session: Session) -> None:
    dept = _seed_department(pg_session)
    owner = _seed_user(
        pg_session, dept, employee_code="EMP-109", email="prowner@example.com", role=UserRole.MANAGER.value
    )
    event = _seed_event(pg_session, owner, event_code="EVT-BAD-ROLE")

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                EventParticipant(
                    event_id=event.id,
                    user_id=owner.id,
                    participant_role="SPEAKER",
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "ck_event_participants_participant_role_valid"


# ---------------------------------------------------------------------------
# Foreign-key ON DELETE behavior (all 5 Group 1 FKs verified live)
# ---------------------------------------------------------------------------


def test_fk_delete_department_with_users_restricted(pg_session: Session) -> None:
    dept = _seed_department(pg_session, code="OPS", name="Operations")
    _seed_user(pg_session, dept, employee_code="EMP-201", email="ops@example.com")

    with pytest.raises(IntegrityError) as exc_info:
        with pg_session.begin_nested():
            pg_session.execute(text("DELETE FROM departments WHERE id = :id"), {"id": dept.id})
    assert _constraint_name(exc_info) == "fk_users_department_id_departments"


def test_fk_delete_manager_sets_direct_report_manager_null(pg_session: Session) -> None:
    dept = _seed_department(pg_session)
    manager = _seed_user(
        pg_session, dept, employee_code="EMP-202", email="mgr@example.com", role=UserRole.MANAGER.value
    )
    report = _seed_user(
        pg_session,
        dept,
        employee_code="EMP-203",
        email="report@example.com",
        manager_id=manager.id,
    )

    pg_session.execute(text("DELETE FROM users WHERE id = :id"), {"id": manager.id})
    pg_session.expire(report)
    refreshed_report = pg_session.get(User, report.id)
    assert refreshed_report is not None
    assert refreshed_report.manager_id is None


def test_fk_delete_event_owner_restricted(pg_session: Session) -> None:
    dept = _seed_department(pg_session)
    owner = _seed_user(
        pg_session, dept, employee_code="EMP-204", email="eowner@example.com", role=UserRole.MANAGER.value
    )
    _seed_event(pg_session, owner, event_code="EVT-OWN-LOCK")

    with pytest.raises(IntegrityError) as exc_info:
        with pg_session.begin_nested():
            pg_session.execute(text("DELETE FROM users WHERE id = :id"), {"id": owner.id})
    assert _constraint_name(exc_info) == "fk_events_owner_id_users"


def test_fk_delete_event_cascades_event_participants(pg_session: Session) -> None:
    dept = _seed_department(pg_session)
    owner = _seed_user(
        pg_session, dept, employee_code="EMP-205", email="cascown@example.com", role=UserRole.MANAGER.value
    )
    attendee = _seed_user(pg_session, dept, employee_code="EMP-206", email="cascatt@example.com")
    event = _seed_event(pg_session, owner, event_code="EVT-CASCADE")

    pg_session.add(
        EventParticipant(
            event_id=event.id,
            user_id=attendee.id,
            participant_role=ParticipantRole.ATTENDEE.value,
        )
    )
    pg_session.flush()

    pg_session.execute(text("DELETE FROM events WHERE id = :id"), {"id": event.id})
    remaining = pg_session.execute(
        text("SELECT COUNT(*) FROM event_participants WHERE event_id = :id"),
        {"id": event.id},
    ).scalar_one()
    assert remaining == 0
    # User record remains intact
    assert pg_session.get(User, attendee.id) is not None


def test_fk_delete_participant_user_restricted(pg_session: Session) -> None:
    dept = _seed_department(pg_session)
    owner = _seed_user(
        pg_session, dept, employee_code="EMP-207", email="partown@example.com", role=UserRole.MANAGER.value
    )
    attendee = _seed_user(pg_session, dept, employee_code="EMP-208", email="partlock@example.com")
    event = _seed_event(pg_session, owner, event_code="EVT-PART-LOCK")

    pg_session.add(
        EventParticipant(
            event_id=event.id,
            user_id=attendee.id,
            participant_role=ParticipantRole.COORDINATOR.value,
        )
    )
    pg_session.flush()

    with pytest.raises(IntegrityError) as exc_info:
        with pg_session.begin_nested():
            pg_session.execute(text("DELETE FROM users WHERE id = :id"), {"id": attendee.id})
    assert _constraint_name(exc_info) == "fk_event_participants_user_id_users"


# ---------------------------------------------------------------------------
# PostgreSQL server defaults & TIMESTAMPTZ UTC behavior
# ---------------------------------------------------------------------------


def test_server_defaults_gen_random_uuid_and_utc_timestamptz(pg_session: Session) -> None:
    dept_id = pg_session.execute(
        text("INSERT INTO departments (name, code) VALUES ('Legal', 'LEG') RETURNING id")
    ).scalar_one()
    assert isinstance(dept_id, uuid.UUID)

    row = pg_session.execute(
        text(
            "INSERT INTO users (employee_code, full_name, email, department_id, role) "
            "VALUES ('EMP-300', 'UTC Check', 'utc@example.com', :dept_id, 'EMPLOYEE') "
            "RETURNING id, is_active, updated_at"
        ),
        {"dept_id": dept_id},
    ).one()
    assert isinstance(row.id, uuid.UUID)
    assert row.is_active is True
    assert row.updated_at.tzinfo is not None
    assert row.updated_at.utcoffset() == timezone.utc.utcoffset(row.updated_at)
