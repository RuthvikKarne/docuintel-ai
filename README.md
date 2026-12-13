# DocuIntel AI

**Document intake and financial review for finance operations.** DocuIntel accepts PDF/JPEG/PNG files, extracts text, classifies common finance documents, validates invoice fields, detects exact duplicates, and gives a reviewer a simple queue to inspect and decide.

> Current status: runnable MVP foundation with authentication, organization-scoped access, and a durable database-backed processing queue. This remains a local portfolio demo, not a production financial system. Reconciliation and RAG are not implemented yet. Do not upload confidential documents.

## What works now

- Multi-file upload with content signature, media type, and file-size validation.
- SHA-256 duplicate detection scoped to the authenticated user's organization.
- Local private file storage and SQLite metadata.
- Durable SQL-backed processing jobs, a separate worker process, atomic job claims, bounded retries, and stale-lease recovery.
- Native PDF text extraction; optional page OCR fallback when Tesseract is installed.
- Lightweight deterministic classification, including an `unknown` result.
- Schema-shaped invoice fields, missing-field findings, and Decimal-based subtotal/tax/total validation.
- Review, correction, approval, and rejection endpoints plus a responsive review dashboard.
- Organization registration, signed bearer login, password hashing, organization-scoped queries, and admin-created reviewer accounts.
- OpenAPI docs, Docker setup, and an initial test suite.

## Run locally

Requirements: Python 3.11+. Tesseract OCR is optional locally; the Docker image installs it.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m uvicorn app.main:app --reload
# In a second terminal:
python -m app.worker
```

Open [http://localhost:8000](http://localhost:8000) for the dashboard or [http://localhost:8000/docs](http://localhost:8000/docs) for OpenAPI.

Run with Docker:

```powershell
docker compose up --build
```

Uploaded files and the SQLite database are stored under `data/` (or the mounted Docker volume). Keep that directory private and back it up according to your needs.

## Configuration

Copy `.env.example` to `.env` and set `DOCUINTEL_DATA_DIR`, `DOCUINTEL_DATABASE_URL`, `DOCUINTEL_MAX_UPLOAD_MB`, `DOCUINTEL_OCR_ENABLED`, and `DOCUINTEL_WORKER_POLL_SECONDS`. Set `DOCUINTEL_AUTH_SECRET` to a long random value for deployments; local development generates a persistent secret in the private data directory if this value is empty.

## API sketch

All application endpoints are under `/api/v1`. Register the first organization administrator, then send `Authorization: Bearer <access_token>` on protected endpoints. Document organization is derived from the authenticated account; caller-supplied organization and reviewer headers do not affect identity or scope.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness check |
| POST | `/api/v1/auth/register` | Create an organization and first admin account |
| POST | `/api/v1/auth/login` | Log in and receive a 12-hour bearer token |
| GET | `/api/v1/auth/me` | Get the authenticated account and organization |
| POST | `/api/v1/users` | Admin creates a reviewer account in the same organization |
| POST | `/api/v1/documents` | Upload documents (bearer token required) |
| GET | `/api/v1/documents` | List current organization documents, optional `status` filter |
| GET | `/api/v1/documents/{id}` | Read status and extracted fields |
| GET | `/api/v1/documents/{id}/job` | Read durable processing state, attempts, and last error |
| POST | `/api/v1/documents/{id}/retry` | Retry a failed job (admin/reviewer) |
| GET | `/api/v1/documents/{id}/file` | Download original, scoped by organization |
| GET | `/api/v1/documents/{id}/text` | Read page-tagged extracted text |
| POST | `/api/v1/documents/{id}/review` | Correct, approve, reject, or request information |

Errors use FastAPI's JSON `detail` response. Interactive request/response schemas are exposed in `/docs`.

## Architecture

```mermaid
flowchart LR
  Browser --> API[FastAPI]
  API --> DB[(SQLite metadata)]
  API --> Files[Private local file store]
  API --> DB
  Worker[Polling worker] --> DB
  Worker --> PDF[PyMuPDF text extraction]
  Worker --> OCR[Tesseract fallback]
  Worker --> Rules[Classification and Decimal validation]
  Worker --> DB
  Browser --> Review[Human review dashboard]
```

The MVP uses its relational database as a durable job queue: upload and job records commit together; worker claims are atomic; transient failures retry up to three times; expired worker leases are reclaimed. This avoids a separate broker and keeps the local stack small. SQLite is suitable for the single-worker demo; PostgreSQL is planned for higher concurrency. S3-compatible storage, pgvector, and model-backed extraction remain planned.

## Evaluation and tests

Run `python -m pytest`. Tests cover classification fallback, missing fields, deterministic financial validation, password hashing and token integrity, registration/login, role checks, upload validation, duplicate detection, cross-organization access denial, review decisions, retry behavior, and expired-lease recovery. These are engineering tests, not an accuracy benchmark. No benchmark results are claimed. The next evaluation step is a versioned synthetic invoice set with held-out examples and extraction/classification metrics.

## Security and limitations

- Passwords use scrypt hashing; bearer tokens are HMAC signed, expire after 12 hours, and are checked against active user records. The first account registered for an organization becomes its administrator. Tenant scope comes from that authenticated account, not caller-supplied headers.
- Registration is open and has no rate limiter or email verification yet. Use a strong unique password, configure `DOCUINTEL_AUTH_SECRET`, and do not expose this demo publicly for production use.
- The browser stores the short-lived token in per-tab `sessionStorage`. Production should consider HttpOnly secure cookies and CSRF protections if changing the token transport.
- The worker polls SQLite and processes one job at a time in Docker Compose. This is durable for the demo but will not provide high throughput or multi-host coordination; PostgreSQL and worker concurrency need load testing.
- OCR depends on local Tesseract installation and language packs. Extraction is a regex baseline and may miss varied layouts. Missing information remains missing and is flagged.
- Review history currently stores the latest reviewer and note on the document; a full immutable audit/correction history is future work.
- No payments are initiated. Human review remains required.

## Roadmap

1. **MVP foundation (current):** local intake, extraction, invoice checks, review UI, API, Docker, tests.
2. **Advanced workflows:** normalized purchase orders and delivery receipts, deterministic three-way reconciliation, evaluated hybrid retrieval with citations, duplicate/anomaly review signals.
3. **Hardening:** rate-limited invitations, PostgreSQL migrations, object storage, audit history, CI, operational metrics, deployment and security review.

Suggested commit: `feat: build DocuIntel document intake MVP`
