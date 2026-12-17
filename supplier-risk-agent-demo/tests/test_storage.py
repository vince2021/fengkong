"""S3 SDK protocol tests; no credentials, network, or customer acceptance."""
from __future__ import annotations

from io import BytesIO

import pytest
from botocore.response import StreamingBody
from botocore.exceptions import EndpointConnectionError, ReadTimeoutError
from botocore.stub import Stubber

from backend.storage import LocalObjectStorage, ObjectStorageUnavailableError, S3ObjectStorage


@pytest.fixture
def s3(monkeypatch):
    for name, value in {
        "S3_BUCKET": "synthetic-private-bucket", "S3_REGION": "us-east-1",
        "S3_ENDPOINT_URL": "https://storage.invalid",
        "S3_ACCESS_KEY_ID": "synthetic-key", "S3_SECRET_ACCESS_KEY": "synthetic-secret",
    }.items():
        monkeypatch.setenv(name, value)
    storage = S3ObjectStorage()
    with Stubber(storage.client) as stubber:
        yield storage, stubber
        stubber.assert_no_pending_responses()
    storage.client.close()


def test_s3_missing_object_uses_same_contract_as_local_storage(s3):
    storage, stubber = s3
    stubber.add_client_error("get_object", service_error_code="NoSuchKey", service_message="private-path-and-request",
        http_status_code=404, expected_params={"Bucket": storage.bucket, "Key": "tenant/document.pdf"})
    with pytest.raises(FileNotFoundError):
        storage.get("tenant/document.pdf")


def test_s3_read_closes_response_stream_after_success(s3):
    storage, stubber = s3
    raw = BytesIO(b"synthetic-object")
    stubber.add_response("get_object", {"Body": StreamingBody(raw, len(raw.getvalue()))},
        {"Bucket": storage.bucket, "Key": "tenant/document.pdf"})
    assert storage.get("tenant/document.pdf") == b"synthetic-object"
    assert raw.closed


@pytest.mark.parametrize("operation", ["get", "put", "delete"])
@pytest.mark.parametrize("code,status", [
    ("AccessDenied", 403), ("NoSuchBucket", 404), ("InternalError", 500),
    ("SlowDown", 503), ("NoSuchKey", 403), ("NotFound", 404), ("404", 404),
])
def test_s3_denial_bucket_configuration_and_outages_are_never_missing_objects(s3, operation, code, status):
    storage, stubber = s3
    params = {"Bucket": storage.bucket, "Key": "private-tenant/document.pdf"}
    if operation == "put": params.update(Body=b"content", ContentType="application/pdf")
    stubber.add_client_error(operation + "_object", service_error_code=code, service_message="private-sdk-response",
        http_status_code=status, expected_params=params)
    with pytest.raises(ObjectStorageUnavailableError) as failure:
        if operation == "put": storage.put(params["Key"], b"content", "application/pdf")
        else: getattr(storage, operation)(params["Key"])
    for private in ("private-sdk-response", "private-tenant", storage.bucket, "storage.invalid"):
        assert private not in str(failure.value)


@pytest.mark.parametrize("operation", ["get", "put", "delete"])
def test_s3_transport_failure_has_fixed_unavailable_error(s3, monkeypatch, operation):
    storage, _ = s3
    def disconnected(**kwargs):
        raise EndpointConnectionError(endpoint_url="https://private-storage-and-credential.example")
    monkeypatch.setattr(storage.client, operation + "_object", disconnected)
    with pytest.raises(ObjectStorageUnavailableError) as failure:
        if operation == "put": storage.put("private-key", b"content", "application/pdf")
        else: getattr(storage, operation)("private-key")
    assert "private" not in str(failure.value)


