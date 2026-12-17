from __future__ import annotations

from tests.workspace_evidence_helpers import passing_workspace_check
from tests.test_postgres_business_evidence import passing_readiness_check

from datetime import datetime, timedelta, timezone
import hashlib
import json

import pytest

from scripts.evidence_envelope import canonical_json
from scripts.pilot_release_gate import evaluate_customer_acceptance_sla, evaluate_report, main, verify_archive_manifest, verify_bundle_report
from scripts.customer_pilot_acceptance import build_acceptance
from scripts.release_review_receipt import build_receipt


def report(*, pilot_status: str = "ready", production_status: str = "incomplete", container_status: str = "passed",
           generated_at: datetime | None = None) -> dict:
    generated_at = (generated_at or datetime.now(timezone.utc) - timedelta(hours=1)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return {
        "report_version": "pilot-readiness-v1",
        "generated_at": generated_at,
        "pilot_status": pilot_status,
        "production_status": production_status,
        "checks": [
            {"key": "postgres_schema", "provenance": {"generated_at": generated_at}, "status": "passed", "pilot_required": True, "production_required": False},
            passing_readiness_check(completed_at=datetime.fromisoformat(generated_at.replace("Z", "+00:00"))),
            {"key": "container_smoke", "provenance": {"generated_at": generated_at}, "status": container_status, "pilot_required": True, "production_required": False},
            {"key": "oidc_e2e", "provenance": {"generated_at": generated_at}, "status": "passed", "pilot_required": True, "production_required": False},
            {"key": "backup_restore", "provenance": {"generated_at": generated_at}, "status": "passed", "pilot_required": False, "production_required": True},
            passing_workspace_check(observed_at=datetime.fromisoformat(generated_at.replace("Z", "+00:00"))),
        ],
    }


def test_pilot_gate_accepts_ready_report_with_degraded_container_provider():
    passed, failures = evaluate_report(report(container_status="passed_with_degradation"), target="pilot")
    assert passed is True
    assert failures == []


def test_pilot_gate_blocks_incomplete_report_and_names_failed_check():
    payload = report(pilot_status="incomplete")
    payload["checks"][3]["status"] = "not_run"
    passed, failures = evaluate_report(payload, target="pilot")
    assert passed is False
    assert any("pilot_status" in item for item in failures)
    assert any("oidc_e2e" in item for item in failures)


def test_production_gate_requires_production_status_and_required_evidence():
    payload = report(production_status="ready")
    passed, failures = evaluate_report(payload, target="production")
    assert passed is True
    assert failures == []

    payload["checks"][4]["status"] = "not_run"
    passed, failures = evaluate_report(payload, target="production")
    assert passed is False
    assert any("backup_restore" in item for item in failures)


def test_production_gate_rejects_degraded_pilot_evidence_even_if_top_level_is_tampered():
    payload = report(production_status="ready")
    payload["checks"][2]["status"] = "passed_with_degradation"
    passed, failures = evaluate_report(payload, target="production")
    assert passed is False
    assert any("container_smoke" in item for item in failures)


def test_gate_rejects_malformed_or_unknown_reports():
    passed, failures = evaluate_report({}, target="pilot")
    assert passed is False
    assert any("version" in item for item in failures)
    assert any("checks" in item for item in failures)

    passed, failures = evaluate_report(report(), target="staging")
    assert passed is False
    assert failures == ["unsupported release target: staging"]


def test_gate_rejects_stale_readiness_report():
    payload = report()
    payload["generated_at"] = "2026-10-04T12:00:00Z"
    passed, failures = evaluate_report(
        payload,
        target="pilot",
        now=datetime(2026, 10, 20, tzinfo=timezone.utc),
    )
    assert passed is False
    assert "readiness report is stale" in failures


def test_gate_can_require_signed_evidence_and_trusted_fingerprint():
    payload = report()
    passed, failures = evaluate_report(payload, target="pilot", require_signatures=True)
    assert passed is False
    assert any("not signed" in item for item in failures)

    for item in payload["checks"]:
        if item["pilot_required"]:
            item["provenance"] = {**item.get("provenance", {}), "signature": {"algorithm": "ED25519-SHA256-CANONICAL-JSON", "public_key_fingerprint": "trusted-key"}}
    passed, failures = evaluate_report(
        payload,
        target="pilot",
        require_signatures=True,
        trusted_signing_fingerprints={"trusted-key"},
    )
    assert passed is True
    assert failures == []


def test_gate_can_require_evidence_trust_directory_verification():
    payload = report()
    for item in payload["checks"]:
        if item["pilot_required"]:
            item["provenance"] = {
                **item.get("provenance", {}),
                "signature": {
                    "algorithm": "ED25519-SHA256-CANONICAL-JSON",
                    "public_key_fingerprint": "fingerprint",
                    "trust_directory_id": "customer-evidence-keys-2026q4",
                    "trusted": True,
                }
            }
    passed, failures = evaluate_report(
        payload,
        target="pilot",
        require_signatures=True,
        trusted_directory_id="customer-evidence-keys-2026q4",
    )
    assert passed is True
    assert failures == []

    payload["checks"][0]["provenance"]["signature"]["trusted"] = False
    passed, failures = evaluate_report(
        payload,
        target="pilot",
        require_signatures=True,
        trusted_directory_id="customer-evidence-keys-2026q4",
    )
    assert passed is False
    assert any("trusted directory" in item for item in failures)


def test_gate_can_require_verified_customer_intake_manifest():
    payload = report()
    payload["intake"] = {"status": "passed", "target": "pilot", "manifest_hash": "manifest-hash", "accepted": ["oidc", "workspace"], "missing": [], "invalid": []}
    passed, failures = evaluate_report(payload, target="pilot", require_intake_manifest=True)
    assert passed is True
    assert failures == []
    payload["intake"]["status"] = "warning"
    passed, failures = evaluate_report(payload, target="pilot", require_intake_manifest=True)
    assert passed is False
    assert "intake manifest is missing or not fully accepted" in failures


def test_cli_gate_can_require_customer_acceptance(tmp_path, monkeypatch, capsys):
    readiness = report()
    readiness["release_batch_id"] = "run-acceptance"
    readiness["tenant_id"] = "tenant-a"
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
    readiness_hash = hashlib.sha256(canonical_json(readiness).encode("utf-8")).hexdigest()
    acceptance = build_acceptance(
        target="pilot",
        release_id="pilot-acceptance-1",
        release_batch_id="run-acceptance",
        tenant_id="tenant-a",
        decision="accepted",
        operator_id="runner-a",
        approver_id="auditor-a",
        rationale="已完成客户联演并复核下载后对账结果。",
        artifact_hashes={"readiness": readiness_hash},
    )
    acceptance_path = tmp_path / "acceptance.json"
    acceptance_path.write_text(json.dumps(acceptance), encoding="utf-8")
    monkeypatch.setattr(
        "sys.argv",
        [
            "pilot_release_gate",
            "--report", str(readiness_path),
            "--target", "pilot",
            "--tenant-id", "tenant-a",
            "--customer-acceptance", str(acceptance_path),
            "--require-customer-acceptance",
        ],
    )
    assert main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["release_gate"] == "passed"
    assert result["final_acceptance_check"] == "not_requested"
    assert result["release_authorized"] is False


@pytest.mark.parametrize("acceptance_head", ["20261110_0127", "20261027_0125", None])
def test_cli_gate_acceptance_can_bind_archive_artifact_entry(tmp_path, monkeypatch, capsys, acceptance_head):
    identity = {"image_digest": "sha256:" + "a" * 64, "commit_sha": "a" * 40, "migration_head": "20261110_0127"}
    readiness = report()
    readiness["generated_at"] = "2026-10-05T11:00:00Z"
    readiness["checks"][1] = passing_readiness_check(completed_at=datetime.fromisoformat(readiness["generated_at"].replace("Z", "+00:00")))
    readiness["checks"][-1] = passing_workspace_check(observed_at=datetime.fromisoformat(readiness["generated_at"].replace("Z", "+00:00")))
    for check in readiness["checks"]:
        check["provenance"]["generated_at"] = readiness["generated_at"]
    readiness["release_batch_id"] = "run-archive-entry"
    readiness["tenant_id"] = "tenant-a"
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
    readiness_hash = hashlib.sha256(canonical_json(readiness).encode("utf-8")).hexdigest()
    bundle = {
        "bundle_version": "release-evidence-bundle-verification-v1",
        "generated_at": "2026-10-05T11:00:00Z",
        "target": "pilot",
        "status": "passed",
        "failures": [],
        "artifacts": {
            "postgres_business_envelope_hash": "f" * 64,
            "deployment_identity": identity,
            "readiness_report_hash": readiness_hash,
            "release_batch_id": "run-archive-entry",
            "tenant_id": "tenant-a",
        },
    }
    bundle["verification_hash"] = hashlib.sha256(canonical_json(bundle).encode("utf-8")).hexdigest()
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
    archive = {
        "archive_version": "release-evidence-archive-v1",
        "generated_at": "2026-10-05T11:00:00Z",
        "release_id": "pilot-archive-entry",
        "release_batch_id": "run-archive-entry",
        "target": "pilot",
        "status": "ready",
        "tenant_id": "tenant-a",
        "artifacts": [
            {"kind": "postgres-business", "filename": "postgres-business-regression.json", "content_hash": "f" * 64},
            {"kind": "readiness", "filename": "readiness.json", "content_hash": readiness_hash},
            {"kind": "bundle-verification", "filename": "bundle.json", "content_hash": bundle["verification_hash"]},
            {"kind": "preflight", "filename": "preflight.json", "content_hash": "c" * 64},
        ],
        "readiness_report_hash": readiness_hash,
        "bundle_verification_hash": bundle["verification_hash"],
        "deployment_identity": identity,
        "rollback": {"status": "not_executed", "previous_release_required": True},
    }
    archive["archive_hash"] = hashlib.sha256(canonical_json(archive).encode("utf-8")).hexdigest()
    archive_path = tmp_path / "archive.json"
    archive_path.write_text(json.dumps(archive), encoding="utf-8")
    acceptance = build_acceptance(
        target="pilot", release_id="pilot-archive-entry", release_batch_id="run-archive-entry", tenant_id="tenant-a",
        decision="accepted", operator_id="runner-a", approver_id="auditor-a",
        rationale="已完成归档 artifact 入口的客户复核。", artifact_hashes={"preflight": "c" * 64},
        accepted_at="2026-10-05T11:30:00Z",
        deployment_identity=dict(identity, migration_head=acceptance_head) if acceptance_head is not None else None,
    )
    acceptance_path = tmp_path / "acceptance.json"
    acceptance_path.write_text(json.dumps(acceptance), encoding="utf-8")
    monkeypatch.setattr(
        "sys.argv",
        [
            "pilot_release_gate", "--report", str(readiness_path), "--target", "pilot",
            "--tenant-id", "tenant-a", "--bundle-verification", str(bundle_path),
            "--archive-manifest", str(archive_path), "--require-archive-manifest",
            "--customer-acceptance", str(acceptance_path), "--require-customer-acceptance",
        ],
    )
    passed = acceptance_head in (identity["migration_head"], None)
    assert main(now=datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)) == (0 if passed else 1)
    result = json.loads(capsys.readouterr().out)
    assert result["release_gate"] == ("passed" if passed else "blocked")
    if not passed:
        assert any("customer-acceptance:" in message and "deployment_identity" in message
                   for message in result["failures"])


