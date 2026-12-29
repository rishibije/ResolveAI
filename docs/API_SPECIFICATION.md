# ResolveAI API Specification

> **Status:** API contract and implementation inventory. The manager workflow
> supports employee submission, assigned human review, clarification, and
> resubmission using the existing schema.
> Routes marked **Implemented** are present in the backend. Database fields and business
> invariants defer to [DATABASE_DESIGN.md](./DATABASE_DESIGN.md).

## 1. API conventions

- Base path for product routes: `/api/v1`.
- Request and response bodies: JSON validated by Pydantic schemas.
- File-upload bodies use `multipart/form-data` with explicit media-type and
  size validation.
- Authentication for protected routes: short-lived JWT in the `Authorization:
  Bearer` header. The browser keeps it in application memory only; refresh
  tokens and server-side revocation are not implemented.
- Resource identifiers: UUIDs as strings.
- Monetary values: decimal strings in JSON schemas/serialization; never binary
  floating-point arithmetic.
- Timestamps: ISO 8601 with timezone; calendar transaction dates use
  `YYYY-MM-DD`.
- Do not accept client-supplied claim ownership as authoritative. Derive
  `employee_id` from the authenticated identity.
- Do not expose password hashes, credential data, secrets, or fields from
  records the caller is not authorized to view.
- Responses should use explicit response schemas rather than returning ORM
  models wholesale.

## 2. Implemented endpoint

| Method and path | Access | Behavior |
|---|---|---|
| `GET /health` | Public | **Implemented.** Returns liveness metadata and `database: not_checked`. |
| `GET /health?check_db=true` | Public | **Implemented.** Runs a `SELECT 1` readiness probe; returns HTTP 503 with a degraded result when unavailable. |
| `POST /api/v1/auth/login` | Public | **Implemented.** Verifies an active local account and returns a short-lived JWT. |
| `GET /api/v1/auth/me` | Authenticated | **Implemented.** Returns the current database-backed user profile and role. |
| `POST /api/v1/auth/logout` | Authenticated | **Implemented.** Returns 204. The client clears its in-memory token; the stateless JWT remains valid until expiry. |
| `GET /api/v1/admin/users` | ADMIN | **Implemented.** Paginated safe user listing; password hashes are never serialized. |
| `POST /api/v1/admin/users` | ADMIN | **Implemented.** Creates an EMPLOYEE, MANAGER, or ADMIN account with an Argon2id password hash. |
| `PATCH /api/v1/admin/users/{user_id}` | ADMIN | **Implemented.** Changes role, active status, or direct manager assignment; validates active MANAGER assignment and protects pending review routing. |
| `GET /api/v1/admin/departments` | ADMIN | **Implemented.** Lists departments for account provisioning. |
| `POST /api/v1/expense-claims` | EMPLOYEE | **Implemented.** Creates an owned `DRAFT` claim. |
| `GET /api/v1/expense-claims` | EMPLOYEE | **Implemented.** Lists only the authenticated employee's claims. |
| `GET /api/v1/expense-claims/{claim_id}` | EMPLOYEE | **Implemented.** Returns an owned claim, expenses, and workflow comments/history; other employees' claims are concealed as 404. |
| `POST /api/v1/expense-claims/{claim_id}/expenses` | EMPLOYEE | **Implemented.** Adds an expense to an owned editable claim. |
| `PATCH /api/v1/expense-claims/{claim_id}/expenses/{expense_id}` | EMPLOYEE | **Implemented.** Updates permitted expense fields only while the owned claim is `DRAFT` or `NEEDS_CLARIFICATION`; audit records capture edits. |
| `POST /api/v1/expense-claims/{claim_id}/submit` | EMPLOYEE | **Implemented.** Submits a non-empty draft and preserves its submission timestamp on resubmission. |
| `POST /api/v1/expense-claims/{claim_id}/route-to-manager` | EMPLOYEE | **Implemented.** Requires a current verification run and active assigned manager; creates a verification-pinned Manager task. |
| `POST /api/v1/expense-claims/{claim_id}/clarification-response` | EMPLOYEE | **Implemented.** Adds an append-only response to the active clarification using audit history. |
| `POST /api/v1/expense-claims/{claim_id}/resubmit` | EMPLOYEE | **Implemented.** Requires an employee response and a newer verification run before routing back to the assigned Manager. |
| `POST /api/v1/expense-claims/{claim_id}/receipts` | EMPLOYEE | **Implemented MVP.** Uploads a JPEG, PNG, or PDF for an expense in an owned editable claim; stores metadata and records OCR output or an explicit manual-review result. |
| `POST /api/v1/policies/query` | EMPLOYEE, MANAGER | **Implemented demo.** Retrieves citation-bearing passages from a clearly labelled fictional policy using local TF-IDF/cosine similarity; it does not make compliance decisions. |
| `POST /api/v1/expense-claims/{claim_id}/verify` | EMPLOYEE; claim owner only | **Implemented demo.** Runs deterministic Python checks against the inactive, fictional `DEMO-1.0` version and appends a verification run, exceptions, and audit event. It is not approval. |
| `GET /api/v1/approvals/pending` | MANAGER | **Implemented.** Lists pending Manager tasks assigned to this manager and their linked verification summaries. |
| `GET /api/v1/approvals/{claim_id}` | MANAGER; assigned Manager task only | **Implemented.** Returns authorized claim, employee/department/event context, expenses/receipt metadata, verification results/exceptions, approval history, and claim audit history. |
| `POST /api/v1/approvals/{claim_id}/decision` | MANAGER; assigned pending Manager task only | **Implemented.** Records human `APPROVED`, `REJECTED`, or `REQUEST_CLARIFICATION`; a meaningful comment is required. Clarification transitions to existing `NEEDS_CLARIFICATION` claim and `RETURNED_FOR_CLARIFICATION` approval states. |

