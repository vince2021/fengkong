from __future__ import annotations

import json
import base64
import sys
from datetime import datetime, timedelta, timezone

import pytest

from scripts.evidence_envelope import build_envelope
from scripts.pilot_readiness import build_report, main
from tests.test_postgres_business_evidence import passing_payload as postgres_payload


def write_json(directory, name: str, payload: dict) -> None:
    envelope = build_envelope(
        payload,
        source="pytest",
        commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        generated_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    )
    (directory / name).write_text(json.dumps(envelope), encoding="utf-8")


@pytest.mark.parametrize("key,filename,factory_name", [
    ("oidc_e2e", "oidc-e2e.json", "oidc_payload"),
    ("backup_restore", "backup-restore.json", "backup_payload"),
    ("workspace_smoke", "workspace-smoke.json", "workspace_payload"),
])
def test_readiness_rejects_scope_override_in_already_enveloped_customer_material(tmp_path, key, filename, factory_name):
    payload = globals()[factory_name]()
    payload["evidence_scope"] = "private-scope-sentinel"
    write_json(tmp_path, filename, payload)
    original = (tmp_path / filename).read_bytes()
    report = build_report(tmp_path)
    check = next(item for item in report["checks"] if item["key"] == key)
    assert check["status"] == "invalid" and check["passed"] is False
    assert check["reason"] == "customer_evidence_scope_not_supported"
    assert "private-scope-sentinel" not in json.dumps(report)
    assert (tmp_path / filename).read_bytes() == original


