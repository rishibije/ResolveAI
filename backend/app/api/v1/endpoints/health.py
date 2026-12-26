"""Health-check endpoint for liveness and optional database readiness probes."""

from fastapi import APIRouter, Query, status
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.db.session import check_database_connection

router = APIRouter(tags=["Health"])


@router.get("/health", summary="Service health check")
def health_check(
    check_db: bool = Query(
        default=False,
        description="When true, executes a lightweight SELECT 1 probe against PostgreSQL.",
    ),
) -> JSONResponse:
    """Return service liveness metadata and optionally probe PostgreSQL."""
    settings = get_settings()
    payload: dict[str, str] = {
        "status": "ok",
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.ENVIRONMENT,
    }

    if not check_db:
        payload["database"] = "not_checked"
        return JSONResponse(status_code=status.HTTP_200_OK, content=payload)

    if check_database_connection():
        payload["database"] = "connected"
        return JSONResponse(status_code=status.HTTP_200_OK, content=payload)

    payload["status"] = "degraded"
    payload["database"] = "unreachable"
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content=payload,
    )