These health routes are currently unversioned.

Protected product routes now derive identity from the signed bearer token and
reload the account from `users` on every request. Inactive, deleted, or
unsupported-role accounts are rejected. Claim ownership and manager task
assignment remain service-enforced. Tests use only isolated disposable
PostgreSQL schemas.

The existing database role constraint also permits `FINANCE` for compatibility
with prior schema work. This phase does not assign that role, include it in the
three-role account API, or permit it to authenticate. Existing FINANCE accounts
must be reassigned by an administrator before they can use the application.

The policy query endpoint is also development-only. It searches the fictional
sample document in `docs/sample_data/` with an in-process TF-IDF/cosine
retriever, returns exact excerpts with source/version/section/page and score,
and uses no LLM or database policy-table access. Responses identify the corpus
as fictional; an unsupported question returns `insufficient_evidence: true`.
This is retrieval demonstration data, not an approved company policy or a
compliance decision.

## 3. Endpoint group details

### 3.1 Authentication and profile

| Method and path | Authorization | Behavior |
|---|---|---|
| `POST /api/v1/auth/login` | Public | Verify email/password and return an access JWT plus safe user profile. |
| `GET /api/v1/auth/me` | Authenticated active user | Return the caller's safe profile and database-backed role. |
| `POST /api/v1/auth/logout` | Authenticated active user | Return 204. The browser discards the token; the server does not revoke it. |

Tokens use a configured HS256 signing secret of at least 32 characters, fixed
algorithm validation, required `sub`/`iss`/`iat`/`exp`/token-type claims, a
configured issuer, and UUID subject parsing. Access-token lifetime is
configurable (15 minutes by default). Passwords are stored as Argon2id hashes.
The browser stores tokens in memory, not local or session storage. Since tokens
are stateless, logout or account deactivation cannot remotely invalidate an
already issued token; API requests also reload the user and reject inactive or
deleted accounts, but an active user's token remains usable until expiry.
Refresh tokens, token revocation, rate limiting, and production SSO are not
implemented.

### 3.2 Users and departments

| Method and path | Authorization | Behavior |
|---|---|---|
| `GET /api/v1/admin/users` | ADMIN | Paginated organization-user listing with safe fields only. |
| `POST /api/v1/admin/users` | ADMIN | Create an EMPLOYEE, MANAGER, or ADMIN account; password is required and hashed before persistence. |
| `PATCH /api/v1/admin/users/{user_id}` | ADMIN | Change role, active status, or direct manager assignment; manager must be another active MANAGER, and pending Manager tasks block reassignment. |
| `GET /api/v1/admin/departments` | ADMIN | List departments for account provisioning. |
| `POST /api/v1/departments` | ADMIN | Create a department. |
| `PATCH /api/v1/departments/{department_id}` | ADMIN | Update permitted department attributes. |

