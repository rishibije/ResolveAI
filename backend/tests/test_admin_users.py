"""Admin-only account management tests."""

from collections.abc import Generator
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token, verify_password
from app.db.session import get_db
from app.main import create_app
from app.models.audit_log import AuditLog
from app.models.department import Department
from app.models.user import User, UserRole


def _create_user(
    db: Session,
    department: Department,
    role: UserRole,
) -> User:
    suffix = uuid.uuid4().hex[:12]
    user = User(
        employee_code=f"ADMIN-TEST-{suffix}",
        full_name=f"{role.value.title()} Test User",
        email=f"{role.value.lower()}-{suffix}@example.com",
        department_id=department.id,
        role=role.value,
        password_hash="not-used-in-this-fixture",
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user


@pytest.fixture
def admin_api(
    pg_session: Session,
) -> Generator[tuple[TestClient, User, User, Department], None, None]:
    suffix = uuid.uuid4().hex[:8]
    department = Department(
        name=f"Admin Department {suffix}",
        code=f"ADM-{suffix}",
    )
    pg_session.add(department)
    pg_session.flush()
    admin = _create_user(pg_session, department, UserRole.ADMIN)
    employee = _create_user(pg_session, department, UserRole.EMPLOYEE)
    pg_session.commit()

    app = create_app()
    app.dependency_overrides[get_db] = lambda: pg_session
    admin_token = create_access_token(admin.id, get_settings())
    try:
        with TestClient(
            app,
            raise_server_exceptions=False,
            headers={"Authorization": f"Bearer {admin_token}"},
        ) as client:
            yield client, admin, employee, department
    finally:
        app.dependency_overrides.clear()


def _new_user_payload(
    department: Department,
    *,
    role: str = "EMPLOYEE",
    email: str | None = None,
) -> dict[str, object]:
    suffix = uuid.uuid4().hex[:12]
    return {
        "employee_code": f"NEW-{suffix}",
        "full_name": "New Account",
        "email": email or f"new-{suffix}@example.com",
        "department_id": str(department.id),
        "role": role,
        "password": "strong test password",
    }


@pytest.mark.parametrize("role", ["EMPLOYEE", "MANAGER"])
def test_admin_can_create_employee_and_manager_accounts(
    admin_api: tuple[TestClient, User, User, Department],
    pg_session: Session,
    role: str,
) -> None:
    client, admin, _, department = admin_api
    response = client.post(
        "/api/v1/admin/users",
        json=_new_user_payload(department, role=role),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["role"] == role
    assert body["is_active"] is True
    assert "password" not in response.text
    assert "password_hash" not in response.text
    user = pg_session.get(User, uuid.UUID(body["id"]))
    assert user is not None
    assert verify_password("strong test password", user.password_hash)
    audit = pg_session.scalar(
        select(AuditLog).where(
            AuditLog.entity_id == user.id,
            AuditLog.action == "USER_CREATED",
        )
    )
    assert audit is not None
    assert audit.actor_id == admin.id


def test_admin_can_list_users_and_departments_without_password_hash(
    admin_api: tuple[TestClient, User, User, Department],
) -> None:
    client, _, employee, department = admin_api
    users = client.get("/api/v1/admin/users")
    departments = client.get("/api/v1/admin/departments")

    assert users.status_code == 200
    assert any(item["id"] == str(employee.id) for item in users.json())
    assert all("password_hash" not in item for item in users.json())
    assert departments.status_code == 200
    assert departments.json()[0]["id"] == str(department.id)


@pytest.mark.parametrize("role", ["EMPLOYEE", "MANAGER"])
def test_non_admin_cannot_manage_accounts(
    admin_api: tuple[TestClient, User, User, Department],
    pg_session: Session,
    role: str,
) -> None:
    client, _, employee, department = admin_api
    actor = employee
    if role == "MANAGER":
        actor = _create_user(pg_session, department, UserRole.MANAGER)
    token = create_access_token(actor.id, get_settings())

    create = client.post(
        "/api/v1/admin/users",
        json=_new_user_payload(department, role="ADMIN"),
        headers={"Authorization": f"Bearer {token}"},
    )
    list_users = client.get(
        "/api/v1/admin/users",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert create.status_code == 403
    assert list_users.status_code == 403


def test_account_role_validation_and_email_uniqueness(
    admin_api: tuple[TestClient, User, User, Department],
) -> None:
    client, _, employee, department = admin_api
    invalid_role = client.post(
        "/api/v1/admin/users",
        json=_new_user_payload(department, role="FINANCE"),
    )
    duplicate_email = client.post(
        "/api/v1/admin/users",
        json=_new_user_payload(department, email=employee.email),
    )

    assert invalid_role.status_code == 422
    assert duplicate_email.status_code == 409


def test_admin_can_update_role_and_active_status_but_not_remove_final_admin(
    admin_api: tuple[TestClient, User, User, Department],
    pg_session: Session,
) -> None:
    client, admin, _, department = admin_api
    final_admin = client.patch(
        f"/api/v1/admin/users/{admin.id}",
        json={"is_active": False},
    )
    second_admin = client.post(
        "/api/v1/admin/users",
        json=_new_user_payload(department, role="ADMIN"),
    )
    demoted = client.patch(
        f"/api/v1/admin/users/{admin.id}",
        json={"role": "EMPLOYEE"},
    )

    assert final_admin.status_code == 409
    assert second_admin.status_code == 201
    assert demoted.status_code == 200
    pg_session.refresh(admin)
    assert admin.role == UserRole.EMPLOYEE.value
    assert admin.is_active is True
    audit = pg_session.scalar(
        select(AuditLog).where(
            AuditLog.entity_id == admin.id,
            AuditLog.action == "USER_ACCOUNT_UPDATED",
        )
    )
    assert audit is not None


def test_admin_assigns_only_active_managers_and_preserves_reporting_lines(
    admin_api: tuple[TestClient, User, User, Department],
    pg_session: Session,
) -> None:
    client, _, employee, department = admin_api
    manager = _create_user(pg_session, department, UserRole.MANAGER)
    inactive_manager = _create_user(pg_session, department, UserRole.MANAGER)
    inactive_manager.is_active = False
    pg_session.flush()

    assigned = client.patch(
        f"/api/v1/admin/users/{employee.id}",
        json={"manager_id": str(manager.id)},
    )
    invalid_employee_manager = client.patch(
        f"/api/v1/admin/users/{employee.id}",
        json={"manager_id": str(employee.id)},
    )
    inactive_manager_assignment = client.patch(
        f"/api/v1/admin/users/{employee.id}",
        json={"manager_id": str(inactive_manager.id)},
    )
    manager_demotion = client.patch(
        f"/api/v1/admin/users/{manager.id}",
        json={"role": "EMPLOYEE"},
    )

    assert assigned.status_code == 200
    assert assigned.json()["manager_id"] == str(manager.id)
    assert invalid_employee_manager.status_code == 422
    assert inactive_manager_assignment.status_code == 422
    assert manager_demotion.status_code == 409

    unassigned = client.patch(
        f"/api/v1/admin/users/{employee.id}",
        json={"manager_id": None},
    )
    assert unassigned.status_code == 200
    assert unassigned.json()["manager_id"] is None
    audits = list(pg_session.scalars(
        select(AuditLog)
        .where(
            AuditLog.entity_id == employee.id,
            AuditLog.action == "USER_ACCOUNT_UPDATED",
        )
    ))
    assert any(
        audit.new_values["manager_id"] is None
        for audit in audits
        if audit.new_values is not None
    )
