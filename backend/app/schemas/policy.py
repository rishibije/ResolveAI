"""Request and response schemas for policy evidence retrieval."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PolicyQueryRequest(BaseModel):
    """Natural-language question submitted to the policy retriever."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=3, max_length=500)

    @field_validator("question", mode="before")
    @classmethod
    def strip_and_reject_empty_question(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError("Question must not be blank.")
        return value


class PolicyPassage(BaseModel):
    """Retrieved passage with its source citation and relevance score."""

    text: str
    source_document: str
    version: str
    section_id: str
    section_title: str
    page: int = Field(ge=1)
    citation: str
    relevance_score: float = Field(ge=0, le=1)


class PolicyQueryResponse(BaseModel):
    """Extractive answer and the evidence that supports it."""

    answer: str
    passages: list[PolicyPassage]
    insufficient_evidence: bool
    retrieval_method: Literal["tfidf_cosine"]
    is_demo_policy: bool


class PolicyChatRequest(PolicyQueryRequest):
    """Question submitted to the informational semantic policy assistant."""


class PolicyChatResponse(BaseModel):
    """LLM-generated informational answer with backend-validated citations."""

    answer: str
    passages: list[PolicyPassage]
    insufficient_evidence: bool
    retrieval_method: Literal["semantic_faiss"]
    is_demo_policy: bool
