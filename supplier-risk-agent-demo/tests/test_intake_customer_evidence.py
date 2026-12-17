from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import ctypes
from datetime import datetime, timezone
import errno
import json
import os
import pytest
from pathlib import Path
import subprocess
import sys
from threading import Barrier

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend.evidence_signing_trust import TRUST_DIRECTORY_SCHEMA_VERSION, directory_hash
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM, public_key_fingerprint
from scripts import intake_customer_evidence as intake_module
from scripts.intake_customer_evidence import _MAX_EVIDENCE_BYTES, _hash_json, _manifest_hash, _publish_directory_exclusive, intake_customer_evidence, validate_intake_manifest
from scripts.pilot_readiness import build_report


@pytest.mark.parametrize("mutation", ["payload", "entry_payload_hash", "version", "expired", "future"])
def test_intake_rechecks_payload_and_envelope_time_after_outer_hashes_change(tmp_path, mutation):
    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source)
    manifest = intake_customer_evidence(source, output, target="production", source="synthetic-test", commit_sha="tested-commit",
                                       strict=True, generated_at="2026-10-05T12:00:00Z")
    path = output / "oidc-e2e.json"
    envelope = json.loads(path.read_text())
    entry = next(item for item in manifest["entries"] if item["kind"] == "oidc")
    if mutation == "payload":
        envelope["payload"]["test_run_id"] = "replacement"
    elif mutation == "entry_payload_hash":
        entry["payload_hash"] = "0" * 64
    elif mutation == "version":
        envelope["envelope_version"] = "unsupported"
    else:
        envelope["provenance"]["generated_at"] = "2020-01-01T00:00:00Z" if mutation == "expired" else "2099-01-01T00:00:00Z"
    path.write_text(json.dumps(envelope))
    entry["envelope_hash"] = _hash_json(envelope)
    manifest["manifest_hash"] = _manifest_hash(manifest)
    valid, failures = validate_intake_manifest(manifest, output, target="production", now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc))
    assert not valid
    assert failures


@pytest.mark.parametrize("name,check", [("oidc-e2e", "login"), ("backup-restore", "restore_completed")])
@pytest.mark.parametrize("phase", ["raw", "envelope"])
def test_ambiguous_checks_never_enter_release_evidence(tmp_path, name, check, phase):
    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source)

    def duplicate(path):
        raw = path.read_text()
        key = json.dumps(check)
        assert raw.count(key) == 1
        path.write_text(raw.replace(key, f'{key}: "failed", {key}'))

    if phase == "raw":
        duplicate(source / f"{name}.payload.json")
    manifest = intake_customer_evidence(source, output, target="production", source="synthetic-test",
                                        commit_sha="tested-commit", strict=True, generated_at="2026-10-05T12:00:00Z")
    path = output / f"{name}.json"
    if phase == "raw":
        assert manifest["status"] == "invalid"
        assert not path.exists()
    else:
        assert manifest["status"] == "accepted"
        duplicate(path)
        valid, failures = validate_intake_manifest(manifest, output, target="production",
                                                   now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc))
        assert not valid and failures


def oidc_payload() -> dict:
    return {
        "schema_version": "oidc-e2e-evidence-v1",
        "passed": True,
        "environment": "customer-sandbox",
        "test_run_id": "oidc-run-001",
        "checks": {
            "login": "passed",
            "pkce_callback": "passed",
            "token_refresh": "passed",
            "logout": "passed",
            "role_matrix": "passed",
            "tenant_isolation": "passed",
        },
    }


def backup_payload() -> dict:
    return {
        "schema_version": "backup-restore-evidence-v1",
        "passed": True,
        "environment": "customer-sandbox",
        "backup_reference": "backup-run-001",
        "restore_reference": "restore-run-001",
        "restore_target": {"host": "db.internal", "database": "risk", "schema": "public"},
        "restore_observation": {"migration_head": "20261001_0118", "decision_smoke_reference": "smoke-001"},
        "checks": {
            "backup_created": "passed",
            "checksum_verified": "passed",
            "restore_completed": "passed",
            "migration_head_verified": "passed",
            "decision_smoke": "passed",
        },
    }


def workspace_payload(*, target: str = "production") -> dict:
    return {
        "schema_version": "running-workspace-smoke-v1",
        "target": target,
        "observed_at": "2026-10-05T11:55:00Z",
        "status": "passed",
        "passed": True,
        "endpoint_host": "risk.customer.example",
        "transport": "https",
        "read_only": True,
        "tenant_id": "tenant-a",
        "client_id": "platform-console",
        "runtime": {
            "environment": "production" if target == "production" else "staging",
            "auth_mode": "oidc",
            "database_dialect": "postgresql",
            "migration_at_head": True,
        },
        "checks": {
            "transport": "passed",
            "health": "passed",
            "auth": "passed",
            "runtime": "passed",
            "counterparties": "passed",
            "decision_contract": "passed",
        },
    }