Open registration is not available. The first ADMIN is created only through
`python -m scripts.provision_admin`; subsequent accounts are administrator
protected. User deletion remains unsupported because historical financial
references require retention; deactivation uses the existing `is_active` field.

### 3.3 Events and participants

| Method and path | Authorization | Proposed behavior |
|---|---|---|
| `GET /api/v1/events` | Authenticated; scope filtered | List events visible to caller. |
| `POST /api/v1/events` | ADMIN or explicitly authorized event owner | Create an event with an owner derived or validated from authorized identity. |
| `GET /api/v1/events/{event_id}` | Event owner, participant, ADMIN, or other explicitly authorized scope | Return event details and permitted participant data. |
| `PATCH /api/v1/events/{event_id}` | ADMIN or authorized event owner | Update permitted event details; enforce `end_date >= start_date`. |
| `GET /api/v1/events/{event_id}/participants` | Authorized event scope | List participants. |
| `POST /api/v1/events/{event_id}/participants` | ADMIN or authorized event owner | Add a participant using the database's participant-role values. |
| `DELETE /api/v1/events/{event_id}/participants/{user_id}` | ADMIN or authorized event owner | Remove a participant only if lifecycle and references allow it. |

Participant mutation semantics and employee visibility require product/service
authorization rules; API existence alone does not grant access.

### 3.4 Expense claims and expenses

| Method and path | Authorization | Proposed behavior |
|---|---|---|
| `POST /api/v1/expense-claims` | Authenticated EMPLOYEE | **Implemented.** Create an owned `DRAFT` claim. Accepts optional `event_id`, one `funding_type`, and uppercase three-letter `currency`; owner is server-selected. `COMPANY_ADVANCE` requires an existing event. |
| `GET /api/v1/expense-claims` | Authenticated EMPLOYEE | **Implemented.** Paginated list limited to the caller's claims. |
| `GET /api/v1/expense-claims/{claim_id}` | Authenticated EMPLOYEE | **Implemented.** Return owned claim details, expenses, and employee-visible workflow audit comments; other owners receive 404. |
| `POST /api/v1/expense-claims/{claim_id}/expenses` | Authenticated EMPLOYEE; editable claim only | **Implemented.** Add a positive-amount expense whose currency matches the claim. Approval fields remain server controlled. |
| `PATCH /api/v1/expense-claims/{claim_id}/expenses/{expense_id}` | Authenticated EMPLOYEE; editable claim only | **Implemented.** Correct permitted expense information in `DRAFT` or `NEEDS_CLARIFICATION`. |
| `POST /api/v1/expense-claims/{claim_id}/receipts` | Authenticated EMPLOYEE; editable claim only | **Implemented.** Multipart fields: `expense_id` (UUID) and `file` (JPEG, PNG, or PDF, up to `RECEIPT_MAX_UPLOAD_BYTES`; 10 MiB default). The expense must belong to the claim. Files are stored privately under generated names. Without a local OCR engine, extraction is marked `NEEDS_REVIEW`; no values are fabricated. |
| `POST /api/v1/expense-claims/{claim_id}/submit` | Authenticated EMPLOYEE; own draft | **Implemented.** Requires at least one expense and an active direct Manager assignment. |
| `POST /api/v1/expense-claims/{claim_id}/route-to-manager` | Authenticated EMPLOYEE; own submitted claim | **Implemented.** Requires a verification run created after submission/edits and creates the assigned Manager review task. |
| `POST /api/v1/expense-claims/{claim_id}/clarification-response` | Authenticated EMPLOYEE; own claim awaiting clarification | **Implemented.** Stores a non-empty response as an append-only audit event. |
| `POST /api/v1/expense-claims/{claim_id}/resubmit` | Authenticated EMPLOYEE; own clarified claim | **Implemented.** Requires a response and a newer verification run; preserves original `submitted_at` and creates a new Manager task. |

