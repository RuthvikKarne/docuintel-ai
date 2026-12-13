# DocuIntel AI

**Document intake and financial review for finance operations.** DocuIntel accepts PDF/JPEG/PNG files, extracts text, classifies common finance documents, validates invoice fields, detects exact duplicates, and gives a reviewer a simple queue to inspect and decide.

> Current status: runnable MVP foundation. This is a local portfolio demo, not a production financial system. Authentication, real authorization, managed object storage, durable queueing, reconciliation, and RAG are not implemented yet. Do not upload confidential documents.

## What works now

- Multi-file upload with content signature, media type, and file-size validation.
- SHA-256 duplicate detection scoped to an organization header.
- Local private file storage and SQLite metadata.
- Asynchronous-in-request background processing with status and failure capture.
- Native PDF text extraction; optional page OCR fallback when Tesseract is installed.
- Lightweight deterministic classification, including an `unknown` result.
- Schema-shaped invoice fields, missing-field findings, and Decimal-based subtotal/tax/total validation.
- Review, correction, approval, and rejection endpoints plus a responsive review dashboard.
- Tenant filters in the data access layer, OpenAPI docs, Docker setup, and an initial test suite.

## Run locally

Requirements: Python 3.11+. Tesseract OCR is optional locally; the Docker image installs it.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m uvicorn app.main:app --reload
```

Open [http://localhost:8000](http://localhost:8000) for the dashboard or [http://localhost:8000/docs](http://localhost:8000/docs) for OpenAPI.

Run with Docker:

```powershell
docker compose up --build
```

Uploaded files and the SQLite database are stored under `data/` (or the mounted Docker volume). Keep that directory private and back it up according to your needs.

## Configuration

Copy `.env.example` to `.env` and set `DOCUINTEL_DATA_DIR`, `DOCUINTEL_DATABASE_URL`, `DOCUINTEL_MAX_UPLOAD_MB`, and `DOCUINTEL_OCR_ENABLED`. No credentials are required for the local baseline.

## API sketch

All application endpoints are under `/api/v1`. Upload uses multipart form field `files` and optional `X-Organization-ID` (defaults to `demo`).

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness check |
| POST | `/api/v1/documents` | Upload one or more documents |
| GET | `/api/v1/documents` | List documents, optional `status` filter |
| GET | `/api/v1/documents/{id}` | Read status and extracted fields |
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
  API --> Worker[Background task]
  Worker --> PDF[PyMuPDF text extraction]
  Worker --> OCR[Tesseract fallback]
  Worker --> Rules[Classification and Decimal validation]
  Worker --> DB
  Browser --> Review[Human review dashboard]
```

The MVP intentionally starts with a deterministic, local pipeline. PostgreSQL, Redis/Celery, tenant identity, S3-compatible storage, pgvector, and model-backed extraction are planned architecture options rather than implemented claims.

## Evaluation and tests

Run `python -m pytest`. Tests cover classification fallback, missing fields, deterministic financial validation, upload validation, duplicate detection, organization-scoped document access, health, and a review decision. These are engineering tests, not an accuracy benchmark. No benchmark results are claimed. The next evaluation step is a versioned synthetic invoice set with held-out examples and extraction/classification metrics.

## Security and limitations

- The UI and API are for local demonstration. The organization/reviewer headers are identifiers, **not authentication or authorization**; callers can spoof them. Do not expose this service to a network or use it for real approvals.
- There is no durable broker: FastAPI background tasks run in-process and can be lost if the process exits. Failed jobs are visible but have no retry scheduler yet.
- OCR depends on local Tesseract installation and language packs. Extraction is a regex baseline and may miss varied layouts. Missing information remains missing and is flagged.
- Review history currently stores the latest reviewer and note on the document; a full immutable audit/correction history is future work.
- No payments are initiated. Human review remains required.

## Roadmap

1. **MVP foundation (current):** local intake, extraction, invoice checks, review UI, API, Docker, tests.
2. **Advanced workflows:** normalized purchase orders and delivery receipts, deterministic three-way reconciliation, evaluated hybrid retrieval with citations, duplicate/anomaly review signals.
3. **Hardening:** authentication/RBAC, enforced tenant isolation, durable retries, PostgreSQL migrations, object storage, audit history, CI, operational metrics, deployment and security review.

Suggested commit: `feat: build DocuIntel document intake MVP`
