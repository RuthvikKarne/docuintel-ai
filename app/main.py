from contextlib import asynccontextmanager
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import logging
from pathlib import Path
import threading
import time
import uuid
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import create_access_token, get_current_user, hash_password, require_roles, verify_password, TOKEN_LIFETIME_SECONDS
from app.audit import record_event
from app.config import get_settings
from app.db import Base, engine, get_db
from app.email_verification import create_verification_token, send_verification_email
from app.models import (
    AuditEvent,
    DeliveryReceipt,
    DeliveryReceiptLineItem,
    Document,
    DocumentChunk,
    EmailVerification,
    Organization,
    ProcessingJob,
    PurchaseOrder,
    PurchaseOrderLineItem,
    ReconciliationRun,
    User,
)
from app.malware_scan import MalwareDetected, ScannerUnavailable, check_scanner, scan_upload
from app.observability import configure_error_reporting
from app.processing import validate_invoice
from app.reconciliation import reconcile
from app.retrieval import extractive_answer, hybrid_rank
from app.retention import delete_document
from app.schemas import (
    CreateUserRequest,
    AskRequest,
    EmailRequest,
    DeliveryReceiptCreate,
    DocumentOut,
    LoginRequest,
    ProcessingJobOut,
    PurchaseOrderCreate,
    ReconcileRequest,
    ReconciliationRunOut,
    RegisterRequest,
    TokenOut,
    UserOut,
    VerifyEmailRequest,
)
from app.rate_limit import check_rate_limit_store, enforce_auth_rate_limit
from app.storage import get_storage

ALLOWED = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png"}
logger = logging.getLogger("docuintel.api")
_request_metrics: Counter[tuple[str, str, int]] = Counter()
_request_duration: Counter[tuple[str, str]] = Counter()
_request_metric_lock = threading.Lock()


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    app.state.settings = settings
    settings.validate_production()
    configure_error_reporting(settings)
    if settings.require_malware_scan and not settings.clamav_host:
        raise RuntimeError("DOCUINTEL_CLAMAV_HOST is required when DOCUINTEL_REQUIRE_MALWARE_SCAN is enabled.")
    if settings.rate_limit_redis_url:
        check_rate_limit_store(settings.rate_limit_redis_url)
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    if settings.auto_create_schema:
        Base.metadata.create_all(bind=engine)
    if settings.storage_backend == "s3" and not settings.s3_bucket:
        raise RuntimeError("DOCUINTEL_S3_BUCKET is required when DOCUINTEL_STORAGE_BACKEND=s3.")
    yield


app = FastAPI(title="DocuIntel AI", version="0.1.0", description="Document ingestion, extraction, validation, and human review.", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


@app.middleware("http")
async def request_safety_and_metrics(request: Request, call_next):
    started = time.perf_counter()
    origin = request.headers.get("origin")
    cookie_auth = request.cookies.get("docuintel_session") and not request.headers.get("authorization")
    if cookie_auth and request.method not in {"GET", "HEAD", "OPTIONS"} and origin:
        expected_origin = f"{request.url.scheme}://{request.url.netloc}"
        if origin.rstrip("/") != expected_origin.rstrip("/"):
            return Response("Cross-origin request rejected.", status_code=403)
    response = await call_next(request)
    route = request.scope.get("route")
    route_name = getattr(route, "path", request.url.path)
    duration = time.perf_counter() - started
    with _request_metric_lock:
        _request_metrics[(request.method, route_name, response.status_code)] += 1
        _request_duration[(request.method, route_name)] += duration
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("X-Frame-Options", "DENY")
    return response


def _set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        "docuintel_session", token, max_age=TOKEN_LIFETIME_SECONDS,
        httponly=True, secure=settings.cookie_secure, samesite="lax", path="/",
    )


def _audit_snapshot(document: Document) -> dict:
    return {"status": document.status, "extracted_data": document.extracted_data,
            "validation_issues": document.validation_issues, "reviewer": document.reviewer,
            "review_note": document.review_note}


