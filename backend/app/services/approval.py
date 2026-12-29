import logging
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Any, Optional
from uuid import UUID

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.approval import Approval, ApprovalStage, ApprovalStatus
from app.models.approval_history import ApprovalHistory
from app.models.audit_log import AuditLog
from app.models.expense import Expense
from app.models.expense_claim import ClaimStatus, ExpenseClaim
from app.models.receipt import Receipt
from app.models.user import User, UserRole
from app.models.verification_run import VerificationRun
from app.repositories import approval as approval_repository
from app.schemas.approval import (
    ApprovalAuditRead,
    ApprovalDecisionRead,
    ApprovalDecisionRequest,
    ApprovalEmployeeSummary,
    ApprovalEventRead,
    ApprovalExceptionRead,
    ApprovalExpenseRead,
    ApprovalHistoryRead,
    ApprovalPendingRead,
    ApprovalReceiptRead,
    ApprovalReviewRead,
    ApprovalRuleResultRead,
    ApprovalTaskRead,
    ApprovalVerificationRead,
)

logger = logging.getLogger(__name__)
_DATABASE_UNAVAILABLE_DETAIL = (
    "Approval data is unavailable for the current runtime database."
)
_CLAIM_NOT_FOUND = "Assigned expense claim not found."


class ApprovalReviewDataError(ValueError):
    """Persisted verification data cannot be safely presented for review."""


def list_pending_approvals(
    db: Session,
    manager: User,
) -> list[ApprovalPendingRead]:
    _require_manager(manager)
    try:
        approvals = approval_repository.list_pending_manager_approvals(
            db,
            manager.id,
        )
        return [_pending_read(approval) for approval in approvals]
    except (ApprovalReviewDataError, ValidationError, SQLAlchemyError) as exc:
        db.rollback()
        _log_database_failure(exc)
        raise _database_unavailable() from None


def get_claim_review(
    db: Session,
    manager: User,
    claim_id: UUID,
) -> ApprovalReviewRead:
    _require_manager(manager)
    try:
        claim = approval_repository.get_claim_for_manager_review(
            db,
            claim_id,
            manager.id,
        )
        if claim is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=_CLAIM_NOT_FOUND,
            )
        assigned_tasks = approval_repository.list_manager_approval_history(
            db,
            claim.id,
            manager.id,
        )
        if not assigned_tasks:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=_CLAIM_NOT_FOUND,
            )
        claim_run_ids = {run.id for run in claim.verification_runs}
        if any(
            approval.verification_run_id not in claim_run_ids
            for approval in assigned_tasks
        ):
            raise ApprovalReviewDataError(
                "A Manager approval references a different claim's verification run."
            )
        claim_expense_ids = {expense.id for expense in claim.expenses}
        for run in claim.verification_runs:
            _validate_run_claim_evidence(run, claim.id, claim_expense_ids)

        return ApprovalReviewRead(
            claim_id=claim.id,
            claim_number=claim.claim_number,
            claim_status=claim.status,
            funding_type=claim.funding_type,
            currency=claim.currency,
            event_id=claim.event_id,
            submitted_at=claim.submitted_at,
            employee=_employee_summary(claim.employee),
            event=(
                ApprovalEventRead(
                    id=claim.event.id,
                    event_code=claim.event.event_code,
                    name=claim.event.name,
                    description=claim.event.description,
                    start_date=claim.event.start_date.isoformat(),
                    end_date=claim.event.end_date.isoformat(),
                    status=claim.event.status,
                )
                if claim.event is not None
                else None
            ),
            expenses=[
                _expense_read(expense)
                for expense in sorted(
                    claim.expenses,
                    key=lambda item: (item.transaction_date, str(item.id)),
                )
            ],
            verification_runs=[
                _verification_read(run, claim_expense_ids, claim.id)
                for run in sorted(
                    claim.verification_runs,
                    key=lambda item: (item.run_number, str(item.id)),
                )
            ],
            approval_tasks=[
                _approval_task_read(approval)
                for approval in assigned_tasks
            ],
            audit_history=[
                _audit_read(item)
                for item in approval_repository.list_claim_audit_history(
                    db,
                    claim.id,
                )
            ],
        )
    except HTTPException:
        raise
    except (ApprovalReviewDataError, ValidationError, SQLAlchemyError) as exc:
        db.rollback()
        _log_database_failure(exc)
        raise _database_unavailable() from None


