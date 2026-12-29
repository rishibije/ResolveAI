# ResolveAI System Architecture

> **Status:** Updated for the Phase 5 MVP validation. Database entities and
> integrity requirements defer to [DATABASE_DESIGN.md](./DATABASE_DESIGN.md).
> The verified local runtime is `resolveai_db` at `a8f4c20e791b`, with 20
> application tables and 20 enabled hardening triggers. Planned components are
> labeled separately from implemented functionality.

## 1. Architecture overview

ResolveAI separates the employee/reviewer interface, API and domain services,
transactional persistence, document processing, policy retrieval, and workflow
orchestration. AI components may provide candidate data or explanations; they
cannot make binding financial or approval decisions.

```text
React + TypeScript + Vite
     |
     | HTTPS, versioned JSON API, bearer JWT (browser token held in memory)
     v
FastAPI
  |-- local JWT login / Argon2id password verification (implemented; SSO planned)
  |-- API v1 schemas and endpoints (claims, receipts, policy query, verifier, Manager workflow)
  |-- services and repositories (claims, receipts, policy, verification, assignments, decisions)
  |-- LangGraph workflow orchestration (planned)
  |      |-- OCR: not implemented; uploads record manual-review fallback
  |      |-- policy retrieval: in-process TF-IDF/cosine for fictional demo corpus
  |      |-- deterministic fictional-demo verification (implemented)
  |      |-- assigned Manager decision + clarification (implemented)
  |
  |-- SQLAlchemy 2.x sessions
  v
PostgreSQL runtime database
  |-- resolveai_app: restricted application role
  |-- resolveai_migrator: separate Alembic/setup role
  |-- resolveai_test_db / resolveai_test_app: isolated tests only

Private local receipt storage; fictional policy Markdown is version-controlled
```

## 2. Technology choices

| Concern | Established choice | Repository status |
|---|---|---|
| Web client | React + TypeScript + Vite | Responsive employee and Manager workflows are implemented. |
| API | FastAPI | App factory, health, authenticated claims/expenses/receipts, policy query, demo verification, and Manager workflow routes are present. |
| Data validation | Pydantic 2 / Pydantic Settings | Settings and claim/expense/receipt/policy/verification/approval request/response schemas are present. |
| Relational database | PostgreSQL | Database design, models, and migrations target PostgreSQL. |
| ORM | SQLAlchemy 2.x | Typed declarative models and lazy session management are present. |
| Schema changes | Alembic | Initial schema, hardening, `UserIdentity`, and local password-hash revisions are applied to the verified runtime at `a8f4c20e791b`. |
| Authentication | Local email/password, Argon2id, signed JWT; database-backed ResolveAI role authority | Login, current-user, logout response, token validation, and role dependencies are implemented. Google SSO, refresh tokens, and server-side revocation are not. |
| OCR | Local engine to be selected | Receipt upload is present; extraction explicitly falls back to manual review because no local OCR engine/model is installed. |
| Retrieval | Python standard-library TF-IDF and cosine similarity | Implemented for one clearly labelled fictional demo document; no embeddings, LangChain, Sentence Transformers, scikit-learn, or Qdrant are installed. |
| Workflow orchestration | LangGraph | Planned; not implemented in the inspected backend. |
| Binary storage | Private local files initially; object storage as a future option | Private receipt upload and metadata persistence are implemented; the demo policy remains version-controlled Markdown. |

## 3. Backend component responsibilities

### 3.1 Existing components

- `backend/app/main.py`: creates the FastAPI application, configures CORS and
  exception handlers, and disposes the SQLAlchemy engine on shutdown.
- `backend/app/core/config.py`: loads environment-based application settings,
  including runtime and migration database URL settings.
- `backend/app/core/exceptions.py`: returns a consistent JSON error envelope and
  avoids returning unhandled exception details.
- `backend/app/db/`: declarative base, timestamp mixin, and lazy SQLAlchemy
  engine/session dependency.
- `backend/app/models/`: mappings for the 20 migrated application entities,
  including `UserIdentity`.
- `backend/app/api/v1/endpoints/health.py`: unversioned liveness and optional
  database-readiness check at `GET /health`.
