# DocuIntel AI

**A finance document intake and review workspace.** DocuIntel helps a team turn invoices and related finance files into searchable, structured records that a person can check and approve.

[![CI](https://github.com/RuthvikKarne/docuintel-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/RuthvikKarne/docuintel-ai/actions/workflows/ci.yml)

> DocuIntel is an early-stage MVP. Its extraction and matching tools assist reviewers; they do not replace financial controls, and the app never authorizes or sends payments. Review the security and privacy limitations before using real or confidential records.

## What the application does

A user creates a workspace, uploads an invoice or related PDF/image, and gets a processing status. DocuIntel extracts document text, guesses the document type, and looks for common invoice fields such as supplier, invoice number, dates, subtotal, tax, and total. It flags missing or inconsistent values and possible exact duplicates so a reviewer can correct, approve, reject, or request information.

A reviewer can also keep purchase orders and delivery receipts in the workspace and compare them with an invoice. DocuIntel saves a reconciliation report with evidence for human review. Users can search extracted passages or ask questions that return cited source passages; simple queue counts use a database query. The app does not make payment decisions.

### At a glance

- **For:** finance teams that need a review queue for incoming invoices and related documents.
- **Input:** PDF, JPEG, or PNG files, plus optional purchase orders and delivery receipts.
- **Output:** extracted text and invoice fields, validation findings, duplicate warnings, review decisions, and reconciliation evidence.
- **Human role:** reviewers verify the source document and make the final decision.
- **Not included:** payment execution, guaranteed extraction accuracy, or autonomous approval.

## Animated workflow

The dots on the arrows show the normal document path. The review and reconciliation paths are optional human steps. GitHub renders Mermaid diagrams in Markdown; Mermaid's edge animation syntax depends on the Mermaid version GitHub currently serves. If a renderer does not support animation, the labels and arrows still show the workflow.

```mermaid
flowchart LR
  U[Upload PDF or image] e1@--> V[Validate file and check duplicate]
  V e2@--> Q[Save document and durable job]
  Q e3@--> W[Background worker]
  W e4@--> X[Extract PDF text or use OCR]
  X e5@--> C[Classify and extract fields]
  C e6@--> A[Validate totals and flag gaps]
  A e7@--> H[Reviewer checks and decides]
  H e8@--> D[Approved, rejected, or more info]
  H e9@--> R[Optional invoice, PO, receipt comparison]
  R e10@--> H
  X e11@--> S[Search and cited answers]
  H e12@--> L[Workspace audit history]
  e1@{ animation: fast }
  e2@{ animation: fast }
  e3@{ animation: fast }
  e4@{ animation: fast }
  e5@{ animation: fast }
  e6@{ animation: fast }
  e7@{ animation: fast }
  e8@{ animation: fast }
  e9@{ animation: fast }
  e10@{ animation: fast }
  e11@{ animation: fast }
  e12@{ animation: fast }
```

## Features

- PDF, JPEG, and PNG uploads with size, media-type, and file-signature checks.
- Organization-scoped exact duplicate detection using SHA-256.
- Private local file storage for development; PostgreSQL and an optional S3-compatible storage adapter for deployments.
- Durable SQL-backed processing jobs with atomic claims, bounded retries, and recovery of stale worker leases.
- Native PDF text extraction, with optional Tesseract page OCR fallback.
- Deterministic baseline document classification, invoice field extraction, missing-field findings, and decimal-based total checks.
- Reviewer corrections, approval, rejection, and request-for-information actions.
- Purchase orders, delivery receipts, and evidence-backed three-way reconciliation. Fuzzy descriptions only create a candidate for human confirmation.
- Tenant-scoped document search with lexical and signed feature-hash retrieval, plus extractive answers with citations and abstention when evidence is missing.
- Organization accounts, admin/reviewer roles, scrypt password hashing, optional email verification, browser sessions, and bearer-token API access.
- Optional fail-closed ClamAV upload scanning, shared Redis authentication rate limits, administrator document deletion, and opt-in age-based document retention.
- Application audit events, OpenAPI docs, schema migrations, health/readiness checks, Prometheus-format request metrics, optional Sentry reporting, and a Docker backup service.

## Run locally

Requirements: Python 3.11 or newer. Tesseract is optional for local OCR fallback.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m alembic upgrade head
python -m uvicorn app.main:app --reload
```

In a second terminal, run the durable job worker:

```powershell
.venv\Scripts\Activate.ps1
python -m app.worker
```

Open [http://localhost:8000](http://localhost:8000) for the web app and [http://localhost:8000/docs](http://localhost:8000/docs) for the interactive API reference. Local development uses SQLite and files under `data/`.

### Run with Docker Compose

Install and start Docker Desktop first, then run:

```powershell
docker compose up --build -d
docker compose ps
```

Open [http://localhost:8000](http://localhost:8000). Compose starts PostgreSQL, Redis, the web app, a background worker, and the backup loop. The API port binds to localhost only. It creates persistent local volumes for the database, document files, and backups. The default database password is only for local development. Compose starts with a new PostgreSQL volume; it does not automatically copy data from an existing SQLite `data/` directory.

Useful commands:

```powershell
# Check service status
docker compose ps

# Follow application and worker logs
docker compose logs -f docuintel worker

# Stop services and keep data volumes
docker compose down
```

The web app is at `/`, the API reference is at `/docs`, and readiness is at `/ready`. The first user to register creates the workspace administrator. If port 8000 is already occupied, change the host side of the port mapping in `docker-compose.yml` (for example, `127.0.0.1:8002:8000`) and open that port instead.

Stop the services while retaining volumes with `docker compose down`. To remove the local database, files, and backup volumes as well, `docker compose down -v` is destructive.

### Production Compose template

The production overlay requires a domain that points to the host, inbound ports 80/443, SMTP credentials, strong secrets, and enough memory for ClamAV. Copy `.env.production.example` to the ignored `.env.production` file, replace every placeholder, and use different random secrets for PostgreSQL and `DOCUINTEL_AUTH_SECRET`. Generate a secret with `python -c "import secrets; print(secrets.token_hex(32))"`; run it separately for each secret and keep the output in your secret manager. Pick a tested, pinned ClamAV image tag for a controlled deployment.

```powershell
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.production.yml --profile security up --build -d
```

The overlay requires HTTPS, Secure cookies, verified email, Redis-backed rate limiting, and ClamAV scanning; it removes the API's public host port and puts Caddy in front to obtain and renew TLS certificates. Confirm the DNS and firewall setup before starting it. The production overlay has not been run here because it requires your real domain and SMTP credentials.

### Vercel deployment note

Vercel can serve the FastAPI app, but its function filesystem is temporary. When `VERCEL=1` and `DOCUINTEL_DATA_DIR` is unset, DocuIntel uses `/tmp/docuintel` so startup does not try to create directories in the read-only deployment bundle. This is only a preview/smoke-test fallback: the default SQLite database, uploaded files, and generated auth secret in `/tmp` are not durable and may not be shared between function instances. Do not use this fallback for real documents or accounts. A persistent deployment needs hosted PostgreSQL, durable S3-compatible document storage, a stable `DOCUINTEL_AUTH_SECRET`, and a separately hosted worker and backup process. The Docker Compose deployment above supplies the continuous worker and backup services.

## First use

Register the first user to create a workspace and its administrator account. Sign in, upload a sample invoice, wait for the worker to finish, then inspect the extracted fields in the review queue. Add a purchase order and receipt to try reconciliation. Use synthetic documents while evaluating the app.

## API overview

Application endpoints are under `/api/v1`. Browser sessions use HttpOnly cookies; API clients can use the bearer token returned by login. Workspace scope comes from the authenticated account.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Liveness |
| `GET` | `/ready` | Database and storage readiness |
| `GET` | `/metrics` | Request metrics; restrict to trusted networks |
| `POST` | `/api/v1/auth/register` | Create a workspace and first admin |
| `POST` | `/api/v1/auth/login` | Sign in |
| `GET` | `/api/v1/auth/me` | Current account and workspace |
| `GET` | `/api/v1/audit` | Admin access to workspace audit events |
| `POST` | `/api/v1/documents` | Upload one or more documents |
| `GET` | `/api/v1/documents` | List workspace documents |
| `GET` | `/api/v1/documents/{id}` | Document status and extracted fields |
| `GET` | `/api/v1/documents/{id}/job` | Processing job status |
| `POST` | `/api/v1/documents/{id}/retry` | Retry failed processing |
| `GET` | `/api/v1/documents/{id}/file` | Download the scoped original |
| `GET` | `/api/v1/documents/{id}/text` | Read extracted page text |
| `POST` | `/api/v1/documents/{id}/review` | Correct or decide on a document |
| `DELETE` | `/api/v1/documents/{id}` | Admin permanently removes the document and derived content |
| `POST`, `GET` | `/api/v1/purchase-orders`, `/api/v1/delivery-receipts` | Create/list reconciliation records |
| `POST` | `/api/v1/reconciliation` | Compare invoice, order, and receipt |
| `GET` | `/api/v1/reconciliation/{run_id}` | Read a saved reconciliation report |
| `GET` | `/api/v1/search?q=...` | Search extracted text |
| `POST` | `/api/v1/ask` | Return cited evidence or a structured status count |

## Configuration

Start from [`.env.example`](.env.example). Set a long random `DOCUINTEL_AUTH_SECRET` for any shared environment. Enable `DOCUINTEL_COOKIE_SECURE=true` behind HTTPS. Email verification requires SMTP configuration. Setting `DOCUINTEL_CLAMAV_HOST` enables upload scanning; scanner outages then block uploads. Set `DOCUINTEL_REQUIRE_MALWARE_SCAN=true` to make the app refuse to start unless a scanner is configured. Set `DOCUINTEL_RATE_LIMIT_REDIS_URL` to use shared authentication rate limits; without it, the development fallback is per process. Docker Compose configures Redis by default. `DOCUINTEL_DOCUMENT_RETENTION_DAYS=0` disables scheduled deletion; select a positive value only after defining a retention policy. S3-compatible storage requires an existing bucket and credentials from the SDK's credential chain. Sentry reporting is optional via `DOCUINTEL_SENTRY_DSN`.

Restrict `/metrics` to trusted networks. Keep secrets out of source control.

## Backups and restore

Docker Compose runs a backup loop and stores database and document backups in the `docuintel_backups` volume, with a configurable local retention window. A local volume is not an off-site backup. Production deployments should encrypt backups, copy them to protected off-site storage, and rehearse restoration against an isolated database before relying on them. S3 backup upload is optional and requires bucket configuration and credentials.

Document deletion removes the stored file, extracted text and fields, search chunks, processing job, and reconciliation reports that reference the document. It redacts earlier audit payloads for that document but retains the minimal audit event history. Automatic deletion is disabled unless `DOCUINTEL_DOCUMENT_RETENTION_DAYS` is positive; queued and processing documents are skipped. Backups can retain deleted content until their configured retention expires, so set matching off-site backup lifecycle rules. Versioned S3 buckets may retain prior object versions after deletion.

## Tests and evaluation

```powershell
python -m pytest
python -m evals.run_extraction
python -m evals.run_ocr
python evals/run_retrieval.py
```

GitHub Actions runs the repository checks on pushes and pull requests. Evaluation fixtures are synthetic regression examples, not proof of real-world extraction accuracy. OCR evaluation skips when Tesseract is unavailable.

## Architecture and limits

FastAPI serves the web UI and API. A SQL database stores organization, document, review, audit, and durable job records. A separate worker extracts and processes documents. Files are kept in local private storage or the optional S3 adapter. SQLite is convenient for local development; Docker Compose uses PostgreSQL.

Extraction is a regex-based baseline and can miss varied layouts. OCR quality depends on scan quality and installed language packs. Search uses lexical ranking and signed feature-hash retrieval, not semantic embeddings. Review history is represented in application audit events, but those records are not tamper-proof against a database administrator. Application-level audit writes are append-only; protect database roles and retain protected copies for stronger integrity. PostgreSQL concurrency, cloud permissions, restore behavior, and deployment security still need environment-specific review.

## Before production

Set managed secrets and HTTPS, configure SMTP and object storage, restrict metrics, add shared rate limiting, define retention/deletion and malware-scanning policies, benchmark extraction on representative labeled documents, and test load, access controls, and backup recovery. Complete your organization's privacy and financial-control review before processing confidential records.