def write_payloads(path: Path, *, backup: bool = True, workspace: bool = True, target: str = "production",
                   execution_id: str | None = None, tenant_id: str | None = None) -> None:
    path.mkdir()
    oidc = oidc_payload()
    if execution_id is not None:
        oidc["test_run_id"] = execution_id
    if tenant_id is not None:
        oidc["tenant_id"] = tenant_id
    (path / "oidc-e2e.payload.json").write_text(json.dumps(oidc), encoding="utf-8")
    if backup:
        backup_data = backup_payload()
        if execution_id is not None:
            backup_data["execution_id"] = execution_id
        if tenant_id is not None:
            backup_data["tenant_id"] = tenant_id
        (path / "backup-restore.payload.json").write_text(json.dumps(backup_data), encoding="utf-8")
    if workspace:
        (path / "workspace-smoke.payload.json").write_text(json.dumps(workspace_payload(target=target)), encoding="utf-8")


def test_intake_cli_executes_real_production_contract_and_publishes_manifest(tmp_path):
    """Exercise the delivery command, not only its Python helper API."""
    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source, execution_id="execution-499", tenant_id="tenant-a")
    private_key, directory = _trusted_directory()
    from backend.evidence_signing_trust import directory_hash
    directory["keys"][0]["not_before"] = "2020-01-01T00:00:00Z"
    directory["keys"][0]["not_after"] = "2099-01-01T00:00:00Z"
    directory["directory_hash"] = directory_hash(directory)
    env = {
        **os.environ,
        "EVIDENCE_ED25519_PRIVATE_KEY": private_key,
        "EVIDENCE_SIGNING_KEY_ID": "intake-test-key",
        "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
    }
    result = subprocess.run(
        [sys.executable, "-m", "scripts.intake_customer_evidence", "--input-dir", str(source),
         "--output-dir", str(output), "--target", "production", "--source", "customer-sandbox",
         "--commit-sha", "tested-commit", "--tenant-id", "tenant-a", "--release-batch-id", "batch-499",
         "--execution-id", "execution-499", "--strict", "--generated-at", "2026-10-05T12:00:00Z"],
        cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    response = json.loads(result.stdout)
    assert response["intake"] == "accepted"
    manifest = json.loads((output / "intake-manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "accepted"
    assert manifest["tenant_id"] == "tenant-a"
    assert manifest["release_batch_id"] == "batch-499"
    valid, failures = validate_intake_manifest(
        manifest, output, target="production", expected_tenant_id="tenant-a",
        expected_release_batch_id="batch-499", expected_execution_id="execution-499",
        expected_commit_sha="tested-commit", trusted_directory=directory,
        require_trusted_signature=True, now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
    )
    assert valid, failures
    assert sorted(path.name for path in output.iterdir()) == [
        "backup-restore.json", "intake-manifest.json", "oidc-e2e.json", "workspace-smoke.json"
    ]
    assert str(private_key) not in result.stdout


@pytest.mark.parametrize("backup_execution_id", [None, "previous-attempt"])
def test_intake_rejects_unbound_backup_before_signing(tmp_path, backup_execution_id):
    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source, execution_id="current-attempt", tenant_id="tenant-a")
    path = source / "backup-restore.payload.json"
    payload = json.loads(path.read_text())
    if backup_execution_id is None:
        payload.pop("execution_id")
    else:
        payload["execution_id"] = backup_execution_id
    path.write_text(json.dumps(payload))
    manifest = intake_customer_evidence(
        source, output, target="production", source="synthetic", commit_sha="tested-commit",
        tenant_id="tenant-a", execution_id="current-attempt", strict=True,
    )
    backup_entry = next(entry for entry in manifest["entries"] if entry["kind"] == "backup")
    assert manifest["status"] == "invalid"
    assert backup_entry["errors"] == ["backup execution_id 与执行编号不一致"]
    assert not (output / "backup-restore.json").exists()


@pytest.mark.parametrize("problem,status,expected_diagnostics", [
    ("missing_backup", "incomplete", [("intake_inputs_missing", ["backup"])]),
    ("invalid_backup", "invalid", [("intake_inputs_invalid", ["backup"])]),
    ("unexpected_file", "invalid", [("intake_unrecognized_input", None)]),
    ("multiple", "invalid", [("intake_inputs_missing", ["backup"]), ("intake_unrecognized_input", None)]),
])
def test_production_cli_failure_publishes_only_diagnostics_without_explicit_strict(tmp_path, problem, status, expected_diagnostics):
    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source, backup=problem not in {"missing_backup", "multiple"}, execution_id="run-incomplete")
    if problem == "invalid_backup":
        (source / "backup-restore.payload.json").write_text("{}", encoding="utf-8")
    elif problem in {"unexpected_file", "multiple"}:
        (source / "private-file-name.txt").write_text("private-content", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "scripts.intake_customer_evidence", "--input-dir", str(source),
         "--output-dir", str(output), "--target", "production",
         "--release-batch-id", "batch-incomplete", "--execution-id", "run-incomplete"],
        cwd=Path(__file__).resolve().parents[1], env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    response = json.loads(result.stdout)
    assert response["intake"] == status
    assert [(entry["reason_code"], entry.get("kinds")) for entry in response["diagnostics"]] == expected_diagnostics
    assert all(entry["action"] for entry in response["diagnostics"])
    assert "private-file-name" not in result.stdout and "private-content" not in result.stdout
    assert {p.name for p in output.iterdir()} == {"intake-manifest.json"}
    manifest = json.loads((output / "intake-manifest.json").read_text(encoding="utf-8"))
    assert manifest["strict"] is True
    assert manifest["status"] == status


def _trusted_directory() -> tuple[str, dict]:
    private = Ed25519PrivateKey.generate()
    private_bytes = private.private_bytes_raw()
    public_key = base64.b64encode(private.public_key().public_bytes_raw()).decode("ascii")
    entry = {
        "key_id": "intake-test-key",
        "algorithm": ED25519_SIGNATURE_ALGORITHM,
        "public_key": public_key,
        "public_key_fingerprint": public_key_fingerprint(public_key),
        "status": "active",
        "not_before": "2026-01-01T00:00:00Z",
        "not_after": "2026-12-31T00:00:00Z",
    }
    directory = {
        "schema_version": TRUST_DIRECTORY_SCHEMA_VERSION,
        "directory_id": "intake-test-directory",
        "issuer": "pytest",
        "published_at": "2026-10-01T00:00:00Z",
        "keys": [entry],
    }
    directory["directory_hash"] = directory_hash(directory)
    return base64.b64encode(private_bytes).decode("ascii"), directory


def test_batch_intake_projects_extra_data_before_signing(tmp_path):
    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source)
    path = source / "backup-restore.payload.json"
    payload = json.loads(path.read_text())
    payload["customer_details"] = "private-business-data"
    payload["restore_target"]["extra"] = "private-target-data"
    payload["restore_observation"].update(restore_verification_elapsed_ms=2650, private_diagnostic="private-restore-data")
    payload["checks"]["extra"] = "private-check-data"
    path.write_text(json.dumps(payload))
    private_key, directory = _trusted_directory()
    manifest = intake_customer_evidence(source, output, target="production", source="synthetic-test", commit_sha="tested-commit",
        signing_private_key=private_key, signing_key_id="intake-test-key", strict=True, generated_at="2026-10-05T12:00:00Z")
    envelope = json.loads((output / "backup-restore.json").read_text())
    assert "private-" not in json.dumps(envelope)
    assert envelope["payload"]["restore_target"] == backup_payload()["restore_target"]
    assert envelope["payload"]["restore_observation"] == {
        **backup_payload()["restore_observation"], "restore_verification_elapsed_ms": 2650,
    }
    assert envelope["payload"]["checks"] == backup_payload()["checks"]
    valid, failures = validate_intake_manifest(manifest, output, target="production", trusted_directory=directory,
        require_trusted_signature=True, now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc))
    assert valid, failures


