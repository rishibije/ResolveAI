"""Local account authentication."""

import logging

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token, verify_password
from app.models.user import User, UserRole
from app.schemas.auth import LoginRequest, LoginResponse

logger = logging.getLogger(__name__)
_LOGIN_ERROR = "Invalid email or password."
_LOGIN_DATABASE_ERROR = "Authentication is temporarily unavailable."
_LOGIN_ROLES = {
    UserRole.EMPLOYEE.value,
    UserRole.MANAGER.value,
    UserRole.ADMIN.value,
}


def login(db: Session, payload: LoginRequest) -> LoginResponse:
    """Authenticate an active account and return a short-lived access token."""
    try:
        user = db.scalar(
            select(User).where(func.lower(User.email) == str(payload.email).lower())
        )
        password_matches = verify_password(
            payload.password,
            user.password_hash if user is not None else None,
        )
    except SQLAlchemyError as exc:
        db.rollback()
        logger.error("Login lookup failed (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_LOGIN_DATABASE_ERROR,
        ) from None

    if (
        user is None
        or not password_matches
        or not user.is_active
        or user.role not in _LOGIN_ROLES
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_LOGIN_ERROR,
            headers={"WWW-Authenticate": "Bearer"},
        )

    settings = get_settings()
    return LoginResponse(
        access_token=create_access_token(user.id, settings),
        expires_in=settings.JWT_ACCESS_TOKEN_MINUTES * 60,
        user=user,
    )
