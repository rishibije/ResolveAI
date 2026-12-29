# ResolveAI frontend

The React/Vite workspace integrates with the existing FastAPI demo APIs. It
uses the backend login and current-user endpoints. The API remains authoritative
for authentication, claim ownership, and role-based access.

## Local startup

1. Start the existing PostgreSQL service using the already-approved local
   configuration. The backend runtime reads `backend/.env`; do not copy
   credentials into the frontend or expose connection strings.
2. From the repository root, start FastAPI on the explicitly selected local
   development port:

   ```powershell
   Set-Location .\backend
   ..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```

   Check liveness/readiness at `http://127.0.0.1:8000/health?check_db=true`.
   This frontend work does not run Alembic migrations or change database
   permissions.
3. In a second terminal, configure and start Vite:

   ```powershell
   Set-Location .\frontend
   Copy-Item .env.example .env
   npm ci
   npm run dev
   ```

   Open `http://127.0.0.1:5173`. Vite is pinned to port 5173, which is already
   allowed by the backend CORS configuration.

The frontend API base defaults to `http://127.0.0.1:8000`. Change
`VITE_API_BASE_URL` in the local, untracked `frontend/.env` if FastAPI is
started on another port.

## Demo sign-in

Sign in with one of the locally provisioned demo accounts. Their fictional
email addresses and roles are listed in the Phase 2 seed output; generated
passwords remain in the ignored, access-restricted
`backend/storage/demo-credentials.json` file. The signed-in profile and
navigation are derived from the backend-authenticated user, not a frontend
role setting.

## Implemented screens

- **Dashboard:** counts claim records returned by the employee list API and
  displays recent claims. The API does not include amount totals in its list
  response; totals are calculated from expense lines when a claim is opened.
- **My Expense Claims:** displays the actual claim status, funding type,
  currency, event ID when present, and dates. Claim details include expense
  lines and allow receipt uploads while the claim is editable.
- **Create a Claim:** creates a `PERSONAL` draft, one expense, and an optional
  receipt. Claim ID and entered progress remain in the page if a later request
  fails, so the existing draft can be continued without creating another
  claim. The claim API has no purpose field, and there is no event-list
  endpoint; company-advance selection is therefore not offered. Open the claim
  details to submit, run deterministic verification, and route it to the
  assigned Manager.
- **Policy Assistant:** calls the TF-IDF/cosine retrieval endpoint and shows
  returned passages, citations, versions, sections, pages, relevance scores,
  and insufficient-evidence responses. A persistent notice labels the policy
  fictional and unapproved.
- **Manager Reviews:** shown to authenticated Managers; calls the
  assigned-task endpoints, shows review evidence and history, and requires a
  comment for a human decision. Manager approval remains stage-only; it does
  not mark the claim finally approved.

Receipt upload accepts JPEG, PNG, and PDF files up to the backend's 10 MiB
default limit (the backend setting is configurable). Upload progress comes from
the browser's multipart request. The app shows the actual extraction/manual
review response and does not invent OCR output.

## Known limitations

- Demo login is local MVP authentication; it is not a production identity
  provider. The browser keeps the short-lived access token in memory.
- The policy document and verification results are fictional demonstration
  data, not approved company policy.
- The verified local demo database is seeded with the fictional policy catalog
  and required least-privilege access, so deterministic verification is
  available there. If another local database lacks the required policy data or
  permissions, the API fails closed and the UI reports it as unavailable; it
  does not fabricate a result.
- Finance review, reimbursement, and payment are not implemented.
- A Manager decision is a human review stage and does not constitute final
  claim approval or payment.
- The employee claim detail API does not return receipt rows or verification
  history. Newly uploaded receipt metadata and verification results are shown
  only in the current browser session. Employee claim history exposes Manager
  decision outcomes and comments; detailed approval-task history is
  Manager-only.

## Validation

```powershell
npm run build
```

No frontend lint or component-test runner existed in the previously empty
frontend directory; the production build includes the TypeScript check.
