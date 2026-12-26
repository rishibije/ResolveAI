"""Live PostgreSQL integration tests for Group 4 (`policies`, `policy_versions`, `policy_rules`).

Runs inside an isolated temporary schema in `resolveai_test_db` with per-test
transaction rollback. Never touches `resolveai_db` and never prints credentials.
"""

from __future__ import annotations

from datetime import date, timezone
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Policy,
    PolicyRule,
    PolicyRuleSeverity,
    PolicyVersion,
    PolicyVersionStatus,
)


def _constraint_name(exc_info: pytest.ExceptionInfo[IntegrityError]) -> str:
    diag = getattr(exc_info.value.orig, "diag", None)
    return getattr(diag, "constraint_name", None) or ""


def _seed_policy(
    session: Session,
    *,
    name: str = "ResolveAI Master Expense Policy",
    is_active: bool = True,
) -> Policy:
    policy = Policy(policy_name=name, is_active=is_active)
    session.add(policy)
    session.flush()
    return policy


def _seed_version(
    session: Session,
    policy: Policy,
    *,
    version_number: int = 1,
    document_path: str = "policies/master-v1.pdf",
    effective_from: date = date(2026, 1, 1),
    effective_to: date | None = None,
    status: str = PolicyVersionStatus.DRAFT.value,
) -> PolicyVersion:
    pv = PolicyVersion(
        policy_id=policy.id,
        version_number=version_number,
        document_path=document_path,
        effective_from=effective_from,
        effective_to=effective_to,
        status=status,
    )
    session.add(pv)
    session.flush()
    return pv


# ---------------------------------------------------------------------------
# Policy constraints (MVP single active master policy)
# ---------------------------------------------------------------------------


def test_policy_name_case_insensitive_unique(pg_session: Session) -> None:
    _seed_policy(pg_session, name="ResolveAI Master Expense Policy", is_active=True)

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_policy(pg_session, name="resolveai master expense policy", is_active=False)
    assert _constraint_name(exc_info) == "uq_policies_name_lower"


def test_policy_single_active_master_enforced(pg_session: Session) -> None:
    _seed_policy(pg_session, name="Master Policy 2026", is_active=True)

    # Inactive historical policies are allowed
    archived = _seed_policy(pg_session, name="Legacy Policy 2024", is_active=False)
    assert archived.is_active is False

    # Second active policy must fail partial unique index
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_policy(pg_session, name="Second Active Policy", is_active=True)
    assert _constraint_name(exc_info) == "uq_policies_single_active"


# ---------------------------------------------------------------------------
# PolicyVersion constraints & historical version preservation
# ---------------------------------------------------------------------------


def test_policy_version_uniqueness_and_positive_number(pg_session: Session) -> None:
    policy = _seed_policy(pg_session)
    _seed_version(pg_session, policy, version_number=1, status=PolicyVersionStatus.DRAFT.value)

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_version(pg_session, policy, version_number=1, status=PolicyVersionStatus.DRAFT.value)
    assert _constraint_name(exc_info) == "uq_policy_versions_policy_id_version_number"

    for bad_num in (0, -1):
        with pg_session.begin_nested():
            with pytest.raises(IntegrityError) as exc_info:
                _seed_version(pg_session, policy, version_number=bad_num, status=PolicyVersionStatus.DRAFT.value)
        assert _constraint_name(exc_info) == "ck_policy_versions_version_number_positive"


def test_policy_version_effective_window_and_status_constraints(pg_session: Session) -> None:
    policy = _seed_policy(pg_session)

    # Same-day window allowed
    same_day = _seed_version(
        pg_session,
        policy,
        version_number=1,
        effective_from=date(2026, 3, 1),
        effective_to=date(2026, 3, 1),
        status=PolicyVersionStatus.ARCHIVED.value,
    )
    assert same_day.id is not None

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_version(
                pg_session,
                policy,
                version_number=2,
                effective_from=date(2026, 3, 10),
                effective_to=date(2026, 3, 9),
                status=PolicyVersionStatus.DRAFT.value,
            )
    assert _constraint_name(exc_info) == "ck_policy_versions_effective_to_gte_effective_from"

    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_version(pg_session, policy, version_number=3, status="PUBLISHED")
    assert _constraint_name(exc_info) == "ck_policy_versions_status_valid"


def test_policy_version_single_active_and_history_coexistence(pg_session: Session) -> None:
    policy = _seed_policy(pg_session)

    v1 = _seed_version(
        pg_session,
        policy,
        version_number=1,
        effective_from=date(2025, 1, 1),
        effective_to=date(2025, 12, 31),
        status=PolicyVersionStatus.SUPERSEDED.value,
    )
    v2 = _seed_version(
        pg_session,
        policy,
        version_number=2,
        effective_from=date(2026, 1, 1),
        effective_to=None,
        status=PolicyVersionStatus.ACTIVE.value,
    )
    v3 = _seed_version(
        pg_session,
        policy,
        version_number=3,
        effective_from=date(2027, 1, 1),
        effective_to=None,
        status=PolicyVersionStatus.DRAFT.value,
    )
    pg_session.refresh(policy)
    assert {v.version_number for v in policy.versions} == {1, 2, 3}
    assert v1.status == "SUPERSEDED" and v2.status == "ACTIVE" and v3.status == "DRAFT"

    # A second ACTIVE version on the same policy must fail
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            _seed_version(
                pg_session,
                policy,
                version_number=4,
                effective_from=date(2026, 6, 1),
                status=PolicyVersionStatus.ACTIVE.value,
            )
    assert _constraint_name(exc_info) == "uq_policy_versions_single_active"


