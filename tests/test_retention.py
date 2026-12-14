from datetime import datetime, timedelta, timezone
import uuid

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import AuditEvent, Document
from app import retention


class MemoryStorage:
    def __init__(self):
        self.files = {}

    def save(self, organization_id, document_id, suffix, payload):
        key = f"{organization_id}/{document_id}{suffix}"
        self.files[key] = payload
        return key

    def read(self, key):
        return self.files[key]

    def delete(self, key):
        self.files.pop(key, None)


def test_retention_purges_only_expired_non_active_documents(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'retention.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    storage = MemoryStorage()
    monkeypatch.setattr(retention, "SessionLocal", factory)
    monkeypatch.setattr(retention, "get_storage", lambda: storage)

    old_id, active_id = str(uuid.uuid4()), str(uuid.uuid4())
    org_id = str(uuid.uuid4())
    old_path = storage.save(org_id, old_id, ".pdf", b"%PDF-synthetic-old")
    active_path = storage.save(org_id, active_id, ".pdf", b"%PDF-synthetic-active")
    old_date = datetime.now(timezone.utc) - timedelta(days=30)
    with factory() as db:
        db.add_all([
            Document(id=old_id, organization_id=org_id, filename="old.pdf", media_type="application/pdf",
                     checksum="a" * 64, storage_path=str(old_path), status="approved", created_at=old_date),
            Document(id=active_id, organization_id=org_id, filename="active.pdf", media_type="application/pdf",
                     checksum="b" * 64, storage_path=str(active_path), status="processing", created_at=old_date),
        ])
        db.commit()

    assert retention.purge_expired_documents(14) == 1
    assert old_path not in storage.files
    assert active_path in storage.files
    with factory() as db:
        assert db.get(Document, old_id) is None
        assert db.get(Document, active_id) is not None
        event = db.query(AuditEvent).filter_by(resource_id=old_id).one()
        assert event.action == "document.retention_deleted"
    assert retention.purge_expired_documents(0) == 0
    engine.dispose()
