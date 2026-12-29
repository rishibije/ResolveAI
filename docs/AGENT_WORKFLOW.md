# ResolveAI Agent and Expense Workflow

> **Status:** Mixed implementation and proposal. Receipt upload with a manual
> OCR fallback, fictional-policy retrieval and deterministic verification, and
> an authenticated Manager review/clarification workflow are implemented.
> Automated OCR, approved-policy verification, Finance-stage approval,
> LangGraph, and settlement remain unimplemented.

## 1. Governance principles

1. PostgreSQL models and [DATABASE_DESIGN.md](./DATABASE_DESIGN.md) define
   persisted data and hard constraints.
2. Deterministic Python services own authoritative eligibility, policy checks,
   currency validation, financial arithmetic, state transitions, and
   authorization.
3. OCR/LLM components return untrusted candidate information. They cannot
   write binding financial decisions.
4. Every approval, partial approval, rejection, or exception waiver is a human
   action by an authorized reviewer.
5. Workflow actions that mutate records run transactionally and emit the
   required audit/history records in the same transaction.
6. Each approval points to the exact verification run used for that decision.

## 2. Proposed end-to-end workflow

### Step 1: Draft creation and employee confirmation

- An authenticated employee creates a `DRAFT` claim. The server assigns the
  owner from the identity context; ownership cannot be changed later.
- Validate the funding type and event relationship:
  - `COMPANY_ADVANCE` requires an event.
  - `PERSONAL` can be event-linked or standalone.
  - Different funding types use separate claims.
- Validate the claim currency as an uppercase ISO-style three-letter code.
- The employee creates expense rows under the claim. Each expense has a positive
  tax-inclusive amount and must use the claim currency.
- Employees may edit expense details only in the database-designated editable
  states (`DRAFT` or `NEEDS_CLARIFICATION`). Reviewer outcome fields are not
  employee-controlled.

### Step 2: Receipt intake (implemented); OCR (future)

1. Accept a receipt only through an authenticated, authorized claim/expense
   context.
2. Validate file size, declared MIME type, and file signature. Generate an
   opaque storage key; keep the binary outside PostgreSQL and outside the
   webroot.
3. Compute a lowercase SHA-256 digest and store receipt metadata. Do not use a
   user filename as a storage path.
4. Check for matching hashes. A match is a verification signal, not proof of
   fraud. Do not disclose another employee's identity, claim number, vendor, or
   file details to an employee.
5. Run PaddleOCR as a candidate-extraction step. Preserve raw extraction
   provenance in `extraction_results`; do not overwrite employee-confirmed
   expense values with OCR output.
6. Present uncertain values to the employee for correction. The employee
   confirms structured expense data before it is treated as authoritative.

Receipt upload is implemented with a manual-review OCR fallback. No local OCR
engine or model is configured, so receipt text is not currently extracted.

### Step 3: Policy retrieval (fictional demo implementation)

- `POST /api/v1/policies/query` retrieves from a fictional, versioned sample
  document using an in-process TF-IDF/cosine index implemented with the Python
  standard library.
- Ingestion preserves deterministic chunk IDs, source document, version,
  section ID/title, and page. Repeating the same source/version is idempotent;
  changing its contents without changing its version is rejected.
- Responses return exact excerpts, citations, and relevance scores. No LLM is
  used; unsupported questions return explicit insufficient evidence.
- The policy document is fictional and is not approved company policy. The
  verified local runtime contains one demo policy, one version, and six
  deterministic rules. Policy Assistant retrieval uses the local sample
  document; verification separately reads the seeded database rule catalog.
- Retrieved passages are contextual evidence, not executable policy
  instructions. The separate deterministic verifier is implemented only for
  a narrow, explicitly fictional demo rule set.

Approved-policy version selection, production corpus persistence, embeddings
or a vector database, and access controls remain future implementation choices.

### Step 4: Deterministic verification (fictional demo implementation)

`POST /api/v1/expense-claims/{claim_id}/verify` checks ownership, locks the
claim while assigning a monotonically increasing run number, and requires at
least one expense. It loads only the inactive `DRAFT` `DEMO-1.0` version and
validates its `condition_json` against the six supported rule IDs:

