from functools import lru_cache
from pathlib import Path
import os


class Settings:
    def __init__(self) -> None:
        self.data_dir = Path(os.getenv("DOCUINTEL_DATA_DIR", "./data")).resolve()
        self.upload_dir = self.data_dir / "uploads"
        self.database_url = os.getenv("DOCUINTEL_DATABASE_URL", f"sqlite:///{self.data_dir / 'docuintel.db'}")
        self.max_upload_bytes = int(os.getenv("DOCUINTEL_MAX_UPLOAD_MB", "20")) * 1024 * 1024
        self.ocr_enabled = os.getenv("DOCUINTEL_OCR_ENABLED", "true").lower() in {"1", "true", "yes"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
