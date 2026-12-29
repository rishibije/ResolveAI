# ResolveAI Implementation Plan

> **Status:** Reconstructed roadmap. Schema is authoritative in
> [DATABASE_DESIGN.md](./DATABASE_DESIGN.md). Phases below are a proposed
> delivery sequence, not a claim that unimplemented features are complete.

## 1. Delivery principles

- Preserve the existing SQLAlchemy models, constraints, triggers, and migrations
  unless a separately approved database-design change is made.
- Keep runtime application credentials separate from the privileged Alembic
  migration identity. Never use a superuser as the application runtime.
- Do not run Alembic migrations or change database grants as part of ordinary
  application implementation without explicit approval.
- Enforce authorization and business constraints in backend services, not only
  in the frontend.
- Keep deterministic business logic authoritative; human reviewers retain all
  financial decisions.
- Each phase adds focused tests and documentation before being considered done.

## 2. Existing baseline

The Phase 5 audit confirmed the following local implementation:

- FastAPI app lifecycle, health/readiness endpoint, logging, CORS, global
  errors, Pydantic Settings, SQLAlchemy 2.x sessions, and typed models.
- Local Argon2id/JWT authentication, admin user provisioning and manager
  assignment, department listing, employee-owned claims/expenses, receipt
  upload with manual-review metadata, policy retrieval, deterministic demo
  verification, and Manager decisions/clarification.
- Alembic head `a8f4c20e791b` on the verified local runtime, with 20 application
  tables and 20 enabled hardening triggers.
- Runtime and migration roles target `resolveai_db`; tests use the guarded
  `resolveai_test_db` connection and temporary-schema isolation.
- Runtime permissions support the current workflows while protecting
  append-only tables from `UPDATE` and `DELETE`. Receipt metadata access is
  limited to `SELECT(created_at)` on `extraction_results`.
- Full backend suite: 236 passed, 0 failed, 0 skipped, and 2 dependency
  deprecation warnings. Frontend TypeScript check and production build pass.

Still not present:

- Google OIDC/SSO, department write or event-management APIs, approved-policy
  verification, Finance-stage approval, exception resolution, and settlement
  workflows.
- Automated OCR, vector-database retrieval, LLM/RAG generation, or LangGraph
  orchestration.

## 3. Proposed phases and dependencies

| Phase | Scope | Depends on | Completion evidence |
|---|---|---|---|
| **0. Baseline and decisions** | Approved Google OIDC, Authorization Code + PKCE, admin-only provisioning, issuer + subject identity key, one identity per employee, Redis OIDC transactions, and HttpOnly Secure cookie + CSRF. Confirm deployment-specific Google client, origin, Redis, and token settings. | Existing project baseline | Decisions recorded; secrets not exposed; safe test target verified before integration tests. |
| **1. Local authentication foundation** | Local Argon2id/password and JWT login, active-account checks, role dependencies, `UserIdentity`, and nullable `users.password_hash` migrations are implemented. Google OIDC remains future work. | Existing schema and local configuration | Authentication, identity-model, and migration tests pass against isolated test schemas; local runtime head is verified separately. |
| **2. Google authentication and authorization** | After separate migration approval, implement Google callback/code exchange, issuer + subject resolution, Redis one-time transactions, ResolveAI access tokens in HttpOnly Secure cookies, CSRF, active-user resolution, and reusable role/resource-scope dependencies. | Phases 0–1; approved additive schema migration | Tests for OIDC validation/replay, cookie/CSRF behavior, inactive and unprovisioned users, database-backed roles, and authorization scope. No password storage or email-based linking. |
| **3. Organization and event services** | Admin user provisioning/manager assignment and department listing are implemented. Department writes and event/participant APIs remain unimplemented. | Phases 1–2 | Admin/RBAC tests pass; model constraints remain covered in isolated PostgreSQL tests. |
| **4. Draft claims and expenses** | Create/list/retrieve employee-owned draft claims; add/list/update expenses; enforce funding, event, editability, ownership, and currency rules. | Phases 1–3 | Claim/expense API tests and live employee-isolation checks pass. |
| **5. Receipt and OCR intake** | Private storage and validated receipt upload are implemented; OCR currently records a manual-review fallback. Automated OCR and employee correction remain future work. | Phase 4; storage and OCR choices | Upload/storage/metadata tests pass; no OCR overwrite of confirmed expense data. |
| **6. Policy retrieval and deterministic verification** | Fictional-demo ingestion, citation-preserving local TF-IDF/cosine query API, and a narrow deterministic verifier are implemented. The verifier pins the fictional `DEMO-1.0` draft version, uses Decimal rules, and persists runs/findings/audit events. | Phase 5; fictional demo data | Runtime catalog contains one policy/version and six rules; live retrieval and verification were exercised. Full backend suite passes. This is not approved-company-policy verification. |
| **7. Manager-stage human approval (MVP)** | Review and decide verification-pinned Manager tasks. `APPROVED` records only the Manager stage and leaves the claim `PENDING_APPROVAL`; `REJECTED` sets the claim to `REJECTED`. | Phase 6; user-confirmed stage-only approval behavior | Superseded/extended by Phase 9 below. |
| **8. Advance and reimbursement workflows** | Authorized advance management/reconciliation, calculations, reimbursement records/statements, payment status integration only if approved. | Phase 7; Finance/operations approval | Exact decimal and currency tests, ledger immutability, integrity/authorization checks, no autonomous payment/approval. |
| **9. Complete Manager workflow** | Assign active direct Managers; submit non-empty claims; require current verification before routing; assigned review and human approve/reject/request-clarification; employee response, permitted edits, re-verification, and resubmission; preserve history/audit. | Authenticated identities and existing claim/approval schema | **Implemented and validated:** 236 backend tests pass; frontend TypeScript check and production build pass. Live persisted Manager approval, rejection, clarification, employee visibility, and access boundaries were verified. |
| **10. Production readiness** | Security review, operational monitoring, backup/retention, upload scanning, deployment, load/reliability checks. | Applicable prior phases | Runbooks, threat review, tested recovery/monitoring, external integrations configured securely. |

