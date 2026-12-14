from functools import lru_cache
from pathlib import Path
import os
import secrets
from dotenv import load_dotenv

load_dotenv()


class Settings:
    def __init__(self) -> None:
        self.data_dir = Path(os.getenv("DOCUINTEL_DATA_DIR", "./data")).resolve()
        self.upload_dir = self.data_dir / "uploads"
        self.database_url = os.getenv("DOCUINTEL_DATABASE_URL", f"sqlite:///{self.data_dir / 'docuintel.db'}")
        self.max_upload_bytes = int(os.getenv("DOCUINTEL_MAX_UPLOAD_MB", "20")) * 1024 * 1024
        self.ocr_enabled = os.getenv("DOCUINTEL_OCR_ENABLED", "true").lower() in {"1", "true", "yes"}
        self._auth_secret = os.getenv("DOCUINTEL_AUTH_SECRET")
        self.cookie_secure = os.getenv("DOCUINTEL_COOKIE_SECURE", "false").lower() in {"1", "true", "yes"}
        self.require_email_verification = os.getenv("DOCUINTEL_REQUIRE_EMAIL_VERIFICATION", "false").lower() in {"1", "true", "yes"}
        self.smtp_host = os.getenv("DOCUINTEL_SMTP_HOST")
        self.smtp_port = int(os.getenv("DOCUINTEL_SMTP_PORT", "587"))
        self.smtp_user = os.getenv("DOCUINTEL_SMTP_USER")
        self.smtp_password = os.getenv("DOCUINTEL_SMTP_PASSWORD")
        self.smtp_from = os.getenv("DOCUINTEL_SMTP_FROM", self.smtp_user or "")
        self.smtp_starttls = os.getenv("DOCUINTEL_SMTP_STARTTLS", "true").lower() in {"1", "true", "yes"}
        self.smtp_use_ssl = os.getenv("DOCUINTEL_SMTP_USE_SSL", "false").lower() in {"1", "true", "yes"}
        self.public_base_url = os.getenv("DOCUINTEL_PUBLIC_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
        self.storage_backend = os.getenv("DOCUINTEL_STORAGE_BACKEND", "local").lower()
        self.s3_bucket = os.getenv("DOCUINTEL_S3_BUCKET")
        self.s3_region = os.getenv("DOCUINTEL_S3_REGION")
        self.s3_endpoint_url = os.getenv("DOCUINTEL_S3_ENDPOINT_URL")
        self.s3_prefix = os.getenv("DOCUINTEL_S3_PREFIX", "docuintel")
        self.s3_server_side_encryption = os.getenv("DOCUINTEL_S3_SERVER_SIDE_ENCRYPTION", "AES256")
        self.s3_kms_key_id = os.getenv("DOCUINTEL_S3_KMS_KEY_ID")
        schema_default = "true" if self.database_url.startswith("sqlite") else "false"
        self.auto_create_schema = os.getenv("DOCUINTEL_AUTO_CREATE_SCHEMA", schema_default).lower() in {"1", "true", "yes"}
        self.rate_limit_auth_requests = int(os.getenv("DOCUINTEL_RATE_LIMIT_AUTH_REQUESTS", "10"))
        self.rate_limit_auth_window_seconds = int(os.getenv("DOCUINTEL_RATE_LIMIT_AUTH_WINDOW_SECONDS", "60"))
        self.log_level = os.getenv("DOCUINTEL_LOG_LEVEL", "INFO").upper()
        self.sentry_dsn = os.getenv("DOCUINTEL_SENTRY_DSN")
        self.sentry_environment = os.getenv("DOCUINTEL_SENTRY_ENVIRONMENT", "development")
        self.backup_dir = Path(os.getenv("DOCUINTEL_BACKUP_DIR", "./backups")).resolve()
        self.backup_retention_days = int(os.getenv("DOCUINTEL_BACKUP_RETENTION_DAYS", "14"))
        self.backup_s3_bucket = os.getenv("DOCUINTEL_BACKUP_S3_BUCKET")
        self.backup_s3_prefix = os.getenv("DOCUINTEL_BACKUP_S3_PREFIX", "docuintel-backups")

    @property
    def auth_secret(self) -> bytes:
        if self._auth_secret:
            return self._auth_secret.encode("utf-8")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        secret_file = self.data_dir / ".auth_secret"
        try:
            with secret_file.open("xb") as handle:
                handle.write(secrets.token_bytes(48))
        except FileExistsError:
            pass
        return secret_file.read_bytes()


@lru_cache
def get_settings() -> Settings:
    return Settings()
