import json
import uuid

import fitz
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import Document, DocumentChunk, ProcessingJob


def pdf_bytes():
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "INVOICE\nSupplier: Acme\nInvoice No: AC-101\nInvoice Date: 2026-01-02\nCurrency: USD\nSubtotal: 10.00\nTax: 1.00\nTotal: 11.00")
    data = doc.tobytes()
    doc.close()
    return data


def register(client, name="Test org"):
    email = f"{uuid.uuid4().hex}@example.test"
    response = client.post("/api/v1/auth/register", json={"organization_name": name, "email": email, "password": "correct horse battery staple"})
    assert response.status_code == 201, response.text
    result = response.json()
    return result["user"], {"Authorization": f"Bearer {result['access_token']}"}, email


def test_authentication_tenant_isolation_duplicate_upload_and_review():
    with TestClient(app) as client:
        assert client.get("/api/v1/documents").status_code == 401
        assert client.post("/api/v1/documents", files={"files": ("x.pdf", pdf_bytes(), "application/pdf")}).status_code == 401

        owner, owner_headers, owner_email = register(client, "Owner workspace")
        other, other_headers, _ = register(client, "Other workspace")
        assert owner["role"] == "admin"
        assert owner["organization_id"] != other["organization_id"]
        assert client.get("/api/v1/auth/me", headers=owner_headers).json()["email"] == owner_email

        payload = pdf_bytes()
        response = client.post("/api/v1/documents", headers=owner_headers, files={"files": ("invoice.pdf", payload, "application/pdf")})
        assert response.status_code == 202
        doc_id = response.json()[0]["id"]
        job = client.get(f"/api/v1/documents/{doc_id}/job", headers=owner_headers)
        assert job.status_code == 200 and job.json()["status"] == "queued"
        duplicate = client.post("/api/v1/documents", headers=owner_headers, files={"files": ("same.pdf", payload, "application/pdf")})
        assert duplicate.json()[0]["id"] == doc_id

        # Organization IDs in caller-controlled headers cannot cross the auth boundary.
        attacker_headers = {**other_headers, "X-Organization-ID": owner["organization_id"]}
        assert client.get("/api/v1/documents", headers=attacker_headers).json() == []
        assert client.get(f"/api/v1/documents/{doc_id}", headers=attacker_headers).status_code == 404
        assert client.get(f"/api/v1/documents/{doc_id}/file", headers=attacker_headers).status_code == 404
        assert client.get(f"/api/v1/documents/{doc_id}/job", headers=attacker_headers).status_code == 404

        review = client.post(f"/api/v1/documents/{doc_id}/review", headers={**owner_headers, "X-Reviewer": "forged@example.test"}, json={"action": "approve"})
        assert review.status_code == 200
        assert review.json()["status"] == "approved"
        assert review.json()["reviewer"] == owner_email

        with SessionLocal() as db:
            row = db.query(ProcessingJob).filter_by(document_id=doc_id).one()
            row.status = "failed"
            db.query(Document).filter_by(id=doc_id).one().status = "failed"
            db.commit()
        retried = client.post(f"/api/v1/documents/{doc_id}/retry", headers=owner_headers)
        assert retried.status_code == 202 and retried.json()["status"] == "queued"


def test_login_and_admin_managed_reviewer_account():
    with TestClient(app) as client:
        owner, owner_headers, email = register(client)
        login = client.post("/api/v1/auth/login", json={"email": email.upper(), "password": "correct horse battery staple"})
        assert login.status_code == 200
        assert login.json()["user"]["id"] == owner["id"]
        assert client.post("/api/v1/auth/login", json={"email": email, "password": "wrong password"}).status_code == 401

        reviewer_email = f"{uuid.uuid4().hex}@example.test"
        created = client.post("/api/v1/users", headers=owner_headers, json={"email": reviewer_email, "password": "a reviewer password"})
        assert created.status_code == 201
        assert created.json()["role"] == "reviewer"
        assert created.json()["organization_id"] == owner["organization_id"]
        reviewer_token = client.post("/api/v1/auth/login", json={"email": reviewer_email, "password": "a reviewer password"}).json()["access_token"]
        reviewer_headers = {"Authorization": f"Bearer {reviewer_token}"}
        assert client.post("/api/v1/users", headers=reviewer_headers, json={"email": f"{uuid.uuid4().hex}@example.test", "password": "another reviewer password"}).status_code == 403
        escalation = client.post("/api/v1/users", headers=owner_headers, json={"email": f"{uuid.uuid4().hex}@example.test", "password": "another reviewer password", "role": "admin"})
        assert escalation.status_code == 422