- `backend/alembic/`: migration environment and revision files.

- `backend/app/api/v1/` includes authenticated user administration, claim and
  expense APIs, receipt upload, policy query, deterministic demo verification,
  claim submission/clarification, and Manager approval APIs. Department/event
  management and Finance-stage approval remain unimplemented.
- `backend/app/services/policy_ingestion.py` parses and chunks the demo policy;
  `policy_retrieval.py` supplies deterministic local TF-IDF/cosine retrieval.
- `backend/app/services/compliance_engine.py` evaluates a narrow, validated
  `condition_json` contract using Python and `Decimal`; `verification.py`
  persists append-only runs, exceptions, and audit events using the verified
  runtime grants.
- `backend/app/services/approval.py` scopes review to Manager approval
  assignments and transactionally records human decisions, history, and audit
  events. A Manager approval does not finalize the claim.
- `backend/app/services/expense_claim.py` enforces employee-owned submission,
  direct-Manager routing, clarification response, and resubmission using the
  existing claim/approval statuses.

### 3.2 Proposed components

- **API endpoints and Pydantic schemas:** Validate incoming request data and
  serialize only authorized response fields; never serialize ORM objects
  indiscriminately.
- **Authentication/security:** Local authentication uses Argon2id password
  hashes and short-lived JWTs. Each protected request resolves the active
  database user and role; employee ownership and assigned-Manager scope are
  enforced in backend services. Google SSO is not implemented.
- **Services:** Own transactional business invariants, claim ownership, funding
  validation, currency consistency, approval workflow boundaries, and audit
  emission.
- **Repositories:** Encapsulate SQLAlchemy queries and writes. Keep access
  controls in service logic as well as endpoint dependencies.
- **Workflow adapters:** Invoke OCR, retrieval, and LangGraph as untrusted
  assistance around deterministic service operations. Workflow output cannot
  directly write approval/rejection or settlement decisions.

## 4. Data and workflow flow (target)

1. An authenticated employee creates a draft claim. The backend sets its owner
   from the authenticated identity; the client cannot choose another owner.
2. The service validates funding type, required event linkage, claim currency,
   and access to a linked event. A `COMPANY_ADVANCE` claim requires an event;
   `PERSONAL` can be standalone or event-linked.
3. The employee adds one or more expense items. Each item must use the parent
   claim currency. Expenses are tax-inclusive and use exact decimal amounts.
4. A receipt, when provided, is stored in private external storage using a
   server-generated opaque key. PostgreSQL stores metadata and a SHA-256 hash,
   not the binary file.
5. OCR is not implemented. Upload processing stores the actual receipt
   metadata and an explicit manual-review fallback; it does not fabricate
   extracted text or values.
6. The demo verification endpoint evaluates only the inactive, fictional
   `DEMO-1.0` draft version. Policy retrieval supplies contextual evidence and
   citations separately; it does not define or execute the Python rules.
7. Verification records append-only run results, non-pass exceptions, and an
   audit event. The demo checks do not approve/reject claims and do not process
   duplicate receipt hashes.
8. After submission, the employee runs deterministic verification and routes
   the claim to their active direct Manager; the task is pinned to that run.
   The Manager review presents claim, employee/department/event, expenses,
   receipt metadata, verification evidence, exceptions, and prior audit/history.
9. A human Manager approves, rejects, or requests clarification. Approval and
   clarification states use the existing schema; decisions, history, and audit
   writes are transactional. Clarification allows a response and permitted
   expense edits, followed by a newer verification run and resubmission that
   preserves the original submission time. No AI component decides or records
   approval. Finance review and settlement remain future work.

The demo verifier is not an approved policy workflow. Its meal/hotel
comparisons assume one policy unit per expense line because the schema has no
participant, meal, room, or night counts; receipt validation checks attachment
presence only. Unsupported or missing evidence requires review. The verified
runtime contains one fictional policy, one version, and six rules. The
`resolveai_app` role can read the policy catalog and insert exceptions; policy
retrieval itself uses the local sample document and in-process TF-IDF/cosine.