def test_cli_gate_blocks_when_required_customer_acceptance_is_missing(tmp_path, monkeypatch, capsys):
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(report()), encoding="utf-8")
    monkeypatch.setattr(
        "sys.argv",
        [
            "pilot_release_gate",
            "--report", str(readiness_path),
            "--target", "pilot",
            "--require-customer-acceptance",
        ],
    )
    assert main() == 1
    result = json.loads(capsys.readouterr().out)
    assert "未提供客户联演验收记录" in result["failures"]


def test_gate_validates_cross_artifact_bundle_and_readiness_binding():
    readiness = report()
    readiness["generated_at"] = "2026-10-05T12:00:00Z"
    readiness["checks"][1] = passing_readiness_check(completed_at=datetime.fromisoformat(readiness["generated_at"].replace("Z", "+00:00")))
    readiness["checks"][-1] = passing_workspace_check(observed_at=datetime.fromisoformat(readiness["generated_at"].replace("Z", "+00:00")))
    bundle = {
        "bundle_version": "release-evidence-bundle-verification-v1",
        "generated_at": "2026-10-05T12:00:00Z",
        "target": "pilot",
        "status": "passed",
        "failures": [],
        "artifacts": {
            "postgres_business_envelope_hash": "f" * 64,
            "readiness_report_hash": hashlib.sha256(canonical_json(readiness).encode("utf-8")).hexdigest(),
            "preflight_report_hash": "preflight",
            "intake_manifest_hash": "manifest",
            "trust_directory_hash": None,
            "review_receipt_hash": None,
        },
    }
    bundle["verification_hash"] = hashlib.sha256(canonical_json(bundle).encode("utf-8")).hexdigest()
    passed, failures = verify_bundle_report(bundle, readiness, target="pilot", now=datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc))
    assert passed is True
    assert failures == []

    passed, failures = verify_bundle_report(
        bundle, readiness, target="pilot", expected_trust_directory_hash="a" * 64,
        now=datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc),
    )
    assert passed is False
    assert failures == ["release bundle 的受信目录摘要与独立确认的目录不一致"]

    bundle["status"] = "blocked"
    passed, failures = verify_bundle_report(bundle, readiness, target="pilot", now=datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc))
    assert passed is False
    assert any("status" in item for item in failures)

    bundle["status"] = "passed"
    bundle["failures"] = ["tampered"]
    bundle["verification_hash"] = hashlib.sha256(canonical_json({key: value for key, value in bundle.items() if key != "verification_hash"}).encode("utf-8")).hexdigest()
    passed, failures = verify_bundle_report(bundle, readiness, target="pilot", now=datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc))
    assert passed is False
    assert any("failures" in item for item in failures)