def test_registration_password_policy_and_file_validation():
    with TestClient(app) as client:
        invalid = client.post("/api/v1/auth/register", json={"organization_name": "Org", "email": "short@example.test", "password": "tiny"})
        assert invalid.status_code == 422
        _, headers, _ = register(client)
        bad = client.post("/api/v1/documents", headers=headers, files={"files": ("bad.pdf", b"not a pdf", "application/pdf")})
        assert bad.status_code == 415
        from app.config import get_settings
        settings = get_settings()
        old = settings.max_upload_bytes
        settings.max_upload_bytes = 8
        try:
            big = client.post("/api/v1/documents", headers=headers, files={"files": ("large.pdf", b"%PDF-1.4 contents", "application/pdf")})
            assert big.status_code == 413
        finally:
            settings.max_upload_bytes = old


def test_admin_can_permanently_delete_document_and_derived_rows():
    from pathlib import Path
    from app.models import AuditEvent

    with TestClient(app) as client:
        owner, headers, _ = register(client, "Deletion workspace")
        payload = pdf_bytes()
        uploaded = client.post("/api/v1/documents", headers=headers,
                               files={"files": ("delete-me.pdf", payload, "application/pdf")})
        assert uploaded.status_code == 202
        doc_id = uploaded.json()[0]["id"]
        with SessionLocal() as db:
            document = db.get(Document, doc_id)
            path = Path(document.storage_path)
            assert path.is_file()
            db.add(DocumentChunk(
                id=str(uuid.uuid4()), organization_id=owner["organization_id"],
                document_id=doc_id, chunk_index=0, page_number=1,
                text="synthetic private invoice text", token_count=4, embedding_json="{}",
            ))
            db.commit()

        reviewer_email = f"{uuid.uuid4().hex}@example.test"
        reviewer = client.post("/api/v1/users", headers=headers,
                               json={"email": reviewer_email, "password": "a reviewer password"})
        assert reviewer.status_code == 201
        reviewer_login = client.post("/api/v1/auth/login", json={
            "email": reviewer_email, "password": "a reviewer password",
        }).json()
        assert client.delete(f"/api/v1/documents/{doc_id}",
                             headers={"Authorization": f"Bearer {reviewer_login['access_token']}"}).status_code == 403

        deleted = client.delete(f"/api/v1/documents/{doc_id}", headers=headers)
        assert deleted.status_code == 204
        assert not path.exists()
        assert client.get(f"/api/v1/documents/{doc_id}", headers=headers).status_code == 404
        with SessionLocal() as db:
            assert db.get(Document, doc_id) is None
            assert db.query(ProcessingJob).filter_by(document_id=doc_id).count() == 0
            assert db.query(DocumentChunk).filter_by(document_id=doc_id).count() == 0
            audit = db.query(AuditEvent).filter_by(resource_id=doc_id, action="document.deleted").one()
            assert json.loads(audit.after_json) == {"deleted": True}
            previous = db.query(AuditEvent).filter(
                AuditEvent.resource_id == doc_id,
                AuditEvent.id != audit.id,
            ).all()
            assert previous
            assert all(event.before_json is None and event.after_json is None and event.details_json is None
                       for event in previous)


def test_malware_detection_blocks_upload_before_storage(monkeypatch):
    from app.malware_scan import MalwareDetected

    def infected(*_args, **_kwargs):
        raise MalwareDetected("test signature")

    monkeypatch.setattr("app.main.scan_upload", infected)
    with TestClient(app) as client:
        _, headers, _ = register(client, "Malware scan workspace")
        response = client.post("/api/v1/documents", headers=headers,
                               files={"files": ("invoice.pdf", pdf_bytes(), "application/pdf")})
        assert response.status_code == 422
        assert response.json()["detail"] == "Upload rejected by malware scanner."
        assert client.get("/api/v1/documents", headers=headers).json() == []


