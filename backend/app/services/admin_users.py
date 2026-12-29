"""Admin-only account provisioning and role management."""

import logging
from typing import NoReturn
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.approval import Approval, ApprovalStage, ApprovalStatus
from app.models.audit_log import AuditLog
from app.models.department import Department
from app.models.expense_claim import ExpenseClaim
from app.models.user import User, UserRole
from app.schemas.admin_user import AdminUserCreate, AdminUserPatch

logger = logging.getLogger(__name__)
_DATABASE_ERROR = "User administration is temporarily unavailable."


def list_users(db: Session, *, limit: int, offset: int) -> list[User]:
    try:
        return list(
            db.scalars(
                select(User)
                .order_by(func.lower(User.email), User.id)
                .offset(offset)
                .limit(limit)
            )
        )
    except SQLAlchemyError as exc:
        _fail_database_operation(db, exc)


def list_departments(db: Session) -> list[Department]:
    try:
        return list(db.scalars(select(Department).order_by(Department.name, Department.id)))
    except SQLAlchemyError as exc:
        _fail_database_operation(db, exc)


def create_user(
    db: Session,
    actor: User,
    payload: AdminUserCreate,
) -> User:
    try:
        department = db.get(Department, payload.department_id)
        if department is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="The selected department was not found.",
            )
        if payload.manager_id is not None:
            manager = db.get(User, payload.manager_id)
            if (
                manager is None
                or not manager.is_active
                or manager.role != UserRole.MANAGER.value
            ):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="manager_id must identify an active Manager.",
                )
        if _email_exists(db, str(payload.email)) or _employee_code_exists(
            db, payload.employee_code
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The email or employee code is already in use.",
            )

        user = User(
            employee_code=payload.employee_code,
            full_name=payload.full_name,
            email=str(payload.email).lower(),
            department_id=department.id,
            manager_id=payload.manager_id,
            role=payload.role,
            password_hash=hash_password(payload.password),
            is_active=True,
        )
        db.add(user)
        db.flush()
        db.add(
            AuditLog(
                actor_id=actor.id,
                entity_type="user",
                entity_id=user.id,
                action="USER_CREATED",
                new_values={
                    "employee_code": user.employee_code,
                    "role": user.role,
                    "is_active": user.is_active,
                },
            )
        )
        db.commit()
        db.refresh(user)
        return user
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The email or employee code is already in use.",
        ) from None
    except SQLAlchemyError as exc:
        _fail_database_operation(db, exc)


def update_user(
    db: Session,
    actor: User,
    user_id: UUID,
    payload: AdminUserPatch,
) -> User:
    if not payload.model_fields_set:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one account field must be provided.",
        )
    if any(
        getattr(payload, field) is None
        for field in payload.model_fields_set
        if field != "manager_id"
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Account fields cannot be null.",
        )

    try:
        active_admins = list(
            db.scalars(
                select(User)
                .where(
                    User.role == UserRole.ADMIN.value,
                    User.is_active.is_(True),
                )
                .order_by(User.id)
                .with_for_update()
            )
        )
        user = db.scalar(
            select(User).where(User.id == user_id).with_for_update()
        )
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="The user was not found.",
            )

        next_role = payload.role if payload.role is not None else user.role
        next_active = payload.is_active if payload.is_active is not None else user.is_active
        next_manager_id = (
            payload.manager_id
            if "manager_id" in payload.model_fields_set
            else user.manager_id
        )
        if (
            "manager_id" in payload.model_fields_set
            and next_manager_id != user.manager_id
            and db.scalar(
                select(Approval.id)
                .join(ExpenseClaim, ExpenseClaim.id == Approval.claim_id)
                .where(
                    ExpenseClaim.employee_id == user.id,
                    Approval.approval_stage == ApprovalStage.MANAGER.value,
                    Approval.status == ApprovalStatus.PENDING.value,
                )
                .limit(1)
            )
            is not None
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Resolve pending Manager reviews before changing this assignment.",
            )
        removes_admin_access = (
            user.role == UserRole.ADMIN.value
            and user.is_active
            and (next_role != UserRole.ADMIN.value or not next_active)
        )
        if removes_admin_access and len(active_admins) <= 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The final active administrator cannot be deactivated or demoted.",
            )

        if next_manager_id is not None:
            manager = db.scalar(
                select(User)
                .where(User.id == next_manager_id)
                .with_for_update()
            )
            if (
                manager is None
                or not manager.is_active
                or manager.role != UserRole.MANAGER.value
                or manager.id == user.id
            ):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="manager_id must identify another active Manager.",
                )
            _validate_manager_chain(db, user.id, manager.id)

        loses_manager_assignment = (
            user.role == UserRole.MANAGER.value
            and user.is_active
            and (next_role != UserRole.MANAGER.value or not next_active)
        )
        if loses_manager_assignment and db.scalar(
            select(User.id)
            .where(User.manager_id == user.id, User.is_active.is_(True))
            .limit(1)
        ) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Reassign active direct reports before deactivating or demoting this Manager.",
            )

        old_values = {
            "role": user.role,
            "is_active": user.is_active,
            "manager_id": str(user.manager_id) if user.manager_id else None,
        }
        user.role = next_role
        user.is_active = next_active
        user.manager_id = next_manager_id
        db.add(
            AuditLog(
                actor_id=actor.id,
                entity_type="user",
                entity_id=user.id,
                action="USER_ACCOUNT_UPDATED",
                old_values=old_values,
                new_values={
                    "role": user.role,
                    "is_active": user.is_active,
                    "manager_id": str(user.manager_id) if user.manager_id else None,
                },
            )
        )
        db.commit()
        db.refresh(user)
        return user
    except HTTPException:
        db.rollback()
        raise
    except SQLAlchemyError as exc:
        _fail_database_operation(db, exc)


def _email_exists(db: Session, email: str) -> bool:
    return (
        db.scalar(
            select(User.id).where(func.lower(User.email) == email.strip().lower())
        )
        is not None
    )


def _employee_code_exists(db: Session, employee_code: str) -> bool:
    return (
        db.scalar(
            select(User.id).where(
                func.lower(User.employee_code) == employee_code.strip().lower()
            )
        )
        is not None
    )


def _validate_manager_chain(
    db: Session,
    user_id: UUID,
    manager_id: UUID,
) -> None:
    seen = {user_id}
    current_id = manager_id
    while current_id is not None:
        if current_id in seen:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="The manager assignment would create a reporting-line cycle.",
            )
        seen.add(current_id)
        current_id = db.scalar(
            select(User.manager_id).where(User.id == current_id)
        )


def _fail_database_operation(db: Session, exc: SQLAlchemyError) -> NoReturn:
    db.rollback()
    logger.error("User administration failed (%s).", type(exc).__name__)
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=_DATABASE_ERROR,
    ) from None
