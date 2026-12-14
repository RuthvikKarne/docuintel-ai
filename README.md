# DocuIntel AI

**Document intake and financial review for finance operations.** DocuIntel accepts PDF/JPEG/PNG files, extracts text, classifies common finance documents, validates invoice fields, detects exact duplicates, and gives a reviewer a simple queue to inspect and decide.

> Current status: portfolio MVP with organization-scoped workflows, durable processing, audit history, PostgreSQL support, S3-compatible storage, cookie sessions, and synthetic CI scorecards. It is not a production-certified financial system. Do not upload confidential documents without completing your organization's security and privacy review.

## What works now

- Multi-file upload with content signature, media type, and file-size validation.
- SHA-256 duplicate detection scoped to the authenticated user's organization.
- Local private storage and SQLite for development; PostgreSQL and S3-compatible storage adapters for deployment.
- Durable SQL-backed processing jobs, a separate worker process, atomic job claims, bounded retries, and stale-lease recovery.
- Native PDF text extraction; optional page OCR fallback when Tesseract is installed.
- Lightweight deterministic classification, including an `unknown` result.
- Schema-shaped invoice fields, missing-field findings, and Decimal-based subtotal/tax/total validation.
- Review, correction, approval, and rejection endpoints plus a responsive review dashboard.
- Organization registration, scrypt password hashing, rate-limited login/registration, optional SMTP email verification, HttpOnly SameSite cookies for the browser, and bearer tokens for API clients.
- Append-only application audit events for account, upload, processing, review, purchase-order, receipt, retry, and reconciliation actions. Organization admins can read their workspace audit log.
- Organization-scoped purchase orders and delivery receipts, plus invoice-to-order-to-delivery reconciliation with evidence references and stored reports.
- Exact SKU/description matching; fuzzy description similarity only raises a human-confirmation candidate. Every report requires human review and explicitly keeps payment authorization false.
- Page-aware text chunks with tenant-filtered keyword plus signed feature-hash retrieval, reciprocal-rank fusion, source citations, and extractive answers that abstain without direct keyword evidence.
- A SQL-backed exact count for invoices awaiting review; financial aggregations are not delegated to question answering.
- OpenAPI docs, schema migrations, Docker Compose with PostgreSQL and daily database backups, optional Sentry error reporting, readiness checks, and Prometheus-format request metrics.

## Run locally

Requirements: Python 3.11+. Tesseract OCR is optional locally; the Docker image installs it.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m alembic upgrade head
python -m uvicorn app.main:app --reload
# In a second terminal:
python -m app.worker
```

Open [http://localhost:8000](http://localhost:8000) for the dashboard or [http://localhost:8000/docs](http://localhost:8000/docs) for OpenAPI.

Run with Docker:

```powershell
docker compose up --build
```

Direct local runs use SQLite and private files under `data/`. Docker Compose uses PostgreSQL, the local private file adapter, and creates daily database and document backups in the `docuintel_backups` volume. Configure an S3 bucket to use object storage and optional off-site backup uploads. Set production secrets in your secret manager; Compose's default PostgreSQL password is for local development only.

## Configuration

Copy `.env.example` to `.env`. Set `DOCUINTEL_AUTH_SECRET` to a long random value and `DOCUINTEL_COOKIE_SECURE=true` behind HTTPS. Set `DOCUINTEL_REQUIRE_EMAIL_VERIFICATION=true` only after SMTP host, sender, and credentials are configured. For S3-compatible storage, set `DOCUINTEL_STORAGE_BACKEND=s3`, bucket/region/endpoint, server-side encryption mode, and optional KMS key; provide credentials through the cloud SDK's normal credential chain. For optional Sentry reporting, configure `DOCUINTEL_SENTRY_DSN`; default PII collection is disabled. Rate limiting is per process, so a multi-worker deployment also needs a shared gateway or distributed limiter.

## API sketch

All application endpoints are under `/api/v1`. Register the first organization administrator, then send `Authorization: Bearer <access_token>` on protected endpoints. Document organization is derived from the authenticated account; caller-supplied organization and reviewer headers do not affect identity or scope.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness check |
| GET | `/ready` | Database and storage readiness |
| GET | `/metrics` | Prometheus-format request counts and duration totals; restrict to trusted networks |
| POST | `/api/v1/auth/register` | Create an organization and first admin account |
| POST | `/api/v1/auth/login` | Log in and receive a 12-hour bearer token |
| POST | `/api/v1/auth/verify-email` | Verify an email and activate an account when verification is enabled |
| POST | `/api/v1/auth/resend-verification` | Request a generic verification resend response |
| POST | `/api/v1/auth/logout` | Clear the browser session cookie |
| GET | `/api/v1/auth/me` | Get the authenticated account and organization |
| GET | `/api/v1/audit` | Read workspace audit history (admin only; `limit` and `offset`) |
| POST | `/api/v1/users` | Admin creates a reviewer account in the same organization |
| POST | `/api/v1/documents` | Upload documents (bearer token required) |
| GET | `/api/v1/documents` | List current organization documents, optional `status` filter |
| GET | `/api/v1/documents/{id}` | Read status and extracted fields |
| GET | `/api/v1/documents/{id}/job` | Read durable processing state, attempts, and last error |
| POST | `/api/v1/documents/{id}/retry` | Retry a failed job (admin/reviewer) |
| GET | `/api/v1/documents/{id}/file` | Download original, scoped by organization |
| GET | `/api/v1/documents/{id}/text` | Read page-tagged extracted text |
| POST | `/api/v1/documents/{id}/review` | Correct, approve, reject, or request information |
| POST / GET | `/api/v1/purchase-orders` | Create or list organization purchase orders and line items |
| POST / GET | `/api/v1/delivery-receipts` | Create or list organization delivery receipts |
| POST | `/api/v1/reconciliation` | Compare an extracted invoice with a purchase order and receipt; stores the evidence report |
| GET | `/api/v1/reconciliation/{run_id}` | Read a saved reconciliation run within the current organization |
| GET | `/api/v1/search?q=...` | Search extracted passages, optionally filtered by document type |
| POST | `/api/v1/ask` | Answer from cited passages or return a structured SQL status count |

Errors use FastAPI's JSON `detail` response. Interactive request/response schemas are exposed in `/docs`.

## Architecture

```mermaid
flowchart LR
  Browser --> API[FastAPI]
  API --> DB[(SQLite or PostgreSQL)]
  API --> Files[Private local or S3 storage]
  API --> DB
  Worker[Polling worker] --> DB
  Worker --> PDF[PyMuPDF text extraction]
  Worker --> OCR[Tesseract fallback]
  Worker --> Rules[Classification and Decimal validation]
  Worker --> DB
  Browser --> Review[Human review dashboard]
  Reviewer --> PO[Purchase orders and delivery receipts]
  Reviewer --> Recon[Three-way reconciliation]
  Recon --> DB
