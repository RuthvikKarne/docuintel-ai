# Project progress

## Stage A — MVP

- [x] Repository setup, local API, upload validation, checksums, PDF extraction, OCR fallback, classification, invoice extraction and validation.
- [x] Review dashboard and API.
- [x] Password-based authentication and organization scoping.
- [x] Durable SQL queue, retry limits, and lease recovery.

## Stage B — Advanced workflows

- [x] Structured purchase orders and delivery receipts.
- [x] Deterministic three-way reconciliation with evidence and human-review safeguards.
- [x] Page-aware chunk indexing, tenant-filtered hybrid lexical/hashed-vector retrieval, citations, and extractive answers.
- [x] Small reproducible synthetic retrieval evaluation.
- [ ] Learned embedding comparison and larger held-out retrieval/evaluation set.
- [ ] Field-level provenance and immutable correction history.
- [ ] Near-duplicate and anomaly review signals.

## Stage C — Hardening and portfolio completion

- [ ] Database migrations, PostgreSQL and production object storage.
- [ ] Rate-limited account provisioning, durable audit events, and retention controls.
- [ ] CI, dependency/security scanning, operational metrics, and reliability/performance tests.
- [ ] Production-oriented deployment guide and demo assets.
- [ ] Resume bullets, project overview, and interview preparation grounded in measured results.

Current working branch: `main`. Completed implementation milestones are committed and pushed directly as requested. Retrieval code and its reproducible evaluation are now implemented and are being prepared for the next commit.