@pytest.mark.parametrize("kind,filename", [("oidc", "oidc-e2e"), ("backup", "backup-restore"), ("workspace", "workspace-smoke")])
def test_batch_intake_does_not_drop_scope_override_and_sign_remaining_success(tmp_path, kind, filename):
    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source)
    path = source / f"{filename}.payload.json"
    payload = json.loads(path.read_text())
    payload["evidence_scope"] = "local-synthetic-rehearsal"
    path.write_text(json.dumps(payload))
    original = path.read_bytes()
    manifest = intake_customer_evidence(source, output, target="production", source="synthetic-test", commit_sha="tested-commit", strict=True)
    assert kind in manifest["required_invalid"]
    assert not (output / f"{filename}.json").exists()
    assert path.read_bytes() == original


def test_batch_intake_checks_full_input_before_projection(tmp_path):
    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source)
    path = source / "backup-restore.payload.json"
    payload = json.loads(path.read_text())
    payload["password"] = "must-not-be-signed"
    path.write_text(json.dumps(payload))
    manifest = intake_customer_evidence(source, output, target="production", source="synthetic-test", commit_sha="tested-commit", strict=True)
    assert "backup" in manifest["required_invalid"]
    assert not (output / "backup-restore.json").exists()


def test_batch_manifest_never_echoes_untrusted_names(tmp_path):
    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source)
    path = source / "backup-restore.payload.json"
    payload = json.loads(path.read_text())
    payload["password-private-field"] = "private-value"
    path.write_text(json.dumps(payload))
    (source / "private-client-name.log").write_text("private-content")
    manifest = intake_customer_evidence(source, output, target="production", source="synthetic-test", commit_sha="tested-commit", strict=True)
    rendered = json.dumps(manifest, ensure_ascii=False)
    assert manifest["unexpected_files"] == ["unrecognized_input"]
    assert "backup" in manifest["required_invalid"]
    for value in ("private-field", "private-value", "private-client-name", "private-content"):
        assert value not in rendered


