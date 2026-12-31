"""Evaluate the existing TF-IDF policy retriever against a local gold dataset."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Sequence

from app.schemas.policy import PolicyPassage
from app.services.policy_ingestion import (
    DEFAULT_DEMO_POLICY_PATH,
    PolicyCorpus,
    PolicyIngestionError,
)
from app.services.policy_query import query_policy
from app.services.policy_retrieval import PolicyMatch, PolicyRetriever

DEFAULT_DATASET_PATH = (
    Path(__file__).resolve().parents[1]
    / "evaluation"
    / "policy_rag_questions.json"
)
DEFAULT_K = 3


@dataclass(frozen=True)
class EvaluationQuestion:
    id: str
    question: str
    category: str
    expected_relevant_section_ids: tuple[str, ...]
    sufficient_policy_evidence: bool
    expected_answer_points: tuple[str, ...]
    expected_abstention: bool


@dataclass(frozen=True)
class EvaluationDataset:
    dataset_id: str
    source_document: str
    policy_version: str
    questions: tuple[EvaluationQuestion, ...]


def load_dataset(path: Path, section_ids: set[str]) -> EvaluationDataset:
    """Load and validate evaluation labels against the ingested source sections."""
    raw: Any = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("questions"), list):
        raise ValueError("Evaluation dataset must contain a questions list.")

    questions: list[EvaluationQuestion] = []
    seen_ids: set[str] = set()
    for item in raw["questions"]:
        if not isinstance(item, dict):
            raise ValueError("Each evaluation question must be an object.")
        question = EvaluationQuestion(
            id=item["id"],
            question=item["question"],
            category=item["category"],
            expected_relevant_section_ids=tuple(
                item["expected_relevant_section_ids"]
            ),
            sufficient_policy_evidence=item["sufficient_policy_evidence"],
            expected_answer_points=tuple(item["expected_answer_points"]),
            expected_abstention=item["expected_abstention"],
        )
        if question.id in seen_ids:
            raise ValueError(f"Duplicate evaluation question ID: {question.id}")
        if not question.id or not question.question.strip():
            raise ValueError("Evaluation question IDs and text must be non-empty.")
        if not set(question.expected_relevant_section_ids) <= section_ids:
            raise ValueError(
                f"Question {question.id} references an unknown policy section."
            )
        if question.expected_abstention == question.sufficient_policy_evidence:
            raise ValueError(
                f"Question {question.id} has inconsistent evidence/abstention labels."
            )
        if question.sufficient_policy_evidence and not question.expected_answer_points:
            raise ValueError(
                f"Answerable question {question.id} must have expected answer points."
            )
        if question.sufficient_policy_evidence and not question.expected_relevant_section_ids:
            raise ValueError(
                f"Answerable question {question.id} must reference a policy section."
            )
        if not question.sufficient_policy_evidence and question.expected_answer_points:
            raise ValueError(
                f"Unsupported question {question.id} cannot assert answer points."
            )
        seen_ids.add(question.id)
        questions.append(question)

    if not questions:
        raise ValueError("Evaluation dataset must contain at least one question.")
    return EvaluationDataset(
        dataset_id=raw["dataset_id"],
        source_document=raw["source_document"],
        policy_version=raw["policy_version"],
        questions=tuple(questions),
    )


def precision_recall_at_k(
    expected_sections: set[str],
    retrieved_sections: Sequence[str],
    k: int,
) -> tuple[float, float]:
    """Return section-level P@K and recall@K; precision's denominator is K."""
    if k < 1:
        raise ValueError("K must be positive.")
    top_k = set(retrieved_sections[:k])
    relevant_found = len(expected_sections & top_k)
    precision = relevant_found / k
    recall = relevant_found / len(expected_sections) if expected_sections else 0.0
    return precision, recall


def reciprocal_rank(
    expected_sections: set[str],
    retrieved_sections: Sequence[str],
    k: int,
) -> float:
    """Return reciprocal rank of the first relevant section within K."""
    if k < 1:
        raise ValueError("K must be positive.")
    for rank, section_id in enumerate(retrieved_sections[:k], start=1):
        if section_id in expected_sections:
            return 1 / rank
    return 0.0


def _unique_section_ids(matches: Sequence[PolicyMatch]) -> list[str]:
    return list(dict.fromkeys(match.chunk.section_id for match in matches))