def decide_manager_approval(
    db: Session,
    manager: User,
    claim_id: UUID,
    payload: ApprovalDecisionRequest,
) -> ApprovalDecisionRead:
    _require_manager(manager)
    try:
        claim = approval_repository.lock_claim_for_manager_decision(
            db,
            claim_id,
            manager.id,
        )
        if claim is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=_CLAIM_NOT_FOUND,
            )
        if claim.employee_id == manager.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Managers cannot decide their own claims.",
            )
        if claim.status != ClaimStatus.PENDING_APPROVAL.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The claim is not awaiting a Manager decision.",
            )

        approval = approval_repository.get_latest_manager_approval_for_update(
            db,
            claim.id,
            manager.id,
        )
        if approval is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=_CLAIM_NOT_FOUND,
            )
        if approval.status != ApprovalStatus.PENDING.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This Manager approval has already been decided.",
            )
        if approval.verification_run.claim_id != claim.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The approval is not linked to this claim's verification run.",
            )

        previous_status = approval.status
        new_status = (
            ApprovalStatus.RETURNED_FOR_CLARIFICATION.value
            if payload.decision == "REQUEST_CLARIFICATION"
            else payload.decision
        )
        acted_at = datetime.now(timezone.utc)
        previous_claim_status = claim.status
        if new_status == ApprovalStatus.REJECTED.value:
            claim.status = ClaimStatus.REJECTED.value
        elif new_status == ApprovalStatus.RETURNED_FOR_CLARIFICATION.value:
            claim.status = ClaimStatus.NEEDS_CLARIFICATION.value

        approval.status = new_status
        approval.comments = payload.comment
        approval.acted_at = acted_at
        history = ApprovalHistory(
            approval_id=approval.id,
            previous_status=previous_status,
            new_status=new_status,
            changed_by=manager.id,
            comments=payload.comment,
        )
        audit = AuditLog(
            actor_id=manager.id,
            entity_type="expense_claim",
            entity_id=claim.id,
            action=(
                "CLARIFICATION_REQUESTED"
                if payload.decision == "REQUEST_CLARIFICATION"
                else "APPROVAL_DECIDED"
            ),
            old_values={
                "approval_status": previous_status,
                "claim_status": previous_claim_status,
            },
            new_values={
                "approval_id": str(approval.id),
                "approval_stage": ApprovalStage.MANAGER.value,
                "verification_run_id": str(approval.verification_run_id),
                "verification_run_number":
                    approval_repository.latest_verification_run_number(db, claim.id),
                "approval_status": new_status,
                "claim_status": claim.status,
                "decision": payload.decision,
                "comment": payload.comment,
            },
        )
        db.add_all([history, audit])
        db.flush()
        response = ApprovalDecisionRead(
            approval_id=approval.id,
            claim_id=claim.id,
            approval_stage=ApprovalStage.MANAGER.value,
            decision=payload.decision,
            comment=payload.comment,
            acted_at=acted_at,
            claim_status=claim.status,
            claim_decision_final=payload.decision == "REJECTED",
        )
        db.commit()
        return response
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        _log_database_failure(exc)
        raise _database_unavailable() from None


def _require_manager(manager: User) -> None:
    if not manager.is_active or manager.role != UserRole.MANAGER.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="An active Manager role is required.",
        )


def _employee_summary(employee: User) -> ApprovalEmployeeSummary:
    return ApprovalEmployeeSummary(
        id=employee.id,
        employee_code=employee.employee_code,
        full_name=employee.full_name,
        department_id=employee.department_id,
        department_name=employee.department.name,
    )


def _pending_read(approval: Approval) -> ApprovalPendingRead:
    if approval.verification_run.claim_id != approval.claim.id:
        raise ApprovalReviewDataError(
            "A Manager approval references a different claim's verification run."
        )
    return ApprovalPendingRead(
        approval_id=approval.id,
        claim_id=approval.claim.id,
        claim_number=approval.claim.claim_number,
        claim_status=approval.claim.status,
        employee=_employee_summary(approval.claim.employee),
        currency=approval.claim.currency,
        submitted_at=approval.claim.submitted_at,
        verification=_verification_read(
            approval.verification_run,
            {expense.id for expense in approval.claim.expenses},
            approval.claim.id,
        ),
    )


def _expense_read(expense: Expense) -> ApprovalExpenseRead:
    return ApprovalExpenseRead(
        id=expense.id,
        category=expense.category,
        vendor_name=expense.vendor_name,
        amount=f"{expense.amount:.2f}",
        currency=expense.currency,
        transaction_date=expense.transaction_date.isoformat(),
        description=expense.description,
        tax_amount=f"{expense.tax_amount:.2f}",
        receipts=[
            _receipt_read(receipt)
            for receipt in sorted(expense.receipts, key=lambda item: str(item.id))
        ],
    )


def _receipt_read(receipt: Receipt) -> ApprovalReceiptRead:
    return ApprovalReceiptRead(
        id=receipt.id,
        file_name=receipt.file_name,
        mime_type=receipt.mime_type,
        ocr_status=receipt.ocr_status,
        uploaded_at=receipt.uploaded_at,
    )


