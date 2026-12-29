# ResolveAI Fictional Demo Walkthrough

This walkthrough uses fictional local accounts and data only. Do not use
real receipts, employee records, or payment information.

## Local setup

1. Configure `backend/.env` with separate runtime, migration, and test
   connection placeholders as described in the root [README](../README.md).
2. Confirm PostgreSQL databases and restricted roles are provisioned through
   the authorized local setup process. Do not use a superuser for the
   application.
3. From `backend`, run:

   ```powershell
   .\.venv\Scripts\python.exe -m scripts.seed_demo
   ```

   The seed preflights both database identities and migration state, creates
   accounts through the runtime user-provisioning path, and uses the authorized
   migration connection for policy and demo fixtures. It checks policy
   retrieval and is idempotent. It does not print passwords or replace
   unrelated user data.
4. Read generated passwords only from the local, ignored, access-restricted
   `backend/storage/demo-credentials.json`. Never commit or share that file.
5. Start the backend and frontend using the root README commands. Sign in at
   `http://127.0.0.1:5173`.

## Fictional accounts

| Account | Email | Role |
|---|---|---|
| Avery Example | `admin.demo@example.com` | ADMIN |
| Morgan Example | `manager.demo@example.com` | MANAGER |
| Casey Example | `employee.one.demo@example.com` | EMPLOYEE |
| Taylor Example | `employee.two.demo@example.com` | EMPLOYEE |

The employees are associated with the active demo Manager. Passwords are
generated locally and are not documented here.

## Fresh seed scenarios

- **Approval-eligible:** a fictional USD 42.50 meal within the demo meal cap.
  The seed verifies it as `PASS` and routes it to the assigned Manager.
- **Policy failure:** a fictional meal above the demo cap. It fails the
  deterministic rule and is not automatically routed for approval.
- **Manual review:** a fictional taxi expense with a `NEEDS_REVIEW` result.
  Manual review is not OCR evidence and does not itself decide the claim.
- **Receipt handling:** any seeded receipt is processed through the existing
  upload path. With OCR unavailable, the API records its manual-review
  fallback; it does not fabricate extracted text.
- **Policy Assistant:** ask “What is the maximum meal expense?” to see the
  cited fictional passage. An unrelated question should return insufficient
  evidence.

## Employee walkthrough

1. Sign in as Casey or Taylor and verify the dashboard lists only that
   employee's claims.
2. In a fresh local demo dataset, open an eligible claim to inspect the
   expense, receipt metadata, and verification evidence.
3. Use the Policy Assistant to retrieve a cited passage.
4. Follow the claim's available submission/verification actions. Do not submit
   an ineligible claim as if it passed.
5. In claim details, review the current status and append-only workflow
   history. A Manager decision/comment is visible to the employee.

## Manager walkthrough

1. Sign in as Morgan Example and open **Manager reviews**.
2. In a fresh dataset, inspect the assigned pending task and verify the
   employee, expenses, receipt review status, verification findings, and
   history before deciding.
3. Enter a meaningful comment before choosing **Approve Manager stage**,
   **Reject claim**, or **Request clarification**. A decision is a human action
   and is persisted once; do not repeat a completed decision.
4. A Manager approval leaves the claim `PENDING_APPROVAL`. It is not final
   Finance approval or payment.

## Current local database snapshot

The Phase 4 walkthrough already made the one-time Manager decisions in the
current local runtime. The queue therefore currently has no pending tasks.
Read-only validation confirmed:

- Casey sees a Manager-approved Phase 3 claim that remains
  `PENDING_APPROVAL`, plus a separate `REJECTED` claim.
- Taylor sees a `NEEDS_CLARIFICATION` claim and the Manager's comment.
- Manager review history contains one decision for each of those claims, with
  the corresponding persisted decision/audit history.
- Employee access to another employee's claim returns 404; an employee calling
  the Manager queue returns 403.

The idempotent seed does not reset these decisions. Do not reset the runtime
database or make another decision on these records. To demonstrate a new
pending queue, use a separately provisioned fresh local demo database through
the approved setup process.

## Limits

All accounts, claims, expenses, receipts, and policy evidence are fictional.
Receipts require manual review; policy retrieval is local TF-IDF/cosine;
verification is deterministic and demo-only; Manager approval is not final
Finance approval; no reimbursement/payment or production deployment is
included.
