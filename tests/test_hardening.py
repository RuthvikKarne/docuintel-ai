import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.rate_limit import reset_rate_limits
from app.storage import LocalStorage


def test_email_verification_cookie_session_and_audit(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "require_email_verification", True)
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.test")
    monkeypatch.setattr(settings, "smtp_from", "noreply@example.test")
    sent = []
    monkeypatch.setattr("app.main.send_verification_email", lambda _settings, address, token: sent.append((address, token)))
    reset_rate_limits()

    with TestClient(app) as client:
        email = f"verify-{uuid.uuid4().hex}@example.test"
        registered = client.post("/api/v1/auth/register", json={
            "organization_name": "Verification workspace", "email": email,
            "password": "correct horse battery staple",
        })
        assert registered.status_code == 201
        assert registered.json()["verification_required"] is True
        assert registered.headers.get("set-cookie") is None
        assert sent and sent[0][0] == email
        assert client.post("/api/v1/auth/login", json={"email": email, "password": "correct horse battery staple"}).status_code == 403

        verified = client.post("/api/v1/auth/verify-email", json={"token": sent[0][1]})
        assert verified.status_code == 200, verified.text
        assert "httponly" in verified.headers["set-cookie"].lower()
        assert client.get("/api/v1/auth/me").json()["email"] == email
        events = client.get("/api/v1/audit").json()
        actions = {event["action"] for event in events}
        assert {"organization.registered", "auth.email_verified"} <= actions

        blocked = client.post("/api/v1/auth/logout", headers={"Origin": "https://attacker.example"})
        assert blocked.status_code == 403
        assert client.post("/api/v1/auth/logout").status_code == 204
        assert client.get("/api/v1/auth/me").status_code == 401
        assert client.get("/ready").json()["status"] == "ready"
        assert "docuintel_http_requests_total" in client.get("/metrics").text


def test_authentication_rate_limit_has_retry_after(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "rate_limit_auth_requests", 2)
    monkeypatch.setattr(settings, "rate_limit_auth_window_seconds", 60)
    reset_rate_limits()
    with TestClient(app) as client:
        for _ in range(2):
            assert client.post("/api/v1/auth/login", json={"email": "missing@example.test", "password": "wrong"}).status_code == 401
        limited = client.post("/api/v1/auth/login", json={"email": "missing@example.test", "password": "wrong"})
        assert limited.status_code == 429
        assert int(limited.headers["retry-after"]) > 0
    reset_rate_limits()


def test_local_storage_keeps_organization_scoped_keys(tmp_path):
    storage = LocalStorage(tmp_path / "uploads")
    location = storage.save("org-1", "doc-1", ".pdf", b"%PDF-test")
    assert "org-1" in location
    assert storage.read(location) == b"%PDF-test"
    with storage.materialize(location) as path:
        assert path.read_bytes() == b"%PDF-test"
    storage.delete(location)
    assert not Path(location).exists()
