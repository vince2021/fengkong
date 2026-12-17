from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol

from botocore.exceptions import BotoCoreError, ClientError


class ObjectStorageUnavailableError(RuntimeError):
    """The operation did not succeed; do not expose SDK or endpoint details."""

    def __init__(self) -> None:
        super().__init__("对象存储暂不可用，请联系管理员核查连接、权限和存储配置")


class ObjectStorage(Protocol):
    def put(self, key: str, content: bytes, content_type: str) -> str | None: ...
    def get(self, key: str, *, version_id: str | None = None) -> bytes: ...
    def delete(self, key: str, *, version_id: str | None = None) -> None: ...


def _version_id(value: object) -> str | None:
    if value is None or value == "null":
        return None
    if not isinstance(value, str) or not 1 <= len(value) <= 1024 or any(not 33 <= ord(c) <= 126 for c in value):
        raise ObjectStorageUnavailableError()
    return value


def _version_parameters(version_id: str | None) -> dict:
    if version_id is None:
        return {}
    if _version_id(version_id) != version_id:
        raise ObjectStorageUnavailableError()
    return {"VersionId": version_id}


def read_document_object(storage: ObjectStorage, document: dict) -> bytes:
    """All ordinary-document consumers must honor a stored version binding."""
    return read_stored_object(storage, document["object_key"], document.get("object_version_id"))


def read_stored_object(storage: ObjectStorage, key: str, version_id: str | None = None) -> bytes:
    return storage.get(key, version_id=version_id) if version_id is not None else storage.get(key)


def delete_stored_object(storage: ObjectStorage, key: str, version_id: str | None) -> None:
    """Compensate only the exact version returned by this upload."""
    if version_id is None:
        storage.delete(key)
    else:
        storage.delete(key, version_id=version_id)


class LocalObjectStorage:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, key: str, content: bytes, content_type: str) -> None:
        path = self._resolve(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def get(self, key: str, *, version_id: str | None = None) -> bytes:
        if version_id is not None:
            raise ObjectStorageUnavailableError()
        path = self._resolve(key)
        if not path.exists():
            raise FileNotFoundError(key)
        return path.read_bytes()

    def delete(self, key: str, *, version_id: str | None = None) -> None:
        if version_id is not None:
            raise ObjectStorageUnavailableError()
        path = self._resolve(key)
        if path.exists():
            path.unlink()

    def _resolve(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise ValueError("非法对象路径")
        return path


class S3ObjectStorage:
    def __init__(self) -> None:
        import boto3

        self.bucket = os.environ["S3_BUCKET"]
        self.client = boto3.client(
            "s3",
            endpoint_url=os.getenv("S3_ENDPOINT_URL"),
            region_name=os.getenv("S3_REGION", "us-east-1"),
            aws_access_key_id=os.getenv("S3_ACCESS_KEY_ID"),
            aws_secret_access_key=os.getenv("S3_SECRET_ACCESS_KEY"),
        )

    def put(self, key: str, content: bytes, content_type: str) -> str | None:
        try:
            response = self.client.put_object(Bucket=self.bucket, Key=key, Body=content, ContentType=content_type)
            return _version_id(response.get("VersionId"))
        except (BotoCoreError, ClientError, OSError) as exc:
            raise ObjectStorageUnavailableError() from exc

    def get(self, key: str, *, version_id: str | None = None) -> bytes:
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key, **_version_parameters(version_id))
            body = response["Body"]
            try:
                if version_id is not None and response.get("VersionId") != version_id:
                    raise ObjectStorageUnavailableError()
                return body.read()
            finally:
                body.close()
        except ClientError as exc:
            # AccessDenied, NoSuchBucket and outages are not missing documents.
            # Generic 404/NotFound can come from a wrong endpoint or proxy.
            # Require the S3 object-specific code and its HTTP status.
            if (exc.response.get("Error", {}).get("Code") in ({"NoSuchKey", "NoSuchVersion"} if version_id is not None else {"NoSuchKey"})
                    and exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 404):
                raise FileNotFoundError("对象不存在") from exc
            raise ObjectStorageUnavailableError() from exc
        except (BotoCoreError, OSError) as exc:
            raise ObjectStorageUnavailableError() from exc

    def delete(self, key: str, *, version_id: str | None = None) -> None:
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key, **_version_parameters(version_id))
        except (BotoCoreError, ClientError, OSError) as exc:
            raise ObjectStorageUnavailableError() from exc


def build_object_storage() -> ObjectStorage:
    backend = os.getenv("STORAGE_BACKEND", "local").lower()
    if backend == "s3":
        return S3ObjectStorage()
    root = os.getenv("LOCAL_STORAGE_PATH", str(Path(__file__).resolve().parents[1] / "data" / "uploads"))
    return LocalObjectStorage(root)
