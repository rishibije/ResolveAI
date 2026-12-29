# ResolveAI MVP Architecture

This diagram describes the implemented local MVP. Solid paths are present;
dashed paths are future work.

```mermaid
flowchart LR
    Browser["React + TypeScript + Vite"]
    API["FastAPI /api/v1<br/>JWT + Pydantic"]
    Services["Domain services<br/>RBAC · ownership · state transitions"]
    Runtime[("PostgreSQL<br/>resolveai_db")]
    Files[("Private local receipt storage")]
    PolicyDoc["Fictional policy Markdown"]
    Retriever["Local TF-IDF / cosine retrieval"]
    Verify["Deterministic demo verifier"]
    Manager["Assigned human Manager review"]
    History["Append-only audit and approval history"]
    Migrations["Alembic<br/>resolveai_migrator"]
    Tests["Pytest temporary schemas<br/>resolveai_test_db"]
    FutureOCR["OCR engine (future)"]
    FutureFinance["Finance review / payment (future)"]

    Browser -->|"JSON + bearer JWT"| API
    API --> Services
    Services -->|"read/write with least privilege"| Runtime
    Services --> Files
    API --> Retriever
    Retriever --> PolicyDoc
    Services --> Verify
    Verify -->|"policy metadata and rules"| Runtime
    Services --> Manager
    Manager -->|"human-only decisions"| Runtime
    Runtime --> History
    Migrations -->|"separate migration connection"| Runtime
    Tests -->|"disposable test target only"| Runtime
    Files -. "manual review until OCR exists" .-> FutureOCR
    Manager -. "not implemented" .-> FutureFinance
```

## Trust and decision boundaries

- Argon2id hashes and signed short-lived JWTs support local authentication.
  Protected requests re-check that the database user is active and has a
  supported role.
- Employee ownership and Manager assignment are enforced by backend services,
  not just by the UI.
- The Policy Assistant retrieves exact evidence from the versioned fictional
  Markdown sample. It does not use the database policy catalog or make
  compliance decisions.
- The deterministic verifier reads the seeded `DEMO-1.0` policy metadata and
  rules. It records results and exceptions but cannot approve or reject.
- Receipt files are stored outside PostgreSQL under opaque names. Since no OCR
  engine is configured, upload processing records explicit manual-review
  metadata.
- A human Manager can approve only the Manager stage, reject, or request
  clarification. Manager approval leaves the claim `PENDING_APPROVAL`; Finance
  approval and payment are not implemented.

## Database roles and verified local state

The verified local runtime is `resolveai_db` as `resolveai_app`, at Alembic
revision `a8f4c20e791b`. It contains 20 application tables and 20 enabled
hardening triggers. Alembic targets the same runtime database through the
separate `resolveai_migrator` role. Tests target `resolveai_test_db` as
`resolveai_test_app` and isolate database work in temporary schemas. The legacy
`resolveai_migration_db` is not an application or migration target.

The runtime role has no `UPDATE` or `DELETE` on append-only
`audit_logs`, `approval_history`, `extraction_results`, `verification_runs`,
or `advance_transactions`. The receipt upload path has only column-level
`SELECT(created_at)` on `extraction_results`, sufficient for its
`INSERT ... RETURNING created_at` operation.

## Not implemented

The repository does not include automated OCR, LangGraph orchestration,
Google SSO, a vector database, Finance-stage approval, reimbursement/payment
processing, or production deployment. The current API also has no event
management or department write endpoints.
