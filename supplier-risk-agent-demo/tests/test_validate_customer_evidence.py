from __future__ import annotations

import json
import sys

import pytest
from scripts import validate_customer_evidence as cli
from scripts.validate_customer_evidence import validate_customer_payload


def oidc_payload() -> dict:
    return {
        "schema_version": "oidc-e2e-evidence-v1",
        "passed": True,
        "environment": "sandbox",
        "test_run_id": "oidc-001",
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
        "environment": "sandbox",
        "backup_reference": "backup-001",
        "restore_reference": "restore-001",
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


def workspace_payload() -> dict:
    return {
        "schema_version": "running-workspace-smoke-v1",
        "target": "pilot",
        "observed_at": "2026-10-05T11:55:00Z",
        "status": "passed",
        "passed": True,
        "endpoint_host": "risk.customer.example",
        "transport": "https",
        "read_only": True,
        "tenant_id": "tenant-a",
        "client_id": "platform-console",
        "runtime": {
            "environment": "staging",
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


def test_valid_customer_payloads_pass():
    assert validate_customer_payload("oidc", oidc_payload()) == []
    assert validate_customer_payload("backup", backup_payload()) == []
    assert validate_customer_payload("workspace", workspace_payload(), expected_target="pilot") == []


@pytest.mark.parametrize("kind,factory", [("oidc", oidc_payload), ("backup", backup_payload), ("workspace", workspace_payload)])
@pytest.mark.parametrize("scope", ["local-synthetic-rehearsal", "customer", "private-scope-sentinel", None, False, {"private": "scope"}])
def test_customer_contract_rejects_scope_overrides_before_projection(kind, factory, scope):
    payload = factory()
    payload["evidence_scope"] = scope
    assert validate_customer_payload(kind, payload) == ["customer_evidence_scope_not_supported"]


def test_sensitive_credentials_are_rejected_but_check_labels_are_allowed():
    payload = oidc_payload()
    payload["access_token"] = "redacted"
    errors = validate_customer_payload("oidc", payload)
    assert any("敏感字段" in item for item in errors)
    assert not any("access_token" in item for item in errors)

    payload = oidc_payload()
    assert not any("token_refresh" in item for item in validate_customer_payload("oidc", payload))


def test_sensitive_key_diagnostics_do_not_echo_customer_field_names():
    payload = oidc_payload()
    payload["customer-private-data"] = {"checks": {"password-customer-private-data": "value"}}
    errors = validate_customer_payload("oidc", payload)
    assert any("敏感字段" in item for item in errors)
    assert "customer-private-data" not in json.dumps(errors)


def test_invalid_kind_or_incomplete_schema_is_rejected():
    assert validate_customer_payload("other", {})
    payload = backup_payload()
    del payload["checks"]["decision_smoke"]
    errors = validate_customer_payload("backup", payload)
    assert any("decision_smoke" in item for item in errors)


def test_backup_evidence_requires_restore_target_identity():
    payload = backup_payload()
    payload.pop("restore_target")
    errors = validate_customer_payload("backup", payload)
    assert any("restore_target" in item for item in errors)


def test_backup_evidence_requires_restore_observation_references():
    payload = backup_payload()
    payload.pop("restore_observation")
    errors = validate_customer_payload("backup", payload)
    assert any("restore_observation" in item for item in errors)


def test_backup_evidence_rejects_url_or_oversized_opaque_references():
    payload = backup_payload()
    payload["restore_target"]["host"] = "postgres://user:password@db.internal/risk"
    payload["restore_observation"]["decision_smoke_reference"] = "x" * 129
    errors = validate_customer_payload("backup", payload)
    assert any("restore_target" in item for item in errors)
    assert any("restore_observation" in item for item in errors)


def test_workspace_evidence_rejects_target_drift_or_development_runtime():
    payload = workspace_payload()
    assert any(
        "target" in item
        for item in validate_customer_payload("workspace", payload, expected_target="production")
    )
    payload["runtime"] = {
        "environment": "development",
        "auth_mode": "dev",
        "database_dialect": "sqlite",
        "migration_at_head": True,
    }
    errors = validate_customer_payload("workspace", payload, expected_target="pilot")
    assert any("environment" in item for item in errors)


@pytest.mark.parametrize("host", ["127.0.0.2", "127.1", "2130706433", "0x7f000001", "0.0.0.0", "service.localhost"])
def test_workspace_evidence_rejects_local_or_ambiguous_host(host):
    payload = workspace_payload()
    payload["endpoint_host"] = host
    assert any("本机地址" in error for error in validate_customer_payload("workspace", payload, expected_target="pilot"))


@pytest.mark.parametrize("kind,factory,nested", [
    ("oidc", oidc_payload, None),
    ("backup", backup_payload, "restore_target"),
    ("workspace", workspace_payload, "runtime"),
])
def test_manual_envelope_projects_only_contract_fields(tmp_path, monkeypatch, capsys, kind, factory, nested):
    payload = factory()
    payload["customer_detail"] = "private-customer-data"
    payload["checks"]["extra_check"] = "private-check-data"
    if nested:
        payload[nested]["extra"] = "private-nested-data"
    input_path = tmp_path / "input.json"
    output_path = tmp_path / "output.json"
    input_path.write_text(json.dumps(payload))
    monkeypatch.setattr(sys, "argv", ["validate_customer_evidence", "--kind", kind, "--input", str(input_path), "--output", str(output_path)])
    assert cli.main() == 0
    result = json.loads(output_path.read_text())
    assert "private-" not in json.dumps(result)
    assert result["payload"]["checks"] == factory()["checks"]
    assert "private-" not in capsys.readouterr().out


@pytest.mark.parametrize("symlink", [False, True])
def test_manual_envelope_never_overwrites_output(tmp_path, monkeypatch, capsys, symlink):
    input_path, existing, output_path = tmp_path / "input.json", tmp_path / "existing.json", tmp_path / "output.json"
    input_path.write_text(json.dumps(oidc_payload()))
    existing.write_text("keep existing")
    if symlink:
        output_path.symlink_to(existing)
    else:
        output_path = existing
    monkeypatch.setattr(sys, "argv", ["validate_customer_evidence", "--kind", "oidc", "--input", str(input_path), "--output", str(output_path)])
    assert cli.main() == 2
    assert existing.read_text() == "keep existing"
    assert json.loads(capsys.readouterr().out)["valid"] is False


@pytest.mark.parametrize("kind", ["oidc", "backup", "workspace"])
@pytest.mark.parametrize("invalid", ["encoding", "oversized", "deep", "symlink", "directory", "fifo", "missing"])
def test_manual_intake_rejects_unreadable_inputs_without_output_or_raw_diagnostics(tmp_path, kind, invalid):
    """Exercise the real command; a special input must not hang handoff."""
    import os
    from pathlib import Path
    import subprocess

    sentinel = "private-customer-input-sentinel"
    input_path = tmp_path / f"{sentinel}.json"
    output_path = tmp_path / "envelope.json"
    original = None
    if invalid == "encoding":
        original = b'\xff' + sentinel.encode()
    elif invalid == "oversized":
        original = b" " * (cli._MAX_EVIDENCE_BYTES + 1)
    elif invalid == "deep":
        original = b"[" * 2000 + b"0" + b"]" * 2000
    elif invalid == "symlink":
        target = tmp_path / "target.json"
        target.write_text(json.dumps(oidc_payload()))
        input_path.symlink_to(target)
    elif invalid == "directory":
        input_path.mkdir()
    elif invalid == "fifo":
        os.mkfifo(input_path)
    if original is not None:
        input_path.write_bytes(original)
    result = subprocess.run([sys.executable, "-m", "scripts.validate_customer_evidence", "--kind", kind,
                             "--input", str(input_path), "--output", str(output_path)],
                            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=10)
    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["valid"] is False and "2MiB" in payload["errors"][0]
    assert sentinel not in result.stdout + result.stderr
    assert result.stderr == "" and not output_path.exists()
    if original is not None:
        assert input_path.read_bytes() == original
    if invalid == "symlink":
        assert input_path.is_symlink() and json.loads(target.read_text()) == oidc_payload()


def test_manual_reader_accepts_exact_size_limit(tmp_path):
    path = tmp_path / "payload.json"
    content = json.dumps(oidc_payload()).encode()
    path.write_bytes(content + b" " * (cli._MAX_EVIDENCE_BYTES - len(content)))
    assert cli._read_payload(path) == oidc_payload()


@pytest.mark.parametrize("depth,accepted", [(64, True), (65, False)])
def test_manual_reader_depth_boundary(tmp_path, depth, accepted):
    path = tmp_path / "nested.json"
    path.write_text("[" * depth + "0" + "]" * depth)
    if accepted:
        assert isinstance(cli._read_payload(path), list)
    else:
        with pytest.raises(ValueError, match="evidence_structure_too_deep"):
            cli._read_payload(path)


def test_backup_restore_duration_survives_projection_and_changes_observation_hash():
    from scripts.validate_customer_evidence import backup_restore_observation_hash, project_customer_payload

    payload = backup_payload()
    prior = backup_restore_observation_hash(payload)
    payload["restore_observation"].update(restore_verification_elapsed_ms=2650, private_diagnostic="do-not-forward")
    assert validate_customer_payload("backup", payload) == []
    projected = project_customer_payload("backup", payload)
    assert projected["restore_observation"] == {
        "migration_head": "20261001_0118", "decision_smoke_reference": "smoke-001", "restore_verification_elapsed_ms": 2650,
    }
    assert backup_restore_observation_hash(projected) == backup_restore_observation_hash(payload) != prior
    projected["restore_observation"]["restore_verification_elapsed_ms"] += 1
    assert backup_restore_observation_hash(projected) != backup_restore_observation_hash(payload)


@pytest.mark.parametrize("duration", [None, True, 0, -1, 1.5, "200", 2**53])
def test_malformed_backup_restore_duration_blocks_when_present(duration):
    payload = backup_payload()
    payload["restore_observation"]["restore_verification_elapsed_ms"] = duration
    assert any("可选恢复耗时" in error for error in validate_customer_payload("backup", payload))