Employee claim details include the persisted Manager decision outcome and
comment in workflow history. The response does not expose password hashes,
private receipt paths, or another employee's records.

The workflow sequence is employee submission, receipt review, policy retrieval,
deterministic verification, assigned Manager review, human decision, and
append-only approval/audit history. Verification is evidence for review, never
an approval or reimbursement decision. Requesting clarification returns the
claim to the employee; only permitted expense edits are allowed until the
employee responds, reruns verification, and resubmits.

The verification route is an explicitly limited demo endpoint. It accepts only
an empty JSON object (`{}`); caller-supplied policy versions, rule outcomes, and
rule data are rejected. The service reloads the owned claim under a row lock,
requires at least one expense, evaluates the stored `DEMO-1.0` rules, and never
changes claim or expense approval status.

### 3.5 Deterministic demo verification

| Method and path | Authorization | Behavior |
|---|---|---|
| `POST /api/v1/expense-claims/{claim_id}/verify` | Authenticated EMPLOYEE; owned claim | **Implemented demo.** Persists a new verification run, non-pass exceptions, and `VERIFICATION_COMPLETED` audit event using the fictional inactive `DRAFT` policy version. |

Supported `condition_json` kinds are deliberately narrow: `AMOUNT_CAP`,
`TRANSPORT_MODE`, `RECEIPT_ATTACHMENT`, `SUBMISSION_DEADLINE`, and
`CATEGORY_PROHIBITION`. The stored demo rules are validated against the
fictional source document before evaluation; unknown or changed rule
configurations fail closed.

| `condition_json.kind` | Supported fields and meaning |
|---|---|
| `AMOUNT_CAP` | `limit` (decimal string), `currency` (`USD`), `basis` (`GROSS` or `NET_OF_TAX`), and `unit` (`ONE_PERSON_MEAL` or `ONE_ROOM_NIGHT`). |
| `TRANSPORT_MODE` | Exact `eligible_categories`, `prohibited_categories`, and `review_categories` lists. |
| `RECEIPT_ATTACHMENT` | `required` boolean; this validates attachment presence only. |
| `SUBMISSION_DEADLINE` | `max_calendar_days` positive integer. |
| `CATEGORY_PROHIBITION` | Exact `prohibited_categories` and `recognized_categories` lists; categories outside the supported map require review. |

No generic expressions, operators, dynamic code, or extra fields are accepted.
Meal and hotel rule rows use `PolicyRule.category` values `MEALS` and
`ACCOMMODATION`; other rules are claim-wide (`category = NULL`).

- Meals: USD 50 maximum per person per meal, including tax and tip.
- Standard hotel accommodation: USD 250 maximum per room per night before tax.
- Local transport: public transit and standard taxi/rideshare are eligible at
  actual fare; premium vehicle services and ordinary commuting are prohibited.
- Receipt: a receipt attachment passes the presence check only. Itemization and
  authenticity are not validated; no attachment requires review because the
  document allows a proof-and-explanation path that the current models do not
  capture.
- Submission deadline: 30 calendar days from transaction date. A missing
  `submitted_at` requires review.
- Prohibited categories: the exact supported category map covers personal
  purchases, commuting, alcohol, traffic/legal fines, gifts, and personal
  entertainment. An unknown category requires review.

Meal and hotel limits are compared to an expense line as one person/meal or one
room/night. The schema does not record participant, meal, room, or night counts,
so this is a demonstration assumption and is included in every response notice.
For categories with no reliable mapping, missing currency/date/amount data, or
transactions outside the demo version's effective window, the engine returns
`NEEDS_REVIEW`; it does not convert currency or infer missing values.

The API outcome is `PASS`, `FAIL`, or `NEEDS_REVIEW`. A known `FAIL` takes
precedence over other unresolved checks; otherwise any unresolved check yields
`NEEDS_REVIEW`. These outcomes map to the existing database statuses
`PASSED`, `FAILED`, and `NEEDS_REVIEW`. `PASS` means only that the supported
checks passed; it is not an approval or reimbursement decision. Every result
includes the fictional source name, `DEMO-1.0`, section and page where
applicable. Non-pass results create `OPEN` exceptions whose `exception_type`
contains the stable rule ID. Each run stores its rule results in `results_json`;
repeated requests append runs rather than overwrite history.