def _citation_matches_source(passage: PolicyPassage, corpus: PolicyCorpus) -> bool:
    for chunk in corpus.chunks:
        expected_citation = (
            f"{chunk.source_document}, version {chunk.version}, "
            f"section {chunk.section_id}, page {chunk.page}"
        )
        if (
            passage.text == chunk.excerpt
            and passage.source_document == chunk.source_document
            and passage.version == chunk.version
            and passage.section_id == chunk.section_id
            and passage.section_title == chunk.section_title
            and passage.page == chunk.page
            and passage.citation == expected_citation
        ):
            return True
    return False


def evaluate(
    dataset_path: Path = DEFAULT_DATASET_PATH,
    k: int = DEFAULT_K,
) -> dict[str, object]:
    """Run the offline baseline using the current retriever and query service."""
    if k < 1:
        raise ValueError("K must be positive.")
    corpus = PolicyCorpus()
    ingestion = corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH)
    if not ingestion.document.is_demo:
        raise PolicyIngestionError("Evaluation source must be labelled fictional.")
    if dataset_path.resolve() == DEFAULT_DATASET_PATH.resolve():
        if (
            ingestion.document.source_document
            != "resolveai_fictional_expense_policy.md"
            or ingestion.document.version != "DEMO-1.0"
        ):
            raise ValueError("Evaluation labels do not match the configured source.")

    dataset = load_dataset(
        dataset_path,
        {chunk.section_id for chunk in corpus.chunks},
    )
    if (
        dataset.source_document != ingestion.document.source_document
        or dataset.policy_version != ingestion.document.version
    ):
        raise ValueError("Evaluation dataset source/version does not match the policy.")

    retriever = PolicyRetriever(corpus.chunks)
    answerable = [
        question
        for question in dataset.questions
        if question.sufficient_policy_evidence
    ]
    unsupported = [
        question
        for question in dataset.questions
        if not question.sufficient_policy_evidence
    ]
    if not answerable or not unsupported:
        raise ValueError(
            "Evaluation dataset must include both answerable and unsupported questions."
        )
    precision_scores: list[float] = []
    recall_scores: list[float] = []
    reciprocal_ranks: list[float] = []
    abstention_correct = 0
    citation_correct = 0
    citation_total = 0
    relevant_citation_count = 0
    answerable_citation_total = 0
    category_counts: Counter[str] = Counter()

    for question in dataset.questions:
        category_counts[question.category] += 1
        matches = retriever.search(question.question, limit=k)
        ranked_sections = _unique_section_ids(matches)
        response = query_policy(question.question)
        if question.sufficient_policy_evidence:
            expected = set(question.expected_relevant_section_ids)
            precision, recall = precision_recall_at_k(
                expected,
                ranked_sections,
                k,
            )
            precision_scores.append(precision)
            recall_scores.append(recall)
            reciprocal_ranks.append(reciprocal_rank(expected, ranked_sections, k))
            for passage in response.passages:
                answerable_citation_total += 1
                if passage.section_id in expected:
                    relevant_citation_count += 1
        else:
            abstention_correct += (
                response.insufficient_evidence == question.expected_abstention
            )

        for passage in response.passages:
            citation_total += 1
            citation_correct += _citation_matches_source(passage, corpus)

    def mean(values: Sequence[float]) -> float:
        return round(sum(values) / len(values), 4) if values else 0.0

    return {
        "dataset_id": dataset.dataset_id,
        "source_document": dataset.source_document,
        "policy_version": dataset.policy_version,
        "retriever": "existing_tfidf_cosine",
        "k": k,
        "question_count": len(dataset.questions),
        "category_counts": dict(sorted(category_counts.items())),
        "answerable_question_count": len(answerable),
        "unsupported_question_count": len(unsupported),
        "metrics": {
            f"precision_at_{k}": mean(precision_scores),
            f"recall_at_{k}": mean(recall_scores),
            f"mrr_at_{k}": mean(reciprocal_ranks),
            "citation_metadata_correctness": (
                round(citation_correct / citation_total, 4)
                if citation_total
                else None
            ),
            "citation_metadata_count": citation_total,
            "relevant_citation_precision": (
                round(relevant_citation_count / answerable_citation_total, 4)
                if answerable_citation_total
                else None
            ),
            "answerable_citation_count": answerable_citation_total,
            "unsupported_abstention_accuracy": (
                round(abstention_correct / len(unsupported), 4)
                if unsupported
                else None
            ),
            "unsupported_abstention_correct": abstention_correct,
        },
        "methodology": (
            "Ranking metrics use unique section IDs from the raw TF-IDF top-K results "
            "for evidence-supported questions. Precision divides by K; recall divides "
            "by the number of expected relevant sections; MRR uses the first relevant "
            "section within K. Abstention uses the existing query_policy threshold. "
            "Citation metadata is checked against the ingested source chunk metadata."
        ),
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
