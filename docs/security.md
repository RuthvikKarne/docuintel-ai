# Security and privacy

## Implemented controls

- Passwords are hashed with scrypt. Signed bearer tokens expire after 12 hours; browser sign-in uses an HttpOnly, SameSite=Lax cookie. Enable `DOCUINTEL_COOKIE_SECURE=true` behind HTTPS.
- Cookie-authenticated unsafe requests are checked against the request origin. Keep the service on one origin and configure trusted proxy headers correctly behind TLS termination.
- Login, registration, verification, and resend routes have a configurable per-process IP rate limit. Multi-worker or multi-host production deployments must add a shared API gateway or distributed rate limiter.
- SMTP email verification can be enabled with `DOCUINTEL_REQUIRE_EMAIL_VERIFICATION=true`. Tokens are random, stored as SHA-256 hashes, expire after 24 hours, and are single-use. Reviewer accounts follow the same verification path when enabled.
- User and document queries are scoped to the authenticated organization. Uploads require supported media types, matching file signatures, and configured size limits.
- Review, account, processing, upload, purchase-order, receipt, and reconciliation events are written to the `audit_events` table in the same database transaction as the corresponding action when possible. The API exposes read-only audit access to organization admins.
- The `/ready` endpoint checks the database and configured storage adapter. `/metrics` reports route-template request counts and duration totals. Restrict metrics to trusted networks.
- Optional Sentry reporting is disabled unless a DSN is configured. It uses `send_default_pii=false`; review your provider contract and event-retention settings before enabling it.

## Deployment requirements and limits

- Set a strong random `DOCUINTEL_AUTH_SECRET` from a secret manager. Changing it invalidates every active token.
- Use HTTPS, Secure cookies, a restrictive reverse proxy, private database and bucket networking, least-privilege credentials, and encrypted persistent volumes.
- Enable email verification and configure SMTP before public registration. The current app does not support invitation-only registration, MFA, account recovery, or session revocation beyond expiry/logout.
- The application audit API has no update or delete operation, but database administrators can still alter records. For tamper evidence, use restricted database roles, database audit logging, and protected off-site backups.
- Local rate limiting is not distributed. Do not assume its configured request count is global across worker processes.
- S3 bucket policies, public-access blocks, versioning, lifecycle/retention, KMS keys, and backup replication are operator-managed. The app requests the configured server-side encryption mode (`AES256` or `aws:kms`) for each uploaded object and off-site backup.
- Backups contain sensitive documents or metadata. Store them encrypted, limit access, verify retention, and rehearse restores before using confidential data.
- OCR and extraction output is untrusted. Reviewers must verify all financial fields. The system does not initiate or authorize payments.
- This repository is a portfolio MVP, not a certified financial service. Complete privacy, threat-model, dependency, penetration, availability, and accounting-control reviews before production use.