def test_bundle_gate_requires_release_batch_to_match_readiness():
    readiness = report()
    readiness["generated_at"] = "2026-10-05T12:00:00Z"
    readiness["checks"][1] = passing_readiness_check(completed_at=datetime.fromisoformat(readiness["generated_at"].replace("Z", "+00:00")))
    readiness["checks"][-1] = passing_workspace_check(observed_at=datetime.fromisoformat(readiness["generated_at"].replace("Z", "+00:00")))
    readiness["release_batch_id"] = "run-123"
    bundle = {
        "bundle_version": "release-evidence-bundle-verification-v1",
        "generated_at": "2026-10-05T12:00:00Z",
        "target": "pilot",
        "status": "passed",
        "failures": [],
        "artifacts": {
            "postgres_business_envelope_hash": "f" * 64,
            "readiness_report_hash": hashlib.sha256(canonical_json(readiness).encode("utf-8")).hexdigest(),
            "release_batch_id": "run-456",
        },
    }
    bundle["verification_hash"] = hashlib.sha256(canonical_json(bundle).encode("utf-8")).hexdigest()
    passed, failures = verify_bundle_report(
        bundle,
        readiness,
        target="pilot",
        now=datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc),
    )
    assert passed is False
    assert any("release_batch_id" in item for item in failures)