Phases are a recommended sequence. Prioritize a specific vertical slice only
after required identity, database-permission, and workflow decisions are made.

## 4. Testing strategy

### 4.1 Unit and API tests

- Test schemas, deterministic service rules, authorization decisions, and
  response privacy with focused unit tests.
- Test FastAPI routes using dependency overrides and controlled test data.
- Cover malformed/expired JWTs, inactive users, role boundaries, employee
  isolation, ownership immutability, funding type/event requirements, currency,
  expense validation, and invalid state transitions as corresponding features
  are implemented.
- Never weaken a test to bypass a business invariant.

### 4.2 Database integration tests

- Use only `TEST_DATABASE_URL` pointed at `resolveai_test_db` or another
  explicitly disposable `*_test_db` database.
- Do not use `DATABASE_URL` or `ALEMBIC_DATABASE_URL` in test execution.
- Retain the current fixture's temporary-schema isolation and rollback behavior.
- Do not execute destructive integration tests against `resolveai_db` or
  `resolveai_migration_db`.
- Verify runtime permissions with the application role. If a required table
  operation is denied, stop and request a narrowly scoped grant proposal; do
  not fall back to a privileged connection.
- Run migration tests only against a disposable database and only when
  migration execution is explicitly in scope.

### 4.3 Suggested per-phase gate

For each implementation phase:

1. Run targeted tests for the changed layer.
2. Run formatting/lint/type checks configured by the repository, if present.
3. Run related regression tests.
4. Inspect the final diff and run `git diff --check`.
5. Document unimplemented scope and unresolved operational decisions.

## 5. Completion criteria for the initial backend slice

The foundation/auth/organization/draft-claim slice is ready for its next
workflow phase when:

- Runtime and migration database settings are separate and secrets are not
  logged or committed.
- Health and database readiness behave consistently without leaking connection
  details.
- Authenticated user context is validated against active application users;
  role/resource checks are reused across endpoints.
- A caller can create a draft claim only for themselves and read only resources
  they are authorized to access.
- Funding/event/currency invariants and expense edit windows are enforced in
  transactional services.
- Endpoint responses do not leak credential or unauthorized employee data.
- Targeted tests run against non-destructive fixtures and pass.

## 6. Unresolved decisions and gates

- Google OAuth client provisioning, allowed Google Workspace domains, and
  exact callback and browser origins.
- Redis deployment/security/availability and OIDC transaction TTL; access-token
  lifetime, refresh/revocation, key rotation, cookie lifetime/scope, and the
  concrete CSRF token mechanism.
- Operational admin workflow for provisioning and explicitly linking a Google
  issuer + subject to a pre-existing user. Email matching is prohibited.
- Whether a privileged runtime operation is needed for any service and the
  corresponding exact permissions; no grants are approved by this plan.
- Manager assignment rules, Finance-review conditions, and event visibility.
- Claim-number generation format.
- Receipt size/type limits, malware scanning, retention, and production storage.
- Policy document ingestion, chunking/embedding, Qdrant operations, and
  citation format.
- Retry/time-out/SLO/monitoring expectations for external OCR, retrieval, and
  workflow services.
- Payment-provider integration and approval gates, if payment execution enters
  scope.