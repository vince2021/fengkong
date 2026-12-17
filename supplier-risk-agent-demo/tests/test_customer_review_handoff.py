"""Two-phase synthetic review flow. Network probes are explicit test doubles."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sys

import pytest

from scripts import customer_pilot_preflight as preflight_module
from scripts import customer_review_handoff as handoff
from scripts.customer_pilot_release import assemble_release
from scripts.evidence_envelope import build_envelope, canonical_json
from scripts.intake_customer_evidence import intake_customer_evidence
from scripts.pilot_readiness import build_report, main as readiness_main
from scripts.reconcile_release_evidence import reconcile_release_evidence
from scripts.release_review_receipt import build_receipt, intake_evidence_hashes
from scripts.customer_evidence_runner import RUN_VERSION, runner_summary_hash
from scripts.verify_release_bundle import build_bundle_verification
from test_intake_customer_evidence import _trusted_directory, oidc_payload, workspace_payload, backup_payload
from test_customer_pilot_preflight import BASE_ENV
from tests.test_postgres_business_evidence import passing_payload as postgres_payload


NOW = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)
COMMIT = "a" * 40
PRODUCTION_EXECUTION = "gha-223-2"
IDENTITY = {"image_digest": "sha256:" + "b" * 64, "commit_sha": COMMIT, "migration_head": "20261001_0118"}


def _write(path, value):
    path.write_text(json.dumps(value))
    return path


def _inputs(tmp_path, monkeypatch, target="production", execution_id=None, restore_elapsed_ms=None):
    private, directory = _trusted_directory()
    trust = _write(tmp_path / "trust.json", directory)
    raw = tmp_path / "raw"
    raw.mkdir()
    for name, payload in (("oidc-e2e.payload.json", oidc_payload()), ("workspace-smoke.payload.json", workspace_payload(target=target)),
                          ("backup-restore.payload.json", backup_payload())):
        payload["tenant_id"] = "tenant-a"
        if execution_id is not None and name == "oidc-e2e.payload.json":
            payload["test_run_id"] = execution_id
        if execution_id is not None and name == "backup-restore.payload.json":
            payload["execution_id"] = execution_id
        if restore_elapsed_ms is not None and name == "backup-restore.payload.json":
            payload["restore_observation"]["restore_verification_elapsed_ms"] = restore_elapsed_ms
        _write(raw / name, payload)
    evidence = tmp_path / "evidence"
    intake_customer_evidence(raw, evidence, target=target, source="synthetic-customer", commit_sha=COMMIT,
                             tenant_id="tenant-a", release_batch_id="batch-225", execution_id=execution_id, signing_private_key=private,
                             signing_key_id="intake-test-key", generated_at=NOW.isoformat(), strict=True)
    for name in ("postgres-schema-report.json", "postgres-business-regression.json", "container-readiness.json", "deployment-identity.json"):
        payload = ({"schema_version": "deployment-identity-evidence-v1", "passed": True, **IDENTITY,
                    "checks": {"image_built": "passed", "commit_bound": "passed", "migration_head_bound": "passed"}}
                   if name == "deployment-identity.json" else {"status": "ready", "checks": {"database": {"state": "ready"}}}
                   if name == "container-readiness.json" else postgres_payload(commit_sha=COMMIT, completed_at=NOW)
                   if name == "postgres-business-regression.json" else {"passed": True})
        _write(evidence / name, build_envelope(payload, source="synthetic-ci", commit_sha=COMMIT, tenant_id="tenant-a",
                                              release_batch_id="batch-225", generated_at=NOW.isoformat(),
                                              signing_private_key=private, signing_key_id="intake-test-key"))
    readiness = build_report(evidence, now=NOW, intake_manifest=evidence / "intake-manifest.json", intake_target=target,
                             expected_commit_sha=COMMIT, expected_tenant_id="tenant-a", release_batch_id="batch-225", trusted_directory=directory)
    assert readiness["production_status"] == "ready", json.dumps(readiness, indent=2)
    ready_path = _write(tmp_path / "readiness.json", readiness)
    env = {**BASE_ENV, "APP_ENV": "production" if target == "production" else "staging",
           "DATABASE_EXPECTED_HOST": "db.internal", "DATABASE_EXPECTED_NAME": "risk", "DATABASE_EXPECTED_SCHEMA": "public",
           "DATABASE_EXPECTED_MIGRATION_HEAD": IDENTITY["migration_head"],
           "BACKUP_EXPECTED_TARGET_HOST": "db.internal", "BACKUP_EXPECTED_TARGET_NAME": "risk", "BACKUP_EXPECTED_TARGET_SCHEMA": "public",
           "BACKUP_EXPECTED_MIGRATION_HEAD": IDENTITY["migration_head"],
           **{"DEPLOYMENT_EXPECTED_" + key.upper(): value for key, value in IDENTITY.items()}}
    calls = []

    def probe(key, environment, *, enabled):
        calls.append((key, enabled))
        return preflight_module._check(key, required=True, status="passed" if enabled else "not_run", reason="synthetic probe result")

    monkeypatch.setattr(preflight_module, "_database_probe", lambda environment, enabled: probe("database_probe", environment, enabled=enabled))
    monkeypatch.setattr(preflight_module, "_oidc_probe", lambda environment, enabled: probe("oidc_metadata_probe", environment, enabled=enabled))
    options = dict(target=target, evidence_dir=evidence, intake_manifest=evidence / "intake-manifest.json", trust_directory=trust,
                   expected_trust_directory_hash=directory["directory_hash"], readiness_report=ready_path,
                   env=env, probe_database=True, probe_oidc=True, release_batch_id="batch-225", expected_tenant_id="tenant-a",
                   signing_private_key=private, signing_key_id="intake-test-key", now=NOW)
    prepared = preflight_module.build_preflight_report(**options, prepare_review=True)
    draft_path = _write(tmp_path / "preflight-for-review.json", prepared)
    scope = dict(target=target, tenant_id="tenant-a", release_batch_id="batch-225", commit_sha=COMMIT,
                 trust_directory=trust, expected_trust_directory_hash=directory["directory_hash"])
    return dict(options=options, scope=scope, readiness=ready_path, preflight=draft_path, evidence=evidence,
                output=tmp_path / "snapshot", prepared=prepared, calls=calls)


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    return _inputs(tmp_path, monkeypatch, execution_id=PRODUCTION_EXECUTION)


def _prepare(inputs):
    return handoff.prepare_handoff(output_dir=inputs["output"], readiness_report=inputs["readiness"], preflight_report=inputs["preflight"],
                                   evidence_dir=inputs["evidence"], now=NOW, **inputs["scope"])


@pytest.mark.parametrize(("filename", "key"), [("oidc-e2e.json", "oidc_e2e"), ("backup-restore.json", "backup_restore")])
def test_readiness_rejects_a_different_signed_envelope_read_before_intake_validation(inputs, monkeypatch, filename, key):
    from backend.release_readiness import load_release_readiness
    from scripts import pilot_readiness
    from scripts.pilot_release_gate import evaluate_report

    options = inputs["options"]
    directory = json.loads(options["trust_directory"].read_text())
    envelope_path = inputs["evidence"] / filename
    original = envelope_path.read_bytes()
    other = build_envelope(
        json.loads(original)["payload"], source="another-synthetic-export", commit_sha=COMMIT,
        tenant_id="tenant-a", release_batch_id="batch-225", generated_at=NOW.isoformat(),
        signing_private_key=options["signing_private_key"], signing_key_id="intake-test-key",
    )
    read_envelope = pilot_readiness._load_envelope

    def read_then_restore(path, **kwargs):
        if path != envelope_path:
            return read_envelope(path, **kwargs)
        _write(envelope_path, other)
        try:
            result = read_envelope(path, **kwargs)
            assert result[2] is None
            return result
        finally:
            envelope_path.write_bytes(original)

    monkeypatch.setattr(pilot_readiness, "_load_envelope", read_then_restore)
    report = build_report(
        inputs["evidence"], now=NOW, intake_manifest=options["intake_manifest"], intake_target="production",
        expected_commit_sha=COMMIT, expected_tenant_id="tenant-a", release_batch_id="batch-225",
        trusted_directory=directory,
    )
    assert next(row for row in report["checks"] if row["key"] == key)["status"] == "passed"
    assert report["intake"]["status"] == "invalid"
    assert report["intake"]["diagnostic_codes"] == ["readiness_intake_envelope_mismatch"]
    allowed, failures = evaluate_report(report, target="production", now=NOW, require_intake_manifest=True)
    assert not allowed
    assert any("its exact evidence envelopes" in failure for failure in failures)
    report["intake"]["diagnostic_codes"].append("private-diagnostic")
    public = load_release_readiness(str(_write(inputs["readiness"], report)), now=NOW)
    assert "readiness_intake_envelope_mismatch" in public["current_gate"]["production"]["intake_reason_codes"]
    assert "readiness_intake_envelope_mismatch" not in public["current_gate"]["pilot"]["intake_reason_codes"]
    assert public["current_gate"]["production"]["passed"] is False
    assert public["release_authorized"] is False
    assert "private-diagnostic" not in json.dumps(public)
    report["intake"]["release_batch_id"] = "other-batch"
    public = load_release_readiness(str(_write(inputs["readiness"], report)), now=NOW)
    assert public["current_gate"]["production"]["passed"] is False
    assert "readiness_intake_envelope_mismatch" not in public["current_gate"]["production"]["intake_reason_codes"]


@pytest.mark.parametrize("key", ["oidc_e2e", "workspace_smoke", "backup_restore"])
def test_customer_delivery_rejects_readiness_with_a_different_envelope_digest(inputs, key):
    options = inputs["options"]
    report = json.loads(inputs["readiness"].read_text())
    assert report["customer_envelope_binding_version"] == "v1"
    row = next(row for row in report["checks"] if row["key"] == key)
    row["envelope_hash"] = "f" * 64
    _write(inputs["readiness"], report)

    inputs["calls"].clear()
    preflight = preflight_module.build_preflight_report(**options, prepare_review=True)
    intake = next(row for row in preflight["checks"] if row["key"] == "evidence_intake")
    assert intake["status"] == "failed"
    assert intake["observed"]["reason_code"] == "readiness_intake_envelope_mismatch"
    assert not any(enabled for _, enabled in inputs["calls"])

    # Bind the prepared preflight to the changed readiness to exercise handoff's
    # independent check, beyond the outer readiness report digest.
    prepared = copy.deepcopy(inputs["prepared"])
    check = next(row for row in prepared["checks"] if row["key"] == "release_readiness")
    check["observed"]["readiness_report_hash"] = hashlib.sha256(canonical_json(report).encode()).hexdigest()
    prepared.pop("signature")
    prepared.pop("report_hash")
    prepared["report_hash"] = hashlib.sha256(canonical_json(prepared).encode()).hexdigest()
    preflight_module._sign_report(prepared, options["signing_private_key"], "intake-test-key")
    _write(inputs["preflight"], prepared)
    with pytest.raises(ValueError, match="^handoff_readiness_envelope_mismatch$"):
        _prepare(inputs)
    assert not inputs["output"].exists()

    bundle = build_bundle_verification(
        target="production", readiness_report_path=inputs["readiness"], preflight_report_path=inputs["preflight"],
        evidence_dir=inputs["evidence"], intake_manifest_path=options["intake_manifest"],
        trust_directory_path=options["trust_directory"],
        expected_trust_directory_hash=options["expected_trust_directory_hash"], now=NOW,
    )
    assert bundle["status"] == "blocked"
    assert "readiness_intake_envelope_mismatch" in bundle["failures"]


@pytest.mark.parametrize(("case", "expected_failure"), [
    ("wrong_readiness_batch", "release_readiness"),
    ("malformed_readiness", "release_readiness"),
    ("stale_intake_binding", "release_readiness"),
    ("wrong_deployment", "deployment_identity"),
    ("missing_review", "independent_review"),
    ("missing_trust_anchor", "trust_directory"),
    ("wrong_trust_anchor", "trust_directory"),
    ("missing_signing_key", "preflight_signing"),
    ("invalid_signing_key", "preflight_signing"),
    ("untrusted_signing_key", "preflight_signing"),
])
def test_preflight_skips_all_online_probes_until_offline_checks_pass(
    inputs, monkeypatch, case, expected_failure,
):
    options = dict(inputs["options"], prepare_review=case != "missing_review", probe_runtime_identity=True)
    if case == "wrong_readiness_batch":
        readiness = json.loads(inputs["readiness"].read_text())
        readiness["release_batch_id"] = "other-batch"
        _write(inputs["readiness"], readiness)
    elif case == "malformed_readiness":
        _write(inputs["readiness"], [])
    elif case == "stale_intake_binding":
        readiness = json.loads(inputs["readiness"].read_text())
        readiness["intake"]["manifest_hash"] = "f" * 64
        _write(inputs["readiness"], readiness)
    elif case == "wrong_deployment":
        options["env"] = dict(options["env"], DEPLOYMENT_EXPECTED_IMAGE_DIGEST="sha256:" + "f" * 64)
    elif case in {"missing_trust_anchor", "wrong_trust_anchor"}:
        options["expected_trust_directory_hash"] = None if case == "missing_trust_anchor" else "f" * 64
    elif case == "missing_signing_key":
        options.update(signing_private_key=None, signing_key_id=None)
    elif case == "invalid_signing_key":
        options["signing_private_key"] = "synthetic-invalid-material!"
    elif case == "untrusted_signing_key":
        options["signing_key_id"] = "other-key-id"

    def unexpected_probe(*args, **kwargs):
        pytest.fail("Offline prerequisites failed, but an online probe was called")

    for probe in ("_database_probe", "_oidc_probe", "_runtime_identity_probe"):
        monkeypatch.setattr(preflight_module, probe, unexpected_probe)
    report = preflight_module.build_preflight_report(**options)
    assert report["status"] == "blocked"
    assert expected_failure in report["failed"]
    probes = {"database_probe", "oidc_metadata_probe", "runtime_identity_probe"}
    assert probes <= set(report["not_run"])
    assert all(expected_failure in check["reason"] for check in report["checks"] if check["key"] in probes)
    if expected_failure == "preflight_signing":
        assert "signature" not in report
        assert "synthetic-invalid-material" not in json.dumps(report)


def test_signed_readiness_cli_allows_production_review(inputs, tmp_path, monkeypatch):
    scope = inputs["scope"]
    report_path = tmp_path / "pilot-readiness.json"
    monkeypatch.setattr(sys, "argv", [
        "pilot_readiness", "--strict", "--intake-target", "production",
        "--evidence-dir", str(inputs["evidence"]), "--intake-manifest", str(inputs["options"]["intake_manifest"]),
        "--trusted-key-directory", str(scope["trust_directory"]),
        "--expected-trust-directory-hash", scope["expected_trust_directory_hash"],
        "--expected-commit-sha", scope["commit_sha"], "--expected-tenant-id", scope["tenant_id"],
        "--release-batch-id", scope["release_batch_id"], "--output", str(report_path),
    ])
    assert readiness_main(now=NOW) == 0
    inputs["readiness"] = report_path
    assert _prepare(inputs)["release_authorized"] is False


def test_strict_production_readiness_requires_an_independent_trust_anchor(inputs, tmp_path, monkeypatch):
    scope = inputs["scope"]
    report_path = tmp_path / "pilot-readiness.json"
    summary_path = tmp_path / "workflow-summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_path))
    monkeypatch.setattr(sys, "argv", [
        "pilot_readiness", "--strict", "--intake-target", "production",
        "--evidence-dir", str(inputs["evidence"]), "--intake-manifest", str(inputs["options"]["intake_manifest"]),
        "--trusted-key-directory", str(scope["trust_directory"]),
        "--expected-commit-sha", str(scope["commit_sha"]), "--expected-tenant-id", str(scope["tenant_id"]),
        "--release-batch-id", str(scope["release_batch_id"]), "--output", str(report_path),
    ])
    assert readiness_main(now=NOW) == 1
    assert "独立确认的目录 SHA-256" in summary_path.read_text()
    assert report_path.exists()


@pytest.mark.parametrize(("case", "message"), [
    ("missing_anchor", "production bundle 缺少独立确认的受信目录 SHA-256"),
    ("different_preflight_trust", "production preflight 的受信目录摘要与本次独立确认的目录不一致"),
    ("unsigned_preflight", "preflight: preflight 缺少受信目录要求的数字签名"),
])
def test_production_bundle_and_reconciliation_require_pinned_preflight_trust(inputs, tmp_path, case, message):
    options = inputs["options"]
    preflight = copy.deepcopy(inputs["prepared"])
    anchor = options["expected_trust_directory_hash"]
    if case == "missing_anchor":
        anchor = None
    else:
        if case == "different_preflight_trust":
            trust_check = next(check for check in preflight["checks"] if check["key"] == "trust_directory")
            trust_check["observed"]["directory_hash"] = "f" * 64
        else:
            review = next(check for check in preflight["checks"] if check["key"] == "independent_review")
            review.update(status="passed", reason="Synthetic approved review")
            preflight["status"] = "ready"
            preflight["not_run"].remove("independent_review")
            preflight.pop("purpose")
            preflight.pop("release_authorized")
        preflight.pop("signature")
        preflight.pop("report_hash")
        preflight["report_hash"] = hashlib.sha256(canonical_json(preflight).encode("utf-8")).hexdigest()
        if case != "unsigned_preflight":
            preflight_module._sign_report(preflight, options["signing_private_key"], options["signing_key_id"])
    preflight_path = _write(tmp_path / "trust-preflight.json", preflight)
    report = build_bundle_verification(
        target="production", readiness_report_path=inputs["readiness"],
        preflight_report_path=preflight_path,
        evidence_dir=inputs["evidence"], intake_manifest_path=options["intake_manifest"],
        trust_directory_path=options["trust_directory"], expected_trust_directory_hash=anchor,
        expected_tenant_id="tenant-a", now=NOW,
        require_independent_review=False,
    )
    assert report["status"] == "blocked"
    assert message in report["failures"]
    assert any("独立" in failure and "回执" in failure for failure in report["failures"])
    # Use a prior bundle that names the approved directory and this preflight.
    # Reconciliation must check the original preflight independently.
    report["status"] = "passed"
    report["failures"] = []
    report["artifacts"]["trust_directory_hash"] = options["expected_trust_directory_hash"]
    report.pop("verification_hash")
    report["verification_hash"] = hashlib.sha256(canonical_json(report).encode("utf-8")).hexdigest()
    reconciliation = reconcile_release_evidence(
        target="production", readiness_path=inputs["readiness"], preflight_path=preflight_path,
        bundle_path=_write(tmp_path / "bundle.json", report),
        evidence_dir=inputs["evidence"], intake_manifest_path=options["intake_manifest"],
        trust_directory_path=options["trust_directory"], expected_trust_directory_hash=anchor,
        expected_tenant_id="tenant-a", now=NOW,
    )
    expected = "production reconciliation 缺少独立确认的受信目录 SHA-256" if case == "missing_anchor" else message
    assert reconciliation["status"] == "blocked"
    assert expected in reconciliation["failures"]


@pytest.mark.parametrize("change,reason", [
    ("missing_execution", "handoff_preflight_execution_mismatch"),
    ("other_execution", "handoff_preflight_execution_mismatch"),
    ("other_manifest", "handoff_preflight_intake_mismatch"),
])
def test_handoff_rejects_signed_preflight_with_different_intake_binding(tmp_path, monkeypatch, change, reason):
    inputs = _inputs(tmp_path, monkeypatch, execution_id="oidc-run-504")
    assert inputs["prepared"]["execution_id"] == "oidc-run-504"
    stale = {key: value for key, value in inputs["prepared"].items() if key not in {"signature", "report_hash"}}
    if change == "missing_execution":
        stale.pop("execution_id")
    elif change == "other_execution":
        stale["execution_id"] = "oidc-run-503"
    else:
        next(check for check in stale["checks"] if check["key"] == "evidence_intake")["observed"]["manifest_hash"] = "b" * 64
    stale["report_hash"] = hashlib.sha256(canonical_json(stale).encode("utf-8")).hexdigest()
    preflight_module._sign_report(stale, inputs["options"]["signing_private_key"], inputs["options"]["signing_key_id"])
    _write(inputs["preflight"], stale)
    with pytest.raises(ValueError, match=f"^{reason}$"):
        _prepare(inputs)
    assert not inputs["output"].exists()


def test_production_without_intake_execution_cannot_reach_independent_review(tmp_path, monkeypatch):
    inputs = _inputs(tmp_path, monkeypatch, execution_id=None)
    report = inputs["prepared"]
    intake = next(check for check in report["checks"] if check["key"] == "evidence_intake")
    assert intake["observed"]["manifest_status"] == "accepted"
    assert intake["status"] == "failed"
    assert intake["reason"] == "生产目标要求 intake manifest 声明 execution_id"
    assert not preflight_module.ready_for_independent_review(report)
    with pytest.raises(ValueError, match="^handoff_production_intake_execution_missing$"):
        _prepare(inputs)
    assert not inputs["output"].exists()


@pytest.mark.parametrize("target", ["pilot", "production"])
def test_preflight_rejects_another_intake_attempt_in_same_batch(tmp_path, monkeypatch, target):
    inputs = _inputs(tmp_path, monkeypatch, target=target, execution_id="original-attempt")
    assert preflight_module.ready_for_independent_review(inputs["prepared"])
    options = inputs["options"]
    raw, fresh = tmp_path / "raw", tmp_path / "new-evidence"
    for name, field in (("oidc-e2e.payload.json", "test_run_id"), ("backup-restore.payload.json", "execution_id")):
        path = raw / name
        payload = json.loads(path.read_text())
        payload[field] = "new-attempt"
        _write(path, payload)
    intake_customer_evidence(
        raw, fresh, target=target, source="synthetic-customer", commit_sha=COMMIT,
        tenant_id="tenant-a", release_batch_id="batch-225", execution_id="new-attempt",
        signing_private_key=options["signing_private_key"], signing_key_id=options["signing_key_id"],
        generated_at=NOW.isoformat(), strict=True,
    )

    result = preflight_module.build_preflight_report(
        **{**options, "evidence_dir": fresh, "intake_manifest": fresh / "intake-manifest.json"},
        prepare_review=True,
    )
    checks = {item["key"]: item for item in result["checks"]}
    assert checks["evidence_intake"]["status"] == "passed"
    assert checks["evidence_intake"]["observed"]["execution_id"] == "new-attempt"
    assert checks["release_readiness"]["status"] == "failed"
    assert "未绑定本次实际验证" in checks["release_readiness"]["reason"]
    assert result["failed"] == ["release_readiness"]
    assert not preflight_module.ready_for_independent_review(result)


def test_review_is_the_only_pending_check_and_normal_preflight_still_blocks(inputs):
    prepared = inputs["prepared"]
    assert prepared["status"] == "incomplete"
    assert prepared["release_authorized"] is False
    assert prepared["failed"] == []
    assert prepared["not_run"] == ["independent_review"]
    assert preflight_module.ready_for_independent_review(prepared)
    normal = preflight_module.build_preflight_report(**inputs["options"])
    assert normal["status"] == "blocked"
    assert normal["failed"] == ["independent_review"]


@pytest.mark.parametrize(("override", "failed_check", "reason"), [
    ({"DATABASE_EXPECTED_MIGRATION_HEAD": "20260927_0114"}, "database_config", "DATABASE_EXPECTED_MIGRATION_HEAD"),
    ({"BACKUP_EXPECTED_MIGRATION_HEAD": "20260927_0114"}, "evidence_intake", "BACKUP_EXPECTED_MIGRATION_HEAD"),
    ({"DEPLOYMENT_EXPECTED_COMMIT_SHA": "c" * 40}, "evidence_intake", "commit_sha"),
])
def test_preflight_blocks_review_for_deployment_binding_mismatch(inputs, override, failed_check, reason):
    options = inputs["options"]
    report = preflight_module.build_preflight_report(
        **{**options, "env": {**options["env"], **override}}, prepare_review=True,
    )
    check = next(item for item in report["checks"] if item["key"] == failed_check)
    assert check["status"] == "failed"
    assert reason in check["reason"]
    assert not preflight_module.ready_for_independent_review(report)


def test_pilot_preflight_uses_deployment_head_for_backup_without_separate_anchor(tmp_path, monkeypatch):
    inputs = _inputs(tmp_path, monkeypatch, target="pilot")
    options = inputs["options"]
    env = dict(options["env"])
    env.pop("BACKUP_EXPECTED_MIGRATION_HEAD")
    report = preflight_module.build_preflight_report(**{**options, "env": env}, prepare_review=True)
    assert preflight_module.ready_for_independent_review(report)

    env["DEPLOYMENT_EXPECTED_MIGRATION_HEAD"] = "20260927_0114"
    report = preflight_module.build_preflight_report(**{**options, "env": env}, prepare_review=True)
    check = next(item for item in report["checks"] if item["key"] == "evidence_intake")
    assert check["status"] == "failed"
    assert "backup migration head" in check["reason"]


@pytest.mark.parametrize("target", ["pilot", "production"])
def test_trusted_local_diagnostic_cannot_be_frozen_for_customer_review(tmp_path, monkeypatch, target):
    inputs = _inputs(tmp_path, monkeypatch, target=target,
                     execution_id=PRODUCTION_EXECUTION if target == "production" else None)
    report = copy.deepcopy(inputs["prepared"])
    assert preflight_module.ready_for_independent_review(report)
    report["customer_evidence"] = False
    report["execution_scope"] = "local-postgresql-read-only"
    report.pop("signature")
    report.pop("report_hash")
    report["report_hash"] = hashlib.sha256(canonical_json(report).encode()).hexdigest()
    preflight_module._sign_report(report, inputs["options"]["signing_private_key"], "intake-test-key")
    # Prove rejection is the source boundary, not a stale hash or bad signature.
    directory = json.loads(inputs["scope"]["trust_directory"].read_text())
    valid, failures = preflight_module.verify_preflight_report(
        report, target=target, trusted_directory=directory, require_trusted_signature=True, now=NOW,
        expected_tenant_id="tenant-a", expected_release_batch_id="batch-225",
    )
    assert valid, failures
    assert not preflight_module.ready_for_independent_review(report)
    _write(inputs["preflight"], report)
    with pytest.raises(ValueError, match="handoff_preflight_not_customer_evidence"):
        _prepare(inputs)
    assert not inputs["output"].exists()
    assert not list(tmp_path.glob(".customer-review-*"))


def test_preparation_never_authorizes_bundle_even_with_approved_receipt(inputs, tmp_path):
    receipt = build_receipt(json.loads(inputs["readiness"].read_text()), target="production", reviewer_id="auditor-225", reviewer_role="auditor",
                            decision="approved", independent=True, rationale="Synthetic independent review for a test only.", reviewed_at=NOW.isoformat())
    review_path = _write(tmp_path / "review.json", receipt)
    result = build_bundle_verification(target="production", readiness_report_path=inputs["readiness"], preflight_report_path=inputs["preflight"],
                                        evidence_dir=inputs["evidence"], intake_manifest_path=inputs["evidence"] / "intake-manifest.json",
                                        trust_directory_path=inputs["scope"]["trust_directory"], review_receipt_path=review_path, now=NOW)
    assert result["status"] == "blocked"
    assert any("preflight" in failure and "incomplete" in failure for failure in result["failures"])


def test_snapshot_preserves_exact_files_and_independent_hash(inputs):
    result = _prepare(inputs)
    root = inputs["output"]
    assert result["status"] == "awaiting_review" and result["release_authorized"] is False
    assert result["delivery_contracts_verified"] is False
    assert (root / "pilot-readiness.json").read_bytes() == inputs["readiness"].read_bytes()
    assert (root / "preflight-for-review.json").read_bytes() == inputs["preflight"].read_bytes()
    assert not (root / "evidence/postgres-schema-report.json").exists()
    assert handoff.verify_handoff(root, expected_handoff_hash=result["handoff_hash"], now=NOW, **inputs["scope"]) == result
    assert str(root.parent) not in json.dumps(result)
    assert not list(root.parent.glob(".customer-review-*"))
    assert "restore_verification_elapsed_ms" not in result


def test_restore_timing_is_rechecked_against_the_signed_envelope(tmp_path, monkeypatch):
    inputs = _inputs(tmp_path, monkeypatch, execution_id=PRODUCTION_EXECUTION, restore_elapsed_ms=2650)
    result = _prepare(inputs)
    root = inputs["output"]
    assert result["restore_verification_elapsed_ms"] == 2650
    assert handoff.verify_handoff(root, expected_handoff_hash=result["handoff_hash"], now=NOW, **inputs["scope"]) == result
    assert (root / "evidence/backup-restore.json").read_bytes() == (inputs["evidence"] / "backup-restore.json").read_bytes()
    # A newly hashed index alone cannot substitute an observation from a different run.
    result["restore_verification_elapsed_ms"] = 2651
    result["handoff_hash"] = handoff._index_hash(result)
    _write(root / handoff.INDEX, result)
    with pytest.raises(ValueError, match="^handoff_restore_observation_mismatch$"):
        handoff.verify_handoff(root, expected_handoff_hash=result["handoff_hash"], now=NOW, **inputs["scope"])


def test_handoff_checks_independently_selected_intake_at_preparation_and_download(inputs):
    manifest = json.loads((inputs["evidence"] / "intake-manifest.json").read_text())
    selected = manifest["manifest_hash"]
    different = "0" * 64
    assert selected != different
    args = dict(output_dir=inputs["output"], readiness_report=inputs["readiness"],
                preflight_report=inputs["preflight"], evidence_dir=inputs["evidence"], now=NOW)
    with pytest.raises(ValueError, match="^handoff_intake_selection_mismatch$"):
        handoff.prepare_handoff(**args, **inputs["scope"], expected_intake_manifest_hash=different)
    assert not inputs["output"].exists()
    index = handoff.prepare_handoff(**args, **inputs["scope"], expected_intake_manifest_hash=selected)
    verify = dict(expected_handoff_hash=index["handoff_hash"], now=NOW, **inputs["scope"])
    with pytest.raises(ValueError, match="^handoff_intake_selection_mismatch$"):
        handoff.verify_handoff(inputs["output"], **verify, expected_intake_manifest_hash=different)
    assert handoff.verify_handoff(inputs["output"], **verify, expected_intake_manifest_hash=selected) == index


def test_handoff_publication_failure_does_not_publish_partial_directory(inputs, monkeypatch):
    def fail(stage, target):
        assert (stage / "handoff-manifest.json").is_file()
        raise OSError("synthetic publish failure")
    monkeypatch.setattr(handoff, "_publish_directory_exclusive", fail)
    with pytest.raises(OSError):
        _prepare(inputs)
    assert not inputs["output"].exists()


@pytest.mark.parametrize("case", ["legacy-summary", "mixed", "missing", "mismatch"])
def test_handoff_validates_runner_summary_adapter_scope(inputs, tmp_path, case):
    manifest = json.loads((inputs["evidence"] / "intake-manifest.json").read_text())
    summary = {
        "run_version": RUN_VERSION, "target": "production", "tenant_id": "tenant-a",
        "release_batch_id": "batch-225", "execution_id": PRODUCTION_EXECUTION, "commit_sha": COMMIT,
        "started_at": "2026-10-05T11:50:00+00:00", "config_hash": "a" * 64,
        "status": "completed", "release_authorized": False,
        "adapters": [{"kind": kind, "status": "completed"} for kind in ("oidc", "workspace", "backup")],
        "not_run": [], "finished_at": "2026-10-05T11:55:00+00:00",
        "intake_manifest_hash": manifest["manifest_hash"],
    }
    if case != "legacy-summary":
        summary["adapter_config_hashes"] = {"oidc": "b" * 64, "backup": "c" * 64}
    summary["summary_hash"] = runner_summary_hash(summary)
    summary_path = _write(tmp_path / "runner-summary.json", summary)
    expected = {"oidc": ("a" if case == "mismatch" else "b") * 64} if case != "legacy-summary" else {}
    kwargs = dict(
        output_dir=inputs["output"], readiness_report=inputs["readiness"], preflight_report=inputs["preflight"],
        evidence_dir=inputs["evidence"], artifacts={} if case == "missing" else {"customer_runner_summary": summary_path},
        expected_adapter_config_hashes=expected, now=NOW, **inputs["scope"]
    )
    if case in {"missing", "mismatch"}:
        reason = "missing" if case == "missing" else "mismatch"
        with pytest.raises(ValueError, match=f"^handoff_adapter_config_digest_{reason}$"):
            handoff.prepare_handoff(**kwargs)
        assert not inputs["output"].exists()
        return
    prepared = handoff.prepare_handoff(**kwargs)
    assert prepared["adapter_config_review"] == (
        {"oidc": {"status": "matched_independent_expectation", "sha256": "b" * 64},
         "backup": {"status": "source_reported_only", "sha256": "c" * 64}}
        if case == "mixed" else {kind: {"status": "not_provided"} for kind in ("oidc", "backup")}
    )
    assert handoff.verify_handoff(inputs["output"], expected_handoff_hash=prepared["handoff_hash"], now=NOW, **inputs["scope"]) == prepared
    if case == "mixed":
        prepared["adapter_config_review"]["backup"]["status"] = "matched_independent_expectation"
        prepared["handoff_hash"] = handoff._index_hash(prepared)
        _write(inputs["output"] / handoff.INDEX, prepared)
        with pytest.raises(ValueError, match="^handoff_adapter_config_review_invalid$"):
            handoff.verify_handoff(inputs["output"], expected_handoff_hash=prepared["handoff_hash"], now=NOW, **inputs["scope"])


def test_verify_historical_handoff_without_configuration_fields(inputs):
    index = _prepare(inputs)
    del index["adapter_config_expectations"]
    del index["adapter_config_review"]
    index["handoff_hash"] = handoff._index_hash(index)
    _write(inputs["output"] / handoff.INDEX, index)
    assert handoff.verify_handoff(inputs["output"], expected_handoff_hash=index["handoff_hash"], now=NOW, **inputs["scope"]) == index


def test_handoff_rejects_rehashed_incomplete_runner_summary(inputs, tmp_path):
    manifest = json.loads((inputs["evidence"] / "intake-manifest.json").read_text())
    summary = {
        "run_version": RUN_VERSION, "target": "production", "tenant_id": "tenant-a",
        "release_batch_id": "batch-225", "execution_id": PRODUCTION_EXECUTION, "commit_sha": COMMIT,
        "started_at": "2026-10-05T11:50:00+00:00", "config_hash": "a" * 64,
        "status": "completed", "release_authorized": False,
        "adapters": [{"kind": "oidc", "status": "completed"}, {"kind": "workspace", "status": "completed"}],
        "not_run": [], "finished_at": "2026-10-05T11:55:00+00:00",
        "intake_manifest_hash": manifest["manifest_hash"],
    }
    summary["summary_hash"] = runner_summary_hash(summary)
    summary_path = _write(tmp_path / "runner-summary.json", summary)
    with pytest.raises(ValueError, match="handoff_runner_summary_invalid"):
        handoff.prepare_handoff(
            output_dir=inputs["output"], readiness_report=inputs["readiness"], preflight_report=inputs["preflight"],
            evidence_dir=inputs["evidence"], artifacts={"customer_runner_summary": summary_path}, now=NOW, **inputs["scope"]
        )
    assert not inputs["output"].exists()


@pytest.mark.parametrize("mutation", ["bytes", "rehash", "extra", "extra-directory", "symlink", "directory-symlink", "scope", "stale", "wrong-anchor"])
def test_downloaded_snapshot_rejects_drift(inputs, tmp_path, mutation):
    result = _prepare(inputs)
    root = inputs["output"]
    expected = result["handoff_hash"]
    options = dict(inputs["scope"], now=NOW)
    if mutation in {"bytes", "rehash"}:
        path = root / "pilot-readiness.json"
        payload = json.loads(path.read_text())
        payload["generated_at"] = (NOW + timedelta(minutes=1)).isoformat()
        _write(path, payload)
        if mutation == "rehash":
            result["files"]["pilot-readiness.json"] = hashlib.sha256(path.read_bytes()).hexdigest()
            result["handoff_hash"] = handoff._index_hash(result)
            _write(root / handoff.INDEX, result)
    elif mutation == "extra":
        _write(root / "review.json", {"decision": "approved"})
    elif mutation == "extra-directory":
        (root / "unexpected-empty-directory").mkdir()
    elif mutation == "symlink":
        path = root / "pilot-readiness.json"
        path.unlink()
        path.symlink_to(inputs["readiness"])
    elif mutation == "directory-symlink":
        evidence = root / "evidence"
        evidence.rename(root / "hidden-evidence")
        evidence.symlink_to(root / "hidden-evidence", target_is_directory=True)
    elif mutation == "scope":
        options["tenant_id"] = "tenant-b"
    elif mutation == "stale":
        options["now"] = NOW + timedelta(days=8)
    else:
        expected = "0" * 64
    with pytest.raises(ValueError):
        handoff.verify_handoff(root, expected_handoff_hash=expected, **options)


@pytest.mark.parametrize("mutation", ["probe-not-run", "unsigned", "other-tenant", "bad-intake", "secret", "missing-check"])
def test_invalid_preparation_never_creates_a_handoff(inputs, mutation):
    if mutation == "bad-intake":
        path = inputs["evidence"] / "oidc-e2e.json"
        value = json.loads(path.read_text())
        value["payload"]["test_run_id"] = "replacement"
        _write(path, value)
    else:
        report = copy.deepcopy(inputs["prepared"])
        if mutation == "probe-not-run":
            next(item for item in report["checks"] if item["key"] == "database_probe")["status"] = "not_run"
        elif mutation == "unsigned":
            report.pop("signature")
        elif mutation == "other-tenant":
            report["tenant_id"] = "tenant-b"
        elif mutation == "secret":
            report["access_token"] = "must-not-leak"
        else:
            report["checks"].pop(0)
        _write(inputs["preflight"], report)
    with pytest.raises(ValueError):
        _prepare(inputs)
    assert not inputs["output"].exists()
    assert not list(inputs["output"].parent.glob(".customer-review-*"))


def test_snapshot_refuses_overwrite(inputs):
    _prepare(inputs)
    before = (inputs["output"] / handoff.INDEX).read_bytes()
    with pytest.raises(ValueError, match="already_exists"):
        _prepare(inputs)
    assert (inputs["output"] / handoff.INDEX).read_bytes() == before


def test_handoff_rejects_ambiguous_optional_basename_before_output(inputs, monkeypatch):
    monkeypatch.setitem(handoff.ARTIFACT_FILES, "future_optional", handoff.ARTIFACT_FILES["customer_runner_summary"])
    with pytest.raises(ValueError, match="handoff_artifact_file_contract_invalid"):
        _prepare(inputs)
    assert not inputs["output"].exists()
    assert not list(inputs["output"].parent.glob(".customer-review-*"))


def test_handoff_rejects_duplicate_canonical_archive_kind_before_output(inputs, monkeypatch):
    monkeypatch.setitem(handoff.ARTIFACT_ARCHIVE_KINDS, "runtime_identity", handoff.ARTIFACT_ARCHIVE_KINDS["customer_runner_summary"])
    with pytest.raises(ValueError, match="handoff_artifact_file_contract_invalid"):
        _prepare(inputs)
    assert not inputs["output"].exists()
    assert not list(inputs["output"].parent.glob(".customer-review-*"))


@pytest.mark.parametrize(("field", "value", "handoff_error", "bundle_error"), [
    ("commit_sha", "c" * 40, "handoff_deployment_commit_mismatch", "intake manifest commit_sha"),
    ("migration_head", "20260927_0114", "handoff_intake_invalid", "backup restore migration_head"),
])
def test_pilot_binds_identity_declared_only_in_signed_preflight(
    tmp_path, monkeypatch, field, value, handoff_error, bundle_error,
):
    inputs = _inputs(tmp_path, monkeypatch, target="pilot")
    readiness = json.loads(inputs["readiness"].read_text())
    readiness["checks"] = [item for item in readiness["checks"] if item["key"] != "deployment_identity"]
    _write(inputs["readiness"], readiness)
    # This synthetic case isolates an identity declared only in preflight.
    prepared = {key: value for key, value in copy.deepcopy(inputs["prepared"]).items()
                if key not in {"signature", "report_hash"}}
    next(item for item in prepared["checks"] if item["key"] == "release_readiness")["observed"][
        "readiness_report_hash"
    ] = hashlib.sha256(canonical_json(readiness).encode()).hexdigest()
    prepared["report_hash"] = hashlib.sha256(canonical_json(prepared).encode()).hexdigest()
    preflight_module._sign_report(prepared, inputs["options"]["signing_private_key"], "intake-test-key")
    inputs["prepared"] = prepared
    _write(inputs["preflight"], prepared)
    assert _prepare(inputs)["target"] == "pilot"

    bad_preflight = {key: value for key, value in copy.deepcopy(inputs["prepared"]).items()
                     if key not in {"signature", "report_hash"}}
    identity = next(item for item in bad_preflight["checks"] if item["key"] == "deployment_identity")
    identity["observed"][field] = value
    bad_preflight["report_hash"] = hashlib.sha256(canonical_json(bad_preflight).encode()).hexdigest()
    preflight_module._sign_report(bad_preflight, inputs["options"]["signing_private_key"], "intake-test-key")
    _write(inputs["preflight"], bad_preflight)
    inputs["output"] = tmp_path / "rejected-handoff"
    with pytest.raises(ValueError, match=f"^{handoff_error}$"):
        _prepare(inputs)
    assert not inputs["output"].exists()

    result = build_bundle_verification(
        target="pilot", readiness_report_path=inputs["readiness"], preflight_report_path=inputs["preflight"],
        evidence_dir=inputs["evidence"], intake_manifest_path=inputs["options"]["intake_manifest"], now=NOW,
    )
    assert any(bundle_error in failure for failure in result["failures"]), result["failures"]


def test_review_then_live_preflight_and_bundle_use_the_frozen_readiness(tmp_path, monkeypatch):
    inputs = _inputs(tmp_path, monkeypatch, "pilot")
    prepared = _prepare(inputs)
    root = inputs["output"]
    handoff.verify_handoff(root, expected_handoff_hash=prepared["handoff_hash"], now=NOW, **inputs["scope"])
    readiness_path = root / "pilot-readiness.json"
    ready_bytes = readiness_path.read_bytes()
    readiness = json.loads(ready_bytes)
    receipt = build_receipt(readiness, target="pilot", reviewer_id="auditor-225", reviewer_role="auditor", decision="approved", independent=True,
                            rationale="Synthetic review of frozen readiness and intake for a test.", reviewed_at=NOW.isoformat(),
                            customer_evidence_hashes=intake_evidence_hashes(root / "evidence/intake-manifest.json"))
    review_path = _write(tmp_path / "independent-review.json", receipt)
    before_calls = len(inputs["calls"])
    final = preflight_module.build_preflight_report(**{**inputs["options"], "readiness_report": readiness_path,
                                                      "evidence_dir": root / "evidence", "intake_manifest": root / "evidence/intake-manifest.json"},
                                                    review_receipt=review_path)
    assert final["status"] == "ready"
    assert "purpose" not in final
    assert len(inputs["calls"]) == before_calls + 2  # real entry points re-invoked (network is mocked in this test)
    final_path = _write(tmp_path / "final-preflight.json", final)
    result = assemble_release(target="pilot", readiness_report_path=readiness_path, preflight_report_path=final_path, evidence_dir=root / "evidence",
                               intake_manifest_path=root / "evidence/intake-manifest.json", bundle_output_path=tmp_path / "bundle.json",
                               trust_directory_path=inputs["scope"]["trust_directory"], review_receipt_path=review_path,
                               expected_tenant_id="tenant-a", require_independent_review=True, now=NOW)
    assert result["status"] == "passed", result
    assert readiness_path.read_bytes() == ready_bytes
    assert json.loads((root / "preflight-for-review.json").read_text())["status"] == "incomplete"
    assert handoff.verify_handoff(root, expected_handoff_hash=prepared["handoff_hash"], now=NOW, **inputs["scope"])


def test_preflight_preparation_cli_strict_semantics(inputs, monkeypatch, tmp_path):
    monkeypatch.setattr(preflight_module, "build_preflight_report", lambda **kwargs: copy.deepcopy(inputs["prepared"]))
    monkeypatch.setattr(sys, "argv", ["preflight", "--prepare-review", "--strict", "--output", str(tmp_path / "cli.json")])
    assert preflight_module.main() == 0
    monkeypatch.setattr(sys, "argv", ["preflight", "--strict", "--output", str(tmp_path / "cli.json")])
    assert preflight_module.main() == 1
    inputs["prepared"]["not_run"].append("database_probe")
    monkeypatch.setattr(sys, "argv", ["preflight", "--prepare-review", "--strict", "--output", str(tmp_path / "cli.json")])
    assert preflight_module.main() == 1


def test_preparation_rejects_a_preexisting_review(inputs):
    with pytest.raises(ValueError, match="复核回执"):
        preflight_module.build_preflight_report(**inputs["options"], prepare_review=True, review_receipt=Path("review.json"))


@pytest.mark.parametrize("restore_elapsed_ms", [None, 2650])
def test_handoff_cli_and_invalid_input_never_echo_private_paths(tmp_path, monkeypatch, capsys, restore_elapsed_ms):
    inputs = _inputs(tmp_path, monkeypatch, execution_id=PRODUCTION_EXECUTION, restore_elapsed_ms=restore_elapsed_ms)
    _prepare(inputs)
    index = json.loads((inputs["output"] / handoff.INDEX).read_text())
    scope = inputs["scope"]
    argv = ["handoff", "--verify", "--handoff-dir", str(inputs["output"]), "--expected-handoff-hash", index["handoff_hash"],
            "--target", scope["target"], "--tenant-id", scope["tenant_id"], "--release-batch-id", scope["release_batch_id"],
            "--expected-commit-sha", scope["commit_sha"], "--trust-directory", str(scope["trust_directory"]),
            "--expected-trust-directory-hash", scope["expected_trust_directory_hash"]]
    step_summary = inputs["output"].parent / "step-summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(step_summary))
    original = handoff.verify_handoff
    monkeypatch.setattr(handoff, "verify_handoff", lambda *args, **kwargs: original(*args, **kwargs, now=NOW))
    monkeypatch.setattr(sys, "argv", argv)
    assert handoff.main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "verified_for_review"
    assert result["release_authorized"] is False
    assert result.get("restore_verification_elapsed_ms") == restore_elapsed_ms
    argv[argv.index("--expected-handoff-hash") + 1] = "0" * 64
    assert handoff.main() == 1
    output = capsys.readouterr().out
    assert str(inputs["output"]) not in output
    failure = json.loads(output)
    assert failure["reason_code"] == "handoff_hash_mismatch"
    assert "独立取得的交接摘要" in failure["action"]
    markdown = step_summary.read_text()
    assert "等待独立复核决定" in markdown and failure["action"] in markdown
    assert "OIDC配置：未提供摘要" in markdown and "备份恢复配置：未提供摘要" in markdown
    if restore_elapsed_ms is None:
        assert "本交接清单未记录恢复核验耗时" in markdown
    else:
        assert "**2650 毫秒**" in markdown and "不用于判定 RTO、RPO 或发布资格" in markdown
    assert str(inputs["output"]) not in markdown


@pytest.mark.parametrize("tenant_id", ["", "tenant-a"])
def test_ci_envelope_cli_handles_optional_tenant_context(tmp_path, monkeypatch, tenant_id):
    from scripts.evidence_envelope import main
    payload = _write(tmp_path / "payload.json", {"passed": True})
    output = tmp_path / "envelope.json"
    monkeypatch.setenv("EVIDENCE_TENANT_ID", tenant_id)
    monkeypatch.setattr(sys, "argv", ["envelope", "--input", str(payload), "--output", str(output), "--source", "synthetic-ci", "--commit-sha", COMMIT])
    assert main() == 0
    provenance = json.loads(output.read_text())["provenance"]
    assert provenance.get("tenant_id") == (tenant_id or None)
    if not tenant_id:
        assert "tenant_id" not in provenance


@pytest.mark.parametrize("change", ["omit", "replace", "invent"])
def test_review_index_cannot_lose_or_invent_execution_id(tmp_path, monkeypatch, change):
    expected = None if change == "invent" else "customer-run-549"
    inputs = _inputs(tmp_path, monkeypatch, target="pilot" if expected is None else "production", execution_id=expected)
    index = _prepare(inputs)
    assert index.get("execution_id") == expected
    assert handoff.verify_handoff(inputs["output"], expected_handoff_hash=index["handoff_hash"], now=NOW, **inputs["scope"]) == index
    if change == "omit":
        index.pop("execution_id")
    else:
        index["execution_id"] = "unrelated-attempt"
    index["handoff_hash"] = handoff._index_hash(index)
    _write(inputs["output"] / handoff.INDEX, index)
    with pytest.raises(ValueError, match="^handoff_index_execution_mismatch$"):
        handoff.verify_handoff(inputs["output"], expected_handoff_hash=index["handoff_hash"], now=NOW, **inputs["scope"])

def test_handoff_rejects_old_preflight_for_regenerated_readiness(tmp_path, monkeypatch):
    inputs = _inputs(tmp_path, monkeypatch, target="pilot")
    readiness = json.loads(inputs["readiness"].read_text())
    readiness["generated_at"] = (NOW - timedelta(minutes=1)).isoformat()
    _write(inputs["readiness"], readiness)
    with pytest.raises(ValueError, match="^handoff_preflight_readiness_mismatch$"):
        _prepare(inputs)
    assert not inputs["output"].exists()

    result = build_bundle_verification(
        target="pilot", readiness_report_path=inputs["readiness"], preflight_report_path=inputs["preflight"],
        evidence_dir=inputs["evidence"], intake_manifest_path=inputs["options"]["intake_manifest"], now=NOW,
    )
    assert result["status"] == "blocked"
    assert any("preflight release_readiness" in item for item in result["failures"])


@pytest.mark.parametrize(("target", "key", "state"), [
    ("pilot", "database_probe", "not_run"),
    ("pilot", "oidc_metadata_probe", "not_run"),
    ("pilot", "runtime_config", "passed"),
    ("production", "deployment_identity", "not_run"),
    ("production", "trust_directory", "passed"),
    ("production", "preflight_signing", None),
    ("production", "runtime_identity_probe", "failed"),
])
def test_signed_preparation_cannot_omit_mandatory_checks_or_ignore_an_attempted_failure(
    tmp_path, monkeypatch, target, key, state,
):
    inputs = _inputs(tmp_path, monkeypatch, target=target, execution_id=PRODUCTION_EXECUTION)
    control = inputs["prepared"]
    assert preflight_module.ready_for_independent_review(control)
    report = copy.deepcopy(control)
    row = next(item for item in report["checks"] if item["key"] == key)
    row["required"] = False
    if state is None:
        row.pop("status")
    else:
        row["status"] = state
    report.pop("signature")
    report.pop("report_hash")
    report["report_hash"] = hashlib.sha256(canonical_json(report).encode()).hexdigest()
    preflight_module._sign_report(report, inputs["options"]["signing_private_key"], "intake-test-key")
    directory = json.loads(inputs["scope"]["trust_directory"].read_text())
    valid, failures = preflight_module.verify_preflight_report(
        report, target=target, trusted_directory=directory, require_trusted_signature=True, now=NOW,
        expected_tenant_id="tenant-a", expected_release_batch_id="batch-225",
    )
    assert valid, failures  # The signature alone must not decide review eligibility.
    _write(inputs["preflight"], report)
    with pytest.raises(ValueError, match="^handoff_preflight_not_prepared$"):
        _prepare(inputs)
    assert not inputs["output"].exists()


def test_handoff_inherits_signed_preflight_window_before_publishing(inputs):
    report = preflight_module.build_preflight_report(**inputs["options"], prepare_review=True, max_age_hours=1)
    inputs["preflight"].write_text(json.dumps(report))
    args = dict(output_dir=inputs["output"], readiness_report=inputs["readiness"], preflight_report=inputs["preflight"],
                evidence_dir=inputs["evidence"], **inputs["scope"])
    late = NOW + timedelta(hours=2)
    with pytest.raises(ValueError, match="^handoff_readiness_invalid$"):
        handoff.prepare_handoff(**args, now=late)
    assert not inputs["output"].exists()
    assert not list(inputs["output"].parent.glob(".customer-review-*"))
    index = handoff.prepare_handoff(**args, now=NOW)
    assert index["max_age_hours"] == 1
    with pytest.raises(ValueError, match="^handoff_readiness_invalid$"):
        handoff.verify_handoff(inputs["output"], expected_handoff_hash=index["handoff_hash"], now=late,
                               max_age_hours=2, **inputs["scope"])


def test_handoff_keeps_locally_shorter_window_during_later_review(inputs):
    index = handoff.prepare_handoff(
        output_dir=inputs["output"], readiness_report=inputs["readiness"], preflight_report=inputs["preflight"],
        evidence_dir=inputs["evidence"], now=NOW, max_age_hours=1, **inputs["scope"],
    )
    assert index["max_age_hours"] == 1
    verify_args = dict(expected_handoff_hash=index["handoff_hash"], **inputs["scope"])
    assert handoff.verify_handoff(inputs["output"], now=NOW, **verify_args) == index
    with pytest.raises(ValueError, match="^handoff_readiness_invalid$"):
        handoff.verify_handoff(inputs["output"], now=NOW + timedelta(hours=2), **verify_args)
