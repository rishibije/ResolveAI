"""Login, current-user, and client-side logout endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_active_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import AuthenticatedUserRead, LoginRequest, LoginResponse
from app.services.auth import login

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/login", response_model=LoginResponse)
def login_endpoint(
    payload: LoginRequest,
    db: Annotated[Session, Depends(get_db)],
) -> LoginResponse:
    return login(db, payload)


@router.get("/me", response_model=AuthenticatedUserRead)
def current_user_endpoint(
    user: Annotated[User, Depends(get_current_active_user)],
) -> User:
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout_endpoint(
    user: Annotated[User, Depends(get_current_active_user)],
) -> Response:
    del user
    return Response(status_code=status.HTTP_204_NO_CONTENT)
