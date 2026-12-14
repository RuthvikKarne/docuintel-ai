"""Create a timestamped local backup of the configured metadata database."""
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile

from sqlalchemy.engine import make_url

from app.config import get_settings
from app.db import SessionLocal
from app.models import Document
from app.storage import get_storage


def backup_database() -> Path:
    settings = get_settings()
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    url = make_url(settings.database_url)
    if url.drivername.startswith("sqlite"):
        if not url.database or url.database == ":memory:":
            raise RuntimeError("In-memory SQLite databases cannot be backed up by this command.")
        source_path = Path(url.database)
        if not source_path.is_absolute():
            source_path = Path.cwd() / source_path
        if not source_path.is_file():
            raise FileNotFoundError(f"SQLite database not found: {source_path}")
        target = settings.backup_dir / f"docuintel-{timestamp}.sqlite3"
        temporary = target.with_suffix(target.suffix + ".tmp")
        with sqlite3.connect(source_path) as source, sqlite3.connect(temporary) as destination:
            source.backup(destination)
        temporary.replace(target)
    elif url.drivername.startswith("postgresql"):
        target = settings.backup_dir / f"docuintel-{timestamp}.dump"
        temporary = target.with_suffix(target.suffix + ".tmp")
        env = os.environ.copy()
        args = ["pg_dump", "--format=custom", "--no-owner", "--no-acl", "--file", str(temporary)]
        for option, value in (("--host", url.host), ("--port", str(url.port) if url.port else None),
                              ("--username", url.username), ("--dbname", url.database)):
            if value:
                args.extend([option, value])
        if url.password:
            env["PGPASSWORD"] = url.password
        subprocess.run(args, env=env, check=True, capture_output=True, text=True)
        temporary.replace(target)
    else:
        raise RuntimeError(f"Unsupported database dialect for backup: {url.drivername}")
    if os.name != "nt":
        target.chmod(0o600)
    _upload_offsite(target, settings)
    _prune(settings.backup_dir, settings.backup_retention_days, target)
    return target


def backup_documents() -> Path:
    settings = get_settings()
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = settings.backup_dir / f"docuintel-files-{timestamp}.tar.gz"
    temporary = target.with_suffix(target.suffix + ".tmp")
    manifest = []
    with tarfile.open(temporary, "w:gz") as archive, SessionLocal() as db:
        storage = get_storage()
        storage.check()
        for document in db.query(Document).order_by(Document.created_at, Document.id):
            payload = storage.read(document.storage_path)
            suffix = Path(document.filename).suffix.lower()
            name = f"documents/{document.organization_id}/{document.id}{suffix}"
            info = tarfile.TarInfo(name=name)
            info.size = len(payload)
            info.mode = 0o600
            info.mtime = int(datetime.now(timezone.utc).timestamp())
            archive.addfile(info, io.BytesIO(payload))
            manifest.append({"document_id": document.id, "organization_id": document.organization_id,
                             "filename": document.filename, "archive_path": name,
                             "sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)})
        encoded = json.dumps({"created_at": datetime.now(timezone.utc).isoformat(), "documents": manifest}, indent=2).encode()
        info = tarfile.TarInfo("manifest.json")
        info.size, info.mode = len(encoded), 0o600
        archive.addfile(info, io.BytesIO(encoded))
    temporary.replace(target)
    if os.name != "nt":
        target.chmod(0o600)
    _upload_offsite(target, settings)
    _prune(settings.backup_dir, settings.backup_retention_days, target)
    return target


def _upload_offsite(path: Path, settings) -> None:
    if not settings.backup_s3_bucket:
        return
    import boto3
    client = boto3.client("s3", region_name=settings.s3_region, endpoint_url=settings.s3_endpoint_url)
    key = f"{settings.backup_s3_prefix.strip('/')}/{path.name}"
    extra_args = {"ServerSideEncryption": settings.s3_server_side_encryption}
    if settings.s3_server_side_encryption == "aws:kms" and settings.s3_kms_key_id:
        extra_args["SSEKMSKeyId"] = settings.s3_kms_key_id
    client.upload_file(str(path), settings.backup_s3_bucket, key, ExtraArgs=extra_args)
    print(f"Off-site backup uploaded to s3://{settings.backup_s3_bucket}/{key}")


def _prune(directory: Path, retention_days: int, keep: Path) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(retention_days, 1))
    for old in directory.glob("docuintel-*"):
        if old != keep and old.is_file() and datetime.fromtimestamp(old.stat().st_mtime, timezone.utc) < cutoff:
            old.unlink()


if __name__ == "__main__":
    try:
        database_path = backup_database()
        files_path = backup_documents()
        print(f"Database backup created: {database_path}")
        print(f"Document backup created: {files_path}")
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(2) from exc
    except (RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Backup failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
