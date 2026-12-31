from __future__ import annotations

from dataclasses import replace
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from app.services.policy_embeddings import (
    DEFAULT_EMBEDDING_MODEL,
    EMBEDDING_DIMENSION,
    PolicyEmbeddingService,
)
from app.services.policy_faiss_index import (
    INDEX_FORMAT_VERSION,
    PolicyFaissIndex,
)
from app.services.policy_ingestion import DEFAULT_DEMO_POLICY_PATH, PolicyCorpus
from app.services.policy_semantic_retrieval import SemanticPolicyRetriever


class FakeEncoder:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def get_embedding_dimension(self) -> int:
        return EMBEDDING_DIMENSION

    def encode(
        self,
        sentences: list[str],
        *,
        convert_to_numpy: bool,
        normalize_embeddings: bool,
        show_progress_bar: bool,
    ) -> np.ndarray:
        self.calls.append(
            (
                sentences,
                {
                    "convert_to_numpy": convert_to_numpy,
                    "normalize_embeddings": normalize_embeddings,
                    "show_progress_bar": show_progress_bar,
                },
            )
        )
        result = np.zeros((len(sentences), EMBEDDING_DIMENSION), dtype=np.float32)
        for row, sentence in enumerate(sentences):
            text = sentence.casefold()
            topic = next(
                (
                    index
                    for keyword, index in (
                        ("meal", 0),
                        ("hotel", 1),
                        ("transit", 2),
                        ("receipt", 3),
                        ("deadline", 4),
                        ("prohibited", 5),
                    )
                    if keyword in text
                ),
                6,
            )
            result[row, topic] = 3.0
            result[row, 10] = 4.0
        return result


class WrongDimensionEncoder(FakeEncoder):
    def get_embedding_dimension(self) -> int:
        return EMBEDDING_DIMENSION - 1


def _policy_document():
    corpus = PolicyCorpus()
    return corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH).document


def _embedding_service(encoder: FakeEncoder | None = None) -> PolicyEmbeddingService:
    return PolicyEmbeddingService(model=encoder or FakeEncoder())


def test_embedding_service_lazily_loads_cpu_model_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    encoder = FakeEncoder()
    loads: list[tuple[str, str]] = []

    def load_model(model_identifier: str, *, device: str) -> FakeEncoder:
        loads.append((model_identifier, device))
        return encoder

    monkeypatch.setitem(
        sys.modules,
        "sentence_transformers",
        SimpleNamespace(SentenceTransformer=load_model),
    )
    service = PolicyEmbeddingService()

    first = service.embed_texts(["meal policy"])
    second = service.embed_texts(["hotel policy"])

    assert loads == [(DEFAULT_EMBEDDING_MODEL, "cpu")]
    assert first.shape == (1, EMBEDDING_DIMENSION)
    assert second.shape == (1, EMBEDDING_DIMENSION)
    assert len(encoder.calls) == 2
    assert encoder.calls[0][1] == {
        "convert_to_numpy": True,
        "normalize_embeddings": True,
        "show_progress_bar": False,
    }


def test_embedding_service_normalizes_and_validates_input() -> None:
    service = _embedding_service(FakeEncoder())

    vectors = service.embed_texts(["meal policy", "hotel policy"])
    empty = service.embed_texts([])

    assert vectors.dtype == np.float32
    assert vectors.shape == (2, EMBEDDING_DIMENSION)
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0)
    assert empty.shape == (0, EMBEDDING_DIMENSION)
    assert empty.dtype == np.float32
    with pytest.raises(TypeError):
        service.embed_texts("not a sequence of texts")
    with pytest.raises(TypeError):
        service.embed_texts(["valid", 3])  # type: ignore[list-item]
    with pytest.raises(ValueError):
        service.embed_texts(["  "])
    with pytest.raises(ValueError, match="384-dimensional"):
        _embedding_service(WrongDimensionEncoder()).embed_texts(["meal policy"])


def test_faiss_build_save_reload_preserves_chunks_and_citations(
    tmp_path: Path,
) -> None:
    document = _policy_document()
    service = _embedding_service()

    built = PolicyFaissIndex.build(
        tmp_path,
        document,
        document.chunks,
        service,
    )
    loaded = PolicyFaissIndex.load(
        tmp_path,
        document,
        document.chunks,
        model_identifier=service.model_identifier,
        vector_dimension=service.dimension,
    )
    query = service.embed_texts(["hotel room nightly limit"])
    matches = loaded.search(query, minimum_similarity=0.5)
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))

    assert built.count == 6
    assert loaded.count == 6
    assert loaded.vector_dimension == EMBEDDING_DIMENSION
    assert manifest["format_version"] == INDEX_FORMAT_VERSION
    assert manifest["source_document_hash"] == document.source_sha256
    assert manifest["policy_version"] == document.version
    assert manifest["embedding_model"] == service.model_identifier
    assert manifest["vector_dimension"] == EMBEDDING_DIMENSION
    assert [
        item["chunk_id"] for item in manifest["index_to_chunk"]
    ] == [chunk.chunk_id for chunk in document.chunks]
    assert manifest["index_to_chunk"][1]["citation"].startswith(
        document.source_document
    )
    assert matches[0].chunk.section_id == "HOTEL-001"
    assert matches[0].chunk.page == 2
    assert matches[0].chunk.excerpt == next(
        chunk.excerpt
        for chunk in document.chunks
        if chunk.section_id == "HOTEL-001"
    )


