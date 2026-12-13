from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import uuid

from fastapi import BackgroundTasks, Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import create_access_token, get_current_user, hash_password, require_roles, verify_password, TOKEN_LIFETIME_SECONDS
from app.config import get_settings
from app.db import Base, SessionLocal, engine, get_db
from app.models import Document, Organization, User
from app.processing import classify, extract_image, extract_invoice, extract_pdf, validate_invoice
from app.schemas import CreateUserRequest, DocumentOut, LoginRequest, RegisterRequest, TokenOut, UserOut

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


def _user_out(user: User, organization: Organization) -> dict:
    return {"id": user.id, "email": user.email, "role": user.role, "organization_id": organization.id, "organization_name": organization.name}


def _token_out(user: User, organization: Organization) -> dict:
    return {"access_token": create_access_token(user.id), "token_type": "bearer", "expires_in": TOKEN_LIFETIME_SECONDS, "user": _user_out(user, organization)}


@app.post("/api/v1/auth/register", response_model=TokenOut, status_code=201)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    """Create an organization and its first administrator."""
    if db.scalar(select(User.id).where(User.email == payload.email)):
        raise HTTPException(409, "An account with this email already exists.")
    organization = Organization(id=str(uuid.uuid4()), name=payload.organization_name.strip())
    user = User(id=str(uuid.uuid4()), organization_id=organization.id, email=payload.email, password_hash=hash_password(payload.password), role="admin")
    db.add_all([organization, user])
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An account with this email already exists.")
    return _token_out(user, organization)


@app.post("/api/v1/auth/login", response_model=TokenOut)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == payload.email, User.active.is_(True)))
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password.", headers={"WWW-Authenticate": "Bearer"})
    organization = db.get(Organization, user.organization_id)
    if not organization:
        raise HTTPException(401, "Account organization is unavailable.")
    return _token_out(user, organization)


@app.get("/api/v1/auth/me", response_model=UserOut)
def auth_me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    organization = db.get(Organization, user.organization_id)
    if not organization:
        raise HTTPException(401, "Account organization is unavailable.")
    return _user_out(user, organization)


@app.post("/api/v1/users", response_model=UserOut, status_code=201)
def create_user(payload: CreateUserRequest, current_user: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    if payload.role != "reviewer":
        raise HTTPException(422, "Organization administrators may create reviewer accounts only.")
    if db.scalar(select(User.id).where(User.email == payload.email)):
        raise HTTPException(409, "An account with this email already exists.")
    user = User(id=str(uuid.uuid4()), organization_id=current_user.organization_id, email=payload.email, password_hash=hash_password(payload.password), role="reviewer")
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An account with this email already exists.")
    organization = db.get(Organization, current_user.organization_id)
    return _user_out(user, organization)


@app.post("/api/v1/documents", response_model=list[DocumentOut], status_code=202)
async def upload_documents(background: BackgroundTasks, files: list[UploadFile] = File(...), current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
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
        duplicate = db.scalar(select(Document).where(Document.organization_id == current_user.organization_id, Document.checksum == checksum))
        if duplicate:
            result.append(_as_out(duplicate))
            continue
        document_id = str(uuid.uuid4())
        path = get_settings().upload_dir / f"{document_id}{expected[suffix][1] and suffix}"
        path.write_bytes(payload)
        doc = Document(id=document_id, organization_id=current_user.organization_id, filename=Path(upload.filename or "document").name[:255], media_type=media, checksum=checksum, storage_path=str(path), status="queued")
        db.add(doc)
        db.commit()
        db.refresh(doc)
        result.append(_as_out(doc))
        background.add_task(_process, document_id)
    return result


@app.get("/api/v1/documents", response_model=list[DocumentOut])
def list_documents(status: str | None = None, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    query = select(Document).where(Document.organization_id == current_user.organization_id).order_by(Document.created_at.desc()).limit(200)
    if status:
        query = query.where(Document.status == status)
    return [_as_out(d) for d in db.scalars(query)]


@app.get("/api/v1/documents/{document_id}", response_model=DocumentOut)
def get_document(document_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.organization_id == current_user.organization_id))
    if not doc:
        raise HTTPException(404, "Document not found.")
    return _as_out(doc)


@app.get("/api/v1/documents/{document_id}/file")
def get_document_file(document_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.organization_id == current_user.organization_id))
    if not doc or not Path(doc.storage_path).is_file():
        raise HTTPException(404, "Document not found.")
    return FileResponse(doc.storage_path, media_type=doc.media_type, filename=doc.filename)


@app.post("/api/v1/documents/{document_id}/review", response_model=DocumentOut)
def review_document(document_id: str, payload: dict, current_user: User = Depends(require_roles("admin", "reviewer")), db: Session = Depends(get_db)):
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.organization_id == current_user.organization_id))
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
    doc.reviewer = current_user.email[:200]
    doc.status = {"approve": "approved", "reject": "rejected", "request_information": "validation_required", "correct": "under_review"}[action]
    doc.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(doc)
    return _as_out(doc)


@app.get("/api/v1/documents/{document_id}/text")
def get_document_text(document_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.organization_id == current_user.organization_id))
    if not doc:
        raise HTTPException(404, "Document not found.")
    return {"document_id": doc.id, "text": doc.extracted_text or "", "page_count": doc.page_count}