Example request:

```json
{}
```

Example response:

```json
{
  "claim_id": "c1c10000-0000-4000-8000-000000000001",
  "verification_run_id": "c1c10000-0000-4000-8000-000000000002",
  "policy_version_id": "c1c10000-0000-4000-8000-000000000003",
  "run_number": 1,
  "overall_outcome": "NEEDS_REVIEW",
  "persisted_status": "NEEDS_REVIEW",
  "is_demo_policy": true,
  "policy_name": "ResolveAI Fictional Demonstration Expense Policy",
  "policy_version": "DEMO-1.0",
  "source_document": "resolveai_fictional_expense_policy.md",
  "rule_results": [
    {
      "expense_id": "c1c10000-0000-4000-8000-000000000004",
      "rule_id": "MEAL-001",
      "outcome": "PASS",
      "explanation": "USD 25.00 is at or below the USD 50.00 meal cap for one person/one meal.",
      "rule_severity": "ERROR",
      "source_document": "resolveai_fictional_expense_policy.md",
      "policy_version": "DEMO-1.0",
      "section_id": "MEAL-001",
      "page": 1
    },
    {
      "expense_id": "c1c10000-0000-4000-8000-000000000004",
      "rule_id": "RECEIPT-001",
      "outcome": "NEEDS_REVIEW",
      "explanation": "No receipt attachment is present. The demo policy allows an alternative proof-and-explanation path when a supplier cannot provide an itemized receipt, but those details are not stored here.",
      "rule_severity": "WARNING",
      "source_document": "resolveai_fictional_expense_policy.md",
      "policy_version": "DEMO-1.0",
      "section_id": "RECEIPT-001",
      "page": 4
    },
    {
      "expense_id": "c1c10000-0000-4000-8000-000000000004",
      "rule_id": "DEADLINE-001",
      "outcome": "PASS",
      "explanation": "The claim was submitted 14 calendar days after the transaction, within the 30-day limit.",
      "rule_severity": "ERROR",
      "source_document": "resolveai_fictional_expense_policy.md",
      "policy_version": "DEMO-1.0",
      "section_id": "DEADLINE-001",
      "page": 5
    },
    {
      "expense_id": "c1c10000-0000-4000-8000-000000000004",
      "rule_id": "PROHIBITED-001",
      "outcome": "PASS",
      "explanation": "Category MEALS is not in the demo policy's prohibited list.",
      "rule_severity": "ERROR",
      "source_document": "resolveai_fictional_expense_policy.md",
      "policy_version": "DEMO-1.0",
      "section_id": "PROHIBITED-001",
      "page": 6
    }
  ],
  "exceptions": [
    {
      "id": "c1c10000-0000-4000-8000-000000000005",
      "expense_id": "c1c10000-0000-4000-8000-000000000004",
      "rule_id": "RECEIPT-001",
      "severity": "MEDIUM",
      "status": "OPEN",
      "description": "No receipt attachment is present. The demo policy allows an alternative proof-and-explanation path when a supplier cannot provide an itemized receipt, but those details are not stored here. Citation: resolveai_fictional_expense_policy.md, version DEMO-1.0, section RECEIPT-001, page 4."
    }
  ],
  "demonstration_notice": "Demonstration only: results use fictional, unapproved policy data and are not an approval, rejection, or reimbursement decision. Meal and hotel amounts are evaluated as one person/meal or one room/night per expense line; the current schema does not record those unit counts. Receipt checks confirm attachment presence only, not itemization or authenticity."
}
```

The verified local runtime is `resolveai_db` at revision `a8f4c20e791b`; it
contains one fictional policy, one version, and six rules. The runtime role
has the required catalog reads and exception inserts. The current endpoint
has been exercised against that runtime. The separate full backend suite uses
the guarded disposable test database and temporary schemas.

### 3.6 Policy evidence retrieval

| Method and path | Authorization | Behavior |
|---|---|---|
| `POST /api/v1/policies/query` | Development demo employee | **Implemented demo.** Returns extractive evidence from the fictional sample corpus with TF-IDF/cosine relevance and source citations. It does not infer a rule or decide compliance. |

