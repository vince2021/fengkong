"""Synthetic signed envelopes and actual ZIPs; no GitHub/customer execution."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import hashlib
from http.client import IncompleteRead
import io
import json
import os
from pathlib import Path
import stat
import sys
from urllib.error import HTTPError
import zipfile

import pytest

from backend.evidence_signing_trust import directory_hash
from scripts import receive_customer_artifact as receiver
from scripts.intake_customer_evidence import _hash_json, _manifest_hash, intake_customer_evidence
from scripts.customer_evidence_runner import RUN_VERSION, runner_summary_hash
from test_intake_customer_evidence import _trusted_directory, oidc_payload, backup_payload, workspace_payload


COMMIT = "a" * 40
NOW = datetime(2026, 10, 26, 12, 30, tzinfo=timezone.utc)
IDENTITY = {"image_digest": "sha256:" + "b" * 64, "commit_sha": COMMIT, "migration_head": "20261001_0118"}


def _zip(files):
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w", compression=zipfile.ZIP_DEFLATED) as zipped:
        for name, content in files.items():
            zipped.writestr(name, content)
    return result.getvalue()


class FakeClient:
    def __init__(self, files):
        self.files = files
        self.calls = []
        self.run = {
            "id": 223, "run_attempt": 2, "workflow_id": 42,
            "status": "completed", "conclusion": "success", "event": "workflow_dispatch",
            "repository": {"full_name": "customer/platform"}, "head_repository": {"full_name": "customer/platform"},
            "head_sha": COMMIT, "run_started_at": "2026-10-26T11:00:00Z", "updated_at": "2026-10-26T12:00:00Z",
        }
        self.artifact = {
            "id": 224, "name": "customer-evidence", "expired": False,
            "workflow_run": {"id": 223, "head_sha": COMMIT}, "created_at": "2026-10-26T11:30:00Z",
        }
        self.request = {"request_version": receiver.REQUEST_VERSION, "run_id": 223, "run_attempt": 2,
                        "artifact_id": 224, "artifact_name": "customer-evidence", "release_batch_id": "customer-batch-224"}
        self.repack()

    def repack(self):
        self.data = _zip(self.files)
        self.request["archive_sha256"] = hashlib.sha256(self.data).hexdigest()
        self.artifact.update(digest="sha256:" + self.request["archive_sha256"], size_in_bytes=len(self.data))

    def metadata(self, suffix):
        self.calls.append(suffix)
        return copy.deepcopy(self.run if suffix.startswith("runs/") else self.artifact)

    def archive(self, artifact_id):
        self.calls.append(f"zip/{artifact_id}")
        return self.data


@pytest.fixture
def reception(tmp_path):
    private, directory = _trusted_directory()
    raw = tmp_path / "raw"
    raw.mkdir()
    payloads = {"oidc-e2e.payload.json": oidc_payload(), "backup-restore.payload.json": backup_payload(),
                "workspace-smoke.payload.json": workspace_payload()}
    for name, payload in payloads.items():
        payload["tenant_id"] = "tenant-a"
        if name == "oidc-e2e.payload.json":
            payload["test_run_id"] = "gha-223-2"
        if name == "backup-restore.payload.json":
            payload["execution_id"] = "gha-223-2"
        if "observed_at" in payload:
            payload["observed_at"] = "2026-10-26T11:20:00Z"
        (raw / name).write_text(json.dumps(payload))
    evidence = tmp_path / "source-evidence"
    manifest = intake_customer_evidence(raw, evidence, target="production", source="synthetic-customer-ci",
                                       commit_sha=COMMIT, signing_private_key=private, signing_key_id="intake-test-key",
                                       tenant_id="tenant-a", release_batch_id="customer-batch-224", execution_id="gha-223-2", strict=True,
                                       generated_at="2026-10-26T11:25:00Z")
    assert manifest["status"] == "accepted"
    trust = tmp_path / "public-trust.json"
    trust.write_text(json.dumps(directory))
    files = {"evidence/" + path.name: path.read_bytes() for path in evidence.iterdir()}
    client = FakeClient(files)
    options = dict(repository="customer/platform", workflow_id=42, commit_sha=COMMIT, tenant_id="tenant-a", target="production",
                   release_batch_id="customer-batch-224", trust_directory_path=trust, expected_trust_directory_hash=directory["directory_hash"],
                   deployment_identity=IDENTITY, client=client, now=NOW)
    return client, tmp_path / "received", options


def _receive(reception):
    client, output, options = reception
    return receiver.receive_customer_artifact(client.request, output, **options)


def test_pinned_artifact_preserves_bytes_and_never_authorizes_release(reception):
    client, output, _ = reception
    # Optional delivery material is transported, not accepted as a valid receipt.
    client.files["customer-execution-receipt.json"] = b'{"status":"draft"}'
    client.repack()
    summary = _receive(reception)
    assert summary["status"] == "received"
    assert summary["release_authorized"] is False
    assert summary["delivery_contracts_verified"] is False
    assert summary["artifact_name"] == "customer-evidence"
    assert summary["artifact_created_at"] == "2026-10-26T11:30:00+00:00"
    assert client.calls == ["runs/223", "runs/223/attempts/2", "artifacts/224", "zip/224"]
    for name, value in client.files.items():
        assert (output / name).read_bytes() == value
        assert summary["file_sha256"][name] == hashlib.sha256(value).hexdigest()
    assert json.loads((output / "reception-summary.json").read_text()) == summary
    assert str(output.parent) not in json.dumps(summary)
    assert not list(output.parent.glob(".customer-artifact-*"))


@pytest.mark.parametrize("name", ["customer-evidence-gha-223-1", "customer-evidence-gha-222-2",
                                  "customer-evidence-static-check-gha-223-2"])
def test_receiver_rejects_other_attempt_or_static_artifact_before_contacting_source(reception, name):
    client, output, _ = reception
    client.request["artifact_name"] = client.artifact["name"] = name
    with pytest.raises(receiver.ReceptionError, match="customer_evidence_artifact_name_invalid"):
        _receive(reception)
    assert not client.calls and not output.exists()


@pytest.mark.parametrize("unexpected_source", ["runs/223", "runs/223/attempts/2"])
def test_receiver_prioritizes_identity_mismatch_over_run_state(reception, monkeypatch, unexpected_source):
    client, output, _ = reception
    original = client.metadata
    def metadata(suffix):
        data = original(suffix)
        return {**data, "run_attempt": 3} if suffix == unexpected_source else data
    if unexpected_source == "runs/223/attempts/2":
        client.run.update(status="in_progress", conclusion=None)
    monkeypatch.setattr(client, "metadata", metadata)
    with pytest.raises(receiver.ReceptionError, match="run_identity_mismatch"):
        _receive(reception)
    assert not output.exists()
    assert client.calls == ["runs/223", "runs/223/attempts/2"]


def test_receiver_blocks_when_the_two_source_reads_disagree_about_completion(reception, monkeypatch):
    client, output, _ = reception
    original = client.metadata
    def metadata(suffix):
        data = original(suffix)
        return {**data, "status": "in_progress", "conclusion": None} if suffix == "runs/223" else data
    monkeypatch.setattr(client, "metadata", metadata)
    with pytest.raises(receiver.RunNotSuccessful, match="run_not_successful") as error:
        _receive(reception)
    assert error.value.state == "unconfirmed"
    assert not output.exists()
    assert client.calls == ["runs/223", "runs/223/attempts/2"]


def test_receiver_rejects_artifact_before_requested_attempt(reception):
    client, output, _ = reception
    client.run["run_started_at"] = "2026-10-26T11:45:00Z"
    with pytest.raises(receiver.ReceptionError, match="artifact_attempt_or_time_mismatch"):
        _receive(reception)
    assert not output.exists()
    assert "zip/224" not in client.calls


def test_receiver_publish_failure_never_leaves_partial_output(reception, monkeypatch):
    _, output, _ = reception
    def fail(stage, target):
        assert (stage / "reception-summary.json").is_file()
        raise OSError("synthetic publish failure")
    monkeypatch.setattr(receiver, "_publish_directory_exclusive", fail)
    with pytest.raises(OSError):
        _receive(reception)
    assert not output.exists()


def _add_runner_summary(client, config_hashes=None):
    manifest = json.loads(client.files["evidence/intake-manifest.json"])
    manifest["execution_id"] = "gha-223-2"
    manifest["manifest_hash"] = _manifest_hash(manifest)
    client.files["evidence/intake-manifest.json"] = json.dumps(manifest).encode()
    summary = {
        "run_version": RUN_VERSION, "target": "production", "tenant_id": "tenant-a",
        "release_batch_id": "customer-batch-224", "execution_id": "gha-223-2",
        "commit_sha": COMMIT, "started_at": "2026-10-26T11:20:00+00:00",
        "config_hash": "a" * 64, "status": "completed", "release_authorized": False,
        "adapters": [{"kind": kind, "status": "completed", "exit_code": 0} for kind in ("oidc", "workspace", "backup")],
        "not_run": [], "finished_at": "2026-10-26T11:25:00+00:00",
        "intake_manifest_hash": json.loads(client.files["evidence/intake-manifest.json"]) ["manifest_hash"],
    }
    if config_hashes is not None:
        summary["adapter_config_hashes"] = config_hashes
    summary["summary_hash"] = runner_summary_hash(summary)
    client.files["runner-summary.json"] = json.dumps(summary).encode()
    client.repack()


@pytest.mark.parametrize("late", ["manifest", "envelopes", "runner", "same_second"])
def test_reception_binds_generation_to_verified_artifact_creation(reception, late):
    client, output, _ = reception
    if late == "runner":
        _add_runner_summary(client)
        summary = json.loads(client.files["runner-summary.json"])
        summary["finished_at"] = "2026-10-26T11:30:01Z"
        summary["summary_hash"] = runner_summary_hash(summary)
        client.files["runner-summary.json"] = json.dumps(summary).encode()
        reason = "runner_finished_after_artifact_creation"
    else:
        manifest = json.loads(client.files["evidence/intake-manifest.json"])
        manifest["generated_at"] = {
            "manifest": "2026-10-26T11:30:01Z",
            "envelopes": "2026-10-26T11:24:00Z",
            "same_second": "2026-10-26T11:30:00.900Z",
        }[late]
        manifest["manifest_hash"] = _manifest_hash(manifest)
        client.files["evidence/intake-manifest.json"] = json.dumps(manifest).encode()
        if late == "envelopes":
            client.artifact["created_at"] = "2026-10-26T11:24:59Z"
        reason = "intake_after_artifact_creation"
    client.repack()
    if late == "same_second":
        assert _receive(reception)["status"] == "received"
    else:
        with pytest.raises(receiver.ReceptionError, match=reason):
            _receive(reception)
        assert not output.exists()
    assert "zip/224" in client.calls


def test_runner_summary_is_bound_when_present(reception):
    client, _, _ = reception
    _add_runner_summary(client)
    received = _receive(reception)
    assert received["status"] == "received"
    assert received["accepted_evidence_kinds"] == ["backup", "oidc", "workspace"]
    assert received["runner_summary_status"] == "matched"
    assert received["adapter_config_hashes"] == {}
    assert received["independently_matched_adapter_config_kinds"] == []


def test_config_digests_distinguish_independent_match_from_source_report(reception):
    client, output, options = reception
    reported = {"oidc": "a" * 64, "backup": "b" * 64}
    _add_runner_summary(client, reported)
    result = receiver.receive_customer_artifact(
        client.request, output, **options, expected_adapter_config_hashes={"oidc": "a" * 64}
    )
    assert result["adapter_config_hashes"] == reported
    assert result["independently_matched_adapter_config_kinds"] == ["oidc"]
    assert result == json.loads((output / "reception-summary.json").read_text())
    assert result["release_authorized"] is False


@pytest.mark.parametrize(("reported", "expected", "reason"), [
    (None, {"oidc": "a" * 64}, "adapter_config_digest_missing"),
    ({"backup": "b" * 64}, {"oidc": "a" * 64}, "adapter_config_digest_missing"),
    ({"oidc": "a" * 64, "backup": "b" * 64}, {"oidc": "a" * 64, "backup": "a" * 64}, "adapter_config_digest_mismatch"),
    ({"oidc": "A" * 64}, {}, "runner_summary_invalid"),
])
def test_unverified_config_digests_never_publish(reception, reported, expected, reason):
    client, output, options = reception
    if reported is not None:
        _add_runner_summary(client, reported)
    with pytest.raises(receiver.ReceptionError, match=f"^{reason}$"):
        receiver.receive_customer_artifact(client.request, output, **options, expected_adapter_config_hashes=expected)
    assert not output.exists()
    assert not list(output.parent.glob(".customer-artifact-*"))


@pytest.mark.parametrize("expected", [{"oidc": ""}, {"backup": "F" * 64}, {"workspace": "a" * 64}, {"oidc": True}, []])
def test_invalid_config_expectations_never_contact_source(reception, expected):
    client, output, options = reception
    with pytest.raises(receiver.ReceptionError, match="^adapter_config_expectation_invalid$"):
        receiver.receive_customer_artifact(client.request, output, **options, expected_adapter_config_hashes=expected)
    assert not client.calls
    assert not output.exists()


def test_runner_summary_scope_drift_blocks_reception(reception):
    client, output, _ = reception
    manifest = json.loads(client.files["evidence/intake-manifest.json"])
    manifest["execution_id"] = "gha-223-2"
    manifest["manifest_hash"] = _manifest_hash(manifest)
    client.files["evidence/intake-manifest.json"] = json.dumps(manifest).encode()
    summary = {
        "run_version": RUN_VERSION, "target": "production", "tenant_id": "tenant-b",
        "release_batch_id": "customer-batch-224", "execution_id": "gha-223-2",
        "commit_sha": COMMIT, "started_at": "2026-10-26T11:20:00+00:00",
        "config_hash": "a" * 64, "status": "completed", "release_authorized": False,
        "adapters": [{"kind": kind, "status": "completed", "exit_code": 0} for kind in ("oidc", "workspace", "backup")],
        "not_run": [], "finished_at": "2026-10-26T11:25:00+00:00",
        "intake_manifest_hash": json.loads(client.files["evidence/intake-manifest.json"]) ["manifest_hash"],
    }
    summary["summary_hash"] = runner_summary_hash(summary)
    client.files["runner-summary.json"] = json.dumps(summary).encode()
    client.repack()
    with pytest.raises(receiver.ReceptionError, match="runner_summary_invalid"):
        _receive(reception)
    assert not output.exists()


def test_runner_summary_adapter_set_drift_blocks_reception(reception):
    client, output, _ = reception
    manifest = json.loads(client.files["evidence/intake-manifest.json"])
    manifest["execution_id"] = "gha-223-2"
    manifest["manifest_hash"] = _manifest_hash(manifest)
    client.files["evidence/intake-manifest.json"] = json.dumps(manifest).encode()
    summary = {
        "run_version": RUN_VERSION, "target": "production", "tenant_id": "tenant-a",
        "release_batch_id": "customer-batch-224", "execution_id": "gha-223-2",
        "commit_sha": COMMIT, "started_at": "2026-10-26T11:20:00+00:00",
        "config_hash": "a" * 64, "status": "completed", "release_authorized": False,
        "adapters": [{"kind": kind, "status": "completed", "exit_code": 0} for kind in ("oidc", "workspace")],
        "not_run": [], "finished_at": "2026-10-26T11:25:00+00:00",
        "intake_manifest_hash": json.loads(client.files["evidence/intake-manifest.json"]) ["manifest_hash"],
    }
    summary["summary_hash"] = runner_summary_hash(summary)
    client.files["runner-summary.json"] = json.dumps(summary).encode()
    client.repack()
    with pytest.raises(receiver.ReceptionError, match="runner_summary_invalid"):
        _receive(reception)
    assert not output.exists()


@pytest.mark.parametrize("container,field,value,reason", [
    ("run", "id", 999, "run_identity_mismatch"),
    ("run", "run_attempt", 3, "run_identity_mismatch"),
    ("run", "workflow_id", 99, "workflow_not_trusted"),
    ("run", "status", "in_progress", "run_not_successful"),
    ("run", "conclusion", "failure", "run_not_successful"),
    ("run", "event", "pull_request", "run_event_not_trusted"),
    ("run", "repository", {"full_name": "other/platform"}, "run_repository_mismatch"),
    ("run", "head_repository", {"full_name": "fork/platform"}, "run_repository_mismatch"),
    ("run", "head_sha", "c" * 40, "run_commit_mismatch"),
    ("artifact", "id", 999, "artifact_identity_mismatch"),
    ("artifact", "name", "replacement", "artifact_identity_mismatch"),
    ("artifact", "expired", True, "artifact_expired"),
    ("artifact", "digest", "sha256:" + "0" * 64, "artifact_digest_mismatch"),
    ("artifact", "workflow_run", {"id": 999, "head_sha": COMMIT}, "artifact_run_mismatch"),
    ("artifact", "size_in_bytes", receiver._MAX_ARCHIVE + 1, "artifact_size_invalid"),
    ("artifact", "created_at", "2026-10-26T10:30:00Z", "artifact_attempt_or_time_mismatch"),
    ("artifact", "created_at", "2026-10-26T12:30:00Z", "artifact_attempt_or_time_mismatch"),
    ("artifact", "created_at", "2026-10-26T11:30:00", "artifact_time_invalid"),
])
def test_origin_failure_prevents_archive_download(reception, container, field, value, reason):
    client, output, _ = reception
    getattr(client, container)[field] = value
    with pytest.raises(receiver.ReceptionError, match=reason):
        _receive(reception)
    assert not output.exists()
    assert not any(call.startswith("zip/") for call in client.calls)


@pytest.mark.parametrize("field,value,reason", [
    ("tenant_id", "tenant-b", "intake_verification_failed"),
    ("release_batch_id", "another-batch", "release_batch_mismatch"),
    ("commit_sha", "b" * 40, "run_commit_mismatch"),
    ("expected_trust_directory_hash", "0" * 64, "trust_directory_invalid"),
    ("expected_trust_directory_hash", "", "trust_anchor_missing"),
    ("deployment_identity", None, "deployment_identity_invalid"),
])
def test_expected_scope_is_independent_of_download(reception, field, value, reason):
    client, output, options = reception
    options[field] = value
    if field == "commit_sha":
        options["deployment_identity"] = {**IDENTITY, "commit_sha": value}
    with pytest.raises(receiver.ReceptionError, match=reason):
        _receive(reception)
    assert not output.exists()
    assert not list(output.parent.glob(".customer-artifact-*"))


def test_archive_digest_is_checked_against_bytes(reception):
    client, output, _ = reception
    client.data += b"replacement"
    with pytest.raises(receiver.ReceptionError, match="archive_digest_mismatch"):
        _receive(reception)
    assert not output.exists()


@pytest.mark.parametrize("name", ["../escape.json", "/tmp/escape.json", "evidence/../escape.json", "evidence\\oidc-e2e.json",
                                   ".github/workflows/release.yml", "evidence/trust-directory.json", "evidence/oidc-e2e.payload.json"])
def test_archive_rejects_traversal_and_unexpected_files(reception, name):
    client, output, _ = reception
    client.files[name] = b"{}"
    client.repack()
    with pytest.raises(receiver.ReceptionError, match="archive_entry_unsafe"):
        _receive(reception)
    assert not output.exists()
    assert not (output.parent / "escape.json").exists()


def test_archive_rejects_upload_directory_prefix(reception):
    """The upload action's selected directory is not part of the ZIP contract.

    GitHub's artifact action currently strips the selected directory root.  If
    a future action/version preserves it, fail closed instead of allowing the
    received files to acquire a different basename/path contract downstream.
    """
    client, output, _ = reception
    client.files = {"customer-evidence-run/" + name: value for name, value in client.files.items()}
    client.repack()
    with pytest.raises(receiver.ReceptionError, match="archive_entry_unsafe"):
        _receive(reception)
    assert not output.exists()
    assert not list(output.parent.glob(".customer-artifact-*"))


@pytest.mark.parametrize("mode", ["symlink", "duplicate", "oversize", "device", "corrupt", "deflate-corrupt", "invalid-json", "secret"])
def test_archive_unsafe_contents_are_never_published(reception, mode):
    client, output, _ = reception
    if mode in {"symlink", "duplicate", "device"}:
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as zipped:
            for name, content in client.files.items():
                zipped.writestr(name, content)
            entry = zipfile.ZipInfo("runner-summary.json" if mode != "duplicate" else "evidence/oidc-e2e.json")
            entry.create_system = 3
            entry.external_attr = ((stat.S_IFLNK if mode == "symlink" else stat.S_IFCHR if mode == "device" else stat.S_IFREG) | 0o600) << 16
            if mode == "duplicate":
                with pytest.warns(UserWarning, match="Duplicate name"):
                    zipped.writestr(entry, b"{}")
            else:
                zipped.writestr(entry, b"/etc/hosts")
        client.data = data.getvalue()
    else:
        client.files["runner-summary.json"] = b"x" * (receiver._MAX_FILE + 1) if mode == "oversize" else b"not-json" if mode == "invalid-json" else b'{"access_token":"must-not-leak"}'
        client.repack()
        if mode == "corrupt":
            client.data = b"not-zip"
        elif mode == "deflate-corrupt":
            corrupted = bytearray(client.data)
            with zipfile.ZipFile(io.BytesIO(client.data)) as zipped:
                entry = zipped.infolist()[0]
                start = entry.header_offset + 30 + len(entry.filename.encode()) + len(entry.extra)
            corrupted[start] = 0xff  # invalid deflate block type
            client.data = bytes(corrupted)
    client.request["archive_sha256"] = hashlib.sha256(client.data).hexdigest()
    client.artifact.update(digest="sha256:" + client.request["archive_sha256"], size_in_bytes=len(client.data))
    with pytest.raises(receiver.ReceptionError):
        _receive(reception)
    assert not output.exists()
    assert not list(output.parent.glob(".customer-artifact-*"))


@pytest.mark.parametrize("mutation", ["payload", "signature", "batch", "stale", "unsigned", "migration", "migration_and_signature"])
def test_recomputed_zip_and_manifest_cannot_mask_invalid_envelopes(reception, mutation, monkeypatch):
    client, output, options = reception
    name = "evidence/oidc-e2e.json"
    envelope = json.loads(client.files[name])
    if mutation == "payload":
        envelope["payload"]["test_run_id"] = "tampered"
    elif mutation in {"signature", "migration_and_signature"}:
        envelope["signature"]["value"] = "tampered"
    elif mutation == "unsigned":
        envelope.pop("signature")
    elif mutation == "batch":
        envelope["provenance"]["release_batch_id"] = "other-batch"
    if mutation in {"migration", "migration_and_signature"}:
        options["deployment_identity"] = {**IDENTITY, "migration_head": "another-head"}
    client.files[name] = json.dumps(envelope).encode()
    manifest = json.loads(client.files["evidence/intake-manifest.json"])
    if mutation == "stale":
        manifest["generated_at"] = "2020-01-01T00:00:00Z"
    for entry in manifest["entries"]:
        if entry["kind"] == "oidc":
            entry["envelope_hash"] = _hash_json(envelope)
    manifest["manifest_hash"] = _manifest_hash(manifest)
    client.files["evidence/intake-manifest.json"] = json.dumps(manifest).encode()
    client.repack()
    reason = {"stale": "intake_evidence_expired", "migration": "intake_backup_migration_mismatch"}.get(mutation, "intake_verification_failed")
    with pytest.raises(receiver.ReceptionError, match=f"^{reason}$") as blocked:
        _receive(reception)
    assert not output.exists()
    summary = output.parent / "step-summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    receiver._append_step_summary(str(blocked.value))
    markdown = summary.read_text()
    assert receiver._RECEPTION_ACTIONS[reason] in markdown
    assert ("客户数据库负责人和发布负责人" in markdown) is (mutation == "migration")
    assert "another-head" not in markdown



def test_existing_output_is_preserved_without_network_calls(reception):
    client, output, _ = reception
    output.mkdir()
    (output / "keep").write_text("user data")
    with pytest.raises(receiver.ReceptionError, match="output_already_exists"):
        _receive(reception)
    assert (output / "keep").read_text() == "user data"
    assert client.calls == []


@pytest.mark.parametrize("field,value", [("run_id", True), ("artifact_id", "224"), ("run_attempt", 0),
                                         ("artifact_name", "../escape"), ("release_batch_id", "batch\ninjection=1"),
                                         ("archive_sha256", "A" * 64), ("unknown", "field")])
def test_request_is_strict_before_network(reception, field, value):
    client, output, _ = reception
    client.request[field] = value
    with pytest.raises(receiver.ReceptionError):
        _receive(reception)
    assert client.calls == []
    assert not output.exists()


class Response(io.BytesIO):
    headers = {}


def test_redirect_strips_token_and_signed_url_is_not_logged():
    calls = []
    client = receiver.GitHubArtifactClient("customer/platform", "private-gh-token")

    class Opener:
        def open(self, request, timeout):
            calls.append((request, timeout))
            if len(calls) == 1:
                raise HTTPError(request.full_url, 302, "redirect", {"Location": "https://results.blob.core.windows.net/archive?sig=private"}, io.BytesIO())
            return Response(b"zip-bytes")

    client._opener = Opener()
    assert client.archive(224) == b"zip-bytes"
    assert calls[0][0].get_header("Authorization") == "Bearer private-gh-token"
    assert calls[1][0].get_header("Authorization") is None
    assert all(timeout == 30 for _, timeout in calls)


@pytest.mark.parametrize("url", ["http://results.blob.core.windows.net/archive", "https://127.0.0.1/archive", "https://api.github.com/archive",
                                 "https://blob.core.windows.net.attacker.example/archive", "https://user@results.blob.core.windows.net/archive"])
def test_blob_redirect_host_is_bounded_before_any_request(url):
    client = receiver.GitHubArtifactClient("customer/platform", "token")
    with pytest.raises(receiver.ReceptionError):
        client._read(url, authenticated=False, limit=100)


@pytest.mark.parametrize("mode", ["oversize", "truncated"])
def test_http_body_failure_uses_a_safe_reason(mode):
    client = receiver.GitHubArtifactClient("customer/platform", "token")

    class Body(Response):
        def read(self, length):
            if mode == "truncated":
                raise IncompleteRead(b"private-body", 100)
            return b"x" * length

    class Opener:
        def open(self, request, timeout):
            return Body()

    client._opener = Opener()
    with pytest.raises(receiver.ReceptionError) as error:
        client._read("https://api.github.com/repos/customer/platform/actions/artifacts/224", authenticated=True, limit=10)
    assert str(error.value) == ("github_transport_error" if mode == "truncated" else "github_response_too_large")


@pytest.mark.parametrize("header,body,reason", [
    ("12", b"{}", "github_response_incomplete"),
    ("1", b"{}", "github_response_incomplete"),
    ("invalid-private-value", b"{}", "github_response_length_invalid"),
    ("9" * 21, b"{}", "github_response_length_invalid"),
    ("101", b"{}", "github_response_too_large"),
    ("2", b"{}", None),
])
def test_http_content_length_is_bounded_and_complete(header, body, reason):
    client = receiver.GitHubArtifactClient("customer/platform", "private-token")
    class Body(Response):
        headers = {"Content-Length": header}
    class Opener:
        def open(self, request, timeout): return Body(body)
    client._opener = Opener()
    if reason is None:
        assert client._read("https://api.github.com/repos/customer/platform/actions/runs/1", authenticated=True, limit=100) == (body, None)
    else:
        with pytest.raises(receiver.ReceptionError) as error:
            client._read("https://api.github.com/repos/customer/platform/actions/runs/1", authenticated=True, limit=100)
        assert str(error.value) == reason
        assert "private" not in str(error.value)


@pytest.mark.parametrize("with_summary", [False, True])
def test_cli_exports_only_fixed_paths_and_frozen_request(reception, monkeypatch, capsys, with_summary):
    client, _, options = reception
    if with_summary:
        _add_runner_summary(client, {"oidc": "a" * 64, "backup": "b" * 64})
        monkeypatch.setenv("CUSTOMER_EXPECTED_OIDC_CONFIG_SHA256", "a" * 64)
    output = options["trust_directory_path"].parent / "_customer-evidence"
    github_output = output.parent / "github-output"
    step_summary = output.parent / "step-summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(step_summary))
    client.request["artifact_name"] = client.artifact["name"] = "customer-evidence-gha-223-2"
    monkeypatch.setenv("CUSTOMER_ARTIFACT_REQUEST", json.dumps(client.request))
    monkeypatch.setenv("CUSTOMER_ARTIFACT_LEGACY_INPUTS", '{"enforce_release_gate":true}')
    monkeypatch.setenv("DEPLOYMENT_EXPECTED_IMAGE_DIGEST", IDENTITY["image_digest"])
    monkeypatch.setenv("DEPLOYMENT_EXPECTED_COMMIT_SHA", COMMIT)
    monkeypatch.setenv("DEPLOYMENT_EXPECTED_MIGRATION_HEAD", IDENTITY["migration_head"])
    original = receiver.receive_customer_artifact

    def receive(request, output_dir, **kwargs):
        return original(request, output_dir, **{**kwargs, "client": client, "now": NOW})

    monkeypatch.setattr(receiver, "receive_customer_artifact", receive)
    argv = ["receive", "--output-dir", str(output), "--repository", "customer/platform", "--trusted-workflow-id", "42",
            "--expected-commit-sha", COMMIT, "--tenant-id", "tenant-a", "--target", "production", "--release-batch-id", "customer-batch-224",
            "--trust-directory", str(options["trust_directory_path"]), "--expected-trust-directory-hash", options["expected_trust_directory_hash"],
            "--github-output", str(github_output)]
    if with_summary:
        request_file = output.parent / "customer-artifact-request.json"
        request_file.write_text(json.dumps(client.request) + "\n", encoding="utf-8")
        monkeypatch.setenv("CUSTOMER_ARTIFACT_REQUEST", "must not override the explicit file")
        argv[1:1] = ["--request-file", str(request_file)]
        # The later final-phase check uses the readiness handoff via the environment.
    monkeypatch.setattr(sys, "argv", argv)
    for status, conclusion, state, advice in [
        ("in_progress", None, "pending", "等待同一次尝试成功完成"),
        ("completed", "failure", "completed_without_success", "用成功尝试生成的新接收请求"),
        ("completed", "cancelled", "completed_without_success", "用成功尝试生成的新接收请求"),
        ("completed", {"private-remote-value": True}, "unconfirmed", "无法确认来源尝试状态"),
        ("private-remote-value", "success", "unconfirmed", "无法确认来源尝试状态"),
    ]:
        client.run.update(status=status, conclusion=conclusion)
        client.calls.clear()
        assert receiver.main() == 1
        stdout = capsys.readouterr().out
        result = json.loads(stdout)
        assert result["reason_code"] == "run_not_successful"
        assert result["source_run_state"] == state
        assert result["status"] == "blocked" and result["release_authorized"] is False
        markdown = step_summary.read_text()
        assert advice in markdown
        assert str(output.parent) not in markdown
        assert "private-gh-token" not in markdown and "来源执行：" not in markdown
        assert "private-remote-value" not in markdown + stdout
        assert not output.exists() and not github_output.exists()
        assert client.calls == ["runs/223", "runs/223/attempts/2"]
        step_summary.unlink()

    client.run.update(status="completed", conclusion="success")
    client.run["head_sha"] = "c" * 40
    client.calls.clear()
    assert receiver.main() == 1
    assert json.loads(capsys.readouterr().out)["reason_code"] == "run_commit_mismatch"
    assert "来源运行和本次发布的提交不同" in step_summary.read_text()
    assert "c" * 40 not in step_summary.read_text()
    assert not any(call.startswith("zip/") for call in client.calls)
    assert not output.exists() and not github_output.exists()
    client.run["head_sha"] = COMMIT

    step_summary.unlink()
    client.run["conclusion"] = "success"
    assert receiver.main() == 0
    markdown = step_summary.read_text()
    assert "等待发布复核" in markdown
    assert "来源执行：`gha-223-2`" in markdown
    assert "工件：`customer-evidence-gha-223-2`（ID `224`）" in markdown
    assert "GitHub 创建时间：`2026-10-26T11:30:00+00:00`" in markdown
    assert client.request["archive_sha256"] not in markdown
    assert "已摄取 OIDC、同源工作区、备份恢复" in markdown
    assert ("执行摘要与本次摄取的材料范围及执行编号一致" in markdown) is with_summary
    assert ("工件未附执行摘要" in markdown) is (not with_summary)
    assert ("OIDC配置摘要：与独立批准值一致" in markdown) is with_summary
    assert ("备份恢复配置摘要：仅来源报告，未与独立批准值核对" in markdown) is with_summary
    assert "a" * 64 not in markdown
    assert str(output.parent) not in markdown and "customer-batch-224" not in markdown
    outputs = dict(line.split("=", 1) for line in github_output.read_text().splitlines())
    assert outputs["customer_evidence_dir"] == "_customer-evidence/evidence"
    assert json.loads(outputs["artifact_request"]) == client.request
    assert outputs["trusted_workflow_id"] == "42"
    assert outputs["customer_execution_id"] == "gha-223-2"
    manifest = json.loads((output / "evidence/intake-manifest.json").read_text())
    assert outputs["customer_intake_manifest_hash"] == manifest["manifest_hash"]
    assert outputs.get("customer_runner_summary") == ("_customer-evidence/runner-summary.json" if with_summary else None)
    assert json.loads(outputs["adapter_config_expectations"]) == ({"oidc": "a" * 64} if with_summary else {})
    assert "customer_execution_receipt" not in outputs
    assert "private-gh-token" not in capsys.readouterr().out
    if with_summary:
        monkeypatch.delenv("CUSTOMER_EXPECTED_OIDC_CONFIG_SHA256")
        final_output = output.parent / "final-customer-evidence"
        final_argv = argv[:argv.index("--github-output")]
        del final_argv[1:3]
        final_argv[2] = str(final_output)
        monkeypatch.setenv("CUSTOMER_ARTIFACT_REQUEST", outputs["artifact_request"])
        client.calls.clear()
        monkeypatch.setattr(sys, "argv", [*final_argv, "--frozen-adapter-config-expectations", ""])
        assert receiver.main() == 1
        assert json.loads(capsys.readouterr().out)["reason_code"] == "adapter_config_expectation_invalid"
        assert not client.calls and not final_output.exists()
        monkeypatch.setattr(sys, "argv", [*final_argv, "--frozen-adapter-config-expectations", outputs["adapter_config_expectations"]])
        assert receiver.main() == 0
        assert json.loads(capsys.readouterr().out)["independently_matched_adapter_config_kinds"] == ["oidc"]
    monkeypatch.setenv("CUSTOMER_ARTIFACT_LEGACY_INPUTS", '{"customer_execution_receipt":"old.json"}')
    assert receiver.main() == 1
    assert json.loads(capsys.readouterr().out)["reason_code"] == "mixed_customer_inputs"


@pytest.mark.parametrize(("source", "case", "reason"), [
    ("file", "missing", "request_file_unavailable"),
    ("file", "symlink", "request_file_unavailable"),
    ("file", "fifo", "request_file_unavailable"),
    ("file", "zip", "request_json_invalid"),
    ("file", "wrapper", "request_fields_invalid"),
    ("file", "too_large", "request_too_large"),
    ("env", "too_large", "request_too_large"),
    ("file", "duplicate", "request_duplicate_fields"),
    ("env", "duplicate", "request_duplicate_fields"),
])
def test_cli_rejects_invalid_handoff_before_transport(reception, monkeypatch, capsys, source, case, reason):
    client, output, options = reception
    request_path = output.parent / "private-candidate.json"
    summary_path = output.parent / "summary.md"
    valid = json.dumps(client.request)
    request_json = valid
    if case == "duplicate":
        request_json = '{"artifact_id":"private-value",' + valid[1:]
    elif case == "too_large":
        request_json += " " * 4096
    elif case == "wrapper":
        request_json = json.dumps({"status": "candidate", "request": client.request})
    if source == "file":
        if case == "symlink":
            original = request_path.with_suffix(".original")
            original.write_text(valid, encoding="utf-8")
            request_path.symlink_to(original)
        elif case == "fifo":
            os.mkfifo(request_path)
        elif case == "zip":
            with zipfile.ZipFile(request_path, "w") as archive:
                archive.writestr("customer-artifact-request.json", valid)
        elif case != "missing":
            request_path.write_text(request_json, encoding="utf-8")
    monkeypatch.setenv("CUSTOMER_ARTIFACT_REQUEST", request_json if source == "env" else valid)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_path))
    argv = ["receive", "--output-dir", str(output), "--repository", "customer/platform", "--trusted-workflow-id", "42",
            "--expected-commit-sha", COMMIT, "--tenant-id", "tenant-a", "--target", "production", "--release-batch-id", "customer-batch-224",
            "--trust-directory", str(options["trust_directory_path"]), "--expected-trust-directory-hash", options["expected_trust_directory_hash"]]
    if source == "file":
        argv += ["--request-file", str(request_path)]
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(receiver, "receive_customer_artifact", lambda *a, **kw: pytest.fail("invalid handoff reached the receiver"))
    assert receiver.main() == 1
    stdout = capsys.readouterr().out
    assert json.loads(stdout)["reason_code"] == reason
    markdown = summary_path.read_text()
    assert receiver._RECEPTION_ACTIONS[reason] in markdown
    assert "private-" not in stdout + markdown and not output.exists()


@pytest.mark.parametrize('execution_id', ['gha-223-1', 'gha-222-2'])
def test_declared_manifest_attempt_is_checked_even_without_runner_summary(reception, execution_id):
    client, output, _ = reception
    manifest = json.loads(client.files['evidence/intake-manifest.json'])
    manifest['execution_id'] = execution_id
    manifest['manifest_hash'] = _manifest_hash(manifest)
    client.files['evidence/intake-manifest.json'] = json.dumps(manifest).encode()
    client.repack()
    before = dict(client.files)
    with pytest.raises(receiver.ReceptionError, match='intake_verification_failed'):
        _receive(reception)
    assert not output.exists() and client.files == before


def test_production_reception_requires_manifest_execution_id_without_runner_summary(reception):
    client, output, _ = reception
    manifest = json.loads(client.files["evidence/intake-manifest.json"])
    manifest.pop("execution_id", None)
    manifest["manifest_hash"] = _manifest_hash(manifest)
    client.files["evidence/intake-manifest.json"] = json.dumps(manifest).encode()
    client.repack()
    before = dict(client.files)
    with pytest.raises(receiver.ReceptionError, match="intake_verification_failed"):
        _receive(reception)
    assert not output.exists() and client.files == before


@pytest.mark.parametrize("change", ["invalid-status", "wrong-summary", "unexpected-input", "non-string-kind"])
def test_receiver_rejects_diagnostics_even_with_intact_signed_envelopes(reception, change):
    client, output, _ = reception
    name = "evidence/intake-manifest.json"
    manifest = json.loads(client.files[name])
    if change == "invalid-status":
        manifest["status"] = "invalid"
    elif change == "wrong-summary":
        manifest["accepted"].remove("workspace")
        manifest["required_missing"] = ["workspace"]
    elif change == "unexpected-input":
        manifest["unexpected_files"] = ["unrecognized_input"]
    else:
        manifest["entries"][0]["kind"] = ["oidc"]
    manifest["manifest_hash"] = _manifest_hash(manifest)
    client.files[name] = json.dumps(manifest).encode()
    client.repack()
    with pytest.raises(receiver.ReceptionError, match="intake_verification_failed"):
        _receive(reception)
    assert not output.exists()


def test_downloadable_artifact_with_expired_evidence_is_not_published(reception):
    client, output, options = reception
    # The artifact itself is exactly an hour old; the signed source material
    # was collected earlier and cannot acquire the artifact creation time.
    with pytest.raises(receiver.ReceptionError, match="^intake_evidence_expired$"):
        receiver.receive_customer_artifact(client.request, output, **options, max_age_hours=1)
    assert "zip/224" in client.calls
    assert not output.exists()
    assert not list(output.parent.glob(".customer-artifact-*"))

    summary = receiver.receive_customer_artifact(client.request, output, **options, max_age_hours=2)
    assert summary["status"] == "received" and summary["max_age_hours"] == 2
    assert summary["release_authorized"] is False
    assert json.loads((output / "reception-summary.json").read_text()) == summary


@pytest.mark.parametrize("invalid_hours", [0, 169, True, "1"])
def test_invalid_reception_window_stops_before_contacting_source(reception, invalid_hours):
    client, output, options = reception
    with pytest.raises(receiver.ReceptionError, match="^reception_max_age_invalid$"):
        receiver.receive_customer_artifact(client.request, output, **options, max_age_hours=invalid_hours)
    assert not client.calls
    assert not output.exists()
