"""Citation-grounded policy evidence endpoint."""

from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.dependencies import require_roles
from app.core.config import get_settings
from app.models.user import UserRole
from app.schemas.policy import (
    PolicyChatRequest,
    PolicyChatResponse,
    PolicyQueryRequest,
    PolicyQueryResponse,
)
from app.services.policy_query import query_policy
from app.services.policy_rag import (
    PolicyRAGCitationError,
    PolicyRAGConfigurationError,
    PolicyRAGProviderError,
    PolicyRAGProviderTimeout,
    PolicyRAGRetrievalError,
    PolicyRAGService,
)
from app.services.policy_semantic_retrieval import get_demo_semantic_policy_retriever

router = APIRouter(
    prefix="/policies",
    tags=["Policies"],
    dependencies=[
        Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    ],
)


@lru_cache(maxsize=1)
def get_policy_rag_service() -> PolicyRAGService:
    """Create the informational RAG service without loading the model eagerly."""
    return PolicyRAGService(
        get_settings(),
        retriever=get_demo_semantic_policy_retriever(),
    )


@router.post("/query", response_model=PolicyQueryResponse)
def query_policy_endpoint(
    payload: PolicyQueryRequest,
) -> PolicyQueryResponse:
    """Search the fictional demo policy and return cited text, not a decision."""
    return query_policy(payload.question)


@router.post("/chat", response_model=PolicyChatResponse)
def chat_policy_endpoint(
    payload: PolicyChatRequest,
    service: PolicyRAGService = Depends(get_policy_rag_service),
) -> PolicyChatResponse:
    """Generate an informational answer grounded in cited demo policy evidence."""
    try:
        return service.answer(payload.question)
    except PolicyRAGConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from None
    except PolicyRAGRetrievalError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from None
    except PolicyRAGCitationError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Policy evidence returned invalid citation metadata.",
        ) from None
    except PolicyRAGProviderTimeout as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        ) from None
    except PolicyRAGProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from None
