"""Business rules for employee-owned expense claims."""

import logging
import re
import uuid
from datetime import datetime, timezone
from typing import NoReturn, Optional
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.approval import Approval, ApprovalStage, ApprovalStatus
from app.models.audit_log import AuditLog
from app.models.expense import Expense, ExpenseApprovalStatus
from app.models.expense_claim import ClaimStatus, ExpenseClaim, FundingType
from app.models.user import User, UserRole
from app.repositories import expense_claim as claim_repository
from app.schemas.expense_claim import (
    ClaimWorkflowHistoryRead,
    ClarificationResponseRequest,
    ExpenseClaimCreate,
    ExpenseClaimDetail,
)

logger = logging.getLogger(__name__)


def create_claim(
    db: Session,
    employee: User,
    payload: ExpenseClaimCreate,
) -> ExpenseClaim:
    if re.fullmatch(r"[A-Z]{3}", payload.currency) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Currency must be an uppercase three-letter code.",
        )
    if payload.funding_type == FundingType.COMPANY_ADVANCE and payload.event_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Company-advance claims require an event.",
        )
    if payload.event_id is not None and not claim_repository.event_exists(
        db, payload.event_id
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The selected event was not found.",
        )

    claim_id = uuid.uuid4()
    claim = ExpenseClaim(
        id=claim_id,
        claim_number=f"CLM-{claim_id.hex.upper()}",
        employee_id=employee.id,
        event_id=payload.event_id,
        funding_type=payload.funding_type.value,
        currency=payload.currency,
    )
    try:
        claim_repository.add_claim(db, claim)
        db.flush()
        db.add(
            AuditLog(
                actor_id=employee.id,
                entity_type="expense_claim",
                entity_id=claim.id,
                action="CLAIM_CREATED",
                new_values={
                    "claim_number": claim.claim_number,
                    "funding_type": claim.funding_type,
                    "currency": claim.currency,
                    "claim_status": claim.status,
                },
            )
        )
        db.commit()
        db.refresh(claim)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The claim conflicts with existing data.",
        ) from None
    return claim


def list_claims(
    db: Session,
    employee: User,
    *,
    limit: int,
    offset: int,
) -> list[ExpenseClaim]:
    return claim_repository.list_employee_claims(
        db,
        employee.id,
        limit=limit,
        offset=offset,
    )


def get_claim(
    db: Session,
    employee: User,
    claim_id: UUID,
    *,
    include_expenses: bool = False,
) -> Optional[ExpenseClaim]:
    claim = claim_repository.get_employee_claim(
        db,
        claim_id,
        employee.id,
        include_expenses=include_expenses,
    )
    if claim is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The expense claim was not found.",
        )
    return claim


def get_claim_detail(
    db: Session,
    employee: User,
    claim_id: UUID,
) -> ExpenseClaimDetail:
    claim = get_claim(db, employee, claim_id, include_expenses=True)
    history = [
        _workflow_history_read(item)
        for item in claim_repository.list_claim_workflow_audit(db, claim.id)
    ]
    return ExpenseClaimDetail.model_validate(claim).model_copy(
        update={"workflow_history": history}
    )


def submit_claim(
    db: Session,
    employee: User,
    claim_id: UUID,
) -> ExpenseClaim:
    try:
        claim = _owned_claim_for_update(db, employee, claim_id)
        if claim.status != ClaimStatus.DRAFT.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only draft claims can be submitted.",
            )
        if not claim.expenses:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="A claim must contain at least one expense before submission.",
            )
        _assigned_active_manager(db, employee.id)
        old_status = claim.status
        claim.status = ClaimStatus.SUBMITTED.value
        claim.submitted_at = datetime.now(timezone.utc)
        db.add(
            AuditLog(
                actor_id=employee.id,
                entity_type="expense_claim",
                entity_id=claim.id,
                action="CLAIM_SUBMITTED",
                old_values={"claim_status": old_status},
                new_values={
                    "claim_status": claim.status,
                    "comment": None,
                    "verification_run_number_before_submission":
                        claim_repository.latest_verification_run_number(db, claim.id),
                },
            )
        )
        db.commit()
        db.refresh(claim)
        return claim
    except HTTPException:
        db.rollback()
        raise
    except SQLAlchemyError as exc:
        return _database_failure(db, exc)


