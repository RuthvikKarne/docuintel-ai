"""Private document storage with local and S3-compatible implementations."""
from contextlib import contextmanager
from pathlib import Path
import tempfile
from urllib.parse import urlparse

from app.config import get_settings


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def save(self, organization_id: str, document_id: str, suffix: str, payload: bytes) -> str:
        path = self.root / organization_id / f"{document_id}{suffix}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        return str(path)

    def read(self, key: str) -> bytes:
        return Path(key).read_bytes()

    def delete(self, key: str) -> None:
        Path(key).unlink(missing_ok=True)

    def check(self) -> None:
        if not self.root.is_dir():
            raise RuntimeError("Local upload directory is unavailable.")

    @contextmanager
    def materialize(self, key: str):
        yield Path(key)


class S3Storage:
    def __init__(self, bucket: str, region: str | None = None, endpoint_url: str | None = None,
                 prefix: str = "docuintel", server_side_encryption: str = "AES256",
                 kms_key_id: str | None = None):
        import boto3
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.server_side_encryption = server_side_encryption
        self.kms_key_id = kms_key_id
        self.client = boto3.client("s3", region_name=region, endpoint_url=endpoint_url)

    def _key(self, location: str) -> str:
        parsed = urlparse(location)
        return parsed.path.lstrip("/")

    def save(self, organization_id: str, document_id: str, suffix: str, payload: bytes) -> str:
        key = f"{self.prefix}/{organization_id}/{document_id}{suffix}".strip("/")
        encryption = {"ServerSideEncryption": self.server_side_encryption}
        if self.server_side_encryption == "aws:kms" and self.kms_key_id:
            encryption["SSEKMSKeyId"] = self.kms_key_id
        self.client.put_object(Bucket=self.bucket, Key=key, Body=payload, **encryption)
        return f"s3://{self.bucket}/{key}"

    def read(self, location: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=self._key(location))["Body"].read()

    def delete(self, location: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=self._key(location))

    def check(self) -> None:
        self.client.head_bucket(Bucket=self.bucket)

    @contextmanager
    def materialize(self, location: str):
        suffix = Path(self._key(location)).suffix
        handle = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
        path = Path(handle.name)
        try:
            handle.write(self.read(location))
            handle.flush()
            handle.close()
            yield path
        finally:
            if not handle.closed:
                handle.close()
            path.unlink(missing_ok=True)


def get_storage():
    settings = get_settings()
    if settings.storage_backend == "local":
        return LocalStorage(settings.upload_dir)
    if settings.storage_backend == "s3":
        if not settings.s3_bucket:
            raise RuntimeError("DOCUINTEL_S3_BUCKET is required when DOCUINTEL_STORAGE_BACKEND=s3.")
        return S3Storage(settings.s3_bucket, settings.s3_region, settings.s3_endpoint_url,
                         settings.s3_prefix, settings.s3_server_side_encryption,
                         settings.s3_kms_key_id)
    raise RuntimeError(f"Unsupported DOCUINTEL_STORAGE_BACKEND: {settings.storage_backend}")
