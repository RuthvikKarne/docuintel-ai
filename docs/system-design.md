# System design

## Current boundaries

- `app/main.py`: API and workflow orchestration.
- `app/models.py` and `app/db.py`: persistence model and session lifecycle.
- `app/processing.py`: document intelligence baseline and deterministic financial checks.
- `app/worker.py`: retryable durable processing and page-aware retrieval indexing.
- `app/reconciliation.py`: deterministic invoice/order/receipt comparison.
- `app/retrieval.py`: lexical plus signed feature-hash retrieval and extractive cited answers.
- `app/static/index.html`: lightweight browser dashboard and review interaction.

The checksum is unique within an organization. Files are addressed by generated UUID, not user-supplied paths. Status moves from `queued` to `processing` and then to `under_review`, `validation_required`, or `failed`; review actions can set `approved` or `rejected`.

## Data and transactions

Each upload writes a UUID-named private file and commits the document and its queued job together. If the database write fails, the just-written file is removed. A separate process polls the job table, claims one ready job with a conditional update, and leases it for 15 minutes. Transient failures are retried up to three total attempts with exponential delays. If a worker dies, another poller can reclaim the job after lease expiry. Admin/reviewer users can manually retry a permanently failed job. Duplicate checks are organization-scoped and backed by a unique constraint.

Successful extraction and page chunk indexing are committed with the document output and job completion. Reprocessing replaces the document's chunks, so a failed extraction does not leave partial new index rows. Retrieval joins chunks back to documents and filters by the verified organization ID before ranking.

## Core relationships

```mermaid
erDiagram
  ORGANIZATION ||--o{ USER : contains
  ORGANIZATION ||--o{ DOCUMENT : owns
  ORGANIZATION ||--o{ PURCHASE_ORDER : owns
  ORGANIZATION ||--o{ DELIVERY_RECEIPT : owns
  ORGANIZATION ||--o{ RECONCILIATION_RUN : owns
  DOCUMENT ||--|| PROCESSING_JOB : queues
  DOCUMENT ||--o{ DOCUMENT_CHUNK : indexes
  PURCHASE_ORDER ||--o{ PURCHASE_ORDER_LINE_ITEM : contains
  DELIVERY_RECEIPT ||--o{ DELIVERY_RECEIPT_LINE_ITEM : contains
  DOCUMENT ||--o{ RECONCILIATION_RUN : reconciles
  PURCHASE_ORDER o|--o{ RECONCILIATION_RUN : compares
  DELIVERY_RECEIPT o|--o{ RECONCILIATION_RUN : compares
```

SQLite demo tables use UUID primary keys and explicit tenant columns. Several logical references are indexed but are not database-enforced foreign keys in this MVP; PostgreSQL migrations and referential constraints remain hardening work.

## Known limitations

Registration creates an organization and its initial administrator. Login returns a signed, 12-hour bearer token. Each document API query scopes by the active user’s organization; organization and reviewer headers do not affect that scope. Administrators may create reviewer users within their own organization. The demo still has no registration throttling, token revocation UI, immutable audit table, or deployed service. Do not expose it to untrusted users.
