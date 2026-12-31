from app.services.policy_ingestion import DEFAULT_DEMO_POLICY_PATH, PolicyCorpus
from scripts.evaluate_policy_rag import (
    DEFAULT_DATASET_PATH,
    load_dataset,
    precision_recall_at_k,
    reciprocal_rank,
)


def test_ranking_metrics_use_k_and_expected_relevant_sections() -> None:
    precision, recall = precision_recall_at_k(
        {"MEAL-001", "HOTEL-001"},
        ["MEAL-001", "TRANSIT-001"],
        3,
    )

    assert precision == 1 / 3
    assert recall == 1 / 2
    assert reciprocal_rank(
        {"MEAL-001", "HOTEL-001"},
        ["TRANSIT-001", "MEAL-001"],
        3,
    ) == 1 / 2


def test_evaluation_dataset_is_unique_and_matches_source_sections() -> None:
    corpus = PolicyCorpus()
    document = corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH).document

    dataset = load_dataset(
        DEFAULT_DATASET_PATH,
        {chunk.section_id for chunk in document.chunks},
    )

    assert len(dataset.questions) == 30
    assert len({question.id for question in dataset.questions}) == 30
    assert (
        sum(question.sufficient_policy_evidence for question in dataset.questions)
        == 23
    )
    assert sum(question.expected_abstention for question in dataset.questions) == 7
    assert dataset.source_document == document.source_document
    assert dataset.policy_version == document.version
