"""database_hardening

Revision ID: de8e120f5857
Revises: c35f18eec32c
Create Date: 2026-12-26 23:34:50.844000

"""
from typing import Sequence, Union

from alembic import op


revision: str = "de8e120f5857"
down_revision: Union[str, None] = "c35f18eec32c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION resolveai_set_updated_at()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            NEW.updated_at = NOW();
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE FUNCTION resolveai_reject_append_only_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME
                USING ERRCODE = '55000';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE FUNCTION resolveai_prevent_claim_employee_change()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF NEW.employee_id IS DISTINCT FROM OLD.employee_id THEN
                RAISE EXCEPTION 'expense claim ownership is immutable'
                    USING ERRCODE = '55000';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE FUNCTION resolveai_prevent_self_approval()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            claim_employee_id uuid;
        BEGIN
            SELECT employee_id
              INTO claim_employee_id
              FROM expense_claims
             WHERE id = NEW.claim_id;

            IF FOUND AND claim_employee_id = NEW.approver_id THEN
                RAISE EXCEPTION 'claim employees cannot approve their own claims'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE FUNCTION resolveai_enforce_policy_version_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'policy versions cannot be deleted'
                    USING ERRCODE = '55000';
            END IF;

            IF OLD.status = 'DRAFT' THEN
                IF NEW.status NOT IN ('DRAFT', 'ACTIVE') THEN
                    RAISE EXCEPTION 'invalid policy version lifecycle transition: % to %',
                        OLD.status, NEW.status
                        USING ERRCODE = '23514';
                END IF;
                RETURN NEW;
            END IF;

            IF NEW.id IS DISTINCT FROM OLD.id
                OR NEW.policy_id IS DISTINCT FROM OLD.policy_id
                OR NEW.version_number IS DISTINCT FROM OLD.version_number
                OR NEW.document_path IS DISTINCT FROM OLD.document_path
                OR NEW.effective_from IS DISTINCT FROM OLD.effective_from THEN
                RAISE EXCEPTION 'published policy version content is immutable'
                    USING ERRCODE = '55000';
            END IF;

            IF NEW.status IS DISTINCT FROM OLD.status
                AND NOT (
                    (OLD.status = 'ACTIVE' AND NEW.status = 'SUPERSEDED')
                    OR (OLD.status = 'SUPERSEDED' AND NEW.status = 'ARCHIVED')
                ) THEN
                RAISE EXCEPTION 'invalid policy version lifecycle transition: % to %',
                    OLD.status, NEW.status
                    USING ERRCODE = '23514';
            END IF;

            IF NEW.effective_to IS DISTINCT FROM OLD.effective_to
                AND NOT (
                    OLD.status = 'ACTIVE'
                    AND OLD.effective_to IS NULL
                    AND NEW.effective_to IS NOT NULL
                ) THEN
                RAISE EXCEPTION 'only an active policy version may be closed'
                    USING ERRCODE = '55000';
            END IF;

            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE FUNCTION resolveai_enforce_draft_policy_rules()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            parent_ids uuid[];
            parent_row record;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                parent_ids := ARRAY[NEW.policy_version_id];
            ELSIF TG_OP = 'DELETE' THEN
                parent_ids := ARRAY[OLD.policy_version_id];
            ELSE
                parent_ids := ARRAY[OLD.policy_version_id, NEW.policy_version_id];
            END IF;

            FOR parent_row IN
                SELECT id, status
                  FROM policy_versions
                 WHERE id = ANY(parent_ids)
                 ORDER BY id
                   FOR UPDATE
            LOOP
                IF parent_row.status <> 'DRAFT' THEN
                    RAISE EXCEPTION 'policy rules may only change while their version is DRAFT'
                        USING ERRCODE = '55000';
                END IF;
            END LOOP;

            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )

    for table_name in (
        "users",
        "events",
        "expense_claims",
        "expenses",
        "receipts",
        "policies",
        "policy_versions",
        "exceptions",
        "approvals",
        "employee_advances",
        "reimbursements",
    ):
        op.execute(
            f"""
            CREATE TRIGGER trg_{table_name}_updated_at
            BEFORE UPDATE ON {table_name}
            FOR EACH ROW
            EXECUTE FUNCTION resolveai_set_updated_at();
            """
        )

    for table_name in (
        "audit_logs",
        "approval_history",
        "extraction_results",
        "advance_transactions",
        "verification_runs",
    ):
        op.execute(
            f"""
            CREATE TRIGGER trg_{table_name}_append_only
            BEFORE UPDATE OR DELETE ON {table_name}
            FOR EACH ROW
            EXECUTE FUNCTION resolveai_reject_append_only_mutation();
            """
        )

    op.execute(
        """
        CREATE TRIGGER trg_expense_claims_employee_immutable
        BEFORE UPDATE OF employee_id ON expense_claims
        FOR EACH ROW
        EXECUTE FUNCTION resolveai_prevent_claim_employee_change();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_approvals_no_self_approval
        BEFORE INSERT OR UPDATE OF approver_id, claim_id ON approvals
        FOR EACH ROW
        EXECUTE FUNCTION resolveai_prevent_self_approval();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_policy_versions_lifecycle
        BEFORE UPDATE OR DELETE ON policy_versions
        FOR EACH ROW
        EXECUTE FUNCTION resolveai_enforce_policy_version_lifecycle();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_policy_rules_draft_only
        BEFORE INSERT OR UPDATE OR DELETE ON policy_rules
        FOR EACH ROW
        EXECUTE FUNCTION resolveai_enforce_draft_policy_rules();
        """
    )


def downgrade() -> None:
    for table_name in (
        "users",
        "events",
        "expense_claims",
        "expenses",
        "receipts",
        "policies",
        "policy_versions",
        "exceptions",
        "approvals",
        "employee_advances",
        "reimbursements",
    ):
        op.execute(f"DROP TRIGGER trg_{table_name}_updated_at ON {table_name}")

    for table_name in (
        "audit_logs",
        "approval_history",
        "extraction_results",
        "advance_transactions",
        "verification_runs",
    ):
        op.execute(f"DROP TRIGGER trg_{table_name}_append_only ON {table_name}")

    op.execute(
        "DROP TRIGGER trg_expense_claims_employee_immutable ON expense_claims"
    )
    op.execute("DROP TRIGGER trg_approvals_no_self_approval ON approvals")
    op.execute("DROP TRIGGER trg_policy_versions_lifecycle ON policy_versions")
    op.execute("DROP TRIGGER trg_policy_rules_draft_only ON policy_rules")

    for function_name in (
        "resolveai_set_updated_at",
        "resolveai_reject_append_only_mutation",
        "resolveai_prevent_claim_employee_change",
        "resolveai_prevent_self_approval",
        "resolveai_enforce_policy_version_lifecycle",
        "resolveai_enforce_draft_policy_rules",
    ):
        op.execute(f"DROP FUNCTION {function_name}()")
