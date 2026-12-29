# ResolveAI

ResolveAI is a demonstrator for AI-assisted expense preparation and policy
compliance. It combines employee-owned expense claims, receipt metadata,
traceable policy evidence, deterministic verification, and human Manager review.
It is an MVP demonstration, not a production-ready financial system.

## Problem

Employees and reviewers must reconcile claim details, receipts, policy
documents, and review history. ResolveAI provides one workflow for organizing
that evidence while keeping authorization and financial decisions in ordinary
backend services and human hands.

## Features

- Local email/password sign-in with Argon2id password hashes and short-lived
  JWT access tokens.
- Employee claim ownership, expense entry, and cross-employee isolation.
- Private receipt-file storage and persisted metadata; uploads require manual
  review because OCR is not implemented.
- Fictional policy search with source citations and an insufficient-evidence
  response.
- Deterministic verification against explicitly fictional demonstration rules.
- Assigned Manager review, approval-stage decisions, rejection, clarification,
  and append-only history/audit records.
- Responsive React UI for employee and Manager workflows.

## Architecture

The browser calls a versioned FastAPI API. SQLAlchemy services enforce
ownership, role scope, validation, and state transitions before PostgreSQL
writes. See the [architecture diagram](docs/ARCHITECTURE.md) and the
[agent workflow](docs/AGENT_WORKFLOW.md).

### Technology stack

- **Frontend:** React, TypeScript, Vite.
- **Backend:** Python 3.10+, FastAPI, Pydantic 2, Uvicorn.
- **Persistence:** PostgreSQL, SQLAlchemy 2, Alembic.
- **Security:** Argon2id password hashing, signed HS256 JWTs, backend RBAC.
- **Policy assistant:** Python standard-library TF-IDF and cosine similarity.

### Database architecture

The local setup keeps identities and databases separate:

| Purpose | Database | Role |
|---|---|---|
| Application runtime | `resolveai_db` | `resolveai_app` |
| Schema migrations and authorized setup | `resolveai_db` | `resolveai_migrator` |
| Backend tests | `resolveai_test_db` | `resolveai_test_app` |
| Preserved legacy database | `resolveai_migration_db` | Not an application target |

The verified runtime is at Alembic head `a8f4c20e791b`, with 20 application
tables and 20 enabled hardening triggers. The runtime role is non-superuser and
least-privileged: append-only audit, approval-history, extraction, verification,
and advance-transaction tables have no runtime `UPDATE` or `DELETE` access.
Tests use the guarded test database and temporary schemas. Never point tests at
the runtime or legacy database.

## API overview

The API base path is `/api/v1`; interactive documentation is available at
`http://127.0.0.1:8000/docs` while the backend is running. Implemented route
groups cover:

- `/auth` and `/auth/me` — local login, logout, and current profile.
- `/admin/users` and `/admin/departments` — authorized user administration and
  department listing.
- `/expense-claims` — employee-owned claims, expenses, receipts, verification,
  submission, and clarification responses.
- `/policies/query` — cited retrieval from the fictional sample policy.
- `/approvals` — assigned Manager queue, review details, and human decisions.
- `/health` — liveness and optional database readiness.

Event-management endpoints, Finance review, and settlement endpoints are not
implemented. See the [API specification](docs/API_SPECIFICATION.md) for request
and response contracts.

## Employee workflow

1. Sign in and view only your own claims.
2. Create a `PERSONAL` draft, add expenses, and optionally upload a receipt.
3. Review policy passages and run deterministic verification.
4. Submit and route an eligible claim to the assigned Manager.
5. View the claim status and Manager decision/comment in workflow history.

The current frontend does not offer company-advance claims because it has no
event-list endpoint.

## Manager workflow

Managers see only tasks assigned to them. A Manager can inspect claim and
expense details, receipt metadata, verification findings, and history, then
approve the Manager stage, reject, or request clarification with a meaningful
comment. Manager approval leaves the claim `PENDING_APPROVAL`; it is not final
Finance approval. Employees can see the resulting status and decision history.

## Authentication and RBAC

Protected requests validate a signed JWT and reload the active user from the
database. Passwords are stored only as Argon2id hashes. Employees can access
their own claims; Managers can review only assigned tasks; administrators do
not bypass approval rules. The current login workflow supports EMPLOYEE,
MANAGER, and ADMIN. FINANCE login and Finance-stage workflows are not enabled.
Logout clears the browser's in-memory token; a stateless token otherwise
remains valid until its configured expiry.

