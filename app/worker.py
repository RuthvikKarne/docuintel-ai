"""Database-backed durable processing worker with leases and bounded retries."""
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import time

from sqlalchemy import and_, or_, select, update

from app.audit import record_event
from app.config import get_settings
from app.db import Base, SessionLocal, engine
from app.models import Document, DocumentChunk, ProcessingJob
from app.observability import configure_error_reporting, report_exception
from app.processing import classify, extract_image, extract_invoice, extract_pdf, validate_invoice
from app.retrieval import make_chunks
from app.storage import get_storage

logger = logging.getLogger("docuintel.worker")
LEASE_MINUTES = 15
MAX_RETRY_DELAY_SECONDS = 60


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _processable(now: datetime):
    return or_(
        and_(ProcessingJob.status == "queued", ProcessingJob.available_at <= now),
        and_(
            ProcessingJob.status == "running",
            or_(ProcessingJob.lease_expires_at.is_(None), ProcessingJob.lease_expires_at <= now),
        ),
    )


def _claim_next_job() -> str | None:
    db = SessionLocal()
    now = _now()
    try:
        candidate = db.scalar(select(ProcessingJob).where(_processable(now)).order_by(ProcessingJob.created_at).limit(1))
        if not candidate:
            return None
        if candidate.attempt_count >= candidate.max_attempts:
            candidate.status, candidate.lease_expires_at = "failed", None
            candidate.last_error = candidate.last_error or "Maximum processing attempts exceeded."
            document = db.get(Document, candidate.document_id)
            if document:
                document.status, document.error = "failed", candidate.last_error[:1000]
            db.commit()
            return candidate.id

        claim = db.execute(update(ProcessingJob).where(
            ProcessingJob.id == candidate.id,
            ProcessingJob.attempt_count < ProcessingJob.max_attempts,
            _processable(now),
        ).values(
            status="running",
            attempt_count=ProcessingJob.attempt_count + 1,
            lease_expires_at=now + timedelta(minutes=LEASE_MINUTES),
            updated_at=now,
        ).execution_options(synchronize_session=False))
        if claim.rowcount != 1:
            db.rollback()
            return None
        document = db.get(Document, candidate.document_id)
        if document:
            document.status = "processing"
            document.error = None
        db.commit()
        return candidate.id
    finally:
        db.close()


def _extract_document(document: Document, db, file_path: str) -> None:
    if document.media_type == "application/pdf":
        text, pages = extract_pdf(file_path)
    else:
        text, pages = extract_image(file_path)
    kind = classify(text)
    data = extract_invoice(text) if kind == "invoice" else {}
    existing = set()
    if data.get("invoice_number"):
        rows = db.scalars(select(Document).where(
            Document.organization_id == document.organization_id,
            Document.id != document.id,
            Document.document_type == "invoice",
        ))
        for row in rows:
            if row.extracted_data:
                try:
                    number = json.loads(row.extracted_data).get("invoice_number")
                    if number:
                        existing.add(number)
                except json.JSONDecodeError:
                    continue
    issues = validate_invoice(data, existing) if kind == "invoice" else []
    document.document_type = kind
    document.extracted_data = json.dumps(data)
    document.validation_issues = json.dumps(issues)
    document.extracted_text = text
    document.page_count = pages
    document.status = "validation_required" if kind == "unknown" or issues else "under_review"
    document.error = None
    db.query(DocumentChunk).filter(DocumentChunk.document_id == document.id).delete(synchronize_session=False)
    db.add_all(DocumentChunk(**chunk) for chunk in make_chunks(document.id, document.organization_id, text))


def process_job(job_id: str) -> str:
    """Process a claimed job; failures are persisted for retry or manual recovery."""
    db = SessionLocal()
    try:
        job = db.get(ProcessingJob, job_id)
        if not job:
            return "ignored"
        if job.status == "failed":
            return "failed"
        if job.status != "running":
            return "ignored"
        document = db.get(Document, job.document_id)
        if not document:
            job.status, job.last_error, job.lease_expires_at = "failed", "Document record is missing.", None
            db.commit()
            return "failed"
        try:
            before_status = document.status
            with get_storage().materialize(document.storage_path) as file_path:
                _extract_document(document, db, str(file_path))
            job.status, job.last_error, job.lease_expires_at = "completed", None, None
            job.updated_at = _now()
            record_event(db, document.organization_id, "document.processing.completed", "document", document.id,
                         before={"status": before_status}, after={"status": document.status,
                         "document_type": document.document_type, "page_count": document.page_count})
            db.commit()
            return "completed"
        except Exception as exc:
            db.rollback()
            job = db.get(ProcessingJob, job_id)
            document = db.get(Document, job.document_id) if job else None
            if not job:
                return "failed"
            job.last_error = str(exc)[:2000]
            job.lease_expires_at = None
            job.updated_at = _now()
            if job.attempt_count >= job.max_attempts:
                job.status = "failed"
                if document:
                    document.status, document.error = "failed", job.last_error[:1000]
            else:
                delay = min(5 * (2 ** max(job.attempt_count - 1, 0)), MAX_RETRY_DELAY_SECONDS)
                job.status, job.available_at = "queued", _now() + timedelta(seconds=delay)
                if document:
                    document.status, document.error = "queued", None
            if document:
                record_event(db, document.organization_id, "document.processing.failed" if job.status == "failed" else "document.processing.retry_scheduled",
                             "document", document.id, before={"status": "processing"},
                             after={"status": document.status}, details={"attempt": job.attempt_count,
                             "error": job.last_error[:500]})
            db.commit()
            logger.exception("Document processing job %s failed on attempt %s", job_id, job.attempt_count)
            report_exception(exc)
            return job.status
    finally:
        db.close()


def process_next_job() -> str | None:
    """Claim and execute one ready job. Safe to call from multiple worker processes."""
    job_id = _claim_next_job()
    if not job_id:
        return None
    return process_job(job_id)


def run_forever(poll_seconds: float = 1.0) -> None:
    settings = get_settings()
    configure_error_reporting(settings)
    if settings.auto_create_schema:
        Base.metadata.create_all(bind=engine)
    logger.info("DocuIntel database worker started; poll interval %.1fs", poll_seconds)
    while True:
        try:
            result = process_next_job()
            if result is None:
                time.sleep(poll_seconds)
        except KeyboardInterrupt:
            logger.info("DocuIntel database worker stopped")
            return
        except Exception as exc:
            logger.exception("Worker loop failed; will retry")
            report_exception(exc)
            time.sleep(max(poll_seconds, 1.0))


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("DOCUINTEL_LOG_LEVEL", "INFO"))
    run_forever(float(os.getenv("DOCUINTEL_WORKER_POLL_SECONDS", "1")))