def test_bundle_gate_enforces_expected_tenant_without_type_error():
    readiness = report()
    readiness["generated_at"] = "2026-10-05T12:00:00Z"
    readiness["checks"][1] = passing_readiness_check(completed_at=datetime.fromisoformat(readiness["generated_at"].replace("Z", "+00:00")))
    readiness["checks"][-1] = passing_workspace_check(observed_at=datetime.fromisoformat(readiness["generated_at"].replace("Z", "+00:00")))
    readiness["tenant_id"] = "tenant-a"
    bundle = {
        "bundle_version": "release-evidence-bundle-verification-v1",
        "generated_at": "2026-10-05T12:00:00Z",
        "target": "pilot",
        "status": "passed",
        "failures": [],
        "artifacts": {
            "postgres_business_envelope_hash": "f" * 64,
            "readiness_report_hash": hashlib.sha256(canonical_json(readiness).encode("utf-8")).hexdigest(),
            "tenant_id": "tenant-b",
        },
    }
    bundle["verification_hash"] = hashlib.sha256(canonical_json(bundle).encode("utf-8")).hexdigest()

    passed, failures = verify_bundle_report(
        bundle,
        readiness,
        target="pilot",
        expected_tenant_id="tenant-a",
        now=datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc),
    )

    assert passed is False
    assert "release bundle tenant_id 与当前租户不一致" in failures


