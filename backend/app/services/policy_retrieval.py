"""Local TF-IDF and cosine-similarity retrieval for policy passages."""

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
import math
import re

from app.services.policy_ingestion import (
    DEFAULT_DEMO_POLICY_PATH,
    PolicyChunk,
    PolicyCorpus,
    PolicyIngestionError,
)

_TOKEN_PATTERN = re.compile(r"[a-z0-9]+")
_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "do",
        "does",
        "for",
        "from",
        "how",
        "i",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "the",
        "this",
        "to",
        "what",
        "when",
        "where",
        "which",
        "who",
        "with",
    }
)


@dataclass(frozen=True)
class PolicyMatch:
    """A retrieved passage and its TF-IDF cosine similarity."""

    chunk: PolicyChunk
    relevance_score: float


class PolicyRetriever:
    """Small deterministic sparse-vector retriever using only the stdlib."""

    def __init__(self, chunks: tuple[PolicyChunk, ...]) -> None:
        if not chunks:
            raise ValueError("At least one policy chunk is required.")
        self._chunks = chunks
        tokenized = tuple(_tokens(chunk.content) for chunk in chunks)
        document_frequency: Counter[str] = Counter()
        for tokens in tokenized:
            document_frequency.update(set(tokens))
        document_count = len(chunks)
        self._idf = {
            token: math.log((document_count + 1) / (frequency + 1)) + 1
            for token, frequency in document_frequency.items()
        }
        self._document_vectors = tuple(
            _weighted_vector(tokens, self._idf) for tokens in tokenized
        )

    def search(self, question: str, *, limit: int = 3) -> tuple[PolicyMatch, ...]:
        """Return the highest-scoring passages in stable deterministic order."""
        if limit < 1:
            raise ValueError("limit must be positive.")
        query_vector = _weighted_vector(_tokens(question), self._idf)
        query_norm = _norm(query_vector)
        if query_norm == 0:
            return ()

        matches: list[PolicyMatch] = []
        for chunk, document_vector in zip(
            self._chunks,
            self._document_vectors,
            strict=True,
        ):
            document_norm = _norm(document_vector)
            if document_norm == 0:
                continue
            dot_product = sum(
                weight * document_vector.get(token, 0.0)
                for token, weight in query_vector.items()
            )
            score = dot_product / (query_norm * document_norm)
            if score > 0:
                matches.append(
                    PolicyMatch(
                        chunk=chunk,
                        relevance_score=round(score, 6),
                    )
                )
        matches.sort(
            key=lambda match: (
                -match.relevance_score,
                match.chunk.chunk_id,
            )
        )
        return tuple(matches[:limit])


def _tokens(text: str) -> tuple[str, ...]:
    normalized: list[str] = []
    for token in _TOKEN_PATTERN.findall(text.casefold()):
        if token in _STOP_WORDS:
            continue
        if token.endswith("ies") and len(token) > 5:
            token = f"{token[:-3]}y"
        elif token.endswith("s") and not token.endswith("ss") and len(token) > 4:
            token = token[:-1]
        normalized.append(token)
    return tuple(normalized)


def _weighted_vector(
    tokens: tuple[str, ...],
    inverse_document_frequency: dict[str, float],
) -> dict[str, float]:
    counts = Counter(tokens)
    return {
        token: (1 + math.log(count)) * inverse_document_frequency[token]
        for token, count in counts.items()
        if token in inverse_document_frequency
    }


def _norm(vector: dict[str, float]) -> float:
    return math.sqrt(sum(weight * weight for weight in vector.values()))


@lru_cache(maxsize=1)
def get_demo_policy_retriever() -> PolicyRetriever:
    """Build the process-local index once from the fictional demo document."""
    corpus = PolicyCorpus()
    ingestion = corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH)
    if not ingestion.document.is_demo:
        raise PolicyIngestionError(
            "The configured demonstration policy is not labelled as fictional."
        )
    return PolicyRetriever(corpus.chunks)
