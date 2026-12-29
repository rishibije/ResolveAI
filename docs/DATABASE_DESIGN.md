# ResolveAI — Database Design Specification

> **Project:** ResolveAI — Agentic AI-Powered Expense & Policy Compliance Automation System  
> **Document Status:** Core schema design with approved Google OIDC identity extension  
> **Scope:** Relational schema, entity relationships, financial rules, approval workflows, statuses, constraints, indexing, security, and implementation roadmap. No SQLAlchemy models, Alembic migrations, or application code are created by this document.  
> **Implementation status:** The 19 core tables plus the `user_identities`
> authentication extension are represented by ORM models and applied
> migrations. The local password-hash migration adds `users.password_hash`.
> The verified local runtime has 20 application tables at Alembic head
> `a8f4c20e791b`; other environments must be checked independently.

---

## 1. Overview

ResolveAI automates corporate expense submission, receipt understanding, policy compliance verification, human-in-the-loop approval routing, company advance reconciliation, and employee reimbursement tracking.

The database design centers on five cohesive domains across **19 core tables**:

| Domain | Purpose | Tables |
| :--- | :--- | :--- |
| **A. Users & Events** | Organizational hierarchy, reporting lines, and events/trips/projects with participants | `departments`, `users`, `events`, `event_participants` |
| **B. Expense Submission** | Expense claims, line items with partial-approval outcomes, off-database receipt metadata, and immutable OCR extraction history | `expense_claims`, `expenses`, `receipts`, `extraction_results` |
| **C. Policy Intelligence & Verification** | Single active master policy (MVP), immutable versioned snapshots, category-scoped rules, deterministic verification runs, and compliance exceptions | `policies`, `policy_versions`, `policy_rules`, `verification_runs`, `exceptions` |
| **D. Approval & Financial Settlement** | Verification-pinned staged human approvals, approval audit trail, company advances, immutable ledger transactions, and 1:1 reimbursements | `approvals`, `approval_history`, `employee_advances`, `advance_transactions`, `reimbursements` |
| **E. Audit** | System-wide append-only log of critical business, compliance, and financial events | `audit_logs` |

**Existing Core Tables:** 19  
**Existing Core Foreign-Key Relationships:** 28  
**Authentication extension:** `user_identities` adds one ORM-mapped FK and is
included in the applied schema. Local password authentication uses the
separately migrated nullable `users.password_hash` column.

### Architecture Principles

ResolveAI enforces strict separation of responsibilities between persistence, deterministic business logic, orchestration, retrieval, and AI assistance:

- **PostgreSQL** stores all structured application data, policy metadata, approval state, audit history, and financial records.
- **SQLAlchemy ORM** defines and manages the Python database models and relational mappings.
- **Alembic** manages all version-controlled schema migrations and rollbacks.
- **Python services** execute all deterministic financial calculations, policy limit/date/eligibility checks, duplicate detection, workflow transitions, and transactional settlement updates.
- **LangGraph** coordinates multi-step agentic workflows, verification orchestration, and policy-driven approval routing.
- **RAG (Retrieval-Augmented Generation)** retrieves relevant passages from versioned policy documents and supplies source citations for explanations.
- **LLMs** assist with document understanding (normalizing OCR output, suggesting expense categories) and human-readable explanations. LLMs **must not** invent policy rules, perform authoritative financial math, or automatically approve/reject claims.
- **Human users** (Managers and Finance reviewers) make all final approval, partial-approval, exception waiver, and rejection decisions.
- **Audit history** immutably preserves important actions across submission, verification, approval, and settlement.

---

## 2. Database Technology

| Concern | Decision | Notes |
| :--- | :--- | :--- |
| **RDBMS** | **PostgreSQL (13+)** | Primary transactional datastore (ACID-compliant, core `gen_random_uuid()`, `JSONB`, partial unique indexes, `CHECK` constraints, triggers, and `TIMESTAMPTZ`). |
| **ORM** | **SQLAlchemy 2.x** | Declarative typed models with explicit foreign keys, relationships, and session-level transaction control. |
| **Migrations** | **Alembic** | Sequential, reversible, version-controlled DDL migrations run under a privileged migration role. |
| **Primary Keys** | **UUID** (`UUID`) | Generated via `uuid4` or PostgreSQL `gen_random_uuid()` (except composite PK on `event_participants`). |
| **Monetary Values** | **`NUMERIC(12,2)`** | Exact fixed-point decimal arithmetic supporting values up to `9,999,999,999.99`. Never use floating-point types for currency. |
| **Currency Codes** | **ISO 4217 (`VARCHAR(3)`)** | Uppercase 3-letter currency codes (e.g., `INR`, `USD`, `EUR`). MVP enforces a single currency across each claim, its expenses, and any linked advance. **FX conversion and exchange-rate tables are deferred to v2.** |
| **Timestamps** | **UTC `TIMESTAMPTZ`** | Stored as `TIMESTAMP WITH TIME ZONE` with database/session timezone set to `UTC`. Use `DEFAULT NOW()` on `TIMESTAMPTZ` columns — **never** use `DEFAULT (NOW() AT TIME ZONE 'utc')`, which produces a timezone-naive `TIMESTAMP` and re-interprets it in the session timezone. Calendar-only dates use `DATE`. |
| **Semi-Structured Data** | **`JSONB`** | Used for OCR payloads (`extracted_data`), rule conditions (`condition_json`), verification outputs (`results_json`), and audit snapshots (`old_values`, `new_values`). |
| **Integrity & Performance** | **FKs, `CHECK`, partial `UNIQUE`, triggers, and targeted indexes** | Enforced at PostgreSQL DDL/trigger layers wherever possible, complemented by transactional Python service validations for cross-table workflow rules. |
| **Binary Storage** | **External Object/File Storage** | Receipt images/PDFs and source policy documents are stored outside PostgreSQL; tables store opaque object keys/paths, MIME types, and lowercase SHA-256 hashes. |

---

## 3. Confirmed Design Decisions

The following finalized business, financial, and architectural decisions are confirmed requirements:

1. **Multi-expense claims:** One expense claim (`expense_claims`) can contain multiple expense line items (`expenses`).
2. **Event requirement by funding type:** `COMPANY_ADVANCE` claims **must** reference a non-null `event_id` (since company advances are allocated per event, trip, or project). `PERSONAL` claims may have a `NULL` `event_id` (standalone) or link to an event.
3. **Multiple receipts per expense:** One expense (`expenses`) can have zero, one, or multiple supporting receipts (`receipts`).
4. **Scoped company advances:** Company advances (`employee_advances`) are allocated per event, trip, or project (modeled by `events`). `employee_advances.allocated_amount` is the single source of truth for initial allocation.
5. **Conditional human approval workflow:** Approvals support **Manager** followed by **Finance**, depending on company policy. Every approval task links to a specific `verification_runs.id`. Finance approval is created only when required by policy and after Manager approval succeeds.
6. **Dual funding models:** Supports `COMPANY_ADVANCE` and `PERSONAL` claims. Each claim has strictly one `funding_type`; mixed-funding scenarios require separate claims.
7. **Line-item partial approval:** Expenses track `approval_status` (`PENDING`, `APPROVED`, `REJECTED`, `PARTIALLY_APPROVED`), `approved_amount` (`0.00 <= approved_amount <= amount`), and `review_note`. Individual approval decisions are preserved in `audit_logs`.
8. **Tax-inclusive & single-currency MVP:** `expenses.amount` is the **tax-inclusive total paid**, with `0.00 <= tax_amount <= amount`. Each claim, its expenses, and any linked advance share a single ISO 4217 currency in MVP; FX conversion and exchange-rate tables are deferred to v2.
9. **Assisted expense categorization:** Expense categories are auto-detected from OCR/receipt content and can be corrected by employees during `DRAFT` or `NEEDS_CLARIFICATION`.
10. **Missing receipts allowed with review flag:** Employees may submit an expense without an attached receipt, but deterministic verification flags it as a `MISSING_RECEIPT` exception requiring review.
11. **Single active master policy for MVP:** One active master Expense Policy (`policies.is_active = TRUE`) governs MVP claims, with travel, meals, accommodation, and other sub-policies modeled via `policy_rules.category`. At most one `ACTIVE` version is permitted per policy; published versions and rules are immutable.
12. **1:1 reimbursements:** `reimbursements` is one-to-one with `expense_claims` (`UNIQUE (claim_id)`), tracks cumulative `paid_amount`, and distinguishes `STANDARD_PERSONAL` from `ADVANCE_EXCESS`.
13. **Reimbursement summary output:** Output documents generated by ResolveAI are **Expense Claim Summaries / Reimbursement Statements**, not vendor invoices.

---

## 4. Entity Descriptions and Fields

### Legend

- **PK:** Primary Key
- **FK:** Foreign Key
- **UQ:** Unique Constraint / Unique Index
- **NN:** `NOT NULL`
- **NULL:** Nullable
- **Mutable tables** carry `updated_at TIMESTAMPTZ NN DEFAULT NOW()` (maintained by SQLAlchemy `onupdate` and/or a lightweight PostgreSQL `BEFORE UPDATE` trigger). Append-only tables (`extraction_results`, `verification_runs`, `approval_history`, `advance_transactions`, `audit_logs`) intentionally omit `updated_at`.

---

### A. Users and Events

#### `departments`
Represents organizational departments used for reporting, cost attribution, and policy scoping.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique department identifier. |
| `name` | `VARCHAR(150)` | NN | Human-readable department name (e.g., `Engineering`, `Finance`). |
| `code` | `VARCHAR(50)` | NN, UQ | Short unique department code (e.g., `ENG`, `FIN`). |

