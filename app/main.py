from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import uuid

from fastapi import BackgroundTasks, Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import Base, SessionLocal, engine, get_db
from app.models import Document
from app.processing import classify, extract_image, extract_invoice, extract_pdf, validate_invoice
from app.schemas import DocumentOut

ALLOWED = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png"}


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="DocuIntel AI", version="0.1.0", description="Document ingestion, extraction, validation, and human review.", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


def _as_out(doc: Document) -> dict:
    return {
        "id": doc.id, "organization_id": doc.organization_id, "filename": doc.filename,
        "media_type": doc.media_type, "checksum": doc.checksum, "status": doc.status,
        "document_type": doc.document_type, "extracted_data": doc.extracted_data,
        "validation_issues": doc.validation_issues, "page_count": doc.page_count,
        "error": doc.error, "reviewer": doc.reviewer, "review_note": doc.review_note,
        "created_at": doc.created_at.isoformat(),
    }


def _process(document_id: str) -> None:
    db = SessionLocal()
    try:
        doc = db.get(Document, document_id)
        if not doc or doc.status != "queued":
            return
        doc.status = "processing"
        db.commit()
        if doc.media_type == "application/pdf":
            text, pages = extract_pdf(doc.storage_path)
        else:
            text, pages = extract_image(doc.storage_path)
        kind = classify(text)
        data = extract_invoice(text) if kind == "invoice" else {}
        existing = set()
        if data.get("invoice_number"):
            for row in db.scalars(select(Document).where(Document.organization_id == doc.organization_id, Document.id != doc.id, Document.document_type == "invoice")):
                if row.extracted_data:
                    try:
                        number = json.loads(row.extracted_data).get("invoice_number")
                        if number:
                            existing.add(number)
                    except json.JSONDecodeError:
                        pass
        issues = validate_invoice(data, existing) if kind == "invoice" else []
        doc.document_type = kind
        doc.extracted_data = json.dumps(data)
        doc.validation_issues = json.dumps(issues)
        doc.extracted_text = text
        doc.page_count = pages
        doc.status = "validation_required" if kind == "unknown" or issues else "under_review"
        doc.error = None
        db.commit()
    except Exception as exc:
        db.rollback()
        doc = db.get(Document, document_id)
        if doc:
            doc.status, doc.error = "failed", str(exc)[:1000]
            db.commit()
    finally:
        db.close()


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "service": "docuintel-api"}


@app.post("/api/v1/documents", response_model=list[DocumentOut], status_code=202)
async def upload_documents(background: BackgroundTasks, files: list[UploadFile] = File(...), organization_id: str = Header(default="demo", alias="X-Organization-ID"), db: Session = Depends(get_db)):
    if not organization_id or len(organization_id) > 100:
        raise HTTPException(400, "Invalid organization identifier.")
    if len(files) > 20:
        raise HTTPException(400, "Upload at most 20 files at once.")
    result = []
    for upload in files:
        media = upload.content_type or ""
        payload = await upload.read(get_settings().max_upload_bytes + 1)
        if len(payload) > get_settings().max_upload_bytes:
            raise HTTPException(413, f"{upload.filename}: file exceeds the configured size limit.")
        suffix = Path(upload.filename or "").suffix.lower()
        expected = {".pdf": ("application/pdf", b"%PDF-"), ".jpg": ("image/jpeg", b"\xff\xd8\xff"), ".jpeg": ("image/jpeg", b"\xff\xd8\xff"), ".png": ("image/png", b"\x89PNG\r\n\x1a\n")}
        if suffix not in expected or media not in ALLOWED or not payload.startswith(expected[suffix][1]) or expected[suffix][0] != media:
            raise HTTPException(415, f"{upload.filename}: upload a valid PDF, JPEG, or PNG file.")
        checksum = hashlib.sha256(payload).hexdigest()
        duplicate = db.scalar(select(Document).where(Document.organization_id == organization_id, Document.checksum == checksum))
        if duplicate:
            result.append(_as_out(duplicate))
            continue
        document_id = str(uuid.uuid4())
        path = get_settings().upload_dir / f"{document_id}{expected[suffix][1] and suffix}"
        path.write_bytes(payload)
        doc = Document(id=document_id, organization_id=organization_id, filename=Path(upload.filename or "document").name[:255], media_type=media, checksum=checksum, storage_path=str(path), status="queued")
        db.add(doc)
        db.commit()
        db.refresh(doc)
        result.append(_as_out(doc))
        background.add_task(_process, document_id)
    return result


@app.get("/api/v1/documents", response_model=list[DocumentOut])
def list_documents(status: str | None = None, organization_id: str = Header(default="demo", alias="X-Organization-ID"), db: Session = Depends(get_db)):
    query = select(Document).where(Document.organization_id == organization_id).order_by(Document.created_at.desc()).limit(200)
    if status:
        query = query.where(Document.status == status)
    return [_as_out(d) for d in db.scalars(query)]


@app.get("/api/v1/documents/{document_id}", response_model=DocumentOut)
def get_document(document_id: str, organization_id: str = Header(default="demo", alias="X-Organization-ID"), db: Session = Depends(get_db)):
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.organization_id == organization_id))
    if not doc:
        raise HTTPException(404, "Document not found.")
    return _as_out(doc)


@app.get("/api/v1/documents/{document_id}/file")
def get_document_file(document_id: str, organization_id: str = Header(default="demo", alias="X-Organization-ID"), db: Session = Depends(get_db)):
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.organization_id == organization_id))
    if not doc or not Path(doc.storage_path).is_file():
        raise HTTPException(404, "Document not found.")
    return FileResponse(doc.storage_path, media_type=doc.media_type, filename=doc.filename)


@app.post("/api/v1/documents/{document_id}/review", response_model=DocumentOut)
def review_document(document_id: str, payload: dict, reviewer: str = Header(default="demo-reviewer", alias="X-Reviewer"), organization_id: str = Header(default="demo", alias="X-Organization-ID"), db: Session = Depends(get_db)):
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.organization_id == organization_id))
    if not doc:
        raise HTTPException(404, "Document not found.")
    action = payload.get("action")
    if action not in {"approve", "reject", "request_information", "correct"}:
        raise HTTPException(422, "Action must be approve, reject, request_information, or correct.")
    if action == "correct":
        corrected = payload.get("fields")
        if not isinstance(corrected, dict):
            raise HTTPException(422, "Corrected fields must be an object.")
        current = json.loads(doc.extracted_data or "{}")
        current.update(corrected)
        doc.extracted_data = json.dumps(current)
        doc.validation_issues = json.dumps(validate_invoice(current))
    doc.review_note = str(payload.get("note", ""))[:2000] or None
    doc.reviewer = reviewer[:200]
    doc.status = {"approve": "approved", "reject": "rejected", "request_information": "validation_required", "correct": "under_review"}[action]
    doc.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(doc)
    return _as_out(doc)


@app.get("/api/v1/documents/{document_id}/text")
def get_document_text(document_id: str, organization_id: str = Header(default="demo", alias="X-Organization-ID"), db: Session = Depends(get_db)):
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.organization_id == organization_id))
    if not doc:
        raise HTTPException(404, "Document not found.")
    return {"document_id": doc.id, "text": doc.extracted_text or "", "page_count": doc.page_count}