@pytest.mark.parametrize("mixed", [False, True])
def test_static_check_is_classified_without_reading_it_or_publishing_envelopes(tmp_path, mixed):
    from scripts.intake_customer_evidence import intake_diagnostics
    from scripts.pilot_implementation_brief import build_brief

    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source)
    (source / "runner-static-check.json").symlink_to(tmp_path / "private-missing-target")
    if mixed:
        (source / "private-additional-name.txt").write_text("private-content")
    scope = dict(tenant_id="tenant", release_batch_id="batch", execution_id="execution", commit_sha="tested-commit")
    manifest = intake_customer_evidence(source, output, target="pilot", source="synthetic", **scope)
    assert manifest["status"] == "invalid"
    assert manifest["unexpected_files"] == (["static_check_report", "unrecognized_input"] if mixed else ["static_check_report"])
    assert {path.name for path in output.iterdir()} == {"intake-manifest.json"}
    message = intake_diagnostics(manifest)[-1]
    assert message["reason_code"] == "intake_static_check_input"
    assert "静态预检报告只用于实施简报" in message["action"]
    brief = build_brief(target="pilot", regression_path=None, preflight_path=None,
                        intake_manifest_path=output / "intake-manifest.json", intake_scope=scope)
    assert message["action"] in brief
    assert "private-" not in brief + json.dumps(manifest)


@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize("extra", ["report", "directory", "dangling_symlink"])
def test_unrecognized_entries_never_publish_envelopes(tmp_path, strict, extra):
    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source)
    unknown = source / "private-local-rehearsal"
    if extra == "report":
        unknown.write_text(json.dumps({"evidence_scope": "local-postgres-synthetic-browser", "status": "passed"}))
    elif extra == "directory":
        unknown.mkdir()
    else:
        unknown.symlink_to(source / "not-present")
    manifest = intake_customer_evidence(source, output, target="pilot", source="synthetic-test",
                                       commit_sha="tested-commit", strict=strict)
    assert manifest["status"] == "invalid"
    assert manifest["unexpected_files"] == ["unrecognized_input"]
    assert {p.name for p in output.iterdir()} == {"intake-manifest.json"}
    assert unknown.name not in json.dumps(manifest)


def test_batch_intake_rejects_oversized_payload(tmp_path):
    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source)
    (source / "backup-restore.payload.json").write_bytes(b" " * (_MAX_EVIDENCE_BYTES + 1))
    manifest = intake_customer_evidence(source, output, target="production", source="synthetic-test", commit_sha="tested-commit", strict=True)
    assert "backup" in manifest["required_invalid"]
    assert not (output / "backup-restore.json").exists()


def test_manifest_validation_rejects_oversized_envelope(tmp_path):
    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source)
    manifest = intake_customer_evidence(source, output, target="production", source="synthetic-test", commit_sha="tested-commit",
        strict=True, generated_at="2026-10-05T12:00:00Z")
    (output / "backup-restore.json").write_bytes(b" " * (_MAX_EVIDENCE_BYTES + 1))
    valid, failures = validate_intake_manifest(manifest, output, target="production", now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc))
    assert not valid
    assert any("envelope 无法读取" in failure for failure in failures)


def test_batch_intake_preserves_dangling_output_symlink(tmp_path):
    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source)
    output.symlink_to(tmp_path / "missing")
    with pytest.raises(ValueError, match="拒绝覆盖"):
        intake_customer_evidence(source, output, target="production", source="synthetic-test", commit_sha="tested-commit", strict=True)
    assert output.is_symlink()


@pytest.mark.parametrize("target_type", ["empty_directory", "file", "dangling_symlink"])
def test_exclusive_publication_preserves_existing_targets(tmp_path, target_type):
    staging, target = tmp_path / "staging", tmp_path / "target"
    staging.mkdir()
    (staging / "evidence.json").write_text("new")
    if target_type == "empty_directory":
        target.mkdir()
    elif target_type == "file":
        target.write_text("original")
    else:
        target.symlink_to(tmp_path / "missing")
    with pytest.raises(OSError):
        _publish_directory_exclusive(staging, target)
    assert (staging / "evidence.json").read_text() == "new"
    if target_type == "empty_directory":
        assert target.is_dir() and not list(target.iterdir())
    elif target_type == "file":
        assert target.read_text() == "original"
    else:
        assert target.is_symlink()


def test_exclusive_publication_only_one_concurrent_winner(tmp_path):
    target, barrier = tmp_path / "target", Barrier(2)
    sources = [tmp_path / "first", tmp_path / "second"]
    for index, source in enumerate(sources):
        source.mkdir()
        (source / "marker").write_text(str(index))
    def publish(source):
        barrier.wait(timeout=5)
        try:
            _publish_directory_exclusive(source, target)
            return True
        except OSError:
            return False
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(publish, sources))
    assert sorted(results) == [False, True]
    winner = results.index(True)
    assert (target / "marker").read_text() == str(winner)
    assert (sources[1 - winner] / "marker").read_text() == str(1 - winner)