#### `users`
Stores employees, managers, finance reviewers, and administrators. Supports hierarchical reporting lines via a self-referencing `manager_id`.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique user identifier. |
| `employee_code` | `VARCHAR(50)` | NN, UQ | Unique organization-issued employee identifier. |
| `full_name` | `VARCHAR(200)` | NN | Employee full legal/display name. |
| `email` | `VARCHAR(255)` | NN, UQ (`LOWER(email)`) | Unique work email address enforced case-insensitively via `uq_users_email_lower`. |
| `department_id` | `UUID` | FK → `departments.id`, NN | Department the user belongs to. |
| `manager_id` | `UUID` | FK → `users.id`, NULL | Direct reporting manager (`NULL` for top-level executives; cannot equal `id`). |
| `role` | `VARCHAR(50)` | NN | Application role (`EMPLOYEE`, `MANAGER`, `FINANCE`, `ADMIN`). |
| `password_hash` | `VARCHAR(255)` | NULL | Optional Argon2id hash for local authentication; plaintext passwords are never stored. |
| `is_active` | `BOOLEAN` | NN, DEFAULT `TRUE` | Indicates whether the user account is active. |
| `updated_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp of last profile/role update. |

**Authentication & RBAC Note:** The current MVP uses local email/password
authentication with Argon2id hashes in `users.password_hash` and signed JWT
access tokens. Plaintext passwords are not stored. The `user_identities`
extension is migrated for a future external identity provider; Google OIDC
login is not implemented. `users.role` and `users.is_active` remain
authoritative. All elevated roles (`MANAGER`, `FINANCE`, `ADMIN`) retain
`EMPLOYEE` rights to submit their own claims, subject to strict no-self-approval
rules.

#### `user_identities` (migrated authentication extension)
Maps one external OIDC identity to an existing ResolveAI user. The table is
present in the current schema; Google OIDC login and identity linking remain
future functionality.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Identity mapping identifier. |
| `user_id` | `UUID` | FK → `users.id`, NN, `ON DELETE CASCADE` | Administrator-provisioned ResolveAI account. |
| `issuer` | `VARCHAR(255)` | NN, nonblank | Canonical Google OIDC issuer. |
| `subject` | `VARCHAR(255)` | NN, nonblank | Exact Google `sub`; not email. |
| `created_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | Time the identity mapping was created. |

Database constraints enforce `UNIQUE (issuer, subject)`, `UNIQUE (user_id, issuer)` (one identity per issuer per user), and nonblank issuer/subject values. Do not store Google access/refresh tokens, passwords, or an email-based identity key here.

#### `events`
Models company events, business trips, offsites, or projects against which expense claims and company advances may be grouped.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique event/trip/project identifier. |
| `event_code` | `VARCHAR(50)` | NN, UQ | Short unique business code for the event/trip/project. |
| `name` | `VARCHAR(200)` | NN | Event, trip, or project title. |
| `description` | `TEXT` | NULL | Optional scope, location, or purpose description. |
| `start_date` | `DATE` | NN | Event start date. |
| `end_date` | `DATE` | NN | Event end date (`end_date >= start_date`). |
| `owner_id` | `UUID` | FK → `users.id`, NN | User accountable for the event/trip/project. |
| `status` | `VARCHAR(40)` | NN | Lifecycle status (`PLANNED`, `ACTIVE`, `COMPLETED`, `CANCELLED`). |
| `updated_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp of last update. |

#### `event_participants`
Junction table associating multiple users with an event, trip, or project and capturing their role in it.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `event_id` | `UUID` | PK, FK → `events.id`, NN | Associated event/trip/project. |
| `user_id` | `UUID` | PK, FK → `users.id`, NN | Participating user. |
| `participant_role` | `VARCHAR(50)` | NN | Role within the event (`ORGANIZER`, `ATTENDEE`, `COORDINATOR`). |

---

### B. Expense Submission

#### `expense_claims`
Header record representing a single submission package owned by one employee. Holds one funding type and groups one or more expense line items once submitted.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique claim identifier. |
| `claim_number` | `VARCHAR(50)` | NN, UQ | Human-readable unique claim reference (e.g., `CLM-2026-0001`). |
| `employee_id` | `UUID` | FK → `users.id`, NN | Submitting employee (**immutable after creation**). |
| `event_id` | `UUID` | FK → `events.id`, NULL | Required when `funding_type = 'COMPANY_ADVANCE'`; optional when `funding_type = 'PERSONAL'`. |
| `funding_type` | `VARCHAR(30)` | NN | Strictly `COMPANY_ADVANCE` or `PERSONAL`. |
| `status` | `VARCHAR(40)` | NN, DEFAULT `'DRAFT'` | Claim lifecycle status (see [Section 8](#8-status-definitions)). |
| `currency` | `VARCHAR(3)` | NN | ISO 4217 currency code shared by all expenses and any linked advance (MVP). |
| `submitted_at` | `TIMESTAMPTZ` | NULL | UTC timestamp of initial submission (`NOT NULL` for all statuses other than `DRAFT`; **preserved on resubmission** after clarification). |
| `created_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp when the draft claim was created. |
| `updated_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp of last status or header update. |

**Domain Rules:**
- One claim must use exactly one `funding_type`. Mixed-funding scenarios require separate claims.
- `COMPANY_ADVANCE` claims **must** specify a non-null `event_id` (`CHECK (funding_type <> 'COMPANY_ADVANCE' OR event_id IS NOT NULL)`).
- A `DRAFT` claim may exist with zero expenses while being assembled, but once submitted it **must** contain at least one row in `expenses`.
- `employee_id` cannot be changed after creation (prevents bypassing the self-approval trigger).

#### `expenses`
Individual employee-confirmed expense line item belonging to an expense claim. Also stores the final human approval outcome per line item to support `PARTIALLY_APPROVED` claims cleanly.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique expense line item identifier. |
| `claim_id` | `UUID` | FK → `expense_claims.id`, NN | Parent expense claim. |
| `category` | `VARCHAR(100)` | NN | Expense category (auto-detected initially; editable by employee during `DRAFT` or `NEEDS_CLARIFICATION`). |
| `vendor_name` | `VARCHAR(200)` | NN | Merchant or vendor name. |
| `amount` | `NUMERIC(12,2)` | NN | **Tax-inclusive total amount paid** (`amount > 0`). |
| `currency` | `VARCHAR(3)` | NN | ISO 4217 currency code (must equal parent `expense_claims.currency` in MVP). |
| `transaction_date` | `DATE` | NN | Date the expense was incurred. |
| `description` | `TEXT` | NULL | Business purpose or line-item explanation. |
| `payment_method` | `VARCHAR(50)` | NULL | Payment instrument (e.g., `CASH`, `UPI`, `PERSONAL_CARD`, `COMPANY_CARD`, `BANK_TRANSFER`). |
| `tax_amount` | `NUMERIC(12,2)` | NN, DEFAULT `0.00` | Tax portion included inside `amount` (`0.00 <= tax_amount <= amount`). |
| `invoice_number` | `VARCHAR(100)` | NULL | Vendor receipt/invoice reference number if present. |
| `approval_status` | `VARCHAR(30)` | NN, DEFAULT `'PENDING'` | Line-item decision (`PENDING`, `APPROVED`, `REJECTED`, `PARTIALLY_APPROVED`). |
| `approved_amount` | `NUMERIC(12,2)` | NULL | Human-approved line-item amount (`0.00 <= approved_amount <= amount`; `NULL` while `PENDING`). |
| `review_note` | `TEXT` | NULL | Reviewer note explaining line-item reduction or rejection. |
| `updated_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp of last employee edit or reviewer decision. |

**Domain Rules:**
- Employee-confirmed values are stored strictly separately from raw OCR output (`extraction_results`).
- Employees may edit expense details (including overriding auto-detected `category`) **only** while the parent claim is in `DRAFT` or `NEEDS_CLARIFICATION`.
- `expenses.amount` is always the **tax-inclusive total paid**. Never add `tax_amount` on top of `amount` during aggregation.
- Individual approval decisions (who approved/rejected/reduced each expense and when) **must** be recorded in `audit_logs`.
- When a claim is resubmitted from `NEEDS_CLARIFICATION`, any edited expense resets `approval_status = 'PENDING'`, `approved_amount = NULL`, and `review_note = NULL` inside the resubmission transaction.
- An expense may have zero rows in `receipts`, triggering a `MISSING_RECEIPT` exception during verification.

#### `receipts`
Metadata registry for uploaded supporting receipt files. Actual file binaries live outside PostgreSQL.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique receipt identifier. |
| `expense_id` | `UUID` | FK → `expenses.id`, NN | Parent expense line item (multiple receipts supported per expense). |
| `file_name` | `VARCHAR(255)` | NN | Sanitized original uploaded file name (display metadata only; never used as a storage path). |
| `file_path` | `TEXT` | NN | Opaque external storage key or object URI. |
| `mime_type` | `VARCHAR(100)` | NN | Validated MIME type (e.g., `image/jpeg`, `image/png`, `application/pdf`). |
| `file_hash` | `VARCHAR(64)` | NN | Lowercase SHA-256 hex digest (`^[a-f0-9]{64}$`) for integrity and duplicate detection. |
| `uploaded_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp of upload. |
| `ocr_status` | `VARCHAR(40)` | NN, DEFAULT `'UPLOADED'` | Receipt processing status (see [Section 8](#8-status-definitions)). |
| `updated_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp of last `ocr_status` change. |

> **Optional Post-MVP Fields:** `file_size_bytes` on `receipts` (for upload quota auditing) and `source_extraction_id` on `expenses` (for OCR accuracy benchmarking) may be added in a future iteration without altering core relationships.

#### `extraction_results`
Append-only OCR and document-extraction history for each receipt. Preserves every extraction attempt separately from employee-confirmed expense data.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique extraction attempt identifier. |
| `receipt_id` | `UUID` | FK → `receipts.id`, NN | Receipt processed by the extraction engine. |
| `engine_name` | `VARCHAR(100)` | NN | OCR/extraction engine or pipeline version identifier. |
| `raw_text` | `TEXT` | NULL | Full raw text output returned by the OCR engine. |
| `extracted_data` | `JSONB` | NN | Structured extracted fields (e.g., `vendor_name`, `transaction_date`, `amount`, `tax_amount`, `invoice_number`, `suggested_category`, `line_items`). |
| `confidence_score` | `NUMERIC(5,4)` | NULL | Normalized overall extraction confidence (`0.0000` to `1.0000`). |
| `validation_status` | `VARCHAR(40)` | NN | Automated sanity-validation outcome (`VALID`, `NEEDS_REVIEW`, `INVALID`). |
| `created_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp when extraction completed. |

**Domain Rule:** Strictly append-only. Employee corrections on `expenses` never modify `extraction_results`. Compare `extracted_data.suggested_category` against `expenses.category` (logged via `audit_logs` on `OCR_CONFIRMED`) to audit category corrections.

---

### C. Policy Intelligence and Verification

#### `policies`
Logical catalog of company expense policies. **For the MVP, ResolveAI operates with one active master Expense Policy** (`is_active = TRUE`), grouping travel, meals, accommodation, and other sub-policies under `policy_rules.category`.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique policy identifier. |
| `policy_name` | `VARCHAR(200)` | NN, UQ (`LOWER(policy_name)`) | Unique policy display title (e.g., `ResolveAI Master Expense Policy`). |
| `description` | `TEXT` | NULL | Summary of what the policy governs. |
| `is_active` | `BOOLEAN` | NN, DEFAULT `TRUE` | MVP permits at most one `TRUE` row via partial unique index. |
| `updated_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp of last update. |

