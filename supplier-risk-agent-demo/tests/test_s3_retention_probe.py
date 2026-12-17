"""S3 protocol contracts and explicit opt-in local version/retention checks."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
from types import SimpleNamespace
from unittest.mock import Mock

import boto3
from botocore.config import Config
from botocore.exceptions import EndpointConnectionError
from botocore.response import StreamingBody
from botocore.stub import Stubber
import pytest

from scripts import s3_retention_probe as probe
from scripts.validate_customer_evidence import validate_customer_payload
from scripts.verify_release_artifact_safety import verify_artifacts


CONTENT = b"%PDF-1.7\nprivate-version-bound-content\n%%EOF"
CREDENTIALS = {"S3_PROBE_ACCESS_KEY_ID": "private-access-key", "S3_PROBE_SECRET_ACCESS_KEY": "private-secret-key"}


@pytest.fixture
def config():
    return {"config_version": probe.VERSION, "target": "pilot", "endpoint_url": "https://private-storage.invalid",
            "region": "us-east-1", "bucket": "private-bucket", "expected_bucket_owner": "123456789012",
            "object_key": "private-company/private-object.pdf", "version_id": "private-version/with+symbols=",
            "expected_sha256": hashlib.sha256(CONTENT).hexdigest(), "expected_size_bytes": len(CONTENT),
            "retention_mode": "COMPLIANCE", "minimum_retain_until": (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat()}


def responses(config):
    until = datetime.now(timezone.utc) + timedelta(days=2)
    metadata = {"VersionId": config["version_id"], "ContentLength": len(CONTENT),
                "ObjectLockMode": config["retention_mode"], "ObjectLockRetainUntilDate": until}
    return [("get_bucket_versioning", {"Status": "Enabled"}),
            ("get_object_lock_configuration", {"ObjectLockConfiguration": {"ObjectLockEnabled": "Enabled"}}),
            ("head_object", metadata), ("get_object_retention", {"Retention": {"Mode": config["retention_mode"], "RetainUntilDate": until}}),
            ("get_object", {"VersionId": config["version_id"], "ContentLength": len(CONTENT), "Body": StreamingBody(io.BytesIO(CONTENT), len(CONTENT))}),
            ("head_object", deepcopy(metadata)), ("get_object_retention", {"Retention": {"Mode": config["retention_mode"], "RetainUntilDate": until}})]


@pytest.fixture
def client(config, monkeypatch):
    client = boto3.client("s3", endpoint_url=config["endpoint_url"], region_name="us-east-1",
        aws_access_key_id="synthetic", aws_secret_access_key="synthetic", config=Config(proxies={}))
    original_close = client.close
    client.close = Mock(wraps=original_close)
    monkeypatch.setattr(probe, "_client", lambda *_: client)
    yield client
    original_close()


def run(config, client, steps):
    bucket = {"Bucket": config["bucket"], "ExpectedBucketOwner": config["expected_bucket_owner"]}
    version = {**bucket, "Key": config["object_key"], "VersionId": config["version_id"]}
    with Stubber(client) as stub:
        for name, response in steps:
            parameters = bucket if name in ("get_bucket_versioning", "get_object_lock_configuration") else version
            if isinstance(response, str):
                stub.add_client_error(name, service_error_code=response, service_message="private-sdk-error", http_status_code=403, expected_params=parameters)
            else:
                stub.add_response(name, {"ResponseMetadata": {"HTTPStatusCode": 200}, **response}, parameters)
        report = probe.probe(config, probe.digest(config), environment=CREDENTIALS)
        stub.assert_no_pending_responses()
    client.close.assert_called_once()
    return report


def test_probe_observes_specific_version_retention_and_content_without_claiming_release(config, client, tmp_path):
    steps = responses(config)
    body = steps[4][1]["Body"]
    report = run(config, client, steps)
    assert report["passed"] and report["read_only"] and report["bucket_owner_enforced"]
    assert all(value == "passed" for value in report["checks"].values())
    assert report["retention_mode"] == "compliance" and not report["release_authorized"]
    assert not report["business_download_version_verified"]
    assert body._raw_stream.closed
    rendered = json.dumps(report)
    for private in (*CREDENTIALS.values(), config["bucket"], config["endpoint_url"], config["object_key"], config["version_id"], config["expected_bucket_owner"]):
        assert private not in rendered
    path = tmp_path / "diagnostic.json"
    path.write_text(rendered)
    assert verify_artifacts({"diagnostic": path})["status"] == "passed"
    assert validate_customer_payload("backup", report) and validate_customer_payload("workspace", report)


def test_governance_mode_is_explicitly_selected_not_substituted_for_compliance(config, client):
    config["retention_mode"] = "GOVERNANCE"
    result = run(config, client, responses(config))
    assert result["passed"] and result["retention_mode"] == "governance"


def test_incomplete_http_response_still_closes_version_body(config, client):
    steps = responses(config)
    steps[4][1]["ResponseMetadata"] = {"HTTPStatusCode": 206}
    body = steps[4][1]["Body"]
    result = run(config, client, steps[:5])
    assert result["checks"]["version_content"] == "failed" and body._raw_stream.closed


@pytest.mark.parametrize("mutation,stage,last", [
    ("suspended", "bucket_versioning", 0), ("no-versioning", "bucket_versioning", 0),
    ("bucket-lock-disabled", "bucket_lock", 1), ("bucket-lock-rule-only", "bucket_lock", 1),
    ("wrong-version", "object_metadata", 2), ("delete-marker", "object_metadata", 2),
    ("wrong-size", "object_metadata", 2), ("bool-size", "object_metadata", 2),
    ("no-object-retention", "object_metadata", 2), ("wrong-mode", "object_metadata", 2),
    ("short-retention", "object_metadata", 2), ("expired", "object_metadata", 2),
    ("naive-time", "object_metadata", 2), ("head-retention-mismatch", "object_retention", 3),
    ("retention-empty", "object_retention", 3), ("body-wrong-version", "version_content", 4),
    ("body-short", "version_content", 4), ("body-oversize", "version_content", 4),
    ("body-corrupt", "version_content", 4), ("get-size", "version_content", 4),
    ("recheck-version", "retention_recheck", 5), ("recheck-shortened", "retention_recheck", 5),
    ("recheck-retention-changed", "retention_recheck", 6),
])
def test_probe_fails_closed_on_incomplete_or_changed_service_facts(config, client, mutation, stage, last):
    steps = responses(config)
    head, retention, body_response, final_head, final_retention = [steps[index][1] for index in (2, 3, 4, 5, 6)]
    if mutation == "suspended": steps[0][1]["Status"] = "Suspended"
    elif mutation == "no-versioning": steps[0][1].clear()
    elif mutation == "bucket-lock-disabled": steps[1][1].clear()
    elif mutation == "bucket-lock-rule-only": steps[1][1]["ObjectLockConfiguration"] = {"Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 2}}}
    elif mutation == "wrong-version": head["VersionId"] = "different-version"
    elif mutation == "delete-marker": head["DeleteMarker"] = True
    elif mutation == "wrong-size": head["ContentLength"] += 1
    elif mutation == "bool-size": head["ContentLength"] = True
    elif mutation == "no-object-retention": head.pop("ObjectLockMode")
    elif mutation == "wrong-mode": head["ObjectLockMode"] = "GOVERNANCE"
    elif mutation == "short-retention": head["ObjectLockRetainUntilDate"] = datetime.now(timezone.utc) + timedelta(minutes=1)
    elif mutation == "expired": head["ObjectLockRetainUntilDate"] = datetime.now(timezone.utc) - timedelta(minutes=1)
    elif mutation == "naive-time": head["ObjectLockRetainUntilDate"] = datetime.now().replace(tzinfo=None)
    elif mutation == "head-retention-mismatch": retention["Retention"]["RetainUntilDate"] += timedelta(hours=1)
    elif mutation == "retention-empty": retention["Retention"] = {}
    elif mutation == "body-wrong-version": body_response["VersionId"] = "different-version"
    elif mutation in ("body-short", "body-oversize", "body-corrupt"):
        content = CONTENT[:-1] if mutation == "body-short" else CONTENT + b"x" if mutation == "body-oversize" else b"x" * len(CONTENT)
        body_response["Body"].close()
        body_response["Body"] = StreamingBody(io.BytesIO(content), len(content))
    elif mutation == "get-size": body_response["ContentLength"] += 1
    elif mutation == "recheck-version": final_head["VersionId"] = "different-version"
    elif mutation == "recheck-shortened": final_head["ObjectLockRetainUntilDate"] -= timedelta(hours=1)
    elif mutation == "recheck-retention-changed": final_retention["Retention"]["RetainUntilDate"] += timedelta(hours=1)
    body = body_response["Body"]
    if last < 4: body.close()  # Response is deliberately never delivered.
    report = run(config, client, steps[:last + 1])
    assert not report["passed"] and report["checks"][stage] == "failed"
    assert report["reason_code"] == "s3_retention_" + stage + "_failed"
    assert all(report["checks"][key] == "not_run" for key in probe.CHECKS[probe.CHECKS.index(stage) + 1:])
    assert body._raw_stream.closed
    assert "private-sdk-error" not in json.dumps(report)


@pytest.mark.parametrize("index", range(7))
def test_access_or_service_failure_at_each_step_never_becomes_passed(config, client, index):
    steps = responses(config)
    steps[4][1]["Body"].close() if index <= 4 else None
    steps[index] = (steps[index][0], "AccessDenied")
    report = run(config, client, steps[:index + 1])
    assert not report["passed"] and not report["release_authorized"]
    assert "private-sdk-error" not in json.dumps(report)


@pytest.mark.parametrize("field,value", [
    ("version_id", "null"), ("version_id", ""), ("version_id", "line\nbreak"),
    ("object_key", ""), ("expected_size_bytes", True), ("expected_size_bytes", 0),
    ("expected_size_bytes", probe.MAX_BYTES + 1), ("expected_sha256", "A" * 64),
    ("expected_bucket_owner", None), ("expected_bucket_owner", "untrusted-owner"),
    ("retention_mode", "unlocked"), ("minimum_retain_until", "2000-01-01T00:00:00Z"),
    ("minimum_retain_until", "2099-01-01T00:00:00"), ("target", "invalid"),
    ("region", "region/redirect"), ("bucket", "bucket/redirect"), ("bucket", "127.0.0.1"),
    ("endpoint_url", "http://customer.invalid"), ("endpoint_url", "https://127.0.0.1"),
    ("endpoint_url", "https://user:secret@customer.invalid"), ("endpoint_url", "https://customer.invalid/a"),
    ("endpoint_url", "https://customer.invalid?token=secret"), ("endpoint_url", "https://customer.invalid/#fragment"),
    ("endpoint_url", "https://customer.invalid:0"), ("endpoint_url", "https://customer.invalid\\@other.invalid"),
])
def test_invalid_scope_never_constructs_sdk_client(config, monkeypatch, field, value):
    config[field] = value
    forbidden = Mock(side_effect=AssertionError("must not create client"))
    monkeypatch.setattr(probe, "_client", forbidden)
    result = probe.probe(config, probe.digest(config), environment=CREDENTIALS)
    assert result["checks"]["configuration"] == "failed"
    forbidden.assert_not_called()


def test_hash_scope_and_credentials_are_required_before_network(config, monkeypatch):
    forbidden = Mock(side_effect=AssertionError("must not create client"))
    monkeypatch.setattr(probe, "_client", forbidden)
    for value in ("0" * 64, None):
        assert probe.probe(config, value, environment=CREDENTIALS)["checks"]["configuration"] == "failed"
    assert probe.probe(config, probe.digest(config), environment={"AWS_ACCESS_KEY_ID": "ambient", "AWS_SECRET_ACCESS_KEY": "ambient"})["checks"]["credentials"] == "failed"
    assert probe.probe(config, probe.digest(config), environment={**CREDENTIALS, "S3_PROBE_SESSION_TOKEN": "invalid\ntoken"})["checks"]["credentials"] == "failed"
    forbidden.assert_not_called()


@pytest.mark.parametrize("url,method", [("https://redirect.invalid/private", "GET"), ("http://private-storage.invalid/private", "GET"),
                                      ("https://private-storage.invalid/private", "PUT"), ("https://private-storage.invalid:444/private", "HEAD")])
def test_sdk_redirects_and_writes_are_blocked_before_send(url, method):
    with pytest.raises(ValueError): probe._request_guard(("https", "private-storage.invalid", 443), SimpleNamespace(url=url, method=method))


def test_sdk_does_not_inherit_customer_profiles_proxies_or_ambient_endpoints(config, monkeypatch):
    monkeypatch.setenv("AWS_PROFILE", "absent-customer-profile")
    monkeypatch.setenv("AWS_CONFIG_FILE", "/private/absent-customer-config")
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", "/private/absent-customer-credentials")
    monkeypatch.setenv("AWS_ENDPOINT_URL_S3", "https://wrong-endpoint.invalid")
    monkeypatch.setenv("HTTPS_PROXY", "https://wrong-proxy.invalid")
    client = probe._client(config, probe._credentials(CREDENTIALS), 2)
    try:
        assert client.meta.endpoint_url == config["endpoint_url"]
        assert client.meta.config.proxies == {} and client.meta.config.retries["total_max_attempts"] == 1
        assert client._request_signer._credentials.access_key == CREDENTIALS["S3_PROBE_ACCESS_KEY_ID"]
    finally: client.close()


def test_configuration_file_is_private_hash_bound_and_never_reuses_outputs(config, tmp_path, monkeypatch, capsys):
    source = tmp_path / "approved.json"
    source.write_text(json.dumps(config))
    output = tmp_path / "diagnostic.json"
    forbidden = Mock(side_effect=AssertionError("must not create client"))
    monkeypatch.setattr(probe, "_client", forbidden)
    output.write_text("preserve-old")
    assert probe.main(["--config", str(source), "--expected-config-hash", probe.digest(config), "--output", str(output)]) == 2
    assert output.read_text() == "preserve-old"
    assert "private-storage" not in capsys.readouterr().out
    duplicate = tmp_path / "duplicate.json"
    duplicate.write_text('{"target":"pilot","target":"production"}')
    with pytest.raises(ValueError): probe.load_configuration(duplicate, "0" * 64)
    link = tmp_path / "link.json"
    link.symlink_to(source)
    with pytest.raises(ValueError): probe.load_configuration(link, probe.digest(config))
    forbidden.assert_not_called()


def test_cli_service_failure_writes_only_redacted_diagnostic(config, client, tmp_path, monkeypatch, capsys):
    source, output = tmp_path / "approved.json", tmp_path / "diagnostic.json"
    source.write_text(json.dumps(config))
    for key, value in CREDENTIALS.items(): monkeypatch.setenv(key, value)
    client.get_bucket_versioning = Mock(side_effect=EndpointConnectionError(endpoint_url="https://private-error.invalid"))
    assert probe.main(["--config", str(source), "--expected-config-hash", probe.digest(config), "--output", str(output)]) == 1
    report = json.loads(output.read_text())
    assert report["checks"]["bucket_versioning"] == "failed" and output.stat().st_mode & 0o777 == 0o600
    assert "private-error" not in output.read_text() and "private-access" not in capsys.readouterr().out


@contextmanager
def local_storage(tmp_path, binary, fingerprint):
    """New loopback service/bucket only; never accept a customer endpoint."""
    from scripts import s3_service_rehearsal as service
    from scripts.oidc_browser_rehearsal import managed_process, reserve_socket
    output, binary = service.validate_inputs(tmp_path / "retention-service", binary, fingerprint, True)
    output.mkdir(mode=0o700)
    (output / "config").mkdir(mode=0o700)
    (output / "store").mkdir(mode=0o700)
    for name in ("security.toml", "notification.toml", "replication.toml"):
        service._new_file(output / "config" / name, "# isolated fixture\n")
    service._new_file(output / "config" / "master.toml", "[master.volume_growth]\ncopy_1=1\ncopy_2=1\ncopy_3=1\ncopy_other=1\n")
    service._new_file(output / "config" / "filer.toml", "[leveldb2]\nenabled=true\ndir=" + json.dumps(str(output / "filer-db")) + "\n")
    for name in ("aws-config", "aws-credentials"): service._new_file(output / name, "# no shared credentials\n")
    owner = {"accessKey": secrets.token_hex(12), "secretKey": secrets.token_hex(24)}
    service._new_file(output / "identities.json", {"identities": [{"name": "synthetic-owner", "credentials": [owner], "actions": ["Admin", "Read", "Write", "List", "Tagging"]}]})
    with ExitStack() as stack:
        sockets = [stack.enter_context(reserve_socket()) for _ in range(8)]
        ports = [sock.getsockname()[1] for sock in sockets]
        for sock in sockets: sock.close()
        log = stack.enter_context((output / "services.log").open("x"))
        os.chmod(output / "services.log", 0o600)
        process = stack.enter_context(managed_process(service.service_arguments(binary, output, ports), env=service._environment(), log=log, cwd=output))
        endpoint = "http://127.0.0.1:" + str(ports[6])
        # First versioned write needs master/filer membership and cold volume
        # allocation; allow setup to finish without retrying an ambiguous PUT.
        client = service._client(endpoint, owner, output, read_timeout=30)
        stack.callback(client.close)
        service._wait_storage(client, process)
        yield client, endpoint, owner, output
    assert process.poll() is not None


def test_real_version_retention_probe_and_unretained_version_denial(config, tmp_path, monkeypatch):
    if os.getenv("RUN_S3_RETENTION_TESTS") != "1": pytest.skip("Real local S3 retention integration is explicitly opt-in")
    binary, fingerprint = os.getenv("LOCAL_S3_SERVICE_BINARY"), os.getenv("LOCAL_S3_SERVICE_BINARY_SHA256")
    assert binary and fingerprint
    with local_storage(tmp_path, Path(binary), fingerprint) as (client, endpoint, owner, output):
        bucket = "retention-local-" + secrets.token_hex(8)
        client.create_bucket(Bucket=bucket, ObjectLockEnabledForBucket=True)
        client.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
        until = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=1)
        locked = client.put_object(Bucket=bucket, Key="selected.pdf", Body=CONTENT,
            ObjectLockMode="COMPLIANCE", ObjectLockRetainUntilDate=until)
        assert locked.get("VersionId") and locked["VersionId"] != "null"
        config.update(target="rehearsal", endpoint_url=endpoint, bucket=bucket, expected_bucket_owner=None,
                      object_key="selected.pdf", version_id=locked["VersionId"])
        environment = {"S3_PROBE_ACCESS_KEY_ID": owner["accessKey"], "S3_PROBE_SECRET_ACCESS_KEY": owner["secretKey"]}
        private_config = output / "approved-private-config.json"
        probe._write_new(private_config, config)
        for key, value in environment.items(): monkeypatch.setenv(key, value)
        diagnostic = output / "locked-version-diagnostic.json"
        assert probe.main(["--config", str(private_config), "--expected-config-hash", probe.digest(config), "--output", str(diagnostic)]) == 0
        success = json.loads(diagnostic.read_text())
        assert success["passed"], success
        # A later version of the same key is a separate object. No lock is
        # inferred from the locked historical version or bucket setting.
        newer = client.put_object(Bucket=bucket, Key="selected.pdf", Body=CONTENT)
        assert newer.get("VersionId") and newer["VersionId"] != locked["VersionId"]
        config["version_id"] = newer["VersionId"]
        denied = probe.probe(config, probe.digest(config), environment=environment)
        probe._write_new(output / "unretained-version-diagnostic.json", denied)
        assert not denied["passed"] and denied["checks"]["object_metadata"] == "failed"
        config["version_id"] = locked["VersionId"]
        repeated = probe.probe(config, probe.digest(config), environment=environment)
        probe._write_new(output / "historical-locked-version-diagnostic.json", repeated)
        assert repeated["passed"], repeated
