# Architecture

The current implementation is a modular FastAPI application with a local file store and SQLAlchemy metadata. SQLite provides zero-setup development and stores document metadata plus durable processing jobs. A separate polling worker claims jobs atomically, retries transient failures, and recovers expired leases. Authentication uses scrypt password hashes and HMAC-signed bearer tokens. Every document operation derives its organization scope from the authenticated user.

```mermaid
sequenceDiagram
  actor Reviewer
  participant UI as Dashboard
  participant API as FastAPI
  participant Store as Local file store
  participant DB as SQLite
  participant Pipe as Processing task
  Reviewer->>UI: Select documents
  UI->>API: POST multipart files
  API->>Store: Validate and save bytes
  API->>DB: Commit document + queued job
  API-->>UI: 202 Accepted
  loop Poll for ready work
    Pipe->>DB: Atomically claim queued or expired-lease job
  end
  Pipe->>Store: Read source file
  Pipe->>Pipe: Extract, classify, validate
  Pipe->>DB: Persist output and status
  Reviewer->>UI: Inspect, correct, approve/reject
  UI->>API: POST review decision
  API->>DB: Persist current review state
  Reviewer->>UI: Create/verify PO and receipt records
  UI->>API: POST structured records and reconciliation request
  API->>DB: Save organization-scoped evidence report
  API-->>UI: Matched fields, discrepancies, and review signals
  Worker->>DB: Save page-aware text chunks and hashed vectors
  Reviewer->>UI: Search or ask a workspace question
  UI->>API: GET search / POST ask
  API->>DB: Filter chunks by authenticated organization
  API-->>UI: Ranked evidence with document/page citations
```

The deterministic reconciliation engine compares invoice fields and lines with the selected or referenced order and latest matching receipt. Fuzzy description candidates require human confirmation, and every report leaves payment authorization false.

Current operational state remains a local demonstration. SQLite is adequate for a single-worker demo but not high-volume multi-host processing. The planned evolution is PostgreSQL + Alembic, stronger account provisioning, versioned audit events, and S3-compatible storage. Authentication has no registration throttling, email verification, or token revocation endpoint yet.
