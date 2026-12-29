"""Tests for fictional-policy ingestion, retrieval, and citations."""

from collections.abc import Generator
from datetime import date
from decimal import Decimal
from pathlib import Path
import shutil
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token
from app.db.session import get_db
from app.models.department import Department
from app.main import create_app
from app.models.expense import Expense
from app.models.user import User, UserRole
from app.services.policy_ingestion import (
    DEFAULT_DEMO_POLICY_PATH,
    PolicyCorpus,
    PolicyVersionConflict,
)
from app.services.policy_query import query_policy, retrieve_policy_for_expense
from app.services.policy_retrieval import PolicyRetriever


@pytest.fixture
def policy_client(pg_session: Session) -> Generator[TestClient, None, None]:
    token = uuid.uuid4().hex[:8]
    department = Department(name=f"Policy {token}", code=f"P-{token}")
    pg_session.add(department)
    pg_session.flush()
    employee = User(
        employee_code=f"POLICY-{token}",
        full_name="Policy Test Employee",
        email=f"policy-{token}@example.test",
        department_id=department.id,
        role=UserRole.EMPLOYEE.value,
        is_active=True,
    )
    pg_session.add(employee)
    pg_session.flush()
    app = create_app()
    app.dependency_overrides[get_db] = lambda: pg_session
    access_token = create_access_token(employee.id, get_settings())
    try:
        with TestClient(
            app,
            raise_server_exceptions=False,
            headers={"Authorization": f"Bearer {access_token}"},
        ) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


def _ingested_demo_corpus() -> PolicyCorpus:
    corpus = PolicyCorpus()
    corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH)
    return corpus


def test_demo_policy_ingestion_preserves_section_and_source_metadata() -> None:
    corpus = _ingested_demo_corpus()

    assert len(corpus.documents) == 1
    document = corpus.documents[0]
    assert document.source_document == DEFAULT_DEMO_POLICY_PATH.name
    assert document.version == "DEMO-1.0"
    assert document.is_demo is True
    assert len(document.chunks) == 6
    meal = next(chunk for chunk in document.chunks if chunk.section_id == "MEAL-001")
    assert meal.section_title == "Meal expenses"
    assert meal.page == 1
    assert meal.content.startswith("MEAL-001 Meal expenses\n")
    assert "USD 50 per person per meal" in meal.excerpt


def test_repeated_ingestion_is_idempotent() -> None:
    corpus = PolicyCorpus()
    first = corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH)
    second = corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH)

    assert first.duplicate is False
    assert second.duplicate is True
    assert len(corpus.chunks) == len(first.document.chunks)
    assert [chunk.chunk_id for chunk in corpus.chunks] == [
        chunk.chunk_id for chunk in first.document.chunks
    ]


def test_same_document_version_cannot_be_replaced_silently(
    tmp_path: Path,
) -> None:
    copy = tmp_path / DEFAULT_DEMO_POLICY_PATH.name
    shutil.copyfile(DEFAULT_DEMO_POLICY_PATH, copy)
    corpus = PolicyCorpus()
    corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH)
    copy.write_text(
        copy.read_text(encoding="utf-8").replace("USD 50", "USD 55"),
        encoding="utf-8",
    )

    with pytest.raises(PolicyVersionConflict):
        corpus.ingest_document(copy)


def test_chunking_repeats_section_context_for_each_chunk() -> None:
    corpus = PolicyCorpus()

    result = corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH, max_words=12)
    meal_chunks = [
        chunk for chunk in result.document.chunks if chunk.section_id == "MEAL-001"
    ]

    assert len(meal_chunks) > 1
    assert all(
        chunk.content.startswith("MEAL-001 Meal expenses\n")
        and chunk.version == "DEMO-1.0"
        and chunk.page == 1
        for chunk in meal_chunks
    )


def test_tfidf_retrieval_ranks_matching_meal_policy() -> None:
    retriever = PolicyRetriever(_ingested_demo_corpus().chunks)

    matches = retriever.search("What is the maximum meal expense per person?")

    assert matches
    assert matches[0].chunk.section_id == "MEAL-001"
    assert 0 < matches[0].relevance_score <= 1


@pytest.mark.parametrize(
    ("question", "expected_section"),
    [
        ("What is the meal limit per person?", "MEAL-001"),
        ("What is the hotel limit per night?", "HOTEL-001"),
        ("How do I travel locally on a business trip?", "TRANSIT-001"),
        ("What receipt is required?", "RECEIPT-001"),
        ("When is the expense submission deadline?", "DEADLINE-001"),
        ("Which expense categories are prohibited?", "PROHIBITED-001"),
    ],
)
def test_retriever_finds_each_demo_policy_topic(
    question: str,
    expected_section: str,
) -> None:
    retriever = PolicyRetriever(_ingested_demo_corpus().chunks)

    matches = retriever.search(question)

    assert matches
    assert matches[0].chunk.section_id == expected_section


def test_query_response_keeps_citation_and_marks_insufficient_evidence() -> None:
    supported = query_policy("What is the maximum meal expense?")
    unsupported = query_policy("What color is the office logo?")

    assert supported.insufficient_evidence is False
    assert supported.is_demo_policy is True
    assert supported.retrieval_method == "tfidf_cosine"
    assert len(supported.passages) == 1
    assert supported.passages[0].section_id == "MEAL-001"
    assert supported.passages[0].version == "DEMO-1.0"
    assert supported.passages[0].source_document == DEFAULT_DEMO_POLICY_PATH.name
    assert "section MEAL-001, page 1" in supported.passages[0].citation
    assert "not an approved company policy" in supported.answer
    assert unsupported.insufficient_evidence is True
    assert unsupported.passages == []
    assert "does not provide sufficient evidence" in unsupported.answer


def test_api_returns_citation_grounded_response_without_llm(
    policy_client: TestClient,
) -> None:
    response = policy_client.post(
        "/api/v1/policies/query",
        json={"question": "What is the maximum meal expense?"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["retrieval_method"] == "tfidf_cosine"
    assert body["is_demo_policy"] is True
    assert body["insufficient_evidence"] is False
    assert body["passages"][0]["section_id"] == "MEAL-001"
    assert body["passages"][0]["version"] == "DEMO-1.0"
    assert body["passages"][0]["page"] == 1


def test_api_rejects_blank_policy_question(
    policy_client: TestClient,
) -> None:
    response = policy_client.post(
        "/api/v1/policies/query",
        json={"question": "   "},
    )

    assert response.status_code == 422


def test_api_reports_insufficient_evidence_for_unsupported_question(
    policy_client: TestClient,
) -> None:
    response = policy_client.post(
        "/api/v1/policies/query",
        json={"question": "What color is the office logo?"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["insufficient_evidence"] is True
    assert body["passages"] == []


def test_expense_context_query_retrieves_policy_without_a_decision() -> None:
    expense = Expense(
        claim_id=uuid.uuid4(),
        category="MEALS",
        vendor_name="Example Cafe",
        amount=Decimal("42.00"),
        currency="USD",
        transaction_date=date(2026, 3, 5),
        tax_amount=Decimal("0.00"),
    )

    result = retrieve_policy_for_expense(expense, event_name="Demo offsite")

    assert result.passages
    assert result.passages[0].section_id == "MEAL-001"
    assert result.insufficient_evidence is False