def route_submitted_claim(
    db: Session,
    employee: User,
    claim_id: UUID,
) -> ExpenseClaim:
    try:
        claim = _owned_claim_for_update(db, employee, claim_id)
        if claim.status != ClaimStatus.SUBMITTED.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only a submitted claim can be routed for Manager review.",
            )
        manager = _assigned_active_manager(db, employee.id)
        verification = claim_repository.get_latest_verification_run(
            db,
            claim.id,
        )
        history = claim_repository.list_claim_workflow_audit(db, claim.id)
        submission = next(
            (
                item for item in reversed(history)
                if item.action == "CLAIM_SUBMITTED"
            ),
            None,
        )
        if submission is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The claim submission history is unavailable.",
            )
        baseline = _audit_run_number(
            submission,
            "verification_run_number_before_submission",
        )
        if (
            verification is None
            or verification.claim_id != claim.id
            or verification.run_number <= baseline
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Run verification after submission before routing this claim.",
            )
        _create_manager_task(db, claim, manager, verification.id)
        old_status = claim.status
        claim.status = ClaimStatus.PENDING_APPROVAL.value
        _record_routing_audit(
            db,
            employee.id,
            claim,
            old_status,
            "CLAIM_ROUTED_TO_MANAGER",
            verification.id,
            verification.run_number,
        )
        db.commit()
        db.refresh(claim)
        return claim
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A Manager review task already exists for this claim.",
        ) from None
    except SQLAlchemyError as exc:
        return _database_failure(db, exc)


def respond_to_clarification(
    db: Session,
    employee: User,
    claim_id: UUID,
    payload: ClarificationResponseRequest,
) -> ClaimWorkflowHistoryRead:
    try:
        claim = _owned_claim_for_update(db, employee, claim_id)
        if claim.status != ClaimStatus.NEEDS_CLARIFICATION.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This claim is not awaiting clarification.",
            )
        request = _latest_clarification_request(
            claim_repository.list_claim_workflow_audit(db, claim.id)
        )
        if request is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No Manager clarification request is available for this claim.",
            )
        approval_id = _audit_approval_id(request)
        history = claim_repository.list_claim_workflow_audit(db, claim.id)
        if any(
            item.action == "CLARIFICATION_RESPONDED"
            and _audit_approval_id(item) == approval_id
            for item in history
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A response has already been recorded for this clarification request.",
            )

        audit = AuditLog(
            actor_id=employee.id,
            entity_type="expense_claim",
            entity_id=claim.id,
            action="CLARIFICATION_RESPONDED",
            old_values={"claim_status": claim.status},
            new_values={
                "claim_status": claim.status,
                "approval_id": str(approval_id),
                "comment": payload.comment,
                "verification_run_number_at_response":
                    claim_repository.latest_verification_run_number(db, claim.id),
            },
        )
        db.add(audit)
        db.flush()
        result = _workflow_history_read(audit)
        db.commit()
        return result
    except HTTPException:
        db.rollback()
        raise
    except SQLAlchemyError as exc:
        return _database_failure(db, exc)


def resubmit_claim(
    db: Session,
    employee: User,
    claim_id: UUID,
) -> ExpenseClaim:
    try:
        claim = _owned_claim_for_update(db, employee, claim_id)
        if claim.status != ClaimStatus.NEEDS_CLARIFICATION.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only a claim awaiting clarification can be resubmitted.",
            )
        if not claim.expenses:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="A claim must contain at least one expense before resubmission.",
            )
        history = claim_repository.list_claim_workflow_audit(db, claim.id)
        request = _latest_clarification_request(history)
        if request is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No Manager clarification request is available for this claim.",
            )
        approval_id = _audit_approval_id(request)
        response = next(
            (
                item for item in reversed(history)
                if item.action == "CLARIFICATION_RESPONDED"
                and _audit_approval_id(item) == approval_id
            ),
            None,
        )
        if response is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Respond to the Manager's clarification request before resubmission.",
            )
        manager = _assigned_active_manager(db, employee.id)
        verification = claim_repository.get_latest_verification_run(
            db,
            claim.id,
        )
        edited_run_baselines = [
            _audit_run_number(item, "verification_run_number_at_edit")
            for item in history
            if item.action in {
                "EXPENSE_ADDED",
                "EXPENSE_UPDATED",
                "RECEIPT_ADDED",
            }
            and isinstance(item.new_values, dict)
        ]
        response_baseline = _audit_run_number(
            response,
            "verification_run_number_at_response",
        )
        required_run_number = max([response_baseline, *edited_run_baselines])
        if (
            verification is None
            or verification.claim_id != claim.id
            or verification.run_number <= required_run_number
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Run verification after your clarification response before resubmission.",
            )

        _create_manager_task(db, claim, manager, verification.id)
        for expense in claim.expenses:
            expense.approval_status = ExpenseApprovalStatus.PENDING.value
            expense.approved_amount = None
            expense.review_note = None
        old_status = claim.status
        claim.status = ClaimStatus.PENDING_APPROVAL.value
        _record_routing_audit(
            db,
            employee.id,
            claim,
            old_status,
            "CLAIM_RESUBMITTED",
            verification.id,
            verification.run_number,
        )
        db.commit()
        db.refresh(claim)
        return claim
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A Manager review task already exists for this claim.",
        ) from None
    except SQLAlchemyError as exc:
        return _database_failure(db, exc)