> **v2 Extensibility:** Concurrent multi-policy verification (e.g., separate active Travel Policy and Meal Policy simultaneously) is deferred to v2 by relaxing the single-active-policy index and introducing a `verification_run_policy_versions` junction table.

#### `policy_versions`
Versioned snapshots of the policy document and its effective window. At most one version per policy may be `ACTIVE`. Once a version leaves `DRAFT`, its content becomes **immutable**.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique policy version identifier. |
| `policy_id` | `UUID` | FK → `policies.id`, NN | Parent policy record. |
| `version_number` | `INTEGER` | NN | Sequential positive version number per policy (`version_number > 0`, `UNIQUE (policy_id, version_number)`). |
| `document_path` | `TEXT` | NN | External storage key/URI of the source policy document used by RAG ingestion (immutable once published). |
| `effective_from` | `DATE` | NN | Inclusive start date when this version takes effect. |
| `effective_to` | `DATE` | NULL | Optional inclusive end date when superseded (`effective_to IS NULL OR effective_to >= effective_from`). |
| `status` | `VARCHAR(40)` | NN | Lifecycle status (`DRAFT`, `ACTIVE`, `SUPERSEDED`, `ARCHIVED`). |
| `updated_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp of last permitted status change (e.g., `ACTIVE` → `SUPERSEDED`). |

**Immutability Rule:** Only `DRAFT` versions may have content columns edited. Once published (`ACTIVE`, `SUPERSEDED`, `ARCHIVED`), a PostgreSQL trigger blocks any `DELETE` and blocks `UPDATE` on every column except forward lifecycle `status` transitions (`ACTIVE → SUPERSEDED`, `SUPERSEDED → ARCHIVED`), `effective_to` when closing an `ACTIVE` version, and `updated_at`.

#### `policy_rules`
Structured, machine-readable rules belonging to a specific policy version and executed deterministically in Python. Sub-policies (travel, meals, accommodation, etc.) are represented via `category`.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique rule identifier. |
| `policy_version_id` | `UUID` | FK → `policy_versions.id`, NN | Policy version owning this rule. |
| `rule_code` | `VARCHAR(80)` | NN | Stable rule code (`UNIQUE (policy_version_id, rule_code)`). |
| `category` | `VARCHAR(100)` | NULL | Sub-policy category (e.g., `TRAVEL`, `MEALS`, `ACCOMMODATION`; `NULL` for claim-wide rules). |
| `condition_json` | `JSONB` | NN | Deterministic parameters (caps, date bounds, receipt requirements, approval-routing triggers such as Finance threshold). |
| `severity` | `VARCHAR(30)` | NN | Rule severity (`INFO`, `WARNING`, `ERROR`, `CRITICAL`). |
| `description` | `TEXT` | NN | Human-readable rule explanation mapped to source policy text. |

**Domain & Immutability Rules:**
- Deterministic Python rules evaluate numerical limits, date windows, missing receipts, duplicate checks, and approval routing. RAG retrieves supporting policy clauses and citations. The LLM **must not** invent policy rules.
- `INSERT`, `UPDATE`, and `DELETE` on `policy_rules` are blocked by a PostgreSQL trigger whenever the parent `policy_versions.status <> 'DRAFT'`.

#### `verification_runs`
Append-only history of automated policy compliance checks executed against a claim, pinned to the exact policy version used.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique verification run identifier. |
| `claim_id` | `UUID` | FK → `expense_claims.id`, NN | Claim evaluated. |
| `policy_version_id` | `UUID` | FK → `policy_versions.id`, NN | Exact master policy version applied during this run. |
| `run_number` | `INTEGER` | NN | Sequential positive run number per claim (`run_number > 0`, `UNIQUE (claim_id, run_number)`). |
| `overall_status` | `VARCHAR(40)` | NN | Aggregate verification outcome (see [Section 8](#8-status-definitions)). |
| `results_json` | `JSONB` | NN | Structured per-rule evaluation outputs, deterministic totals, approval-routing recommendation, and RAG citations/passages. |
| `created_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp when verification run completed. |

