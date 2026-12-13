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
