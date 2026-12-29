"""Administrator-only account management endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import require_roles
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.admin_user import (
    AdminUserCreate,
    AdminUserPatch,
    AdminUserRead,
    DepartmentRead,
)
from app.services import admin_users

router = APIRouter(
    prefix="/admin",
    tags=["Administration"],
    dependencies=[Depends(require_roles(UserRole.ADMIN))],
)


@router.get("/users", response_model=list[AdminUserRead])
def get_users(
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[User]:
    return admin_users.list_users(db, limit=limit, offset=offset)


@router.post(
    "/users",
    response_model=AdminUserRead,
    status_code=status.HTTP_201_CREATED,
)
def post_user(
    payload: AdminUserCreate,
    db: Annotated[Session, Depends(get_db)],
    actor: Annotated[User, Depends(require_roles(UserRole.ADMIN))],
) -> User:
    return admin_users.create_user(db, actor, payload)


@router.patch("/users/{user_id}", response_model=AdminUserRead)
def patch_user(
    user_id: UUID,
    payload: AdminUserPatch,
    db: Annotated[Session, Depends(get_db)],
    actor: Annotated[User, Depends(require_roles(UserRole.ADMIN))],
) -> User:
    return admin_users.update_user(db, actor, user_id, payload)


@router.get("/departments", response_model=list[DepartmentRead])
def get_departments(
    db: Annotated[Session, Depends(get_db)],
) -> list[DepartmentRead]:
    departments = admin_users.list_departments(db)
    return [
        DepartmentRead(id=department.id, name=department.name, code=department.code)
        for department in departments
    ]
