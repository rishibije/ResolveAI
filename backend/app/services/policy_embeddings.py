"""CPU sentence embeddings for deterministic policy chunks."""

from __future__ import annotations

from threading import Lock
from typing import Optional, Protocol, Sequence

import numpy as np
from numpy.typing import NDArray

DEFAULT_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIMENSION = 384


class SentenceEncoder(Protocol):
    def encode(
        self,
        sentences: list[str],
        *,
        convert_to_numpy: bool,
        normalize_embeddings: bool,
        show_progress_bar: bool,
    ) -> NDArray[np.float32]: ...

    def get_embedding_dimension(self) -> int: ...


class PolicyEmbeddingService:
    """Lazily load one CPU encoder and return normalized float32 vectors."""

    def __init__(
        self,
        model_identifier: str = DEFAULT_EMBEDDING_MODEL,
        *,
        model: Optional[SentenceEncoder] = None,
    ) -> None:
        if not model_identifier.strip():
            raise ValueError("Embedding model identifier must not be empty.")
        self.model_identifier = model_identifier
        self._model = model
        self._model_lock = Lock()

    @property
    def dimension(self) -> int:
        if self._model is None and self.model_identifier == DEFAULT_EMBEDDING_MODEL:
            return EMBEDDING_DIMENSION
        dimension = self._get_model().get_embedding_dimension()
        if dimension != EMBEDDING_DIMENSION:
            raise ValueError(
                f"Expected {EMBEDDING_DIMENSION}-dimensional embeddings; got {dimension}."
            )
        return dimension

    def embed_texts(self, texts: Sequence[str]) -> NDArray[np.float32]:
        """Embed non-empty text values; an empty sequence returns an empty matrix."""
        if isinstance(texts, str):
            raise TypeError("Texts must be a sequence of strings, not one string.")
        if len(texts) == 0:
            return np.empty((0, EMBEDDING_DIMENSION), dtype=np.float32)
        if any(not isinstance(text, str) for text in texts):
            raise TypeError("Every text to embed must be a string.")
        if any(not text.strip() for text in texts):
            raise ValueError("Texts to embed must not be empty.")

        model = self._get_model()
        if model.get_embedding_dimension() != EMBEDDING_DIMENSION:
            raise ValueError(
                f"Expected {EMBEDDING_DIMENSION}-dimensional embeddings."
            )
        vectors = np.asarray(
            model.encode(
                list(texts),
                convert_to_numpy=True,
                normalize_embeddings=True,
                show_progress_bar=False,
            ),
            dtype=np.float32,
        )
        if vectors.shape != (len(texts), EMBEDDING_DIMENSION):
            raise ValueError(
                "Embedding model returned an unexpected vector shape."
            )
        if not np.isfinite(vectors).all():
            raise ValueError("Embedding model returned non-finite values.")
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if np.any(norms == 0):
            raise ValueError("Embedding model returned a zero-length vector.")
        return np.ascontiguousarray(vectors / norms, dtype=np.float32)

    def _get_model(self) -> SentenceEncoder:
        if self._model is None:
            with self._model_lock:
                if self._model is None:
                    from sentence_transformers import SentenceTransformer

                    self._model = SentenceTransformer(
                        self.model_identifier,
                        device="cpu",
                    )
        if self._model is None:
            raise RuntimeError("Sentence embedding model failed to initialize.")
        return self._model