def test_batch_intake_preserves_competing_output_created_at_publish(tmp_path, monkeypatch):
    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source)
    def competing_publish(staging, destination):
        destination.mkdir()
        (destination / "marker").write_text("other task")
        _publish_directory_exclusive(staging, destination)
    monkeypatch.setattr(intake_module, "_publish_directory_exclusive", competing_publish)
    with pytest.raises(OSError):
        intake_customer_evidence(source, output, target="production", source="synthetic-test", commit_sha="tested-commit", strict=True)
    assert (output / "marker").read_text() == "other task"
    assert not (output / "intake-manifest.json").exists()


def test_exclusive_publication_fails_closed_on_unsupported_platform(tmp_path, monkeypatch):
    source = tmp_path / "staging"
    source.mkdir()
    with monkeypatch.context() as context:
        context.setattr(intake_module.sys, "platform", "unsupported")
        with pytest.raises(OSError):
            _publish_directory_exclusive(source, tmp_path / "target")
    assert source.is_dir()
    assert not (tmp_path / "target").exists()


@pytest.mark.parametrize("error,reason", [(0, None), (errno.EEXIST, "publication_target_exists"),
                                          (errno.ENOSYS, "publication_not_supported"), (errno.EACCES, "publication_io_failed")])
def test_linux_publication_arguments_and_safe_failures(tmp_path, monkeypatch, error, reason):
    calls = []
    class FakeRename:
        def __call__(self, *arguments):
            calls.append(arguments)
            ctypes.set_errno(error)
            return -1 if error else 0
    class FakeLibc:
        renameat2 = FakeRename()
    with monkeypatch.context() as context:
        context.setattr(intake_module.sys, "platform", "linux")
        context.setattr(intake_module.ctypes, "CDLL", lambda *args, **kwargs: FakeLibc())
        if error:
            with pytest.raises(intake_module.AtomicPublicationError) as exc:
                _publish_directory_exclusive(tmp_path / "staging", tmp_path / "target")
            assert exc.value.reason_code == reason
            assert str(tmp_path) not in str(exc.value)
        else:
            _publish_directory_exclusive(tmp_path / "staging", tmp_path / "target")
    assert calls == [(-100, bytes(tmp_path / "staging"), -100, bytes(tmp_path / "target"), 1)]


def test_intake_cli_reports_exclusive_publication_conflict(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["intake_customer_evidence", "--input-dir", str(tmp_path / "source"),
                                     "--output-dir", str(tmp_path / "target")])
    def fail(*args, **kwargs):
        raise intake_module.AtomicPublicationError(errno.EEXIST)
    monkeypatch.setattr(intake_module, "intake_customer_evidence", fail)
    assert intake_module.main() == 2
    stdout = capsys.readouterr().out
    assert json.loads(stdout)["reason_code"] == "publication_target_exists"
    assert str(tmp_path) not in stdout


def test_validate_intake_manifest_rechecks_trusted_envelope_signature(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source)
    private_key, directory = _trusted_directory()
    manifest = intake_customer_evidence(
        source,
        output,
        target="production",
        source="customer-sandbox",
        commit_sha="tested-commit",
        signing_private_key=private_key,
        signing_key_id="intake-test-key",
        strict=True,
        generated_at="2026-10-05T12:00:00Z",
    )
    valid, failures = validate_intake_manifest(
        manifest,
        output,
        target="production",
        trusted_directory=directory,
        require_trusted_signature=True,
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
    )
    assert valid, failures

    envelope_path = output / "oidc-e2e.json"
    envelope = json.loads(envelope_path.read_text(encoding="utf-8"))
    envelope["signature"]["value"] = "tampered"
    envelope_path.write_text(json.dumps(envelope), encoding="utf-8")
    valid, failures = validate_intake_manifest(
        manifest,
        output,
        target="production",
        trusted_directory=directory,
        require_trusted_signature=True,
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
    )
    assert not valid
    assert any("数字签名校验失败" in failure for failure in failures)


def test_production_intake_validation_requires_trusted_directory_signature(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source)
    manifest = intake_customer_evidence(
        source,
        output,
        target="production",
        source="customer-sandbox",
        commit_sha="tested-commit",
        strict=True,
        generated_at="2026-10-05T12:00:00Z",
    )
    valid, failures = validate_intake_manifest(
        manifest,
        output,
        target="production",
        require_trusted_signature=True,
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
    )
    assert not valid
    assert any("受信签名目录" in failure for failure in failures)


def test_production_intake_writes_three_envelopes_and_hash_only_manifest(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source)
    manifest = intake_customer_evidence(
        source,
        output,
        target="production",
        source="customer-sandbox",
        commit_sha="tested-commit",
        workflow_run="run-42",
        strict=True,
        generated_at="2026-10-05T12:00:00Z",
    )
    assert manifest["status"] == "accepted"
    assert set(manifest["accepted"]) == {"oidc", "backup", "workspace"}
    assert (output / "oidc-e2e.json").is_file()
    assert (output / "backup-restore.json").is_file()
    assert (output / "workspace-smoke.json").is_file()
    manifest_text = (output / "intake-manifest.json").read_text(encoding="utf-8")
    assert "customer-sandbox" in manifest_text
    assert "token_refresh" not in manifest_text
    assert '"payload"' not in manifest_text


