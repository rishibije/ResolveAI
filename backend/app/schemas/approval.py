from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ApprovalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["APPROVED", "REJECTED", "REQUEST_CLARIFICATION"]
    comment: str = Field(min_length=1, max_length=4000)


class ApprovalEmployeeSummary(BaseModel):
    id: UUID
    employee_code: str
    full_name: str
    department_id: UUID
    department_name: str


class ApprovalEventRead(BaseModel):
    id: UUID
    event_code: str
    name: str
    description: Optional[str]
    start_date: str
    end_date: str
    status: str


class ApprovalAuditRead(BaseModel):
    id: UUID
    action: str
    actor_id: Optional[UUID]
    actor_name: Optional[str]
    comment: Optional[str]
    old_status: Optional[str]
    new_status: Optional[str]
    created_at: datetime


class ApprovalExceptionRead(BaseModel):
    id: UUID
    expense_id: Optional[UUID]
    rule_id: str
    severity: str
    description: str
    status: str


class ApprovalRuleResultRead(BaseModel):
    expense_id: UUID
    rule_id: str
    outcome: str
    explanation: str
    rule_severity: str
    source_document: str
    policy_version: str
    section_id: Optional[str]
    page: Optional[int]


class ApprovalVerificationRead(BaseModel):
    id: UUID
    policy_version_id: UUID
    run_number: int
    overall_status: str
    created_at: datetime
    is_demo_policy: bool
    policy_name: Optional[str]
    policy_version: Optional[str]
    source_document: Optional[str]
    overall_outcome: Optional[str]
    demonstration_notice: Optional[str]
    rule_results: list[ApprovalRuleResultRead]
    exceptions: list[ApprovalExceptionRead]


class ApprovalPendingRead(BaseModel):
    approval_id: UUID
    claim_id: UUID
    claim_number: str
    claim_status: str
    employee: ApprovalEmployeeSummary
    currency: str
    submitted_at: datetime
    verification: ApprovalVerificationRead


class ApprovalReceiptRead(BaseModel):
    id: UUID
    file_name: str
    mime_type: str
    ocr_status: str
    uploaded_at: datetime


class ApprovalExpenseRead(BaseModel):
    id: UUID
    category: str
    vendor_name: str
    amount: str
    currency: str
    transaction_date: str
    description: Optional[str]
    tax_amount: str
    receipts: list[ApprovalReceiptRead]


class ApprovalHistoryRead(BaseModel):
    id: UUID
    previous_status: Optional[str]
    new_status: str
    changed_by: UUID
    changed_by_name: str
    comments: Optional[str]
    created_at: datetime


class ApprovalTaskRead(BaseModel):
    id: UUID
    verification_run_id: UUID
    approval_stage: str
    status: str
    comments: Optional[str]
    acted_at: Optional[datetime]
    history: list[ApprovalHistoryRead]


class ApprovalReviewRead(BaseModel):
    claim_id: UUID
    claim_number: str
    claim_status: str
    funding_type: str
    currency: str
    event_id: Optional[UUID]
    submitted_at: Optional[datetime]
    employee: ApprovalEmployeeSummary
    event: Optional[ApprovalEventRead]
    expenses: list[ApprovalExpenseRead]
    verification_runs: list[ApprovalVerificationRead]
    approval_tasks: list[ApprovalTaskRead]
    audit_history: list[ApprovalAuditRead]


class ApprovalDecisionRead(BaseModel):
    approval_id: UUID
    claim_id: UUID
    approval_stage: Literal["MANAGER"]
    decision: Literal["APPROVED", "REJECTED", "REQUEST_CLARIFICATION"]
    comment: str
    acted_at: datetime
    claim_status: str
    claim_decision_final: bool
