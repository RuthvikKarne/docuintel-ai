"""Copy existing local uploads into configured S3 storage and update database keys.

Run with DOCUINTEL_STORAGE_BACKEND=s3 and the bucket credentials configured. The
source files are deliberately retained until an operator verifies the migration.
"""
from pathlib import Path

from sqlalchemy import select

from app.config import get_settings
from app.db import SessionLocal
from app.models import Document
from app.storage import get_storage


def main() -> None:
    settings = get_settings()
    if settings.storage_backend != "s3":
        raise SystemExit("Set DOCUINTEL_STORAGE_BACKEND=s3 before running this migration.")
    storage = get_storage()
    storage.check()
    migrated = missing = 0
    with SessionLocal() as db:
        for document in db.scalars(select(Document).order_by(Document.created_at)):
            source = Path(document.storage_path)
            if not source.is_file():
                print(f"missing: {document.id} ({document.filename})")
                missing += 1
                continue
            destination = storage.save(document.organization_id, document.id, source.suffix, source.read_bytes())
            storage.read(destination)  # Verify the remote object before updating the row.
            document.storage_path = destination
            db.commit()
            migrated += 1
            print(f"migrated: {document.id} ({document.filename})")
    print(f"Completed: {migrated} migrated, {missing} missing; local originals retained.")


if __name__ == "__main__":
    main()
