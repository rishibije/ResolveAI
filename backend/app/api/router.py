"""Top-level API router wiring health and versioned API routes."""

from fastapi import APIRouter

from app.api.v1.endpoints.health import router as health_router
from app.api.v1.router import api_v1_router
from app.core.config import get_settings

root_router = APIRouter()
root_router.include_router(health_router)

settings = get_settings()
root_router.include_router(api_v1_router, prefix=settings.API_V1_PREFIX)