## Policy retrieval and verification

Policy Assistant searches
[`docs/sample_data/resolveai_fictional_expense_policy.md`](docs/sample_data/resolveai_fictional_expense_policy.md)
using local TF-IDF/cosine retrieval and returns cited passages. Verification is
a separate deterministic Python service using the seeded fictional
`DEMO-1.0` rules. Retrieval does not define executable rules, and neither a
retrieval result nor a verification result makes an approval decision.

## Installation on Windows

Prerequisites: Python 3.10 or later, Node.js/npm, and a locally provisioned
PostgreSQL instance with the three databases and restricted roles shown above.
Provision databases and grants through the authorized local database process;
do not use a superuser as the application role.

From PowerShell at the repository root:

```powershell
py -3.10 -m venv .\backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r .\backend\requirements.txt
Copy-Item .\backend\.env.example .\backend\.env
Copy-Item .\frontend\.env.example .\frontend\.env
```

Edit the local, ignored environment files with the correct local configuration.
Never commit `.env` files, passwords, JWT signing secrets, demo credentials, or
receipt files.

### Environment configuration

Use placeholders only in examples and keep actual values in local ignored
files. `backend/.env` is read by the application and Alembic:

```dotenv
DATABASE_URL=postgresql+psycopg2://<runtime_role>:<password>@localhost:5433/<runtime_database>
ALEMBIC_DATABASE_URL=postgresql+psycopg2://<migration_role>:<password>@localhost:5433/<migration_database>
TEST_DATABASE_URL=postgresql+psycopg2://<test_role>:<password>@localhost:5433/<test_database>
JWT_SECRET_KEY=<random-secret-at-least-32-characters>
```

Replace every placeholder locally. The runtime, migration, and test settings
must point to their distinct authorized roles/targets. The frontend's ignored
`frontend/.env` uses:

```dotenv
VITE_API_BASE_URL=http://127.0.0.1:8000
```

### Database migrations

From PowerShell:

```powershell
Set-Location .\backend
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic upgrade head
```

Alembic reads only `ALEMBIC_DATABASE_URL`; verify its database and role before
running migrations. The current verified runtime revision is
`a8f4c20e791b`. Do not use `alembic stamp`, run migrations with the runtime
role, or target the preserved legacy database.

### Demo accounts

From the backend directory, run the idempotent local seed after authorized
database setup:

```powershell
Set-Location .\backend
.\.venv\Scripts\python.exe -m scripts.seed_demo
```

It verifies the runtime and migration identities and schema before setup. It
creates fictional records without replacing unrelated users. Generated demo
passwords are never printed; they are stored in the ignored,
access-restricted `backend/storage/demo-credentials.json`. Read that file only
on the local machine and do not copy its contents into chat, documentation, or
source control. The fictional account emails and scenarios are in the
[demo walkthrough](docs/DEMO_WALKTHROUGH.md).

## Run the application

Terminal 1 — backend:

```powershell
Set-Location .\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Terminal 2 — frontend:

```powershell
Set-Location .\frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open `http://127.0.0.1:5173`. Check backend readiness at
`http://127.0.0.1:8000/health?check_db=true`.

## Testing

Run the complete backend suite from `backend`; its PostgreSQL fixtures validate
the configured disposable test database and isolate database work in a
temporary schema:

```powershell
Set-Location .\backend
.\.venv\Scripts\python.exe -m pytest -q
```

Check the frontend TypeScript project and production bundle:

```powershell
Set-Location .\frontend
npm run build
```

Final MVP validation completed with **236 backend tests passed**, no failures
or skips, and two dependency deprecation warnings. The frontend TypeScript
check and production build passed.

## Known limitations and future improvements

- OCR is not implemented; receipt uploads are explicitly marked for manual
  review. No extraction results are fabricated.
- Policy retrieval uses TF-IDF/cosine similarity, not a vector database.
- Verification is deterministic and applies only to fictional demo policy.
- Manager approval is not final Finance approval.
- No reimbursement calculation, payment execution, or Finance workflow exists.
- Event and department write-management endpoints are not implemented.
- Google SSO, refresh-token revocation, production rate limiting, and deployment
  hardening are future work.
- There is no production deployment or production security certification.

ResolveAI is **not production ready**. See the [PRD](docs/PRD.md),
[database design](docs/DATABASE_DESIGN.md), and
[implementation plan](docs/IMPLEMENTATION_PLAN.md) for broader product and
schema constraints.
