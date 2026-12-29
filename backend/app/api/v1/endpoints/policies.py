"""Citation-grounded policy evidence endpoint."""

from fastapi import APIRouter, Depends

from app.api.dependencies import require_roles
from app.models.user import UserRole
from app.schemas.policy import PolicyQueryRequest, PolicyQueryResponse
from app.services.policy_query import query_policy

router = APIRouter(
    prefix="/policies",
    tags=["Policies"],
    dependencies=[
        Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    ],
)


@router.post("/query", response_model=PolicyQueryResponse)
def query_policy_endpoint(
    payload: PolicyQueryRequest,
) -> PolicyQueryResponse:
    """Search the fictional demo policy and return cited text, not a decision."""
    return query_policy(payload.question)
