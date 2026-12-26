"""Live PostgreSQL integration tests for Group 7 advance and payout models."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    AdvanceTransaction,
    AdvanceTransactionType,
    Department,
    EmployeeAdvance,
    EmployeeAdvanceStatus,
    Event,
    EventStatus,
    Expense,
    ExpenseApprovalStatus,
    ExpenseClaim,
    FundingType,
    Reimbursement,
    ReimbursementStatus,
    ReimbursementType,
    User,
    UserRole,
)


def _constraint_name(exc_info: pytest.ExceptionInfo[IntegrityError]) -> str:
    diag = getattr(exc_info.value.orig, "diag", None)
    return getattr(diag, "constraint_name", None) or ""


def _seed_context(
    session: Session,
) -> tuple[User, Event, ExpenseClaim, Expense, EmployeeAdvance]:
    department = Department(name="Engineering", code="G7")
    session.add(department)
    session.flush()
    employee = User(
        employee_code="EMP-G7-1",
        full_name="Mary Jackson",
        email="mary.g7@example.com",
        department_id=department.id,
        role=UserRole.EMPLOYEE.value,
    )
    session.add(employee)
    session.flush()
    event = Event(
        event_code="EVT-G7-1",
        name="Group 7 Travel",
        start_date=date(2026, 11, 1),
        end_date=date(2026, 11, 5),
        owner_id=employee.id,
        status=EventStatus.ACTIVE.value,
    )
    session.add(event)
    session.flush()
    claim = ExpenseClaim(
        claim_number="CLM-G7-COMPANY",
        employee_id=employee.id,
        event_id=event.id,
        funding_type=FundingType.COMPANY_ADVANCE.value,
        currency="INR",
    )
    session.add(claim)
    session.flush()
    expense = Expense(
        claim_id=claim.id,
        category="TRAVEL",
        vendor_name="G7 Rail",
        amount=Decimal("125.00"),
        currency="INR",
        transaction_date=date(2026, 11, 2),
        approval_status=ExpenseApprovalStatus.APPROVED.value,
        approved_amount=Decimal("125.00"),
    )
    session.add(expense)
    advance = EmployeeAdvance(
        employee_id=employee.id,
        event_id=event.id,
        allocated_amount=Decimal("1000.00"),
        currency="INR",
    )
    session.add_all([expense, advance])
    session.flush()
    return employee, event, claim, expense, advance


def _add_claim(
    session: Session,
    employee: User,
    *,
    suffix: str,
    funding_type: str = FundingType.PERSONAL.value,
    event_id: uuid.UUID | None = None,
) -> ExpenseClaim:
    claim = ExpenseClaim(
        claim_number=f"CLM-G7-{suffix}",
        employee_id=employee.id,
        event_id=event_id,
        funding_type=funding_type,
        currency="INR",
    )
    session.add(claim)
    session.flush()
    return claim


def _add_advance(
    session: Session,
    employee: User,
    event: Event,
    *,
    amount: Decimal = Decimal("300.00"),
    status: str = EmployeeAdvanceStatus.ACTIVE.value,
) -> EmployeeAdvance:
    advance = EmployeeAdvance(
        employee_id=employee.id,
        event_id=event.id,
        allocated_amount=amount,
        currency="INR",
        status=status,
    )
    session.add(advance)
    session.flush()
    return advance


def _add_transaction(
    session: Session,
    advance: EmployeeAdvance,
    *,
    transaction_type: str,
    amount: Decimal = Decimal("10.00"),
    expense_id: uuid.UUID | None = None,
    reference: str | None = None,
) -> AdvanceTransaction:
    transaction = AdvanceTransaction(
        advance_id=advance.id,
        expense_id=expense_id,
        transaction_type=transaction_type,
        amount=amount,
        reference=reference,
    )
    session.add(transaction)
    session.flush()
    return transaction


def _add_reimbursement(
    session: Session,
    claim: ExpenseClaim,
    employee: User,
    *,
    reimbursement_type: str = ReimbursementType.STANDARD_PERSONAL.value,
    approved_amount: Decimal = Decimal("100.00"),
    paid_amount: Decimal = Decimal("0.00"),
    status: str = ReimbursementStatus.PENDING.value,
    paid_at: datetime | None = None,
) -> Reimbursement:
    reimbursement = Reimbursement(
        claim_id=claim.id,
        employee_id=employee.id,
        reimbursement_type=reimbursement_type,
        approved_amount=approved_amount,
        paid_amount=paid_amount,
        status=status,
        paid_at=paid_at,
    )
    session.add(reimbursement)
    session.flush()
    return reimbursement


def test_employee_advance_defaults_required_fields_and_currency(
    pg_session: Session,
) -> None:
    employee, event, _, _, advance = _seed_context(pg_session)
    pg_session.refresh(advance)
    assert isinstance(advance.id, uuid.UUID)
    assert advance.status == EmployeeAdvanceStatus.ACTIVE.value
    assert advance.allocated_at.tzinfo is not None
    assert advance.updated_at.tzinfo is not None
    assert advance.allocated_amount == Decimal("1000.00")
    assert advance.employee_id == employee.id
    assert advance.event_id == event.id
    assert advance.employee.id == employee.id
    assert advance.event.id == event.id

    for status in EmployeeAdvanceStatus:
        if status is EmployeeAdvanceStatus.ACTIVE:
            continue
        assert _add_advance(pg_session, employee, event, status=status.value).status == status.value

    raw = pg_session.execute(
        text(
            "INSERT INTO employee_advances (employee_id, event_id, allocated_amount, currency) "
            "VALUES (:employee_id, :event_id, 10.00, 'INR') "
            "RETURNING id, status, allocated_at, updated_at"
        ),
        {"employee_id": employee.id, "event_id": event.id},
    ).one()
    assert isinstance(raw.id, uuid.UUID)
    assert raw.status == EmployeeAdvanceStatus.ACTIVE.value
    assert raw.allocated_at.tzinfo is not None
    assert raw.updated_at.tzinfo is not None

    for missing in ("employee_id", "event_id", "allocated_amount", "currency"):
        values = {
            "employee_id": employee.id,
            "event_id": event.id,
            "allocated_amount": Decimal("1.00"),
            "currency": "INR",
        }
        values[missing] = None
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError):
                pg_session.add(EmployeeAdvance(**values))  # type: ignore[arg-type]
                pg_session.flush()

    for bad_amount in (Decimal("0.00"), Decimal("-0.01")):
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError) as exc_info:
                _add_advance(pg_session, employee, event, amount=bad_amount)
        assert _constraint_name(exc_info) == "ck_employee_advances_allocated_amount_positive"

    for bad_currency in ("inr", "US"):
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError) as exc_info:
                pg_session.add(
                    EmployeeAdvance(
                        employee_id=employee.id,
                        event_id=event.id,
                        allocated_amount=Decimal("1.00"),
                        currency=bad_currency,
                    )
                )
                pg_session.flush()
        assert _constraint_name(exc_info) == "ck_employee_advances_currency_format"

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                EmployeeAdvance(
                    employee_id=employee.id,
                    event_id=event.id,
                    allocated_amount=Decimal("1.00"),
                    currency="INR",
                    status="OPEN",
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "ck_employee_advances_status_valid"


def test_advance_transaction_types_amounts_and_history(pg_session: Session) -> None:
    _, _, _, expense, advance = _seed_context(pg_session)
    rows = []
    for transaction_type in AdvanceTransactionType:
        rows.append(
            _add_transaction(
                pg_session,
                advance,
                transaction_type=transaction_type.value,
                amount=Decimal("125.00")
                if transaction_type is AdvanceTransactionType.EXPENSE_DEDUCTION
                else Decimal("10.00"),
                expense_id=expense.id
                if transaction_type is AdvanceTransactionType.EXPENSE_DEDUCTION
                else None,
                reference=f"g7-{transaction_type.value.lower()}",
            )
        )
    pg_session.refresh(advance)
    assert {row.transaction_type for row in advance.transactions} == {
        transaction_type.value for transaction_type in AdvanceTransactionType
    }
    assert len(advance.transactions) == 5
    assert rows[0].expense_id == expense.id
    assert all(row.id is not None for row in rows)
    assert all(row.created_at.tzinfo is not None for row in rows)
    assert len(expense.advance_transactions) == 1

    for bad_type in ("ALLOCATION", "ADJUSTMENT"):
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError) as exc_info:
                _add_transaction(pg_session, advance, transaction_type=bad_type)
        assert _constraint_name(exc_info) == "ck_advance_transactions_transaction_type_valid"

    for bad_amount in (Decimal("0.00"), Decimal("-0.01")):
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError) as exc_info:
                _add_transaction(
                    pg_session,
                    advance,
                    transaction_type=AdvanceTransactionType.TOP_UP.value,
                    amount=bad_amount,
                )
        assert _constraint_name(exc_info) == "ck_advance_transactions_amount_positive"

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _add_transaction(
                pg_session,
                advance,
                transaction_type=AdvanceTransactionType.EXPENSE_DEDUCTION.value,
                expense_id=None,
            )
    assert _constraint_name(exc_info) == (
        "ck_advance_transactions_expense_deduction_requires_expense"
    )

    pg_session.expire_all()
    stored = pg_session.query(AdvanceTransaction).filter_by(advance_id=advance.id).all()
    assert len(stored) == 5
    assert {row.reference for row in stored} == {
        f"g7-{transaction_type.value.lower()}" for transaction_type in AdvanceTransactionType
    }


def test_expense_deduction_is_unique_across_advances(pg_session: Session) -> None:
    employee, event, _, expense, first_advance = _seed_context(pg_session)
    second_advance = _add_advance(pg_session, employee, event)
    _add_transaction(
        pg_session,
        first_advance,
        transaction_type=AdvanceTransactionType.EXPENSE_DEDUCTION.value,
        amount=Decimal("125.00"),
        expense_id=expense.id,
    )
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _add_transaction(
                pg_session,
                second_advance,
                transaction_type=AdvanceTransactionType.EXPENSE_DEDUCTION.value,
                amount=Decimal("125.00"),
                expense_id=expense.id,
            )
    assert _constraint_name(exc_info) == "uq_advance_tx_expense_deduction"


def test_reimbursement_defaults_relationships_and_one_to_one(pg_session: Session) -> None:
    employee, _, company_claim, _, _ = _seed_context(pg_session)
    personal_claim = _add_claim(pg_session, employee, suffix="PERSONAL")
    reimbursement = _add_reimbursement(pg_session, personal_claim, employee)
    advance_excess = _add_reimbursement(
        pg_session,
        company_claim,
        employee,
        reimbursement_type=ReimbursementType.ADVANCE_EXCESS.value,
    )
    pg_session.refresh(reimbursement)
    assert isinstance(reimbursement.id, uuid.UUID)
    assert reimbursement.status == ReimbursementStatus.PENDING.value
    assert reimbursement.paid_amount == Decimal("0.00")
    assert reimbursement.paid_at is None
    assert reimbursement.updated_at.tzinfo is not None
    assert reimbursement.claim.id == personal_claim.id
    assert reimbursement.employee.id == employee.id
    assert advance_excess.claim.id == company_claim.id
    assert advance_excess.status == ReimbursementStatus.PENDING.value

    pg_session.expire_all()
    loaded_claim = pg_session.get(ExpenseClaim, personal_claim.id)
    loaded_employee = pg_session.get(User, employee.id)
    assert loaded_claim is not None and loaded_claim.reimbursement.id == reimbursement.id
    assert loaded_employee is not None
    assert {row.id for row in loaded_employee.reimbursements} == {
        reimbursement.id,
        advance_excess.id,
    }

    server_default_claim = _add_claim(pg_session, employee, suffix="SERVER-DEFAULT")
    server_defaults = pg_session.execute(
        text(
            "INSERT INTO reimbursements (claim_id, employee_id, reimbursement_type, approved_amount) "
            "VALUES (:claim_id, :employee_id, 'STANDARD_PERSONAL', 5.00) "
            "RETURNING id, paid_amount, status, paid_at, updated_at"
        ),
        {"claim_id": server_default_claim.id, "employee_id": employee.id},
    ).one()
    assert isinstance(server_defaults.id, uuid.UUID)
    assert server_defaults.paid_amount == Decimal("0.00")
    assert server_defaults.status == ReimbursementStatus.PENDING.value
    assert server_defaults.paid_at is None
    assert server_defaults.updated_at.tzinfo is not None

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _add_reimbursement(pg_session, personal_claim, employee)
    assert _constraint_name(exc_info) == "uq_reimbursements_claim_id"


def test_reimbursement_status_amount_and_type_constraints(pg_session: Session) -> None:
    employee, _, _, _, _ = _seed_context(pg_session)
    valid_cases = (
        (ReimbursementStatus.PENDING, Decimal("0.00"), None),
        (ReimbursementStatus.APPROVED, Decimal("0.00"), None),
        (ReimbursementStatus.PROCESSING, Decimal("25.00"), None),
        (ReimbursementStatus.PARTIALLY_PAID, Decimal("25.00"), datetime(2026, 12, 1, tzinfo=timezone.utc)),
        (ReimbursementStatus.PAID, Decimal("100.00"), datetime(2026, 12, 2, tzinfo=timezone.utc)),
        (ReimbursementStatus.FAILED, Decimal("0.00"), None),
    )
    for index, (status, paid_amount, paid_at) in enumerate(valid_cases):
        claim = _add_claim(pg_session, employee, suffix=f"VALID-{index}")
        _add_reimbursement(
            pg_session,
            claim,
            employee,
            approved_amount=Decimal("100.00"),
            paid_amount=paid_amount,
            status=status.value,
            paid_at=paid_at,
        )

    claim = _add_claim(pg_session, employee, suffix="INVALID")
    invalid_cases = (
        {
            "approved_amount": Decimal("0.00"),
            "paid_amount": Decimal("0.00"),
            "status": ReimbursementStatus.PENDING.value,
            "paid_at": None,
            "constraint": "ck_reimbursements_amounts_within_bounds",
        },
        {
            "approved_amount": Decimal("100.00"),
            "paid_amount": Decimal("-0.01"),
            "status": ReimbursementStatus.PENDING.value,
            "paid_at": None,
            "constraint": "ck_reimbursements_amounts_within_bounds",
        },
        {
            "approved_amount": Decimal("100.00"),
            "paid_amount": Decimal("100.01"),
            "status": ReimbursementStatus.PENDING.value,
            "paid_at": None,
            "constraint": "ck_reimbursements_amounts_within_bounds",
        },
        {
            "approved_amount": Decimal("100.00"),
            "paid_amount": Decimal("20.00"),
            "status": ReimbursementStatus.PENDING.value,
            "paid_at": None,
            "constraint": "ck_reimbursements_status_matches_payment",
        },
        {
            "approved_amount": Decimal("100.00"),
            "paid_amount": Decimal("20.00"),
            "status": ReimbursementStatus.PARTIALLY_PAID.value,
            "paid_at": None,
            "constraint": "ck_reimbursements_status_matches_payment",
        },
    )
    for case in invalid_cases:
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError) as exc_info:
                _add_reimbursement(
                    pg_session,
                    claim,
                    employee,
                    approved_amount=case["approved_amount"],
                    paid_amount=case["paid_amount"],
                    status=case["status"],
                    paid_at=case["paid_at"],
                )
        assert _constraint_name(exc_info) == case["constraint"]

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _add_reimbursement(
                pg_session,
                claim,
                employee,
                reimbursement_type="ADVANCE",
            )
    assert _constraint_name(exc_info) == "ck_reimbursements_reimbursement_type_valid"

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _add_reimbursement(
                pg_session,
                claim,
                employee,
                status="CANCELLED",
            )
    assert _constraint_name(exc_info) in {
        "ck_reimbursements_status_valid",
        "ck_reimbursements_status_matches_payment",
    }


def test_advance_and_reimbursement_foreign_keys_restrict(pg_session: Session) -> None:
    employee, event, _, expense, advance = _seed_context(pg_session)
    _add_transaction(
        pg_session,
        advance,
        transaction_type=AdvanceTransactionType.EXPENSE_DEDUCTION.value,
        amount=Decimal("125.00"),
        expense_id=expense.id,
    )
    personal_claim = _add_claim(pg_session, employee, suffix="FK")
    reimbursement = _add_reimbursement(pg_session, personal_claim, employee)

    for table, identifier, expected in (
        ("employee_advances", advance.id, "fk_advance_transactions_advance_id_employee_advances"),
        ("expenses", expense.id, "fk_advance_transactions_expense_id_expenses"),
        ("expense_claims", personal_claim.id, "fk_reimbursements_claim_id_expense_claims"),
    ):
        with pytest.raises(IntegrityError) as exc_info:
            with pg_session.begin_nested():
                pg_session.execute(
                    text(f"DELETE FROM {table} WHERE id = :id"),
                    {"id": identifier},
                )
        assert _constraint_name(exc_info) == expected

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                EmployeeAdvance(
                    employee_id=uuid.uuid4(),
                    event_id=event.id,
                    allocated_amount=Decimal("10.00"),
                    currency="INR",
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "fk_employee_advances_employee_id_users"

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                EmployeeAdvance(
                    employee_id=employee.id,
                    event_id=uuid.uuid4(),
                    allocated_amount=Decimal("10.00"),
                    currency="INR",
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "fk_employee_advances_event_id_events"

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                Reimbursement(
                    claim_id=uuid.uuid4(),
                    employee_id=employee.id,
                    reimbursement_type=ReimbursementType.STANDARD_PERSONAL.value,
                    approved_amount=Decimal("10.00"),
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "fk_reimbursements_claim_id_expense_claims"

    bad_payee_claim = _add_claim(pg_session, employee, suffix="FK-BAD-PAYEE")
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                Reimbursement(
                    claim_id=bad_payee_claim.id,
                    employee_id=uuid.uuid4(),
                    reimbursement_type=ReimbursementType.STANDARD_PERSONAL.value,
                    approved_amount=Decimal("10.00"),
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "fk_reimbursements_employee_id_users"

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                AdvanceTransaction(
                    advance_id=uuid.uuid4(),
                    transaction_type=AdvanceTransactionType.TOP_UP.value,
                    amount=Decimal("10.00"),
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "fk_advance_transactions_advance_id_employee_advances"

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                AdvanceTransaction(
                    advance_id=advance.id,
                    expense_id=uuid.uuid4(),
                    transaction_type=AdvanceTransactionType.EXPENSE_DEDUCTION.value,
                    amount=Decimal("10.00"),
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "fk_advance_transactions_expense_id_expenses"

    assert reimbursement.claim_id == personal_claim.id
