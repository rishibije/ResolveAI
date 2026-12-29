"""Interactively provision the first local ResolveAI administrator."""

from getpass import getpass
from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.session import get_session_factory
from app.models.audit_log import AuditLog
from app.models.department import Department
from app.models.user import User, UserRole
from app.schemas.admin_user import AdminUserCreate


def create_initial_admin(db: Session, payload: AdminUserCreate) -> User:
    """Create the first administrator through the established bootstrap path."""
    if payload.role != UserRole.ADMIN.value:
        raise ValueError("Initial account provisioning requires the ADMIN role.")

    try:
        existing_admin = db.scalar(
            select(User.id).where(User.role == UserRole.ADMIN.value).limit(1)
        )
        if existing_admin is not None:
            raise RuntimeError(
                "Administrator provisioning is disabled because an administrator already exists."
            )
        department = db.get(Department, payload.department_id)
        if department is None:
            raise ValueError("The specified department does not exist.")
        admin = User(
            employee_code=payload.employee_code,
            full_name=payload.full_name,
            email=str(payload.email).lower(),
            department_id=department.id,
            role=UserRole.ADMIN.value,
            password_hash=hash_password(payload.password),
            is_active=True,
        )
        db.add(admin)
        db.flush()
        db.add(
            AuditLog(
                actor_id=admin.id,
                entity_type="user",
                entity_id=admin.id,
                action="ADMIN_BOOTSTRAPPED",
                new_values={
                    "employee_code": admin.employee_code,
                    "role": admin.role,
                    "is_active": admin.is_active,
                },
            )
        )
        db.commit()
        db.refresh(admin)
        return admin
    except IntegrityError:
        db.rollback()
        raise RuntimeError(
            "Provisioning failed because the email or employee code is already in use."
        ) from None
    except SQLAlchemyError as exc:
        db.rollback()
        raise RuntimeError(
            "Provisioning failed due to a database operation "
            f"({type(exc).__name__}); confirm the runtime role's least-privilege "
            "users, departments, and audit_logs permissions."
        ) from None


def provision_admin() -> None:
    employee_code = input("Admin employee code: ").strip()
    full_name = input("Admin full name: ").strip()
    email = input("Admin email: ").strip()
    department_text = input("Existing department UUID: ").strip()
    password = getpass("Admin password (minimum 12 characters): ")
    confirmation = getpass("Confirm admin password: ")
    if password != confirmation:
        raise ValueError("The password confirmation does not match.")

    try:
        payload = AdminUserCreate(
            employee_code=employee_code,
            full_name=full_name,
            email=email,
            department_id=UUID(department_text),
            role=UserRole.ADMIN.value,
            password=password,
        )
    except ValidationError:
        raise ValueError(
            "Invalid account details; verify the email, required fields, "
            "and 12-character minimum password."
        ) from None
    session = get_session_factory()()
    try:
        create_initial_admin(session, payload)
        print("Administrator account provisioned.")
    except HTTPException as exc:
        session.rollback()
        raise ValueError(str(exc.detail)) from None
    finally:
        session.close()


if __name__ == "__main__":
    try:
        provision_admin()
    except (RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
