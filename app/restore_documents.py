"""Restore document bytes from a DocuIntel files tarball after restoring its database."""
import argparse
import hashlib
import json
from pathlib import Path
import tarfile

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Document
from app.storage import get_storage


def restore(archive_path: Path) -> tuple[int, int]:
    storage = get_storage()
    storage.check()
    restored = skipped = 0
    with tarfile.open(archive_path, "r:gz") as archive, SessionLocal() as db:
        manifest_member = archive.getmember("manifest.json")
        manifest_file = archive.extractfile(manifest_member)
        if not manifest_file:
            raise RuntimeError("Backup manifest is missing.")
        manifest = json.loads(manifest_file.read())
        for entry in manifest.get("documents", []):
            member = archive.getmember(entry["archive_path"])
            source = archive.extractfile(member)
            if not source:
                raise RuntimeError(f"Backup data is missing for document {entry['document_id']}.")
            payload = source.read()
            if hashlib.sha256(payload).hexdigest() != entry["sha256"]:
                raise RuntimeError(f"Checksum verification failed for document {entry['document_id']}.")
            document = db.scalar(select(Document).where(
                Document.id == entry["document_id"],
                Document.organization_id == entry["organization_id"],
            ))
            if not document:
                # The file snapshot can include uploads committed just after its DB snapshot.
                skipped += 1
                continue
            if hashlib.sha256(payload).hexdigest() != document.checksum:
                raise RuntimeError(f"File checksum does not match database document {document.id}.")
            suffix = Path(document.filename).suffix.lower()
            if suffix not in {".pdf", ".jpg", ".jpeg", ".png"}:
                raise RuntimeError(f"Unsupported file suffix for document {document.id}.")
            location = storage.save(document.organization_id, document.id, suffix, payload)
            if hashlib.sha256(storage.read(location)).hexdigest() != entry["sha256"]:
                raise RuntimeError(f"Restored file verification failed for document {document.id}.")
            document.storage_path = location
            db.commit()
            restored += 1
    return restored, skipped


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path, help="Path to docuintel-files-*.tar.gz")
    args = parser.parse_args()
    restored, skipped = restore(args.archive)
    print(f"Restored {restored} documents; skipped {skipped} files without matching database rows.")