Example request:

```json
{
  "question": "What is the maximum meal expense?"
}
```

Example response:

```json
{
  "answer": "Fictional sample policy (not an approved company policy): Meals are reimbursable up to USD 50 per person per meal. The limit includes taxes and tip. Alcohol is not reimbursable.",
  "passages": [
    {
      "text": "Meals are reimbursable up to USD 50 per person per meal. The limit includes taxes and tip. Alcohol is not reimbursable.",
      "source_document": "resolveai_fictional_expense_policy.md",
      "version": "DEMO-1.0",
      "section_id": "MEAL-001",
      "section_title": "Meal expenses",
      "page": 1,
      "citation": "resolveai_fictional_expense_policy.md, version DEMO-1.0, section MEAL-001, page 1",
      "relevance_score": 0.567484
    }
  ],
  "insufficient_evidence": false,
  "retrieval_method": "tfidf_cosine",
  "is_demo_policy": true
}
```

The short answer repeats retrieved text rather than using an LLM. Unsupported
questions return an empty passage list and an explicit insufficient-evidence
answer. Expense-context retrieval is available as a service method but does
not produce an eligibility or approval decision.

### 3.7 Manager review, decisions, and clarification (implemented)

| Method and path | Authorization | Behavior |
|---|---|---|
| `GET /api/v1/approvals/pending` | Authenticated MANAGER | List only pending Manager tasks assigned to this manager. |
| `GET /api/v1/approvals/{claim_id}` | Authenticated MANAGER; assigned task | Return claim/employee/department/event context, expenses, receipt metadata (never storage paths), verification snapshots/findings/exceptions, approval-task history, and audit history. Other or unassigned claims return 404. |
| `POST /api/v1/approvals/{claim_id}/decision` | Authenticated MANAGER; assigned pending task | Accept `APPROVED`, `REJECTED`, or `REQUEST_CLARIFICATION` and a nonblank comment. The actor is resolved from the token-backed identity. Duplicate/stale decisions return 409; self-approval is forbidden. |

Admin user provisioning can assign a direct manager through `manager_id`;
the target must be another active MANAGER. Active direct reports cannot be
orphaned by deactivating/demoting their manager, and a manager assignment cannot
change while the employee has a pending Manager review. Submission creates a
review task only after a current verification run exists. Manager scope is
enforced by the assigned approval task, not role alone.

An `APPROVED` Manager task is a human Manager-stage decision and leaves the
claim `PENDING_APPROVAL`; it does not create a Finance task or finalize
settlement. A `REJECTED` decision sets the claim to `REJECTED`.
`REQUEST_CLARIFICATION` maps to the existing `RETURNED_FOR_CLARIFICATION`
approval and `NEEDS_CLARIFICATION` claim states. Rejection and clarification
require a meaningful comment. The employee can see the comment and respond;
the response and subsequent edits remain auditable. Resubmission requires a
new verification run and creates a new Manager task without overwriting prior
history.

Verification outcomes and exceptions, including `NEEDS_REVIEW` and failures,
are shown to the reviewer and never decide the human outcome. Review verifies
that evidence references the same claim. Each decision appends
`approval_history` and an audit event in the same transaction as the state
update. Repeated decisions do not overwrite history. No LLM, retrieval result,
or compliance score can approve or reject.

Example request:

```json
{
  "decision": "APPROVED",
  "comment": "Reviewed the submitted receipt and verification findings."
}
```

Example response:

```json
{
  "approval_id": "c1c10000-0000-4000-8000-000000000010",
  "claim_id": "c1c10000-0000-4000-8000-000000000001",
  "approval_stage": "MANAGER",
  "decision": "APPROVED",
  "comment": "Reviewed the submitted receipt and verification findings.",
  "acted_at": "2026-03-20T14:30:00Z",
  "claim_status": "PENDING_APPROVAL",
  "claim_decision_final": false
}
```

These endpoints use JWT-authenticated identities; production SSO,
refresh-token revocation, and rate limiting remain unimplemented. The verified
runtime supports submission, routing, review, and decisions through
column-scoped updates. `resolveai_app` has no `UPDATE` or `DELETE` on
`approval_history` or `audit_logs`; the append-only `extraction_results` and
`verification_runs` also have no runtime `UPDATE` or `DELETE`. Receipt upload
has only `SELECT(created_at)` on `extraction_results`, not table-wide SELECT.
Phase 5 verified the existing decision histories and access checks without
changing database records or grants.

