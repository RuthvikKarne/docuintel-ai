# System design

## Current boundaries

- `app/main.py`: API and workflow orchestration.
- `app/models.py` and `app/db.py`: persistence model and session lifecycle.
- `app/processing.py`: document intelligence baseline and deterministic financial checks.
- `app/static/index.html`: lightweight browser dashboard and review interaction.

The checksum is unique within an organization. Files are addressed by generated UUID, not user-supplied paths. Status moves from `queued` to `processing` and then to `under_review`, `validation_required`, or `failed`; review actions can set `approved` or `rejected`.

## Data and transactions

Each upload persists the file before its metadata row, then records a queued row and schedules processing. A production implementation should coordinate object writes and row creation with cleanup/compensation, use a durable outbox or queue transaction, and add migrations. Duplicate checks are organization-scoped and backed by a unique constraint.

## Known limitations

Registration creates an organization and its initial administrator. Login returns a signed, 12-hour bearer token. Each document API query scopes by the active user’s organization; organization and reviewer headers do not affect that scope. Administrators may create reviewer users within their own organization. The demo still has no registration throttling, token revocation UI, durable queue, immutable audit table, or deployed service. Do not expose it to untrusted users.