def _owned_claim_for_update(
    db: Session,
    employee: User,
    claim_id: UUID,
) -> ExpenseClaim:
    claim = claim_repository.get_employee_claim_for_update(
        db,
        claim_id,
        employee.id,
    )
    if claim is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The expense claim was not found.",
        )
    return claim


def _assigned_active_manager(db: Session, employee_id: UUID) -> User:
    employee = claim_repository.get_employee_for_update(db, employee_id)
    if employee is None or employee.manager_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Assign an active Manager before submitting this claim.",
        )
    manager = claim_repository.get_active_manager_for_update(db, employee.manager_id)
    if manager is None or manager.id == employee.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The assigned Manager is inactive or invalid.",
        )
    return manager


def _create_manager_task(
    db: Session,
    claim: ExpenseClaim,
    manager: User,
    verification_run_id: UUID,
) -> None:
    pending = db.scalar(
        select(Approval.id).where(
            Approval.claim_id == claim.id,
            Approval.approval_stage == ApprovalStage.MANAGER.value,
            Approval.status == ApprovalStatus.PENDING.value,
        )
    )
    if pending is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A pending Manager review task already exists for this claim.",
        )
    db.add(
        Approval(
            claim_id=claim.id,
            verification_run_id=verification_run_id,
            approver_id=manager.id,
            approval_stage=ApprovalStage.MANAGER.value,
            status=ApprovalStatus.PENDING.value,
        )
    )


def _record_routing_audit(
    db: Session,
    actor_id: UUID,
    claim: ExpenseClaim,
    old_status: str,
    action: str,
    verification_run_id: UUID,
    verification_run_number: int,
) -> None:
    db.add(
        AuditLog(
            actor_id=actor_id,
            entity_type="expense_claim",
            entity_id=claim.id,
            action=action,
            old_values={"claim_status": old_status},
            new_values={
                "claim_status": claim.status,
                "approval_stage": ApprovalStage.MANAGER.value,
                "verification_run_id": str(verification_run_id),
                "verification_run_number": verification_run_number,
            },
        )
    )


def _latest_clarification_request(
    history: list[AuditLog],
) -> Optional[AuditLog]:
    return next(
        (
            item for item in reversed(history)
            if item.action == "CLARIFICATION_REQUESTED"
        ),
        None,
    )


def _audit_approval_id(item: AuditLog) -> Optional[str]:
    if not isinstance(item.new_values, dict):
        return None
    approval_id = item.new_values.get("approval_id")
    return approval_id if isinstance(approval_id, str) else None


def _audit_run_number(item: AuditLog, key: str) -> int:
    value = item.new_values.get(key) if isinstance(item.new_values, dict) else None
    if type(value) is not int or value < 0:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Claim workflow history cannot be evaluated safely.",
        )
    return value


def _workflow_history_read(item: AuditLog) -> ClaimWorkflowHistoryRead:
    new_values = item.new_values if isinstance(item.new_values, dict) else {}
    old_values = item.old_values if isinstance(item.old_values, dict) else {}
    comment = new_values.get("comment")
    decision = new_values.get("decision")
    old_status = old_values.get("claim_status")
    new_status = new_values.get("claim_status")
    return ClaimWorkflowHistoryRead(
        id=item.id,
        action=item.action,
        decision=(
            decision
            if isinstance(decision, str)
            and decision in {"APPROVED", "REJECTED", "REQUEST_CLARIFICATION"}
            else None
        ),
        actor_name=item.actor.full_name if item.actor is not None else None,
        comment=comment if isinstance(comment, str) else None,
        old_status=old_status if isinstance(old_status, str) else None,
        new_status=new_status if isinstance(new_status, str) else None,
        created_at=item.created_at,
    )


def _database_failure(db: Session, exc: SQLAlchemyError) -> NoReturn:
    db.rollback()
    logger.error("Claim workflow operation failed (%s).", type(exc).__name__)
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="The claim workflow is temporarily unavailable.",
    ) from None
