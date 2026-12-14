# DocuIntel AI

**Document intake and financial review for finance operations.** DocuIntel accepts PDF/JPEG/PNG files, extracts text, classifies common finance documents, validates invoice fields, detects exact duplicates, and gives a reviewer a simple queue to inspect and decide.

> Current status: runnable portfolio MVP with authentication, organization-scoped access, durable processing, three-way reconciliation, and cited document search with extractive answers. Retrieval uses a lightweight hashed-token vector baseline, not a learned embedding model. This remains a local demo, not a production financial system. Do not upload confidential documents.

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
- Organization-scoped purchase orders and delivery receipts, plus invoice-to-order-to-delivery reconciliation with evidence references and stored reports.
- Exact SKU/description matching; fuzzy description similarity only raises a human-confirmation candidate. Every report requires human review and explicitly keeps payment authorization false.
- Page-aware text chunks with tenant-filtered keyword plus signed feature-hash retrieval, reciprocal-rank fusion, source citations, and extractive answers that abstain without direct keyword evidence.
- A SQL-backed exact count for invoices awaiting review; financial aggregations are not delegated to question answering.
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
  API --> DB[(SQLite metadata)]
  API --> Files[Private local file store]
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

The MVP uses its relational database as a durable job queue: upload and job records commit together; worker claims are atomic; transient failures retry up to three times; expired worker leases are reclaimed. This avoids a separate broker and keeps the local stack small. SQLite is suitable for the single-worker demo; PostgreSQL is planned for higher concurrency. Reconciliation is deterministic and uses a small monetary tolerance; similarity only suggests candidates for a person to verify. Retrieval combines IDF-weighted keyword ranking and signed feature-hash token vectors with reciprocal-rank fusion. Feature hashing is lexical and collision-prone; it is not semantic embedding search. S3-compatible storage, learned embeddings, PostgreSQL full-text search/pgvector, cross-encoder reranking, and generated RAG answers remain planned.

## Evaluation and tests

Run `python -m pytest` and `python evals/run_retrieval.py`. The retrieval script uses a small synthetic fixture (`synthetic-finance-retrieval-v1`) with five queries. The current run reports Precision@3 0.3333, Recall@3 1.0, MRR 1.0, and NDCG@3 1.0; these results describe only that fixture and are not a general quality claim. Tests also cover classification fallback, extraction and validation, password/token integrity, tenant isolation, review decisions, queue retries, and three-way reconciliation. No OCR or extraction accuracy benchmark is claimed.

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
2. **Advanced workflows:** evaluated hybrid retrieval with citations, duplicate/anomaly review signals, tested accounting tolerances and currency/rounding policy.
3. **Hardening:** rate-limited invitations, PostgreSQL migrations, object storage, immutable audit history, CI, operational metrics, deployment and security review.

Suggested commit: `feat: build DocuIntel document intake MVP`