# ---------------------------------------------------------------------------
# PolicyRule constraints & deterministic JSONB payloads
# ---------------------------------------------------------------------------


def test_policy_rule_uniqueness_jsonb_not_null_and_severity(pg_session: Session) -> None:
    policy = _seed_policy(pg_session)
    v1 = _seed_version(pg_session, policy, version_number=1, status=PolicyVersionStatus.SUPERSEDED.value)
    v2 = _seed_version(pg_session, policy, version_number=2, status=PolicyVersionStatus.ACTIVE.value)

    condition = {"max_amount": "5000.00", "currency": "INR", "requires_receipt": True}
    r1 = PolicyRule(
        policy_version_id=v1.id,
        rule_code="HOTEL_CAP",
        category="ACCOMMODATION",
        condition_json=condition,
        severity=PolicyRuleSeverity.ERROR.value,
        description="Old hotel cap.",
    )
    # Same rule_code allowed in a DIFFERENT policy version (preserves history)
    r2 = PolicyRule(
        policy_version_id=v2.id,
        rule_code="HOTEL_CAP",
        category="ACCOMMODATION",
        condition_json={"max_amount": "6000.00", "currency": "INR", "requires_receipt": True},
        severity=PolicyRuleSeverity.ERROR.value,
        description="Updated hotel cap.",
    )
    # Claim-wide rule with NULL category allowed
    r3 = PolicyRule(
        policy_version_id=v2.id,
        rule_code="FINANCE_APPROVAL_THRESHOLD",
        category=None,
        condition_json={"min_claim_total": "10000.00", "require_stage": "FINANCE"},
        severity=PolicyRuleSeverity.INFO.value,
        description="Require Finance approval above INR 10,000.",
    )
    pg_session.add_all([r1, r2, r3])
    pg_session.flush()
    pg_session.refresh(r1)
    assert r1.condition_json == condition

    # Duplicate rule_code within the SAME policy version must fail
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                PolicyRule(
                    policy_version_id=v2.id,
                    rule_code="HOTEL_CAP",
                    category="ACCOMMODATION",
                    condition_json={},
                    severity=PolicyRuleSeverity.WARNING.value,
                    description="Duplicate.",
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "uq_policy_rules_policy_version_id_rule_code"

    # Python None on condition_json must fail NOT NULL (not become JSON 'null')
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError):
            pg_session.add(
                PolicyRule(
                    policy_version_id=v2.id,
                    rule_code="NULL_JSON",
                    category=None,
                    condition_json=None,  # type: ignore[arg-type]
                    severity=PolicyRuleSeverity.INFO.value,
                    description="Invalid null JSONB.",
                )
            )
            pg_session.flush()

    # Invalid severity (e.g., exception severity 'HIGH' instead of rule severity 'ERROR') rejected
    with pg_session.begin_nested():
        with pytest.raises(IntegrityError) as exc_info:
            pg_session.add(
                PolicyRule(
                    policy_version_id=v2.id,
                    rule_code="BAD_SEV",
                    category=None,
                    condition_json={},
                    severity="HIGH",
                    description="Wrong enum set.",
                )
            )
            pg_session.flush()
    assert _constraint_name(exc_info) == "ck_policy_rules_severity_valid"


# ---------------------------------------------------------------------------
# Foreign-key ON DELETE RESTRICT & server defaults
# ---------------------------------------------------------------------------


def test_fk_delete_behaviors_restricted(pg_session: Session) -> None:
    policy = _seed_policy(pg_session)
    pv = _seed_version(pg_session, policy, version_number=1, status=PolicyVersionStatus.DRAFT.value)
    pg_session.add(
        PolicyRule(
            policy_version_id=pv.id,
            rule_code="RECEIPT_REQUIRED",
            category=None,
            condition_json={"required": True},
            severity=PolicyRuleSeverity.WARNING.value,
            description="Receipts are required for reimbursement.",
        )
    )
    pg_session.flush()

    with pytest.raises(IntegrityError) as exc_info:
        with pg_session.begin_nested():
            pg_session.execute(text("DELETE FROM policies WHERE id = :id"), {"id": policy.id})
    assert _constraint_name(exc_info) == "fk_policy_versions_policy_id_policies"

    with pytest.raises(IntegrityError) as exc_info:
        with pg_session.begin_nested():
            pg_session.execute(text("DELETE FROM policy_versions WHERE id = :id"), {"id": pv.id})
    assert _constraint_name(exc_info) == "fk_policy_rules_policy_version_id_policy_versions"


def test_server_defaults_gen_random_uuid_is_active_and_utc_updated_at(pg_session: Session) -> None:
    row = pg_session.execute(
        text(
            "INSERT INTO policies (policy_name) VALUES ('Default Test Policy') "
            "RETURNING id, is_active, updated_at"
        )
    ).one()
    assert isinstance(row.id, uuid.UUID)
    assert row.is_active is True
    assert row.updated_at.tzinfo is not None
    assert row.updated_at.utcoffset() == timezone.utc.utcoffset(row.updated_at)
