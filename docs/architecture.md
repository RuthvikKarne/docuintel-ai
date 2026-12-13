# Architecture

The current implementation is a modular FastAPI application with a local file store, SQLAlchemy metadata, SQLite for zero-setup development, and an in-process background task. Authentication uses scrypt password hashes and HMAC-signed bearer tokens. Every document operation derives its organization scope from the authenticated user. Processing modules isolate PDF/OCR, classification, extraction, and financial validation.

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
  API->>DB: Create queued record and checksum
  API-->>UI: 202 Accepted
  API->>Pipe: Schedule processing
  Pipe->>Store: Read source file
  Pipe->>Pipe: Extract, classify, validate
  Pipe->>DB: Persist output and status
  Reviewer->>UI: Inspect, correct, approve/reject
  UI->>API: POST review decision
  API->>DB: Persist current review state
```

Current operational state remains a local demonstration. The planned evolution is PostgreSQL + Alembic, a durable task broker, stronger account provisioning, versioned audit events, and S3-compatible storage. Authentication exists but has no registration throttling, email verification, or token revocation endpoint yet.
