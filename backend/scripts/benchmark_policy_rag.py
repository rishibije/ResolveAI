"""Compare policy retrievers and optionally benchmark real RAG generation."""

from __future__ import annotations

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import platform
import statistics
import sys
from time import perf_counter
from typing import Any, Sequence

from app.core.config import get_settings
from app.schemas.policy import PolicyChatResponse
from app.services.policy_embeddings import (
    DEFAULT_EMBEDDING_MODEL,
    EMBEDDING_DIMENSION,
    PolicyEmbeddingService,
)
from app.services.policy_faiss_index import DEFAULT_INDEX_DIRECTORY, SemanticPolicyMatch
from app.services.policy_ingestion import (
    DEFAULT_DEMO_POLICY_PATH,
    PolicyChunk,
    PolicyCorpus,
    PolicyDocument,
)
from app.services.policy_query import query_policy
from app.services.policy_rag import (
    MIN_EVIDENCE_SIMILARITY,
    PolicyRAGError,
    PolicyRAGService,
)
from app.services.policy_retrieval import PolicyMatch, PolicyRetriever
from app.services.policy_semantic_retrieval import SemanticPolicyRetriever
from scripts.evaluate_policy_rag import (
    DEFAULT_DATASET_PATH,
    DEFAULT_K,
    EvaluationDataset,
    EvaluationQuestion,
    load_dataset,
    precision_recall_at_k,
    reciprocal_rank,
)

RetrievalMatch = PolicyMatch | SemanticPolicyMatch


