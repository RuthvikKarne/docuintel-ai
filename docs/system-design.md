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

The demo accepts organization identity from a request header, so tenant isolation is not an enforced security boundary. There is no authentication, durable queue, immutable audit table, or deployed service. Do not expose it to untrusted users.