def test_archive_gate_enforces_expected_tenant():
    readiness = report()
    readiness["generated_at"] = "2026-10-05T12:00:00Z"
    readiness["checks"][1] = passing_readiness_check(completed_at=datetime.fromisoformat(readiness["generated_at"].replace("Z", "+00:00")))
    readiness["checks"][-1] = passing_workspace_check(observed_at=datetime.fromisoformat(readiness["generated_at"].replace("Z", "+00:00")))
    readiness["tenant_id"] = "tenant-a"
    bundle = {"verification_hash": "bundle-hash", "artifacts": {}}
    archive = {
        "archive_version": "release-evidence-archive-v1",
        "generated_at": "2026-10-05T12:00:00Z",
        "release_id": "pilot-123",
        "target": "pilot",
        "status": "ready",
        "tenant_id": "tenant-b",
        "artifacts": [
            {"kind": "postgres-business", "filename": "postgres-business-regression.json", "content_hash": "f" * 64},
            {"kind": "readiness", "filename": "readiness.json", "content_hash": "a" * 64},
            {"kind": "bundle-verification", "filename": "bundle.json", "content_hash": "b" * 64},
        ],
        "rollback": {"status": "not_executed", "previous_release_required": True},
        "readiness_report_hash": hashlib.sha256(canonical_json(readiness).encode("utf-8")).hexdigest(),
        "bundle_verification_hash": "bundle-hash",
    }
    archive["archive_hash"] = hashlib.sha256(canonical_json(archive).encode("utf-8")).hexdigest()

    passed, failures = verify_archive_manifest(
        archive,
        bundle,
        readiness,
        target="pilot",
        expected_tenant_id="tenant-a",
        now=datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc),
    )

    assert passed is False
    assert "release archive tenant_id 与当前租户不一致" in failures


@pytest.mark.parametrize("expected_execution_id,exit_code", [
    ("gha-223-2", 0),
    ("gha-223-1", 1),
    (None, 0),
])
def test_gate_cli_passes_bundle_tenant_argument_without_runtime_error(tmp_path, monkeypatch, capsys, expected_execution_id, exit_code):
    readiness = report()
    readiness["tenant_id"] = "tenant-a"
    report_path = tmp_path / "readiness.json"
    report_path.write_text(json.dumps(readiness), encoding="utf-8")
    bundle = {
        "bundle_version": "release-evidence-bundle-verification-v1",
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "target": "pilot",
        "status": "passed",
        "failures": [],
        "artifacts": {
            "postgres_business_envelope_hash": "f" * 64,
            "readiness_report_hash": hashlib.sha256(canonical_json(readiness).encode("utf-8")).hexdigest(),
            "tenant_id": "tenant-a",
            "customer_intake_execution_id": "gha-223-2",
        },
    }
    bundle["verification_hash"] = hashlib.sha256(canonical_json(bundle).encode("utf-8")).hexdigest()
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
    monkeypatch.setattr(
        "sys.argv",
        [
            "pilot_release_gate",
            "--report", str(report_path),
            "--target", "pilot",
            "--require-bundle-verification",
            "--bundle-verification", str(bundle_path),
            "--tenant-id", "tenant-a",
            *(["--execution-id", expected_execution_id] if expected_execution_id else []),
        ],
    )

    assert main() == exit_code
    result = json.loads(capsys.readouterr().out)
    assert result["release_gate"] == ("passed" if exit_code == 0 else "blocked")
    if exit_code:
        assert "bundle: release bundle execution_id 与期望执行不一致" in result["failures"]


