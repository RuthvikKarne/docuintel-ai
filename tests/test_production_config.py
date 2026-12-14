import pytest

from app.config import Settings


def test_production_requires_strong_credentials_secure_origin_and_protections(monkeypatch, tmp_path):
    values = {
        "DOCUINTEL_ENVIRONMENT": "production",
        "DOCUINTEL_AUTH_SECRET": "short",
        "DOCUINTEL_DATABASE_URL": "postgresql+psycopg://docuintel:short@db/docuintel",
        "DOCUINTEL_DATA_DIR": str(tmp_path),
        "DOCUINTEL_COOKIE_SECURE": "false",
        "DOCUINTEL_PUBLIC_BASE_URL": "http://example.test",
        "DOCUINTEL_REQUIRE_EMAIL_VERIFICATION": "false",
        "DOCUINTEL_RATE_LIMIT_REDIS_URL": "",
        "DOCUINTEL_CLAMAV_HOST": "",
        "DOCUINTEL_REQUIRE_MALWARE_SCAN": "false",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    settings = Settings()
    with pytest.raises(RuntimeError) as exc:
        settings.validate_production()
    message = str(exc.value)
    assert "DOCUINTEL_AUTH_SECRET" in message
    assert "HTTPS" in message
    assert "DOCUINTEL_RATE_LIMIT_REDIS_URL" in message
    assert "ClamAV" in message


def test_production_accepts_explicitly_configured_protections(monkeypatch, tmp_path):
    values = {
        "DOCUINTEL_ENVIRONMENT": "production",
        "DOCUINTEL_AUTH_SECRET": "a" * 64,
        "DOCUINTEL_DATABASE_URL": f"postgresql+psycopg://docuintel:{'b' * 64}@db/docuintel",
        "DOCUINTEL_DATA_DIR": str(tmp_path),
        "DOCUINTEL_COOKIE_SECURE": "true",
        "DOCUINTEL_PUBLIC_BASE_URL": "https://docs.example.test",
        "DOCUINTEL_REQUIRE_EMAIL_VERIFICATION": "true",
        "DOCUINTEL_SMTP_HOST": "smtp.example.test",
        "DOCUINTEL_SMTP_FROM": "noreply@example.test",
        "DOCUINTEL_SMTP_USER": "user",
        "DOCUINTEL_SMTP_PASSWORD": "secret",
        "DOCUINTEL_RATE_LIMIT_REDIS_URL": "redis://redis:6379/0",
        "DOCUINTEL_CLAMAV_HOST": "clamav",
        "DOCUINTEL_REQUIRE_MALWARE_SCAN": "true",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    Settings().validate_production()