@pytest.mark.parametrize(
    "invalidation",
    ["source_hash", "model", "dimension", "format", "malformed_manifest"],
)
def test_stale_manifest_is_rebuilt(
    tmp_path: Path,
    invalidation: str,
) -> None:
    document = _policy_document()
    original_service = _embedding_service()
    PolicyFaissIndex.build(
        tmp_path,
        document,
        document.chunks,
        original_service,
    )
    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    changed_document = document
    service = original_service
    if invalidation == "source_hash":
        changed_document = replace(document, source_sha256="changed-source-hash")
    elif invalidation == "model":
        service = PolicyEmbeddingService(
            "example/changed-model",
            model=FakeEncoder(),
        )
    elif invalidation == "dimension":
        manifest["vector_dimension"] = EMBEDDING_DIMENSION - 1
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    elif invalidation == "format":
        manifest["format_version"] = INDEX_FORMAT_VERSION + 1
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    else:
        manifest_path.write_text("{", encoding="utf-8")

    calls_before_rebuild = sum(len(call[0]) for call in service._model.calls)
    rebuilt = PolicyFaissIndex.load_or_build(
        tmp_path,
        changed_document,
        changed_document.chunks,
        service,
    )

    assert rebuilt.count == len(document.chunks)
    assert sum(len(call[0]) for call in service._model.calls) > calls_before_rebuild
    updated = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert updated["format_version"] == INDEX_FORMAT_VERSION
    assert updated["source_document_hash"] == changed_document.source_sha256
    assert updated["embedding_model"] == service.model_identifier


def test_corrupt_index_checksum_triggers_rebuild(tmp_path: Path) -> None:
    document = _policy_document()
    service = _embedding_service()
    PolicyFaissIndex.build(tmp_path, document, document.chunks, service)
    index_path = tmp_path / "policy.index"
    index_path.write_bytes(index_path.read_bytes() + b"invalid")
    calls_before_rebuild = sum(len(call[0]) for call in service._model.calls)

    rebuilt = PolicyFaissIndex.load_or_build(
        tmp_path,
        document,
        document.chunks,
        service,
    )

    assert rebuilt.count == len(document.chunks)
    assert sum(len(call[0]) for call in service._model.calls) > calls_before_rebuild


def test_empty_faiss_index_and_semantic_retrieval_are_safe(
    tmp_path: Path,
) -> None:
    document = _policy_document()
    empty_document = replace(document, chunks=())
    service = _embedding_service()
    index = PolicyFaissIndex.build(tmp_path, empty_document, (), service)
    retriever = SemanticPolicyRetriever(
        empty_document,
        (),
        storage_directory=tmp_path,
        embedding_service=service,
    )

    assert index.count == 0
    assert index.search(service.embed_texts(["meal"]), minimum_similarity=0.5) == ()
    assert retriever.search("meal") == ()
    assert retriever.search("   ") == ()
    with pytest.raises(ValueError):
        retriever.search("meal", limit=0)
    with pytest.raises(ValueError):
        retriever.search("meal", minimum_similarity=math.nan)
    with pytest.raises(TypeError):
        retriever.search(None)  # type: ignore[arg-type]


def test_semantic_retrieval_ranks_matches_and_filters_weak_evidence(
    tmp_path: Path,
) -> None:
    document = _policy_document()
    service = _embedding_service()
    retriever = SemanticPolicyRetriever(
        document,
        document.chunks,
        storage_directory=tmp_path,
        embedding_service=service,
    )

    matches = retriever.search("hotel room nightly limit", minimum_similarity=0.5)
    unsupported = retriever.search(
        "question with no matching policy terms",
        minimum_similarity=0.9,
    )

    assert matches
    assert matches[0].chunk.section_id == "HOTEL-001"
    assert 0.5 <= matches[0].relevance_score <= 1.0
    assert matches[0].chunk.source_document == document.source_document
    assert matches[0].chunk.version == document.version
    assert unsupported == ()
