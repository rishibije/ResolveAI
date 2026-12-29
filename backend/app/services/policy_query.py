"""Citation-preserving policy query and expense-context services."""

import logging
from typing import Optional

from fastapi import HTTPException, status

from app.models.expense import Expense
from app.schemas.policy import PolicyPassage, PolicyQueryResponse
from app.services.policy_ingestion import PolicyIngestionError
from app.services.policy_retrieval import get_demo_policy_retriever

logger = logging.getLogger(__name__)
_MIN_RELEVANCE_SCORE = 0.20


def query_policy(question: str) -> PolicyQueryResponse:
    """Return only directly retrieved policy text and its source citation."""
    try:
        matches = get_demo_policy_retriever().search(question)
    except (OSError, PolicyIngestionError) as exc:
        logger.error("Demo policy corpus could not be loaded (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The demonstration policy corpus is unavailable.",
        ) from None

    relevant = tuple(
        match
        for match in matches
        if match.relevance_score >= _MIN_RELEVANCE_SCORE
    )
    if not relevant:
        return PolicyQueryResponse(
            answer=(
                "The fictional demonstration policy does not provide sufficient "
                "evidence to answer this question."
            ),
            passages=[],
            insufficient_evidence=True,
            retrieval_method="tfidf_cosine",
            is_demo_policy=True,
        )

    passages = [
        PolicyPassage(
            text=match.chunk.excerpt,
            source_document=match.chunk.source_document,
            version=match.chunk.version,
            section_id=match.chunk.section_id,
            section_title=match.chunk.section_title,
            page=match.chunk.page,
            citation=(
                f"{match.chunk.source_document}, version {match.chunk.version}, "
                f"section {match.chunk.section_id}, page {match.chunk.page}"
            ),
            relevance_score=match.relevance_score,
        )
        for match in relevant
    ]
    return PolicyQueryResponse(
        answer=(
            "Fictional sample policy (not an approved company policy): "
            f"{relevant[0].chunk.excerpt}"
        ),
        passages=passages,
        insufficient_evidence=False,
        retrieval_method="tfidf_cosine",
        is_demo_policy=True,
    )


def retrieve_policy_for_expense(
    expense: Expense,
    *,
    event_name: Optional[str] = None,
) -> PolicyQueryResponse:
    """Retrieve cited evidence for an expense without deciding compliance."""
    question = (
        f"Policy guidance for {expense.category} expense of "
        f"{expense.amount} {expense.currency} on "
        f"{expense.transaction_date.isoformat()}."
    )
    if event_name:
        question += f" Event context: {event_name}."
    return query_policy(question)
