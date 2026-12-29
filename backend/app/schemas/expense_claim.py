"""Request and response schemas for employee expense claims."""

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.expense_claim import FundingType
from app.schemas.expense import ExpenseRead


class ExpenseClaimCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: Optional[UUID] = None
    funding_type: FundingType
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class ExpenseClaimRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    claim_number: str
    event_id: Optional[UUID]
    funding_type: str
    status: str
    currency: str
    submitted_at: Optional[datetime]
    created_at: datetime


class ClaimWorkflowHistoryRead(BaseModel):
    id: UUID
    action: str
    decision: Optional[
        Literal["APPROVED", "REJECTED", "REQUEST_CLARIFICATION"]
    ] = None
    actor_name: Optional[str]
    comment: Optional[str]
    old_status: Optional[str]
    new_status: Optional[str]
    created_at: datetime


class ExpenseClaimDetail(ExpenseClaimRead):
    expenses: list[ExpenseRead]
    workflow_history: list[ClaimWorkflowHistoryRead] = Field(default_factory=list)


class ClarificationResponseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    comment: str = Field(min_length=1, max_length=4000)

