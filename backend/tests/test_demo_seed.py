from datetime import date
from decimal import Decimal

from sqlalchemy import func, select

from app.models.policy import Policy
from app.models.policy_rule import PolicyRule
from app.services.compliance_engine import parse_policy_rules
from scripts.seed_demo import build_demo_receipt_pdf, ensure_demo_policy


def test_demo_policy_seed_is_idempotent_and_matches_evaluator(pg_session) -> None:
    first = ensure_demo_policy(pg_session)
    second = ensure_demo_policy(pg_session)

    assert first.id == second.id
    assert pg_session.scalar(select(func.count()).select_from(Policy)) == 1
    assert pg_session.scalar(select(func.count()).select_from(PolicyRule)) == 6
    assert {item.rule.rule_code for item in parse_policy_rules(second.rules)} == {
        "MEAL-001",
        "HOTEL-001",
        "TRANSIT-001",
        "RECEIPT-001",
        "DEADLINE-001",
        "PROHIBITED-001",
    }


def test_generated_demo_receipt_has_a_valid_pdf_cross_reference() -> None:
    pdf = build_demo_receipt_pdf(
        vendor="ResolveAI Demo Cafe",
        transaction_date=date(2026, 12, 28),
        amount=Decimal("42.50"),
        tax_amount=Decimal("3.40"),
    )

    assert pdf.startswith(b"%PDF-1.4")
    assert b"FICTIONAL DEMONSTRATION ONLY" in pdf
    assert b"NOT VALID FOR PAYMENT OR REIMBURSEMENT" in pdf
    xref_offset = int(pdf.rsplit(b"startxref\n", 1)[1].splitlines()[0])
    assert pdf[xref_offset : xref_offset + 4] == b"xref"
    assert b"TOTAL USD 42.50" in pdf
