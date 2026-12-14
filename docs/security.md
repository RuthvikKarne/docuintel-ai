# Security and privacy

## Implemented controls

- Passwords are hashed with scrypt. Signed bearer tokens expire after 12 hours; browser sign-in uses an HttpOnly, SameSite=Lax cookie. Enable `DOCUINTEL_COOKIE_SECURE=true` behind HTTPS.
- Cookie-authenticated unsafe requests are checked against the request origin. Keep the service on one origin and configure trusted proxy headers correctly behind TLS termination.
- Login, registration, verification, and resend routes have a configurable per-process IP rate limit. Multi-worker or multi-host production deployments must add a shared API gateway or distributed rate limiter.
- SMTP email verification can be enabled with `DOCUINTEL_REQUIRE_EMAIL_VERIFICATION=true`. Tokens are random, stored as SHA-256 hashes, expire after 24 hours, and are single-use. Reviewer accounts follow the same verification path when enabled.
- User and document queries are scoped to the authenticated organization. Uploads require supported media types, matching file signatures, and configured size limits.
- When configured, uploads are scanned through ClamAV's INSTREAM protocol. A scanner outage or malformed scanner response fails closed; production configuration rejects startup if scanning is required but unconfigured.
- Keep ClamAV on the private Compose network. Its TCP protocol is not encrypted and its port must not be exposed to the public network.
- Authentication throttling can use an atomic Redis sliding window shared by app replicas. The process-local implementation remains the development fallback.
- Admins can permanently delete a document and its derived content. Scheduled age-based deletion is opt-in and disabled at zero days. Deletion redacts existing per-document audit payloads but keeps event metadata; retained backups may still contain deleted content until backup retention expires.
- Review, account, processing, upload, purchase-order, receipt, and reconciliation events are written to the `audit_events` table in the same database transaction as the corresponding action when possible. The API exposes read-only audit access to organization admins.
- The `/ready` endpoint checks the database and configured storage adapter. `/metrics` reports route-template request counts and duration totals. Restrict metrics to trusted networks.
- Optional Sentry reporting is disabled unless a DSN is configured. It uses `send_default_pii=false`; review your provider contract and event-retention settings before enabling it.

## Deployment requirements and limits

- Set a strong random `DOCUINTEL_AUTH_SECRET` from a secret manager. Changing it invalidates every active token.
- Use HTTPS, Secure cookies, a restrictive reverse proxy, private database and bucket networking, least-privilege credentials, and encrypted persistent volumes.
- `docker-compose.production.yml` supplies a Caddy TLS proxy and mandatory production settings. It requires a real DNS name, reachable ports 80/443, SMTP credentials, strong secrets, Redis, and the `security` profile for ClamAV. Production startup checks reject missing/weak core settings; this template is not a substitute for host hardening or a security review.
- Enable email verification and configure SMTP before public registration. The current app does not support invitation-only registration, MFA, account recovery, or session revocation beyond expiry/logout.
- The application audit API has no update or delete operation, but document erasure redacts prior event payloads so extracted finance fields do not survive in audit history. Event metadata is retained, and database administrators can still alter records. For tamper evidence, use restricted database roles, database audit logging, and protected off-site backups.
- Local rate limiting is not distributed. Do not assume its configured request count is global across worker processes.
- S3 bucket policies, public-access blocks, versioning, lifecycle/retention, KMS keys, and backup replication are operator-managed. The app requests the configured server-side encryption mode (`AES256` or `aws:kms`) for each uploaded object and off-site backup.
- Backups contain sensitive documents or metadata. Store them encrypted, limit access, verify retention, and rehearse restores before using confidential data.
- Choose document and backup retention together. Local deletion cannot erase copies already written to backups or prior S3 object versions; configure lifecycle/version cleanup and verify the policy for your jurisdiction and contracts.
- OCR and extraction output is untrusted. Reviewers must verify all financial fields. The system does not initiate or authorize payments.
- This repository is a portfolio MVP, not a certified financial service. Complete privacy, threat-model, dependency, penetration, availability, and accounting-control reviews before production use.