def test_intake_binds_tenant_to_manifest_and_envelope_provenance(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source)
    for filename in ("oidc-e2e.payload.json", "backup-restore.payload.json", "workspace-smoke.payload.json"):
        payload_path = source / filename
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        payload["tenant_id"] = "tenant-a"
        payload_path.write_text(json.dumps(payload), encoding="utf-8")
    manifest = intake_customer_evidence(
        source,
        output,
        target="production",
        source="customer-sandbox",
        commit_sha="tested-commit",
        tenant_id="tenant-a",
        strict=True,
        generated_at="2026-10-05T12:00:00Z",
    )
    assert manifest["tenant_id"] == "tenant-a"
    envelope = json.loads((output / "oidc-e2e.json").read_text(encoding="utf-8"))
    assert envelope["provenance"]["tenant_id"] == "tenant-a"
    valid, failures = validate_intake_manifest(
        manifest,
        output,
        target="production",
        expected_tenant_id="tenant-a",
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
    )
    assert valid, failures
    valid, failures = validate_intake_manifest(
        manifest,
        output,
        target="production",
        expected_tenant_id="tenant-b",
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
    )
    assert not valid
    assert any("tenant_id" in failure for failure in failures)


def test_intake_binds_and_validates_release_batch_id(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source)
    manifest = intake_customer_evidence(
        source,
        output,
        target="production",
        source="customer-sandbox",
        commit_sha="tested-commit",
        release_batch_id="run-123",
        strict=True,
        generated_at="2026-10-05T12:00:00Z",
    )
    assert manifest["release_batch_id"] == "run-123"
    envelope = json.loads((output / "oidc-e2e.json").read_text(encoding="utf-8"))
    assert envelope["provenance"]["release_batch_id"] == "run-123"
    valid, failures = validate_intake_manifest(
        manifest,
        output,
        target="production",
        expected_release_batch_id="run-123",
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
    )
    assert valid, failures
    valid, failures = validate_intake_manifest(
        manifest,
        output,
        target="production",
        expected_release_batch_id="run-456",
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
    )
    assert not valid
    assert any("release_batch_id" in failure for failure in failures)


def test_validate_intake_manifest_rejects_manifest_batch_drift_without_external_expectation(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source, target="pilot")
    manifest = intake_customer_evidence(
        source,
        output,
        target="pilot",
        source="customer-sandbox",
        commit_sha="tested-commit",
        release_batch_id="run-123",
        strict=True,
        generated_at="2026-10-05T12:00:00Z",
    )
    # A manifest hash alone is not enough: the batch must also agree with
    # every envelope provenance value in the directory.
    manifest["release_batch_id"] = "run-456"
    manifest["manifest_hash"] = _manifest_hash(manifest)
    valid, failures = validate_intake_manifest(
        manifest,
        output,
        target="pilot",
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
    )
    assert not valid
    assert any("envelope release_batch_id 与 intake manifest 不一致" in failure for failure in failures)


def test_intake_rejects_unsafe_or_missing_customer_payload_tenant(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source, target="pilot")
    manifest = intake_customer_evidence(
        source,
        output,
        target="pilot",
        source="customer-sandbox",
        commit_sha="tested-commit",
        tenant_id="tenant-a",
        strict=True,
        generated_at="2026-10-05T12:00:00Z",
    )
    assert manifest["status"] == "invalid"
    assert "oidc" in manifest["required_invalid"]
    assert not (output / "oidc-e2e.json").exists()


@pytest.mark.parametrize("field", ["environment", "test_run_id"])
def test_strict_intake_does_not_publish_oidc_with_non_reference_fields(tmp_path, field):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source, target="pilot")
    path = source / "oidc-e2e.payload.json"
    payload = json.loads(path.read_text())
    payload[field] = "https://private.example/oidc"
    path.write_text(json.dumps(payload))
    manifest = intake_customer_evidence(
        source, output, target="pilot", source="customer-sandbox", commit_sha="tested-commit",
        strict=True, generated_at="2026-10-05T12:00:00Z",
    )
    assert manifest["status"] == "invalid" and "oidc" in manifest["required_invalid"]
    assert field in next(item for item in manifest["entries"] if item["kind"] == "oidc")["errors"][0]
    assert "private.example" not in json.dumps(manifest)
    assert {item.name for item in output.iterdir()} == {"intake-manifest.json"}


@pytest.mark.parametrize("target", ["pilot", "production"])
def test_strict_intake_withholds_backup_with_unredacted_reference(tmp_path, target):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source, target=target, tenant_id="tenant-a", execution_id="run-001")
    path = source / "backup-restore.payload.json"
    payload = json.loads(path.read_text())
    payload["backup_reference"] = "https://private.example/backup"
    path.write_text(json.dumps(payload))
    manifest = intake_customer_evidence(
        source, output, target=target, source="customer-sandbox", commit_sha="tested-commit",
        tenant_id="tenant-a", execution_id="run-001", strict=True, generated_at="2026-10-05T12:00:00Z",
    )
    entry = next(item for item in manifest["entries"] if item["kind"] == "backup")
    assert entry["status"] == "invalid"
    assert "backup_reference" in entry["errors"][0]
    assert "private.example" not in json.dumps(manifest)
    assert not (output / "backup-restore.json").exists()
    if target == "production":
        assert {item.name for item in output.iterdir()} == {"intake-manifest.json"}