Automated OCR engine integration, Finance-stage task creation/review, approved-policy verification,
company-advance administration, advance reconciliation, reimbursement
statements, and payment status remain future work. Receipt upload currently
falls back to manual review because no local OCR engine or model is configured.
The fictional demo verifier is not a substitute for approved-policy
verification or human approval.

## 4. Authorization requirements

- **EMPLOYEE:** create and list own claims; access own claim details and
  expenses; modify only own claims in allowed editable states. Never supply or
  change claim owner. No self-approval.
- **MANAGER:** employee rights plus access only to claims assigned for Manager
  review. Do not infer access from role alone or department membership.
- **FINANCE:** employee rights plus claims assigned to Finance review and
  specifically authorized settlement actions. Finance actions cannot bypass
  required Manager approval or other workflow gates.
- **ADMIN:** manage explicitly authorized organization resources. Admin is not
  an approval override and cannot approve their own claim.
- Check scope in service/repository queries as appropriate, not just after
  retrieving unrestricted records. Apply parent-claim authorization to expense
  reads and writes.

## 5. Proposed request/response expectations

Example draft-claim request:

```json
{
  "event_id": null,
  "funding_type": "PERSONAL",
  "currency": "INR"
}
```

The response contains the generated claim `id`, `claim_number`, event ID,
funding type, status (`DRAFT`), currency, and timestamps defined by the database
design. It does not expose an employee ID. Claim numbers use `CLM-` followed by
the uppercase hexadecimal claim UUID; the primary-key and claim-number unique
constraints jointly protect uniqueness.

Example expense request:

```json
{
  "category": "MEALS",
  "vendor_name": "Example Vendor",
  "amount": "1250.00",
  "currency": "INR",
  "transaction_date": "2026-12-27",
  "description": "Business meal",
  "tax_amount": "0.00"
}
```

The response may include the database-defined expense fields, including
server-controlled pending approval state; it must not accept client-provided
approval outcomes. API schemas should be finalized against the actual models
when the endpoints are implemented.

## 6. Status codes and error envelope

The current application uses a structured error body:

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Request validation failed.",
    "details": []
  }
}
```

Preserve this shape for future routes. Expected status codes:

| Status | Use |
|---|---|
| `200 OK` | Successful retrieval or update with a response body. |
| `201 Created` | Resource created. |
| `204 No Content` | Successful deletion where deletion is supported. |
| `400 Bad Request` | Syntactically valid request violating a business operation rule. |
| `401 Unauthorized` | Missing, invalid, expired token or inactive identity. |
| `403 Forbidden` | Authenticated caller lacks role/resource authorization. |
| `404 Not Found` | Resource absent or intentionally concealed to prevent unauthorized discovery. |
| `409 Conflict` | Uniqueness or current-state conflict. |
| `422 Unprocessable Content` | Pydantic request validation failure; current handler returns this status. |
| `500 Internal Server Error` | Unexpected server failure without exposing internals. |
| `503 Service Unavailable` | Readiness/database dependency unavailable. |

Do not return SQL, credential values, tokens, stack traces, or another
employee's resource metadata in error details.

## 7. Compatibility and unresolved API decisions

- The current MVP uses local email/password authentication and JWTs. Google
  OIDC is a future provider option; client provisioning, allowed Google
  domains, and exact callback/browser origins are not part of the current API.
- Account provisioning is admin-only and identity matching is issuer + subject;
  email-based linking and open signup are prohibited.
- Redis transaction TTL/availability, access-token lifetime, refresh/revocation,
  and precise cookie/CSRF configuration must be finalized before production.
- Pagination format, filtering limits, rate limits, and API deprecation policy
  require implementation decisions.
- User profile-editable fields require governance decisions.
- Event/department read visibility and event-owner capabilities need explicit
  service rules.
- Claim-number generation format is not supplied by the existing model.
- The endpoints described as proposed are not currently present in the inspected
  API router.