def _verification_read(
    run: VerificationRun,
    claim_expense_ids: set[UUID],
    claim_id: UUID,
) -> ApprovalVerificationRead:
    _validate_run_claim_evidence(run, claim_id, claim_expense_ids)
    results_json = run.results_json
    if not isinstance(results_json, dict):
        raise ApprovalReviewDataError("Verification results are not a JSON object.")

    raw_rule_results = results_json.get("rule_results", [])
    if not isinstance(raw_rule_results, list):
        raise ApprovalReviewDataError("Verification rule results are malformed.")
    rule_results = [
        _rule_result_read(item)
        for item in raw_rule_results
    ]
    return ApprovalVerificationRead(
        id=run.id,
        policy_version_id=run.policy_version_id,
        run_number=run.run_number,
        overall_status=run.overall_status,
        created_at=run.created_at,
        is_demo_policy=results_json.get("is_demo_policy") is True,
        policy_name=_optional_string(results_json.get("policy_name")),
        policy_version=_optional_string(results_json.get("policy_version")),
        source_document=_safe_source_name(results_json.get("source_document")),
        overall_outcome=_optional_string(results_json.get("overall_outcome")),
        demonstration_notice=_optional_string(
            results_json.get("demonstration_notice")
        ),
        rule_results=rule_results,
        exceptions=[
            _exception_read(exception)
            for exception in sorted(run.exceptions, key=lambda item: str(item.id))
        ],
    )


def _validate_run_claim_evidence(
    run: VerificationRun,
    claim_id: UUID,
    claim_expense_ids: set[UUID],
) -> None:
    if run.claim_id != claim_id:
        raise ApprovalReviewDataError(
            "A verification run references a different claim."
        )
    if not isinstance(run.results_json, dict):
        raise ApprovalReviewDataError("Verification results are not a JSON object.")
    rule_results = run.results_json.get("rule_results", [])
    if not isinstance(rule_results, list):
        raise ApprovalReviewDataError("Verification rule results are malformed.")
    for item in rule_results:
        if not isinstance(item, dict):
            raise ApprovalReviewDataError("A verification rule result is malformed.")
        expense_id = item.get("expense_id")
        try:
            parsed_expense_id = UUID(str(expense_id))
        except (ValueError, TypeError, AttributeError):
            raise ApprovalReviewDataError(
                "A verification rule references an invalid expense."
            ) from None
        if parsed_expense_id not in claim_expense_ids:
            raise ApprovalReviewDataError(
                "A verification rule references an expense outside its claim."
            )
    for exception in run.exceptions:
        if (
            exception.expense_id is not None
            and exception.expense_id not in claim_expense_ids
        ):
            raise ApprovalReviewDataError(
                "A verification exception references an expense outside its claim."
            )


def _rule_result_read(item: Any) -> ApprovalRuleResultRead:
    if not isinstance(item, dict):
        raise ApprovalReviewDataError("A verification rule result is malformed.")
    source_document = _safe_source_name(item.get("source_document"))
    if source_document is None:
        raise ApprovalReviewDataError("A verification citation lacks a source.")
    try:
        return ApprovalRuleResultRead(
            expense_id=item["expense_id"],
            rule_id=item["rule_id"],
            outcome=item["outcome"],
            explanation=item["explanation"],
            rule_severity=item["rule_severity"],
            source_document=source_document,
            policy_version=item["policy_version"],
            section_id=item.get("section_id"),
            page=item.get("page"),
        )
    except (KeyError, ValidationError) as exc:
        raise ApprovalReviewDataError(
            "A verification rule result cannot be presented safely."
        ) from exc


def _exception_read(exception: Any) -> ApprovalExceptionRead:
    return ApprovalExceptionRead(
        id=exception.id,
        expense_id=exception.expense_id,
        rule_id=exception.exception_type,
        severity=exception.severity,
        description=exception.description,
        status=exception.status,
    )


def _approval_task_read(approval: Approval) -> ApprovalTaskRead:
    return ApprovalTaskRead(
        id=approval.id,
        verification_run_id=approval.verification_run_id,
        approval_stage=approval.approval_stage,
        status=approval.status,
        comments=approval.comments,
        acted_at=approval.acted_at,
        history=[
            ApprovalHistoryRead(
                id=history.id,
                previous_status=history.previous_status,
                new_status=history.new_status,
                changed_by=history.changed_by,
                changed_by_name=history.changed_by_user.full_name,
                comments=history.comments,
                created_at=history.created_at,
            )
            for history in sorted(
                approval.history,
                key=lambda item: (item.created_at, str(item.id)),
            )
        ],
    )


def _audit_read(item: AuditLog) -> ApprovalAuditRead:
    new_values = item.new_values if isinstance(item.new_values, dict) else {}
    old_values = item.old_values if isinstance(item.old_values, dict) else {}
    comment = new_values.get("comment")
    old_status = old_values.get("claim_status")
    new_status = new_values.get("claim_status")
    return ApprovalAuditRead(
        id=item.id,
        action=item.action,
        actor_id=item.actor_id,
        actor_name=item.actor.full_name if item.actor is not None else None,
        comment=comment if isinstance(comment, str) else None,
        old_status=old_status if isinstance(old_status, str) else None,
        new_status=new_status if isinstance(new_status, str) else None,
        created_at=item.created_at,
    )


def _safe_source_name(value: Any) -> Optional[str]:
    if not isinstance(value, str) or not value.strip():
        return None
    return PurePosixPath(value.strip().replace("\\", "/")).name


def _optional_string(value: Any) -> Optional[str]:
    return value if isinstance(value, str) else None


def _database_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=_DATABASE_UNAVAILABLE_DETAIL,
    )


def _log_database_failure(exc: BaseException) -> None:
    logger.error("Manager approval operation failed (%s).", type(exc).__name__)


