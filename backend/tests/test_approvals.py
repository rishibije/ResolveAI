from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token
from app.db.session import get_db
from app.main import create_app
from app.models.approval import Approval, ApprovalStage, ApprovalStatus
from app.models.approval_history import ApprovalHistory
from app.models.audit_log import AuditLog
from app.models.department import Department
from app.models.expense import Expense
from app.models.expense_claim import ClaimStatus, ExpenseClaim
from app.models.exception import Exception as ExceptionModel
from app.models.policy import Policy
from app.models.policy_version import PolicyVersion, PolicyVersionStatus
from app.models.receipt import Receipt
from app.models.user import User, UserRole
from app.models.verification_run import VerificationRun, VerificationStatus
from app.repositories import approval as approval_repository


@contextmanager
def _client(session: Session, manager: User) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: session
    token = create_access_token(manager.id, get_settings())
    try:
        with TestClient(
            app,
            raise_server_exceptions=False,
            headers={"Authorization": f"Bearer {token}"},
        ) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


def _create_review_data(
    session: Session,
    *,
    claim_owner_is_manager: bool = False,
) -> dict[str, object]:
    suffix = uuid.uuid4().hex[:10]
    department = Department(name=f"Review {suffix}", code=f"R{suffix[:8]}")
    session.add(department)
    session.flush()

    manager = User(
        employee_code=f"MGR-{suffix}",
        full_name="Morgan Manager",
        email=f"manager-{suffix}@example.test",
        department_id=department.id,
        role=UserRole.MANAGER.value,
    )
    session.add(manager)
    session.flush()
    employee = User(
        employee_code=f"EMP-{suffix}",
        full_name="Avery Employee",
        email=f"employee-{suffix}@example.test",
        department_id=department.id,
        manager_id=manager.id,
        role=UserRole.EMPLOYEE.value,
    )
    session.add(employee)
    session.flush()

    claim = ExpenseClaim(
        claim_number=f"CLM-{suffix}",
        employee_id=manager.id if claim_owner_is_manager else employee.id,
        funding_type="PERSONAL",
        status=ClaimStatus.PENDING_APPROVAL.value,
        currency="USD",
        submitted_at=datetime.now(timezone.utc),
    )
    policy = Policy(policy_name=f"Fictional review policy {suffix}", is_active=False)
    session.add_all([claim, policy])
    session.flush()

    version = PolicyVersion(
        policy_id=policy.id,
        version_number=1,
        document_path="internal/demo/fictional-policy-v1.md",
        effective_from=date(2026, 1, 1),
        status=PolicyVersionStatus.DRAFT.value,
    )
    session.add(version)
    session.flush()

    expense = Expense(
        claim_id=claim.id,
        category="MEAL",
        vendor_name="Demo Cafe",
        amount=Decimal("42.00"),
        currency="USD",
        transaction_date=date(2026, 3, 10),
        tax_amount=Decimal("2.00"),
    )
    session.add(expense)
    session.flush()
    receipt = Receipt(
        expense_id=expense.id,
        file_name="meal-receipt.pdf",
        file_path="private/storage/opaque-key",
        mime_type="application/pdf",
        file_hash="a" * 64,
    )
    run = VerificationRun(
        claim_id=claim.id,
        policy_version_id=version.id,
        run_number=1,
        overall_status=VerificationStatus.NEEDS_REVIEW.value,
        results_json={
            "is_demo_policy": True,
            "policy_name": "ResolveAI fictional demo expense policy",
            "policy_version": "1.0-demo",
            "source_document": "internal/demo/fictional-policy-v1.md",
            "overall_outcome": "NEEDS_REVIEW",
            "demonstration_notice": "Fictional unapproved demonstration policy.",
            "rule_results": [
                {
                    "expense_id": str(expense.id),
                    "rule_id": "MEAL-001",
                    "outcome": "NEEDS_REVIEW",
                    "explanation": "Review the receipt details.",
                    "rule_severity": "MEDIUM",
                    "source_document": "internal/demo/fictional-policy-v1.md",
                    "policy_version": "1.0-demo",
                    "section_id": "MEALS",
                    "page": 2,
                }
            ],
        },
    )
    session.add_all([receipt, run])
    session.flush()
    exception = ExceptionModel(
        verification_run_id=run.id,
        expense_id=expense.id,
        exception_type="MEAL-001",
        severity="MEDIUM",
        description="Review the meal receipt.",
    )
    approval = Approval(
        claim_id=claim.id,
        verification_run_id=run.id,
        approver_id=manager.id,
        approval_stage=ApprovalStage.MANAGER.value,
        status=ApprovalStatus.PENDING.value,
    )
    session.add_all([exception, approval])
    session.flush()
    return {
        "employee": employee,
        "manager": manager,
        "claim": claim,
        "expense": expense,
        "receipt": receipt,
        "run": run,
        "exception": exception,
        "approval": approval,
    }