def test_gate_rejects_failed_review_instead_of_returning_passed(tmp_path, monkeypatch, capsys):
    readiness = report()
    report_path = tmp_path / "readiness.json"
    report_path.write_text(json.dumps(readiness), encoding="utf-8")
    receipt = build_receipt(
        readiness,
        target="pilot",
        reviewer_id="auditor-17",
        reviewer_role="auditor",
        decision="rejected",
        rationale="证据批次仍有未解决的发布阻断项。",
        independent=True,
        reviewed_at="2026-10-05T12:00:00Z",
    )
    receipt_path = tmp_path / "review.json"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    monkeypatch.setattr(
        "sys.argv",
        [
            "pilot_release_gate",
            "--report",
            str(report_path),
            "--target",
            "pilot",
            "--require-independent-review",
            "--review-receipt",
            str(receipt_path),
        ],
    )
    assert main() == 1
    assert json.loads(capsys.readouterr().out)["release_gate"] == "blocked"


def test_customer_acceptance_sla_uses_archive_time_and_blocks_late_submission():
    now = datetime(2026, 10, 8, 12, tzinfo=timezone.utc)
    policy = {"submission_hours": 4, "remediation_hours": 24}
    archive = {"generated_at": (now - timedelta(hours=6)).isoformat()}
    acceptance = {
        "decision": "accepted",
        "accepted_at": (now - timedelta(hours=1)).isoformat(),
    }

    failures = evaluate_customer_acceptance_sla(policy, acceptance, archive, now=now)

    assert failures == ["customer-acceptance: 验收提交晚于批准的 SLA 时限"]


def test_customer_acceptance_sla_blocks_overdue_conditional_remediation():
    now = datetime(2026, 10, 8, 12, tzinfo=timezone.utc)
    policy = {"submission_hours": 24, "remediation_hours": 4}
    archive = {"generated_at": (now - timedelta(hours=12)).isoformat()}
    acceptance = {
        "decision": "conditional",
        "accepted_at": (now - timedelta(hours=6)).isoformat(),
    }

    failures = evaluate_customer_acceptance_sla(policy, acceptance, archive, now=now)

    assert failures == ["customer-acceptance: 条件验收整改已超过批准的 SLA 时限"]


def test_customer_acceptance_sla_requires_archive_anchor():
    failures = evaluate_customer_acceptance_sla(
        {"submission_hours": 24, "remediation_hours": 4},
        None,
        None,
        now=datetime(2026, 10, 8, 12, tzinfo=timezone.utc),
    )
    assert failures == ["customer-acceptance-sla-policy: 缺少 release archive，无法确定 SLA 起点"]


def test_explicit_intake_failure_blocks_only_its_target_unless_scope_is_unknown():
    payload = report()
    assert evaluate_report(payload, target="pilot")[0]
    payload["intake"] = {"status": "invalid", "target": "pilot"}
    passed, failures = evaluate_report(payload, target="pilot")
    assert not passed
    assert "intake manifest validation failed for the release target" in failures
    payload["intake"]["target"] = "production"
    assert evaluate_report(payload, target="pilot")[0]
    payload["intake"]["target"] = None
    assert not evaluate_report(payload, target="pilot")[0]


def test_strict_intake_does_not_accept_another_targets_pass():
    payload = report()
    payload["intake"] = {"status": "passed", "target": "production", "accepted": ["oidc", "workspace"], "missing": [], "invalid": []}
    passed, failures = evaluate_report(payload, target="pilot", require_intake_manifest=True)
    assert not passed
    assert "intake manifest target does not match the release target" in failures
    payload["intake"]["target"] = "pilot"
    assert evaluate_report(payload, target="pilot", require_intake_manifest=True)[0]

