"""Explicit document deletion and opt-in age-based retention cleanup."""
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from app.audit import record_event
from app.db import SessionLocal
from app.models import (AuditEvent, DeliveryReceipt, Document, DocumentChunk,
                        ProcessingJob, PurchaseOrder, ReconciliationRun)
from app.storage import get_storage

logger = logging.getLogger("docuintel.retention")


def delete_document(db: Session, document: Document, actor_user_id: str | None,
                    action: str = "document.deleted") -> None:
    """Delete a document's bytes and derived rows while retaining a minimal audit event."""
    storage = get_storage()
    payload = storage.read(document.storage_path)
    suffix = Path(document.filename).suffix.lower()
    if suffix not in {".pdf", ".jpg", ".jpeg", ".png"}:
        raise RuntimeError("Stored document has an unsupported filename suffix.")

    purchase_order_ids = select(PurchaseOrder.id).where(PurchaseOrder.source_document_id == document.id)
    receipt_ids = select(DeliveryReceipt.id).where(DeliveryReceipt.source_document_id == document.id)
    db.execute(delete(ReconciliationRun).where(or_(
        ReconciliationRun.invoice_document_id == document.id,
        ReconciliationRun.purchase_order_id.in_(purchase_order_ids),
        ReconciliationRun.delivery_receipt_id.in_(receipt_ids),
    )))
    db.execute(update(PurchaseOrder).where(PurchaseOrder.source_document_id == document.id)
               .values(source_document_id=None))
    db.execute(update(DeliveryReceipt).where(DeliveryReceipt.source_document_id == document.id)
               .values(source_document_id=None))
    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document.id))
    db.execute(delete(ProcessingJob).where(ProcessingJob.document_id == document.id))
    db.execute(update(AuditEvent).where(
        AuditEvent.organization_id == document.organization_id,
        AuditEvent.resource_type == "document",
        AuditEvent.resource_id == document.id,
    ).values(before_json=None, after_json=None, details_json=None))
    db.delete(document)
    record_event(db, document.organization_id, action, "document", document.id, actor_user_id,
                 before={"exists": True},
                 after={"deleted": True},
                 details={"file_bytes": len(payload), "document_data_removed": True,
                          "prior_audit_payloads_redacted": True})
    db.flush()

    storage.delete(document.storage_path)
    try:
        db.commit()
    except Exception:
        db.rollback()
        # Restore the original object if the database transaction could not commit.
        storage.save(document.organization_id, document.id, suffix, payload)
        raise


def purge_expired_documents(retention_days: int) -> int:
    """Permanently remove inactive documents older than the configured retention period."""
    if retention_days <= 0:
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    removed = 0
    with SessionLocal() as db:
        ids = list(db.scalars(select(Document.id).where(
            Document.created_at < cutoff,
            Document.status.notin_(("queued", "processing")),
        ).order_by(Document.created_at)))
    for document_id in ids:
        with SessionLocal() as db:
            document = db.get(Document, document_id)
            if not document or document.status in {"queued", "processing"}:
                continue
            try:
                delete_document(db, document, None, "document.retention_deleted")
                removed += 1
            except Exception:
                db.rollback()
                logger.exception("Retention cleanup failed for document %s", document_id)
    return removed