```

The database remains the durable job queue: upload and job rows commit together, claims are atomic, transient failures retry, and stale leases are reclaimed. SQLite suits local development; Docker Compose runs PostgreSQL. S3-compatible storage is configured with existing buckets and credentials. Reconciliation is deterministic and requires human review. Retrieval uses lexical ranking and signed feature-hash vectors; it is not semantic embedding search. PostgreSQL full-text search/pgvector, learned embeddings, cross-encoder reranking, generated RAG answers, and payment automation are not implemented.

## Evaluation and tests

Run `python -m pytest`, `python -m evals.run_extraction`, `python -m evals.run_ocr`, and `python evals/run_retrieval.py`. GitHub Actions runs these checks on pushes and pull requests. The versioned fixtures are synthetic regression checks, not evidence of production accuracy. OCR evaluation skips when Tesseract is unavailable. The retrieval fixture currently has five queries; its scores describe only that fixture.

## Security and limitations

- Passwords use scrypt hashing; bearer tokens are HMAC signed, expire after 12 hours, and are checked against active user records. The first account registered for an organization becomes its administrator. Tenant scope comes from that authenticated account, not caller-supplied headers.
- Email verification is optional and requires SMTP. The in-memory rate limiter is per process and is not sufficient on its own for a horizontally scaled service.
- Browser sessions use HttpOnly SameSite cookies and same-origin checks; configure Secure cookies and trusted proxy headers behind HTTPS. API clients may continue using bearer tokens.
- Audit events are append-only through the application API, but a database owner can still alter them. Production audit integrity requires restrictive database roles and protected off-site retention.
- Compose backups run daily and keep a local retention window. Treat backup volumes as sensitive; enable storage encryption and off-site copies, then rehearse restores. S3 backups require an existing bucket and credentials.
- OCR depends on Tesseract and language packs. Extraction is a regex baseline and may miss varied layouts. Synthetic quality scores do not predict performance on real invoices.
- PostgreSQL and storage adapters are implemented, but concurrency, restore behavior, S3 permissions, cloud networking, and deployment security still need environment-specific load and security review.
- OCR depends on local Tesseract installation and language packs. Extraction is a regex baseline and may miss varied layouts. Missing information remains missing and is flagged.
- Review history currently stores the latest reviewer and note on the document; a full immutable audit/correction history is future work.
- No payments are initiated. Human review remains required.

## Roadmap

1. **Current MVP:** intake, review, reconciliation, cited search, cookies, verification, audit, PostgreSQL/S3 adapters, migrations, backups, CI, and synthetic evaluation.
2. **Next:** permission-aware invitations, retention/deletion controls, malware scanning, extraction confidence and real-world benchmark data, PostgreSQL search, and load/security testing.
3. **Production rollout:** configure managed database/object storage/email/monitoring, secrets and TLS; complete privacy, recovery, and financial control reviews before onboarding real data.

Suggested commit: `feat: build DocuIntel document intake MVP`
