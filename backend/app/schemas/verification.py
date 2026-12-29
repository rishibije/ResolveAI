from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class VerificationRequest(BaseModel):
    """Empty request body; callers cannot submit a policy result or rule data."""

    model_config = ConfigDict(extra="forbid")


class VerificationRuleResult(BaseModel):
    expense_id: UUID
    rule_id: str
    outcome: Literal["PASS", "FAIL", "NEEDS_REVIEW"]
    explanation: str
    rule_severity: str
    source_document: str
    policy_version: str
    section_id: str | None
    page: int | None


class VerificationExceptionResult(BaseModel):
    id: UUID
    expense_id: UUID
    rule_id: str
    severity: str
    status: str
    description: str


class VerificationResponse(BaseModel):
    claim_id: UUID
    verification_run_id: UUID
    policy_version_id: UUID
    run_number: int
    overall_outcome: Literal["PASS", "FAIL", "NEEDS_REVIEW"]
    persisted_status: Literal["PASSED", "FAILED", "NEEDS_REVIEW"]
    is_demo_policy: Literal[True]
    policy_name: str
    policy_version: str
    source_document: str
    rule_results: list[VerificationRuleResult]
    exceptions: list[VerificationExceptionResult]
    demonstration_notice: str
