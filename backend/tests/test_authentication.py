"""Authentication and active-account authorization tests."""

from collections.abc import Generator
from datetime import datetime, timedelta, timezone
import secrets
import uuid

import jwt
from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token, hash_password
from app.db.session import get_db
from app.main import create_app
from app.models.department import Department
from app.models.user import User, UserRole


def _create_user(
    db: Session,
    department: Department,
    *,
    role: UserRole = UserRole.EMPLOYEE,
    active: bool = True,
    password: str = "correct horse battery",
) -> User:
    suffix = uuid.uuid4().hex[:12]
    user = User(
        employee_code=f"AUTH-{suffix}",
        full_name="Authentication Test User",
        email=f"auth-{suffix}@example.com",
        department_id=department.id,
        role=role.value,
        password_hash=hash_password(password),
        is_active=active,
    )
    db.add(user)
    db.flush()
    return user


@pytest.fixture
def auth_api(
    pg_session: Session,
) -> Generator[tuple[TestClient, User, Department], None, None]:
    suffix = uuid.uuid4().hex[:8]
    department = Department(
        name=f"Auth Department {suffix}",
        code=f"AUTH-{suffix}",
    )
    pg_session.add(department)
    pg_session.flush()
    user = _create_user(pg_session, department)

    app = create_app()
    app.dependency_overrides[get_db] = lambda: pg_session
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            yield client, user, department
    finally:
        app.dependency_overrides.clear()


def _expired_token(user_id: uuid.UUID) -> str:
    settings = get_settings()
    assert settings.JWT_SECRET_KEY is not None
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(user_id),
            "iss": settings.JWT_ISSUER,
            "iat": now - timedelta(minutes=5),
            "exp": now - timedelta(minutes=1),
            "token_type": "access",
            "jti": secrets.token_urlsafe(16),
        },
        settings.JWT_SECRET_KEY.get_secret_value(),
        algorithm="HS256",
    )


def test_valid_login_current_user_and_client_side_logout(
    auth_api: tuple[TestClient, User, Department],
) -> None:
    client, user, _ = auth_api
    response = client.post(
        "/api/v1/auth/login",
        json={"email": user.email.upper(), "password": "correct horse battery"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900
    assert body["user"]["id"] == str(user.id)
    assert "password_hash" not in response.text

    token = body["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    current = client.get("/api/v1/auth/me")
    logout = client.post("/api/v1/auth/logout")
    token_still_valid = client.get("/api/v1/auth/me")

    assert current.status_code == 200
    assert current.json()["role"] == UserRole.EMPLOYEE.value
    assert logout.status_code == 204
    assert token_still_valid.status_code == 200


def test_invalid_password_and_unknown_account_have_same_response(
    auth_api: tuple[TestClient, User, Department],
) -> None:
    client, user, _ = auth_api
    wrong_password = client.post(
        "/api/v1/auth/login",
        json={"email": user.email, "password": "incorrect password"},
    )
    unknown_account = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "incorrect password"},
    )

    assert wrong_password.status_code == 401
    assert unknown_account.status_code == 401
    assert wrong_password.json() == unknown_account.json()
    assert wrong_password.headers["www-authenticate"] == "Bearer"


def test_inactive_account_cannot_login_or_use_an_existing_token(
    auth_api: tuple[TestClient, User, Department],
    pg_session: Session,
) -> None:
    client, user, _ = auth_api
    token = create_access_token(user.id, get_settings())
    user.is_active = False
    pg_session.flush()

    login = client.post(
        "/api/v1/auth/login",
        json={"email": user.email, "password": "correct horse battery"},
    )
    current = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert login.status_code == 401
    assert current.status_code == 401


@pytest.mark.parametrize("authorization", ["Bearer malformed", "Basic abc"])
def test_malformed_or_wrong_scheme_token_is_rejected(
    auth_api: tuple[TestClient, User, Department],
    authorization: str,
) -> None:
    client, _, _ = auth_api
    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": authorization},
    )

    assert response.status_code == 401


def test_expired_and_wrong_signature_tokens_are_rejected(
    auth_api: tuple[TestClient, User, Department],
) -> None:
    client, user, _ = auth_api
    settings = get_settings()
    assert settings.JWT_SECRET_KEY is not None
    wrong_signature = jwt.encode(
        {
            "sub": str(user.id),
            "iss": settings.JWT_ISSUER,
            "iat": datetime.now(timezone.utc),
            "exp": datetime.now(timezone.utc) + timedelta(minutes=1),
            "token_type": "access",
            "jti": secrets.token_urlsafe(16),
        },
        secrets.token_urlsafe(48),
        algorithm="HS256",
    )

    expired = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {_expired_token(user.id)}"},
    )
    invalid_signature = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {wrong_signature}"},
    )

    assert expired.status_code == 401
    assert invalid_signature.status_code == 401


def test_user_without_password_hash_cannot_login(
    auth_api: tuple[TestClient, User, Department],
    pg_session: Session,
) -> None:
    client, user, _ = auth_api
    user.password_hash = None
    pg_session.flush()

    response = client.post(
        "/api/v1/auth/login",
        json={"email": user.email, "password": "correct horse battery"},
    )

    assert response.status_code == 401
