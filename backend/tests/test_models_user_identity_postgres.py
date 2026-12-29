"""PostgreSQL constraint tests for user identities in the isolated test schema."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Department, User, UserIdentity, UserRole


def _seed_user(session: Session, employee_code: str, email: str) -> User:
    department = Department(
        name="Identity Test Department",
        code=f"ID-{uuid.uuid4().hex[:10].upper()}",
    )
    user = User(
        employee_code=employee_code,
        full_name="Identity Test User",
        email=email,
        department=department,
        role=UserRole.EMPLOYEE.value,
    )
    session.add(user)
    session.flush()
    return user


def _constraint_name(exc_info: pytest.ExceptionInfo[IntegrityError]) -> str:
    diagnostic = getattr(exc_info.value.orig, "diag", None)
    return getattr(diagnostic, "constraint_name", None) or ""


def test_valid_user_identity_creation_uses_server_timestamp(
    pg_session: Session,
) -> None:
    user = _seed_user(pg_session, "IDN-001", "identity-1@example.test")
    identity = UserIdentity(
        user_id=user.id,
        issuer="https://accounts.google.com",
        subject="google-subject-1",
    )
    pg_session.add(identity)
    pg_session.flush()

    assert identity.id is not None
    assert identity.created_at is not None
    assert identity.created_at.tzinfo is not None
    assert identity in user.identities


def test_duplicate_issuer_subject_is_rejected(pg_session: Session) -> None:
    first_user = _seed_user(pg_session, "IDN-002", "identity-2@example.test")
    second_user = _seed_user(pg_session, "IDN-003", "identity-3@example.test")
    pg_session.add(
        UserIdentity(
            user_id=first_user.id,
            issuer="https://accounts.google.com",
            subject="duplicate-subject",
        )
    )
    pg_session.flush()

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                UserIdentity(
                    user_id=second_user.id,
                    issuer="https://accounts.google.com",
                    subject="duplicate-subject",
                )
            )
            pg_session.flush()

    assert _constraint_name(exc_info) == "uq_user_identities_issuer_subject"


def test_duplicate_user_issuer_is_rejected(pg_session: Session) -> None:
    user = _seed_user(pg_session, "IDN-004", "identity-4@example.test")
    pg_session.add(
        UserIdentity(
            user_id=user.id,
            issuer="https://accounts.google.com",
            subject="first-subject",
        )
    )
    pg_session.flush()

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                UserIdentity(
                    user_id=user.id,
                    issuer="https://accounts.google.com",
                    subject="second-subject",
                )
            )
            pg_session.flush()

    assert _constraint_name(exc_info) == "uq_user_identities_user_id_issuer"


def test_nonexistent_user_is_rejected_by_foreign_key(pg_session: Session) -> None:
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                UserIdentity(
                    user_id=uuid.uuid4(),
                    issuer="https://accounts.google.com",
                    subject="unlinked-subject",
                )
            )
            pg_session.flush()

    assert _constraint_name(exc_info) == "fk_user_identities_user_id_users"


def test_deleting_user_cascades_identity_mapping(pg_session: Session) -> None:
    user = _seed_user(pg_session, "IDN-006", "identity-6@example.test")
    identity = UserIdentity(
        user_id=user.id,
        issuer="https://accounts.google.com",
        subject="cascade-subject",
    )
    pg_session.add(identity)
    pg_session.flush()
    identity_id = identity.id

    pg_session.execute(
        text("DELETE FROM users WHERE id = :user_id"),
        {"user_id": user.id},
    )
    pg_session.expire_all()

    assert pg_session.get(UserIdentity, identity_id) is None


@pytest.mark.parametrize(
    ("issuer", "subject", "expected_constraint"),
    [
        ("   ", "nonblank-subject", "ck_user_identities_issuer_not_blank"),
        ("https://accounts.google.com", "\t ", "ck_user_identities_subject_not_blank"),
    ],
)
def test_blank_identity_values_are_rejected(
    pg_session: Session,
    issuer: str,
    subject: str,
    expected_constraint: str,
) -> None:
    user = _seed_user(pg_session, "IDN-005", "identity-5@example.test")
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                UserIdentity(
                    user_id=user.id,
                    issuer=issuer,
                    subject=subject,
                )
            )
            pg_session.flush()

    assert _constraint_name(exc_info) == expected_constraint
