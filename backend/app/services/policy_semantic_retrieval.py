"""Semantic policy retrieval backed by local CPU embeddings and FAISS."""

from __future__ import annotations

from functools import lru_cache
import math
from pathlib import Path
from threading import Lock

from app.services.policy_embeddings import PolicyEmbeddingService
from app.services.policy_faiss_index import (
    DEFAULT_INDEX_DIRECTORY,
    PolicyFaissIndex,
    SemanticPolicyMatch,
)
from app.services.policy_ingestion import (
    DEFAULT_DEMO_POLICY_PATH,
    PolicyCorpus,
    PolicyChunk,
    PolicyIngestionError,
    PolicyDocument,
)


class SemanticPolicyRetriever:
    """Build/load the local index on first useful query and reuse it thereafter."""

    def __init__(
        self,
        document: PolicyDocument,
        chunks: tuple[PolicyChunk, ...],
        *,
        storage_directory: Path = DEFAULT_INDEX_DIRECTORY,
        embedding_service: PolicyEmbeddingService | None = None,
    ) -> None:
        self._document = document
        self._chunks = chunks
        self._storage_directory = storage_directory
        self._embedding_service = embedding_service or PolicyEmbeddingService()
        self._index: PolicyFaissIndex | None = None
        self._index_lock = Lock()

    def search(
        self,
        question: str,
        *,
        limit: int = 3,
        minimum_similarity: float = 0.0,
    ) -> tuple[SemanticPolicyMatch, ...]:
        """Return semantic matches; no match is returned for blank/empty input."""
        if not isinstance(question, str):
            raise TypeError("Policy question must be a string.")
        if limit < 1:
            raise ValueError("limit must be positive.")
        if not math.isfinite(minimum_similarity):
            raise ValueError("minimum_similarity must be finite.")
        if not question.strip() or not self._chunks:
            return ()
        query_vector = self._embedding_service.embed_texts((question,))
        return self._get_index().search(
            query_vector,
            limit=limit,
            minimum_similarity=minimum_similarity,
        )

    def _get_index(self) -> PolicyFaissIndex:
        if self._index is None:
            with self._index_lock:
                if self._index is None:
                    self._index = PolicyFaissIndex.load_or_build(
                        self._storage_directory,
                        self._document,
                        self._chunks,
                        self._embedding_service,
                    )
        return self._index


@lru_cache(maxsize=1)
def get_demo_semantic_policy_retriever() -> SemanticPolicyRetriever:
    """Return a cached retriever over the existing fictional demo policy."""
    corpus = PolicyCorpus()
    ingestion = corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH)
    if not ingestion.document.is_demo:
        raise PolicyIngestionError(
            "The configured demonstration policy is not labelled as fictional."
        )
    return SemanticPolicyRetriever(ingestion.document, ingestion.document.chunks)


def search_demo_policy_semantically(
    question: str,
    *,
    limit: int = 3,
    minimum_similarity: float = 0.0,
) -> tuple[SemanticPolicyMatch, ...]:
    """Search the fictional policy without changing the production query API."""
    return get_demo_semantic_policy_retriever().search(
        question,
        limit=limit,
        minimum_similarity=minimum_similarity,
    )
