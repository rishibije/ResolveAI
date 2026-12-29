import logging
from pathlib import PurePosixPath
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.expense import Expense
from app.models.exception import Exception as ExceptionModel
from app.models.exception import ExceptionStatus
from app.models.policy_version import PolicyVersion, PolicyVersionStatus
from app.models.user import User
from app.models.verification_run import VerificationRun, VerificationStatus
from app.repositories import verification as verification_repository
from app.schemas.verification import (
    VerificationExceptionResult,
    VerificationResponse,
    VerificationRuleResult,
)
from app.services.compliance_engine import (
    DEMO_NOTICE,
    DEMO_POLICY_DOCUMENT_PATH,
    DEMO_POLICY_NAME,
    DEMO_POLICY_VERSION,
    ExpenseFacts,
    ParsedPolicyRule,
    PolicyConfigurationError,
    RuleEvaluation,
    RuleOutcome,
    aggregate_outcome,
    evaluate_expenses,
    parse_policy_rules,
    validate_demo_policy_version,
)
from app.services.policy_ingestion import PolicyIngestionError

logger = logging.getLogger(__name__)

_UNAVAILABLE_DETAIL = (
    "Demo verification is not configured for the current runtime database."
)
_OUTCOME_TO_STATUS = {
    RuleOutcome.PASS: VerificationStatus.PASSED.value,
    RuleOutcome.FAIL: VerificationStatus.FAILED.value,
    RuleOutcome.NEEDS_REVIEW: VerificationStatus.NEEDS_REVIEW.value,
}


def verify_claim(
    db: Session,
    employee: User,
    claim_id: UUID,
) -> VerificationResponse:
    try:
        claim = verification_repository.get_owned_claim_for_update(
            db,
            claim_id,
            employee.id,
        )
        if claim is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Expense claim not found.",
            )
        if not claim.expenses:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="A claim must contain at least one expense to verify.",
            )

        policy_version = verification_repository.get_demo_policy_version(db)
        if policy_version is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=_UNAVAILABLE_DETAIL,
            )
        rules = _load_supported_rules(policy_version)
        evaluations = evaluate_expenses(
            [_expense_facts(expense) for expense in claim.expenses],
            submitted_at=claim.submitted_at,
            rules=rules,
            source_document=_source_document_name(policy_version.document_path),
            policy_version=DEMO_POLICY_VERSION,
            effective_from=policy_version.effective_from,
            effective_to=policy_version.effective_to,
        )
        outcome = aggregate_outcome(evaluations)
        persisted_status = _OUTCOME_TO_STATUS[outcome]
        result_schemas = [
            _rule_result_schema(result) for result in evaluations
        ]
        results_json = _results_snapshot(
            outcome=outcome,
            policy_version=policy_version,
            result_schemas=result_schemas,
        )

        run = VerificationRun(
            claim_id=claim.id,
            policy_version_id=policy_version.id,
            run_number=verification_repository.next_run_number(db, claim.id),
            overall_status=persisted_status,
            results_json=results_json,
        )
        db.add(run)
        db.flush()

        exception_rows = [
            ExceptionModel(
                verification_run_id=run.id,
                expense_id=result.expense_id,
                exception_type=result.rule_id,
                severity=result.exception_severity,
                description=f"{result.explanation} Citation: {result.citation}.",
                status=ExceptionStatus.OPEN.value,
            )
            for result in evaluations
            if result.outcome != RuleOutcome.PASS
        ]
        db.add_all(exception_rows)
        db.flush()

        audit_log = AuditLog(
            actor_id=employee.id,
            entity_type="expense_claim",
            entity_id=claim.id,
            action="VERIFICATION_COMPLETED",
            old_values=None,
            new_values={
                "verification_run_id": str(run.id),
                "run_number": run.run_number,
                "overall_status": run.overall_status,
                "policy_version": DEMO_POLICY_VERSION,
                "is_demo_policy": True,
                "rule_result_count": len(evaluations),
                "exception_count": len(exception_rows),
            },
        )
        db.add(audit_log)
        db.flush()

        response = VerificationResponse(
            claim_id=claim.id,
            verification_run_id=run.id,
            policy_version_id=policy_version.id,
            run_number=run.run_number,
            overall_outcome=outcome.value,
            persisted_status=persisted_status,
            is_demo_policy=True,
            policy_name=DEMO_POLICY_NAME,
            policy_version=DEMO_POLICY_VERSION,
            source_document=_source_document_name(policy_version.document_path),
            rule_results=result_schemas,
            exceptions=[
                VerificationExceptionResult(
                    id=exception.id,
                    expense_id=exception.expense_id,
                    rule_id=exception.exception_type,
                    severity=exception.severity,
                    status=exception.status,
                    description=exception.description,
                )
                for exception in exception_rows
            ],
            demonstration_notice=DEMO_NOTICE,
        )
        db.commit()
        return response
    except HTTPException:
        raise
    except (PolicyConfigurationError, PolicyIngestionError, SQLAlchemyError) as exc:
        db.rollback()
        logger.error(
            "Demo verification unavailable (%s).",
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_UNAVAILABLE_DETAIL,
        ) from None


def _load_supported_rules(
    policy_version: PolicyVersion,
) -> tuple[ParsedPolicyRule, ...]:
    if (
        policy_version.version_number != 1
        or policy_version.status != PolicyVersionStatus.DRAFT.value
        or policy_version.policy.policy_name != DEMO_POLICY_NAME
        or policy_version.policy.is_active
        or policy_version.document_path.replace("\\", "/")
        != DEMO_POLICY_DOCUMENT_PATH
    ):
        raise PolicyConfigurationError(
            "The policy version is not the expected inactive fictional demo version."
        )
    validate_demo_policy_version(
        version_number=policy_version.version_number,
        document_path=policy_version.document_path,
        effective_from=policy_version.effective_from,
        effective_to=policy_version.effective_to,
    )
    return parse_policy_rules(policy_version.rules)


def _source_document_name(document_path: str) -> str:
    return PurePosixPath(document_path.replace("\\", "/")).name


def _expense_facts(expense: Expense) -> ExpenseFacts:
    return ExpenseFacts(
        expense_id=expense.id,
        category=expense.category,
        amount=expense.amount,
        currency=expense.currency,
        transaction_date=expense.transaction_date,
        tax_amount=expense.tax_amount,
        has_receipt=bool(expense.receipts),
    )


def _rule_result_schema(result: RuleEvaluation) -> VerificationRuleResult:
    return VerificationRuleResult(
        expense_id=result.expense_id,
        rule_id=result.rule_id,
        outcome=result.outcome.value,
        explanation=result.explanation,
        rule_severity=result.rule_severity,
        source_document=result.source_document,
        policy_version=result.policy_version,
        section_id=result.section_id,
        page=result.page,
    )


def _results_snapshot(
    *,
    outcome: RuleOutcome,
    policy_version: PolicyVersion,
    result_schemas: list[VerificationRuleResult],
) -> dict[str, Any]:
    return {
        "is_demo_policy": True,
        "policy_name": DEMO_POLICY_NAME,
        "policy_version": DEMO_POLICY_VERSION,
        "source_document": _source_document_name(policy_version.document_path),
        "overall_outcome": outcome.value,
        "demonstration_notice": DEMO_NOTICE,
        "rule_results": [
            result.model_dump(mode="json") for result in result_schemas
        ],
    }