def test_three_way_reconciliation_api_and_tenant_scope():
    with TestClient(app) as client:
        owner, headers, _ = register(client, "Reconciliation workspace")
        _, other_headers, _ = register(client, "Separate workspace")
        invoice_id = str(uuid.uuid4())
        invoice_data = {
            "invoice_number": "INV-500", "supplier_name": "Acme", "purchase_order_reference": "PO-500",
            "currency": "USD", "subtotal": "20.00", "tax_amount": "0.00", "total_amount": "20.00",
            "line_items": [{"sku": "W-1", "description": "Washer", "quantity": "2", "unit_price": "10.00", "line_total": "20.00"}],
        }
        with SessionLocal() as db:
            db.add(Document(
                id=invoice_id, organization_id=owner["organization_id"], filename="invoice.pdf",
                media_type="application/pdf", checksum=uuid.uuid4().hex, storage_path="missing.pdf",
                status="under_review", document_type="invoice", extracted_data=json.dumps(invoice_data),
            ))
            db.commit()

        po_response = client.post("/api/v1/purchase-orders", headers=headers, json={
            "order_number": "PO-500", "supplier_name": "Acme", "currency": "USD", "tax_total": "0",
            "line_items": [{"sku": "W-1", "description": "Washer", "quantity": "2", "unit_price": "10.00"}],
        })
        assert po_response.status_code == 201, po_response.text
        po = po_response.json()
        receipt_response = client.post("/api/v1/delivery-receipts", headers=headers, json={
            "receipt_number": "GR-500", "po_reference": "PO-500", "supplier_name": "Acme",
            "line_items": [{"sku": "W-1", "description": "Washer", "quantity": "2"}],
        })
        assert receipt_response.status_code == 201, receipt_response.text

        run_response = client.post("/api/v1/reconciliation", headers=headers, json={"invoice_document_id": invoice_id})
        assert run_response.status_code == 201, run_response.text
        run = run_response.json()
        assert run["purchase_order_id"] == po["id"]
        assert run["report"]["severity"] == "none"
        assert run["report"]["payment_authorized"] is False
        assert client.get(f"/api/v1/reconciliation/{run['id']}", headers=headers).json()["report"] == run["report"]
        assert client.get(f"/api/v1/reconciliation/{run['id']}", headers=other_headers).status_code == 404
        assert len(client.get("/api/v1/purchase-orders", headers=other_headers).json()) == 0


def test_search_and_question_answering_are_cited_and_tenant_scoped():
    from app.retrieval import hashed_vector
    with TestClient(app) as client:
        owner, headers, _ = register(client, "Search workspace")
        other, other_headers, _ = register(client, "Private search workspace")
        doc_ids = [str(uuid.uuid4()), str(uuid.uuid4())]
        with SessionLocal() as db:
            for doc_id, org_id, filename, text in [
                (doc_ids[0], owner["organization_id"], "terms.pdf", "Payment terms are net 30 days from invoice date."),
                (doc_ids[1], other["organization_id"], "private.pdf", "Supplier payment terms are net 90 days."),
            ]:
                db.add(Document(id=doc_id, organization_id=org_id, filename=filename, media_type="application/pdf", checksum=uuid.uuid4().hex, storage_path="missing.pdf", status="under_review", document_type="invoice"))
                vector = json.dumps(hashed_vector(text))
                db.add(DocumentChunk(id=str(uuid.uuid4()), organization_id=org_id, document_id=doc_id, chunk_index=0, page_number=2, text=text, token_count=len(text.split()), embedding_json=vector))
            db.commit()
        search = client.get("/api/v1/search", headers=headers, params={"q": "payment terms net 30", "limit": 5})
        assert search.status_code == 200
        assert all(row["document_id"] == doc_ids[0] for row in search.json()["results"])
        answer = client.post("/api/v1/ask", headers=headers, json={"question": "What are the payment terms?"})
        assert answer.status_code == 200
        assert "net 30 days" in answer.json()["answer"]
        assert answer.json()["citations"][0]["document_id"] == doc_ids[0]
        count = client.post("/api/v1/ask", headers=headers, json={"question": "How many invoices are awaiting approval?"})
        assert count.json()["answer_method"] == "structured_sql"