def test_intake_must_match_readiness_batch_when_either_is_bound():
    payload = report()
    payload["release_batch_id"] = "batch-current"
    payload["intake"] = {"status": "passed", "target": "pilot", "release_batch_id": "batch-old", "accepted": ["oidc", "workspace"], "missing": [], "invalid": []}
    for batch in ("batch-old", None):
        payload["intake"]["release_batch_id"] = batch
        for strict in (False, True):
            passed, failures = evaluate_report(payload, target="pilot", require_intake_manifest=strict)
            assert not passed
            assert "intake manifest batch does not match the readiness report batch" in failures
    payload["intake"]["release_batch_id"] = "batch-current"
    assert evaluate_report(payload, target="pilot", require_intake_manifest=True)[0]
    payload["intake"]["target"] = None
    assert not evaluate_report(payload, target="pilot", require_intake_manifest=True)[0]

def test_strict_intake_checks_accepted_entries_for_each_target():
    payload = report(production_status="ready")
    intake = {"status": "passed", "accepted": ["oidc"], "missing": [], "invalid": []}
    payload["intake"] = intake
    for target, required in (("pilot", "workspace"), ("production", "backup, workspace")):
        intake["target"] = target
        passed, failures = evaluate_report(payload, target=target, require_intake_manifest=True)
        assert not passed
        assert f"intake manifest did not accept required evidence: {required}" in failures
    intake["accepted"] = ["oidc", "workspace", "backup"]
    intake["execution_bound"] = True
    intake["release_batch_id"] = payload["release_batch_id"] = "production-batch"
    assert evaluate_report(payload, target="production", require_intake_manifest=True)[0]
    intake["missing"] = ["backup"]
    assert not evaluate_report(payload, target="production", require_intake_manifest=True)[0]
    intake["missing"] = []
    for accepted in (None, ["oidc", "workspace", "backup", "oidc"], ["oidc", "workspace", {}]):
        intake["accepted"] = accepted
        assert not evaluate_report(payload, target="production", require_intake_manifest=True)[0]


@pytest.mark.parametrize("binding", [None, False, "true", 1])
def test_strict_production_rejects_unconfirmed_execution_binding(binding):
    payload = report(production_status="ready")
    payload["release_batch_id"] = "production-batch"
    intake = {"status": "passed", "target": "production", "release_batch_id": "production-batch",
              "accepted": ["oidc", "workspace", "backup"], "missing": [], "invalid": []}
    if binding is not None:
        intake["execution_bound"] = binding
    payload["intake"] = intake
    passed, failures = evaluate_report(payload, target="production", require_intake_manifest=True)
    assert not passed
    assert "production intake manifest execution binding is missing or unverified" in failures


def test_production_cli_requires_scope_even_without_intake_flag(tmp_path, capsys):
    payload = report(production_status="ready")
    payload["intake"] = {"status": "passed", "target": "production", "execution_bound": True,
                         "accepted": ["oidc", "workspace", "backup"], "missing": [], "invalid": []}
    path = tmp_path / "readiness.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert main(["--report", str(path), "--target", "production"]) == 1
    assert "intake manifest batch does not match the readiness report batch" in capsys.readouterr().out


def test_production_cli_requires_release_inputs_with_no_optional_flags(tmp_path, capsys):
    payload = report(production_status="ready")
    payload["release_batch_id"] = "production-batch"
    payload["intake"] = {"status": "passed", "target": "production", "execution_bound": True,
                         "release_batch_id": payload["release_batch_id"],
                         "accepted": ["oidc", "workspace", "backup"], "missing": [], "invalid": []}
    assert evaluate_report(payload, target="production", require_intake_manifest=True)[0]
    path = tmp_path / "readiness.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert main(["--report", str(path), "--target", "production"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["release_gate"] == "blocked"
    assert {
        "生产门禁缺少受信签名目录或独立确认的目录 SHA-256",
        "未提供独立发布复核回执", "未提供 release bundle 复核报告",
        "未提供 release archive 归档索引", "未提供客户联演验收记录",
    } <= set(result["failures"])


