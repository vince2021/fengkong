"""Default offline guards plus explicitly enabled real local service tests."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path

import pytest
import httpx

from scripts import s3_service_rehearsal as rehearsal
from scripts.validate_customer_evidence import validate_customer_payload
from scripts.verify_release_artifact_safety import verify_artifacts


@pytest.fixture
def audit_response():
    from backend.repository import audit_event_hash
    principal = {"subject": "operator-a", "tenant_id": "tenant-a", "client_id": "console-a"}
    document = {"id": "document-a", "counterparty_id": "company-a", "case_id": None,
                "row_version": 3, "sha256": "a" * 64, "size_bytes": 123}
    root = {"id": "event-root", "tenant_id": "tenant-a", "scope_type": "tenant", "aggregate_type": "document",
            "aggregate_id": "document-a", "event_type": "document_uploaded", "actor": "uploader", "payload": {}, "previous_hash": ""}
    root["event_hash"] = audit_event_hash(event_id=root["id"], **{key: value for key, value in root.items() if key != "id"})
    event = {**root, "id": "event-download", "event_type": "document_download_prepared", "actor": principal["subject"],
             "payload": {**principal, "document_id": document["id"], "counterparty_id": document["counterparty_id"],
                         "case_id": None, "document_row_version": 3, "sha256": document["sha256"], "size_bytes": 123},
             "previous_hash": root["event_hash"]}
    event["payload"]["object_version_id"] = None
    event["event_hash"] = audit_event_hash(event_id=event["id"], **{
        key: value for key, value in event.items() if key not in ("id", "event_hash")})
    response = httpx.Response(200, headers={"x-download-audit-id": event["id"], "x-download-audit-hash": event["event_hash"]})
    return [root], [deepcopy(root), event], response, document, principal


def test_download_audit_verifies_actual_identity_metadata_response_and_chain(audit_response):
    rehearsal._verify_download_audit(*audit_response)


@pytest.mark.parametrize("mutation", ["response-id", "response-hash", "subject", "version", "tenant", "extra-payload", "old-prefix", "broken-parent", "event-hash", "missing-append"])
def test_download_audit_refuses_incorrect_or_unpersisted_evidence(audit_response, mutation):
    before, after, response, document, principal = audit_response
    if mutation == "response-id": response.headers["x-download-audit-id"] = "absent"
    elif mutation == "response-hash": response.headers["x-download-audit-hash"] = "0" * 64
    elif mutation == "subject": after[-1]["actor"] = "other-subject"
    elif mutation == "version": after[-1]["payload"]["document_row_version"] = 4
    elif mutation == "tenant": after[-1]["tenant_id"] = "other-tenant"
    elif mutation == "extra-payload": after[-1]["payload"]["object_key"] = "private-object"
    elif mutation == "old-prefix": after[0]["actor"] = "rewritten-uploader"
    elif mutation == "broken-parent": after[-1]["previous_hash"] = "0" * 64
    elif mutation == "event-hash": after[-1]["payload"]["sha256"] = "0" * 64
    elif mutation == "missing-append": after.pop()
    with pytest.raises(ValueError): rehearsal._verify_download_audit(before, after, response, document, principal)


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    binary = tmp_path / "unexecuted-binary"
    binary.write_bytes(b"never execute this offline fixture")
    binary.chmod(0o700)
    def no_execution(*args, **kwargs): pytest.fail("offline configuration check started a subprocess")
    monkeypatch.setattr(rehearsal.subprocess, "run", no_execution)
    return tmp_path / "new-attempt", binary, hashlib.sha256(binary.read_bytes()).hexdigest()


def test_valid_local_inputs_only_read_binary_and_do_not_create_output(inputs):
    output, binary, fingerprint = inputs
    assert rehearsal.validate_inputs(output, binary, fingerprint, True) == (output, binary)
    assert not output.exists()


def test_storage_sdk_client_ignores_ambient_profile_and_models(tmp_path, monkeypatch):
    monkeypatch.setenv("AWS_PROFILE", "absent-profile")
    monkeypatch.setenv("AWS_DATA_PATH", "/private/untrusted-sdk-models")
    monkeypatch.setenv("AWS_CONFIG_FILE", "/private/untrusted-config")
    client = rehearsal._client("http://127.0.0.1:5123", {"accessKey": "synthetic", "secretKey": "synthetic"}, tmp_path)
    try:
        assert client.meta.endpoint_url == "http://127.0.0.1:5123"
        assert client.meta.config.proxies == {} and client.meta.config.read_timeout == 3
    finally: client.close()


@pytest.mark.parametrize("invalid", ["confirmation", "hash", "uppercase-hash", "existing-output", "relative-output",
                                     "output-symlink", "output-parent-symlink", "relative-binary", "binary-symlink", "non-executable"])
def test_invalid_configuration_never_executes_or_reuses_old_data(inputs, tmp_path, invalid):
    output, binary, fingerprint = inputs
    confirmed = True
    if invalid == "confirmation": confirmed = False
    elif invalid == "hash": fingerprint = "0" * 64
    elif invalid == "uppercase-hash": fingerprint = fingerprint.upper()
    elif invalid == "existing-output":
        output.mkdir()
        (output / "old-data").write_text("preserve")
    elif invalid == "relative-output": output = Path("new-attempt")
    elif invalid == "output-symlink": output.symlink_to(tmp_path / "absent", target_is_directory=True)
    elif invalid == "output-parent-symlink":
        link = tmp_path / "parent-link"
        link.symlink_to(tmp_path, target_is_directory=True)
        output = link / "new-attempt"
    elif invalid == "relative-binary": binary = Path(binary.name)
    elif invalid == "binary-symlink":
        link = tmp_path / "binary-link"
        link.symlink_to(binary)
        binary = link
    elif invalid == "non-executable": binary.chmod(0o600)
    with pytest.raises(ValueError): rehearsal.validate_inputs(output, binary, fingerprint, confirmed)
    assert (tmp_path / "unexecuted-binary").read_bytes() == b"never execute this offline fixture"
    if invalid == "existing-output": assert (output / "old-data").read_text() == "preserve"
    else: assert not (tmp_path / "new-attempt" / "private").exists()


def test_local_service_and_api_do_not_inherit_customer_environment(monkeypatch):
    secrets = {"DATABASE_URL": "customer-private-database", "OIDC_ISSUER": "customer-private-issuer",
        "S3_ENDPOINT_URL": "customer-private-s3", "S3_ACCESS_KEY_ID": "customer-private-key",
        "AWS_ACCESS_KEY_ID": "customer-private-aws", "AWS_PROFILE": "customer-private-profile",
        "AWS_CONFIG_FILE": "customer-private-aws-config", "AWS_SHARED_CREDENTIALS_FILE": "customer-private-aws-credentials",
        "HTTP_PROXY": "customer-private-proxy", "HTTPS_PROXY": "customer-private-proxy",
        "EVIDENCE_ED25519_PRIVATE_KEY": "customer-private-signing-key", "CUSTOMER_WORKSPACE_BASE_URL": "customer-private-api"}
    for key, value in secrets.items(): monkeypatch.setenv(key, value)
    result = rehearsal._environment()
    assert not set(secrets).intersection(result)
    assert "customer-private" not in json.dumps(result)


def test_service_arguments_disable_external_listeners_and_telemetry(tmp_path):
    arguments = rehearsal.service_arguments(tmp_path / "weed", tmp_path, list(range(20001, 20009)))
    assert "server" in arguments and "mini" not in arguments
    assert "-ip=127.0.0.1" in arguments and "-ip.bind=127.0.0.1" in arguments
    for flag in ("-master.telemetry=false", "-s3.autoCreateBucket=false", "-s3.iam=false",
                 "-s3.port.iceberg=0", "-s3.port.lance=0", "-iam=false", "-s3.ip.bind=127.0.0.1",
                 "-mq.agent=false", "-mq.broker=false", "-sftp=false",
                 "-webdav=false", "-debug=false", "-metricsPort=0"):
        assert flag in arguments
    assert "0.0.0.0" not in " ".join(arguments)
    for ports in ([0] * 8, [20000] * 8, list(range(7)), [True, *range(20002, 20009)]):
        with pytest.raises(ValueError): rehearsal.service_arguments(tmp_path / "weed", tmp_path, ports)


def test_summary_and_private_files_are_exclusive_and_not_customer_evidence(tmp_path):
    summary = {"purpose": "s3_service_rehearsal", "evidence_scope": "local-synthetic-rehearsal", "passed": True,
               "release_authorized": False, "checks": dict.fromkeys(rehearsal.CHECKS, "passed")}
    path = tmp_path / "summary.json"
    rehearsal._new_file(path, summary)
    assert path.stat().st_mode & 0o777 == 0o600
    original = path.read_bytes()
    with pytest.raises(FileExistsError): rehearsal._new_file(path, {"overwritten": True})
    assert path.read_bytes() == original
    assert verify_artifacts({"diagnostic": path})["status"] == "passed"
    assert validate_customer_payload("backup", summary)
    assert validate_customer_payload("workspace", summary)


def test_cli_configuration_error_is_sanitized_and_creates_nothing(inputs, capsys):
    output, binary, _ = inputs
    assert rehearsal.main(["--output-dir", str(output), "--service-binary", str(binary),
                           "--expected-service-sha256", "0" * 64, "--confirm-local-service"]) == 2
    summary = json.loads(capsys.readouterr().out)
    assert summary["reason_code"] == "local_s3_configuration_or_output_invalid"
    assert not summary["passed"] and not summary["release_authorized"]
    assert str(output) not in json.dumps(summary) and not output.exists()


@pytest.fixture
def real_service():
    if os.getenv("RUN_S3_SERVICE_TESTS") != "1": pytest.skip("Local S3 service integration is explicitly opt-in")
    binary, fingerprint = os.getenv("LOCAL_S3_SERVICE_BINARY"), os.getenv("LOCAL_S3_SERVICE_BINARY_SHA256")
    assert binary and fingerprint, "Explicit local service binary and independently checked hash are required"
    return Path(binary), fingerprint


def test_real_service_upload_download_corruption_denial_and_shutdown(real_service, tmp_path):
    binary, fingerprint = real_service
    output = tmp_path / "real-service"
    result = rehearsal.rehearse(output, binary, fingerprint, confirmed=True)
    assert result["passed"], result
    assert all(value == "passed" for value in result["checks"].values())
    assert result["evidence_scope"] == "local-synthetic-rehearsal" and not result["release_authorized"]
    assert json.loads((output / "summary.json").read_text()) == result
    assert (output / "private" / "application.db").is_file()
    assert (output / "private" / "identities.json").stat().st_mode & 0o777 == 0o600
    assert validate_customer_payload("backup", result)


def test_real_service_is_stopped_when_readiness_check_raises(real_service, tmp_path, monkeypatch):
    binary, fingerprint = real_service
    processes = []
    original = rehearsal.managed_process
    @contextmanager
    def tracked(*args, **kwargs):
        with original(*args, **kwargs) as process:
            processes.append(process)
            yield process
    def fail(*args): raise ValueError("private-customer-token-or-log")
    monkeypatch.setattr(rehearsal, "managed_process", tracked)
    monkeypatch.setattr(rehearsal, "_wait_storage", fail)
    result = rehearsal.rehearse(tmp_path / "failed-readiness", binary, fingerprint, confirmed=True)
    assert not result["passed"] and result["checks"]["service_ready"] == "failed"
    assert all(result["checks"][key] == "not_run" for key in rehearsal.CHECKS[1:])
    assert processes and all(process.poll() is not None for process in processes)
    assert "private-customer" not in json.dumps(result)