def oidc_payload(**overrides) -> dict:
    payload = {
        "schema_version": "oidc-e2e-evidence-v1",
        "passed": True,
        "environment": "test-sandbox",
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
    payload.update(overrides)
    return payload


def backup_payload(**overrides) -> dict:
    payload = {
        "schema_version": "backup-restore-evidence-v1",
        "passed": True,
        "environment": "test-sandbox",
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
    payload.update(overrides)
    return payload


def workspace_payload(**overrides) -> dict:
    payload = {
        "schema_version": "running-workspace-smoke-v1",
        "target": "pilot",
        "observed_at": datetime.now(timezone.utc).isoformat(),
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
    payload.update(overrides)
    return payload


def deployment_identity_payload(**overrides) -> dict:
    payload = {
        "schema_version": "deployment-identity-evidence-v1",
        "passed": True,
        "image_digest": "sha256:" + "a" * 64,
        "commit_sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "migration_head": "20261001_0118",
        "checks": {
            "image_built": "passed",
            "commit_bound": "passed",
            "migration_head_bound": "passed",
        },
    }
    payload.update(overrides)
    return payload


def test_missing_evidence_is_incomplete_not_ready(tmp_path):
    report = build_report(tmp_path)
    assert report["pilot_status"] == "incomplete"
    assert "oidc_e2e" in report["pilot_missing"]
    assert "workspace_smoke" in report["pilot_missing"]
    assert report["checks"][0]["status"] == "not_run"


def test_empty_directory_strict_cli_reports_missing_fields_and_exits_one(tmp_path, monkeypatch, capsys):
    output = tmp_path / "pilot-readiness.json"
    summary = tmp_path / "step-summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(
        sys,
        "argv",
        ["pilot_readiness", "--evidence-dir", str(tmp_path / "empty"), "--output", str(output), "--strict"],
    )
    (tmp_path / "empty").mkdir()

    assert main() == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["pilot_status"] == "incomplete"
    assert report["pilot_missing"]
    assert report["pilot_failures"] == []
    assert "missing" not in report
    assert "failed" not in report
    assert capsys.readouterr().out == ""
    markdown = summary.read_text(encoding="utf-8")
    assert "试点就绪检查已阻断" in markdown
    assert "真实 OIDC 浏览器黄金路径" in markdown
    assert "备份恢复演练" not in markdown
    assert "pilot-readiness-report" in markdown
    assert str(tmp_path) not in markdown


def test_readiness_can_bind_a_release_batch_id(tmp_path):
    report = build_report(tmp_path, release_batch_id="run-123")
    assert report["release_batch_id"] == "run-123"


@pytest.mark.parametrize("target,intake_status,flags,expected", [
    ("pilot", "invalid", [], 1),
    ("pilot", None, [], 0),
    ("pilot", None, ["--require-intake-manifest"], 1),
    ("production", "invalid", [], 1),
    ("production", "passed", [], 0),
])
def test_strict_cli_checks_intake_even_when_report_rows_are_ready(tmp_path, monkeypatch, capsys, target, intake_status, flags, expected):
    from scripts import pilot_readiness
    from test_pilot_release_gate import report as ready_report

    report = ready_report(production_status="ready")
    report.update({
        "release_batch_id": "batch-602",
        "intake": {
            "status": intake_status, "target": target, "release_batch_id": "batch-602",
            "accepted": ["oidc", "workspace", "backup"], "missing": [], "invalid": [], "execution_bound": True,
            "failures": ["private-source-sentinel"],
        },
    })
    if intake_status is None:
        del report["intake"]
    if target == "production":
        from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM
        from test_intake_customer_evidence import _trusted_directory

        _, directory = _trusted_directory()
        directory_path = tmp_path / "trust.json"
        directory_path.write_text(json.dumps(directory))
        flags = [*flags, "--trusted-key-directory", str(directory_path),
                 "--expected-trust-directory-hash", directory["directory_hash"]]
        for check in report["checks"]:
            check.setdefault("provenance", {})["signature"] = {
                "algorithm": ED25519_SIGNATURE_ALGORITHM,
                "trust_directory_id": directory["directory_id"],
                "trusted": True,
            }
    monkeypatch.setattr(pilot_readiness, "build_report", lambda *args, **kwargs: report)
    summary = tmp_path / "step-summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(sys, "argv", ["pilot_readiness", "--intake-target", target, "--strict", *flags])
    assert main() == expected
    assert json.loads(capsys.readouterr().out) == report
    markdown = summary.read_text(encoding="utf-8")
    assert ("已阻断" in markdown) is (expected == 1)
    assert "private-source-sentinel" not in markdown


def test_strict_cli_blocks_unverified_postgres_even_when_summary_is_ready(monkeypatch):
    from scripts import pilot_readiness
    from test_pilot_release_gate import report as ready_report

    report = ready_report()
    postgres = next(row for row in report["checks"] if row["key"] == "postgres_business")
    del postgres["observed"]["execution_context"]
    monkeypatch.setattr(pilot_readiness, "build_report", lambda *args, **kwargs: report)
    monkeypatch.setattr(sys, "argv", ["pilot_readiness", "--strict"])
    assert main() == 1


@pytest.mark.parametrize("migration_head,expected_status", [
    ("20261001_0118", "passed"),
    ("20261001_0119", "invalid"),
])
def test_readiness_checks_backup_migration_against_deployment(tmp_path, migration_head, expected_status):
    from backend.release_readiness import load_release_readiness
    from scripts.intake_customer_evidence import intake_customer_evidence
    from scripts.pilot_release_gate import intake_gate_issues
    from test_intake_customer_evidence import write_payloads

    now = datetime.now(timezone.utc).replace(microsecond=0)
    source = tmp_path / "source"
    evidence = tmp_path / "evidence"
    write_payloads(source)
    intake_customer_evidence(
        source, evidence, target="production", source="test-fixture", commit_sha="a" * 40,
        release_batch_id="batch-601", generated_at=now.isoformat(), strict=True,
    )
    identity = build_envelope(
        deployment_identity_payload(migration_head=migration_head), source="test-fixture",
        commit_sha="a" * 40, release_batch_id="batch-601", generated_at=now.isoformat(),
    )
    (evidence / "deployment-identity.json").write_text(json.dumps(identity), encoding="utf-8")
    report = build_report(
        evidence, now=now, intake_manifest=evidence / "intake-manifest.json", intake_target="production",
        release_batch_id="batch-601",
    )
    assert next(item for item in report["checks"] if item["key"] == "deployment_identity")["passed"] is True
    assert report["intake"]["status"] == expected_status
    expected_code = "intake_backup_migration_mismatch"
    report_path = tmp_path / "readiness.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    gates = load_release_readiness(str(report_path), now=now)["current_gate"]
    assert expected_code not in gates["pilot"]["intake_reason_codes"]
    assert (expected_code in gates["production"]["intake_reason_codes"]) is (expected_status == "invalid")
    if expected_status == "invalid":
        assert any("backup migration head" in reason for reason in report["intake"]["failures"])
        assert any(code == "intake_not_accepted" for code, _ in
                   intake_gate_issues(report, target="production", require_intake_manifest=True))

@pytest.mark.parametrize("static_report", [False, True])
def test_unknown_intake_input_blocks_only_matching_batch_and_hides_entry_names(tmp_path, static_report):
    from backend.release_readiness import load_release_readiness
    from scripts.intake_customer_evidence import STATIC_CHECK_INPUT, UNRECOGNIZED_INPUT, intake_customer_evidence
    from scripts.pilot_release_gate import intake_gate_issues
    from test_intake_customer_evidence import write_payloads

    now = datetime.now(timezone.utc).replace(microsecond=0)
    source, evidence = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source, target="pilot")
    private_name = "runner-static-check.json" if static_report else "private-local-browser-report.json"
    reason_code = STATIC_CHECK_INPUT if static_report else UNRECOGNIZED_INPUT
    (source / private_name).write_text("private-content", encoding="utf-8")
    manifest = intake_customer_evidence(
        source, evidence, target="pilot", source="synthetic-test", commit_sha="a" * 40,
        release_batch_id="run-651", generated_at=now.isoformat(), strict=False,
    )
    assert set(manifest["accepted"]) >= {"oidc", "workspace"}
    assert [item.name for item in evidence.iterdir()] == ["intake-manifest.json"]
    manifest_path = evidence / "intake-manifest.json"
    report_path = tmp_path / "readiness.json"
    for batch in ("run-651", "other-batch", None):
        report = build_report(evidence, now=now, intake_manifest=manifest_path, intake_target="pilot", release_batch_id=batch)
        assert report["intake"]["status"] == "invalid"
        assert report["intake"]["accepted"] == []
        issues = dict(intake_gate_issues(report, target="pilot", require_intake_manifest=False))
        assert "intake_validation_failed" in issues
        assert (reason_code in issues) is (batch == "run-651")
        if batch == "run-651":
            assert "only designated evidence files" in issues[reason_code]
        assert reason_code not in dict(intake_gate_issues(report, target="production", require_intake_manifest=True))
        # A mounted legacy report can still contain per-entry "accepted" values.
        report["intake"]["accepted"] = list(manifest["accepted"])
        report["intake"]["diagnostic_codes"].append("private-diagnostic")
        report_path.write_text(json.dumps(report), encoding="utf-8")
        public = load_release_readiness(str(report_path), now=now)
        assert public["intake"]["accepted"] == []
        assert public["current_gate"]["pilot"]["passed"] is False
        assert (reason_code in public["current_gate"]["pilot"]["intake_reason_codes"]) is (batch == "run-651")
        assert reason_code not in public["current_gate"]["production"]["intake_reason_codes"]
        assert "private-" not in json.dumps(public)
        assert private_name not in json.dumps(report)
    manifest["manifest_hash"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    report = build_report(evidence, now=now, intake_manifest=manifest_path, intake_target="pilot", release_batch_id="run-651")
    assert report["intake"]["status"] == "invalid"
    assert reason_code not in report["intake"]["diagnostic_codes"]


def test_readiness_rejects_intake_manifest_from_another_release_batch(tmp_path):
    payload_dir = tmp_path / "payloads"
    payload_dir.mkdir()
    (payload_dir / "oidc-e2e.payload.json").write_text(json.dumps(oidc_payload()), encoding="utf-8")
    evidence_dir = tmp_path / "evidence"
    from scripts.intake_customer_evidence import intake_customer_evidence

    intake_customer_evidence(
        payload_dir,
        evidence_dir,
        target="pilot",
        source="customer-sandbox",
        commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        release_batch_id="run-123",
        generated_at="2026-10-05T12:00:00Z",
    )
    report = build_report(
        evidence_dir,
        now=datetime(2026, 10, 5, 12, 30, tzinfo=timezone.utc),
        intake_manifest=evidence_dir / "intake-manifest.json",
        intake_target="pilot",
        release_batch_id="run-456",
    )
    assert report["intake"]["status"] == "invalid"
    assert any("release_batch_id" in failure for failure in report["intake"]["failures"])
    assert report["intake"]["release_batch_id"] == "run-123"
    assert report["release_batch_id"] == "run-456"


def test_readiness_report_redacts_staging_paths(tmp_path):
    write_json(tmp_path, "postgres-schema-report.json", {"passed": True})
    report = build_report(tmp_path)
    assert report["evidence_dir"] == "evidence-dir"
    assert report["checks"][0]["path"] == "postgres-schema-report.json"
    rendered = json.dumps(report, ensure_ascii=False)
    assert str(tmp_path) not in rendered


def test_expected_commit_sha_blocks_mixed_evidence_batch(tmp_path):
    write_json(tmp_path, "postgres-schema-report.json", {"passed": True})
    report = build_report(tmp_path, expected_commit_sha="release-commit")
    item = report["checks"][0]
    assert item["status"] == "invalid"
    assert "commit_sha" in item["reason"]
    assert report["expected_commit_sha"] == "release-commit"


def test_expected_tenant_id_blocks_evidence_from_another_tenant(tmp_path):
    envelope = build_envelope(
        {"passed": True},
        source="pytest",
        commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        tenant_id="tenant-a",
        generated_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    )
    (tmp_path / "postgres-schema-report.json").write_text(json.dumps(envelope), encoding="utf-8")
    report = build_report(tmp_path, expected_tenant_id="tenant-b")
    item = report["checks"][0]
    assert item["status"] == "invalid"
    assert "tenant_id" in item["reason"]
    assert report["tenant_id"] == "tenant-b"


def test_expected_tenant_id_checks_customer_payload_not_only_envelope(tmp_path):
    envelope = build_envelope(
        {**oidc_payload(), "tenant_id": "tenant-a"},
        source="pytest",
        commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        tenant_id="tenant-a",
        generated_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    )
    (tmp_path / "oidc-e2e.json").write_text(json.dumps(envelope), encoding="utf-8")
    report = build_report(tmp_path, expected_tenant_id="tenant-b")
    item = next(item for item in report["checks"] if item["key"] == "oidc_e2e")
    assert item["status"] == "invalid"
    assert "tenant_id" in item["reason"]


def test_expected_tenant_id_rejects_unsafe_customer_payload_reference(tmp_path):
    envelope = build_envelope(
        {**oidc_payload(), "tenant_id": "https://other.example/tenant"},
        source="pytest",
        commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        tenant_id="tenant-a",
        generated_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    )
    (tmp_path / "oidc-e2e.json").write_text(json.dumps(envelope), encoding="utf-8")
    report = build_report(tmp_path, expected_tenant_id="tenant-a")
    item = next(item for item in report["checks"] if item["key"] == "oidc_e2e")
    assert item["status"] == "invalid"
    assert "tenant_id" in item["reason"]


def test_all_pilot_evidence_can_be_ready_with_degraded_secret_provider(tmp_path):
    write_json(tmp_path, "postgres-schema-report.json", {"passed": True})
    write_json(tmp_path, "postgres-business-regression.json", postgres_payload())
    write_json(
        tmp_path,
        "container-readiness.json",
        {
            "status": "degraded",
            "checks": {
                "database": {"state": "ready"},
                "secret_provider": {"state": "degraded"},
            },
        },
    )
    write_json(tmp_path, "oidc-e2e.json", oidc_payload())
    write_json(tmp_path, "workspace-smoke.json", workspace_payload())
    report = build_report(tmp_path)
    assert report["pilot_status"] == "ready"
    assert report["production_status"] == "blocked"
    container = next(item for item in report["checks"] if item["key"] == "container_smoke")
    assert container["status"] == "passed_with_degradation"


def test_production_readiness_blocks_degraded_provider_even_with_backup(tmp_path):
    write_json(tmp_path, "postgres-schema-report.json", {"passed": True})
    write_json(tmp_path, "postgres-business-regression.json", postgres_payload())
    write_json(
        tmp_path,
        "container-readiness.json",
        {
            "status": "degraded",
            "checks": {
                "database": {"state": "ready"},
                "secret_provider": {"state": "degraded"},
            },
        },
    )
    write_json(tmp_path, "oidc-e2e.json", oidc_payload())
    write_json(tmp_path, "workspace-smoke.json", workspace_payload(target="production", runtime={
        "environment": "production", "auth_mode": "oidc", "database_dialect": "postgresql", "migration_at_head": True,
    }))
    write_json(tmp_path, "backup-restore.json", backup_payload())

    report = build_report(tmp_path)
    assert report["pilot_status"] == "ready"
    assert report["production_status"] == "blocked"
    assert report["production_degradations"] == ["container_smoke"]


def test_production_readiness_requires_deployment_identity_and_can_pass_with_it(tmp_path):
    write_json(tmp_path, "postgres-schema-report.json", {"passed": True})
    write_json(tmp_path, "postgres-business-regression.json", postgres_payload())
    write_json(tmp_path, "container-readiness.json", {"status": "ready", "checks": {"database": {"state": "ready"}}})
    write_json(tmp_path, "oidc-e2e.json", oidc_payload())
    write_json(tmp_path, "workspace-smoke.json", workspace_payload(target="production", runtime={
        "environment": "production", "auth_mode": "oidc", "database_dialect": "postgresql", "migration_at_head": True,
    }))
    write_json(tmp_path, "backup-restore.json", backup_payload())

    missing = build_report(tmp_path)
    assert missing["production_status"] == "incomplete"
    assert "deployment_identity" in missing["production_missing"]

    write_json(tmp_path, "deployment-identity.json", deployment_identity_payload())
    ready = build_report(tmp_path)
    assert ready["production_status"] == "ready"
    assert ready["production_missing"] == []


def test_failed_evidence_blocks_pilot(tmp_path):
    write_json(tmp_path, "postgres-schema-report.json", {"passed": False, "error": "drift"})
    report = build_report(tmp_path)
    assert report["pilot_status"] == "blocked"
    assert report["pilot_failures"] == ["postgres_schema"]


@pytest.mark.parametrize("payload", [
    {"passed": True, "test": "test_postgres_business_regression.py"},
    {"passed": True, "test": "test_postgres_business_regression.py", "skipped": 2},
])
def test_postgres_business_cannot_pass_without_complete_execution_evidence(tmp_path, payload):
    write_json(tmp_path, "postgres-business-regression.json", payload)
    report = build_report(tmp_path)
    item = next(row for row in report["checks"] if row["key"] == "postgres_business")
    assert item["status"] == "invalid"
    assert item["passed"] is False
    assert "postgres_business" in report["pilot_failures"]


def test_oidc_evidence_requires_all_redacted_flow_checks(tmp_path):
    payload = oidc_payload()
    payload["checks"]["tenant_isolation"] = "failed"
    write_json(tmp_path, "oidc-e2e.json", payload)
    report = build_report(tmp_path)
    item = next(item for item in report["checks"] if item["key"] == "oidc_e2e")
    assert item["status"] == "failed"
    assert "tenant_isolation" in item["reason"]


@pytest.mark.parametrize("field", ["environment", "test_run_id"])
@pytest.mark.parametrize("value", [17, {"reference": "private-detail"}, "private/path", " valid-ref ", "x" * 129])
def test_oidc_readiness_requires_redacted_environment_and_execution_references(tmp_path, field, value):
    payload = oidc_payload()
    payload[field] = value
    write_json(tmp_path, "oidc-e2e.json", payload)
    report = build_report(tmp_path)
    item = next(row for row in report["checks"] if row["key"] == "oidc_e2e")
    assert item["status"] == "invalid"
    assert field in item["reason"]
    assert "private" not in item["reason"]


def test_workspace_smoke_rejects_development_or_target_drift(tmp_path):
    write_json(tmp_path, "workspace-smoke.json", workspace_payload(
        target="pilot",
        transport="local_http",
        endpoint_host="localhost",
        runtime={
            "environment": "development",
            "auth_mode": "dev",
            "database_dialect": "sqlite",
            "migration_at_head": True,
        },
    ))
    report = build_report(tmp_path)
    item = next(item for item in report["checks"] if item["key"] == "workspace_smoke")
    assert item["status"] == "invalid"
    assert "HTTPS" in item["reason"]


def test_workspace_smoke_requires_production_runtime_for_production_target(tmp_path):
    write_json(tmp_path, "workspace-smoke.json", workspace_payload(target="production"))
    report = build_report(tmp_path)
    item = next(item for item in report["checks"] if item["key"] == "workspace_smoke")
    assert item["status"] == "invalid"
    assert "environment" in item["reason"]


def test_backup_evidence_rejects_legacy_boolean_payload(tmp_path):
    write_json(tmp_path, "backup-restore.json", {"passed": True})
    report = build_report(tmp_path)
    item = next(item for item in report["checks"] if item["key"] == "backup_restore")
    assert item["status"] == "invalid"
    assert "schema_version" in item["reason"]


def test_backup_evidence_rejects_malformed_restore_target(tmp_path):
    payload = backup_payload()
    payload["restore_target"] = {"host": "db.internal", "database": "risk"}
    write_json(tmp_path, "backup-restore.json", payload)
    report = build_report(tmp_path)
    item = next(item for item in report["checks"] if item["key"] == "backup_restore")
    assert item["status"] == "invalid"
    assert "restore_target" in item["reason"]


def test_backup_evidence_rejects_malformed_restore_observation(tmp_path):
    payload = backup_payload()
    payload["restore_observation"] = {"migration_head": "20261001_0118"}
    write_json(tmp_path, "backup-restore.json", payload)
    report = build_report(tmp_path)
    item = next(item for item in report["checks"] if item["key"] == "backup_restore")
    assert item["status"] == "invalid"
    assert "restore_observation" in item["reason"]


def test_backup_evidence_rejects_unsafe_restore_reference_values(tmp_path):
    payload = backup_payload()
    payload["restore_observation"]["decision_smoke_reference"] = "https://logs.example/run/1"
    write_json(tmp_path, "backup-restore.json", payload)
    report = build_report(tmp_path)
    item = next(item for item in report["checks"] if item["key"] == "backup_restore")
    assert item["status"] == "invalid"
    assert "restore_observation" in item["reason"]


@pytest.mark.parametrize("field", ["environment", "backup_reference", "restore_reference", "execution_id"])
@pytest.mark.parametrize("value", [7, {"value": "private-detail"}, "private/path", " surrounded ", "x" * 129])
def test_backup_readiness_requires_redacted_top_level_references(tmp_path, field, value):
    payload = backup_payload()
    payload[field] = value
    write_json(tmp_path, "backup-restore.json", payload)
    report = build_report(tmp_path)
    item = next(row for row in report["checks"] if row["key"] == "backup_restore")
    assert item["status"] == "invalid"
    assert field in item["reason"]
    assert "private" not in item["reason"]


def test_deployment_identity_rejects_non_digest_image_reference(tmp_path):
    payload = deployment_identity_payload(image_digest="registry.example/risk-platform:latest")
    write_json(tmp_path, "deployment-identity.json", payload)
    report = build_report(tmp_path)
    item = next(item for item in report["checks"] if item["key"] == "deployment_identity")
    assert item["status"] == "invalid"
    assert "image_digest" in item["reason"]


def test_tampered_or_raw_evidence_is_invalid(tmp_path):
    (tmp_path / "postgres-schema-report.json").write_text(json.dumps({"passed": True}), encoding="utf-8")
    report = build_report(tmp_path)
    item = next(item for item in report["checks"] if item["key"] == "postgres_schema")
    assert item["status"] == "invalid"
    assert "envelope" in item["reason"]


def test_tampered_envelope_payload_is_invalid(tmp_path):
    write_json(tmp_path, "postgres-schema-report.json", {"passed": True})
    path = tmp_path / "postgres-schema-report.json"
    envelope = json.loads(path.read_text(encoding="utf-8"))
    envelope["payload"]["passed"] = False
    path.write_text(json.dumps(envelope), encoding="utf-8")

    report = build_report(tmp_path)
    item = next(item for item in report["checks"] if item["key"] == "postgres_schema")
    assert item["status"] == "invalid"
    assert "hash" in item["reason"]


def test_expired_evidence_is_invalid(tmp_path):
    now = datetime(2026, 10, 4, 12, 0, tzinfo=timezone.utc)
    envelope = build_envelope(
        {"passed": True},
        source="pytest",
        commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        generated_at=(now - timedelta(days=8)).isoformat().replace("+00:00", "Z"),
    )
    (tmp_path / "postgres-schema-report.json").write_text(json.dumps(envelope), encoding="utf-8")

    report = build_report(tmp_path, now=now)
    item = next(item for item in report["checks"] if item["key"] == "postgres_schema")
    assert item["status"] == "invalid"
    assert item["reason"] == "证据已过期"


def test_future_evidence_is_invalid(tmp_path):
    now = datetime(2026, 10, 4, 12, 0, tzinfo=timezone.utc)
    envelope = build_envelope(
        {"passed": True},
        source="pytest",
        commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        generated_at=(now + timedelta(minutes=6)).isoformat().replace("+00:00", "Z"),
    )
    (tmp_path / "postgres-schema-report.json").write_text(json.dumps(envelope), encoding="utf-8")

    report = build_report(tmp_path, now=now)
    item = next(item for item in report["checks"] if item["key"] == "postgres_schema")
    assert item["status"] == "invalid"
    assert "未来" in item["reason"]


def test_envelope_generator_rejects_naive_timestamp():
    with pytest.raises(ValueError, match="timezone"):
        build_envelope(
            {"passed": True},
            source="pytest",
            commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            generated_at="2026-10-04T12:00:00",
        )


def test_signed_envelope_is_verified_and_tampering_is_rejected(tmp_path):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private_key = base64.b64encode(Ed25519PrivateKey.generate().private_bytes_raw()).decode("ascii")
    envelope = build_envelope(
        {"passed": True},
        source="pytest",
        commit_sha="signed-commit",
        signing_private_key=private_key,
        signing_key_id="evidence-test-key",
    )
    path = tmp_path / "postgres-schema-report.json"
    path.write_text(json.dumps(envelope), encoding="utf-8")
    report = build_report(tmp_path)
    item = next(item for item in report["checks"] if item["key"] == "postgres_schema")
    assert item["status"] == "passed"
    assert item["provenance"]["signature"]["key_id"] == "evidence-test-key"

    envelope["signature"]["value"] = "tampered"
    path.write_text(json.dumps(envelope), encoding="utf-8")
    report = build_report(tmp_path)
    item = next(item for item in report["checks"] if item["key"] == "postgres_schema")
    assert item["status"] == "invalid"
    assert "签名" in item["reason"]


@pytest.mark.parametrize("observed_delta,envelope_delta,max_hours,expected", [
    (-169, 0, 168, "实际观察已过期"),
    (1, 0, 168, "实际观察时间来自未来"),
    (-1, -2, 168, "实际观察时间晚于封套生成时间"),
    (-25, 0, 24, "实际观察已过期"),
    (-168, 0, 168, None),
    (-1, 0, 168, None),
])
def test_workspace_actual_observation_cannot_be_refreshed_by_new_envelope(tmp_path, observed_delta, envelope_delta, max_hours, expected):
    now = datetime(2026, 11, 9, 1, tzinfo=timezone.utc)
    path = tmp_path / "workspace-smoke.json"
    envelope = build_envelope(workspace_payload(observed_at=(now + timedelta(hours=observed_delta)).isoformat()),
        source="synthetic-local-time-test", commit_sha="a" * 40,
        generated_at=(now + timedelta(hours=envelope_delta)).isoformat())
    encoded = json.dumps(envelope).encode()
    path.write_bytes(encoded)
    result = build_report(tmp_path, now=now, max_age_hours=max_hours)
    item = next(row for row in result["checks"] if row["key"] == "workspace_smoke")
    if expected:
        assert item["status"] == "invalid" and item["passed"] is False
        assert expected in item["reason"]
        assert result["pilot_status"] != "ready"
    else:
        assert item["status"] == "passed" and item["passed"] is True
    assert path.read_bytes() == encoded


@pytest.mark.parametrize("execution_id", [None, "synthetic-run-571"])
def test_readiness_projects_execution_binding_without_exposing_identifier(tmp_path, execution_id):
    from scripts.intake_customer_evidence import intake_customer_evidence
    from test_intake_customer_evidence import write_payloads

    payload_dir, evidence_dir = tmp_path / "payloads", tmp_path / "evidence"
    generated = datetime(2026, 10, 5, 12, tzinfo=timezone.utc)
    write_payloads(payload_dir, execution_id=execution_id)
    intake_customer_evidence(
        payload_dir, evidence_dir, target="production", source="pytest", commit_sha="a" * 40,
        release_batch_id="run-571", execution_id=execution_id, generated_at=generated.isoformat(), strict=True,
    )
    result = build_report(evidence_dir, now=generated, intake_target="production",
                          intake_manifest=evidence_dir / "intake-manifest.json", release_batch_id="run-571")
    assert result["intake"]["status"] == "passed"
    assert result["intake"]["execution_bound"] is (execution_id is not None)
    assert "execution_id" not in result["intake"]

    result = build_report(evidence_dir, now=generated, intake_target="production",
                          intake_manifest=evidence_dir / "intake-manifest.json", release_batch_id="another-run")
    assert result["intake"]["status"] == "invalid"
    assert result["intake"]["execution_bound"] is False


@pytest.mark.parametrize(("hours", "check_status"), [(None, "passed"), (2, "passed"), (1, "invalid")])
def test_readiness_cli_uses_configured_age_when_building_report(tmp_path, monkeypatch, capsys, hours, check_status):
    now = datetime(2026, 10, 4, 12, tzinfo=timezone.utc)
    envelope = build_envelope(
        oidc_payload(),
        source="pytest",
        commit_sha="a" * 40,
        generated_at=(now - timedelta(minutes=61)).isoformat(),
    )
    (tmp_path / "oidc-e2e.json").write_text(json.dumps(envelope), encoding="utf-8")
    args = ["pilot_readiness", "--evidence-dir", str(tmp_path)]
    if hours is not None:
        args.extend(["--max-age-hours", str(hours)])
    monkeypatch.setattr(sys, "argv", args)
    assert main(now=now) == 0
    report = json.loads(capsys.readouterr().out)
    oidc = next(item for item in report["checks"] if item["key"] == "oidc_e2e")
    assert oidc["status"] == check_status
    if check_status == "invalid":
        assert oidc["reason"] == "证据已过期"


@pytest.mark.parametrize(("hours", "expected"), [(1, 1), (2, 0)])
def test_strict_readiness_cli_rechecks_original_evidence_under_same_cutoff(monkeypatch, hours, expected):
    from scripts import pilot_readiness
    from test_pilot_release_gate import report as ready_report

    now = datetime.now(timezone.utc)
    report = ready_report()
    report["generated_at"] = now.isoformat()
    oidc = next(row for row in report["checks"] if row["key"] == "oidc_e2e")
    oidc["provenance"]["generated_at"] = (now - timedelta(minutes=61)).isoformat()
    monkeypatch.setattr(pilot_readiness, "build_report", lambda *args, **kwargs: report)
    monkeypatch.setattr(sys, "argv", ["pilot_readiness", "--strict", "--max-age-hours", str(hours)])
    assert main(now=now) == expected


@pytest.mark.parametrize("time_issue", ["expired-manifest", "expired-envelope", "missing", "malformed", "no-zone", "future"])
def test_intake_time_issue_reaches_current_gate_and_preflight_only_for_matching_scope(tmp_path, time_issue):
    from backend.release_readiness import _preflight_projection, load_release_readiness
    from scripts.customer_pilot_preflight import build_preflight_report
    from scripts.intake_customer_evidence import (
        INTAKE_EVIDENCE_EXPIRED, INTAKE_TIMESTAMP_UNVERIFIED, _hash_json, _manifest_hash, intake_customer_evidence,
    )
    from test_intake_customer_evidence import write_payloads

    now = datetime.now(timezone.utc).replace(microsecond=0)
    expired_at = (now - timedelta(hours=8)).isoformat()
    source, evidence = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source, target="pilot", backup=False, tenant_id="tenant-a")
    manifest = intake_customer_evidence(
        source, evidence, target="pilot", source="synthetic-test", commit_sha="a" * 40,
        tenant_id="tenant-a", release_batch_id="batch-a", generated_at=now.isoformat(),
    )
    manifest_path = evidence / "intake-manifest.json"
    reason = INTAKE_EVIDENCE_EXPIRED if time_issue.startswith("expired-") else INTAKE_TIMESTAMP_UNVERIFIED
    other_reason = INTAKE_TIMESTAMP_UNVERIFIED if reason == INTAKE_EVIDENCE_EXPIRED else INTAKE_EVIDENCE_EXPIRED
    if time_issue == "expired-manifest":
        manifest["generated_at"] = expired_at
    elif time_issue == "expired-envelope":
        envelope_path = evidence / "oidc-e2e.json"
        envelope = json.loads(envelope_path.read_text())
        envelope["provenance"]["generated_at"] = expired_at
        envelope_path.write_text(json.dumps(envelope))
        next(row for row in manifest["entries"] if row["kind"] == "oidc")["envelope_hash"] = _hash_json(envelope)
    elif time_issue == "missing":
        del manifest["generated_at"]
    else:
        manifest["generated_at"] = {
            "malformed": "synthetic-untrusted-time",
            "no-zone": now.replace(tzinfo=None).isoformat(),
            "future": (now + timedelta(minutes=15)).isoformat(),
        }[time_issue]
    digest = _manifest_hash(manifest)
    readiness_path, preflight_path = tmp_path / "readiness.json", tmp_path / "preflight.json"

    for batch, tenant, hash_matches, visible in (
        ("batch-a", "tenant-a", True, True),
        ("other-batch", "tenant-a", True, False),
        ("batch-a", "other-tenant", True, False),
        (None, "tenant-a", True, False),
        ("batch-a", "tenant-a", False, False),
    ):
        manifest["manifest_hash"] = digest if hash_matches else "0" * 64
        manifest_path.write_text(json.dumps(manifest))
        readiness = build_report(
            evidence, now=now, max_age_hours=4, intake_manifest=manifest_path, intake_target="pilot",
            expected_tenant_id=tenant, release_batch_id=batch,
        )
        readiness_path.write_text(json.dumps(readiness))
        public = load_release_readiness(str(readiness_path), now=now)
        assert public["current_gate"]["pilot"]["passed"] is False
        assert (reason in public["current_gate"]["pilot"]["intake_reason_codes"]) is visible
        assert other_reason not in public["current_gate"]["pilot"]["intake_reason_codes"]
        assert reason not in public["current_gate"]["production"]["intake_reason_codes"]
        assert "manifest_generated_at" not in public["intake"]
        assert "synthetic-untrusted-time" not in json.dumps(public)
        assert public["release_authorized"] is False
        report = build_preflight_report(
            target="pilot", evidence_dir=evidence, now=now, max_age_hours=4, env={},
            intake_manifest=manifest_path, expected_tenant_id=tenant, release_batch_id=batch,
        )
        preflight_path.write_text(json.dumps(report))
        projection = _preflight_projection(
            str(preflight_path), target="pilot", now=now, expected_tenant_id=tenant, expected_release_batch_id=batch,
        )
        assert (projection.get("intake_reason_code") == reason) is visible
        assert report["status"] == "blocked"


def test_readiness_and_preflight_require_the_selected_same_batch_intake(tmp_path):
    import os
    import subprocess

    from backend.release_readiness import _preflight_projection, load_release_readiness
    from scripts.customer_pilot_preflight import build_preflight_report
    from scripts.intake_customer_evidence import INTAKE_MANIFEST_SELECTION_MISMATCH, INTAKE_MANIFEST_SELECTION_MISMATCH_CODE
    from scripts.pilot_release_gate import intake_gate_issues
    from test_intake_customer_evidence import write_payloads

    now = datetime.now(timezone.utc).replace(microsecond=0)
    source = tmp_path / "source"
    write_payloads(source, target="pilot", backup=False, tenant_id="tenant-a")
    attempts = {}
    for name, minutes in (("previous", 10), ("current", 0)):
        output = tmp_path / name
        result = subprocess.run(
            [sys.executable, "-m", "scripts.intake_customer_evidence",
             "--input-dir", str(source), "--output-dir", str(output),
             "--target", "pilot", "--tenant-id", "tenant-a", "--release-batch-id", "batch-a",
             "--generated-at", (now - timedelta(minutes=minutes)).isoformat()],
            capture_output=True, text=True, timeout=30,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        receipt = json.loads(result.stdout)
        path = output / "intake-manifest.json"
        assert receipt["manifest"] == str(path)
        assert receipt["manifest_hash"] == json.loads(path.read_text())["manifest_hash"]
        assert (receipt["target"], receipt["tenant_id"], receipt["release_batch_id"]) == (
            "pilot", "tenant-a", "batch-a",
        )
        attempts[name] = (path, receipt["manifest_hash"])

    selected = attempts["current"][1]
    assert selected != attempts["previous"][1]
    previous = attempts["previous"][0]
    tampered = previous.parent / "copied-digest.json"
    tampered.write_text(json.dumps({**json.loads(previous.read_text()), "manifest_hash": selected}))

    for path in (attempts["current"][0], previous, tampered):
        options = {
            "intake_manifest": path, "expected_intake_manifest_hash": selected,
            "expected_tenant_id": "tenant-a", "release_batch_id": "batch-a", "now": now,
        }
        readiness = build_report(path.parent, intake_target="pilot", **options)
        preflight = build_preflight_report(target="pilot", evidence_dir=path.parent, env={}, **options)
        intake = next(row for row in preflight["checks"] if row["key"] == "evidence_intake")
        if path == attempts["current"][0]:
            assert readiness["intake"]["status"] == "warning"
            assert intake["status"] == "passed"
        else:
            assert readiness["intake"]["status"] == "invalid"
            assert readiness["intake"]["failures"] == [INTAKE_MANIFEST_SELECTION_MISMATCH]
            assert "manifest_hash" not in readiness["intake"]
            assert INTAKE_MANIFEST_SELECTION_MISMATCH_CODE in dict(
                intake_gate_issues(readiness, target="pilot", require_intake_manifest=False, now=now)
            )
            report_path = tmp_path / "readiness.json"
            report_path.write_text(json.dumps(readiness))
            public = load_release_readiness(str(report_path), now=now)
            assert INTAKE_MANIFEST_SELECTION_MISMATCH_CODE in public["current_gate"]["pilot"]["intake_reason_codes"]
            assert INTAKE_MANIFEST_SELECTION_MISMATCH_CODE not in public["current_gate"]["production"]["intake_reason_codes"]
            assert selected not in json.dumps(public)
            report_path = tmp_path / "preflight.json"
            report_path.write_text(json.dumps(preflight))
            projection = _preflight_projection(
                str(report_path), target="pilot", now=now, expected_tenant_id="tenant-a",
                expected_release_batch_id="batch-a",
            )
            assert projection["intake_reason_code"] == INTAKE_MANIFEST_SELECTION_MISMATCH_CODE
            assert "intake_reason_code" not in _preflight_projection(
                str(report_path), target="pilot", now=now, expected_tenant_id="tenant-a",
                expected_release_batch_id="other-batch",
            )
            assert intake["status"] == "failed"
            assert intake["reason"] == INTAKE_MANIFEST_SELECTION_MISMATCH
            assert preflight["status"] == "blocked"

    flags = ["--evidence-dir", str(previous.parent), "--intake-manifest", str(previous),
             "--expected-intake-manifest-hash", selected, "--strict"]
    for module in ("pilot_readiness", "customer_pilot_preflight"):
        summary = tmp_path / f"{module}.md"
        result = subprocess.run(
            [sys.executable, "-m", f"scripts.{module}", *flags],
            env={**os.environ, "GITHUB_STEP_SUMMARY": str(summary)},
            capture_output=True, text=True, timeout=30,
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert INTAKE_MANIFEST_SELECTION_MISMATCH in result.stdout
        summary_text = summary.read_text()
        assert "本次摄取输出的清单和摘要" in summary_text
        assert selected not in summary_text and str(previous) not in summary_text