def test_gate_checks_evidence_age_even_in_fresh_readiness_report():
    now = datetime.now(timezone.utc)
    payload = report(production_status="ready")
    payload["generated_at"] = now.isoformat()
    oidc = next(row for row in payload["checks"] if row["key"] == "oidc_e2e")
    oidc["provenance"] = {"generated_at": (now - timedelta(minutes=61)).isoformat()}
    assert evaluate_report(payload, target="pilot", now=now, max_age_hours=2)[0]
    passed, failures = evaluate_report(payload, target="pilot", now=now, max_age_hours=1)
    assert not passed and "oidc_e2e: evidence_expired" in failures
    oidc["provenance"]["generated_at"] = now.replace(tzinfo=None).isoformat()
    assert "oidc_e2e: evidence_invalid_timestamp" in evaluate_report(payload, target="pilot", now=now, max_age_hours=2)[1]


def test_production_and_signed_pilot_require_original_evidence_time():
    payload = report(production_status="ready")
    for item in payload["checks"]:
        item["provenance"]["signature"] = {"algorithm": "ED25519-SHA256-CANONICAL-JSON"}
    assert evaluate_report(payload, target="production", require_signatures=True)[0]
    assert evaluate_report(payload, target="pilot", require_signatures=True)[0]
    oidc = next(item for item in payload["checks"] if item["key"] == "oidc_e2e")
    oidc["provenance"].pop("generated_at")
    for target, signed in (("production", False), ("pilot", True)):
        passed, failures = evaluate_report(payload, target=target, require_signatures=signed)
        assert not passed and "oidc_e2e: evidence_missing_timestamp" in failures
    assert evaluate_report(payload, target="pilot")[0]


def test_fresh_report_cannot_extend_intake_or_declared_evidence_window(tmp_path):
    from backend.release_readiness import load_release_readiness
    from scripts.customer_pilot_preflight import build_preflight_report

    now = datetime.now(timezone.utc).replace(microsecond=0)
    payload = report(generated_at=now)
    payload.update(release_batch_id="batch-freshness", evidence_max_age_hours=2)
    payload["intake"] = {
        "status": "passed", "target": "pilot", "release_batch_id": "batch-freshness",
        "accepted": ["oidc", "workspace"], "missing": [], "invalid": [],
        "manifest_generated_at": (now - timedelta(hours=2)).isoformat(),
    }
    assert evaluate_report(payload, target="pilot", now=now, max_age_hours=24)[0]
    assert not evaluate_report(payload, target="pilot", now=now, max_age_hours=1)[0]
    payload["intake"]["manifest_generated_at"] = (now - timedelta(hours=2, seconds=1)).isoformat()
    assert any("intake manifest has expired" in issue for issue in evaluate_report(payload, target="pilot", now=now)[1])
    path = tmp_path / "readiness.json"
    path.write_text(json.dumps(payload))
    snapshot = load_release_readiness(str(path), now=now)
    assert "intake_evidence_expired" in snapshot["current_gate"]["pilot"]["intake_reason_codes"]
    assert "intake_evidence_expired" not in snapshot["current_gate"]["production"]["intake_reason_codes"]
    preflight = build_preflight_report(
        target="pilot", evidence_dir=tmp_path, readiness_report=path, now=now, max_age_hours=24, env={},
    )
    assert preflight["evidence_max_age_hours"] == 2
    assert preflight["status"] == "blocked"
    payload["intake"]["manifest_generated_at"] = now.isoformat()
    next(row for row in payload["checks"] if row["key"] == "oidc_e2e")["provenance"]["generated_at"] = (
        now - timedelta(hours=3)).isoformat()
    assert "oidc_e2e: evidence_expired" in evaluate_report(payload, target="pilot", now=now)[1]
    payload["intake"].pop("manifest_generated_at")
    assert "intake manifest timestamp is missing or invalid" in evaluate_report(payload, target="pilot", now=now)[1]
    payload["evidence_max_age_hours"] = True
    assert "readiness evidence_max_age_hours is invalid" in evaluate_report(payload, target="pilot", now=now)[1]
