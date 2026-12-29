"""Aggregator for API v1 domain routers."""

from fastapi import APIRouter

from app.api.v1.endpoints.admin_users import router as admin_users_router
from app.api.v1.endpoints.auth import router as auth_router
from app.api.v1.endpoints.approvals import router as approvals_router
from app.api.v1.endpoints.expense_claims import router as expense_claims_router
from app.api.v1.endpoints.policies import router as policies_router

api_v1_router = APIRouter()
api_v1_router.include_router(auth_router)
api_v1_router.include_router(admin_users_router)
api_v1_router.include_router(approvals_router)
api_v1_router.include_router(expense_claims_router)
api_v1_router.include_router(policies_router)