def _as_out(doc: Document) -> dict:
    return {
        "id": doc.id, "organization_id": doc.organization_id, "filename": doc.filename,
        "media_type": doc.media_type, "checksum": doc.checksum, "status": doc.status,
        "document_type": doc.document_type, "extracted_data": doc.extracted_data,
        "validation_issues": doc.validation_issues, "page_count": doc.page_count,
        "error": doc.error, "reviewer": doc.reviewer, "review_note": doc.review_note,
        "created_at": doc.created_at.isoformat(),
    }


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "service": "docuintel-api"}


@app.get("/ready")
def readiness():
    settings = get_settings()
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
        get_storage().check()
        if settings.rate_limit_redis_url:
            check_rate_limit_store(settings.rate_limit_redis_url)
        if settings.require_malware_scan:
            if not settings.clamav_host:
                raise RuntimeError("Required malware scanner is not configured.")
            check_scanner(settings.clamav_host, settings.clamav_port)
    except Exception as exc:
        logger.exception("Readiness dependency check failed")
        raise HTTPException(503, "A required dependency is unavailable.") from exc
    return {
        "status": "ready", "database": "ok", "storage": settings.storage_backend,
        "rate_limiter": "redis" if settings.rate_limit_redis_url else "process-local",
        "malware_scanner": "clamav" if settings.require_malware_scan else "not-required",
    }