def test_strict_intake_is_all_or_nothing_when_backup_is_missing(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source, backup=False)
    manifest = intake_customer_evidence(
        source,
        output,
        target="production",
        source="customer-sandbox",
        commit_sha="tested-commit",
        strict=True,
        generated_at="2026-10-05T12:00:00Z",
    )
    assert manifest["status"] == "incomplete"
    assert manifest["required_missing"] == ["backup"]
    assert not (output / "oidc-e2e.json").exists()
    assert (output / "intake-manifest.json").is_file()


def test_pilot_intake_can_warn_on_missing_optional_backup_and_reject_extras(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source, backup=False, target="pilot")
    manifest = intake_customer_evidence(
        source,
        output,
        target="pilot",
        source="customer-sandbox",
        commit_sha="tested-commit",
        strict=False,
        generated_at="2026-10-05T12:00:00Z",
    )
    assert manifest["status"] == "accepted_with_warnings"
    assert manifest["missing"] == ["backup"]
    assert (output / "oidc-e2e.json").is_file()

    source_with_extra = tmp_path / "source-extra"
    write_payloads(source_with_extra, target="pilot")
    (source_with_extra / "debug.log").write_text("not evidence", encoding="utf-8")
    extra_output = tmp_path / "extra-output"
    extra_manifest = intake_customer_evidence(
        source_with_extra,
        extra_output,
        target="pilot",
        source="customer-sandbox",
        commit_sha="tested-commit",
        strict=True,
        generated_at="2026-10-05T12:00:00Z",
    )
    assert extra_manifest["status"] == "invalid"
    assert extra_manifest["unexpected_files"] == ["unrecognized_input"]
    assert not (extra_output / "oidc-e2e.json").exists()


def test_non_strict_pilot_quarantines_invalid_backup_but_accepts_required_evidence(tmp_path):
    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source, target="pilot")
    path = source / "backup-restore.payload.json"
    payload = json.loads(path.read_text())
    payload["backup_reference"] = "private/backup"
    path.write_text(json.dumps(payload))
    manifest = intake_customer_evidence(
        source, output, target="pilot", source="customer-sandbox", commit_sha="tested-commit",
        strict=False, generated_at="2026-10-05T12:00:00Z",
    )
    assert manifest["status"] == "accepted_with_warnings"
    assert set(manifest["accepted"]) == {"oidc", "workspace"}
    assert manifest["invalid"] == ["backup"]
    assert not (output / "backup-restore.json").exists()
    ok, errors = validate_intake_manifest(
        manifest, output, target="pilot", now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
    )
    assert ok, errors


def test_strict_pilot_requires_workspace_and_rejects_target_drift_atomically(tmp_path):
    missing_source = tmp_path / "missing-source"
    missing_output = tmp_path / "missing-output"
    write_payloads(missing_source, backup=False, workspace=False, target="pilot")
    missing = intake_customer_evidence(
        missing_source,
        missing_output,
        target="pilot",
        source="customer-sandbox",
        commit_sha="tested-commit",
        strict=True,
        generated_at="2026-10-05T12:00:00Z",
    )
    assert missing["required_missing"] == ["workspace"]
    assert not (missing_output / "oidc-e2e.json").exists()

    drift_source = tmp_path / "drift-source"
    drift_output = tmp_path / "drift-output"
    write_payloads(drift_source, backup=False, target="production")
    drifted = intake_customer_evidence(
        drift_source,
        drift_output,
        target="pilot",
        source="customer-sandbox",
        commit_sha="tested-commit",
        strict=True,
        generated_at="2026-10-05T12:00:00Z",
    )
    assert drifted["required_invalid"] == ["workspace"]
    assert not (drift_output / "oidc-e2e.json").exists()


def test_intake_refuses_to_overwrite_existing_output(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source)
    output.mkdir()
    (output / "existing.json").write_text("{}", encoding="utf-8")
    try:
        intake_customer_evidence(
            source,
            output,
            target="production",
            source="customer-sandbox",
            commit_sha="tested-commit",
        )
    except ValueError as exc:
        assert "拒绝覆盖" in str(exc)
    else:
        raise AssertionError("expected existing output directory to be rejected")