- `MEAL-001`: USD 50/person/meal, gross amount includes tax and tip.
- `HOTEL-001`: USD 250/room/night, compared before tax.
- `TRANSIT-001`: allow public transit and standard taxi/rideshare; reject
  premium vehicle services and ordinary commuting; review nonspecific modes.
- `RECEIPT-001`: check attachment presence only; itemization and authenticity
  are not verified. Missing receipt requires review because alternative proof
  and explanation fields do not exist.
- `DEADLINE-001`: require submission within 30 calendar days; missing
  `submitted_at` requires review.
- `PROHIBITED-001`: check the supported categories for personal purchases,
  commuting, alcohol, fines, gifts, and personal entertainment; unknown
  categories require review.

The expense schema lacks person/meal and room/night counts. The demo therefore
compares each meal or hotel expense line as one policy unit and discloses this
assumption in the response. It also checks the demo policy's effective date
window. All monetary arithmetic uses `Decimal`; currency conversion is not
invented. Outcomes are `PASS`, `FAIL`, and `NEEDS_REVIEW`; any known failure
sets the overall outcome to `FAIL`, otherwise an unresolved check sets
`NEEDS_REVIEW`. Existing database statuses are preserved through
`PASS -> PASSED`, `FAIL -> FAILED`, and `NEEDS_REVIEW -> NEEDS_REVIEW`.

Each request appends a `verification_runs` row pinned to the demo version,
stores source metadata and per-rule results in `results_json`, creates `OPEN`
`exceptions` for non-pass results (the rule ID is stored as `exception_type`),
and writes `VERIFICATION_COMPLETED` to `audit_logs`. It never changes claim or
expense approval status. It is not human approval or an actual-company-policy
decision.

The verified local runtime is at Alembic revision `a8f4c20e791b` and has the
fictional `DEMO-1.0` policy version and its six rules. The runtime role has the
required policy-table reads and exception inserts. The full backend suite
continues to use only the guarded disposable test database and temporary
schemas.

### Step 5: Exception evidence and employee clarification (clarification implemented)

- Record exception type/severity/status and association to the relevant
  verification run and optional expense as defined by the model.
- Show an employee only their own actionable information and redact cross-user
  duplicate-match details.
- Verification results and exceptions are presented to the assigned Manager;
  they do not automatically decide a claim.
- An assigned Manager can request clarification with a meaningful comment.
  Existing approval/claim statuses represent the returned-for-clarification
  state; no new schema values are introduced.
- The employee sees the Manager comment, can respond, and can edit permitted
  expense details while the claim is `NEEDS_CLARIFICATION`. Responses and edits
  are retained in audit history.
- Resubmission requires a response and a verification run newer than the
  employee's edits. It preserves the original `submitted_at` and creates a new
  Manager task pinned to the new verification run.
- Exception resolution/waiver and Finance routing remain unimplemented.

### Step 6: Human approval and Manager review (implemented)

An administrator assigns each employee's direct Manager using the existing
`users.manager_id` relationship. The assigned user must be a different, active
`MANAGER`; direct reports cannot be orphaned by deactivation/demotion, and
manager reassignment is blocked while a pending Manager review exists.
Submission routes only after a current verification run exists and creates an
`approvals` task pinned to that run.

- `GET /api/v1/approvals/pending` lists pending Manager tasks assigned to the
  authenticated Manager.
- `GET /api/v1/approvals/{claim_id}` returns authorized claim, employee and
  department, event, expense and receipt metadata (never internal storage
  paths), verification results/exceptions, approval history, and audit history.
- `POST /api/v1/approvals/{claim_id}/decision` accepts `APPROVED`, `REJECTED`,
  or `REQUEST_CLARIFICATION` with a meaningful human comment. The actor is
  derived from JWT identity, not request data.

