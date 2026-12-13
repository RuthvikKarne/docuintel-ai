import uuid

import fitz
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import ProcessingJob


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
