# ResolveAI Product Requirements Document

> **Status:** Reconstructed product baseline. Database facts are governed by
> [DATABASE_DESIGN.md](./DATABASE_DESIGN.md). Product workflow details in this
> document are confirmed requirements from the project brief; features marked
> proposed are not represented as implemented.

## 1. Product summary

ResolveAI is an AI-assisted expense reimbursement and policy-compliance system.
It helps employees prepare expense claims, extracts candidate information from
receipts, checks claims against company policy, and routes findings to human
reviewers. It supports both personal expenses and expenses funded through
company advances, with traceable approval and financial histories.

AI may assist with extraction, retrieval, categorization, and explanations.
Deterministic application logic remains authoritative for validation and
financial calculations. A human Manager and/or Finance reviewer makes every
approval, rejection, partial-approval, or exception-waiver decision.

## 2. Problem and goals

Expense processes commonly require employees and reviewers to reconcile receipts,
policy documents, funding sources, and approval records manually. ResolveAI aims
to:

- Make claim preparation and correction understandable to employees.
- Identify missing documents, duplicate receipts, and policy exceptions before
  or during review.
- Provide reviewers with relevant policy evidence and repeatable verification
  results.
- Support event-based company advances and personal-expense reimbursement.
- Preserve a traceable record of decisions and financial activity.

## 3. Users and permissions

| Role | Product responsibility |
|---|---|
| **EMPLOYEE** | Prepare and view their own claims and supporting expenses; correct eligible drafts or claims returned for clarification. |
| **MANAGER** | Retain employee self-service and review only claims assigned to them for Manager review. |
| **FINANCE** | Retain employee self-service and perform authorized Finance review and financial-settlement work. |
| **ADMIN** | Manage authorized organizational resources and administrative configuration; cannot bypass financial approval or self-approval protections. |

Authorization must be enforced by backend services and API dependencies, not
only by the user interface. An employee must not view another employee's private
claim data. No user may approve their own claim.

## 4. Scope

### 4.1 Confirmed functional requirements

1. Authenticate users and authorize requests according to the four application
   roles above.
2. Maintain users, departments, events, and event participants.
3. Allow employees to create a draft claim and add expense line items.
4. Isolate claims by owner and prevent changes to claim ownership.
5. Require one funding type per claim. `COMPANY_ADVANCE` requires an event;
   `PERSONAL` can be standalone or event-linked. Mixed funding requires separate
   claims.
6. Require at least one expense before a claim is submitted.
7. Keep claim, expense, and any linked advance currencies consistent for the
   MVP; use exact decimal monetary values and treat expense amount as
   tax-inclusive.
8. Process receipt images/documents with OCR as candidate data. Allow employees
   to correct uncertain extracted values before those values become confirmed
   expense data.
9. Retrieve relevant policy passages with citations and run deterministic
   policy and data-integrity checks.
10. Detect and flag missing or duplicate documents without exposing another
    employee's receipt or claim details to unauthorized users.
11. Route claims through the applicable Manager and Finance stages. Approval
    records refer to the exact verification run; resubmission follows the
    clarification workflow and creates a new verification run.
12. Support per-expense partial approval, company-advance tracking, and personal
    reimbursement calculations.
13. Record approval and financial history for auditability.
14. Keep all financial decisions under human control. An LLM or workflow agent
    must not approve or reject a claim.

### 4.2 Initial delivery boundary

The initial backend foundation should prioritize authentication, authorization,
organization/event data, draft claim creation, and expense creation/retrieval.
Do not treat payment execution, automatic approval, or a complete OCR/RAG
workflow as part of that initial slice unless separately planned and implemented.

### 4.3 Out of scope for the MVP baseline

- Foreign-exchange conversion and exchange-rate tables.
- Automatic reimbursement payment execution.
- LLM-generated authoritative policy rules, financial arithmetic, approvals, or
  rejections.
- A second active master policy.
- Storing receipt binaries in PostgreSQL.

## 5. Non-functional requirements

- **Security and privacy:** Do not expose password hashes, secrets, access
  tokens, or another employee's private financial information. Store receipt
  files outside the public web root, use opaque storage keys, validate file
  content, and redact duplicate-receipt findings for employees.
- **Integrity:** Use PostgreSQL constraints/triggers and transactional Python
  service checks for the invariants each layer can enforce.
- **Auditability:** Preserve append-only audit, extraction, verification,
  approval-history, and advance-transaction records as defined by the database
  design.
- **Reliability:** Return consistent API errors, log operational failures
  without sensitive values, and expose liveness/readiness information.
- **Maintainability:** Keep API, schemas, services, repositories, configuration,
  and persistence concerns modular.
- **Testability:** Run integration tests only against an isolated disposable
  test database; never use production-like application databases for destructive
  tests.

## 6. Existing implementation snapshot

This is a repository and local-runtime observation, not a claim that every
product requirement is delivered:

- **Implemented foundation:** FastAPI app factory/lifespan, `/health`, global
  error handlers, Pydantic Settings, SQLAlchemy 2.x sessions, and typed models.
- **Verified schema:** 20 application tables and 20 enabled hardening triggers
  at Alembic head `a8f4c20e791b`; this was verified on the local runtime only.
- **Authentication:** Local email/password login uses Argon2id password hashes
  and signed JWTs. The `user_identities` and nullable `users.password_hash`
  migrations are applied.
- **Implemented API slices:** Admin user provisioning/manager assignment,
  department listing, employee-owned claims and expenses, receipt upload with
  manual-review fallback, policy retrieval, deterministic demo verification,
  and assigned Manager approval/clarification.
- **Authorization and persistence:** Employee isolation and Manager assignment
  are enforced in backend services. Append-only records have no runtime
  `UPDATE`/`DELETE`; runtime receipt access to `extraction_results` is limited
  to `SELECT(created_at)` plus insert.
- **Validation:** The full backend suite uses a guarded disposable test
  database and temporary schemas. The validated local frontend is React,
  TypeScript, and Vite.
- **Not implemented:** Google OIDC, event-management endpoints, department
  write endpoints, automated OCR, Finance-stage approval, settlement/payment,
  LangGraph, and production deployment.

## 7. Future Google OIDC architecture

The approved future provider option is Google using OpenID Connect
Authorization Code Flow with PKCE. FastAPI would handle the callback and code
exchange, validate Google's ID token, and resolve the exact issuer plus `sub`
against `user_identities`. Email is not an identity key and must never be used
for automatic linking. The current MVP uses local password authentication;
Google OIDC is not implemented.

Accounts are provisioned by an administrator; Google claims cannot create a
ResolveAI user or choose a ResolveAI role. Each user may have at most one
identity per issuer. ResolveAI's existing `users.role` and `users.is_active`
remain authoritative.

Short-lived OIDC state, nonce, and PKCE transactions will use Redis. Browser
authentication will use an HttpOnly Secure cookie with CSRF protection. This
remains planned functionality and is not part of the current login flow.

## 8. Remaining decisions

1. Provision the Google OAuth client and configure the exact callback URI and
   allowed browser origins; no client or credentials are assumed to exist.
2. Confirm any Google Workspace/domain restriction and the operational
   provisioning/linking procedure for associating an administrator-created user
   with a Google identity.
3. Define access-token lifetime, refresh/revocation behavior, cookie lifetime
   and scope, and Redis availability/retention before enabling production login.
4. Confirm detailed assignment rules for Manager review and which policy
   conditions require Finance review. The database design supports staged,
   verification-pinned approval but does not encode every organization policy.
5. Confirm operational limits and retention periods for uploads, logs, and
   generated statements before production deployment.