The current runtime also supports claim submission and Manager review through
narrow column-level updates. Read-only validation confirmed that
`resolveai_app` has no `UPDATE` or `DELETE` on `audit_logs`,
`approval_history`, `extraction_results`, `verification_runs`, or
`advance_transactions`. Receipt upload has only `SELECT(created_at)` on
`extraction_results`, which supports `INSERT ... RETURNING created_at` without
exposing the table contents. Phase 4 exercised Manager decisions; Phase 5
verified persisted review history and current access boundaries without
changing records.

## 5. Persistence, migrations, and database roles

- The core relational design defines 19 application tables. `UserIdentity`
  adds one table, and the local password-hash revision alters `users`; the
  verified runtime has 20 application tables.
- The repository contains initial-schema, hardening, identity, and password
  Alembic revisions. The
  hardening revision defines 20 triggers: updated-at maintenance on mutable
  tables, append-only protections, claim-owner immutability, no-self-approval,
  and policy lifecycle/rule protections.
- The verified local runtime is at Alembic revision `a8f4c20e791b`; this
  observation does not imply that another environment has the same revision.
- Runtime requests must use the configured application runtime connection.
  Alembic must use a separate schema-owner/migration connection; never substitute
  a superuser runtime connection.
- `Settings` has separate `DATABASE_URL` and `ALEMBIC_DATABASE_URL`; Alembic
  requires its dedicated migration URL and does not fall back to the runtime
  URL. Do not run migrations as an application startup side effect.
- The runtime role is intentionally restricted. Services must request only
  operations they need. If permissions are insufficient, identify the exact
  table/operation and obtain approval for a narrow grant; do not bypass grants.

## 6. Security and governance

- Local accounts are administrator-provisioned; only Argon2id password hashes
  are stored. JWTs have configured issuer, lifetime, and signing key. Google
  identity resolution and SSO are not implemented.
- Authorization must resolve to an active application user and apply database-
  backed role checks plus per-resource checks.
- Employees may access their own claims only. Managers need assigned workflow
  scope; Finance login/workflows are not implemented. Administrator privileges
  do not bypass approval or self-approval restrictions.
- `users.password_hash` stores the Argon2id hash and is excluded from response
  schemas. The `UserIdentity` mapping supports identity records, but Google
  login is not implemented.
- Keep secrets, access tokens, passwords, and sensitive financial details out of
  logs and audit snapshots. Restrict audit-log reads.
- Treat OCR/LLM output as untrusted. Do not let agents approve/reject claims,
  mutate approval decisions, or perform settlement writes.

## 7. Configuration

The current settings module recognizes the following environment configuration
(names only; no secrets are documented here):

| Variable | Purpose | Current code status |
|---|---|---|
| `APP_NAME`, `APP_VERSION`, `ENVIRONMENT`, `DEBUG`, `API_V1_PREFIX`, `LOG_LEVEL` | Application identity and behavior | Present |
| `DATABASE_URL` | Runtime SQLAlchemy connection | Present; unset by default in code |
| `ALEMBIC_DATABASE_URL` | Dedicated Alembic connection | Present; required, with no fallback to `DATABASE_URL` |
| `JWT_SECRET_KEY` | JWT signing secret | Present; required for auth operations, stored as a secret, minimum 32 characters |
| `JWT_ACCESS_TOKEN_MINUTES`, `JWT_ISSUER` | Access-token expiry and issuer | Present; expiry defaults to 15 minutes |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_RECYCLE`, `DB_ECHO` | SQLAlchemy pool/diagnostics | Present |
| `CORS_ORIGINS` | Allowed browser origins | Present |
| `STORAGE_BACKEND`, `LOCAL_STORAGE_PATH`, `RECEIPT_MAX_UPLOAD_BYTES` | Private local receipt storage and upload limit | Present; receipt upload uses local storage. |
| `TEST_DATABASE_URL` | Disposable PostgreSQL test database | Used by existing test fixtures; not an application `Settings` field |

## 8. Operational lifecycle

The FastAPI lifespan currently logs startup, yields control to the server, then
disposes the engine and logs shutdown. Database connectivity is probed on
request by `GET /health?check_db=true`; startup does not currently require a
database connection. Future workers/clients should be started and stopped in
lifespan only after their lifecycle and failure policy are defined.