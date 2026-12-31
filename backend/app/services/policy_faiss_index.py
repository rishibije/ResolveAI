"""Validated local FAISS persistence for versioned policy chunks."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import tempfile
from typing import Optional

import faiss
import numpy as np
from numpy.typing import NDArray

from app.services.policy_embeddings import (
    DEFAULT_EMBEDDING_MODEL,
    PolicyEmbeddingService,
)
from app.services.policy_ingestion import PolicyChunk, PolicyDocument

logger = logging.getLogger(__name__)
INDEX_FORMAT_VERSION = 1
DEFAULT_INDEX_DIRECTORY = (
    Path(__file__).resolve().parents[2] / "storage" / "policy_faiss"
)
_INDEX_FILENAME = "policy.index"
_MANIFEST_FILENAME = "manifest.json"


class PolicyIndexValidationError(ValueError):
    """A persisted policy index does not match the requested corpus."""


@dataclass(frozen=True)
class SemanticPolicyMatch:
    """A ranked policy chunk with its cosine similarity score."""

    chunk: PolicyChunk
    relevance_score: float


class PolicyFaissIndex:
    """FAISS inner-product index with a checksummed source/citation manifest."""

    def __init__(
        self,
        index: faiss.IndexFlatIP,
        chunks: tuple[PolicyChunk, ...],
        *,
        source_document: str,
        source_document_hash: str,
        policy_version: str,
        model_identifier: str,
        vector_dimension: int,
    ) -> None:
        self._index = index
        self.chunks = chunks
        self.source_document = source_document
        self.source_document_hash = source_document_hash
        self.policy_version = policy_version
        self.model_identifier = model_identifier
        self.vector_dimension = vector_dimension

    @property
    def count(self) -> int:
        return self._index.ntotal

    @classmethod
    def load_or_build(
        cls,
        directory: Path,
        document: PolicyDocument,
        chunks: tuple[PolicyChunk, ...],
        embedding_service: PolicyEmbeddingService,
    ) -> "PolicyFaissIndex":
        """Load only a fully matching index; otherwise rebuild from source chunks."""
        _validate_document_chunks(document, chunks)
        expected_dimension = embedding_service.dimension
        try:
            return cls.load(
                directory,
                document,
                chunks,
                model_identifier=embedding_service.model_identifier,
                vector_dimension=expected_dimension,
            )
        except (
            FileNotFoundError,
            json.JSONDecodeError,
            PolicyIndexValidationError,
            RuntimeError,
            UnicodeDecodeError,
        ) as exc:
            logger.info(
                "Persisted policy index is unavailable or stale; rebuilding (%s).",
                type(exc).__name__,
            )
        return cls.build(
            directory,
            document,
            chunks,
            embedding_service,
        )

    @classmethod
    def build(
        cls,
        directory: Path,
        document: PolicyDocument,
        chunks: tuple[PolicyChunk, ...],
        embedding_service: PolicyEmbeddingService,
    ) -> "PolicyFaissIndex":
        """Create and persist a normalized IndexFlatIP from the supplied chunks."""
        _validate_document_chunks(document, chunks)
        dimension = embedding_service.dimension
        index = faiss.IndexFlatIP(dimension)
        if chunks:
            vectors = embedding_service.embed_texts(
                tuple(chunk.content for chunk in chunks)
            )
            _validate_vectors(vectors, len(chunks), dimension)
            index.add(vectors)
        result = cls(
            index,
            chunks,
            source_document=document.source_document,
            source_document_hash=document.source_sha256,
            policy_version=document.version,
            model_identifier=embedding_service.model_identifier,
            vector_dimension=dimension,
        )
        result.save(directory)
        return result

    @classmethod
    def load(
        cls,
        directory: Path,
        document: PolicyDocument,
        chunks: tuple[PolicyChunk, ...],
        *,
        model_identifier: str = DEFAULT_EMBEDDING_MODEL,
        vector_dimension: int = 384,
    ) -> "PolicyFaissIndex":
        """Load and validate an index against current source chunks and metadata."""
        _validate_document_chunks(document, chunks)
        index_path = directory / _INDEX_FILENAME
        manifest_path = directory / _MANIFEST_FILENAME
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        _validate_manifest(
            manifest,
            document,
            chunks,
            model_identifier=model_identifier,
            vector_dimension=vector_dimension,
            index_path=index_path,
        )
        index = faiss.read_index(str(index_path))
        if (
            not isinstance(index, faiss.IndexFlatIP)
            or index.metric_type != faiss.METRIC_INNER_PRODUCT
            or index.d != vector_dimension
            or index.ntotal != len(chunks)
        ):
            raise PolicyIndexValidationError(
                "Persisted FAISS index type, dimension, or count is invalid."
            )
        return cls(
            index,
            chunks,
            source_document=document.source_document,
            source_document_hash=document.source_sha256,
            policy_version=document.version,
            model_identifier=model_identifier,
            vector_dimension=vector_dimension,
        )

    def save(self, directory: Path) -> None:
        """Atomically replace the local index and manifest, checking index bytes."""
        directory.mkdir(parents=True, exist_ok=True)
        index_path = directory / _INDEX_FILENAME
        manifest_path = directory / _MANIFEST_FILENAME
        index_temp = _temporary_path(directory, ".index-")
        manifest_temp = _temporary_path(directory, ".manifest-")
        try:
            faiss.write_index(self._index, str(index_temp))
            manifest = {
                "format_version": INDEX_FORMAT_VERSION,
                "source_document": self.source_document,
                "source_document_hash": self.source_document_hash,
                "policy_version": self.policy_version,
                "embedding_model": self.model_identifier,
                "vector_dimension": self.vector_dimension,
                "index_sha256": _sha256_file(index_temp),
                "index_to_chunk": [
                    _chunk_manifest(chunk, position)
                    for position, chunk in enumerate(self.chunks)
                ],
            }
            manifest_temp.write_text(
                json.dumps(manifest, indent=2, sort_keys=True),
                encoding="utf-8",
            )
            os.replace(index_temp, index_path)
            os.replace(manifest_temp, manifest_path)
        finally:
            _remove_if_present(index_temp)
            _remove_if_present(manifest_temp)

    def search(
        self,
        query_vector: NDArray[np.float32],
        *,
        limit: int = 3,
        minimum_similarity: float = 0.0,
    ) -> tuple[SemanticPolicyMatch, ...]:
        """Return chunks ranked by cosine similarity, filtering below a caller threshold."""
        if limit < 1:
            raise ValueError("limit must be positive.")
        if not math.isfinite(minimum_similarity):
            raise ValueError("minimum_similarity must be finite.")
        _validate_vectors(query_vector, 1, self.vector_dimension)
        if self.count == 0:
            return ()

        scores, positions = self._index.search(
            query_vector,
            min(limit, self.count),
        )
        matches = [
            SemanticPolicyMatch(
                chunk=self.chunks[int(position)],
                relevance_score=float(score),
            )
            for score, position in zip(scores[0], positions[0], strict=True)
            if position >= 0 and score > minimum_similarity
        ]
        matches.sort(
            key=lambda match: (
                -match.relevance_score,
                match.chunk.chunk_id,
            )
        )
        return tuple(matches)


def _validate_document_chunks(
    document: PolicyDocument,
    chunks: tuple[PolicyChunk, ...],
) -> None:
    if len({chunk.chunk_id for chunk in chunks}) != len(chunks):
        raise ValueError("Policy chunks must have unique chunk IDs.")
    if any(
        chunk.source_document != document.source_document
        or chunk.version != document.version
        for chunk in chunks
    ):
        raise ValueError("All chunks must belong to the indexed policy version.")
    if tuple(chunks) != document.chunks:
        raise ValueError("Indexed chunks must match the parsed policy document.")


def _validate_manifest(
    manifest: object,
    document: PolicyDocument,
    chunks: tuple[PolicyChunk, ...],
    *,
    model_identifier: str,
    vector_dimension: int,
    index_path: Path,
) -> None:
    if not isinstance(manifest, dict):
        raise PolicyIndexValidationError("Policy index manifest must be an object.")
    expected = {
        "format_version": INDEX_FORMAT_VERSION,
        "source_document": document.source_document,
        "source_document_hash": document.source_sha256,
        "policy_version": document.version,
        "embedding_model": model_identifier,
        "vector_dimension": vector_dimension,
        "index_to_chunk": [
            _chunk_manifest(chunk, position)
            for position, chunk in enumerate(chunks)
        ],
    }
    if any(manifest.get(key) != value for key, value in expected.items()):
        raise PolicyIndexValidationError(
            "Policy index manifest does not match current source or model metadata."
        )
    if manifest.get("index_sha256") != _sha256_file(index_path):
        raise PolicyIndexValidationError(
            "Persisted FAISS index checksum does not match its manifest."
        )


def _chunk_manifest(chunk: PolicyChunk, position: int) -> dict[str, object]:
    return {
        "position": position,
        "chunk_id": chunk.chunk_id,
        "content": chunk.content,
        "excerpt": chunk.excerpt,
        "source_document": chunk.source_document,
        "version": chunk.version,
        "effective_from": chunk.effective_from.isoformat(),
        "section_id": chunk.section_id,
        "section_title": chunk.section_title,
        "page": chunk.page,
        "chunk_index": chunk.chunk_index,
        "is_demo": chunk.is_demo,
        "citation": (
            f"{chunk.source_document}, version {chunk.version}, "
            f"section {chunk.section_id}, page {chunk.page}"
        ),
    }


def _validate_vectors(
    vectors: NDArray[np.float32],
    row_count: int,
    dimension: int,
) -> None:
    if vectors.shape != (row_count, dimension):
        raise ValueError("Vector matrix has an unexpected shape.")
    if not np.isfinite(vectors).all():
        raise ValueError("Vector matrix contains non-finite values.")
    if row_count and not np.allclose(
        np.linalg.norm(vectors, axis=1),
        1.0,
        rtol=1e-4,
        atol=1e-4,
    ):
        raise ValueError("FAISS input vectors must be L2-normalized.")


def _temporary_path(directory: Path, prefix: str) -> Path:
    with tempfile.NamedTemporaryFile(
        prefix=prefix,
        suffix=".tmp",
        dir=directory,
        delete=False,
    ) as temp_file:
        return Path(temp_file.name)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _remove_if_present(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