The service scopes every read and decision to the Manager's assigned approval
and rejects self-approval. It locks the claim and pending Manager approval
before applying a decision. A Manager `APPROVED` decision leaves the claim
`PENDING_APPROVAL`; it does not mark the claim finally `APPROVED` or create a
Finance task. A `REJECTED` decision sets the claim to `REJECTED`.
`REQUEST_CLARIFICATION` sets the existing `RETURNED_FOR_CLARIFICATION`
approval and `NEEDS_CLARIFICATION` claim states. A conflicting or repeated
decision is rejected, not overwritten.

Each decision appends an `approval_history` row and an audit row in the same
transaction as approval/claim state changes. Claim submission, expense edits,
clarification responses, and resubmission are audited as well. Verification
failures, `NEEDS_REVIEW`, and exceptions remain visible to the Manager; they do
not automatically decide the claim. No LLM, retrieval result, or compliance
score can approve or reject.

The verified runtime supports submission, routing, review, and human decisions
using scoped runtime permissions. Append-only `approval_history` and
`audit_logs` remain protected from runtime `UPDATE` and `DELETE`; the receipt
path has only column-level `SELECT(created_at)` on `extraction_results`. Phase
5 confirmed stored approval and audit histories without changing any records.

No LLM, OCR process, RAG result, or LangGraph node may decide or write an
approval/rejection. The workflow may create a review task but only the human
decision endpoint/service may apply the decision.

### Step 7: Financial settlement (later capability)

- Company advance allocation and reconciliation follow the event, employee,
  currency, and approved-expense integrity rules in `DATABASE_DESIGN.md`.
- Personal reimbursement calculations use exact decimal arithmetic and the
  approved expense totals. Advance-excess reimbursement requires the specified
  Finance approval and balance checks.
- Payment execution is a separately authorized financial operation. No LLM
  performs settlement writes or claims a payment succeeded.
- Financial ledger/approval/audit records remain append-only where specified.

Settlement APIs and payment-provider integration are not part of the inspected
backend implementation.

## 3. LangGraph orchestration boundaries (proposed)

LangGraph may coordinate bounded steps such as:

```text
claim submitted
   -> load authorized claim + expenses
   -> identify receipt processing work
   -> OCR candidate extraction
   -> policy retrieval for evidence
   -> deterministic verification service
   -> persist verification result + exceptions
   -> create human review task(s) when workflow rules require
   -> wait for human action
   -> resume after decision or employee clarification
```

Workflow nodes should call narrow application services, not receive unrestricted
database credentials or bypass authorization. Durable workflow state must not
be treated as a substitute for transactional database state. Mutations need
idempotency/retry design, and the approval boundary must require an authenticated
human actor and explicit decision.

## 4. Failure and retry handling (proposed)

- OCR failure: retain receipt metadata, record/communicate a retryable failure,
  and allow manual expense entry/correction.
- Retrieval failure: do not fabricate policy evidence or silently treat a claim
  as compliant; surface the dependency failure and apply an agreed retry/review
  policy.
- Deterministic verification failure: do not return a success-shaped result;
  preserve operational diagnostics without leaking claim data and allow a safe
  retry where appropriate.
- Database transaction failure: roll back the mutation and do not report
  success. Do not retry non-idempotent writes blindly.
- Human decision conflict: reject stale or duplicate decisions using current
  approval state and database constraints.

Retry counts, timeouts, dead-letter handling, and service-level targets require
operational confirmation.

## 5. Auditing and privacy

Audit claim creation/edits/submission, OCR confirmation, verification,
exception changes, approval lifecycle and per-expense decisions, advance
transactions, and reimbursement actions as required by the database design.
Do not store secrets, passwords, tokens, bank details, or unnecessary receipt
content in logs/audit snapshots. Restrict audit-log access and preserve
append-only semantics.

## 6. Current implementation boundary

The current backend includes local JWT authentication, admin user provisioning,
claim/expense APIs, private receipt upload with manual-review metadata,
fictional-policy retrieval, deterministic fictional-demo verification,
Manager assignment/routing, human Manager decisions, and clarification/
resubmission, plus health checks, error handling, and Alembic migrations.
Automated OCR, approved-company-policy retrieval or verification, event
management endpoints, Finance-stage approval, LangGraph orchestration,
exception resolution, and financial settlement remain unimplemented.