#### `exceptions`
Individual compliance findings or review flags generated during a verification run (e.g., missing receipt, over-limit meal, duplicate receipt hash, date outside event window).

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique exception identifier. |
| `verification_run_id` | `UUID` | FK → `verification_runs.id`, NN | Verification run that detected this exception. |
| `expense_id` | `UUID` | FK → `expenses.id`, NULL | Specific expense item (`NULL` for claim-level exceptions; when non-null, must belong to `verification_runs.claim_id`). |
| `exception_type` | `VARCHAR(80)` | NN | Standardized type code (e.g., `MISSING_RECEIPT`, `AMOUNT_LIMIT_EXCEEDED`, `DATE_OUT_OF_RANGE`, `DUPLICATE_RECEIPT`). |
| `severity` | `VARCHAR(30)` | NN | Exception severity (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`). |
| `description` | `TEXT` | NN | Clear finding description with rule code and/or policy citation (redacted for cross-user privacy when shown to employees). |
| `status` | `VARCHAR(40)` | NN, DEFAULT `'OPEN'` | Resolution status (see [Section 8](#8-status-definitions)). |
| `resolution_note` | `TEXT` | NULL | Human reviewer note explaining resolution or waiver justification. |
| `updated_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp of last status/note update. |

**Severity Mapping (`policy_rules.severity` → `exceptions.severity`):**

| `policy_rules.severity` | `exceptions.severity` | Behavior |
| :--- | :--- | :--- |
| `INFO` | `LOW` | Informational only; recorded in `results_json` (exception row optional, non-blocking). |
| `WARNING` | `MEDIUM` | Flagged for reviewer visibility; non-blocking warning (`overall_status` at least `WARNING`). |
| `ERROR` | `HIGH` | Policy violation requiring resolution, partial adjustment, waiver, or rejection. |
| `CRITICAL` | `CRITICAL` | Hard compliance blocker (e.g., potential fraud/duplicate payout) requiring explicit Finance/Admin review. |

---

### D. Approval and Financial Settlement

#### `approvals`
Tracks human approval tasks assigned for a claim at each policy-defined stage (`MANAGER`, `FINANCE`), pinned to the exact `verification_run_id` reviewed.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique approval task identifier. |
| `claim_id` | `UUID` | FK → `expense_claims.id`, NN | Claim under review. |
| `verification_run_id` | `UUID` | FK → `verification_runs.id`, NN | Exact verification snapshot reviewed by this approver (must belong to `claim_id`). |
| `approver_id` | `UUID` | FK → `users.id`, NN | Assigned human reviewer (must not equal `expense_claims.employee_id`). |
| `approval_stage` | `VARCHAR(40)` | NN | Workflow stage (`MANAGER`, `FINANCE`). |
| `status` | `VARCHAR(40)` | NN, DEFAULT `'PENDING'` | Task decision status (see [Section 8](#8-status-definitions)). |
| `comments` | `TEXT` | NULL | Reviewer rationale, clarification request, or rejection note. |
| `acted_at` | `TIMESTAMPTZ` | NULL | UTC timestamp of decision or cancellation (`NULL` iff `status = 'PENDING'`). |
| `updated_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp of last update. |

**Approval Workflow & Resubmission Rules:**
- Only one `PENDING` task is permitted per `(claim_id, approval_stage)` via a partial unique index.
- Create a `FINANCE` task **only** when required by policy rules and after the `MANAGER` stage completes with `APPROVED` (or `PARTIALLY_APPROVED`).
- When a claim is returned via `RETURNED_FOR_CLARIFICATION` (`expense_claims.status = 'NEEDS_CLARIFICATION'`) and later resubmitted:
  1. Cancel any outstanding `PENDING` approval tasks (`status = 'CANCELLED'`, `acted_at = NOW()`, log in `approval_history`).
  2. **Preserve** the original `expense_claims.submitted_at`.
  3. Create a **new** `verification_runs` row with incremented `run_number`.
  4. Create a **new** `MANAGER` approval task linked to the new `verification_run_id`.
  5. Route to `FINANCE` only when required by policy after `MANAGER` approval succeeds.
- No LLM may create an `APPROVED` or `REJECTED` decision.

#### `approval_history`
Append-only transition log recording every status change on an approval task.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique history entry identifier. |
| `approval_id` | `UUID` | FK → `approvals.id`, NN | Approval task whose status changed. |
| `previous_status` | `VARCHAR(40)` | NULL | Prior status (`NULL` on initial creation). |
| `new_status` | `VARCHAR(40)` | NN | Resulting status after transition. |
| `changed_by` | `UUID` | FK → `users.id`, NN | User who triggered the transition. |
| `comments` | `TEXT` | NULL | Optional transition comments. |
| `created_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp of transition. |

#### `employee_advances`
Tracks company advance allocations issued to an employee for a specific event, trip, or project. **`allocated_amount` is the single source of truth for the initial advance allocation.**

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique advance identifier. |
| `employee_id` | `UUID` | FK → `users.id`, NN | Employee receiving the company advance. |
| `event_id` | `UUID` | FK → `events.id`, NN | Event, trip, or project this advance is allocated to. |
| `allocated_amount` | `NUMERIC(12,2)` | NN | Initial principal amount issued (`allocated_amount > 0`). Single source of truth (no duplicate `ALLOCATION` ledger entry). |
| `currency` | `VARCHAR(3)` | NN | ISO 4217 currency code (must match reconciled claim/expense currency in MVP). |
| `allocated_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp when the advance was issued. |
| `status` | `VARCHAR(40)` | NN, DEFAULT `'ACTIVE'` | Advance lifecycle status (see [Section 8](#8-status-definitions)). |
| `updated_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp of last status change. |

#### `advance_transactions`
Append-only financial ledger recording **post-allocation** movements against a company advance (expense deductions, top-ups, employee cash returns, and explicit directional adjustments).

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique ledger transaction identifier. |
| `advance_id` | `UUID` | FK → `employee_advances.id`, NN | Advance account affected. |
| `expense_id` | `UUID` | FK → `expenses.id`, NULL | Required (`NOT NULL`) when `transaction_type = 'EXPENSE_DEDUCTION'`; `NULL` for non-expense entries. |
| `transaction_type` | `VARCHAR(40)` | NN | `EXPENSE_DEDUCTION`, `RETURN_FROM_EMPLOYEE`, `TOP_UP`, `ADJUSTMENT_CREDIT`, or `ADJUSTMENT_DEBIT`. |
| `amount` | `NUMERIC(12,2)` | NN | Strictly positive magnitude (`amount > 0`); direction is determined strictly by `transaction_type`. |
| `reference` | `VARCHAR(120)` | NULL | Bank/ERP reference, claim number, or reconciliation batch ID. |
| `created_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp when ledger entry was recorded. |

**Domain Rules:**
- `ALLOCATION` is intentionally excluded — `employee_advances.allocated_amount` holds the initial allocation to prevent double-counting.
- Generic unsigned `ADJUSTMENT` is excluded — use `ADJUSTMENT_CREDIT` (increases advance balance) or `ADJUSTMENT_DEBIT` (reduces remaining balance).
- Every `EXPENSE_DEDUCTION` row must reference an approved/partially-approved expense belonging to the **same `employee_id`**, **same `event_id`**, and a **`COMPANY_ADVANCE`** claim, with `amount = expenses.approved_amount` (and `currency` matching `employee_advances.currency`).
- Strictly append-only; corrections are posted as compensating `ADJUSTMENT_CREDIT` / `ADJUSTMENT_DEBIT` entries.

#### `reimbursements`
One-to-one payout record per approved claim requiring disbursement (`STANDARD_PERSONAL` or Finance-approved `ADVANCE_EXCESS`). Tracks cumulative `paid_amount` to support both partial and full settlement without duplicate reimbursement rows.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique reimbursement record identifier. |
| `claim_id` | `UUID` | FK → `expense_claims.id`, NN, UQ | Approved claim being reimbursed (**1:1 via `UNIQUE (claim_id)`**). |
| `employee_id` | `UUID` | FK → `users.id`, NN | Payee employee (must equal `expense_claims.employee_id`). |
| `reimbursement_type` | `VARCHAR(30)` | NN | `STANDARD_PERSONAL` or `ADVANCE_EXCESS`. |
| `approved_amount` | `NUMERIC(12,2)` | NN | Human-approved payable amount (`approved_amount > 0`). |
| `paid_amount` | `NUMERIC(12,2)` | NN, DEFAULT `0.00` | Cumulative disbursed amount (`0.00 <= paid_amount <= approved_amount`). |
| `status` | `VARCHAR(40)` | NN, DEFAULT `'PENDING'` | Payout status (see [Section 8](#8-status-definitions)). |
| `payment_reference` | `VARCHAR(120)` | NULL | External payment/UTR/bank transfer reference. |
| `paid_at` | `TIMESTAMPTZ` | NULL | UTC timestamp of latest/final disbursement (`NOT NULL` when `PARTIALLY_PAID` or `PAID`). |
| `updated_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp of last payout status update. |

**Domain Note:** Inherits currency from `expense_claims.currency` (MVP single-currency rule). ResolveAI generates an **Expense Claim Summary / Reimbursement Statement** from the claim, approved line items, advance reconciliation, and reimbursement record — never a vendor invoice.

---

### E. Audit

#### `audit_logs`
Append-only chronological audit trail capturing security-relevant, workflow, compliance, and financial events across the entire platform.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK, NN | Unique audit record identifier. |
| `actor_id` | `UUID` | FK → `users.id`, NULL | Acting user (`NULL` permitted only for automated system/background jobs). |
| `entity_type` | `VARCHAR(80)` | NN | Logical entity name (e.g., `expense_claim`, `expense`, `receipt`, `verification_run`, `exception`, `approval`, `advance_transaction`, `reimbursement`). |
| `entity_id` | `UUID` | NN | Primary key of the affected entity (polymorphic reference; no FK constraint). |
| `action` | `VARCHAR(80)` | NN | Action performed (e.g., `CLAIM_SUBMITTED`, `EXPENSE_UPDATED`, `RECEIPT_UPLOADED`, `OCR_CONFIRMED`, `VERIFICATION_COMPLETED`, `EXCEPTION_RESOLVED`, `EXPENSE_DECIDED`, `APPROVAL_DECIDED`, `ADVANCE_RECONCILED`, `PAYMENT_RECORDED`). |
| `old_values` | `JSONB` | NULL | Previous state snapshot prior to mutation. |
| `new_values` | `JSONB` | NULL | New state snapshot after mutation. |
| `created_at` | `TIMESTAMPTZ` | NN, DEFAULT `NOW()` | UTC timestamp when the audited event occurred. |

---

## 5. Entity Relationships & `ON DELETE` Matrix

The existing core schema has **28 foreign-key relationships** mirrored in the Mermaid ER diagram ([Section 6](#6-mermaid-er-diagram)). The mapped `user_identities.user_id` FK adds one relationship to the model; it remains unapplied until a separately reviewed migration is created and approved.

| # | Parent Entity | Child Entity | Cardinality | Foreign Key | `ON DELETE` Behavior | Notes |
| :---: | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `departments` | `users` | One-to-many | `users.department_id` | `RESTRICT` | Prevents deleting departments with assigned users. |
| 2 | `users` | `users` | Optional one-to-many | `users.manager_id` (`NULL`) | `SET NULL` | Manager hierarchy; direct self-management blocked by `CHECK`. |
| 3 | `users` | `events` | One-to-many | `events.owner_id` | `RESTRICT` | Preserves accountable owner on events. |
| 4 | `events` | `event_participants` | One-to-many | `event_participants.event_id` | `CASCADE` | Removing an unused/draft event cleans up its participant links. |
| 5 | `users` | `event_participants` | One-to-many | `event_participants.user_id` | `RESTRICT` | Preserves historical participation records. |
| 6 | `users` | `expense_claims` | One-to-many | `expense_claims.employee_id` | `RESTRICT` | Protects claim ownership history (`employee_id` immutable). |
| 7 | `events` | `expense_claims` | Optional one-to-many | `expense_claims.event_id` (`NULL`) | `RESTRICT` | Required for `COMPANY_ADVANCE`; optional for `PERSONAL`. |
| 8 | `expense_claims` | `expenses` | One-to-many | `expenses.claim_id` | `RESTRICT` | Protects submitted claims; `DRAFT` item removal handled explicitly by service. |
| 9 | `expenses` | `receipts` | One-to-many | `receipts.expense_id` | `RESTRICT` | Protects uploaded receipt evidence. |
| 10 | `receipts` | `extraction_results` | One-to-many | `extraction_results.receipt_id` | `RESTRICT` | Preserves immutable OCR extraction history. |
| 11 | `policies` | `policy_versions` | One-to-many | `policy_versions.policy_id` | `RESTRICT` | Preserves policy version history. |
| 12 | `policy_versions` | `policy_rules` | One-to-many | `policy_rules.policy_version_id` | `RESTRICT` | Preserves deterministic rule sets per version. |
| 13 | `policy_versions` | `verification_runs` | One-to-many | `verification_runs.policy_version_id` | `RESTRICT` | Pins exact policy version used during verification. |
| 14 | `expense_claims` | `verification_runs` | One-to-many | `verification_runs.claim_id` | `RESTRICT` | Preserves every verification run across resubmissions. |
| 15 | `verification_runs` | `exceptions` | One-to-many | `exceptions.verification_run_id` | `RESTRICT` | Preserves compliance findings per verification run. |
| 16 | `expenses` | `exceptions` | Optional one-to-many | `exceptions.expense_id` (`NULL`) | `RESTRICT` | `NULL` represents a claim-level exception. |
| 17 | `expense_claims` | `approvals` | One-to-many | `approvals.claim_id` | `RESTRICT` | Preserves staged and cancelled approval tasks. |
| 18 | `users` | `approvals` | One-to-many | `approvals.approver_id` | `RESTRICT` | Preserves reviewer identity on approvals. |
| 19 | `verification_runs` | `approvals` | One-to-many | `approvals.verification_run_id` | `RESTRICT` | Pins exact verification snapshot reviewed by approver. |
| 20 | `approvals` | `approval_history` | One-to-many | `approval_history.approval_id` | `RESTRICT` | Preserves immutable transition log. |
| 21 | `users` | `approval_history` | One-to-many | `approval_history.changed_by` | `RESTRICT` | Identifies user responsible for each approval transition. |
| 22 | `users` | `employee_advances` | One-to-many | `employee_advances.employee_id` | `RESTRICT` | Preserves advance recipient history. |
| 23 | `events` | `employee_advances` | One-to-many | `employee_advances.event_id` | `RESTRICT` | Scopes every advance to an event, trip, or project. |
| 24 | `employee_advances` | `advance_transactions` | One-to-many | `advance_transactions.advance_id` | `RESTRICT` | Preserves immutable advance ledger entries. |
| 25 | `expenses` | `advance_transactions` | Optional one-to-many | `advance_transactions.expense_id` (`NULL`) | `RESTRICT` | At most one `EXPENSE_DEDUCTION` per `expense_id` via partial unique index. |
| 26 | `expense_claims` | `reimbursements` | One-to-one (optional child) | `reimbursements.claim_id` (`UQ`) | `RESTRICT` | At most one reimbursement record per claim (`STANDARD_PERSONAL` or `ADVANCE_EXCESS`). |
| 27 | `users` | `reimbursements` | One-to-many | `reimbursements.employee_id` | `RESTRICT` | Must match parent `expense_claims.employee_id`. |
| 28 | `users` | `audit_logs` | Optional one-to-many | `audit_logs.actor_id` (`NULL`) | `SET NULL` | Preserves audit history even if a user record were ever purged (soft-delete preferred). |
| 29 | `users` | `user_identities` | One-to-many | `user_identities.user_id` | `CASCADE` | Migrated authentication extension; external OIDC login is future work. |

---

## 6. Mermaid ER Diagram

```mermaid
erDiagram
    departments {
        uuid id PK
        varchar name
        varchar code UK
    }

    users {
        uuid id PK
        varchar employee_code UK
        varchar full_name
        varchar email UK
        uuid department_id FK
        uuid manager_id FK
        varchar role
        boolean is_active
        timestamptz updated_at
    }

    %% ORM authentication extension; not yet present in the migrated database.
    user_identities {
        uuid id PK
        uuid user_id FK
        varchar issuer UK
        varchar subject UK
        timestamptz created_at
    }

    events {
        uuid id PK
        varchar event_code UK
        varchar name
        text description
        date start_date
        date end_date
        uuid owner_id FK
        varchar status
        timestamptz updated_at
    }

    event_participants {
        uuid event_id PK,FK
        uuid user_id PK,FK
        varchar participant_role
    }

    expense_claims {
        uuid id PK
        varchar claim_number UK
        uuid employee_id FK
        uuid event_id FK
        varchar funding_type
        varchar status
        varchar currency
        timestamptz submitted_at
        timestamptz created_at
        timestamptz updated_at
    }

    expenses {
        uuid id PK
        uuid claim_id FK
        varchar category
        varchar vendor_name
        numeric amount
        varchar currency
        date transaction_date
        text description
        varchar payment_method
        numeric tax_amount
        varchar invoice_number
        varchar approval_status
        numeric approved_amount
        text review_note
        timestamptz updated_at
    }

    receipts {
        uuid id PK
        uuid expense_id FK
        varchar file_name
        text file_path
        varchar mime_type
        varchar file_hash
        timestamptz uploaded_at
        varchar ocr_status
        timestamptz updated_at
    }

    extraction_results {
        uuid id PK
        uuid receipt_id FK
        varchar engine_name
        text raw_text
        jsonb extracted_data
        numeric confidence_score
        varchar validation_status
        timestamptz created_at
    }

    policies {
        uuid id PK
        varchar policy_name UK
        text description
        boolean is_active
        timestamptz updated_at
    }

    policy_versions {
        uuid id PK
        uuid policy_id FK
        integer version_number
        text document_path
        date effective_from
        date effective_to
        varchar status
        timestamptz updated_at
    }

    policy_rules {
        uuid id PK
        uuid policy_version_id FK
        varchar rule_code
        varchar category
        jsonb condition_json
        varchar severity
        text description
    }

    verification_runs {
        uuid id PK
        uuid claim_id FK
        uuid policy_version_id FK
        integer run_number
        varchar overall_status
        jsonb results_json
        timestamptz created_at
    }

    exceptions {
        uuid id PK
        uuid verification_run_id FK
        uuid expense_id FK
        varchar exception_type
        varchar severity
        text description
        varchar status
        text resolution_note
        timestamptz updated_at
    }

    approvals {
        uuid id PK
        uuid claim_id FK
        uuid verification_run_id FK
        uuid approver_id FK
        varchar approval_stage
        varchar status
        text comments
        timestamptz acted_at
        timestamptz updated_at
    }

    approval_history {
        uuid id PK
        uuid approval_id FK
        varchar previous_status
        varchar new_status
        uuid changed_by FK
        text comments
        timestamptz created_at
    }

    employee_advances {
        uuid id PK
        uuid employee_id FK
        uuid event_id FK
        numeric allocated_amount
        varchar currency
        timestamptz allocated_at
        varchar status
        timestamptz updated_at
    }

    advance_transactions {
        uuid id PK
        uuid advance_id FK
        uuid expense_id FK
        varchar transaction_type
        numeric amount
        varchar reference
        timestamptz created_at
    }

    reimbursements {
        uuid id PK
        uuid claim_id FK,UK
        uuid employee_id FK
        varchar reimbursement_type
        numeric approved_amount
        numeric paid_amount
        varchar status
        varchar payment_reference
        timestamptz paid_at
        timestamptz updated_at
    }

    audit_logs {
        uuid id PK
        uuid actor_id FK
        varchar entity_type
        uuid entity_id
        varchar action
        jsonb old_values
        jsonb new_values
        timestamptz created_at
    }

    departments ||--o{ users : "contains"
    users |o--o{ users : "manages"
    users ||--o{ user_identities : "maps external identities"
    users ||--o{ events : "owns"
    events ||--o{ event_participants : "has participants"
    users ||--o{ event_participants : "participates in"

    users ||--o{ expense_claims : "submits"
    events |o--o{ expense_claims : "groups optionally"
    expense_claims ||--o{ expenses : "contains"
    expenses ||--o{ receipts : "supported by"
    receipts ||--o{ extraction_results : "extracted into"

    policies ||--o{ policy_versions : "versioned by"
    policy_versions ||--o{ policy_rules : "defines"
    policy_versions ||--o{ verification_runs : "applied in"
    expense_claims ||--o{ verification_runs : "verified by"
    verification_runs ||--o{ exceptions : "raises"
    expenses |o--o{ exceptions : "flagged optionally"

    expense_claims ||--o{ approvals : "reviewed via"
    users ||--o{ approvals : "assigned as approver"
    verification_runs ||--o{ approvals : "backs decision"
    approvals ||--o{ approval_history : "logs transitions"
    users ||--o{ approval_history : "changes approval status"

    users ||--o{ employee_advances : "receives"
    events ||--o{ employee_advances : "funds"
    employee_advances ||--o{ advance_transactions : "tracked by"
    expenses |o--o{ advance_transactions : "reconciles optionally"

    expense_claims ||--o| reimbursements : "settles via"
    users ||--o{ reimbursements : "paid to"

    users |o--o{ audit_logs : "records actions"
```

---

## 7. Financial Calculations

All financial calculations are executed deterministically by Python services inside PostgreSQL transactions using `decimal.Decimal` matching `NUMERIC(12,2)` precision. LLMs never compute authoritative balances or payable totals. All sums operate within a **single currency** in the MVP (no FX conversion; `expenses.amount` is tax-inclusive total paid, so `tax_amount` is **never** added on top of `amount`).

### 7.1 Company Advance Calculations

For each `employee_advances` record (linked to `COMPANY_ADVANCE` claims for the same `employee_id` and `event_id`):

```text
total_funded      = allocated_amount + SUM(TOP_UP) + SUM(ADJUSTMENT_CREDIT)
total_settled     = SUM(EXPENSE_DEDUCTION) + SUM(RETURN_FROM_EMPLOYEE) + SUM(ADJUSTMENT_DEBIT)
remaining_balance = total_funded - total_settled
```

- **`allocated_amount`**: `employee_advances.allocated_amount` (single source of truth; no `ALLOCATION` ledger row is written).
- **`EXPENSE_DEDUCTION`**: Sum of `advance_transactions.amount` where `transaction_type = 'EXPENSE_DEDUCTION'`, each linked to one unique approved/partially-approved expense (`amount = expenses.approved_amount`).
- **Interpretation:**
  - `remaining_balance > 0`: Unspent company funds remain; employee returns the balance via `RETURN_FROM_EMPLOYEE`, moving the advance to `SETTLED` once `remaining_balance = 0`.
  - `remaining_balance = 0`: Advance is fully reconciled (`SETTLED`).
  - `remaining_balance < 0`: Approved company-advance expenses exceeded funded advance balance. **Only when Finance explicitly approves** the excess may a single `reimbursements` row be created with `reimbursement_type = 'ADVANCE_EXCESS'` and `approved_amount <= ABS(remaining_balance)`.

### 7.2 Reimbursement Calculations

`reimbursements` is strictly **1:1 with `expense_claims`** (`UNIQUE (claim_id)`) and supports two mutually exclusive types:

1. **`STANDARD_PERSONAL`** (`expense_claims.funding_type = 'PERSONAL'`):
   ```text
   approved_personal_expenses = SUM(expenses.approved_amount)  -- across APPROVED / PARTIALLY_APPROVED items
   remaining_payable          = approved_amount - paid_amount
   ```
   - Pre-approval estimate (`potential_reimbursement`): sum of eligible line items under the pinned `policy_version_id` minus any already-disbursed amounts.
   - Ceiling invariant: `reimbursements.approved_amount <= approved_personal_expenses`.

2. **`ADVANCE_EXCESS`** (`expense_claims.funding_type = 'COMPANY_ADVANCE'`):
   - Permitted **only** when the reconciled advance has `remaining_balance < 0` **and** Finance has explicitly approved reimbursement of the excess.
   - Ceiling invariant: `reimbursements.approved_amount <= ABS(remaining_balance)` (ensuring advance-funded expenses are never reimbursed twice).

**Payable Gate (Both Types):** Only human-approved amounts (`reimbursements.approved_amount`) can become payable. Rejected claims (`expense_claims.status = 'REJECTED'`) **never** create a `reimbursements` record or `EXPENSE_DEDUCTION` entry.

### 7.3 Transactional Settlement Rules

- Execute advance deductions (`advance_transactions`), advance status transitions (`employee_advances.status`), reimbursement creation, and payout updates (`reimbursements.paid_amount`, `reimbursements.status`, `reimbursements.paid_at`) inside a single ACID transaction using `SELECT ... FOR UPDATE` on the parent claim, advance, or reimbursement row.
- Verify currency equality (`expenses.currency = expense_claims.currency = employee_advances.currency`) prior to writing settlement records in MVP.
- Reject any operation that would double-deduct an expense, pay against an unapproved/rejected claim, or push `paid_amount > approved_amount`, rolling back the entire transaction.

### 7.4 Generated Financial Statement

Upon claim approval/settlement, ResolveAI generates an **Expense Claim Summary / Reimbursement Statement** consolidating:
- Claim metadata (`claim_number`, employee, optional event, `funding_type`, applied `policy_version_id`).
- Line-item breakdown (`expenses`), receipt coverage, `approval_status`, `approved_amount`, `review_note`, and resolved/waived exceptions.
- Human approval chain (`approvals` linked to `verification_run_id`, timestamps, and decisions).
- Settlement summary (`total_funded`, `total_settled`, `remaining_balance` for advances; `reimbursement_type`, `approved_amount`, `paid_amount`, `remaining_payable`, and `payment_reference` for reimbursements).

---

## 8. Status Definitions

### 8.1 Expense Claim (`expense_claims.status`)

| Status | Meaning |
| :--- | :--- |
| `DRAFT` | Claim created by employee; editable; `submitted_at` is `NULL`. |
| `SUBMITTED` | Employee finalized submission (≥ 1 expense); `submitted_at` set and preserved across resubmissions. |
| `PROCESSING` | Receipt OCR, RAG context lookup, and deterministic verification in progress. |
| `PENDING_APPROVAL` | Verification complete; awaiting human approval (`MANAGER`, then `FINANCE` if required). |
| `NEEDS_CLARIFICATION` | Returned by verification or a human approver for edits or missing evidence. |
| `APPROVED` | All required human stages approved every expense in full. |
| `REJECTED` | Claim rejected by a human approver; no payable reimbursement or advance deduction allowed. |
| `PARTIALLY_APPROVED` | All required human stages completed with at least one expense rejected or reduced (`approved_amount < amount`). |
| `PAID` | Reimbursement fully disbursed (`paid_amount = approved_amount`) or advance fully reconciled. |
| `CLOSED` | Final archived state after settlement and Expense Claim Summary generation complete. |

### 8.2 Expense Line Item (`expenses.approval_status`)

| Status | Meaning |
| :--- | :--- |
| `PENDING` | Awaiting human approval decision (`approved_amount IS NULL`). |
| `APPROVED` | Approved in full (`approved_amount = amount`). |
| `REJECTED` | Disallowed by reviewer (`approved_amount = 0.00`; rationale in `review_note`). |
| `PARTIALLY_APPROVED` | Reduced payable amount approved (`0.00 < approved_amount < amount`; rationale in `review_note`). |

### 8.3 Receipt (`receipts.ocr_status`)

| Status | Meaning |
| :--- | :--- |
| `UPLOADED` | File stored externally and metadata registered; OCR not yet started. |
| `PROCESSING` | OCR and structured extraction pipeline actively running. |
| `PROCESSED` | Extraction succeeded and passed automated validation checks. |
| `FAILED` | OCR engine failed (corrupted file, unreadable format, or processing error). |
| `NEEDS_REVIEW` | Extraction completed with low confidence, mismatch, or ambiguity requiring human verification. |

### 8.4 Verification (`verification_runs.overall_status`)

| Status | Meaning |
| :--- | :--- |
| `PASSED` | All applicable deterministic policy rules passed with no blocking findings. |
| `WARNING` | Passed core rules but raised non-blocking warnings (`MEDIUM`) for approver visibility. |
| `FAILED` | One or more hard rules failed (`HIGH`/`CRITICAL`); requires remediation, partial adjustment, waiver, or rejection. |
| `NEEDS_REVIEW` | Ambiguities or flags (e.g., missing receipt, low-confidence OCR) requiring human review. |

### 8.5 Exception (`exceptions.status`)

| Status | Meaning |
| :--- | :--- |
| `OPEN` | Newly detected compliance issue not yet triaged. |
| `UNDER_REVIEW` | Actively being evaluated by the employee, Manager, or Finance reviewer. |
| `RESOLVED` | Issue remediated (e.g., receipt uploaded, amount corrected, re-verified). |
| `WAIVED` | Explicitly accepted as a policy exception by an authorized human reviewer with `resolution_note`. |

### 8.6 Approval (`approvals.status`)

| Status | Meaning |
| :--- | :--- |
| `PENDING` | Approval task awaiting human decision (`acted_at IS NULL`). |
| `APPROVED` | Reviewer approved the claim at this stage (`acted_at IS NOT NULL`). |
| `REJECTED` | Reviewer rejected the claim at this stage (`acted_at IS NOT NULL`). |
| `RETURNED_FOR_CLARIFICATION` | Reviewer sent the claim back for edits or supporting evidence (`acted_at IS NOT NULL`). |
| `CANCELLED` | Approval task invalidated on withdrawal, resubmission, or upstream rejection (`acted_at IS NOT NULL`). |

### 8.7 Advance (`employee_advances.status`)

| Status | Meaning |
| :--- | :--- |
| `ACTIVE` | Advance issued and open for event/trip/project expenses. |
| `RECONCILIATION_PENDING` | Claims submitted or event concluded; awaiting final settlement verification. |
| `SETTLED` | Fully reconciled (`remaining_balance = 0.00`, or excess explicitly approved/settled via `ADVANCE_EXCESS`). |
| `CANCELLED` | Advance voided/cancelled prior to utilization. |

### 8.8 Reimbursement (`reimbursements.status`)

| Status | Meaning |
| :--- | :--- |
| `PENDING` | Record initialized awaiting final payable release (`paid_amount = 0.00`, `paid_at IS NULL`). |
| `APPROVED` | Human-approved payable confirmed for scheduling (`paid_amount = 0.00`, `paid_at IS NULL`). |
| `PROCESSING` | Payment instruction submitted to banking/finance workflow (`0.00 <= paid_amount <= approved_amount`). |
| `PARTIALLY_PAID` | Partial payout recorded (`0.00 < paid_amount < approved_amount`, `paid_at IS NOT NULL`). |
| `PAID` | Full approved amount disbursed (`paid_amount = approved_amount`, `paid_at IS NOT NULL`). |
| `FAILED` | Payment attempt failed; requires Finance remediation before retry (`0.00 <= paid_amount <= approved_amount`). |

### 8.9 Supporting Value Sets

| Column | Allowed Values |
| :--- | :--- |
| `expense_claims.funding_type` | `COMPANY_ADVANCE`, `PERSONAL` |
| `approvals.approval_stage` | `MANAGER`, `FINANCE` |
| `advance_transactions.transaction_type` | `EXPENSE_DEDUCTION`, `RETURN_FROM_EMPLOYEE`, `TOP_UP`, `ADJUSTMENT_CREDIT`, `ADJUSTMENT_DEBIT` |
| `reimbursements.reimbursement_type` | `STANDARD_PERSONAL`, `ADVANCE_EXCESS` |
| `events.status` | `PLANNED`, `ACTIVE`, `COMPLETED`, `CANCELLED` |
| `policy_versions.status` | `DRAFT`, `ACTIVE`, `SUPERSEDED`, `ARCHIVED` |
| `policy_rules.severity` | `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `exceptions.severity` | `LOW`, `MEDIUM`, `HIGH`, `CRITICAL` |
| `extraction_results.validation_status` | `VALID`, `NEEDS_REVIEW`, `INVALID` |
| `users.role` | `EMPLOYEE`, `MANAGER`, `FINANCE`, `ADMIN` |

---

## 9. Database Constraints & Enforcement Boundaries

PostgreSQL constraints and triggers enforce hard data integrity; transactional Python services enforce workflow state transitions and complex cross-table invariants.

### 9.1 PostgreSQL DDL (`CHECK` & `UNIQUE` Constraints / Partial Indexes)

| Table | Rule / Expression | Type |
| :--- | :--- | :--- |
| `departments` | `UNIQUE (code)` | `UNIQUE` constraint |
| `users` | `UNIQUE (employee_code)` | `UNIQUE` constraint |
| `users` | `CREATE UNIQUE INDEX uq_users_email_lower ON users (LOWER(email))` | Functional `UNIQUE` index (replaces redundant `UNIQUE (email)`) |
| `users` | `CHECK (manager_id IS NULL OR manager_id <> id)` | `CHECK` (prevents direct self-management) |
| `events` | `UNIQUE (event_code)`, `CHECK (end_date >= start_date)` | `UNIQUE` + `CHECK` |
| `expense_claims` | `UNIQUE (claim_number)` | `UNIQUE` constraint |
| `expense_claims` | `CHECK (funding_type IN ('COMPANY_ADVANCE', 'PERSONAL'))` | `CHECK` |
| `expense_claims` | `CHECK (funding_type <> 'COMPANY_ADVANCE' OR event_id IS NOT NULL)` | `CHECK` |
| `expense_claims` | `CHECK (status = 'DRAFT' OR submitted_at IS NOT NULL)` | `CHECK` |
| `expense_claims`, `expenses`, `employee_advances` | `CHECK (currency ~ '^[A-Z]{3}$')` | `CHECK` (format check; valid ISO 4217 list checked by service) |
| `expenses` | `CHECK (amount > 0 AND tax_amount >= 0 AND tax_amount <= amount)` | `CHECK` (tax-inclusive invariant) |
| `expenses` | `CHECK ((approval_status = 'PENDING' AND approved_amount IS NULL) OR (approval_status = 'APPROVED' AND approved_amount = amount) OR (approval_status = 'REJECTED' AND approved_amount = 0.00) OR (approval_status = 'PARTIALLY_APPROVED' AND approved_amount > 0 AND approved_amount < amount))` | `CHECK` (bounds `0 <= approved_amount <= amount` across all decided items) |
| `receipts` | `CHECK (file_hash ~ '^[a-f0-9]{64}$')` | `CHECK` (lowercase SHA-256 hex) |
| `extraction_results` | `CHECK (confidence_score IS NULL OR (confidence_score >= 0 AND confidence_score <= 1))` | `CHECK` |
| `policies` | `CREATE UNIQUE INDEX uq_policies_name_lower ON policies (LOWER(policy_name))` | Functional `UNIQUE` index |
| `policies` | `CREATE UNIQUE INDEX uq_policies_single_active ON policies (is_active) WHERE is_active = TRUE` | Partial `UNIQUE` index (MVP single active master policy) |
| `policy_versions` | `UNIQUE (policy_id, version_number)`, `CHECK (version_number > 0)` | `UNIQUE` + `CHECK` |
| `policy_versions` | `CHECK (effective_to IS NULL OR effective_to >= effective_from)` | `CHECK` |
| `policy_versions` | `CREATE UNIQUE INDEX uq_policy_versions_single_active ON policy_versions (policy_id) WHERE status = 'ACTIVE'` | Partial `UNIQUE` index (permits only one `ACTIVE` version per policy, preventing overlapping active versions) |
| `policy_rules` | `UNIQUE (policy_version_id, rule_code)` | `UNIQUE` constraint |
| `verification_runs` | `UNIQUE (claim_id, run_number)`, `CHECK (run_number > 0)` | `UNIQUE` (ascending B-tree) + `CHECK` |
| `approvals` | `CREATE UNIQUE INDEX uq_approvals_pending_stage ON approvals (claim_id, approval_stage) WHERE status = 'PENDING'` | Partial `UNIQUE` index (prevents duplicate pending approvals) |
| `approvals` | `CHECK ((status = 'PENDING' AND acted_at IS NULL) OR (status <> 'PENDING' AND acted_at IS NOT NULL))` | `CHECK` |
| `employee_advances` | `CHECK (allocated_amount > 0)` | `CHECK` |
| `advance_transactions` | `CHECK (amount > 0)`, `CHECK (transaction_type <> 'EXPENSE_DEDUCTION' OR expense_id IS NOT NULL)` | `CHECK` |
| `advance_transactions` | `CREATE UNIQUE INDEX uq_advance_tx_expense_deduction ON advance_transactions (expense_id) WHERE expense_id IS NOT NULL AND transaction_type = 'EXPENSE_DEDUCTION'` | Partial `UNIQUE` index (prevents deducting the same expense against any advance twice) |
| `reimbursements` | `UNIQUE (claim_id)` | `UNIQUE` constraint (enforces 1:1 per claim) |
| `reimbursements` | `CHECK (approved_amount > 0 AND paid_amount >= 0 AND paid_amount <= approved_amount)` | `CHECK` |
| `reimbursements` | `CHECK ((status IN ('PENDING', 'APPROVED') AND paid_amount = 0.00 AND paid_at IS NULL) OR (status = 'PARTIALLY_PAID' AND paid_amount > 0.00 AND paid_amount < approved_amount AND paid_at IS NOT NULL) OR (status = 'PAID' AND paid_amount = approved_amount AND paid_at IS NOT NULL) OR (status IN ('PROCESSING', 'FAILED') AND paid_amount >= 0.00 AND paid_amount <= approved_amount))` | `CHECK` |
| All status/enum columns | `CHECK (col IN (...))` matching [Section 8](#8-status-definitions) | `CHECK` constraints |

> **Optional Non-Overlapping Historical Window Guard:** Because MVP permits only one `ACTIVE` version per policy, active-version overlap is impossible. If future versions permit scheduled overlapping effective windows, add a GiST `EXCLUDE` constraint using `btree_gist` on `(policy_id WITH =, daterange(effective_from, COALESCE(effective_to, 'infinity'::date), '[]') WITH &&)`.

### 9.2 PostgreSQL Triggers (Defense-in-Depth)

| Table | Trigger | Purpose |
| :--- | :--- | :--- |
| `approvals` | `BEFORE INSERT OR UPDATE OF approver_id, claim_id` | Raises exception if `NEW.approver_id = expense_claims.employee_id` (prevents self-approval). |
| `expense_claims` | `BEFORE UPDATE OF employee_id` | Raises exception if `NEW.employee_id <> OLD.employee_id` (immutability protects self-approval invariant). |
| `policy_versions` | `BEFORE UPDATE OR DELETE` | Blocks `DELETE`; once `OLD.status <> 'DRAFT'`, blocks edits to all fields except permitted lifecycle `status` transitions (`ACTIVE → SUPERSEDED`, `SUPERSEDED → ARCHIVED`), closing `effective_to`, and `updated_at`. |
| `policy_rules` | `BEFORE INSERT OR UPDATE OR DELETE` | Raises exception whenever parent `policy_versions.status <> 'DRAFT'`. |
| `audit_logs`, `approval_history`, `extraction_results`, `advance_transactions`, `verification_runs` | `BEFORE UPDATE OR DELETE` | Enforces append-only immutability even against accidental writes by privileged roles. |
| Mutable tables | `BEFORE UPDATE` | Sets `updated_at = NOW()` automatically if raw SQL updates bypass ORM `onupdate`. |

### 9.3 Transactional Application-Service Validations

These cross-table and workflow invariants are validated inside atomic SQLAlchemy transactions (with `SELECT ... FOR UPDATE` where noted):

- **Multi-hop manager cycles:** Walk `users.manager_id` chain when updating reporting lines to reject cycles (A → B → A).
- **Submitted claim completeness:** Confirm `COUNT(expenses) >= 1` before transitioning `DRAFT → SUBMITTED`.
- **Single-currency MVP:** Confirm `expenses.currency = expense_claims.currency`, and `expense_claims.currency = employee_advances.currency` when reconciling.
- **Edit window enforcement:** Permit edits to `expenses` and `receipts` only when `expense_claims.status IN ('DRAFT', 'NEEDS_CLARIFICATION')`.
- **Resubmission workflow:** On resubmit from `NEEDS_CLARIFICATION`, cancel open `PENDING` approvals, preserve original `submitted_at`, reset edited expense approval fields to `PENDING`, create new `verification_runs` row, and create a new `MANAGER` approval task pointing to it.
- **Conditional approval ordering:** Create `FINANCE` approval only when required by policy rules and after `MANAGER` approval is decided (`APPROVED` or `PARTIALLY_APPROVED`).
- **Verification-run ownership:** Confirm `approvals.verification_run_id` belongs to `approvals.claim_id`, and `exceptions.expense_id` (if non-null) belongs to `verification_runs.claim_id`.
- **Approval history emission:** Every insert/update to `approvals.status` atomically inserts a matching `approval_history` row.
- **Advance deduction integrity:** Lock `employee_advances` row (`FOR UPDATE`); verify linked `expense_id` belongs to the same `employee_id`, same `event_id`, a `COMPANY_ADVANCE` claim in `APPROVED`/`PARTIALLY_APPROVED` status, an `APPROVED`/`PARTIALLY_APPROVED` line item, and `advance_transactions.amount = expenses.approved_amount`.
- **Reimbursement integrity:** Lock `expense_claims` (and `employee_advances` if `ADVANCE_EXCESS`) row (`FOR UPDATE`); verify `reimbursements.employee_id = expense_claims.employee_id`, claim is `APPROVED`/`PARTIALLY_APPROVED`, `STANDARD_PERSONAL` matches `funding_type = 'PERSONAL'` with `approved_amount <= SUM(expenses.approved_amount)`, and `ADVANCE_EXCESS` matches `funding_type = 'COMPANY_ADVANCE'` with `remaining_balance < 0`, explicit Finance approval, and `approved_amount <= ABS(remaining_balance)`.
- **Audit emission:** Emit `audit_logs` rows atomically inside the same transaction for all critical business mutations (including per-expense approval decisions).

---

## 10. Indexing Strategy

Redundant leftmost-prefix single-column indexes and duplicate email indexes have been removed. PostgreSQL automatically creates B-tree indexes for every PK and `UNIQUE` constraint.

| Table | Index Columns / Definition | Type | Purpose / Primary Query Pattern |
| :--- | :--- | :--- | :--- |
| `users` | `(LOWER(email))` | Functional B-tree (Unique) | Case-insensitive email uniqueness; not an external identity lookup key. |
| `user_identities` | `(issuer, subject)` | Composite B-tree (Unique) | Exact external identity lookup; email is not used for linking. |
| `user_identities` | `(user_id, issuer)` | Composite B-tree (Unique) | Enforces one identity per issuer per ResolveAI user and supports user lookup. |
| `users` | `(manager_id)` | B-tree (Partial: `WHERE manager_id IS NOT NULL`) | Resolve direct reports and manager routing. |
| `expense_claims` | `(employee_id, status, submitted_at DESC)` | Composite B-tree | Employee "My Claims" listing and status filtering (covers `employee_id` prefix). |
| `expense_claims` | `(status)` | B-tree (Partial: `WHERE status NOT IN ('CLOSED', 'PAID', 'REJECTED')`) | Active claim workflow queues. |
| `expense_claims` | `(submitted_at)` | B-tree (Partial: `WHERE submitted_at IS NOT NULL`) | Chronological reporting and SLA monitoring. |
| `expense_claims` | `(event_id)` | B-tree (Partial: `WHERE event_id IS NOT NULL`) | Event/trip/project claim aggregation. |
| `expenses` | `(claim_id, category)` | Composite B-tree | Load claim line items and aggregate category totals (covers `claim_id` prefix). |
| `expenses` | `(transaction_date)` | B-tree | Period reports and event date-window compliance checks. |
| `expenses` | `(category)` | B-tree | Cross-claim category spend analytics. |
| `receipts` | `(expense_id)` | B-tree | Fetch supporting receipts per expense and detect missing receipts. |
| `receipts` | `(file_hash)` | B-tree | Cross-claim duplicate receipt detection. |
| `extraction_results` | `(receipt_id, created_at DESC)` | Composite B-tree | Latest OCR result lookup and full extraction history. |
| `policies` | `(LOWER(policy_name))` | Functional B-tree (Unique) | Case-insensitive unique policy lookup. |
| `policies` | `(is_active)` | Partial Unique (`WHERE is_active = TRUE`) | Enforces single active master policy for MVP. |
| `policy_versions` | `(policy_id, version_number)` | B-tree (Unique) | Enforces version numbering per policy (created by `UNIQUE` constraint). |
| `policy_versions` | `(policy_id)` | Partial Unique (`WHERE status = 'ACTIVE'`) | Enforces single active version per policy. |
| `policy_versions` | `(status, effective_from, effective_to)` | Composite B-tree | Select active policy version by effective date. |
| `policy_rules` | `(policy_version_id, category)` | Composite B-tree | Load deterministic rules by version and category (covers `policy_version_id` prefix). |
| `verification_runs` | `(claim_id, run_number)` | B-tree (Unique, ascending) | Uniqueness and latest-run lookup (PostgreSQL scans backward cleanly for `DESC`). |
| `verification_runs` | `(policy_version_id)` | B-tree | Audit claims verified against a specific policy version. |
| `exceptions` | `(verification_run_id)` | B-tree | Display exceptions generated by a verification run. |
| `exceptions` | `(status)` | B-tree (Partial: `WHERE status IN ('OPEN', 'UNDER_REVIEW')`) | Active exception triage queues. |
| `exceptions` | `(expense_id)` | B-tree (Partial: `WHERE expense_id IS NOT NULL`) | Surface exceptions linked to individual line items. |
| `approvals` | `(claim_id, approval_stage)` | Partial Unique (`WHERE status = 'PENDING'`) | Prevents duplicate pending approvals (also serves claim stage lookups). |
| `approvals` | `(approver_id, status)` | Composite B-tree | Manager/Finance pending approval inbox (`approver_id = :me AND status = 'PENDING'`). |
| `approvals` | `(verification_run_id)` | B-tree | Trace approval tasks pinned to a verification run. |
| `approvals` | `(status)` | B-tree (Partial: `WHERE status = 'PENDING'`) | Global SLA monitoring of open approvals. |
| `approval_history` | `(approval_id, created_at)` | Composite B-tree | Chronological transition display per approval task. |
| `employee_advances` | `(employee_id, event_id)` | Composite B-tree | Advance lookup during reconciliation (covers `employee_id` prefix). |
| `employee_advances` | `(event_id)` | B-tree | Event/trip/project advance allocation overview. |
| `advance_transactions` | `(advance_id, created_at)` | Composite B-tree | Ordered advance ledger calculation. |
| `advance_transactions` | `(expense_id)` | Partial Unique (`WHERE expense_id IS NOT NULL AND transaction_type = 'EXPENSE_DEDUCTION'`) | Prevents deducting the same expense across any advance twice. |
| `reimbursements` | `(claim_id)` | B-tree (Unique) | Enforces 1:1 reimbursement per claim (created by `UNIQUE` constraint). |
| `reimbursements` | `(employee_id)` | B-tree | Employee payout history. |
| `reimbursements` | `(status)` | B-tree (Partial: `WHERE status IN ('PENDING', 'APPROVED', 'PROCESSING', 'PARTIALLY_PAID', 'FAILED')`) | Active Finance payout queue. |
| `audit_logs` | `(entity_type, entity_id, created_at DESC)` | Composite B-tree | Entity-level audit timeline reconstruction. |
| `audit_logs` | `(actor_id, created_at DESC)` | Composite B-tree (Partial: `WHERE actor_id IS NOT NULL`) | User activity auditing and compliance reviews. |

> **Tuning Note:** Add GIN indexes on `JSONB` columns (`extracted_data`, `condition_json`, `results_json`) only once concrete JSON-path search queries justify the write overhead.

---

## 11. Security and Audit Considerations

### 11.1 Append-Only Audit & Ledger Protections
- Emit `audit_logs` entries for all critical lifecycle mutations: claim creation/edit/submission/status change, expense creation/edit/category override/approval decision (`EXPENSE_DECIDED`), receipt upload, OCR confirmation, verification completion (with `policy_version_id`), exception resolution/waiver, approval creation/decision/cancellation, advance creation/reconciliation, and reimbursement approval/payment.
- **Database role isolation:** Run Alembic migrations under a separate
  non-superuser migration role. Grant the runtime application only the
  operations its current queries require; never grant `UPDATE`, `DELETE`, or
  `TRUNCATE` on append-only tables.
- **Verified local grants:** `resolveai_app` has `SELECT`/`INSERT` on `audit_logs`, `approval_history`, and `verification_runs`; `INSERT` plus column-level `SELECT(created_at)` on `extraction_results`; and no privileges on the unused `advance_transactions` table. Runtime `UPDATE`/`DELETE` is absent on all five append-only tables.
- **Trigger defense-in-depth:** Install `BEFORE UPDATE OR DELETE` triggers rejecting mutations on all five append-only tables so accidental edits by privileged connections also fail.
- **Restricted read access:** Limit API access to `audit_logs` to authorized `FINANCE`/`ADMIN`/auditor roles because `old_values`/`new_values` may contain employee expense details.

### 11.2 Authentication, RBAC & Segregation of Duties
- **Current MVP authentication:** Local email/password login stores an Argon2id hash in `users.password_hash`; short-lived signed JWTs and active-account/role checks protect API requests. The migrated `user_identities` extension is not used by login.
- Google OIDC Authorization Code Flow with PKCE remains a future provider option. If implemented, FastAPI will handle the callback and code exchange, validate the ID token, then resolve the exact issuer + `sub` in `user_identities`. Email must never be used for automatic identity linking.
- Only administrator-provisioned users may be linked; Google claims cannot create a ResolveAI account or set its role. Permit one Google identity per ResolveAI user. ResolveAI roles and active status come from `users.role` and `users.is_active`.
- OIDC state, nonce, PKCE verifier storage, and an HttpOnly Secure cookie with CSRF protection are planned only; no external OAuth integration is implemented.
- Role hierarchy & permissions:
  - `EMPLOYEE`: Create/edit own `DRAFT` and `NEEDS_CLARIFICATION` claims; view own claims, exceptions (privacy-redacted), and Reimbursement Statements.
  - `MANAGER`: Retains `EMPLOYEE` self-submission rights; reviews claims explicitly assigned to them at the `MANAGER` stage.
  - `FINANCE`: Retains `EMPLOYEE` self-submission rights; reviews `FINANCE`-stage approvals, manages `employee_advances` / `advance_transactions` / `reimbursements`, approves `ADVANCE_EXCESS`, and views cross-claim duplicate details.
  - `ADMIN`: Manages organization structure, policies/draft versions, and read-only audit access (still blocked from self-approval).
- **Self-approval prevention:** Enforced both in application services and by PostgreSQL triggers blocking `approvals.approver_id = expense_claims.employee_id` and blocking updates to `expense_claims.employee_id`.

### 11.3 Off-Database File Security & Cross-User Privacy
- Store receipt files and policy documents in private external storage outside the web root using opaque server-generated object keys (never raw user filenames or unsanitized paths, preventing path traversal).
- Validate allowed MIME types, file size limits, and file magic bytes at upload time (add antivirus scanning before production rollout).
- Compute and verify lowercase SHA-256 `file_hash` digests on upload to ensure integrity and detect duplicate submissions.
- Serve downloads only through authenticated proxy endpoints or short-lived signed URLs after verifying claim ownership or reviewer authorization.
- **Cross-user receipt privacy:** When `receipts.file_hash` matches a receipt belonging to a *different* employee's claim, the employee-facing exception message must state only a generic flag (e.g., *"Receipt matches a previously submitted document and requires Finance review"*). Never expose the other employee's name, claim number, vendor, or file metadata to non-reviewer roles; expose full match details only to `MANAGER`, `FINANCE`, and `ADMIN`.

### 11.4 AI & Compliance Governance
- Treat OCR outputs and LLM suggestions as untrusted inputs requiring deterministic validation and employee confirmation.
- Keep `extraction_results` strictly separate from `expenses` to preserve full provenance.
- Pin every `verification_run` to its exact `policy_version_id` and every `approval` to its exact `verification_run_id`.
- LLMs must never hold credentials or code paths to approve/reject claims, modify `policy_rules`, insert `advance_transactions`, or update `reimbursements`.

### 11.5 Data Protection & Operations
- Require TLS for database connections and encryption at rest on PostgreSQL storage, backups, and external receipt buckets.
- Never store secrets, access tokens, passwords, or bank account numbers in `audit_logs.old_values`/`new_values` or application logs.
- Configure automated point-in-time recovery (PITR) backups aligned with financial record retention policies.
- Use soft lifecycle states (`is_active`, `ARCHIVED`, `CLOSED`) rather than physical deletion of financial, policy, or audit records.

---

## 12. Implementation Order

Preserve the existing 19-table schema and migration history. The sequence below records the original core-schema implementation order; it is not an instruction to rewrite or rerun those revisions:

1. **Phase 1 — Foundation & Configuration**
   - Configure PostgreSQL 13+ connection (session timezone `UTC`), SQLAlchemy 2.x declarative base, and Alembic environment with separate migration-owner and runtime DB roles.
2. **Phase 2 — Organization & Events (Domain A)**
   - Implement `departments`, `users` (`LOWER(email)` unique index, self-management `CHECK`), `events`, and `event_participants`.
3. **Phase 3 — Policies & Rules (Domain C, static half)**
   - Implement `policies` (single active master policy index), `policy_versions` (single active version index + effective-window `CHECK`), and `policy_rules`.
4. **Phase 4 — Expense Submission (Domain B)**
   - Implement `expense_claims` (`COMPANY_ADVANCE` requires `event_id`, `submitted_at` check), `expenses` (tax-inclusive `CHECK`, partial-approval columns & `CHECK`), `receipts` (SHA-256 `CHECK`), and `extraction_results`.
5. **Phase 5 — Verification & Exceptions (Domain C, runtime half)**
   - Implement `verification_runs` and `exceptions` with pinned `policy_version_id` and `ON DELETE RESTRICT` FKs.
6. **Phase 6 — Approval Workflow (Domain D, workflow half)**
   - Implement `approvals` (`verification_run_id`, partial unique pending-stage index, `acted_at` `CHECK`) and `approval_history`.
7. **Phase 7 — Financial Settlement (Domain D, ledger half)**
   - Implement `employee_advances`, `advance_transactions` (no `ALLOCATION`, directional adjustments, unique `expense_id` deduction index), and `reimbursements` (1:1 `UNIQUE (claim_id)`, `reimbursement_type`, `paid_amount`/`paid_at` `CHECK`).
8. **Phase 8 — Audit Logging, Triggers & Role Hardening (Domain E)**
   - Implement `audit_logs`, all `BEFORE INSERT/UPDATE/DELETE` triggers (self-approval, claim-owner immutability, published-policy immutability, append-only tables, `updated_at`), and restricted runtime role grants.
9. **Phase 9 — Deterministic Services & Integration Tests**
   - Implement transactional Python services for submission, clarification resubmission, advance reconciliation, reimbursement settlement, privacy-redacted duplicate detection, and audit emission.
   - Verify with PostgreSQL integration tests covering all `CHECK`/partial-unique constraints, triggers, partial approvals, resubmission loops, double-deduction prevention, overpayment rejection, `ADVANCE_EXCESS` approval gating, and Alembic upgrade/downgrade paths.

### 12.1 Authentication implementation and future OIDC

The current MVP uses local email/password authentication with Argon2id hashes,
JWT access tokens, active-account checks, and database-backed roles. The
`user_identities` table and nullable `users.password_hash` column are already
migrated; the verified local runtime is at `a8f4c20e791b`.

Google OIDC, Redis-backed state/nonce/PKCE transactions, external identity
linking, and cookie/CSRF handling remain future work. Any future OIDC delivery
must preserve admin-only provisioning, exact issuer + subject matching, and
ResolveAI's database-backed role authority. Do not auto-link by email or
elevate roles from provider claims.
