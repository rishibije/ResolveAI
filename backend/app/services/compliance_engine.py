"""Narrow deterministic rules for the fictional ResolveAI demo policy."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from functools import lru_cache
from typing import Annotated, Literal, Optional, Union
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from app.models.exception import ExceptionSeverity
from app.models.policy_rule import PolicyRule, PolicyRuleSeverity
from app.services.policy_ingestion import (
    DEFAULT_DEMO_POLICY_PATH,
    PolicyCorpus,
    PolicyIngestionError,
    PolicyDocument,
)

DEMO_POLICY_NAME = "ResolveAI Fictional Demonstration Expense Policy"
DEMO_POLICY_VERSION = "DEMO-1.0"
DEMO_POLICY_VERSION_NUMBER = 1
DEMO_POLICY_DOCUMENT_PATH = "docs/sample_data/resolveai_fictional_expense_policy.md"
DEMO_NOTICE = (
    "Demonstration only: results use fictional, unapproved policy data and "
    "are not an approval, rejection, or reimbursement decision. Meal and hotel "
    "amounts are evaluated as one person/meal or one room/night per expense line; "
    "the current schema does not record those unit counts. Receipt checks confirm "
    "attachment presence only, not itemization or authenticity."
)

_RULE_SECTIONS = {
    "MEAL-001": "MEAL-001",
    "HOTEL-001": "HOTEL-001",
    "TRANSIT-001": "TRANSIT-001",
    "RECEIPT-001": "RECEIPT-001",
    "DEADLINE-001": "DEADLINE-001",
    "PROHIBITED-001": "PROHIBITED-001",
}
_RULE_KINDS = {
    "MEAL-001": "AMOUNT_CAP",
    "HOTEL-001": "AMOUNT_CAP",
    "TRANSIT-001": "TRANSPORT_MODE",
    "RECEIPT-001": "RECEIPT_ATTACHMENT",
    "DEADLINE-001": "SUBMISSION_DEADLINE",
    "PROHIBITED-001": "CATEGORY_PROHIBITION",
}
_RULE_CATEGORIES = {
    "MEAL-001": "MEALS",
    "HOTEL-001": "ACCOMMODATION",
    "TRANSIT-001": None,
    "RECEIPT-001": None,
    "DEADLINE-001": None,
    "PROHIBITED-001": None,
}
_RULE_SEVERITIES = {
    "MEAL-001": PolicyRuleSeverity.ERROR.value,
    "HOTEL-001": PolicyRuleSeverity.ERROR.value,
    "TRANSIT-001": PolicyRuleSeverity.ERROR.value,
    "RECEIPT-001": PolicyRuleSeverity.WARNING.value,
    "DEADLINE-001": PolicyRuleSeverity.ERROR.value,
    "PROHIBITED-001": PolicyRuleSeverity.ERROR.value,
}
_EXCEPTION_SEVERITIES = {
    PolicyRuleSeverity.INFO.value: ExceptionSeverity.LOW.value,
    PolicyRuleSeverity.WARNING.value: ExceptionSeverity.MEDIUM.value,
    PolicyRuleSeverity.ERROR.value: ExceptionSeverity.HIGH.value,
    PolicyRuleSeverity.CRITICAL.value: ExceptionSeverity.CRITICAL.value,
}
_MEAL_CATEGORIES = frozenset({"MEAL", "MEALS"})
_HOTEL_CATEGORIES = frozenset(
    {
        "HOTEL",
        "ACCOMMODATION",
        "PREMIUM_ROOM_UPGRADE",
        "PREMIUM_HOTEL_UPGRADE",
    }
)


class RuleOutcome(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class _RuleCondition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str


class AmountCapCondition(_RuleCondition):
    kind: Literal["AMOUNT_CAP"]
    limit: Decimal = Field(gt=0, decimal_places=2)
    currency: Literal["USD"]
    basis: Literal["GROSS", "NET_OF_TAX"]
    unit: Literal["ONE_PERSON_MEAL", "ONE_ROOM_NIGHT"]


class TransportModeCondition(_RuleCondition):
    kind: Literal["TRANSPORT_MODE"]
    eligible_categories: list[str]
    prohibited_categories: list[str]
    review_categories: list[str]


class ReceiptAttachmentCondition(_RuleCondition):
    kind: Literal["RECEIPT_ATTACHMENT"]
    required: bool


class SubmissionDeadlineCondition(_RuleCondition):
    kind: Literal["SUBMISSION_DEADLINE"]
    max_calendar_days: int = Field(gt=0)


class CategoryProhibitionCondition(_RuleCondition):
    kind: Literal["CATEGORY_PROHIBITION"]
    prohibited_categories: list[str]
    recognized_categories: list[str]


RuleCondition = Annotated[
    Union[
        AmountCapCondition,
        TransportModeCondition,
        ReceiptAttachmentCondition,
        SubmissionDeadlineCondition,
        CategoryProhibitionCondition,
    ],
    Field(discriminator="kind"),
]
_RULE_CONDITION_ADAPTER = TypeAdapter(RuleCondition)


class PolicyConfigurationError(ValueError):
    """The stored demo policy version/rules do not match the supported contract."""


@dataclass(frozen=True)
class ExpenseFacts:
    """Only fields needed by the supported deterministic checks."""

    expense_id: UUID
    category: Optional[str]
    amount: Optional[Decimal]
    currency: Optional[str]
    transaction_date: Optional[date]
    tax_amount: Optional[Decimal]
    has_receipt: bool


@dataclass(frozen=True)
class ParsedPolicyRule:
    rule: PolicyRule
    condition: RuleCondition
    section_id: str
    page: int


@dataclass(frozen=True)
class RuleEvaluation:
    expense_id: UUID
    rule_id: str
    outcome: RuleOutcome
    explanation: str
    rule_severity: str
    exception_severity: str
    source_document: str
    policy_version: str
    section_id: Optional[str]
    page: Optional[int]

    @property
    def citation(self) -> str:
        if self.section_id is None or self.page is None:
            return (
                f"{self.source_document}, version {self.policy_version}; "
                "section reference not applicable"
            )
        return (
            f"{self.source_document}, version {self.policy_version}, "
            f"section {self.section_id}, page {self.page}"
        )


@lru_cache(maxsize=1)
def _demo_policy_document() -> PolicyDocument:
    try:
        corpus = PolicyCorpus()
        document = corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH).document
    except (OSError, PolicyIngestionError) as exc:
        raise PolicyConfigurationError(
            "The fictional demo policy document could not be loaded."
        ) from exc
    if not document.is_demo or document.version != DEMO_POLICY_VERSION:
        raise PolicyConfigurationError(
            "The local policy document is not the expected fictional version."
        )
    return document


def validate_demo_policy_version(
    *,
    version_number: int,
    document_path: str,
    effective_from: date,
    effective_to: Optional[date],
) -> None:
    document = _demo_policy_document()
    if (
        version_number != DEMO_POLICY_VERSION_NUMBER
        or document_path.replace("\\", "/") != DEMO_POLICY_DOCUMENT_PATH
        or effective_from != document.effective_from
        or effective_to is not None
    ):
        raise PolicyConfigurationError(
            "The database version metadata differs from the fictional source document."
        )


def parse_policy_rules(rules: Sequence[PolicyRule]) -> tuple[ParsedPolicyRule, ...]:
    """Validate the six supported condition_json shapes and exact demo values."""
    by_code = {rule.rule_code: rule for rule in rules}
    if len(by_code) != len(rules) or set(by_code) != set(_RULE_SECTIONS):
        raise PolicyConfigurationError(
            "The demo policy must contain each supported rule exactly once."
        )

    pages = {
        chunk.section_id: chunk.page for chunk in _demo_policy_document().chunks
    }
    parsed: list[ParsedPolicyRule] = []
    for rule_code in _RULE_SECTIONS:
        rule = by_code[rule_code]
        if rule.category != _RULE_CATEGORIES[rule_code]:
            raise PolicyConfigurationError(
                f"Demo rule {rule_code} has an unsupported category."
            )
        if rule.severity != _RULE_SEVERITIES[rule_code]:
            raise PolicyConfigurationError(
                f"Demo rule {rule_code} has an unsupported severity."
            )
        try:
            condition = _RULE_CONDITION_ADAPTER.validate_python(rule.condition_json)
        except ValidationError as exc:
            raise PolicyConfigurationError(
                f"Demo rule {rule_code} has an invalid condition_json."
            ) from exc
        if condition.kind != _RULE_KINDS[rule_code]:
            raise PolicyConfigurationError(
                f"Demo rule {rule_code} has an unsupported condition kind."
            )
        _validate_demo_condition(rule_code, condition)
        section_id = _RULE_SECTIONS[rule_code]
        if section_id not in pages:
            raise PolicyConfigurationError(
                f"Demo rule {rule_code} has no matching source section."
            )
        parsed.append(
            ParsedPolicyRule(
                rule=rule,
                condition=condition,
                section_id=section_id,
                page=pages[section_id],
            )
        )
    return tuple(parsed)


def _validate_demo_condition(rule_code: str, condition: RuleCondition) -> None:
    if rule_code == "MEAL-001":
        if condition != AmountCapCondition(
            kind="AMOUNT_CAP",
            limit=Decimal("50.00"),
            currency="USD",
            basis="GROSS",
            unit="ONE_PERSON_MEAL",
        ):
            raise PolicyConfigurationError("MEAL-001 differs from the demo policy.")
    elif rule_code == "HOTEL-001":
        if condition != AmountCapCondition(
            kind="AMOUNT_CAP",
            limit=Decimal("250.00"),
            currency="USD",
            basis="NET_OF_TAX",
            unit="ONE_ROOM_NIGHT",
        ):
            raise PolicyConfigurationError("HOTEL-001 differs from the demo policy.")
    elif rule_code == "TRANSIT-001":
        expected = TransportModeCondition(
            kind="TRANSPORT_MODE",
            eligible_categories=[
                "PUBLIC_TRANSIT",
                "STANDARD_TAXI",
                "STANDARD_RIDESHARE",
            ],
            prohibited_categories=["PREMIUM_VEHICLE", "COMMUTING"],
            review_categories=[
                "LOCAL_TRANSPORTATION",
                "TRANSPORTATION",
                "TAXI",
                "RIDESHARE",
                "TRAVEL",
            ],
        )
        if condition != expected:
            raise PolicyConfigurationError("TRANSIT-001 differs from the demo policy.")
    elif rule_code == "RECEIPT-001":
        if condition != ReceiptAttachmentCondition(
            kind="RECEIPT_ATTACHMENT",
            required=True,
        ):
            raise PolicyConfigurationError("RECEIPT-001 differs from the demo policy.")
    elif rule_code == "DEADLINE-001":
        if condition != SubmissionDeadlineCondition(
            kind="SUBMISSION_DEADLINE",
            max_calendar_days=30,
        ):
            raise PolicyConfigurationError("DEADLINE-001 differs from the demo policy.")
    elif rule_code == "PROHIBITED-001":
        expected = CategoryProhibitionCondition(
            kind="CATEGORY_PROHIBITION",
            prohibited_categories=[
                "PERSONAL_PURCHASE",
                "PERSONAL_PURCHASES",
                "COMMUTING",
                "ORDINARY_COMMUTING",
                "ALCOHOL",
                "TRAFFIC_FINE",
                "LEGAL_FINE",
                "GIFT",
                "GIFTS",
                "PERSONAL_ENTERTAINMENT",
            ],
            recognized_categories=[
                "MEAL",
                "MEALS",
                "HOTEL",
                "ACCOMMODATION",
                "PREMIUM_ROOM_UPGRADE",
                "PREMIUM_HOTEL_UPGRADE",
                "PUBLIC_TRANSIT",
                "STANDARD_TAXI",
                "STANDARD_RIDESHARE",
                "PREMIUM_VEHICLE",
                "COMMUTING",
                "ORDINARY_COMMUTING",
                "LOCAL_TRANSPORTATION",
                "TRANSPORTATION",
                "TAXI",
                "RIDESHARE",
                "TRAVEL",
                "PERSONAL_PURCHASE",
                "PERSONAL_PURCHASES",
                "ALCOHOL",
                "TRAFFIC_FINE",
                "LEGAL_FINE",
                "GIFT",
                "GIFTS",
                "PERSONAL_ENTERTAINMENT",
            ],
        )
        if condition != expected:
            raise PolicyConfigurationError(
                "PROHIBITED-001 differs from the demo policy."
            )


def evaluate_expenses(
    expenses: Sequence[ExpenseFacts],
    *,
    submitted_at: Optional[datetime],
    rules: Sequence[ParsedPolicyRule],
    source_document: str,
    policy_version: str,
    effective_from: date,
    effective_to: Optional[date],
) -> tuple[RuleEvaluation, ...]:
    """Evaluate only supported rule kinds; unsupported facts need human review."""
    evaluations: list[RuleEvaluation] = []
    for expense in expenses:
        if expense.transaction_date is not None and (
            expense.transaction_date < effective_from
            or (
                effective_to is not None
                and expense.transaction_date > effective_to
            )
        ):
            evaluations.append(
                RuleEvaluation(
                    expense_id=expense.expense_id,
                    rule_id="DEMO-POLICY-SCOPE",
                    outcome=RuleOutcome.NEEDS_REVIEW,
                    explanation=(
                        "The transaction date is outside the effective date window "
                        "of the stored demo policy version."
                    ),
                    rule_severity=PolicyRuleSeverity.WARNING.value,
                    exception_severity=ExceptionSeverity.MEDIUM.value,
                    source_document=source_document,
                    policy_version=policy_version,
                    section_id=None,
                    page=None,
                )
            )
            continue
        category = _normalize_category(expense.category)
        for parsed in rules:
            result = _evaluate_rule(parsed, expense, category, submitted_at)
            if result is None:
                continue
            evaluations.append(
                RuleEvaluation(
                    expense_id=expense.expense_id,
                    rule_id=parsed.rule.rule_code,
                    outcome=result[0],
                    explanation=result[1],
                    rule_severity=parsed.rule.severity,
                    exception_severity=_EXCEPTION_SEVERITIES[parsed.rule.severity],
                    source_document=source_document,
                    policy_version=policy_version,
                    section_id=parsed.section_id,
                    page=parsed.page,
                )
            )
    return tuple(evaluations)


def aggregate_outcome(evaluations: Sequence[RuleEvaluation]) -> RuleOutcome:
    """A known violation remains FAIL; otherwise unresolved facts require review."""
    if not evaluations or any(
        result.outcome == RuleOutcome.FAIL for result in evaluations
    ):
        return RuleOutcome.FAIL if evaluations else RuleOutcome.NEEDS_REVIEW
    if any(result.outcome == RuleOutcome.NEEDS_REVIEW for result in evaluations):
        return RuleOutcome.NEEDS_REVIEW
    return RuleOutcome.PASS


def _evaluate_rule(
    parsed: ParsedPolicyRule,
    expense: ExpenseFacts,
    category: Optional[str],
    submitted_at: Optional[datetime],
) -> Optional[tuple[RuleOutcome, str]]:
    rule_code = parsed.rule.rule_code
    condition = parsed.condition

    if rule_code == "MEAL-001":
        if category not in _MEAL_CATEGORIES:
            return None
        return _evaluate_amount_cap(expense, condition, "meal")

    if rule_code == "HOTEL-001":
        if category not in _HOTEL_CATEGORIES:
            return None
        if category in {"PREMIUM_ROOM_UPGRADE", "PREMIUM_HOTEL_UPGRADE"}:
            return (
                RuleOutcome.FAIL,
                "The demo policy does not reimburse premium room upgrades.",
            )
        return _evaluate_amount_cap(expense, condition, "hotel")

    if rule_code == "TRANSIT-001":
        if not isinstance(condition, TransportModeCondition):
            raise PolicyConfigurationError("TRANSIT-001 condition type changed.")
        if category in condition.eligible_categories:
            if not _valid_positive_amount(expense.amount):
                return (
                    RuleOutcome.NEEDS_REVIEW,
                    "The transportation amount is missing or invalid; review the fare.",
                )
            return (
                RuleOutcome.PASS,
                "This standard transportation category is permitted. Actual-fare "
                "reasonableness is not evaluated by this MVP.",
            )
        if category in condition.prohibited_categories:
            return (
                RuleOutcome.FAIL,
                "The demo policy does not reimburse premium vehicle services or "
                "ordinary commuting.",
            )
        if category in condition.review_categories:
            return (
                RuleOutcome.NEEDS_REVIEW,
                "The transportation mode is not specific enough to determine "
                "whether it is a standard fare.",
            )
        return None

    if rule_code == "RECEIPT-001":
        if not isinstance(condition, ReceiptAttachmentCondition):
            raise PolicyConfigurationError("RECEIPT-001 condition type changed.")
        if not condition.required:
            return None
        if expense.has_receipt:
            return (
                RuleOutcome.PASS,
                "A receipt attachment is present. This check does not validate "
                "itemization or authenticity.",
            )
        return (
            RuleOutcome.NEEDS_REVIEW,
            "No receipt attachment is present. The demo policy allows an "
            "alternative proof-and-explanation path when a supplier cannot "
            "provide an itemized receipt, but those details are not stored here.",
        )

    if rule_code == "DEADLINE-001":
        if not isinstance(condition, SubmissionDeadlineCondition):
            raise PolicyConfigurationError("DEADLINE-001 condition type changed.")
        if expense.transaction_date is None or submitted_at is None:
            return (
                RuleOutcome.NEEDS_REVIEW,
                "The transaction date or claim submission timestamp is missing.",
            )
        if submitted_at.tzinfo is None:
            return (
                RuleOutcome.NEEDS_REVIEW,
                "The claim submission timestamp has no timezone.",
            )
        submitted_date = submitted_at.astimezone(timezone.utc).date()
        elapsed_days = (submitted_date - expense.transaction_date).days
        if elapsed_days < 0:
            return (
                RuleOutcome.NEEDS_REVIEW,
                "The claim submission date precedes the transaction date.",
            )
        if elapsed_days <= condition.max_calendar_days:
            return (
                RuleOutcome.PASS,
                f"The claim was submitted {elapsed_days} calendar days after the "
                f"transaction, within the {condition.max_calendar_days}-day limit.",
            )
        return (
            RuleOutcome.FAIL,
            f"The claim was submitted {elapsed_days} calendar days after the "
            f"transaction, exceeding the {condition.max_calendar_days}-day limit.",
        )

    if rule_code == "PROHIBITED-001":
        if not isinstance(condition, CategoryProhibitionCondition):
            raise PolicyConfigurationError("PROHIBITED-001 condition type changed.")
        if category is None:
            return (
                RuleOutcome.NEEDS_REVIEW,
                "The expense category is missing and cannot be checked against "
                "the prohibited-category list.",
            )
        if category in condition.prohibited_categories:
            return (
                RuleOutcome.FAIL,
                f"Category {category} is prohibited by the fictional demo policy.",
            )
        if category in condition.recognized_categories:
            return (
                RuleOutcome.PASS,
                f"Category {category} is not in the demo policy's prohibited list.",
            )
        return (
            RuleOutcome.NEEDS_REVIEW,
            f"Category {category} is not in the supported demo category map.",
        )

    raise PolicyConfigurationError(f"Rule {rule_code} has no evaluator.")


def _evaluate_amount_cap(
    expense: ExpenseFacts,
    condition: RuleCondition,
    label: str,
) -> tuple[RuleOutcome, str]:
    if not isinstance(condition, AmountCapCondition):
        raise PolicyConfigurationError(f"{label} cap has an invalid condition.")
    if not _valid_positive_amount(expense.amount):
        return (
            RuleOutcome.NEEDS_REVIEW,
            f"The {label} amount is missing or invalid.",
        )
    if expense.currency != condition.currency:
        return (
            RuleOutcome.NEEDS_REVIEW,
            f"The {label} currency is not {condition.currency}; no currency "
            "conversion is defined by the demo policy.",
        )

    compared_amount = expense.amount
    if condition.basis == "NET_OF_TAX":
        if (
            not _valid_nonnegative_amount(expense.tax_amount)
            or expense.tax_amount > expense.amount
        ):
            return (
                RuleOutcome.NEEDS_REVIEW,
                f"The {label} tax amount is missing or invalid, so its pre-tax "
                "amount cannot be determined.",
            )
        compared_amount -= expense.tax_amount

    unit_description = (
        "one person/one meal"
        if condition.unit == "ONE_PERSON_MEAL"
        else "one room/one night"
    )
    if compared_amount <= condition.limit:
        return (
            RuleOutcome.PASS,
            f"{condition.currency} {compared_amount:f} is at or below the "
            f"{condition.currency} {condition.limit:f} {label} cap for {unit_description}.",
        )
    return (
        RuleOutcome.FAIL,
        f"{condition.currency} {compared_amount:f} exceeds the "
        f"{condition.currency} {condition.limit:f} {label} cap for {unit_description}.",
    )


def _normalize_category(category: Optional[str]) -> Optional[str]:
    if category is None or not category.strip():
        return None
    return category.strip().upper().replace(" ", "_").replace("-", "_")


def _valid_positive_amount(amount: Optional[Decimal]) -> bool:
    return (
        isinstance(amount, Decimal)
        and amount.is_finite()
        and amount > Decimal("0")
    )


def _valid_nonnegative_amount(amount: Optional[Decimal]) -> bool:
    return (
        isinstance(amount, Decimal)
        and amount.is_finite()
        and amount >= Decimal("0")
    )