@pytest.mark.parametrize("failure", ["incomplete", "timeout", "os-error"])
def test_s3_read_closes_stream_when_body_is_incomplete_or_raises(s3, failure):
    storage, stubber = s3
    class BrokenStream(BytesIO):
        def read(self, *args):
            if failure == "timeout":
                raise ReadTimeoutError(endpoint_url="https://private-storage.example")
            if failure == "os-error":
                raise OSError("private-network-response")
            return super().read(*args)
    raw = BrokenStream(b"short")
    stubber.add_response("get_object", {"Body": StreamingBody(raw, 100)},
        {"Bucket": storage.bucket, "Key": "document.pdf"})
    with pytest.raises(ObjectStorageUnavailableError): storage.get("document.pdf")
    assert raw.closed


def test_s3_put_and_idempotent_delete_preserve_sdk_parameters(s3):
    storage, stubber = s3
    stubber.add_response("put_object", {}, {"Bucket": storage.bucket, "Key": "new.pdf", "Body": b"content", "ContentType": "application/pdf"})
    stubber.add_response("delete_object", {}, {"Bucket": storage.bucket, "Key": "new.pdf"})
    stubber.add_response("delete_object", {}, {"Bucket": storage.bucket, "Key": "new.pdf"})
    assert storage.put("new.pdf", b"content", "application/pdf") is None
    assert storage.delete("new.pdf") is None
    assert storage.delete("new.pdf") is None


@pytest.mark.parametrize("version", [None, "null", "specific-version/+="])
def test_upload_returns_only_actual_version_binding(s3, version):
    storage, stubber = s3
    stubber.add_response("put_object", {} if version is None else {"VersionId": version},
        {"Bucket": storage.bucket, "Key": "pinned.pdf", "Body": b"content", "ContentType": "application/pdf"})
    assert storage.put("pinned.pdf", b"content", "application/pdf") == (None if version in (None, "null") else version)


def test_versioned_download_and_cleanup_always_select_the_original_version(s3):
    storage, stubber = s3
    raw = BytesIO(b"original")
    params = {"Bucket": storage.bucket, "Key": "pinned.pdf", "VersionId": "original-version"}
    stubber.add_response("get_object", {"VersionId": "original-version", "Body": StreamingBody(raw, 8)}, params)
    stubber.add_response("delete_object", {"VersionId": "original-version"}, params)
    assert storage.get("pinned.pdf", version_id="original-version") == b"original"
    assert raw.closed
    storage.delete("pinned.pdf", version_id="original-version")


@pytest.mark.parametrize("returned", [None, "different-version"])
def test_wrong_or_missing_version_response_is_unavailable_even_for_same_bytes(s3, returned):
    storage, stubber = s3
    raw = BytesIO(b"same-content")
    response = {"Body": StreamingBody(raw, 12)}
    if returned is not None: response["VersionId"] = returned
    stubber.add_response("get_object", response, {"Bucket": storage.bucket, "Key": "pinned.pdf", "VersionId": "expected-version"})
    with pytest.raises(ObjectStorageUnavailableError): storage.get("pinned.pdf", version_id="expected-version")
    assert raw.closed


def test_missing_specific_version_is_not_retried_as_latest(s3):
    storage, stubber = s3
    stubber.add_client_error("get_object", service_error_code="NoSuchVersion", http_status_code=404,
        expected_params={"Bucket": storage.bucket, "Key": "pinned.pdf", "VersionId": "gone"})
    with pytest.raises(FileNotFoundError): storage.get("pinned.pdf", version_id="gone")


@pytest.mark.parametrize("version", ["", "null", "bad\nversion", "a" * 1025])
def test_invalid_pinned_version_never_sends_get_or_delete(s3, version):
    storage, _ = s3
    for method in (storage.get, storage.delete):
        with pytest.raises(ObjectStorageUnavailableError): method("pinned.pdf", version_id=version)


def test_local_backend_cannot_silently_serve_or_delete_a_version_binding(tmp_path):
    storage = LocalObjectStorage(tmp_path)
    storage.put("object.pdf", b"local-copy", "application/pdf")
    with pytest.raises(ObjectStorageUnavailableError): storage.get("object.pdf", version_id="s3-version")
    with pytest.raises(ObjectStorageUnavailableError): storage.delete("object.pdf", version_id="s3-version")
    assert storage.get("object.pdf") == b"local-copy"
