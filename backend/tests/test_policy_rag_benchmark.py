from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.config import Settings
from app.services.policy_ingestion import DEFAULT_DEMO_POLICY_PATH, PolicyCorpus
from scripts.benchmark_policy_rag import (
    _latency_summary,
    load_chunk_labels,
    run_generation_benchmark,
    score_manual_reviews,
)
from scripts.evaluate_policy_rag import DEFAULT_DATASET_PATH, load_dataset


def _dataset():
    corpus = PolicyCorpus()
    document = corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH).document
    dataset = load_dataset(
        DEFAULT_DATASET_PATH,
        {chunk.section_id for chunk in document.chunks},
    )
    return document, dataset


def test_chunk_labels_match_the_current_source_chunks() -> None:
    document, dataset = _dataset()

    labels = load_chunk_labels(DEFAULT_DATASET_PATH, document)

    assert set(labels) == {chunk.section_id for chunk in document.chunks}
    assert all(len(chunk_ids) == 1 for chunk_ids in labels.values())
    assert len(dataset.questions) == 30
    for question in dataset.questions:
        expected_chunks = {
            chunk_id
            for section_id in question.expected_relevant_section_ids
            for chunk_id in labels[section_id]
        }
        assert bool(expected_chunks) == bool(question.expected_relevant_section_ids)


def test_stale_chunk_labels_are_rejected(tmp_path: Path) -> None:
    document, _ = _dataset()
    raw = json.loads(DEFAULT_DATASET_PATH.read_text(encoding="utf-8"))
    raw["chunk_ids_by_section"]["MEAL-001"] = ["stale-chunk-id"]
    stale_dataset_path = tmp_path / "stale_questions.json"
    stale_dataset_path.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(ValueError, match="are stale"):
        load_chunk_labels(stale_dataset_path, document)


def test_generation_benchmark_skips_without_groq_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "scripts.benchmark_policy_rag.get_settings",
        lambda: Settings(_env_file=None, GROQ_API_KEY=None),
    )

    result = run_generation_benchmark()

    assert result["status"] == "not_run_missing_groq_api_key"
    assert result["question_count"] == 0
    assert result["answer_quality_metrics"] is None
    assert "api_key" not in result


def test_manual_review_metrics_are_aggregated_without_an_llm_judge() -> None:
    _, dataset = _dataset()
    supported = next(
        question
        for question in dataset.questions
        if question.sufficient_policy_evidence
    )
    unsupported = next(
        question
        for question in dataset.questions
        if not question.sufficient_policy_evidence
    )
    reviews = [
        {
            "question_id": supported.id,
            "faithful": True,
            "relevant": True,
            "covered_answer_point_indices": list(
                range(len(supported.expected_answer_points))
            ),
            "factual_claim_count": 2,
            "unsupported_claim_count": 0,
            "answer_abstained": False,
        },
        {
            "question_id": unsupported.id,
            "faithful": True,
            "relevant": True,
            "covered_answer_point_indices": [],
            "factual_claim_count": 0,
            "unsupported_claim_count": 0,
            "answer_abstained": True,
        },
    ]

    metrics = score_manual_reviews(dataset, reviews)

    assert metrics["reviewed_question_count"] == 2
    assert metrics["faithfulness_rate"] == 1.0
    assert metrics["answer_relevancy_rate"] == 1.0
    assert metrics["answer_point_completeness"]["rate"] == 1.0
    assert metrics["unsupported_factual_claim_rate"]["rate"] == 0.0
    assert metrics["answer_text_abstention_accuracy"]["rate"] == 1.0


def test_manual_review_rejects_invalid_question_ids_and_claim_counts() -> None:
    _, dataset = _dataset()
    question = dataset.questions[0]
    review = {
        "question_id": question.id,
        "faithful": True,
        "relevant": True,
        "covered_answer_point_indices": [],
        "factual_claim_count": 1,
        "unsupported_claim_count": 2,
        "answer_abstained": False,
    }

    with pytest.raises(ValueError, match="Claim counts"):
        score_manual_reviews(dataset, [review])
    valid_review = {
        **review,
        "factual_claim_count": 0,
        "unsupported_claim_count": 0,
    }
    with pytest.raises(ValueError, match="unique dataset question IDs"):
        score_manual_reviews(dataset, [valid_review, valid_review])


def test_latency_summary_uses_nearest_rank_p95() -> None:
    assert _latency_summary([1.0, 2.0, 3.0, 4.0]) == {
        "sample_count": 4,
        "mean_ms": 2.5,
        "median_ms": 2.5,
        "p95_ms": 4.0,
    }
