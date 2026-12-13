import uuid
from fastapi.testclient import TestClient
import fitz

from app.main import app


def pdf_bytes():
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "INVOICE\nSupplier: Acme\nInvoice No: AC-101\nInvoice Date: 2026-01-02\nCurrency: USD\nSubtotal: 10.00\nTax: 1.00\nTotal: 11.00")
    data = doc.tobytes()
    doc.close()
    return data


def test_upload_duplicate_tenant_isolation_and_review(monkeypatch):
    org = f"test-{uuid.uuid4()}"
    other = f"test-{uuid.uuid4()}"
    with TestClient(app) as client:
        payload = pdf_bytes()
        response = client.post("/api/v1/documents", headers={"X-Organization-ID": org}, files={"files": ("invoice.pdf", payload, "application/pdf")})
        assert response.status_code == 202
        doc_id = response.json()[0]["id"]
        duplicate = client.post("/api/v1/documents", headers={"X-Organization-ID": org}, files={"files": ("same.pdf", payload, "application/pdf")})
        assert duplicate.json()[0]["id"] == doc_id
        assert client.get("/api/v1/documents", headers={"X-Organization-ID": other}).json() == []
        assert client.get(f"/api/v1/documents/{doc_id}", headers={"X-Organization-ID": other}).status_code == 404
        assert client.get("/health").json()["status"] == "ok"
        review = client.post(f"/api/v1/documents/{doc_id}/review", headers={"X-Organization-ID": org}, json={"action": "approve"})
        assert review.status_code == 200
        assert review.json()["status"] == "approved"


def test_upload_rejects_bad_type_and_oversized(monkeypatch):
    with TestClient(app) as client:
        bad = client.post("/api/v1/documents", files={"files": ("bad.pdf", b"not a pdf", "application/pdf")})
        assert bad.status_code == 415
        from app.config import get_settings
        old = get_settings().max_upload_bytes
        get_settings().max_upload_bytes = 8
        try:
            big = client.post("/api/v1/documents", files={"files": ("large.pdf", b"%PDF-1.4 contents", "application/pdf")})
            assert big.status_code == 413
        finally:
            get_settings().max_upload_bytes = old