def test_readiness_can_verify_intake_manifest_and_detect_envelope_tampering(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source)
    intake_customer_evidence(
        source,
        output,
        target="production",
        source="customer-sandbox",
        commit_sha="tested-commit",
        strict=True,
        generated_at="2026-10-05T12:00:00Z",
    )
    manifest = json.loads((output / "intake-manifest.json").read_text(encoding="utf-8"))
    valid, failures = validate_intake_manifest(
        manifest,
        output,
        target="production",
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
    )
    assert valid is True
    assert failures == []
    report = build_report(
        output,
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
        intake_manifest=output / "intake-manifest.json",
        intake_target="production",
    )
    assert report["intake"]["status"] == "passed"

    envelope = json.loads((output / "oidc-e2e.json").read_text(encoding="utf-8"))
    envelope["payload_hash"] = "0" * 64
    (output / "oidc-e2e.json").write_text(json.dumps(envelope), encoding="utf-8")
    tampered_report = build_report(
        output,
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
        intake_manifest=output / "intake-manifest.json",
        intake_target="production",
    )
    assert tampered_report["intake"]["status"] == "invalid"
    assert any("hash" in failure for failure in tampered_report["intake"]["failures"])


def test_intake_manifest_binds_backup_restore_target_identity(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source)
    intake_customer_evidence(
        source,
        output,
        target="production",
        source="customer-sandbox",
        commit_sha="tested-commit",
        strict=True,
        generated_at="2026-10-05T12:00:00Z",
    )
    manifest = json.loads((output / "intake-manifest.json").read_text(encoding="utf-8"))
    valid, failures = validate_intake_manifest(
        manifest,
        output,
        target="production",
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
        expected_backup_target_identity_hash=manifest["entries"][1]["target_identity_hash"],
    )
    assert valid is True
    assert failures == []
    valid, failures = validate_intake_manifest(
        manifest,
        output,
        target="production",
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
        expected_backup_target_identity_hash="0" * 64,
    )
    assert valid is False
    assert any("期望环境" in failure for failure in failures)


def test_intake_recomputes_backup_target_hash_from_envelope_payload(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source)
    intake_customer_evidence(
        source,
        output,
        target="production",
        source="customer-sandbox",
        commit_sha="tested-commit",
        strict=True,
        generated_at="2026-10-05T12:00:00Z",
    )
    manifest_path = output / "intake-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    backup_entry = next(entry for entry in manifest["entries"] if entry["kind"] == "backup")
    backup_entry["target_identity_hash"] = "0" * 64
    manifest["manifest_hash"] = _manifest_hash(manifest)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    valid, failures = validate_intake_manifest(
        manifest,
        output,
        target="production",
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
        expected_backup_target_identity_hash="0" * 64,
    )
    assert valid is False
    assert any("envelope payload" in failure for failure in failures)


def test_intake_binds_expected_backup_migration_head(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source)
    intake_customer_evidence(source, output, target="production", source="customer-sandbox", commit_sha="tested-commit", strict=True, generated_at="2026-10-05T12:00:00Z")
    manifest = json.loads((output / "intake-manifest.json").read_text(encoding="utf-8"))
    valid, failures = validate_intake_manifest(
        manifest,
        output,
        target="production",
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
        expected_backup_migration_head="20261001_0118",
    )
    assert valid is True
    assert failures == []
    valid, failures = validate_intake_manifest(
        manifest,
        output,
        target="production",
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
        expected_backup_migration_head="wrong-head",
    )
    assert valid is False
    assert any("migration head" in failure for failure in failures)


def test_intake_rejects_envelope_provenance_commit_mismatch(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    write_payloads(source)
    intake_customer_evidence(
        source,
        output,
        target="production",
        source="customer-sandbox",
        commit_sha="tested-commit",
        strict=True,
        generated_at="2026-10-05T12:00:00Z",
    )
    manifest_path = output / "intake-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    envelope_path = output / "oidc-e2e.json"
    envelope = json.loads(envelope_path.read_text(encoding="utf-8"))
    envelope["provenance"]["commit_sha"] = "other-commit"
    envelope_path.write_text(json.dumps(envelope), encoding="utf-8")
    entry = next(item for item in manifest["entries"] if item["kind"] == "oidc")
    entry["envelope_hash"] = _hash_json(envelope)
    manifest["manifest_hash"] = _manifest_hash(manifest)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    valid, failures = validate_intake_manifest(
        manifest,
        output,
        target="production",
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
    )

    assert valid is False
    assert any("provenance" in failure for failure in failures)


@pytest.mark.parametrize("batch,attempt,missing", [
    (None, None, ["release_batch_id", "execution_id"]),
    ("batch-576", " ", ["execution_id"]),
    (None, "attempt-576", ["release_batch_id"]),
])
def test_production_cli_rejects_missing_scope_before_publishing(tmp_path, batch, attempt, missing):
    source, output = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source, execution_id="attempt-576")
    env = {key: value for key, value in os.environ.items()
           if key not in {"RELEASE_BATCH_ID", "CUSTOMER_EXECUTION_ID"}}
    args = [sys.executable, "-m", "scripts.intake_customer_evidence", "--input-dir", str(source),
            "--output-dir", str(output), "--target", "production"]
    if batch is not None:
        env["RELEASE_BATCH_ID"] = batch
    if attempt is not None:
        args.extend(["--execution-id", attempt])
    result = subprocess.run(args, cwd=Path(__file__).resolve().parents[1], env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 2, result.stderr
    response = json.loads(result.stdout)
    assert response["reason_code"] == "production_intake_scope_missing"
    assert response["missing_fields"] == missing
    assert not output.exists()
