"""Helpers for append-only audit events. Callers add events in the same transaction as changes."""
import json
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import AuditEvent


def record_event(
    db: Session,
    organization_id: str,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    actor_user_id: str | None = None,
    before: dict | None = None,
    after: dict | None = None,
    details: dict | None = None,
) -> AuditEvent:
    event = AuditEvent(
        id=str(uuid.uuid4()), organization_id=organization_id,
        actor_user_id=actor_user_id, action=action, resource_type=resource_type,
        resource_id=resource_id,
        before_json=json.dumps(before, sort_keys=True, default=str) if before is not None else None,
        after_json=json.dumps(after, sort_keys=True, default=str) if after is not None else None,
        details_json=json.dumps(details, sort_keys=True, default=str) if details is not None else None,
        created_at=datetime.now(timezone.utc),
    )
    db.add(event)
    return event
