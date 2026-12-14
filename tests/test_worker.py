from datetime import datetime, timedelta, timezone
import uuid

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import Document, DocumentChunk, ProcessingJob
from app import worker


def make_worker_db(tmp_path, monkeypatch):
    tmp_path.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{tmp_path / 'worker.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    monkeypatch.setattr(worker, "SessionLocal", factory)
    document_id, job_id = str(uuid.uuid4()), str(uuid.uuid4())
    source = tmp_path / "invoice.pdf"
    source.write_bytes(b"fixture")
    with factory() as db:
        db.add(Document(id=document_id, organization_id=str(uuid.uuid4()), filename="invoice.pdf", media_type="application/pdf", checksum=uuid.uuid4().hex, storage_path=str(source), status="queued"))
        db.add(ProcessingJob(id=job_id, document_id=document_id, status="queued"))
        db.commit()
    return factory, document_id, job_id


def test_worker_retries_transient_failure_then_completes(tmp_path, monkeypatch):
    factory, document_id, job_id = make_worker_db(tmp_path, monkeypatch)
    attempts = {"count": 0}
    text = "INVOICE\nSupplier: Acme\nInvoice No: AC-90\nInvoice Date: 2026-01-02\nCurrency: USD\nSubtotal: 10.00\nTax: 1.00\nTotal: 11.00"

    def flaky_extract(_path):
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise RuntimeError("temporary OCR outage")
        return text, 1

    monkeypatch.setattr(worker, "extract_pdf", flaky_extract)
    assert worker.process_next_job() == "queued"
    with factory() as db:
        job = db.get(ProcessingJob, job_id)
        assert job.status == "queued" and job.attempt_count == 1
        job.available_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()

    assert worker.process_next_job() == "queued"
    with factory() as db:
        job = db.get(ProcessingJob, job_id)
        assert job.status == "queued" and job.attempt_count == 2
        job.available_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()

    assert worker.process_next_job() == "completed"
    with factory() as db:
        job = db.get(ProcessingJob, job_id)
        document = db.get(Document, document_id)
        assert job.status == "completed" and job.attempt_count == 3 and job.last_error is None
        assert document.status == "under_review"
        assert "AC-90" in document.extracted_data
        chunks = db.query(DocumentChunk).filter_by(document_id=document_id).all()
        assert len(chunks) == 1
        assert chunks[0].page_number == 1 and "AC-90" in chunks[0].text


def test_worker_recovers_expired_lease_and_marks_exhausted_jobs_failed(tmp_path, monkeypatch):
    factory, document_id, job_id = make_worker_db(tmp_path, monkeypatch)
    with factory() as db:
        job = db.get(ProcessingJob, job_id)
        job.status = "running"
        job.attempt_count = 1
        job.lease_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    monkeypatch.setattr(worker, "extract_pdf", lambda _path: ("miscellaneous note", 1))
    assert worker.process_next_job() == "completed"
    with factory() as db:
        assert db.get(ProcessingJob, job_id).attempt_count == 2

    failed_doc_id, failed_job_id = str(uuid.uuid4()), str(uuid.uuid4())
    failed_source = tmp_path / "failed.pdf"
    failed_source.write_bytes(b"fixture")
    with factory() as db:
        db.add(Document(id=failed_doc_id, organization_id=str(uuid.uuid4()), filename="failed.pdf", media_type="application/pdf", checksum=uuid.uuid4().hex, storage_path=str(failed_source), status="queued"))
        db.add(ProcessingJob(id=failed_job_id, document_id=failed_doc_id, status="queued", attempt_count=3, last_error="previous processing error"))
        db.commit()
    assert worker.process_next_job() == "failed"
    with factory() as db:
        assert db.get(ProcessingJob, failed_job_id).status == "failed"
        assert db.get(Document, failed_doc_id).status == "failed"