@app.get("/metrics", include_in_schema=False)
def metrics():
    lines = ["# TYPE docuintel_http_requests_total counter", "# TYPE docuintel_http_request_duration_seconds_total counter"]
    with _request_metric_lock:
        for (method, route, status), count in sorted(_request_metrics.items()):
            safe_route = route.replace('"', "")
            lines.append(f'docuintel_http_requests_total{{method="{method}",route="{safe_route}",status="{status}"}} {count}')
        for (method, route), duration in sorted(_request_duration.items()):
            safe_route = route.replace('"', "")
            lines.append(f'docuintel_http_request_duration_seconds_total{{method="{method}",route="{safe_route}"}} {duration:.6f}')
    return Response("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


def _user_out(user: User, organization: Organization) -> dict:
    return {"id": user.id, "email": user.email, "role": user.role, "organization_id": organization.id, "organization_name": organization.name}


def _token_out(user: User, organization: Organization) -> dict:
    return {"access_token": create_access_token(user.id), "token_type": "bearer", "expires_in": TOKEN_LIFETIME_SECONDS, "user": _user_out(user, organization)}


def _job_out(job: ProcessingJob) -> dict:
    return {
        "id": job.id,
        "document_id": job.document_id,
        "status": job.status,
        "attempt_count": job.attempt_count,
        "max_attempts": job.max_attempts,
        "last_error": job.last_error,
        "created_at": job.created_at.isoformat(),
        "updated_at": job.updated_at.isoformat(),
    }


def _po_out(po: PurchaseOrder, db: Session) -> dict:
    lines = db.scalars(select(PurchaseOrderLineItem).where(PurchaseOrderLineItem.purchase_order_id == po.id).order_by(PurchaseOrderLineItem.line_number))
    return {
        "id": po.id, "order_number": po.order_number, "supplier_name": po.supplier_name,
        "currency": po.currency, "order_date": po.order_date,
        "tax_total": str(po.tax_total), "other_charges": str(po.other_charges),
        "source_document_id": po.source_document_id,
        "line_items": [{"sku": line.sku, "description": line.description, "quantity": str(line.quantity), "unit_price": str(line.unit_price), "tax_amount": str(line.tax_amount)} for line in lines],
    }


def _receipt_out(receipt: DeliveryReceipt, db: Session) -> dict:
    lines = db.scalars(select(DeliveryReceiptLineItem).where(DeliveryReceiptLineItem.delivery_receipt_id == receipt.id).order_by(DeliveryReceiptLineItem.line_number))
    return {
        "id": receipt.id, "receipt_number": receipt.receipt_number, "po_reference": receipt.po_reference,
        "supplier_name": receipt.supplier_name, "delivery_date": receipt.delivery_date,
        "source_document_id": receipt.source_document_id,
        "line_items": [{"sku": line.sku, "description": line.description, "quantity": str(line.quantity)} for line in lines],
    }


def _run_out(run: ReconciliationRun) -> dict:
    return {
        "id": run.id, "invoice_document_id": run.invoice_document_id,
        "purchase_order_id": run.purchase_order_id, "delivery_receipt_id": run.delivery_receipt_id,
        "report": json.loads(run.report_json), "created_at": run.created_at.isoformat(),
    }


@app.post("/api/v1/auth/register", status_code=201)
def register(payload: RegisterRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    """Create an organization and its first administrator."""
    enforce_auth_rate_limit(request)
    settings = get_settings()
    if settings.require_email_verification and (not settings.smtp_host or not settings.smtp_from):
        raise HTTPException(503, "Email verification is enabled but SMTP is not configured.")
    if db.scalar(select(User.id).where(User.email == payload.email)):
        raise HTTPException(409, "An account with this email already exists.")
    organization = Organization(id=str(uuid.uuid4()), name=payload.organization_name.strip())
    user = User(id=str(uuid.uuid4()), organization_id=organization.id, email=payload.email, password_hash=hash_password(payload.password), role="admin", active=not settings.require_email_verification)
    db.add_all([organization, user])
    raw_token = None
    if settings.require_email_verification:
        db.query(EmailVerification).filter(EmailVerification.user_id == user.id,
                                           EmailVerification.consumed_at.is_(None)).update({"consumed_at": datetime.now(timezone.utc)})
        raw_token = create_verification_token()
        db.add(EmailVerification(id=str(uuid.uuid4()), user_id=user.id,
                                 token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
                                 expires_at=datetime.now(timezone.utc) + timedelta(hours=24)))
    record_event(db, organization.id, "organization.registered", "organization", organization.id, user.id,
                 after={"name": organization.name, "owner_email": user.email})
    try:
        if raw_token:
            send_verification_email(settings, user.email, raw_token)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An account with this email already exists.")
    except Exception as exc:
        db.rollback()
        logger.exception("Registration email delivery failed")
        raise HTTPException(503, "Could not send the verification email. Check email settings and retry.") from exc
    if raw_token:
        return {"verification_required": True, "message": "Check your email for a verification link."}
    result = _token_out(user, organization)
    _set_session_cookie(response, result["access_token"])
    return result


@app.post("/api/v1/auth/login", response_model=TokenOut)
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    enforce_auth_rate_limit(request)
    user = db.scalar(select(User).where(User.email == payload.email, User.active.is_(True)))
    if not user and get_settings().require_email_verification:
        pending_user = db.scalar(select(User).where(User.email == payload.email, User.active.is_(False)))
        pending = db.scalar(select(EmailVerification.id).where(
            EmailVerification.user_id == pending_user.id,
            EmailVerification.consumed_at.is_(None),
            EmailVerification.expires_at > datetime.now(timezone.utc),
        )) if pending_user else None
        if pending:
            raise HTTPException(403, "Verify your email before signing in.")
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password.", headers={"WWW-Authenticate": "Bearer"})
    organization = db.get(Organization, user.organization_id)
    if not organization:
        raise HTTPException(401, "Account organization is unavailable.")
    record_event(db, user.organization_id, "auth.login", "user", user.id, user.id)
    db.commit()
    result = _token_out(user, organization)
    _set_session_cookie(response, result["access_token"])
    return result


@app.post("/api/v1/auth/verify-email", response_model=TokenOut)
def verify_email(payload: VerifyEmailRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    enforce_auth_rate_limit(request)
    digest = hashlib.sha256(payload.token.encode()).hexdigest()
    verification = db.scalar(select(EmailVerification).where(EmailVerification.token_hash == digest, EmailVerification.consumed_at.is_(None)))
    now = datetime.now(timezone.utc)
    expires = verification.expires_at if verification else None
    if expires and expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if not verification or not expires or expires <= now:
        raise HTTPException(400, "This verification link is invalid or expired.")
    user = db.get(User, verification.user_id)
    organization = db.get(Organization, user.organization_id) if user else None
    if not user or not organization:
        raise HTTPException(400, "This verification link is invalid or expired.")
    user.active = True
    verification.consumed_at = now
    record_event(db, user.organization_id, "auth.email_verified", "user", user.id, user.id)
    db.commit()
    result = _token_out(user, organization)
    _set_session_cookie(response, result["access_token"])
    return result


@app.post("/api/v1/auth/resend-verification")
def resend_verification(payload: EmailRequest, request: Request, db: Session = Depends(get_db)):
    enforce_auth_rate_limit(request)
    settings = get_settings()
    user = db.scalar(select(User).where(User.email == payload.email, User.active.is_(False)))
    if user and settings.smtp_host and settings.smtp_from:
        token = create_verification_token()
        db.query(EmailVerification).filter(EmailVerification.user_id == user.id,
                                           EmailVerification.consumed_at.is_(None)).update({"consumed_at": datetime.now(timezone.utc)})
        db.add(EmailVerification(id=str(uuid.uuid4()), user_id=user.id,
                                 token_hash=hashlib.sha256(token.encode()).hexdigest(),
                                 expires_at=datetime.now(timezone.utc) + timedelta(hours=24)))
        try:
            send_verification_email(settings, user.email, token)
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Verification resend failed")
    return {"message": "If the account needs verification, a new email has been sent."}


@app.post("/api/v1/auth/logout", status_code=204)
def logout(response: Response):
    response.delete_cookie("docuintel_session", path="/", httponly=True, secure=get_settings().cookie_secure, samesite="lax")
    response.status_code = 204
    return response


@app.get("/api/v1/auth/me", response_model=UserOut)
def auth_me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    organization = db.get(Organization, user.organization_id)
    if not organization:
        raise HTTPException(401, "Account organization is unavailable.")
    return _user_out(user, organization)


@app.get("/api/v1/audit")
def list_audit_events(limit: int = 100, offset: int = 0, user: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    if limit < 1 or limit > 500 or offset < 0:
        raise HTTPException(422, "Limit must be 1–500 and offset cannot be negative.")
    rows = db.scalars(select(AuditEvent).where(AuditEvent.organization_id == user.organization_id)
                      .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).offset(offset).limit(limit))
    return [{"id": row.id, "actor_user_id": row.actor_user_id, "action": row.action,
             "resource_type": row.resource_type, "resource_id": row.resource_id,
             "before": json.loads(row.before_json) if row.before_json else None,
             "after": json.loads(row.after_json) if row.after_json else None,
             "details": json.loads(row.details_json) if row.details_json else None,
             "created_at": row.created_at.isoformat()} for row in rows]


@app.post("/api/v1/users", response_model=UserOut, status_code=201)
def create_user(payload: CreateUserRequest, current_user: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    if payload.role != "reviewer":
        raise HTTPException(422, "Organization administrators may create reviewer accounts only.")
    if db.scalar(select(User.id).where(User.email == payload.email)):
        raise HTTPException(409, "An account with this email already exists.")
    settings = get_settings()
    if settings.require_email_verification and (not settings.smtp_host or not settings.smtp_from):
        raise HTTPException(503, "Email verification is enabled but SMTP is not configured.")
    user = User(id=str(uuid.uuid4()), organization_id=current_user.organization_id, email=payload.email,
                password_hash=hash_password(payload.password), role="reviewer", active=not settings.require_email_verification)
    db.add(user)
    raw_token = None
    if settings.require_email_verification:
        raw_token = create_verification_token()
        db.add(EmailVerification(id=str(uuid.uuid4()), user_id=user.id,
                                 token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
                                 expires_at=datetime.now(timezone.utc) + timedelta(hours=24)))
    record_event(db, current_user.organization_id, "user.created", "user", user.id, current_user.id,
                 after={"email": user.email, "role": user.role})
    try:
        if raw_token:
            send_verification_email(settings, user.email, raw_token)
        db.commit()
    except Exception as exc:
        db.rollback()
        if isinstance(exc, IntegrityError):
            raise HTTPException(409, "An account with this email already exists.") from exc
        logger.exception("Reviewer verification email delivery failed")
        raise HTTPException(503, "Could not send the reviewer verification email.") from exc
    organization = db.get(Organization, current_user.organization_id)
    return _user_out(user, organization)


@app.post("/api/v1/documents", response_model=list[DocumentOut], status_code=202)
async def upload_documents(files: list[UploadFile] = File(...), current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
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
        try:
            scan_upload(payload, get_settings().clamav_host, get_settings().clamav_port,
                        get_settings().clamav_timeout_seconds)
        except MalwareDetected as exc:
            raise HTTPException(422, "Upload rejected by malware scanner.") from exc
        except ScannerUnavailable as exc:
            logger.exception("Configured malware scanner is unavailable")
            raise HTTPException(503, "Malware scanning is temporarily unavailable; upload was not accepted.") from exc
        checksum = hashlib.sha256(payload).hexdigest()
        duplicate = db.scalar(select(Document).where(Document.organization_id == current_user.organization_id, Document.checksum == checksum))
        if duplicate:
            result.append(_as_out(duplicate))
            continue
        document_id = str(uuid.uuid4())
        storage = get_storage()
        location = storage.save(current_user.organization_id, document_id, suffix, payload)
        doc = Document(id=document_id, organization_id=current_user.organization_id, filename=Path(upload.filename or "document").name[:255], media_type=media, checksum=checksum, storage_path=location, status="queued")
        job = ProcessingJob(id=str(uuid.uuid4()), document_id=document_id, status="queued")
        db.add_all([doc, job])
        record_event(db, current_user.organization_id, "document.uploaded", "document", document_id, current_user.id,
                     after={"filename": doc.filename, "media_type": media, "checksum": checksum, "bytes": len(payload)})
        try:
            db.commit()
        except Exception:
            db.rollback()
            storage.delete(location)
            raise
        db.refresh(doc)
        result.append(_as_out(doc))
    return result


@app.get("/api/v1/documents/{document_id}/job", response_model=ProcessingJobOut)
def get_document_job(document_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    document = db.scalar(select(Document).where(Document.id == document_id, Document.organization_id == current_user.organization_id))
    if not document:
        raise HTTPException(404, "Document not found.")
    job = db.scalar(select(ProcessingJob).where(ProcessingJob.document_id == document_id))
    if not job:
        raise HTTPException(404, "No processing job exists for this document.")
    return _job_out(job)


@app.post("/api/v1/documents/{document_id}/retry", response_model=ProcessingJobOut, status_code=202)
def retry_document(document_id: str, current_user: User = Depends(require_roles("admin", "reviewer")), db: Session = Depends(get_db)):
    document = db.scalar(select(Document).where(Document.id == document_id, Document.organization_id == current_user.organization_id))
    if not document:
        raise HTTPException(404, "Document not found.")
    job = db.scalar(select(ProcessingJob).where(ProcessingJob.document_id == document_id))
    if not job:
        raise HTTPException(404, "No processing job exists for this document.")
    if job.status != "failed":
        raise HTTPException(409, "Only failed processing jobs can be retried.")
    job.status, job.attempt_count, job.last_error, job.lease_expires_at = "queued", 0, None, None
    job.available_at = datetime.now(timezone.utc)
    document.status, document.error = "queued", None
    record_event(db, current_user.organization_id, "document.retry_queued", "document", document.id, current_user.id,
                 before={"status": "failed"}, after={"status": "queued"})
    db.commit()
    db.refresh(job)
    return _job_out(job)


@app.post("/api/v1/purchase-orders", status_code=201)
def create_purchase_order(payload: PurchaseOrderCreate, current_user: User = Depends(require_roles("admin", "reviewer")), db: Session = Depends(get_db)):
    if payload.source_document_id:
        source = db.scalar(select(Document).where(Document.id == payload.source_document_id, Document.organization_id == current_user.organization_id))
        if not source:
            raise HTTPException(404, "Purchase order source document not found.")
        if source.document_type != "purchase_order" or source.status != "approved":
            raise HTTPException(409, "Source document must be an approved purchase order.")
    po = PurchaseOrder(
        id=str(uuid.uuid4()), organization_id=current_user.organization_id,
        order_number=payload.order_number, supplier_name=payload.supplier_name,
        currency=payload.currency, order_date=payload.order_date,
        tax_total=payload.tax_total, other_charges=payload.other_charges,
        source_document_id=payload.source_document_id, created_by_user_id=current_user.id,
    )
    db.add(po)
    try:
        db.flush()
        db.add_all([PurchaseOrderLineItem(
            id=str(uuid.uuid4()), purchase_order_id=po.id, line_number=index + 1,
            sku=line.sku, description=line.description, quantity=line.quantity,
            unit_price=line.unit_price, tax_amount=line.tax_amount,
        ) for index, line in enumerate(payload.line_items)])
        record_event(db, current_user.organization_id, "purchase_order.created", "purchase_order", po.id, current_user.id,
                     after={"order_number": po.order_number, "supplier_name": po.supplier_name, "currency": po.currency,
                            "line_count": len(payload.line_items)})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A purchase order with this number already exists in the organization.")
    db.refresh(po)
    return _po_out(po, db)


@app.get("/api/v1/purchase-orders")
def list_purchase_orders(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    orders = db.scalars(select(PurchaseOrder).where(PurchaseOrder.organization_id == current_user.organization_id).order_by(PurchaseOrder.created_at.desc()).limit(200))
    return [_po_out(po, db) for po in orders]


@app.post("/api/v1/delivery-receipts", status_code=201)
def create_delivery_receipt(payload: DeliveryReceiptCreate, current_user: User = Depends(require_roles("admin", "reviewer")), db: Session = Depends(get_db)):
    if payload.source_document_id:
        source = db.scalar(select(Document).where(Document.id == payload.source_document_id, Document.organization_id == current_user.organization_id))
        if not source:
            raise HTTPException(404, "Delivery receipt source document not found.")
        if source.document_type != "delivery_receipt" or source.status != "approved":
            raise HTTPException(409, "Source document must be an approved delivery receipt.")
    receipt = DeliveryReceipt(
        id=str(uuid.uuid4()), organization_id=current_user.organization_id,
        receipt_number=payload.receipt_number, po_reference=payload.po_reference,
        supplier_name=payload.supplier_name, delivery_date=payload.delivery_date,
        source_document_id=payload.source_document_id, created_by_user_id=current_user.id,
    )
    db.add(receipt)
    try:
        db.flush()
        db.add_all([DeliveryReceiptLineItem(
            id=str(uuid.uuid4()), delivery_receipt_id=receipt.id, line_number=index + 1,
            sku=line.sku, description=line.description, quantity=line.quantity,
        ) for index, line in enumerate(payload.line_items)])
        record_event(db, current_user.organization_id, "delivery_receipt.created", "delivery_receipt", receipt.id, current_user.id,
                     after={"receipt_number": receipt.receipt_number, "po_reference": receipt.po_reference,
                            "supplier_name": receipt.supplier_name, "line_count": len(payload.line_items)})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A delivery receipt with this number already exists in the organization.")
    db.refresh(receipt)
    return _receipt_out(receipt, db)


@app.get("/api/v1/delivery-receipts")
def list_delivery_receipts(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    receipts = db.scalars(select(DeliveryReceipt).where(DeliveryReceipt.organization_id == current_user.organization_id).order_by(DeliveryReceipt.created_at.desc()).limit(200))
    return [_receipt_out(receipt, db) for receipt in receipts]


@app.post("/api/v1/reconciliation", response_model=ReconciliationRunOut, status_code=201)
def create_reconciliation(payload: ReconcileRequest, current_user: User = Depends(require_roles("admin", "reviewer")), db: Session = Depends(get_db)):
    invoice_doc = db.scalar(select(Document).where(Document.id == payload.invoice_document_id, Document.organization_id == current_user.organization_id))
    if not invoice_doc:
        raise HTTPException(404, "Invoice document not found.")
    if invoice_doc.document_type != "invoice" or invoice_doc.status in {"queued", "processing", "failed"}:
        raise HTTPException(409, "Invoice must finish extraction before reconciliation.")
    try:
        invoice_data = json.loads(invoice_doc.extracted_data or "{}")
    except json.JSONDecodeError:
        invoice_data = {}

    purchase_order = None
    if payload.purchase_order_id:
        purchase_order = db.scalar(select(PurchaseOrder).where(PurchaseOrder.id == payload.purchase_order_id, PurchaseOrder.organization_id == current_user.organization_id))
        if not purchase_order:
            raise HTTPException(404, "Purchase order not found.")
    elif invoice_data.get("purchase_order_reference"):
        requested_ref = str(invoice_data["purchase_order_reference"]).strip().casefold()
        purchase_order = next((po for po in db.scalars(select(PurchaseOrder).where(PurchaseOrder.organization_id == current_user.organization_id)) if po.order_number.strip().casefold() == requested_ref), None)

    receipt = None
    if payload.delivery_receipt_id:
        receipt = db.scalar(select(DeliveryReceipt).where(DeliveryReceipt.id == payload.delivery_receipt_id, DeliveryReceipt.organization_id == current_user.organization_id))
        if not receipt:
            raise HTTPException(404, "Delivery receipt not found.")
    elif purchase_order:
        receipt_rows = db.scalars(select(DeliveryReceipt).where(
            DeliveryReceipt.organization_id == current_user.organization_id,
        ).order_by(DeliveryReceipt.created_at.desc()).limit(200))
        receipt = next((row for row in receipt_rows if row.po_reference.strip().casefold() == purchase_order.order_number.strip().casefold()), None)

    po_data = _po_out(purchase_order, db) if purchase_order else None
    receipt_data = _receipt_out(receipt, db) if receipt else None
    duplicate_doc_id = None
    invoice_number = invoice_data.get("invoice_number")
    supplier = str(invoice_data.get("supplier_name") or "").strip().casefold()
    if invoice_number and supplier:
        for candidate in db.scalars(select(Document).where(
            Document.organization_id == current_user.organization_id,
            Document.document_type == "invoice",
            Document.id != invoice_doc.id,
        )):
            try:
                candidate_data = json.loads(candidate.extracted_data or "{}")
            except json.JSONDecodeError:
                continue
            if str(candidate_data.get("invoice_number") or "").strip().casefold() == str(invoice_number).strip().casefold() and str(candidate_data.get("supplier_name") or "").strip().casefold() == supplier:
                duplicate_doc_id = candidate.id
                break

    report = reconcile(invoice_doc.id, invoice_data, po_data, receipt_data, duplicate_invoice_document_id=duplicate_doc_id)
    run = ReconciliationRun(
        id=str(uuid.uuid4()), organization_id=current_user.organization_id,
        invoice_document_id=invoice_doc.id,
        purchase_order_id=purchase_order.id if purchase_order else None,
        delivery_receipt_id=receipt.id if receipt else None,
        created_by_user_id=current_user.id, report_json=json.dumps(report),
    )
    db.add(run)
    record_event(db, current_user.organization_id, "reconciliation.completed", "reconciliation", run.id, current_user.id,
                 after={"invoice_document_id": invoice_doc.id, "purchase_order_id": run.purchase_order_id,
                        "delivery_receipt_id": run.delivery_receipt_id,
                        "severity": report.get("severity"), "payment_authorized": False})
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(run)
    return _run_out(run)


@app.get("/api/v1/reconciliation/{run_id}", response_model=ReconciliationRunOut)
def get_reconciliation(run_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    run = db.scalar(select(ReconciliationRun).where(ReconciliationRun.id == run_id, ReconciliationRun.organization_id == current_user.organization_id))
    if not run:
        raise HTTPException(404, "Reconciliation run not found.")
    return _run_out(run)


def _retrieve_chunks(query: str, current_user: User, db: Session, limit: int, document_type: str | None) -> list[dict]:
    statement = select(DocumentChunk, Document.filename, Document.document_type).join(
        Document, Document.id == DocumentChunk.document_id,
    ).where(
        DocumentChunk.organization_id == current_user.organization_id,
        Document.organization_id == current_user.organization_id,
    )
    if document_type:
        statement = statement.where(Document.document_type == document_type)
    rows = []
    for chunk, filename, kind in db.execute(statement.limit(2000)):
        rows.append({
            "id": chunk.id, "organization_id": chunk.organization_id,
            "document_id": chunk.document_id, "filename": filename,
            "document_type": kind, "chunk_index": chunk.chunk_index,
            "page_number": chunk.page_number, "text": chunk.text,
            "token_count": chunk.token_count, "embedding_json": chunk.embedding_json,
        })
    return hybrid_rank(query, rows, limit)


@app.get("/api/v1/search")
def search_documents(q: str, limit: int = 5, document_type: str | None = None, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    query = q.strip()
    if not query or len(query) > 500:
        raise HTTPException(422, "Search query must contain 1 to 500 characters.")
    if limit < 1 or limit > 20:
        raise HTTPException(422, "Limit must be between 1 and 20.")
    results = _retrieve_chunks(query, current_user, db, limit, document_type)
    return {"query": query, "retrieval": "keyword_plus_signed_feature_hash_rrf", "results": results}


@app.post("/api/v1/ask")
def ask_documents(payload: AskRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    query = payload.question
    # Exact operational counts are SQL-backed; the answer model does not do arithmetic.
    if any(term in query.casefold() for term in ("awaiting approval", "awaiting review", "pending approval")):
        pending_filter = (
            Document.organization_id == current_user.organization_id,
            Document.document_type == "invoice",
            Document.status.in_(["under_review", "validation_required"]),
        )
        count = db.scalar(select(func.count()).select_from(Document).where(*pending_filter)) or 0
        docs = list(db.scalars(select(Document).where(*pending_filter).order_by(Document.created_at.desc()).limit(20)))
        return {
            "question": query,
            "answer": f"{count} invoice(s) are awaiting review.",
            "abstained": False,
            "answer_method": "structured_sql",
            "citations": [{"document_id": doc.id, "filename": doc.filename, "status": doc.status} for doc in docs[:20]],
            "citation_note": "Citations list up to 20 matching invoices; the count is exact.",
        }
    results = _retrieve_chunks(query, current_user, db, 5, payload.document_type)
    answer = extractive_answer(query, results)
    return {"question": query, **answer, "answer_method": "extractive_with_citations", "retrieval": results}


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


@app.delete("/api/v1/documents/{document_id}", status_code=204)
def remove_document(document_id: str, current_user: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    """Permanently delete an organization's document, derived text, chunks, and job."""
    document = db.scalar(select(Document).where(
        Document.id == document_id,
        Document.organization_id == current_user.organization_id,
    ))
    if not document:
        raise HTTPException(404, "Document not found.")
    try:
        delete_document(db, document, current_user.id)
    except Exception as exc:
        db.rollback()
        logger.exception("Document deletion failed: %s", document_id)
        raise HTTPException(503, "Document deletion could not be completed.") from exc
    return Response(status_code=204)


@app.get("/api/v1/documents/{document_id}/file")
def get_document_file(document_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.organization_id == current_user.organization_id))
    if not doc:
        raise HTTPException(404, "Document not found.")
    try:
        payload = get_storage().read(doc.storage_path)
    except Exception as exc:
        logger.exception("Stored document could not be read: %s", doc.id)
        raise HTTPException(404, "Document file is unavailable.") from exc
    return StreamingResponse(io.BytesIO(payload), media_type=doc.media_type,
                             headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(doc.filename)}"})


@app.post("/api/v1/documents/{document_id}/review", response_model=DocumentOut)
def review_document(document_id: str, payload: dict, current_user: User = Depends(require_roles("admin", "reviewer")), db: Session = Depends(get_db)):
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.organization_id == current_user.organization_id))
    if not doc:
        raise HTTPException(404, "Document not found.")
    before = _audit_snapshot(doc)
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
    record_event(db, current_user.organization_id, f"document.review.{action}", "document", doc.id, current_user.id,
                 before=before, after=_audit_snapshot(doc), details={"note": doc.review_note})
    db.commit()
    db.refresh(doc)
    return _as_out(doc)


@app.get("/api/v1/documents/{document_id}/text")
def get_document_text(document_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.organization_id == current_user.organization_id))
    if not doc:
        raise HTTPException(404, "Document not found.")
    return {"document_id": doc.id, "text": doc.extracted_text or "", "page_count": doc.page_count}
