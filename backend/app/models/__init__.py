"""SQLAlchemy ORM models package.

Registered models:
- Group 1 (Foundational): Department, User, Event, EventParticipant
- Group 2 (Expense Management): ExpenseClaim, Expense, Receipt
- Group 3 (Document Extraction): ExtractionResult
- Group 4 (Policy Intelligence): Policy, PolicyVersion, PolicyRule
- Group 5 (Verification): VerificationRun, Exception
- Group 6 (Approval): Approval, ApprovalHistory
- Group 7 (Financial Settlement): EmployeeAdvance, AdvanceTransaction, Reimbursement
- Group 8 (Audit): AuditLog
- Authentication: UserIdentity mapping and nullable local password hash.

The 19 core tables and the separate UserIdentity model are registered.
"""

from app.models.advance_transaction import AdvanceTransaction, AdvanceTransactionType
from app.models.approval import Approval, ApprovalStage, ApprovalStatus
from app.models.approval_history import ApprovalHistory
from app.models.audit_log import AuditLog
from app.models.department import Department
from app.models.employee_advance import EmployeeAdvance, EmployeeAdvanceStatus
from app.models.event import Event, EventStatus
from app.models.event_participant import EventParticipant, ParticipantRole
from app.models.exception import Exception, ExceptionSeverity, ExceptionStatus
from app.models.expense import Expense, ExpenseApprovalStatus
from app.models.expense_claim import ClaimStatus, ExpenseClaim, FundingType
from app.models.extraction_result import ExtractionResult, ExtractionValidationStatus
from app.models.policy import Policy
from app.models.policy_rule import PolicyRule, PolicyRuleSeverity
from app.models.policy_version import PolicyVersion, PolicyVersionStatus
from app.models.receipt import Receipt, ReceiptOcrStatus
from app.models.reimbursement import Reimbursement, ReimbursementStatus, ReimbursementType
from app.models.user import User, UserRole
from app.models.user_identity import UserIdentity
from app.models.verification_run import VerificationRun, VerificationStatus

__all__ = [
    "AdvanceTransaction",
    "AdvanceTransactionType",
    "Approval",
    "ApprovalHistory",
    "ApprovalStage",
    "ApprovalStatus",
    "AuditLog",
    "ClaimStatus",
    "Department",
    "Event",
    "EventParticipant",
    "EventStatus",
    "EmployeeAdvance",
    "EmployeeAdvanceStatus",
    "Exception",
    "ExceptionSeverity",
    "ExceptionStatus",
    "Expense",
    "ExpenseApprovalStatus",
    "ExpenseClaim",
    "ExtractionResult",
    "ExtractionValidationStatus",
    "FundingType",
    "ParticipantRole",
    "Policy",
    "PolicyRule",
    "PolicyRuleSeverity",
    "PolicyVersion",
    "PolicyVersionStatus",
    "Receipt",
    "ReceiptOcrStatus",
    "Reimbursement",
    "ReimbursementStatus",
    "ReimbursementType",
    "User",
    "UserIdentity",
    "UserRole",
    "VerificationRun",
    "VerificationStatus",
]