def load_chunk_labels(
    dataset_path: Path,
    document: PolicyDocument,
) -> dict[str, tuple[str, ...]]:
    """Validate dataset chunk labels against the current deterministic corpus."""
    raw: Any = json.loads(dataset_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Evaluation dataset must be a JSON object.")
    configured_labels = raw.get("chunk_ids_by_section")
    if not isinstance(configured_labels, dict):
        raise ValueError("Dataset must define chunk_ids_by_section.")

    source_labels: dict[str, tuple[str, ...]] = {}
    for chunk in document.chunks:
        source_labels.setdefault(chunk.section_id, ())
        source_labels[chunk.section_id] += (chunk.chunk_id,)
    if set(configured_labels) != set(source_labels):
        raise ValueError("Dataset chunk labels do not match the source sections.")

    validated_labels: dict[str, tuple[str, ...]] = {}
    for section_id, expected_ids in configured_labels.items():
        if (
            not isinstance(expected_ids, list)
            or not expected_ids
            or any(not isinstance(chunk_id, str) for chunk_id in expected_ids)
        ):
            raise ValueError(f"Invalid chunk labels for section {section_id}.")
        validated = tuple(expected_ids)
        if validated != source_labels[section_id]:
            raise ValueError(
                f"Dataset chunk labels for section {section_id} are stale."
            )
        validated_labels[section_id] = validated
    return validated_labels


def _expected_chunk_ids(
    question: EvaluationQuestion,
    labels: dict[str, tuple[str, ...]],
) -> set[str]:
    return {
        chunk_id
        for section_id in question.expected_relevant_section_ids
        for chunk_id in labels[section_id]
    }


def _citation_metadata_is_valid(
    match: RetrievalMatch,
    source_chunks: dict[str, PolicyChunk],
    document: PolicyDocument,
) -> bool:
    chunk = match.chunk
    if source_chunks.get(chunk.chunk_id) != chunk:
        return False
    return (
        chunk.source_document == document.source_document
        and chunk.version == document.version
        and chunk.is_demo == document.is_demo
        and chunk.page >= 1
        and bool(chunk.section_id)
        and bool(chunk.section_title)
    )


def _mean(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return round(statistics.fmean(values), 4)


def _latency_summary(values: Sequence[float]) -> dict[str, float | int | None]:
    if not values:
        return {
            "sample_count": 0,
            "mean_ms": None,
            "median_ms": None,
            "p95_ms": None,
        }
    ordered = sorted(values)
    p95_index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return {
        "sample_count": len(ordered),
        "mean_ms": round(statistics.fmean(ordered), 3),
        "median_ms": round(statistics.median(ordered), 3),
        "p95_ms": round(ordered[p95_index], 3),
    }


def _retrieval_metrics(
    dataset: EvaluationDataset,
    chunk_labels: dict[str, tuple[str, ...]],
    matches_by_question: dict[str, tuple[RetrievalMatch, ...]],
    source_chunks: dict[str, PolicyChunk],
    document: PolicyDocument,
    *,
    retriever_name: str,
    k: int,
) -> dict[str, Any]:
    precision_scores: list[float] = []
    recall_scores: list[float] = []
    reciprocal_ranks: list[float] = []
    relevant_citations = 0
    answerable_citations = 0
    valid_citations = 0
    citation_count = 0

    for question in dataset.questions:
        matches = matches_by_question[question.id]
        expected = _expected_chunk_ids(question, chunk_labels)
        retrieved_ids = [match.chunk.chunk_id for match in matches[:k]]
        if question.sufficient_policy_evidence:
            precision, recall = precision_recall_at_k(
                expected,
                retrieved_ids,
                k,
            )
            precision_scores.append(precision)
            recall_scores.append(recall)
            reciprocal_ranks.append(reciprocal_rank(expected, retrieved_ids, k))
            answerable_citations += len(retrieved_ids)
            relevant_citations += sum(
                chunk_id in expected for chunk_id in retrieved_ids
            )
        for match in matches[:k]:
            citation_count += 1
            valid_citations += _citation_metadata_is_valid(
                match,
                source_chunks,
                document,
            )

    unsupported_questions = [
        question
        for question in dataset.questions
        if not question.sufficient_policy_evidence
    ]
    return {
        "retriever": retriever_name,
        "k": k,
        "ranking_question_count": len(precision_scores),
        "precision_at_k": _mean(precision_scores),
        "recall_at_k": _mean(recall_scores),
        "mrr_at_k": _mean(reciprocal_ranks),
        "citation_metadata_correctness": {
            "correct": valid_citations,
            "total": citation_count,
            "rate": round(valid_citations / citation_count, 4)
            if citation_count
            else None,
        },
        "relevant_citation_precision": {
            "relevant": relevant_citations,
            "total": answerable_citations,
            "rate": round(relevant_citations / answerable_citations, 4)
            if answerable_citations
            else None,
        },
        "unsupported_question_count": len(unsupported_questions),
    }


def _unsupported_results(
    dataset: EvaluationDataset,
    tfidf_retriever: PolicyRetriever,
    semantic_retriever: SemanticPolicyRetriever,
    *,
    k: int,
) -> dict[str, Any]:
    unsupported = [
        question
        for question in dataset.questions
        if not question.sufficient_policy_evidence
    ]
    tfidf_correct = 0
    semantic_correct = 0
    semantic_empty = 0
    for question in unsupported:
        tfidf_response = query_policy(question.question)
        tfidf_correct += (
            tfidf_response.insufficient_evidence == question.expected_abstention
        )
        semantic_matches = semantic_retriever.search(
            question.question,
            limit=k,
            minimum_similarity=MIN_EVIDENCE_SIMILARITY,
        )
        semantic_abstains = not semantic_matches
        semantic_empty += semantic_abstains
        semantic_correct += semantic_abstains == question.expected_abstention

    count = len(unsupported)
    return {
        "question_count": count,
        "tfidf_abstention_accuracy": {
            "correct": tfidf_correct,
            "total": count,
            "rate": round(tfidf_correct / count, 4) if count else None,
            "threshold": 0.20,
        },
        "faiss_abstention_accuracy": {
            "correct": semantic_correct,
            "total": count,
            "rate": round(semantic_correct / count, 4) if count else None,
            "similarity_cutoff": MIN_EVIDENCE_SIMILARITY,
        },
        "faiss_empty_retrievals": semantic_empty,
        "faiss_nonempty_retrievals": count - semantic_empty,
    }


def run_retrieval_benchmark(
    dataset_path: Path = DEFAULT_DATASET_PATH,
    *,
    k: int = DEFAULT_K,
) -> dict[str, Any]:
    """Measure both retrievers in memory against one source/version and gold set."""
    if k < 1:
        raise ValueError("K must be positive.")
    corpus = PolicyCorpus()
    document = corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH).document
    if not document.is_demo:
        raise ValueError("Benchmark source must be fictional demonstration data.")

    dataset = load_dataset(
        dataset_path,
        {chunk.section_id for chunk in document.chunks},
    )
    if (
        dataset.source_document != document.source_document
        or dataset.policy_version != document.version
    ):
        raise ValueError("Dataset source/version does not match the policy corpus.")
    chunk_labels = load_chunk_labels(dataset_path, document)
    source_chunks = {chunk.chunk_id: chunk for chunk in document.chunks}

    tfidf_build_started = perf_counter()
    tfidf_retriever = PolicyRetriever(document.chunks)
    tfidf_build_ms = (perf_counter() - tfidf_build_started) * 1000
    tfidf_matches: dict[str, tuple[RetrievalMatch, ...]] = {}
    tfidf_latencies: list[float] = []
    for question in dataset.questions:
        started = perf_counter()
        tfidf_matches[question.id] = tfidf_retriever.search(
            question.question,
            limit=k,
        )
        tfidf_latencies.append((perf_counter() - started) * 1000)

    embedding_service = PolicyEmbeddingService()
    semantic_retriever = SemanticPolicyRetriever(
        document,
        document.chunks,
        storage_directory=DEFAULT_INDEX_DIRECTORY,
        embedding_service=embedding_service,
    )
    cold_started = perf_counter()
    semantic_retriever.search(
        dataset.questions[0].question,
        limit=k,
        minimum_similarity=0.0,
    )
    semantic_cold_start_ms = (perf_counter() - cold_started) * 1000

    semantic_matches: dict[str, tuple[RetrievalMatch, ...]] = {}
    semantic_latencies: list[float] = []
    for question in dataset.questions:
        started = perf_counter()
        semantic_matches[question.id] = semantic_retriever.search(
            question.question,
            limit=k,
            minimum_similarity=0.0,
        )
        semantic_latencies.append((perf_counter() - started) * 1000)

    answerable_count = sum(
        question.sufficient_policy_evidence for question in dataset.questions
    )
    category_counts = Counter(question.category for question in dataset.questions)
    return {
        "dataset": {
            "id": dataset.dataset_id,
            "question_count": len(dataset.questions),
            "supported_question_count": answerable_count,
            "unsupported_question_count": len(dataset.questions) - answerable_count,
            "category_counts": dict(sorted(category_counts.items())),
            "source_document": document.source_document,
            "policy_version": document.version,
            "source_sha256": document.source_sha256,
            "chunk_count": len(document.chunks),
            "chunk_labels_validated": True,
        },
        "retrieval": {
            "methodology": (
                "P@K divides relevant retrieved chunk IDs by K; Recall@K divides "
                "relevant retrieved chunk IDs by all labeled relevant chunk IDs; "
                "MRR@K uses the first relevant chunk. Ranking is measured on the "
                "23 supported questions. Citation metadata is checked against the "
                "ingested chunk and document. Relevant citation precision uses all "
                "top-K citations for supported questions. Unsupported retrieval "
                "uses the production TF-IDF 0.20 threshold and RAG FAISS cutoff."
            ),
            "tfidf": _retrieval_metrics(
                dataset,
                chunk_labels,
                tfidf_matches,
                source_chunks,
                document,
                retriever_name="tfidf_cosine",
                k=k,
            ),
            "faiss": _retrieval_metrics(
                dataset,
                chunk_labels,
                semantic_matches,
                source_chunks,
                document,
                retriever_name="semantic_faiss",
                k=k,
            ),
            "unsupported_behavior": _unsupported_results(
                dataset,
                tfidf_retriever,
                semantic_retriever,
                k=k,
            ),
        },
        "latency": {
            "conditions": (
                f"Python {sys.version.split()[0]}, {platform.platform()}, "
                "local CPU; one warm search per dataset question after a fresh "
                "retriever's first query. No database access."
            ),
            "sample_count_per_warm_retriever": len(dataset.questions),
            "tfidf_index_build_ms": round(tfidf_build_ms, 3),
            "tfidf_warm_search": _latency_summary(tfidf_latencies),
            "faiss_model_and_index_cold_first_search_ms": round(
                semantic_cold_start_ms,
                3,
            ),
            "faiss_warm_search": _latency_summary(semantic_latencies),
            "faiss_embedding_model": DEFAULT_EMBEDDING_MODEL,
            "faiss_embedding_dimension": EMBEDDING_DIMENSION,
            "faiss_indexed_chunk_count": len(document.chunks),
        },
        "throughput_note": (
            "These are local single-process latency observations, not production "
            "throughput or capacity estimates."
        ),
    }


class _TimedRetriever:
    def __init__(self, retriever: SemanticPolicyRetriever) -> None:
        self.retriever = retriever
        self.last_search_ms = 0.0

    def search(
        self,
        question: str,
        *,
        limit: int,
        minimum_similarity: float,
    ) -> tuple[SemanticPolicyMatch, ...]:
        started = perf_counter()
        try:
            return self.retriever.search(
                question,
                limit=limit,
                minimum_similarity=minimum_similarity,
            )
        finally:
            self.last_search_ms = (perf_counter() - started) * 1000


def run_generation_benchmark(
    dataset_path: Path = DEFAULT_DATASET_PATH,
) -> dict[str, Any]:
    """Call Groq only with labeled fictional-policy questions and no user data."""
    settings = get_settings()
    if (
        settings.GROQ_API_KEY is None
        or not settings.GROQ_API_KEY.get_secret_value().strip()
    ):
        return {
            "status": "not_run_missing_groq_api_key",
            "model": settings.GROQ_MODEL,
            "question_count": 0,
            "answer_quality_metrics": None,
            "latency": None,
        }

    corpus = PolicyCorpus()
    document = corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH).document
    dataset = load_dataset(
        dataset_path,
        {chunk.section_id for chunk in document.chunks},
    )
    if (
        dataset.source_document != document.source_document
        or dataset.policy_version != document.version
    ):
        raise ValueError("Dataset source/version does not match the policy corpus.")

    semantic_retriever = SemanticPolicyRetriever(document, document.chunks)
    timed_retriever = _TimedRetriever(semantic_retriever)
    service = PolicyRAGService(settings, timed_retriever)
    response_rows: list[dict[str, Any]] = []
    total_latencies: list[float] = []
    retrieval_latencies: list[float] = []
    generation_latencies: list[float] = []
    error_counts: Counter[str] = Counter()
    abstention_correct = 0
    abstention_total = 0
    citations_correct = 0
    citation_count = 0

    for question in dataset.questions:
        started = perf_counter()
        try:
            response: PolicyChatResponse = service.answer(question.question)
        except PolicyRAGError as exc:
            total_ms = (perf_counter() - started) * 1000
            error_counts[type(exc).__name__] += 1
            response_rows.append(
                {
                    "question_id": question.id,
                    "question": question.question,
                    "status": "error",
                    "error_type": type(exc).__name__,
                    "total_response_ms": round(total_ms, 3),
                    "retrieval_ms": round(timed_retriever.last_search_ms, 3),
                }
            )
            continue

        total_ms = (perf_counter() - started) * 1000
        retrieval_ms = timed_retriever.last_search_ms
        generation_ms = max(0.0, total_ms - retrieval_ms)
        total_latencies.append(total_ms)
        retrieval_latencies.append(retrieval_ms)
        generation_latencies.append(generation_ms)
        abstention_total += 1
        abstention_correct += (
            response.insufficient_evidence == question.expected_abstention
        )
        passage_rows: list[dict[str, Any]] = []
        for passage in response.passages:
            source_chunk = next(
                (
                    chunk
                    for chunk in document.chunks
                    if chunk.section_id == passage.section_id
                    and chunk.excerpt == passage.text
                ),
                None,
            )
            citation_is_valid = (
                source_chunk is not None
                and passage.source_document == document.source_document
                and passage.version == document.version
                and passage.section_title == source_chunk.section_title
                and passage.page == source_chunk.page
                and passage.citation
                == (
                    f"{document.source_document}, version {document.version}, "
                    f"section {source_chunk.section_id}, page {source_chunk.page}"
                )
            )
            citations_correct += citation_is_valid
            citation_count += 1
            passage_rows.append(
                {
                    "text": passage.text,
                    "source_document": passage.source_document,
                    "version": passage.version,
                    "section_id": passage.section_id,
                    "section_title": passage.section_title,
                    "page": passage.page,
                    "citation": passage.citation,
                    "metadata_correct": citation_is_valid,
                }
            )

        response_rows.append(
            {
                "question_id": question.id,
                "question": question.question,
                "supported": question.sufficient_policy_evidence,
                "expected_answer_points": list(question.expected_answer_points),
                "expected_abstention": question.expected_abstention,
                "status": "ok",
                "answer": response.answer,
                "abstained": response.insufficient_evidence,
                "passages": passage_rows,
                "total_response_ms": round(total_ms, 3),
                "retrieval_ms": round(retrieval_ms, 3),
                "generation_ms": round(generation_ms, 3),
            }
        )

    successful_count = len(total_latencies)
    return {
        "status": "completed" if not error_counts else "completed_with_errors",
        "model": settings.GROQ_MODEL,
        "question_count": len(dataset.questions),
        "supported_question_count": sum(
            question.sufficient_policy_evidence for question in dataset.questions
        ),
        "unsupported_question_count": sum(
            not question.sufficient_policy_evidence for question in dataset.questions
        ),
        "successful_response_count": successful_count,
        "error_counts": dict(sorted(error_counts.items())),
        "backend_abstention_flag_accuracy": {
            "correct": abstention_correct,
            "total": abstention_total,
            "rate": round(abstention_correct / abstention_total, 4)
            if abstention_total
            else None,
        },
        "citation_metadata_correctness": {
            "correct": citations_correct,
            "total": citation_count,
            "rate": round(citations_correct / citation_count, 4)
            if citation_count
            else None,
        },
        "latency": {
            "sample_count": successful_count,
            "retrieval_ms": _latency_summary(retrieval_latencies),
            "generation_ms": _latency_summary(generation_latencies),
            "total_response_ms": _latency_summary(total_latencies),
        },
        "manual_review_required_for": [
            "faithfulness",
            "answer_relevancy",
            "expected-answer-point completeness",
            "unsupported factual-claim rate",
            "answer-text abstention accuracy",
        ],
        "responses_for_manual_review": response_rows,
    }


