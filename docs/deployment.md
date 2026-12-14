# Deployment and recovery

## Local development

Use Python 3.11+, install `requirements.txt`, copy `.env.example` to `.env`, then run:

```powershell
python -m alembic upgrade head
python -m uvicorn app.main:app --reload
# Separate terminal
python -m app.worker
```

Direct local configuration defaults to SQLite and private files in `data/`. Tesseract OCR is optional locally.

## Docker Compose

`docker compose up --build -d` starts PostgreSQL, Redis, the API, the worker, and a daily database/document backup loop. The API applies the schema baseline before listening. The API port binds to loopback. The local Compose defaults (`POSTGRES_PASSWORD=docuintel_local_only`, no Secure cookie, and no malware scanner) are for a developer machine only.

For a public deployment with TLS, copy `.env.production.example` to the ignored `.env.production`, replace every placeholder, point the domain's DNS records at the host, and allow inbound TCP ports 80 and 443. Generate independent secrets with `python -c "import secrets; print(secrets.token_hex(32))"` and put them in a secret manager. Select document retention only after your organization sets its retention and legal-hold policy. Then run:

```powershell
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.production.yml --profile security up --build -d
```

The production overlay requires PostgreSQL, a 32-byte auth secret, a strong database password, HTTPS, Secure cookies, verified email with SMTP, Redis rate limiting, and a configured ClamAV service. Caddy obtains certificates for the configured domain. ClamAV requires substantial memory; pin a tested image version. The overlay cannot be started without your real domain, secret values, and SMTP credentials. It is a deployment template, not a completed production deployment.

The Compose backup service creates a PostgreSQL 16 custom-format dump and a checksum-manifested document archive immediately, repeats every `DOCUINTEL_BACKUP_INTERVAL_SECONDS` (default 86400), and retains local backups for `DOCUINTEL_BACKUP_RETENTION_DAYS` (default 14). Backups live in the `docuintel_backups` volume. To send copies to an existing S3 bucket, set `DOCUINTEL_BACKUP_S3_BUCKET` and provide credentials through the AWS SDK credential chain. The app does not create buckets or enable versioning for you.

## PostgreSQL and object storage

Docker Compose defaults to PostgreSQL. Direct local development may stay on SQLite. To migrate an existing SQLite database, back it up first, set the source URL and the PostgreSQL target URL, then run:

```powershell
$env:DOCUINTEL_SOURCE_DATABASE_URL = "sqlite:///./data/docuintel.db"
$env:DOCUINTEL_DATABASE_URL = "postgresql+psycopg://user:password@host:5432/docuintel"
python -m app.migrate_database
```

The target database must be empty. The command copies metadata rows; it does not migrate uploaded file contents or the signing secret. Keep the source database and secret until counts and login/workflow behavior are verified.

For S3-compatible document storage, configure `DOCUINTEL_STORAGE_BACKEND=s3`, bucket, region/endpoint, and credentials. Then run `python -m app.migrate_storage`. The command uploads each existing local file, verifies a remote read, and updates its database key while retaining the local original. Confirm the application and worker can read all files before manually cleaning old copies.

Apply later schema changes with `python -m alembic upgrade head`. The initial baseline is intentionally irreversible; take a backup before schema operations.

## Back up and restore

Run a one-off database and document backup with `python -m app.backup`. For PostgreSQL, the command requires `pg_dump` on `PATH`; the Docker image includes the PostgreSQL client. SQLite backups use the online backup API. Configure an off-site backup bucket for a server-side encrypted copy; enable bucket versioning and lifecycle controls in the provider console or infrastructure-as-code.

To restore a PostgreSQL dump to a new empty database:

```powershell
pg_restore --no-owner --no-acl --dbname="postgresql://user:password@host:5432/docuintel_restore" .\backups\docuintel-YYYYMMDDTHHMMSSZ.dump
```

After restoring the database, restore document files into the configured local or S3 storage adapter with `python -m app.restore_documents .\backups\docuintel-files-YYYYMMDDTHHMMSSZ.tar.gz`. Set the original `DOCUINTEL_AUTH_SECRET`, run `alembic upgrade head`, then validate `/ready`, account access, document downloads, processing, and audit history before switching traffic. Take a separate backup before using `pg_restore` against a non-empty target.

## Operations

- `/health` is a liveness check; `/ready` checks the database and configured storage adapter.
- `/metrics` is Prometheus text format. Scrape only on a trusted network.
- Set `DOCUINTEL_SENTRY_DSN` to enable optional Sentry exception reporting. Configure `DOCUINTEL_SENTRY_ENVIRONMENT` by deployment.
- Admin deletion and optional age-based document cleanup are implemented. Retention is disabled at zero days; the application does not implement legal holds or automatically remove data from retained backups or S3 object versions. Configure document, backup, and object lifecycle policies together.
- Rehearse database and object-store recovery, and record actual recovery time and data-loss window for your deployment.
