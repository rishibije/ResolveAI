"""Create or verify the fictional ResolveAI MVP demonstration dataset.

Run from the backend directory with:
    python -m scripts.seed_demo

New demo-account passwords are generated once and stored in the ignored local
file ``backend/storage/demo-credentials.json`` with user-only file permissions.
The script never prints password values. Receipts are clearly fictional PDFs;
receipt metadata is created through the existing upload/OCR service, which
records only its actual OCR output or its explicit manual-review fallback.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import subprocess
from typing import Optional
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import UploadFile
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload, selectinload, sessionmaker
from starlette.datastructures import Headers
from starlette.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.db.session import get_db
from app.models.department import Department
from app.models.event import Event, EventStatus
from app.models.event_participant import EventParticipant, ParticipantRole
from app.models.expense import Expense
from app.models.expense_claim import (
    ClaimStatus,
    ExpenseClaim,
    FundingType,
)
from app.models.extraction_result import ExtractionResult
from app.models.policy import Policy
from app.models.policy_rule import PolicyRule
from app.models.policy_version import PolicyVersion, PolicyVersionStatus
from app.models.receipt import Receipt
from app.models.user import User, UserRole
from app.models.verification_run import VerificationRun
from app.schemas.admin_user import AdminUserCreate
from app.schemas.expense import ExpenseCreate
from app.schemas.expense_claim import ExpenseClaimCreate
from app.services import admin_users, expense as expense_service
from app.services import expense_claim as claim_service
from app.services import receipt as receipt_service
from app.services import verification as verification_service
from app.services.compliance_engine import (
    DEMO_POLICY_DOCUMENT_PATH,
    DEMO_POLICY_NAME,
    DEMO_POLICY_VERSION_NUMBER,
    PolicyConfigurationError,
    RuleOutcome,
    parse_policy_rules,
)
from app.services.policy_query import query_policy
from app.services.receipt_storage import (
    StoredReceipt,
    remove_stored_receipt,
)
from scripts.provision_admin import create_initial_admin

EXPECTED_ALEMBIC_HEAD = "a8f4c20e791b"
DEMO_DEPARTMENT_CODE = "DEMO-OPS-001"
DEMO_DEPARTMENT_NAME = "ResolveAI Demo Operations"
DEMO_EVENT_CODE = "DEMO-OFFSITE-2026"
DEMO_EVENT_NAME = "ResolveAI Fictional Demonstration Offsite"
DEMO_EVENT_DESCRIPTION = (
    "Fictional ResolveAI demonstration event. No real travel or expenses."
)
_CREDENTIALS_PATH = Path(__file__).resolve().parents[1] / "storage" / "demo-credentials.json"


@dataclass(frozen=True)
class AccountSpec:
    key: str
    employee_code: str
    full_name: str
    email: str
    role: str
    manager_key: Optional[str] = None


@dataclass(frozen=True)
class Scenario:
    key: str
    employee_key: str
    category: str
    vendor: str
    amount: Decimal
    tax_amount: Decimal
    expected_outcome: RuleOutcome
    route_to_manager: bool

    @property
    def marker(self) -> str:
        return f"ResolveAI fictional demo scenario: {self.key}"


@dataclass(frozen=True)
class SeededScenario:
    key: str
    employee_id: UUID
    claim_id: UUID
    expense_id: UUID
    outcome: RuleOutcome


ACCOUNTS = (
    AccountSpec(
        key="admin",
        employee_code="DEMO-ADMIN-001",
        full_name="Avery Example",
        email="admin.demo@example.com",
        role=UserRole.ADMIN.value,
    ),
    AccountSpec(
        key="manager",
        employee_code="DEMO-MANAGER-001",
        full_name="Morgan Example",
        email="manager.demo@example.com",
        role=UserRole.MANAGER.value,
    ),
    AccountSpec(
        key="employee_one",
        employee_code="DEMO-EMPLOYEE-001",
        full_name="Casey Example",
        email="employee.one.demo@example.com",
        role=UserRole.EMPLOYEE.value,
        manager_key="manager",
    ),
    AccountSpec(
        key="employee_two",
        employee_code="DEMO-EMPLOYEE-002",
        full_name="Taylor Example",
        email="employee.two.demo@example.com",
        role=UserRole.EMPLOYEE.value,
        manager_key="manager",
    ),
)

SCENARIOS = (
    Scenario(
        key="approval-eligible",
        employee_key="employee_one",
        category="MEALS",
        vendor="ResolveAI Demo Cafe",
        amount=Decimal("42.50"),
        tax_amount=Decimal("3.40"),
        expected_outcome=RuleOutcome.PASS,
        route_to_manager=True,
    ),
    Scenario(
        key="policy-failure",
        employee_key="employee_two",
        category="MEALS",
        vendor="ResolveAI Demo Bistro",
        amount=Decimal("68.10"),
        tax_amount=Decimal("5.00"),
        expected_outcome=RuleOutcome.FAIL,
        route_to_manager=False,
    ),
    Scenario(
        key="manual-review",
        employee_key="employee_two",
        category="TAXI",
        vendor="ResolveAI Demo Taxi",
        amount=Decimal("32.00"),
        tax_amount=Decimal("0.00"),
        expected_outcome=RuleOutcome.NEEDS_REVIEW,
        route_to_manager=True,
    ),
)

_RULES = {
    "MEAL-001": {
        "category": "MEALS",
        "condition_json": {
            "kind": "AMOUNT_CAP",
            "limit": "50.00",
            "currency": "USD",
            "basis": "GROSS",
            "unit": "ONE_PERSON_MEAL",
        },
        "severity": "ERROR",
        "description": (
            "Meals up to USD 50 per person per meal, including taxes and tip."
        ),
    },
    "HOTEL-001": {
        "category": "ACCOMMODATION",
        "condition_json": {
            "kind": "AMOUNT_CAP",
            "limit": "250.00",
            "currency": "USD",
            "basis": "NET_OF_TAX",
            "unit": "ONE_ROOM_NIGHT",
        },
        "severity": "ERROR",
        "description": (
            "Standard hotel up to USD 250 per room per night before taxes."
        ),
    },
    "TRANSIT-001": {
        "category": None,
        "condition_json": {
            "kind": "TRANSPORT_MODE",
            "eligible_categories": [
                "PUBLIC_TRANSIT",
                "STANDARD_TAXI",
                "STANDARD_RIDESHARE",
            ],
            "prohibited_categories": ["PREMIUM_VEHICLE", "COMMUTING"],
            "review_categories": [
                "LOCAL_TRANSPORTATION",
                "TRANSPORTATION",
                "TAXI",
                "RIDESHARE",
                "TRAVEL",
            ],
        },
        "severity": "ERROR",
        "description": "Standard public transit or taxi/rideshare at actual fare.",
    },
    "RECEIPT-001": {
        "category": None,
        "condition_json": {
            "kind": "RECEIPT_ATTACHMENT",
            "required": True,
        },
        "severity": "WARNING",
        "description": "An itemized receipt is required for every claimed expense.",
    },
    "DEADLINE-001": {
        "category": None,
        "condition_json": {
            "kind": "SUBMISSION_DEADLINE",
            "max_calendar_days": 30,
        },
        "severity": "ERROR",
        "description": "Submit within 30 calendar days of each transaction date.",
    },
    "PROHIBITED-001": {
        "category": None,
        "condition_json": {
            "kind": "CATEGORY_PROHIBITION",
            "prohibited_categories": [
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
            "recognized_categories": [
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
        },
        "severity": "ERROR",
        "description": (
            "Personal purchases, commuting, alcohol, fines, gifts, and "
            "entertainment are prohibited."
        ),
    },
}


def _demo_uuid(name: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"resolveai-demo:{name}")


def _utc_today() -> date:
    return datetime.now(timezone.utc).date()


def _verified_engine(
    raw_url: Optional[str],
    *,
    expected_database: str,
    expected_role: str,
    label: str,
) -> Engine:
    if not raw_url:
        raise RuntimeError(f"{label} database configuration is missing.")
    try:
        parsed = make_url(raw_url)
    except SQLAlchemyError:
        raise RuntimeError(f"{label} database configuration is invalid.") from None

    if (
        parsed.database != expected_database
        or parsed.username != expected_role
        or (parsed.host or "").lower() not in {"localhost", "127.0.0.1"}
        or parsed.port != 5433
    ):
        raise RuntimeError(
            f"{label} must target localhost:5433/{expected_database} "
            f"as {expected_role}."
        )

    engine = create_engine(
        raw_url,
        echo=False,
        hide_parameters=True,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5, "options": "-c timezone=utc"},
    )
    try:
        with engine.connect() as connection:
            identity = connection.execute(
                text(
                    "SELECT current_database(), current_user, role.rolsuper "
                    "FROM pg_catalog.pg_roles AS role "
                    "WHERE role.rolname = current_user"
                )
            ).one_or_none()
    except SQLAlchemyError:
        engine.dispose()
        raise RuntimeError(
            f"{label} database identity could not be verified."
        ) from None

    if (
        identity is None
        or identity[0] != expected_database
        or identity[1] != expected_role
        or bool(identity[2])
    ):
        engine.dispose()
        raise RuntimeError(
            f"{label} connection did not resolve to the expected "
            "non-superuser database identity."
        )
    return engine


def _verify_schema(engine: Engine) -> None:
    try:
        with engine.connect() as connection:
            revision = connection.execute(
                text("SELECT version_num FROM public.alembic_version")
            ).scalar_one_or_none()
            table_count = connection.execute(
                text(
                    "SELECT count(*) FROM pg_catalog.pg_class AS relation "
                    "JOIN pg_catalog.pg_namespace AS schema "
                    "ON schema.oid = relation.relnamespace "
                    "WHERE schema.nspname = 'public' "
                    "AND relation.relkind IN ('r', 'p') "
                    "AND relation.relname <> 'alembic_version'"
                )
            ).scalar_one()
            trigger_count = connection.execute(
                text(
                    "SELECT count(*) FROM pg_catalog.pg_trigger AS trigger "
                    "JOIN pg_catalog.pg_class AS relation "
                    "ON relation.oid = trigger.tgrelid "
                    "JOIN pg_catalog.pg_namespace AS schema "
                    "ON schema.oid = relation.relnamespace "
                    "WHERE schema.nspname = 'public' "
                    "AND NOT trigger.tgisinternal "
                    "AND trigger.tgenabled <> 'D'"
                )
            ).scalar_one()
            has_password_hash = connection.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'users' "
                    "AND column_name = 'password_hash')"
                )
            ).scalar_one()
    except SQLAlchemyError:
        raise RuntimeError(
            "Runtime schema preflight failed; no demo data was seeded."
        ) from None

    if revision != EXPECTED_ALEMBIC_HEAD:
        raise RuntimeError(
            f"Runtime database revision is not the expected {EXPECTED_ALEMBIC_HEAD}."
        )
    if int(table_count) != 20 or int(trigger_count) != 20 or not has_password_hash:
        raise RuntimeError(
            "Runtime schema differs from the verified Phase 1 schema; "
            "no demo data was seeded."
        )


def _ensure_department(db: Session) -> UUID:
    department = db.scalar(
        select(Department).where(Department.code == DEMO_DEPARTMENT_CODE)
    )
    if department is None:
        department = Department(
            id=_demo_uuid("department"),
            name=DEMO_DEPARTMENT_NAME,
            code=DEMO_DEPARTMENT_CODE,
        )
        db.add(department)
        db.flush()
    elif department.name != DEMO_DEPARTMENT_NAME:
        raise RuntimeError(
            "The reserved demo department code belongs to conflicting data."
        )
    return department.id


def _expected_policy_rules() -> list[PolicyRule]:
    return [
        PolicyRule(
            id=_demo_uuid(f"policy-rule:{code}"),
            rule_code=code,
            category=values["category"],
            condition_json=values["condition_json"],
            severity=values["severity"],
            description=values["description"],
        )
        for code, values in _RULES.items()
    ]


def ensure_demo_policy(db: Session) -> PolicyVersion:
    """Create the canonical inactive demo policy once, without repairing drift."""
    policy = db.scalar(
        select(Policy)
        .where(func.lower(Policy.policy_name) == DEMO_POLICY_NAME.casefold())
        .options(
            selectinload(Policy.versions).selectinload(PolicyVersion.rules)
        )
    )
    if policy is None:
        policy = Policy(
            id=_demo_uuid("policy"),
            policy_name=DEMO_POLICY_NAME,
            description="Fictional, unapproved demonstration policy.",
            is_active=False,
        )
        version = PolicyVersion(
            id=_demo_uuid("policy-version"),
            version_number=DEMO_POLICY_VERSION_NUMBER,
            document_path=DEMO_POLICY_DOCUMENT_PATH,
            effective_from=date(2026, 1, 1),
            effective_to=None,
            status=PolicyVersionStatus.DRAFT.value,
            rules=_expected_policy_rules(),
        )
        policy.versions.append(version)
        db.add(policy)
        db.flush()
    else:
        if (
            policy.policy_name != DEMO_POLICY_NAME
            or policy.description != "Fictional, unapproved demonstration policy."
            or policy.is_active
            or len(policy.versions) != 1
        ):
            raise RuntimeError(
                "The reserved demo policy identity has conflicting or incomplete data."
            )
        version = policy.versions[0]
        expected_rules = {
            rule.rule_code: rule for rule in _expected_policy_rules()
        }
        actual_rules = {rule.rule_code: rule for rule in version.rules}
        if (
            version.version_number != DEMO_POLICY_VERSION_NUMBER
            or version.document_path.replace("\\", "/") != DEMO_POLICY_DOCUMENT_PATH
            or version.effective_from != date(2026, 1, 1)
            or version.effective_to is not None
            or version.status != PolicyVersionStatus.DRAFT.value
            or set(actual_rules) != set(expected_rules)
            or any(
                actual_rules[code].category != expected.category
                or actual_rules[code].condition_json != expected.condition_json
                or actual_rules[code].severity != expected.severity
                or actual_rules[code].description != expected.description
                for code, expected in expected_rules.items()
            )
        ):
            raise RuntimeError(
                "The reserved demo policy version differs from its canonical source."
            )

    if version.document_path.replace("\\", "/") != DEMO_POLICY_DOCUMENT_PATH:
        raise RuntimeError("Demo policy document metadata differs from its source.")
    try:
        parse_policy_rules(version.rules)
    except PolicyConfigurationError as exc:
        raise RuntimeError(f"Demo policy rule validation failed: {exc}") from None
    return version


def _ensure_event(db: Session, admin: User) -> UUID:
    event_date = _utc_today()
    event = db.scalar(
        select(Event).where(Event.event_code == DEMO_EVENT_CODE)
    )
    if event is None:
        event = Event(
            id=_demo_uuid("event"),
            event_code=DEMO_EVENT_CODE,
            name=DEMO_EVENT_NAME,
            description=DEMO_EVENT_DESCRIPTION,
            start_date=event_date,
            end_date=event_date + timedelta(days=2),
            owner_id=admin.id,
            status=EventStatus.ACTIVE.value,
        )
        db.add(event)
        db.flush()
    elif (
        event.name != DEMO_EVENT_NAME
        or event.description != DEMO_EVENT_DESCRIPTION
        or event.owner_id != admin.id
        or event.status != EventStatus.ACTIVE.value
        or event.end_date < event.start_date
    ):
        raise RuntimeError(
            "The reserved demo event code belongs to conflicting data."
        )
    elif (
        event.start_date > event_date or event.end_date < event_date
    ) and db.scalar(
        select(ExpenseClaim.id)
        .where(ExpenseClaim.event_id == event.id)
        .limit(1)
    ) is None:
        event.start_date = event_date
        event.end_date = event_date + timedelta(days=2)
    return event.id


def _ensure_event_participants(
    db: Session,
    event_id: UUID,
    users: dict[str, User],
) -> None:
    roles = {
        "admin": ParticipantRole.ORGANIZER.value,
        "manager": ParticipantRole.COORDINATOR.value,
        "employee_one": ParticipantRole.ATTENDEE.value,
        "employee_two": ParticipantRole.ATTENDEE.value,
    }
    for account_key, participant_role in roles.items():
        user_id = users[account_key].id
        participant = db.get(EventParticipant, (event_id, user_id))
        if participant is None:
            db.add(
                EventParticipant(
                    event_id=event_id,
                    user_id=user_id,
                    participant_role=participant_role,
                )
            )
        elif participant.participant_role != participant_role:
            raise RuntimeError(
                "A demo event participant has a conflicting assigned role."
            )
    db.flush()


def _account_for_spec(
    db: Session,
    spec: AccountSpec,
    department_id: UUID,
) -> Optional[User]:
    by_email = db.scalar(
        select(User).where(func.lower(User.email) == spec.email.casefold())
    )
    by_code = db.scalar(
        select(User).where(User.employee_code == spec.employee_code)
    )
    if by_email is not None and by_code is not None and by_email.id != by_code.id:
        raise RuntimeError(
            f"Demo account identity for {spec.key} conflicts with existing data."
        )
    user = by_email or by_code
    if user is None:
        return None
    if (
        user.email.casefold() != spec.email.casefold()
        or user.employee_code != spec.employee_code
        or user.full_name != spec.full_name
        or user.role != spec.role
        or user.department_id != department_id
        or not user.is_active
        or not user.password_hash
    ):
        raise RuntimeError(
            f"Existing demo account {spec.key} differs from its expected identity; "
            "it was not changed."
        )
    return user


def _restrict_credential_file(path: Path) -> None:
    if os.name == "nt":
        domain = os.environ.get("USERDOMAIN")
        username = os.environ.get("USERNAME")
        if not domain or not username:
            raise RuntimeError(
                "Could not determine the local Windows account for credential-file ACLs."
            )
        result = subprocess.run(
            [
                "icacls",
                str(path),
                "/inheritance:r",
                "/grant:r",
                f"{domain}\\{username}:(F)",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(
                "Could not restrict access to the local demo credential file."
            )
    else:
        path.chmod(0o600)


def _load_or_create_passwords(account_keys: list[str]) -> dict[str, str]:
    if not account_keys:
        return {}
    _CREDENTIALS_PATH.parent.mkdir(parents=True, exist_ok=True)
    if _CREDENTIALS_PATH.exists():
        _restrict_credential_file(_CREDENTIALS_PATH)
        try:
            stored = json.loads(_CREDENTIALS_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raise RuntimeError(
                "The local demo credential file is unreadable or malformed."
            ) from None
        accounts = stored.get("accounts") if isinstance(stored, dict) else None
        if not isinstance(accounts, dict) or any(
            not isinstance(accounts.get(key), str)
            or len(accounts[key]) < 12
            for key in account_keys
        ):
            raise RuntimeError(
                "The local demo credential file is missing passwords for accounts "
                "that still need to be created."
            )
        return {key: accounts[key] for key in account_keys}

    passwords = {
        key: secrets.token_urlsafe(32)
        for key in account_keys
    }
    created = False
    try:
        with _CREDENTIALS_PATH.open("x", encoding="utf-8") as credentials_file:
            created = True
            json.dump(
                {"accounts": passwords},
                credentials_file,
                indent=2,
                sort_keys=True,
            )
            credentials_file.write("\n")
        _restrict_credential_file(_CREDENTIALS_PATH)
    except OSError:
        if created:
            _CREDENTIALS_PATH.unlink(missing_ok=True)
        raise RuntimeError(
            "The local demo credential file could not be created securely."
        ) from None
    except RuntimeError:
        if created:
            _CREDENTIALS_PATH.unlink(missing_ok=True)
        raise
    return passwords


def _create_payload(
    spec: AccountSpec,
    department_id: UUID,
    manager_id: Optional[UUID],
    password: str,
) -> AdminUserCreate:
    return AdminUserCreate(
        employee_code=spec.employee_code,
        full_name=spec.full_name,
        email=spec.email,
        department_id=department_id,
        manager_id=manager_id,
        role=spec.role,
        password=password,
    )


def _ensure_accounts(
    db: Session,
    department_id: UUID,
) -> dict[str, User]:
    specs = {spec.key: spec for spec in ACCOUNTS}
    accounts = {
        key: _account_for_spec(db, spec, department_id)
        for key, spec in specs.items()
    }
    for key in ("employee_one", "employee_two"):
        existing_employee = accounts[key]
        manager = accounts["manager"]
        if existing_employee is not None and (
            manager is None or existing_employee.manager_id != manager.id
        ):
            raise RuntimeError(
                f"Existing demo account {key} has a conflicting manager assignment; "
                "it was not changed."
            )
    if accounts["manager"] is not None and accounts["manager"].manager_id is not None:
        raise RuntimeError("The demo manager has an unexpected manager assignment.")

    missing_keys = [key for key, user in accounts.items() if user is None]
    passwords = _load_or_create_passwords(missing_keys)
    if accounts["admin"] is None:
        active_admin = db.scalar(
            select(User)
            .where(
                User.role == UserRole.ADMIN.value,
                User.is_active.is_(True),
            )
            .order_by(User.id)
            .limit(1)
        )
        any_admin = db.scalar(
            select(User.id).where(User.role == UserRole.ADMIN.value).limit(1)
        )
        admin_payload = _create_payload(
            specs["admin"],
            department_id,
            None,
            passwords["admin"],
        )
        if active_admin is not None:
            accounts["admin"] = admin_users.create_user(
                db,
                active_admin,
                admin_payload,
            )
        elif any_admin is not None:
            raise RuntimeError(
                "An inactive administrator exists and no active administrator can "
                "authorize demo-account creation."
            )
        else:
            accounts["admin"] = create_initial_admin(db, admin_payload)

    admin = accounts["admin"]
    assert admin is not None
    if accounts["manager"] is None:
        accounts["manager"] = admin_users.create_user(
            db,
            admin,
            _create_payload(
                specs["manager"],
                department_id,
                None,
                passwords["manager"],
            ),
        )

    manager = accounts["manager"]
    assert manager is not None
    for key in ("employee_one", "employee_two"):
        if accounts[key] is None:
            accounts[key] = admin_users.create_user(
                db,
                admin,
                _create_payload(
                    specs[key],
                    department_id,
                    manager.id,
                    passwords[key],
                ),
            )

    complete_accounts = {
        key: user
        for key, user in accounts.items()
        if user is not None
    }
    if len(complete_accounts) != len(ACCOUNTS):
        raise RuntimeError("Demo account provisioning did not complete.")
    return complete_accounts


def _pdf_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_demo_receipt_pdf(
    *,
    vendor: str,
    transaction_date: date,
    amount: Decimal,
    tax_amount: Decimal,
) -> bytes:
    """Build a minimal itemized fictional PDF receipt without OCR assertions."""
    subtotal = amount - tax_amount
    lines = (
        "FICTIONAL DEMONSTRATION ONLY",
        "NOT VALID FOR PAYMENT OR REIMBURSEMENT",
        vendor,
        "Itemized sample purchase",
        f"Subtotal USD {subtotal:.2f}",
        f"Tax USD {tax_amount:.2f}",
        f"TOTAL USD {amount:.2f}",
        f"Transaction date {transaction_date.isoformat()}",
        "No real merchant, card, or transaction is represented.",
    )
    commands = ["BT", "/F1 11 Tf", "14 TL", "72 740 Td"]
    for index, line in enumerate(lines):
        if index:
            commands.append("T*")
        commands.append(f"({_pdf_escape(line)}) Tj")
    commands.append("ET")
    stream = ("\n".join(commands) + "\n").encode("ascii")

    objects = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length "
        + str(len(stream)).encode("ascii")
        + b" >>\nstream\n"
        + stream
        + b"endstream",
    )
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for object_number, object_body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(
            f"{object_number} 0 obj\n".encode("ascii")
            + object_body
            + b"\nendobj\n"
        )
    xref_offset = len(pdf)
    pdf.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n"
        + str(xref_offset).encode("ascii")
        + b"\n%%EOF\n"
    )
    return bytes(pdf)


def _stored_receipt_for_cleanup(
    db: Session,
    expense_id: UUID,
    settings: Settings,
) -> StoredReceipt:
    receipt = db.scalar(
        select(Receipt).where(Receipt.expense_id == expense_id).order_by(Receipt.id)
    )
    if receipt is None:
        raise RuntimeError("Receipt upload returned without persisted metadata.")
    backend_root = Path(__file__).resolve().parents[1]
    storage_root = Path(settings.LOCAL_STORAGE_PATH).expanduser()
    if not storage_root.is_absolute():
        storage_root = backend_root / storage_root
    storage_root = storage_root.resolve()
    relative_path = Path(receipt.file_path)
    absolute_path = (storage_root / relative_path).resolve()
    expected_directory = (storage_root / "receipts").resolve()
    if (
        relative_path.parts[0:1] != ("receipts",)
        or absolute_path.parent != expected_directory
    ):
        raise RuntimeError("Receipt storage returned an unsafe local path.")
    return StoredReceipt(
        file_name=receipt.file_name,
        relative_path=receipt.file_path,
        absolute_path=absolute_path,
        mime_type=receipt.mime_type,
        file_hash=receipt.file_hash,
    )


def _existing_scenario(
    db: Session,
    scenario: Scenario,
    employee: User,
    event_id: UUID,
) -> Optional[SeededScenario]:
    rows = list(
        db.execute(
            select(Expense, ExpenseClaim)
            .join(ExpenseClaim, ExpenseClaim.id == Expense.claim_id)
            .where(Expense.description == scenario.marker)
        )
    )
    if len(rows) > 1:
        raise RuntimeError(
            f"Multiple claims use the reserved demo scenario marker {scenario.key}."
        )
    if not rows:
        existing_claims = list(
            db.scalars(
                select(ExpenseClaim)
                .where(
                    ExpenseClaim.employee_id == employee.id,
                    ExpenseClaim.event_id == event_id,
                    ExpenseClaim.funding_type == FundingType.PERSONAL.value,
                    ExpenseClaim.currency == "USD",
                )
                .options(selectinload(ExpenseClaim.expenses))
            )
        )
        known_markers = {item.marker for item in SCENARIOS}
        conflicting_claim = any(
            not candidate.expenses
            or not any(
                expense.description in known_markers
                for expense in candidate.expenses
            )
            for candidate in existing_claims
        )
        if conflicting_claim:
            raise RuntimeError(
                f"A pre-existing claim conflicts with demo scenario {scenario.key}; "
                "it was not changed."
            )
        return None

    expense, claim = rows[0]
    if (
        claim.employee_id != employee.id
        or claim.event_id != event_id
        or claim.funding_type != FundingType.PERSONAL.value
        or claim.currency != "USD"
        or expense.category != scenario.category
        or expense.vendor_name != scenario.vendor
        or expense.amount != scenario.amount
        or expense.tax_amount != scenario.tax_amount
    ):
        raise RuntimeError(
            f"Existing demo scenario {scenario.key} differs from its expected data; "
            "it was not changed."
        )
    if db.scalar(
        select(Receipt.id).where(Receipt.expense_id == expense.id).limit(1)
    ) is None:
        raise RuntimeError(
            f"Existing demo scenario {scenario.key} has no receipt fixture; "
            "it was not modified."
        )
    run = db.scalar(
        select(VerificationRun)
        .where(VerificationRun.claim_id == claim.id)
        .order_by(VerificationRun.run_number.desc())
        .limit(1)
    )
    if run is None or run.results_json.get("overall_outcome") != scenario.expected_outcome.value:
        raise RuntimeError(
            f"Existing demo scenario {scenario.key} has no matching verification "
            "evidence; it was not modified."
        )
    return SeededScenario(
        key=scenario.key,
        employee_id=employee.id,
        claim_id=claim.id,
        expense_id=expense.id,
        outcome=scenario.expected_outcome,
    )


def _seed_scenario(
    engine: Engine,
    settings: Settings,
    scenario: Scenario,
    employee: User,
    event_id: UUID,
) -> SeededScenario:
    factory = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    connection = engine.connect()
    transaction = connection.begin()
    db = factory(bind=connection)
    generated_receipts: list[StoredReceipt] = []
    try:
        existing = _existing_scenario(db, scenario, employee, event_id)
        if existing is not None:
            db.rollback()
            transaction.rollback()
            return existing

        claim = claim_service.create_claim(
            db,
            employee,
            ExpenseClaimCreate(
                event_id=event_id,
                funding_type=FundingType.PERSONAL,
                currency="USD",
            ),
        )
        db.expire_all()
        transaction_date = _utc_today()
        expense = expense_service.add_expense(
            db,
            employee,
            claim.id,
            ExpenseCreate(
                category=scenario.category,
                vendor_name=scenario.vendor,
                amount=scenario.amount,
                currency="USD",
                transaction_date=transaction_date,
                description=scenario.marker,
                payment_method="PERSONAL_CARD",
                tax_amount=scenario.tax_amount,
            ),
        )
        db.expire_all()
        receipt_pdf = build_demo_receipt_pdf(
            vendor=scenario.vendor,
            transaction_date=transaction_date,
            amount=scenario.amount,
            tax_amount=scenario.tax_amount,
        )
        upload = UploadFile(
            file=BytesIO(receipt_pdf),
            filename=f"{scenario.key}.pdf",
            headers=Headers({"content-type": "application/pdf"}),
        )
        asyncio.run(
            receipt_service.upload_receipt(
                db,
                employee,
                claim.id,
                expense.id,
                upload,
            )
        )
        generated_receipts.append(
            _stored_receipt_for_cleanup(db, expense.id, settings)
        )
        db.expire_all()

        claim_service.submit_claim(db, employee, claim.id)
        verification = verification_service.verify_claim(db, employee, claim.id)
        if verification.overall_outcome != scenario.expected_outcome.value:
            raise RuntimeError(
                f"Demo scenario {scenario.key} evaluated as "
                f"{verification.overall_outcome}, not "
                f"{scenario.expected_outcome.value}; its transaction was rolled back."
            )
        if scenario.route_to_manager:
            routed = claim_service.route_submitted_claim(db, employee, claim.id)
            if routed.status != ClaimStatus.PENDING_APPROVAL.value:
                raise RuntimeError(
                    f"Demo scenario {scenario.key} did not reach Manager review."
                )
        db.commit()
        transaction.commit()
        return SeededScenario(
            key=scenario.key,
            employee_id=employee.id,
            claim_id=claim.id,
            expense_id=expense.id,
            outcome=scenario.expected_outcome,
        )
    except Exception:
        db.rollback()
        if transaction.is_active:
            transaction.rollback()
        cleanup_failed = False
        for stored_receipt in generated_receipts:
            try:
                remove_stored_receipt(stored_receipt)
            except OSError:
                cleanup_failed = True
        if cleanup_failed:
            raise RuntimeError(
                "Scenario creation failed and a generated receipt file could not "
                "be removed."
            ) from None
        raise
    finally:
        db.close()
        connection.close()


def _verify_access(
    engine: Engine,
    settings: Settings,
    users: dict[str, User],
    scenarios: dict[str, SeededScenario],
) -> None:
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_db():
        session = factory()
        try:
            yield session
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    from app.main import create_app

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            employee_one_token = create_access_token(users["employee_one"].id, settings)
            employee_two_token = create_access_token(users["employee_two"].id, settings)
            manager_token = create_access_token(users["manager"].id, settings)
            admin_token = create_access_token(users["admin"].id, settings)

            own_claim = client.get(
                f"/api/v1/expense-claims/{scenarios['approval-eligible'].claim_id}",
                headers={"Authorization": f"Bearer {employee_one_token}"},
            )
            employee_two_own_claim = client.get(
                f"/api/v1/expense-claims/{scenarios['policy-failure'].claim_id}",
                headers={"Authorization": f"Bearer {employee_two_token}"},
            )
            other_employee_claim = client.get(
                f"/api/v1/expense-claims/{scenarios['policy-failure'].claim_id}",
                headers={"Authorization": f"Bearer {employee_one_token}"},
            )
            employee_pending = client.get(
                "/api/v1/approvals/pending",
                headers={"Authorization": f"Bearer {employee_one_token}"},
            )
            admin_pending = client.get(
                "/api/v1/approvals/pending",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            manager_pending = client.get(
                "/api/v1/approvals/pending",
                headers={"Authorization": f"Bearer {manager_token}"},
            )
            unassigned_review = client.get(
                f"/api/v1/approvals/{scenarios['policy-failure'].claim_id}",
                headers={"Authorization": f"Bearer {manager_token}"},
            )
    finally:
        app.dependency_overrides.clear()

    if (
        own_claim.status_code != 200
        or employee_two_own_claim.status_code != 200
        or other_employee_claim.status_code != 404
        or employee_pending.status_code != 403
        or admin_pending.status_code != 403
        or manager_pending.status_code != 200
        or unassigned_review.status_code != 404
    ):
        raise RuntimeError(
            "Seeded employee isolation or Manager assignment access checks failed."
        )
    pending_claim_ids = {
        item["claim_id"]
        for item in manager_pending.json()
    }
    expected_pending = {
        str(scenarios["approval-eligible"].claim_id),
        str(scenarios["manual-review"].claim_id),
    }
    if not expected_pending.issubset(pending_claim_ids):
        raise RuntimeError(
            "The assigned Manager review tasks were not returned by the API."
        )


def _verify_saved_data(
    runtime_engine: Engine,
    migration_engine: Engine,
    settings: Settings,
    users: dict[str, User],
    scenarios: dict[str, SeededScenario],
    event_id: UUID,
) -> None:
    with Session(runtime_engine) as db:
        demo_users = list(
            db.scalars(
                select(User).where(
                    func.lower(User.email).in_(
                        [spec.email.casefold() for spec in ACCOUNTS]
                    )
                )
            )
        )
        if len(demo_users) != 4 or {
            user.role for user in demo_users
        } != {
            UserRole.ADMIN.value,
            UserRole.MANAGER.value,
            UserRole.EMPLOYEE.value,
        }:
            raise RuntimeError("The four expected demo accounts were not persisted.")
        if any(
            users[key].manager_id != users["manager"].id
            for key in ("employee_one", "employee_two")
        ):
            raise RuntimeError("Demo employee-to-manager assignments are incomplete.")

        for scenario in SCENARIOS:
            seeded = scenarios[scenario.key]
            claim = db.scalar(
                select(ExpenseClaim)
                .where(ExpenseClaim.id == seeded.claim_id)
                .options(
                    selectinload(ExpenseClaim.expenses)
                    .selectinload(Expense.receipts)
                )
            )
            if (
                claim is None
                or claim.employee_id != seeded.employee_id
                or claim.event_id != event_id
                or len(claim.expenses) != 1
                or len(claim.expenses[0].receipts) != 1
            ):
                raise RuntimeError(
                    f"Demo scenario {scenario.key} was not persisted correctly."
                )
            run = db.scalar(
                select(VerificationRun)
                .where(VerificationRun.claim_id == claim.id)
                .order_by(VerificationRun.run_number.desc())
                .limit(1)
            )
            if (
                run is None
                or run.results_json.get("overall_outcome")
                != scenario.expected_outcome.value
            ):
                raise RuntimeError(
                    f"Demo scenario {scenario.key} lacks expected verification evidence."
                )
        eligible = db.get(ExpenseClaim, scenarios["approval-eligible"].claim_id)
        manual = db.get(ExpenseClaim, scenarios["manual-review"].claim_id)
        failed = db.get(ExpenseClaim, scenarios["policy-failure"].claim_id)
        if (
            eligible is None
            or manual is None
            or failed is None
            or eligible.status != ClaimStatus.PENDING_APPROVAL.value
            or manual.status != ClaimStatus.PENDING_APPROVAL.value
            or failed.status != ClaimStatus.SUBMITTED.value
        ):
            raise RuntimeError(
                "Demo workflow states differ from their expected human-review states."
            )

    with Session(migration_engine) as setup_db:
        participants = list(
            setup_db.scalars(
                select(EventParticipant).where(EventParticipant.event_id == event_id)
            )
        )
        if len(participants) != 4:
            raise RuntimeError("The demo event does not have all four participants.")
        policy = setup_db.scalar(
            select(Policy)
            .where(func.lower(Policy.policy_name) == DEMO_POLICY_NAME.casefold())
            .options(
                joinedload(Policy.versions).selectinload(PolicyVersion.rules)
            )
        )
        if policy is None or len(policy.versions) != 1:
            raise RuntimeError("The fictional demo policy was not persisted.")
        parse_policy_rules(policy.versions[0].rules)
        for scenario in SCENARIOS:
            seeded = scenarios[scenario.key]
            extraction_rows = list(
                setup_db.scalars(
                    select(ExtractionResult)
                    .join(Receipt, Receipt.id == ExtractionResult.receipt_id)
                    .where(Receipt.expense_id == seeded.expense_id)
                )
            )
            if len(extraction_rows) != 1:
                raise RuntimeError(
                    f"Demo scenario {scenario.key} lacks exactly one receipt "
                    "processing record."
                )
            extraction = extraction_rows[0]
            if extraction.engine_name == "manual-review" and (
                extraction.raw_text is not None
                or extraction.extracted_data.get("merchant_name") is not None
                or extraction.extracted_data.get("transaction_date") is not None
                or extraction.extracted_data.get("total_amount") is not None
                or extraction.extracted_data.get("confidence_score") is not None
            ):
                raise RuntimeError(
                    "The manual-review receipt fallback contains unverified "
                    "extraction values."
                )

    response = query_policy("What is the meal limit per person?")
    if (
        response.insufficient_evidence
        or not response.is_demo_policy
        or not response.passages
        or response.passages[0].section_id != "MEAL-001"
    ):
        raise RuntimeError("Policy Assistant retrieval did not return the demo policy.")
    _verify_access(runtime_engine, settings, users, scenarios)


def seed_demo() -> tuple[dict[str, User], dict[str, SeededScenario]]:
    settings = get_settings()
    runtime_engine = _verified_engine(
        settings.DATABASE_URL,
        expected_database="resolveai_db",
        expected_role="resolveai_app",
        label="Runtime",
    )
    migration_engine = _verified_engine(
        settings.ALEMBIC_DATABASE_URL,
        expected_database="resolveai_db",
        expected_role="resolveai_migrator",
        label="Migration",
    )
    try:
        _verify_schema(migration_engine)

        with Session(migration_engine) as migration_db, migration_db.begin():
            department_id = _ensure_department(migration_db)

        runtime_factory = sessionmaker(
            bind=runtime_engine,
            autoflush=False,
            expire_on_commit=False,
        )
        with runtime_factory() as runtime_db:
            users = _ensure_accounts(runtime_db, department_id)

        with Session(migration_engine) as migration_db, migration_db.begin():
            ensure_demo_policy(migration_db)
            event_id = _ensure_event(migration_db, users["admin"])
            _ensure_event_participants(migration_db, event_id, users)

        scenarios = {
            scenario.key: _seed_scenario(
                migration_engine,
                settings,
                scenario,
                users[scenario.employee_key],
                event_id,
            )
            for scenario in SCENARIOS
        }
        _verify_saved_data(
            runtime_engine,
            migration_engine,
            settings,
            users,
            scenarios,
            event_id,
        )
        return users, scenarios
    finally:
        migration_engine.dispose()
        runtime_engine.dispose()


def main() -> None:
    _, scenarios = seed_demo()
    print("Fictional ResolveAI demo dataset is ready.")
    for spec in ACCOUNTS:
        print(f"{spec.role}: {spec.email}")
    for scenario in SCENARIOS:
        seeded = scenarios[scenario.key]
        print(
            f"{scenario.key}: outcome={seeded.outcome.value}, "
            f"claim_id={seeded.claim_id}"
        )
    if _CREDENTIALS_PATH.exists():
        print(f"Local-only credentials are stored at: {_CREDENTIALS_PATH}")


if __name__ == "__main__":
    main()