def test_manager_lists_only_assigned_pending_claims(pg_session: Session) -> None:
    data = _create_review_data(pg_session)
    manager = data["manager"]
    assert isinstance(manager, User)

    with _client(pg_session, manager) as client:
        response = client.get("/api/v1/approvals/pending")

    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 1
    assert payload[0]["claim_id"] == str(data["claim"].id)
    assert payload[0]["verification"]["is_demo_policy"] is True
    assert payload[0]["verification"]["overall_outcome"] == "NEEDS_REVIEW"


def test_manager_review_includes_receipts_verification_and_exceptions(
    pg_session: Session,
) -> None:
    data = _create_review_data(pg_session)
    manager = data["manager"]
    assert isinstance(manager, User)

    with _client(pg_session, manager) as client:
        response = client.get(
            f"/api/v1/approvals/{data['claim'].id}"
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["claim_id"] == str(data["claim"].id)
    assert payload["expenses"][0]["receipts"][0]["file_name"] == "meal-receipt.pdf"
    assert "file_path" not in response.text
    verification = payload["verification_runs"][0]
    assert verification["overall_status"] == "NEEDS_REVIEW"
    assert verification["rule_results"][0]["rule_id"] == "MEAL-001"
    assert verification["source_document"] == "fictional-policy-v1.md"
    assert verification["exceptions"][0]["rule_id"] == "MEAL-001"


def test_employee_role_cannot_use_manager_endpoints(pg_session: Session) -> None:
    data = _create_review_data(pg_session)
    employee = data["employee"]
    assert isinstance(employee, User)

    with _client(pg_session, employee) as client:
        response = client.get("/api/v1/approvals/pending")

    assert response.status_code == 403


def test_unassigned_manager_cannot_read_claim(pg_session: Session) -> None:
    data = _create_review_data(pg_session)
    session_manager = data["manager"]
    assert isinstance(session_manager, User)
    other_manager = User(
        employee_code=f"MGR-OTHER-{uuid.uuid4().hex[:8]}",
        full_name="Other Manager",
        email=f"other-{uuid.uuid4().hex[:8]}@example.test",
        department_id=session_manager.department_id,
        role=UserRole.MANAGER.value,
    )
    pg_session.add(other_manager)
    pg_session.flush()

    with _client(pg_session, other_manager) as client:
        response = client.get(
            f"/api/v1/approvals/{data['claim'].id}"
        )
        decision = client.post(
            f"/api/v1/approvals/{data['claim'].id}/decision",
            json={"decision": "APPROVED", "comment": "Not assigned."},
        )

    assert response.status_code == 404
    assert decision.status_code == 404


def test_manager_cannot_decide_own_claim(pg_session: Session) -> None:
    data = _create_review_data(pg_session, claim_owner_is_manager=True)
    manager = data["manager"]
    assert isinstance(manager, User)

    with _client(pg_session, manager) as client:
        response = client.post(
            f"/api/v1/approvals/{data['claim'].id}/decision",
            json={"decision": "APPROVED", "comment": "Reviewed."},
        )

    assert response.status_code == 403


def test_manager_decision_rejects_verification_from_another_claim(
    pg_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = _create_review_data(pg_session)
    other_data = _create_review_data(pg_session)
    manager = data["manager"]
    approval = data["approval"]
    other_run = other_data["run"]
    assert isinstance(manager, User)
    assert isinstance(approval, Approval)
    assert isinstance(other_run, VerificationRun)

    def return_cross_claim_approval(
        db: Session,
        claim_id: uuid.UUID,
        manager_id: uuid.UUID,
    ) -> Approval:
        approval.verification_run = other_run
        return approval

    monkeypatch.setattr(
        approval_repository,
        "get_latest_manager_approval_for_update",
        return_cross_claim_approval,
    )
    with _client(pg_session, manager) as client:
        response = client.post(
            f"/api/v1/approvals/{data['claim'].id}/decision",
            json={"decision": "APPROVED", "comment": "Reviewing evidence."},
        )

    assert response.status_code == 409
    assert approval.status == ApprovalStatus.PENDING.value
    with pg_session.no_autoflush:
        assert pg_session.scalar(
            select(func.count()).select_from(ApprovalHistory).where(
                ApprovalHistory.approval_id == approval.id
            )
        ) == 0


def test_approval_is_stage_only_and_persists_history_and_audit(
    pg_session: Session,
) -> None:
    data = _create_review_data(pg_session)
    manager = data["manager"]
    employee = data["employee"]
    approval = data["approval"]
    claim = data["claim"]
    assert isinstance(manager, User)
    assert isinstance(employee, User)
    assert isinstance(approval, Approval)
    assert isinstance(claim, ExpenseClaim)

    with _client(pg_session, manager) as client:
        response = client.post(
            f"/api/v1/approvals/{claim.id}/decision",
            json={"decision": "APPROVED", "comment": "Manager review complete."},
        )
        review_after_decision = client.get(f"/api/v1/approvals/{claim.id}")

    with _client(pg_session, employee) as client:
        employee_detail = client.get(f"/api/v1/expense-claims/{claim.id}")

    assert response.status_code == 200
    assert response.json()["approval_stage"] == "MANAGER"
    assert response.json()["decision"] == "APPROVED"
    assert response.json()["claim_status"] == "PENDING_APPROVAL"
    assert response.json()["claim_decision_final"] is False
    assert review_after_decision.status_code == 200
    assert len(review_after_decision.json()["approval_tasks"][0]["history"]) == 1
    assert employee_detail.status_code == 200
    employee_decision = next(
        item
        for item in employee_detail.json()["workflow_history"]
        if item["action"] == "APPROVAL_DECIDED"
    )
    assert employee_decision["decision"] == "APPROVED"
    assert employee_decision["comment"] == "Manager review complete."
    assert employee_decision["old_status"] == ClaimStatus.PENDING_APPROVAL.value
    assert employee_decision["new_status"] == ClaimStatus.PENDING_APPROVAL.value
    pg_session.refresh(approval)
    pg_session.refresh(claim)
    assert approval.status == ApprovalStatus.APPROVED.value
    assert claim.status == ClaimStatus.PENDING_APPROVAL.value
    assert pg_session.scalar(
        select(func.count()).select_from(ApprovalHistory).where(
            ApprovalHistory.approval_id == approval.id
        )
    ) == 1
    audit = pg_session.scalar(
        select(AuditLog).where(
            AuditLog.entity_id == claim.id,
            AuditLog.action == "APPROVAL_DECIDED",
        )
    )
    assert audit is not None
    assert audit.actor_id == manager.id
    assert audit.new_values["claim_status"] == ClaimStatus.PENDING_APPROVAL.value


def test_rejection_requires_comment_and_is_final_claim_decision(
    pg_session: Session,
) -> None:
    data = _create_review_data(pg_session)
    manager = data["manager"]
    employee = data["employee"]
    claim = data["claim"]
    assert isinstance(manager, User)
    assert isinstance(employee, User)
    assert isinstance(claim, ExpenseClaim)

    with _client(pg_session, manager) as client:
        missing_comment = client.post(
            f"/api/v1/approvals/{claim.id}/decision",
            json={"decision": "REJECTED"},
        )
        blank_comment = client.post(
            f"/api/v1/approvals/{claim.id}/decision",
            json={"decision": "REJECTED", "comment": "   "},
        )
        missing_clarification_comment = client.post(
            f"/api/v1/approvals/{claim.id}/decision",
            json={"decision": "REQUEST_CLARIFICATION"},
        )
        blank_clarification_comment = client.post(
            f"/api/v1/approvals/{claim.id}/decision",
            json={"decision": "REQUEST_CLARIFICATION", "comment": "   "},
        )
        rejection = client.post(
            f"/api/v1/approvals/{claim.id}/decision",
            json={"decision": "REJECTED", "comment": "Receipt is not legible."},
        )
    with _client(pg_session, employee) as client:
        employee_detail = client.get(f"/api/v1/expense-claims/{claim.id}")

    assert missing_comment.status_code == 422
    assert blank_comment.status_code == 422
    assert missing_clarification_comment.status_code == 422
    assert blank_clarification_comment.status_code == 422
    assert rejection.status_code == 200
    assert rejection.json()["claim_status"] == "REJECTED"
    assert rejection.json()["claim_decision_final"] is True
    assert employee_detail.status_code == 200
    rejection_history = next(
        item
        for item in employee_detail.json()["workflow_history"]
        if item["action"] == "APPROVAL_DECIDED"
    )
    assert rejection_history["decision"] == "REJECTED"
    assert rejection_history["new_status"] == ClaimStatus.REJECTED.value
    pg_session.refresh(claim)
    assert claim.status == ClaimStatus.REJECTED.value


def test_duplicate_decision_is_rejected_without_overwriting_history(
    pg_session: Session,
) -> None:
    data = _create_review_data(pg_session)
    manager = data["manager"]
    claim = data["claim"]
    approval = data["approval"]
    assert isinstance(manager, User)
    assert isinstance(claim, ExpenseClaim)
    assert isinstance(approval, Approval)

    with _client(pg_session, manager) as client:
        first = client.post(
            f"/api/v1/approvals/{claim.id}/decision",
            json={"decision": "APPROVED", "comment": "First decision."},
        )
        second = client.post(
            f"/api/v1/approvals/{claim.id}/decision",
            json={"decision": "REJECTED", "comment": "Conflicting decision."},
        )

    assert first.status_code == 200
    assert second.status_code == 409
    pg_session.refresh(approval)
    assert approval.status == ApprovalStatus.APPROVED.value
    assert pg_session.scalar(
        select(func.count()).select_from(ApprovalHistory).where(
            ApprovalHistory.approval_id == approval.id
        )
    ) == 1


def test_invalid_claim_id_returns_not_found(pg_session: Session) -> None:
    data = _create_review_data(pg_session)
    manager = data["manager"]
    assert isinstance(manager, User)

    with _client(pg_session, manager) as client:
        response = client.get(f"/api/v1/approvals/{uuid.uuid4()}")

    assert response.status_code == 404


def test_permission_failure_fails_closed_without_database_details(
    pg_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = _create_review_data(pg_session)
    manager = data["manager"]
    assert isinstance(manager, User)

    def deny_query(*args: object, **kwargs: object) -> list[Approval]:
        raise SQLAlchemyError("permission denied for table approvals")

    monkeypatch.setattr(
        approval_repository,
        "list_pending_manager_approvals",
        deny_query,
    )
    with _client(pg_session, manager) as client:
        response = client.get("/api/v1/approvals/pending")

    assert response.status_code == 503
    assert "permission denied" not in response.text


def test_failed_persistence_rolls_back_decision_history_and_audit(
    pg_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = _create_review_data(pg_session)
    manager = data["manager"]
    approval = data["approval"]
    claim = data["claim"]
    assert isinstance(manager, User)
    assert isinstance(approval, Approval)
    assert isinstance(claim, ExpenseClaim)
    approval_id = approval.id
    claim_id = claim.id
    manager_id = manager.id
    pg_session.commit()

    original_flush = Session.flush

    def fail_audit_flush(
        self: Session,
        objects: object = None,
    ) -> None:
        if any(isinstance(item, AuditLog) for item in self.new):
            raise SQLAlchemyError("forced audit persistence failure")
        original_flush(self, objects)

    monkeypatch.setattr(Session, "flush", fail_audit_flush)
    with _client(pg_session, manager) as client:
        response = client.post(
            f"/api/v1/approvals/{claim_id}/decision",
            json={"decision": "APPROVED", "comment": "Reviewed."},
        )

    assert response.status_code == 503
    monkeypatch.setattr(Session, "flush", original_flush)
    pg_session.expire_all()
    assert pg_session.get(Approval, approval_id).status == ApprovalStatus.PENDING.value
    assert pg_session.scalar(
        select(func.count()).select_from(ApprovalHistory).where(
            ApprovalHistory.approval_id == approval_id
        )
    ) == 0
    assert pg_session.scalar(
        select(func.count()).select_from(AuditLog).where(
            AuditLog.entity_id == claim_id,
            AuditLog.actor_id == manager_id,
            AuditLog.action == "APPROVAL_DECIDED",
        )
    ) == 0


def test_clarification_response_edit_resubmission_and_manager_review(
    pg_session: Session,
) -> None:
    data = _create_review_data(pg_session)
    manager = data["manager"]
    employee = data["employee"]
    claim = data["claim"]
    approval = data["approval"]
    expense = data["expense"]
    run = data["run"]
    assert isinstance(manager, User)
    assert isinstance(employee, User)
    assert isinstance(claim, ExpenseClaim)
    assert isinstance(approval, Approval)
    assert isinstance(expense, Expense)
    assert isinstance(run, VerificationRun)

    with _client(pg_session, manager) as client:
        requested = client.post(
            f"/api/v1/approvals/{claim.id}/decision",
            json={
                "decision": "REQUEST_CLARIFICATION",
                "comment": "Please explain the business purpose.",
            },
        )
    assert requested.status_code == 200
    assert requested.json()["claim_status"] == ClaimStatus.NEEDS_CLARIFICATION.value
    assert requested.json()["decision"] == "REQUEST_CLARIFICATION"

    with _client(pg_session, employee) as client:
        employee_detail = client.get(f"/api/v1/expense-claims/{claim.id}")
        no_response = client.post(
            f"/api/v1/expense-claims/{claim.id}/resubmit",
        )
        response = client.post(
            f"/api/v1/expense-claims/{claim.id}/clarification-response",
            json={"comment": "This was a client project meeting."},
        )
        duplicate_response = client.post(
            f"/api/v1/expense-claims/{claim.id}/clarification-response",
            json={"comment": "Duplicate response."},
        )
        edit = client.patch(
            f"/api/v1/expense-claims/{claim.id}/expenses/{expense.id}",
            json={"description": "Client project planning meeting"},
        )
        premature_resubmit = client.post(
            f"/api/v1/expense-claims/{claim.id}/resubmit",
        )

    assert employee_detail.status_code == 200
    history = employee_detail.json()["workflow_history"]
    assert any(
        entry["action"] == "CLARIFICATION_REQUESTED"
        and entry["decision"] == "REQUEST_CLARIFICATION"
        and entry["comment"] == "Please explain the business purpose."
        for entry in history
    )
    assert no_response.status_code == 409
    assert response.status_code == 201
    assert duplicate_response.status_code == 409
    assert edit.status_code == 200
    assert premature_resubmit.status_code == 409

    pg_session.add(
        AuditLog(
            actor_id=employee.id,
            entity_type="expense_claim",
            entity_id=claim.id,
            action="RECEIPT_ADDED",
            new_values={
                "receipt_id": str(uuid.uuid4()),
                "expense_id": str(expense.id),
                "verification_run_number_at_edit": 2,
            },
        )
    )
    pg_session.add(
        VerificationRun(
            claim_id=claim.id,
            policy_version_id=run.policy_version_id,
            run_number=2,
            overall_status=VerificationStatus.NEEDS_REVIEW.value,
            results_json={
                **run.results_json,
                "rule_results": [
                    {
                        "expense_id": str(expense.id),
                        "rule_id": "MEAL-001",
                        "outcome": "NEEDS_REVIEW",
                        "explanation": "Review updated supporting information.",
                        "rule_severity": "MEDIUM",
                        "source_document": "internal/demo/fictional-policy-v1.md",
                        "policy_version": "1.0-demo",
                        "section_id": "MEALS",
                        "page": 2,
                    }
                ],
            },
        )
    )
    pg_session.flush()

    with _client(pg_session, employee) as client:
        stale_receipt_resubmit = client.post(
            f"/api/v1/expense-claims/{claim.id}/resubmit"
        )
    assert stale_receipt_resubmit.status_code == 409

    pg_session.add(
        VerificationRun(
            claim_id=claim.id,
            policy_version_id=run.policy_version_id,
            run_number=3,
            overall_status=VerificationStatus.NEEDS_REVIEW.value,
            results_json=run.results_json,
        )
    )
    pg_session.flush()

    with _client(pg_session, employee) as client:
        resubmitted = client.post(f"/api/v1/expense-claims/{claim.id}/resubmit")
    assert resubmitted.status_code == 200, resubmitted.text
    assert resubmitted.json()["status"] == ClaimStatus.PENDING_APPROVAL.value
    assert datetime.fromisoformat(
        resubmitted.json()["submitted_at"].replace("Z", "+00:00")
    ) == claim.submitted_at

    with _client(pg_session, manager) as client:
        pending = client.get("/api/v1/approvals/pending")
        review = client.get(f"/api/v1/approvals/{claim.id}")
        final_decision = client.post(
            f"/api/v1/approvals/{claim.id}/decision",
            json={"decision": "APPROVED", "comment": "Reviewed after clarification."},
        )
    assert pending.status_code == 200
    assert len(pending.json()) == 1
    assert review.status_code == 200
    assert len(review.json()["approval_tasks"]) == 2
    assert any(
        item["action"] == "CLARIFICATION_RESPONDED"
        and item["comment"] == "This was a client project meeting."
        for item in review.json()["audit_history"]
    )
    assert final_decision.status_code == 200
    transitions = list(
        pg_session.scalars(
            select(ApprovalHistory)
            .join(Approval, Approval.id == ApprovalHistory.approval_id)
            .where(Approval.claim_id == claim.id)
            .order_by(ApprovalHistory.created_at, ApprovalHistory.id)
        )
    )
    assert len(transitions) == 2
    assert {item.new_status for item in transitions} == {
        ApprovalStatus.RETURNED_FOR_CLARIFICATION.value,
        ApprovalStatus.APPROVED.value,
    }
    assert approval.status == ApprovalStatus.RETURNED_FOR_CLARIFICATION.value