def score_manual_reviews(
    dataset: EvaluationDataset,
    review_rows: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """Aggregate independent human labels without an LLM-as-judge."""
    questions = {question.id: question for question in dataset.questions}
    seen_ids: set[str] = set()
    faithfulness: list[float] = []
    relevancy: list[float] = []
    covered_points = 0
    answer_point_total = 0
    unsupported_claims = 0
    factual_claims = 0
    abstention_correct = 0

    for row in review_rows:
        if not isinstance(row, dict):
            raise ValueError("Every review row must be a JSON object.")
        question_id = row.get("question_id")
        if (
            not isinstance(question_id, str)
            or question_id not in questions
            or question_id in seen_ids
        ):
            raise ValueError("Review rows must use unique dataset question IDs.")
        seen_ids.add(question_id)
        question = questions[question_id]
        for field in ("faithful", "relevant", "answer_abstained"):
            if not isinstance(row.get(field), bool):
                raise ValueError(f"Review field {field} must be a boolean.")
        indices = row.get("covered_answer_point_indices")
        if (
            not isinstance(indices, list)
            or any(type(index) is not int for index in indices)
            or len(set(indices)) != len(indices)
            or any(
                index < 0 or index >= len(question.expected_answer_points)
                for index in indices
            )
        ):
            raise ValueError("Covered answer-point indices are invalid.")
        factual_count = row.get("factual_claim_count")
        unsupported_count = row.get("unsupported_claim_count")
        if (
            type(factual_count) is not int
            or type(unsupported_count) is not int
            or factual_count < 0
            or unsupported_count < 0
            or unsupported_count > factual_count
        ):
            raise ValueError("Claim counts must be non-negative and consistent.")

        faithfulness.append(float(row["faithful"]))
        relevancy.append(float(row["relevant"]))
        if question.sufficient_policy_evidence:
            covered_points += len(indices)
            answer_point_total += len(question.expected_answer_points)
        unsupported_claims += unsupported_count
        factual_claims += factual_count
        abstention_correct += (
            row["answer_abstained"] == question.expected_abstention
        )

    return {
        "reviewed_question_count": len(seen_ids),
        "faithfulness_rate": _mean(faithfulness),
        "answer_relevancy_rate": _mean(relevancy),
        "answer_point_completeness": {
            "covered": covered_points,
            "total": answer_point_total,
            "rate": round(covered_points / answer_point_total, 4)
            if answer_point_total
            else None,
        },
        "unsupported_factual_claim_rate": {
            "unsupported_claims": unsupported_claims,
            "factual_claims": factual_claims,
            "rate": round(unsupported_claims / factual_claims, 4)
            if factual_claims
            else None,
        },
        "answer_text_abstention_accuracy": {
            "correct": abstention_correct,
            "total": len(seen_ids),
            "rate": round(abstention_correct / len(seen_ids), 4)
            if seen_ids
            else None,
        },
        "review_method": (
            "Single human reviewer labels faithfulness/relevancy as binary outcomes, "
            "marks each expected answer point present or absent, counts factual and "
            "unsupported factual claims, and judges whether the answer text abstains."
        ),
    }


def _score_review_file(path: Path, dataset_path: Path) -> dict[str, Any]:
    corpus = PolicyCorpus()
    document = corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH).document
    dataset = load_dataset(
        dataset_path,
        {chunk.section_id for chunk in document.chunks},
    )
    labels = load_chunk_labels(dataset_path, document)
    if not labels:
        raise ValueError("Evaluation chunk labels are empty.")
    raw: Any = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("reviews"), list):
        raise ValueError("Review file must contain a reviews list.")
    return score_manual_reviews(dataset, raw["reviews"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_DATASET_PATH,
        help="Path to the labeled evaluation dataset.",
    )
    parser.add_argument("--k", type=int, default=DEFAULT_K)
    parser.add_argument(
        "--generation",
        action="store_true",
        help="Call the configured Groq model using only fictional-policy questions.",
    )
    parser.add_argument(
        "--reviews",
        type=Path,
        help="Aggregate human review labels from a JSON file.",
    )
    args = parser.parse_args()

    results: dict[str, Any] = {}
    if not args.reviews or args.generation:
        results = run_retrieval_benchmark(args.dataset, k=args.k)
    if args.generation:
        results["generation"] = run_generation_benchmark(args.dataset)
    if args.reviews:
        results["generation_review"] = _score_review_file(
            args.reviews,
            args.dataset,
        )
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
