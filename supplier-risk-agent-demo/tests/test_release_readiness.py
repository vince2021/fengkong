from __future__ import annotations

import json
import os
import base64
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from fastapi.testclient import TestClient

from backend.main import app
from backend.release_readiness import load_release_operations, load_release_readiness
from scripts.customer_artifact_custody import build_custody_manifest
from scripts.evidence_envelope import canonical_json
from scripts.release_event_log import build_release_event_log
from scripts.customer_pilot_preflight import build_preflight_report
from scripts.customer_pilot_acceptance import build_acceptance
from scripts.customer_acceptance_sla_policy import seal_policy
from scripts.customer_execution_chain import build_execution_chain
from scripts.customer_execution_receipt import receipt_hash
from backend.evidence_signing_trust import TRUST_DIRECTORY_SCHEMA_VERSION, directory_hash
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM, public_key_fingerprint
import hashlib
from backend.security import Principal, get_current_principal
from test_release_event_log import _signed_log_and_directory
from test_verify_release_bundle import _preflight, _preflight_row
from tests.workspace_evidence_helpers import passing_workspace_check
from tests.test_postgres_business_evidence import passing_readiness_check


@pytest.mark.parametrize("target", ["pilot", "production"])
def test_scope_rejection_survives_intake_and_operations_projection(tmp_path, target):
    from scripts.intake_customer_evidence import intake_customer_evidence
    from scripts.pilot_readiness import build_report
    from test_intake_customer_evidence import write_payloads

    now = datetime(2026, 11, 27, 12, tzinfo=timezone.utc)
    source = tmp_path / "input"
    write_payloads(source, target=target)
    oidc = source / "oidc-e2e.payload.json"
    payload = json.loads(oidc.read_text())
    payload["evidence_scope"] = "local-synthetic-rehearsal"
    oidc.write_text(json.dumps(payload))
    evidence = tmp_path / "evidence"
    intake_customer_evidence(
        source, evidence, target=target, source="test-fixture", commit_sha="a" * 40,
        release_batch_id="run-598", generated_at=now.isoformat(),
    )
    manifest = evidence / "intake-manifest.json"
    report_path = tmp_path / "readiness.json"
    for expected in (["oidc"], []):
        report = build_report(evidence, now=now, intake_manifest=manifest, intake_target=target, release_batch_id="run-598")
        report_path.write_text(json.dumps(report))
        projected = load_release_readiness(str(report_path), now=now)
        assert projected["intake"]["scope_rejected"] == expected
        assert projected["intake"]["status"] == "invalid"
        assert projected["current_gate"][target]["passed"] is False
        assert projected["release_authorized"] is False
        data = json.loads(manifest.read_text())
        data["manifest_hash"] = "f" * 64
        manifest.write_text(json.dumps(data))


def report() -> dict:
    generated_at = (datetime.now(timezone.utc) - timedelta(hours=1)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return {
        "report_version": "pilot-readiness-v1",
        "generated_at": generated_at,
        "pilot_status": "ready",
        "production_status": "incomplete",
        "pilot_missing": [],
        "pilot_failures": [],
        "production_missing": ["backup_restore"],
        "production_failures": [],
        "production_degradations": [],
        "evidence_dir": "/private/customer/secrets/evidence",
        "checks": [
            {
                "key": "oidc_e2e",
                "label": "真实 OIDC 浏览器黄金路径",
                "scope": "customer",
                "status": "passed",
                "passed": True,
                "pilot_required": True,
                "production_required": False,
                "path": "/private/customer/secrets/evidence/oidc-e2e.json",
                "provenance": {"source": "customer-sandbox", "commit_sha": "abc", "generated_at": generated_at, "workflow_run": "42", "signature": {"algorithm": "ED25519-SHA256-CANONICAL-JSON", "key_id": "customer-kms", "public_key_fingerprint": "fingerprint", "public_key": "must-not-leak"}},
            },
            passing_readiness_check(completed_at=datetime.fromisoformat(generated_at.replace("Z", "+00:00"))),
            passing_workspace_check(observed_at=datetime.fromisoformat(generated_at.replace("Z", "+00:00")))
        ],
    }


def test_unconfigured_report_is_safe_and_explicit():
    result = load_release_readiness(None)
    assert {key: result[key] for key in ("status", "reason", "checks")} == {"status": "unavailable", "reason": "release_readiness_not_configured", "checks": []}
    from scripts.pilot_readiness import EVIDENCE_SPECS
    assert result["evidence_requirements"] == [{"key": spec.key, "label": spec.label, "scope": spec.scope, "artifact": spec.path, "pilot_required": spec.pilot_required, "production_required": spec.production_required} for spec in EVIDENCE_SPECS]


def test_missing_or_malformed_report_does_not_raise(tmp_path):
    assert load_release_readiness(str(tmp_path / "missing.json"))["status"] == "invalid"
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps({"report_version": "old"}), encoding="utf-8")
    assert load_release_readiness(str(path))["reason"] == "release_readiness_schema_invalid"


def test_old_report_is_projected_as_stale(tmp_path):
    payload = report()
    payload["generated_at"] = "2020-01-01T00:00:00Z"
    path = tmp_path / "stale.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert load_release_readiness(str(path))["status"] == "stale"


def test_projection_hides_filesystem_paths_and_raw_payload(tmp_path):
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report()), encoding="utf-8")
    projected = load_release_readiness(str(path))
    assert projected["status"] == "ready"
    assert projected["checks"][0]["key"] == "oidc_e2e"
    assert projected["checks"][0]["provenance"]["signature"]["key_id"] == "customer-kms"
    assert "path" not in projected["checks"][0]
    assert "/private/customer" not in json.dumps(projected)
    assert "must-not-leak" not in json.dumps(projected)


def test_projection_exposes_only_safe_deployment_identity(tmp_path):
    payload = report()
    payload["checks"].append({
        "key": "deployment_identity",
        "label": "部署版本",
        "status": "passed",
        "passed": True,
        "observed": {
            "image_digest": "sha256:" + "a" * 64,
            "commit_sha": "commit-20261006",
            "migration_head": "20261001_0118",
        },
        "provenance": {"source": "ci", "secret": "must-not-leak"},
    })
    path = tmp_path / "identity-report.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    projected = load_release_readiness(str(path))
    identity_check = next(item for item in projected["checks"] if item["key"] == "deployment_identity")
    assert identity_check["deployment_identity"]["commit_sha"] == "commit-20261006"
    assert "runtime_secret" not in json.dumps(projected)


@pytest.mark.parametrize("binding,expected", [(True, True), (False, False), ("true", False), (None, False)])
def test_projection_exposes_intake_summary_without_paths_or_payload(tmp_path, binding, expected):
    payload = report()
    payload["intake"] = {
        "status": "passed",
        "target": "production",
        "manifest_version": "customer-evidence-intake-v1",
        "manifest_hash": "a" * 64,
        "release_batch_id": "run-production-1",
        "execution_bound": binding,
        "execution_id": "private-customer-run",
        "accepted": ["oidc", "backup"],
        "missing": [],
        "invalid": [],
        "failures": ["/private/customer/secrets should never be exposed"],
    }
    path = tmp_path / "report.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    projected = load_release_readiness(str(path))
    assert projected["intake"]["status"] == "passed"
    assert projected["intake"]["accepted"] == ["oidc", "backup"]
    assert projected["intake"]["release_batch_id"] == "run-production-1"
    assert projected["intake"]["execution_bound"] is expected
    assert "private-customer-run" not in json.dumps(projected)
    assert "/private/customer" not in json.dumps(projected)


def test_release_readiness_api_is_restricted_to_audit_capable_roles(tmp_path):
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report()), encoding="utf-8")
    try:
        with patch.dict(os.environ, {"PILOT_READINESS_REPORT_PATH": str(path)}, clear=False):
            app.dependency_overrides[get_current_principal] = lambda: Principal(
                subject="auditor", name="审计人员", roles=("auditor",), permissions=frozenset({"audit:view"}),
                tenant_id="tenant-test", client_id="platform-console",
            )
            auditor = TestClient(app).get("/api/v1/operations/release-readiness")
            app.dependency_overrides[get_current_principal] = lambda: Principal(
                subject="manager", name="客户经理", roles=("relationship_manager",), permissions=frozenset(),
                tenant_id="tenant-test", client_id="platform-console",
            )
            manager = TestClient(app).get("/api/v1/operations/release-readiness")
        assert auditor.status_code == 200
        assert auditor.json()["status"] == "ready"
        assert manager.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_release_readiness_api_projects_customer_acceptance_summary(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    readiness_payload = report()
    readiness_payload.update({
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "release_batch_id": "run-api-acceptance",
        "tenant_id": "tenant-test",
    })
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    acceptance = build_acceptance(
        target="pilot",
        release_id="pilot-api-acceptance",
        release_batch_id="run-api-acceptance",
        tenant_id="tenant-test",
        decision="accepted",
        operator_id="runner-api",
        approver_id="auditor-api",
        rationale="已完成受控联演并由独立批准人复核。",
        artifact_hashes={"bundle": "a" * 64},
        accepted_at=now.isoformat().replace("+00:00", "Z"),
    )
    acceptance_path = tmp_path / "acceptance.json"
    acceptance_path.write_text(json.dumps(acceptance), encoding="utf-8")
    try:
        with patch.dict(os.environ, {
            "PILOT_READINESS_REPORT_PATH": str(readiness_path),
            "PILOT_CUSTOMER_ACCEPTANCE_PATH": str(acceptance_path),
            "PILOT_CUSTOMER_ACCEPTANCE_SUBMISSION_SLA_HOURS": "24",
            "PILOT_CUSTOMER_ACCEPTANCE_REMEDIATION_SLA_HOURS": "48",
        }, clear=False):
            app.dependency_overrides[get_current_principal] = lambda: Principal(
                subject="auditor", name="审计人员", roles=("auditor",), permissions=frozenset({"audit:view"}),
                tenant_id="tenant-test", client_id="platform-console",
            )
            response = TestClient(app).get("/api/v1/operations/release-readiness")
        assert response.status_code == 200
        projected = response.json()["release_chain"]["customer_acceptance"]
        assert projected["status"] == "accepted"
        assert projected["approver_id"] == "auditor-api"
        assert projected["sla"]["submission_status"] == "met"
        assert "已完成受控联演" not in json.dumps(response.json(), ensure_ascii=False)
    finally:
        app.dependency_overrides.clear()


def test_release_operations_projection_exposes_aligned_batch_and_custody(tmp_path):
    readiness_path = tmp_path / "readiness.json"
    readiness_payload = report()
    now = datetime.now(timezone.utc)
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_payload["release_batch_id"] = "run-123"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    preflight_path = tmp_path / "preflight.json"
    preflight_payload = {
        "report_version": "customer-pilot-preflight-v1",
        "generated_at": (now + timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
        "target": "pilot",
        "status": "ready",
        "failed": [],
        "not_run": [],
        "checks": _preflight()["checks"],
        "release_batch_id": "run-123",
    }
    _preflight_row(preflight_payload, "release_readiness")["observed"] = {
        "readiness_report_hash": hashlib.sha256(canonical_json(readiness_payload).encode()).hexdigest(),
    }
    preflight_payload["report_hash"] = hashlib.sha256(canonical_json(preflight_payload).encode()).hexdigest()
    preflight_path.write_text(json.dumps(preflight_payload), encoding="utf-8")
    custody_path = tmp_path / "custody.json"
    custody = build_custody_manifest(
        target="pilot",
        custody_id="custody-123",
        received_by="operator-1",
        release_batch_id="run-123",
        artifacts={"readiness": readiness_path, "preflight": preflight_path},
        generated_at=(now + timedelta(minutes=2)).isoformat().replace("+00:00", "Z"),
    )
    custody_path.write_text(json.dumps(custody), encoding="utf-8")
    projection = load_release_operations(
        str(readiness_path), preflight_path=str(preflight_path), custody_path=str(custody_path)
    )
    assert projection["release_batch_id"] == "run-123"
    assert projection["release_chain"]["schema_version"] == "release-chain-projection-v1"
    assert projection["release_chain"]["status"] == "ready"
    assert projection["release_chain"]["batch_status"] == "aligned"
    assert projection["release_chain"]["custody"]["status"] == "accepted"
    assert str(tmp_path) not in json.dumps(projection, ensure_ascii=False)


def test_release_operations_projects_customer_execution_scope(tmp_path):
    readiness_path = tmp_path / "readiness.json"
    readiness_payload = report()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_payload["release_batch_id"] = "run-chain"
    readiness_payload["tenant_id"] = "tenant-chain"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    receipt = {
        "receipt_version": "customer-execution-receipt-v1",
        "target": "pilot",
        "execution_id": "exec-chain",
        "release_batch_id": "run-chain",
        "tenant_id": "tenant-chain",
        "source": "customer-runner",
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "status": "passed",
        "attempt": 1,
        "lifecycle_status": "active",
        "supersedes_execution_id": None,
        "checks": [
            {"key": "oidc", "status": "passed", "reference": "oidc-chain", "evidence_hash": "a" * 64},
            {"key": "workspace_smoke", "status": "passed", "reference": "workspace-chain", "evidence_hash": "b" * 64},
        ],
    }
    receipt["receipt_hash"] = receipt_hash(receipt)
    receipt_path = tmp_path / "receipt.json"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    chain = build_execution_chain(
        target="pilot",
        receipt_paths=[receipt_path],
        release_batch_id="run-chain",
        tenant_id="tenant-chain",
        now=now,
    )
    chain_path = tmp_path / "chain.json"
    chain_path.write_text(json.dumps(chain), encoding="utf-8")

    projection = load_release_operations(
        str(readiness_path), customer_execution_chain_path=str(chain_path), expected_tenant_id="tenant-chain"
    )
    execution = projection["release_chain"]["customer_execution_chain"]
    assert execution["status"] == "passed"
    assert execution["required_checks"] == ["oidc", "workspace_smoke"]
    assert execution["attempt_count"] == 1
    assert execution["executions"][0]["execution_id"] == "exec-chain"
    assert str(tmp_path) not in json.dumps(projection, ensure_ascii=False)


def test_release_operations_classifies_invalid_customer_execution_chain(tmp_path):
    readiness_path = tmp_path / "readiness.json"
    readiness_payload = report()
    readiness_payload["generated_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    chain_path = tmp_path / "chain.json"
    chain_path.write_text(json.dumps({"chain_version": "wrong"}), encoding="utf-8")

    projection = load_release_operations(str(readiness_path), customer_execution_chain_path=str(chain_path))
    assert projection["release_chain"]["customer_execution_chain"]["status"] == "blocked"
    assert "customer_execution_chain_blocked" in projection["release_chain"]["failure_codes"]


def test_production_operations_blocks_when_customer_execution_chain_is_missing(tmp_path):
    now = datetime.now(timezone.utc)
    readiness_payload = report()
    readiness_payload.update({
        "production_status": "blocked",
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "tenant_id": "tenant-a",
        "release_batch_id": "run-production-001",
    })
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    projection = load_release_operations(str(readiness_path), expected_tenant_id="tenant-a", now=now)
    chain = projection["release_chain"]
    assert chain["target"] == "production"
    assert chain["customer_execution_chain"]["status"] == "not_configured"
    assert "customer_execution_chain_not_configured" in chain["failure_codes"]
    assert chain["status"] == "blocked"


def test_release_operations_projection_classifies_batch_mismatch(tmp_path):
    readiness_path = tmp_path / "readiness.json"
    readiness_payload = report()
    now = datetime.now(timezone.utc)
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_payload["release_batch_id"] = "run-123"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    preflight_path = tmp_path / "preflight.json"
    preflight_payload = {
        "report_version": "customer-pilot-preflight-v1",
        "generated_at": (now + timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
        "target": "pilot",
        "status": "ready",
        "failed": [],
        "not_run": [],
        "checks": [],
        "release_batch_id": "run-456",
    }
    preflight_payload["report_hash"] = hashlib.sha256(canonical_json(preflight_payload).encode()).hexdigest()
    preflight_path.write_text(json.dumps(preflight_payload), encoding="utf-8")
    projection = load_release_operations(str(readiness_path), preflight_path=str(preflight_path))
    assert projection["release_chain"]["status"] == "blocked"
    assert projection["release_chain"]["batch_status"] == "mismatch"
    assert "release_batch_mismatch" in projection["release_chain"]["failure_codes"]


def test_release_operations_projects_customer_acceptance_without_raw_details(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    readiness_payload = report()
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_payload["release_batch_id"] = "run-accept"
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    acceptance = build_acceptance(
        target="pilot",
        release_id="pilot-acceptance-1",
        release_batch_id="run-accept",
        tenant_id="tenant-a",
        decision="accepted",
        operator_id="runner-a",
        approver_id="auditor-a",
        rationale="已复核客户联演结果并完成下载后对账。",
        artifact_hashes={"bundle": "a" * 64},
        events=[{"event_type": "retry", "occurred_at": now.isoformat().replace("+00:00", "Z"), "actor_id": "runner-a", "note": "探针重试。"}],
        accepted_at=now.isoformat().replace("+00:00", "Z"),
    )
    acceptance_path = tmp_path / "acceptance.json"
    acceptance_path.write_text(json.dumps(acceptance), encoding="utf-8")
    projection = load_release_operations(
        str(readiness_path),
        acceptance_path=str(acceptance_path),
        expected_tenant_id="tenant-a",
    )
    projected = projection["release_chain"]["customer_acceptance"]
    assert projected["status"] == "accepted"
    assert projected["event_types"] == ["retry"]
    assert projected["acceptance_hash"] == acceptance["acceptance_hash"]
    assert "已复核客户联演结果" not in json.dumps(projection, ensure_ascii=False)
    assert str(tmp_path) not in json.dumps(projection)


def test_release_operations_blocks_late_customer_acceptance_submission(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    readiness_payload = report()
    readiness_payload.update({
        "generated_at": (now - timedelta(hours=10)).isoformat().replace("+00:00", "Z"),
        "release_batch_id": "run-sla-late",
    })
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    acceptance = build_acceptance(
        target="pilot",
        release_id="pilot-sla-late",
        release_batch_id="run-sla-late",
        tenant_id="tenant-a",
        decision="accepted",
        operator_id="runner-a",
        approver_id="auditor-a",
        rationale="已完成联演，但客户批准晚于约定提交时限。",
        artifact_hashes={"bundle": "a" * 64},
        accepted_at=(now - timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
    )
    acceptance_path = tmp_path / "acceptance.json"
    acceptance_path.write_text(json.dumps(acceptance), encoding="utf-8")

    projection = load_release_operations(
        str(readiness_path),
        acceptance_path=str(acceptance_path),
        expected_tenant_id="tenant-a",
        acceptance_submission_sla_hours=4,
        now=now,
    )
    sla = projection["release_chain"]["customer_acceptance"]["sla"]
    assert sla["submission_status"] == "overdue"
    assert sla["started_from"] == "readiness"
    assert "customer_acceptance_submission_overdue" in projection["release_chain"]["failure_codes"]
    assert projection["release_chain"]["status"] == "blocked"


def test_release_operations_blocks_missing_acceptance_after_submission_deadline(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    readiness_payload = report()
    readiness_payload["generated_at"] = (now - timedelta(hours=5)).isoformat().replace("+00:00", "Z")
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")

    projection = load_release_operations(
        str(readiness_path),
        acceptance_submission_sla_hours="4",
        now=now,
    )
    acceptance = projection["release_chain"]["customer_acceptance"]
    assert acceptance["status"] == "not_configured"
    assert acceptance["sla"]["submission_status"] == "overdue"
    assert "customer_acceptance_submission_overdue" in projection["release_chain"]["failure_codes"]


def test_release_operations_tracks_conditional_acceptance_remediation_sla(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    readiness_payload = report()
    readiness_payload.update({
        "generated_at": (now - timedelta(hours=12)).isoformat().replace("+00:00", "Z"),
        "release_batch_id": "run-sla-remediation",
    })
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    acceptance = build_acceptance(
        target="pilot",
        release_id="pilot-sla-remediation",
        release_batch_id="run-sla-remediation",
        tenant_id="tenant-a",
        decision="conditional",
        operator_id="runner-a",
        approver_id="auditor-a",
        rationale="已完成初审并要求在约定时限内补充整改证据。",
        artifact_hashes={"bundle": "a" * 64},
        accepted_at=(now - timedelta(hours=6)).isoformat().replace("+00:00", "Z"),
    )
    acceptance_path = tmp_path / "acceptance.json"
    acceptance_path.write_text(json.dumps(acceptance), encoding="utf-8")

    projection = load_release_operations(
        str(readiness_path),
        acceptance_path=str(acceptance_path),
        expected_tenant_id="tenant-a",
        acceptance_submission_sla_hours=24,
        acceptance_remediation_sla_hours=4,
        now=now,
    )
    sla = projection["release_chain"]["customer_acceptance"]["sla"]
    assert sla["submission_status"] == "met"
    assert sla["remediation_status"] == "overdue"
    assert "customer_acceptance_remediation_overdue" in projection["release_chain"]["failure_codes"]


def test_release_operations_blocks_invalid_acceptance_sla_policy(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    readiness_payload = report()
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")

    projection = load_release_operations(
        str(readiness_path),
        acceptance_submission_sla_hours="four",
        now=now,
    )
    assert projection["release_chain"]["customer_acceptance"]["sla"]["status"] == "invalid"
    assert "customer_acceptance_sla_invalid" in projection["release_chain"]["failure_codes"]


def test_release_operations_returns_stable_empty_event_log_projection(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    readiness_payload = report()
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")

    projection = load_release_operations(str(readiness_path), now=now)
    assert projection["release_event_log"] == {
        "status": "not_configured",
        "event_count": 0,
        "timeline": [],
        "failures": [],
    }


def test_release_operations_projects_trusted_event_signature_without_key_material(tmp_path):
    now = datetime.now(timezone.utc)
    readiness_payload = report()
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_payload["release_batch_id"] = "run-123"
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    event_log, directory = _signed_log_and_directory(now)
    event_path = tmp_path / "event-log.json"
    directory_path = tmp_path / "trust-directory.json"
    event_path.write_text(json.dumps(event_log), encoding="utf-8")
    directory_path.write_text(json.dumps(directory), encoding="utf-8")

    projection = load_release_operations(
        str(readiness_path),
        event_log_path=str(event_path),
        expected_tenant_id="tenant-a",
        trust_directory_path=str(directory_path),
        expected_trust_directory_hash=directory["directory_hash"],
    )
    release_log = projection["release_event_log"]
    assert release_log["status"] == "accepted"
    assert release_log["tenant_id"] == "tenant-a"
    assert release_log["signature"]["trust_status"] == "verified"
    assert release_log["trust_directory"]["status"] == "verified"
    serialized = json.dumps(projection, ensure_ascii=False)
    assert '"public_key":' not in serialized
    assert str(tmp_path) not in serialized


def test_release_operations_blocks_event_log_tenant_or_trust_directory_drift(tmp_path):
    now = datetime.now(timezone.utc)
    readiness_payload = report()
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_payload["release_batch_id"] = "run-123"
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    event_log, directory = _signed_log_and_directory(now)
    event_path = tmp_path / "event-log.json"
    directory_path = tmp_path / "trust-directory.json"
    event_path.write_text(json.dumps(event_log), encoding="utf-8")
    directory_path.write_text(json.dumps(directory), encoding="utf-8")

    tenant_drift = load_release_operations(
        str(readiness_path),
        event_log_path=str(event_path),
        expected_tenant_id="tenant-b",
        trust_directory_path=str(directory_path),
    )
    assert tenant_drift["release_event_log"]["status"] == "blocked"
    assert "event_log_blocked" in tenant_drift["release_chain"]["failure_codes"]

    directory_drift = load_release_operations(
        str(readiness_path),
        event_log_path=str(event_path),
        expected_tenant_id="tenant-a",
        trust_directory_path=str(directory_path),
        expected_trust_directory_hash="0" * 64,
    )
    assert directory_drift["release_event_log"]["status"] == "blocked"
    assert directory_drift["release_event_log"]["trust_directory"]["status"] == "invalid"


def test_release_operations_projection_exposes_archive_and_non_mutating_rollback_decision(tmp_path):
    now = datetime.now(timezone.utc)
    readiness_path = tmp_path / "readiness.json"
    readiness_payload = report()
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_payload["release_batch_id"] = "run-123"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    preflight_path = tmp_path / "preflight.json"
    preflight_payload = {
        "report_version": "customer-pilot-preflight-v1",
        "generated_at": (now + timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
        "target": "pilot",
        "status": "ready",
        "failed": [],
        "not_run": [],
        "checks": _preflight()["checks"],
        "release_batch_id": "run-123",
    }
    _preflight_row(preflight_payload, "release_readiness")["observed"] = {
        "readiness_report_hash": hashlib.sha256(canonical_json(readiness_payload).encode()).hexdigest(),
    }
    preflight_payload["report_hash"] = hashlib.sha256(canonical_json(preflight_payload).encode()).hexdigest()
    preflight_path.write_text(json.dumps(preflight_payload), encoding="utf-8")
    archive = {
        "archive_version": "release-evidence-archive-v1",
        "generated_at": (now + timedelta(minutes=2)).isoformat().replace("+00:00", "Z"),
        "release_id": "pilot-123",
        "target": "pilot",
        "status": "ready",
        "artifacts": [{"kind": "readiness", "filename": "readiness.json", "content_hash": "a" * 64}],
        "rollback": {"status": "not_executed", "previous_release_required": True},
    }
    archive["archive_hash"] = hashlib.sha256(canonical_json(archive).encode()).hexdigest()
    archive_path = tmp_path / "archive.json"
    archive_path.write_text(json.dumps(archive), encoding="utf-8")
    projection = load_release_operations(
        str(readiness_path), preflight_path=str(preflight_path), archive_path=str(archive_path)
    )
    assert projection["release_archive"]["status"] == "ready"
    assert projection["release_archive"]["release_id"] == "pilot-123"
    assert projection["rollback_decision"]["decision"] == "clear"
    assert projection["rollback_decision"]["recommended_action"] == "continue_release"
    assert projection["rollback_decision"]["can_auto_execute"] is False
    assert projection["rollback_decision"]["rollback_reference_available"] is True
    assert str(tmp_path) not in json.dumps(projection)


def test_signed_preflight_is_projected_without_false_hash_failure(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    private = Ed25519PrivateKey.generate()
    private_b64 = base64.b64encode(private.private_bytes_raw()).decode("ascii")
    preflight = build_preflight_report(
        target="pilot",
        env={
            "APP_ENV": "staging",
            "AUTH_MODE": "oidc",
            "VITE_AUTH_MODE": "oidc",
            "AUTO_CREATE_SCHEMA": "false",
            "OIDC_ISSUER": "https://identity.customer.example/realm",
            "OIDC_AUDIENCE": "risk-platform-api",
            "OIDC_JWKS_URL": "https://identity.customer.example/realm/certs",
            "DATABASE_URL": "postgresql+psycopg://platform:secret@db.internal:5432/risk",
        },
        release_batch_id="run-signed",
        signing_private_key=private_b64,
        signing_key_id="preflight-key-v1",
        now=now,
    )
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    readiness_path = tmp_path / "readiness.json"
    readiness_payload = report()
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_payload["release_batch_id"] = "run-signed"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")

    projection = load_release_operations(str(readiness_path), preflight_path=str(preflight_path))

    assert projection["release_chain"]["preflight"]["status"] == preflight["status"]
    assert projection["release_chain"]["preflight"]["verification_failures"] == []
    assert projection["release_chain"]["preflight"]["signature"]["status"] == "present"
    assert '"public_key":' not in json.dumps(projection, ensure_ascii=False)


def test_tampered_signed_preflight_is_blocked_by_operations_projection(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    private = Ed25519PrivateKey.generate()
    private_b64 = base64.b64encode(private.private_bytes_raw()).decode("ascii")
    preflight = build_preflight_report(
        target="pilot",
        env={
            "APP_ENV": "staging",
            "AUTH_MODE": "oidc",
            "VITE_AUTH_MODE": "oidc",
            "AUTO_CREATE_SCHEMA": "false",
            "OIDC_ISSUER": "https://identity.customer.example/realm",
            "OIDC_AUDIENCE": "risk-platform-api",
            "OIDC_JWKS_URL": "https://identity.customer.example/realm/certs",
            "DATABASE_URL": "postgresql+psycopg://platform:secret@db.internal:5432/risk",
        },
        release_batch_id="run-tampered",
        signing_private_key=private_b64,
        signing_key_id="preflight-key-v1",
        now=now,
    )
    preflight["signature"]["value"] = preflight["signature"]["value"][:-2] + "aa"
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    readiness_path = tmp_path / "readiness.json"
    readiness_payload = report()
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_payload["release_batch_id"] = "run-tampered"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")

    projection = load_release_operations(str(readiness_path), preflight_path=str(preflight_path))

    assert projection["release_chain"]["preflight"]["status"] == "invalid"
    assert projection["release_chain"]["preflight"]["signature"]["status"] == "invalid"
    assert "preflight_invalid" in projection["release_chain"]["failure_codes"]


def test_local_preflight_diagnostic_is_invalid_in_operations_projection(tmp_path):
    preflight = build_preflight_report(
        target="pilot",
        env={
            "APP_ENV": "staging", "AUTH_MODE": "oidc", "VITE_AUTH_MODE": "oidc",
            "AUTO_CREATE_SCHEMA": "false", "OIDC_ISSUER": "https://identity.example.test/realm",
            "OIDC_AUDIENCE": "risk-platform", "OIDC_JWKS_URL": "https://identity.example.test/keys",
            "DATABASE_URL": "postgresql+psycopg://ocean@/platform_local?host=/private/tmp/pg&port=55432",
            "DATABASE_EXPECTED_HOST": "/private/tmp/pg", "DATABASE_EXPECTED_NAME": "platform_local",
            "DATABASE_EXPECTED_SCHEMA": "public", "DATABASE_EXPECTED_ROLE": "ocean",
        },
        now=datetime.now(timezone.utc),
    )
    preflight["customer_evidence"] = False
    preflight["execution_scope"] = "local-postgresql-read-only"
    preflight["status"] = "ready"
    preflight.pop("report_hash", None)
    preflight["report_hash"] = hashlib.sha256(canonical_json(preflight).encode()).hexdigest()
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps({"report_version": "pilot-readiness-v1", "pilot_status": "incomplete", "production_status": "incomplete", "checks": []}), encoding="utf-8")
    projection = load_release_operations(str(readiness_path), preflight_path=str(preflight_path))
    preflight_projection = projection["release_chain"]["preflight"]
    assert preflight_projection["status"] == "invalid"
    assert preflight_projection["customer_evidence"] is False
    assert any("非客户 evidence" in item for item in preflight_projection["verification_failures"])


def test_preflight_projection_requires_and_reports_trusted_signing_directory(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    private = Ed25519PrivateKey.generate()
    private_b64 = base64.b64encode(private.private_bytes_raw()).decode("ascii")
    preflight = build_preflight_report(
        target="pilot",
        env={
            "APP_ENV": "staging",
            "AUTH_MODE": "oidc",
            "VITE_AUTH_MODE": "oidc",
            "AUTO_CREATE_SCHEMA": "false",
            "OIDC_ISSUER": "https://identity.customer.example/realm",
            "OIDC_AUDIENCE": "risk-platform-api",
            "OIDC_JWKS_URL": "https://identity.customer.example/realm/certs",
            "DATABASE_URL": "postgresql+psycopg://platform:secret@db.internal:5432/risk",
        },
        release_batch_id="run-trusted",
        signing_private_key=private_b64,
        signing_key_id="preflight-key-v1",
        now=now,
    )
    signature = preflight["signature"]
    trust_directory = {
        "schema_version": TRUST_DIRECTORY_SCHEMA_VERSION,
        "directory_id": "customer-preflight-keys-2026q4",
        "issuer": "customer-kms",
        "published_at": "2026-10-01T00:00:00Z",
        "keys": [{
            "key_id": signature["key_id"],
            "algorithm": ED25519_SIGNATURE_ALGORITHM,
            "public_key": signature["public_key"],
            "public_key_fingerprint": public_key_fingerprint(signature["public_key"]),
            "status": "active",
            "not_before": "2026-01-01T00:00:00Z",
            "not_after": "2027-01-01T00:00:00Z",
        }],
    }
    trust_directory["directory_hash"] = directory_hash(trust_directory)
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    trust_path = tmp_path / "trust.json"
    trust_path.write_text(json.dumps(trust_directory), encoding="utf-8")
    readiness_path = tmp_path / "readiness.json"
    readiness_payload = report()
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_payload["release_batch_id"] = "run-trusted"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")

    projection = load_release_operations(
        str(readiness_path),
        preflight_path=str(preflight_path),
        trust_directory_path=str(trust_path),
        expected_trust_directory_hash=trust_directory["directory_hash"],
    )

    preflight_projection = projection["release_chain"]["preflight"]
    assert preflight_projection["verification_failures"] == []
    assert preflight_projection["signature"]["trust_status"] == "verified"
    assert preflight_projection["trust_directory"]["status"] == "verified"
    assert '"public_key":' not in json.dumps(projection, ensure_ascii=False)


def test_preflight_projection_blocks_unknown_key_in_trusted_directory(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    private = Ed25519PrivateKey.generate()
    private_b64 = base64.b64encode(private.private_bytes_raw()).decode("ascii")
    preflight = build_preflight_report(
        target="pilot",
        env={
            "APP_ENV": "staging",
            "AUTH_MODE": "oidc",
            "VITE_AUTH_MODE": "oidc",
            "AUTO_CREATE_SCHEMA": "false",
            "OIDC_ISSUER": "https://identity.customer.example/realm",
            "OIDC_AUDIENCE": "risk-platform-api",
            "OIDC_JWKS_URL": "https://identity.customer.example/realm/certs",
            "DATABASE_URL": "postgresql+psycopg://platform:secret@db.internal:5432/risk",
        },
        release_batch_id="run-unknown-key",
        signing_private_key=private_b64,
        signing_key_id="preflight-key-v1",
        now=now,
    )
    other_private = Ed25519PrivateKey.generate()
    other_public = base64.b64encode(other_private.public_key().public_bytes_raw()).decode("ascii")
    trust_directory = {
        "schema_version": TRUST_DIRECTORY_SCHEMA_VERSION,
        "directory_id": "customer-preflight-keys-2026q4",
        "issuer": "customer-kms",
        "published_at": "2026-10-01T00:00:00Z",
        "keys": [{
            "key_id": "different-key",
            "algorithm": ED25519_SIGNATURE_ALGORITHM,
            "public_key": other_public,
            "public_key_fingerprint": public_key_fingerprint(other_public),
            "status": "active",
            "not_before": "2026-01-01T00:00:00Z",
            "not_after": "2027-01-01T00:00:00Z",
        }],
    }
    trust_directory["directory_hash"] = directory_hash(trust_directory)
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    trust_path = tmp_path / "trust.json"
    trust_path.write_text(json.dumps(trust_directory), encoding="utf-8")
    readiness_path = tmp_path / "readiness.json"
    readiness_payload = report()
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_payload["release_batch_id"] = "run-unknown-key"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")

    projection = load_release_operations(
        str(readiness_path), preflight_path=str(preflight_path), trust_directory_path=str(trust_path)
    )

    preflight_projection = projection["release_chain"]["preflight"]
    assert preflight_projection["status"] == "invalid"
    assert preflight_projection["signature"]["trust_status"] == "blocked"
    assert any("受信目录" in item for item in preflight_projection["verification_failures"])


def test_invalid_trust_directory_blocks_chain_even_without_event_log(tmp_path):
    readiness_path = tmp_path / "readiness.json"
    readiness_payload = report()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_payload["release_batch_id"] = "run-trust-invalid"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    trust_path = tmp_path / "trust.json"
    trust_path.write_text(json.dumps({"schema_version": "wrong"}), encoding="utf-8")

    projection = load_release_operations(
        str(readiness_path),
        trust_directory_path=str(trust_path),
        expected_trust_directory_hash="a" * 64,
    )

    assert projection["release_chain"]["status"] == "blocked"
    assert "trust_directory_invalid" in projection["release_chain"]["failure_codes"]


def test_release_operations_projection_blocks_tampered_archive_and_recommends_stop(tmp_path):
    now = datetime.now(timezone.utc)
    readiness_path = tmp_path / "readiness.json"
    readiness_payload = report()
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_payload["release_batch_id"] = "run-123"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    preflight_path = tmp_path / "preflight.json"
    preflight_payload = {
        "report_version": "customer-pilot-preflight-v1",
        "generated_at": (now + timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
        "target": "pilot",
        "status": "ready",
        "failed": [],
        "not_run": [],
        "checks": [],
        "release_batch_id": "run-456",
    }
    preflight_payload["report_hash"] = hashlib.sha256(canonical_json(preflight_payload).encode()).hexdigest()
    preflight_path.write_text(json.dumps(preflight_payload), encoding="utf-8")
    archive_path = tmp_path / "archive.json"
    archive_path.write_text(json.dumps({
        "archive_version": "release-evidence-archive-v1",
        "target": "pilot",
        "status": "ready",
        "release_id": "pilot-123",
        "archive_hash": "0" * 64,
    }), encoding="utf-8")
    projection = load_release_operations(
        str(readiness_path), preflight_path=str(preflight_path), archive_path=str(archive_path)
    )
    assert projection["release_chain"]["status"] == "blocked"
    assert projection["release_archive"]["status"] == "blocked"
    assert projection["rollback_decision"]["recommended_action"] == "stop_release_before_activation"
    assert projection["rollback_decision"]["can_auto_execute"] is False


def test_release_operations_projection_exposes_archive_history_diff_without_paths(tmp_path):
    archive_dir = tmp_path / "history"
    archive_dir.mkdir()

    def write_archive(filename: str, release_id: str, generated_at: str, kinds: list[str]) -> None:
        payload = {
            "archive_version": "release-evidence-archive-v1",
            "generated_at": generated_at,
            "release_id": release_id,
            "target": "pilot",
            "status": "ready",
            "artifacts": [{"kind": kind, "filename": f"{kind}.json", "content_hash": "a" * 64} for kind in kinds],
            "rollback": {"status": "not_executed", "previous_release_required": True},
        }
        payload["archive_hash"] = hashlib.sha256(canonical_json(payload).encode()).hexdigest()
        (archive_dir / filename).write_text(json.dumps(payload), encoding="utf-8")

    write_archive("release-001.json", "pilot-001", "2026-10-04T10:00:00Z", ["readiness"])
    write_archive("release-002.json", "pilot-002", "2026-10-05T10:00:00Z", ["readiness", "runtime-identity"])
    projection = load_release_operations(None, archive_history_path=str(archive_dir))
    history = projection["release_archive_history"]
    assert history["status"] == "loaded"
    assert history["comparison"]["status"] == "available"
    assert history["comparison"]["current_release_id"] == "pilot-002"
    assert history["comparison"]["previous_release_id"] == "pilot-001"
    assert history["comparison"]["artifact_kinds_added"] == ["runtime-identity"]
    assert str(archive_dir) not in json.dumps(projection)


def test_release_operations_projection_exposes_verified_event_log(tmp_path):
    now = datetime.now(timezone.utc)
    event_path = tmp_path / "release-events.json"
    event_payload = build_release_event_log(
        release_id="pilot-123",
        target="pilot",
        events=[
            {
                "event_id": "evt-001",
                "event_type": "published",
                "occurred_at": (now - timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
                "actor_role": "release-bot",
                "change_ticket_ref": "chg-1001",
                "reason_code": "approved_release",
            }
        ],
        generated_at=now.isoformat().replace("+00:00", "Z"),
    )
    event_path.write_text(json.dumps(event_payload), encoding="utf-8")
    projection = load_release_operations(None, event_log_path=str(event_path))
    assert projection["release_event_log"]["status"] == "accepted"
    assert projection["release_event_log"]["rollback_state"] == "active"
    assert projection["release_event_log"]["timeline"][0]["event_type"] == "published"
    assert str(tmp_path) not in json.dumps(projection)


def test_production_event_lifecycle_failure_is_projected_as_actionable_code(tmp_path):
    now = datetime.now(timezone.utc)
    readiness_payload = report()
    readiness_payload["production_status"] = "blocked"
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    event_payload = build_release_event_log(
        release_id="production-123",
        target="production",
        events=[
            {"event_id": "evt-published", "event_type": "published", "occurred_at": (now - timedelta(minutes=2)).isoformat().replace("+00:00", "Z")},
            {"event_id": "evt-executed", "event_type": "rollback_executed", "occurred_at": (now - timedelta(minutes=1)).isoformat().replace("+00:00", "Z")},
        ],
        generated_at=now.isoformat().replace("+00:00", "Z"),
        now=now,
    )
    event_path = tmp_path / "event-log.json"
    event_path.write_text(json.dumps(event_payload), encoding="utf-8")
    projection = load_release_operations(str(readiness_path), event_log_path=str(event_path))
    assert projection["release_event_log"]["status"] == "blocked"
    assert "event_lifecycle_invalid" in projection["release_chain"]["failure_codes"]


def test_duplicate_event_id_is_projected_as_distinct_failure_code(tmp_path):
    now = datetime.now(timezone.utc)
    readiness_payload = report()
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    event_payload = build_release_event_log(
        release_id="pilot-duplicate-event",
        target="pilot",
        events=[
            {"event_id": "evt-1", "event_type": "published", "occurred_at": (now - timedelta(minutes=2)).isoformat().replace("+00:00", "Z")},
            {"event_id": "evt-2", "event_type": "rollback_review_requested", "occurred_at": (now - timedelta(minutes=1)).isoformat().replace("+00:00", "Z")},
        ],
        generated_at=now.isoformat().replace("+00:00", "Z"),
        now=now,
    )
    event_payload["events"][1]["event_id"] = "evt-1"
    event_path = tmp_path / "event-log.json"
    event_path.write_text(json.dumps(event_payload), encoding="utf-8")
    projection = load_release_operations(str(readiness_path), event_log_path=str(event_path))
    assert projection["release_event_log"]["status"] == "blocked"
    assert "event_duplicate" in projection["release_chain"]["failure_codes"]


def test_conditional_acceptance_must_acknowledge_release_failure_codes(tmp_path):
    now = datetime.now(timezone.utc)
    readiness_payload = report()
    readiness_payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    event_payload = build_release_event_log(
        release_id="pilot-acceptance-failure",
        target="pilot",
        events=[
            {"event_id": "evt-1", "event_type": "published", "occurred_at": (now - timedelta(minutes=2)).isoformat().replace("+00:00", "Z")},
            {"event_id": "evt-2", "event_type": "rollback_review_requested", "occurred_at": (now - timedelta(minutes=1)).isoformat().replace("+00:00", "Z")},
        ],
        generated_at=now.isoformat().replace("+00:00", "Z"),
        now=now,
    )
    event_payload["events"][1]["event_id"] = "evt-1"
    event_path = tmp_path / "event-log.json"
    event_path.write_text(json.dumps(event_payload), encoding="utf-8")
    acceptance = build_acceptance(
        target="pilot",
        release_id="pilot-acceptance-failure",
        release_batch_id="run-130",
        tenant_id="tenant-a",
        decision="conditional",
        operator_id="runner",
        approver_id="auditor",
        rationale="已知悉重复事件，等待客户变更系统完成幂等修复。",
        artifact_hashes={"bundle": "a" * 64},
        accepted_at=now.isoformat().replace("+00:00", "Z"),
    )
    acceptance_path = tmp_path / "acceptance.json"
    acceptance_path.write_text(json.dumps(acceptance), encoding="utf-8")
    projection = load_release_operations(
        str(readiness_path), event_log_path=str(event_path), acceptance_path=str(acceptance_path)
    )
    assert "event_duplicate" in projection["release_chain"]["failure_codes"]
    assert "customer_acceptance_missing_failure_ack" in projection["release_chain"]["failure_codes"]


def test_release_operations_projects_approved_customer_acceptance_sla_policy(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    readiness_payload = report()
    readiness_payload.update({
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "tenant_id": "tenant-a",
    })
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    policy = seal_policy({
        "policy_version": "customer-acceptance-sla-policy-v1",
        "target": "pilot",
        "tenant_id": "tenant-a",
        "policy_ref": "sla-2026q4",
        "approval_reference": "cab-1842",
        "submission_hours": 24,
        "remediation_hours": 48,
        "status": "approved",
        "effective_from": (now - timedelta(days=1)).isoformat().replace("+00:00", "Z"),
        "expires_at": (now + timedelta(days=30)).isoformat().replace("+00:00", "Z"),
        "approved_by": "risk-governance",
        "approved_at": (now - timedelta(days=2)).isoformat().replace("+00:00", "Z"),
    })
    policy_path = tmp_path / "sla-policy.json"
    policy_path.write_text(json.dumps(policy), encoding="utf-8")

    projection = load_release_operations(
        str(readiness_path),
        acceptance_sla_policy_path=str(policy_path),
        expected_tenant_id="tenant-a",
        now=now,
    )

    sla = projection["release_chain"]["customer_acceptance"]["sla"]
    assert sla["submission_hours"] == 24
    assert sla["policy"]["status"] == "approved"
    assert sla["policy"]["policy_ref"] == "sla-2026q4"
    assert sla["policy"]["remediation_hours"] == 48
    assert "approval_reference" not in sla["policy"]


def test_release_operations_blocks_sla_environment_drift_from_approved_policy(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    readiness_payload = report()
    readiness_payload.update({"generated_at": now.isoformat().replace("+00:00", "Z"), "tenant_id": "tenant-a"})
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness_payload), encoding="utf-8")
    policy = seal_policy({
        "policy_version": "customer-acceptance-sla-policy-v1",
        "target": "pilot",
        "tenant_id": "tenant-a",
        "policy_ref": "sla-2026q4",
        "approval_reference": "cab-1842",
        "submission_hours": 24,
        "remediation_hours": 48,
        "status": "approved",
        "effective_from": (now - timedelta(days=1)).isoformat().replace("+00:00", "Z"),
        "expires_at": (now + timedelta(days=30)).isoformat().replace("+00:00", "Z"),
        "approved_by": "risk-governance",
        "approved_at": (now - timedelta(days=2)).isoformat().replace("+00:00", "Z"),
    })
    policy_path = tmp_path / "sla-policy.json"
    policy_path.write_text(json.dumps(policy), encoding="utf-8")

    projection = load_release_operations(
        str(readiness_path),
        acceptance_sla_policy_path=str(policy_path),
        expected_tenant_id="tenant-a",
        acceptance_submission_sla_hours=12,
        now=now,
    )

    assert projection["release_chain"]["customer_acceptance"]["sla"]["status"] == "invalid"
    assert "customer_acceptance_sla_invalid" in projection["release_chain"]["failure_codes"]


def test_preparation_catalog_uses_current_specs_not_report_declarations(tmp_path):
    from scripts.pilot_readiness import EVIDENCE_SPECS

    expected = load_release_readiness(None)["evidence_requirements"]
    path = tmp_path / "catalog.json"
    payload = report()
    payload["evidence_requirements"] = [{"key": "fake", "artifact": "/private/secret"}]
    payload["checks"][0]["pilot_required"] = False
    payload["checks"][0]["production_required"] = False
    original = json.dumps(payload).encode()
    path.write_bytes(original)
    projected = load_release_readiness(str(path))
    assert projected["evidence_requirements"] == expected
    assert sum(item["pilot_required"] for item in expected) == 5
    assert sum(item["pilot_required"] or item["production_required"] for item in expected) == 7
    assert {item["key"] for item in expected} == {spec.key for spec in EVIDENCE_SPECS}
    assert "/private/secret" not in json.dumps(projected)
    assert path.read_bytes() == original
    # A consumer cannot mutate the next request's catalog.
    projected["evidence_requirements"][0]["pilot_required"] = False
    assert load_release_readiness(None)["evidence_requirements"] == expected


def test_preparation_catalog_remains_available_with_invalid_and_stale_reports(tmp_path):
    expected = load_release_readiness(None)["evidence_requirements"]
    path = tmp_path / "report.json"
    for contents, status in [(b"{", "invalid"), (b'{"report_version":"old"}', "invalid")]:
        path.write_bytes(contents)
        result = load_release_readiness(str(path))
        assert result["status"] == status
        assert result["evidence_requirements"] == expected
        assert path.read_bytes() == contents
    payload = report()
    payload["generated_at"] = "2020-01-01T00:00:00Z"
    path.write_text(json.dumps(payload), encoding="utf-8")
    result = load_release_readiness(str(path))
    assert result["status"] == "stale"
    assert result["evidence_requirements"] == expected


def test_malformed_intake_keeps_operations_api_available_and_drops_untrusted_fields(tmp_path):
    payload = report()
    payload["intake"] = {
        "status": {"state": "private-sentinel"},
        "target": "pilot",
        "manifest_hash": {"hash": "private-sentinel"},
        "accepted": ["oidc", {"kind": "private-sentinel"}],
        "missing": 12,
        "invalid": ["workspace", "oidc"],
        "failures": {"detail": "private-sentinel"},
    }
    path = tmp_path / "report.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    try:
        with patch.dict(os.environ, {"PILOT_READINESS_REPORT_PATH": str(path)}):
            app.dependency_overrides[get_current_principal] = lambda: Principal(
                subject="auditor", name="审计人员", roles=("auditor",), permissions=frozenset({"audit:view"}),
                tenant_id="tenant-test", client_id="platform-console",
            )
            response = TestClient(app).get("/api/v1/operations/release-readiness")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    result = response.json()
    assert result["release_authorized"] is False
    assert result["checks"] and result["evidence_requirements"]
    assert result["status"] == "blocked" and result["current_gate"]["pilot"]["passed"] is False
    intake = result["intake"]
    assert intake["status"] == "invalid" and intake["target"] == "pilot"
    assert intake["manifest_hash"] == "" and intake["accepted"] == []
    assert intake["invalid"] == ["workspace"] and intake["missing"] == []
    assert intake["failures"] == ["摄取清单摘要格式异常，请核对原始清单及目标。"]
    assert "private-sentinel" not in response.text


def test_operations_production_gate_requires_production_execution_binding(tmp_path):
    payload = report()
    payload.update(production_status="ready", release_batch_id="production-batch")
    intake = {"status": "passed", "target": "production", "release_batch_id": "production-batch",
              "accepted": ["oidc", "workspace", "backup"], "missing": [], "invalid": [], "failures": []}
    payload["intake"] = intake
    path = tmp_path / "readiness.json"
    for binding in (False, True):
        if binding:
            intake["execution_bound"] = binding
        path.write_text(json.dumps(payload), encoding="utf-8")
        result = load_release_readiness(str(path))
        assert result["production_status"] == "ready"
        assert result["current_gate"]["production"] == {
            "passed": binding, "failure_count": 0 if binding else 1,
            "intake_reason_codes": [] if binding else ["intake_execution_unverified"],
        }
        assert result["current_gate"]["pilot"]["passed"] is True
        assert result["release_authorized"] is False


def test_preflight_projection_exposes_only_verified_same_batch_intake_reason(tmp_path):
    from backend.release_readiness import _preflight_projection
    from scripts.customer_pilot_preflight import build_preflight_report
    from scripts.intake_customer_evidence import intake_customer_evidence
    from test_intake_customer_evidence import write_payloads

    source, evidence = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source, target="pilot")
    (source / "private-browser-artifact.json").touch()
    intake_customer_evidence(source, evidence, target="pilot", source="synthetic-test", commit_sha="test",
                             tenant_id="tenant-a", release_batch_id="batch-a")
    payload = build_preflight_report(
        target="pilot", evidence_dir=evidence, intake_manifest=evidence / "intake-manifest.json",
        env={}, release_batch_id="batch-a", expected_tenant_id="tenant-a",
    )
    path = tmp_path / "preflight.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    for target, batch, tenant, visible in (
        ("pilot", "batch-a", "tenant-a", True),
        ("pilot", "batch-b", "tenant-a", False),
        ("production", "batch-a", "tenant-a", False),
        ("pilot", None, "tenant-a", False),
        ("pilot", "batch-a", "tenant-b", False),
    ):
        public = _preflight_projection(str(path), target=target, expected_release_batch_id=batch, expected_tenant_id=tenant)
        assert (public.get("intake_reason_code") == "intake_unrecognized_input") is visible
        if visible:
            assert "evidence_intake" in public["failed"]
            assert "database_probe" in public["not_run"]
        else:
            assert public["failed"] == public["not_run"] == []
        assert "private-browser-artifact" not in json.dumps(public)
    payload["report_hash"] = "0" * 64
    path.write_text(json.dumps(payload), encoding="utf-8")
    invalid = _preflight_projection(str(path), target="pilot", expected_release_batch_id="batch-a", expected_tenant_id="tenant-a")
    assert invalid["status"] == "invalid"
    assert "intake_reason_code" not in invalid
    assert invalid["failed"] == invalid["not_run"] == []


@pytest.mark.parametrize("failure", ["legacy_summary", "database_not_run", "review_preparation"])
def test_operations_blocks_incomplete_final_checks_without_mislabeling_signature(tmp_path, failure):
    from scripts.customer_pilot_preflight import _sign_report

    now = datetime.now(timezone.utc)
    ready = report()
    ready.update(generated_at=now.isoformat(), release_batch_id="run-655")
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(ready), encoding="utf-8")
    payload = _preflight(release_batch_id="run-655")
    payload["generated_at"] = now.isoformat()
    if failure == "legacy_summary":
        payload["checks"] = []
    elif failure == "database_not_run":
        _preflight_row(payload, "database_probe").update(required=False, status="not_run")
    else:
        payload.update(purpose="review_preparation", release_authorized=False)
    payload.pop("report_hash")
    payload["report_hash"] = hashlib.sha256(canonical_json(payload).encode()).hexdigest()
    private = base64.b64encode(Ed25519PrivateKey.generate().private_bytes_raw()).decode()
    _sign_report(payload, private, "synthetic-test-key")
    path = tmp_path / "preflight.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    result = load_release_operations(str(readiness_path), preflight_path=str(path), now=now)
    chain = result["release_chain"]
    assert result["release_authorized"] is False
    assert chain["status"] == "blocked" and chain["batch_status"] == "aligned"
    assert "preflight_blocked" in chain["failure_codes"]
    preflight = chain["preflight"]
    assert preflight["status"] == "blocked"
    assert preflight["signature"]["status"] == "present"  # Signature integrity differs from fulfillment.
    assert preflight["verification_failures"] == []
    assert "checks" not in preflight
    assert "重新执行" in preflight["final_check_failures"][0]


def test_only_unique_required_preflight_rows_become_tasks():
    from backend.release_readiness import _preflight_tasks

    row = {"key": "database_probe", "status": "failed", "required": True}
    payload = {"failed": ["database_probe", "private-sentinel", "trust_directory", "release_readiness"],
               "checks": [row, row, dict(row, key="private-sentinel"), dict(row, key="trust_directory", required=False),
                          dict(row, key="release_readiness", status="passed")]}
    assert _preflight_tasks(payload, "failed") == []


def test_operations_requires_final_preflight_to_match_exact_readiness_snapshot(tmp_path):
    from scripts.customer_pilot_preflight import _sign_report

    now = datetime.now(timezone.utc)
    batch = "run-656"
    readiness_path = tmp_path / "readiness.json"
    preflight_path = tmp_path / "preflight.json"
    readiness = report()
    readiness.update(generated_at=(now - timedelta(minutes=2)).isoformat(), release_batch_id=batch)
    private = base64.b64encode(Ed25519PrivateKey.generate().private_bytes_raw()).decode()

    def write_preflight_for(readiness_value):
        payload = _preflight(release_batch_id=batch)
        payload["generated_at"] = now.isoformat()
        _preflight_row(payload, "release_readiness")["observed"] = {
            "readiness_report_hash": hashlib.sha256(canonical_json(readiness_value).encode()).hexdigest(),
        }
        payload.pop("report_hash")
        payload["report_hash"] = hashlib.sha256(canonical_json(payload).encode()).hexdigest()
        _sign_report(payload, private, "synthetic-test-key")
        preflight_path.write_text(json.dumps(payload), encoding="utf-8")

    def operations():
        return load_release_operations(str(readiness_path), preflight_path=str(preflight_path), now=now)

    readiness_path.write_text(json.dumps(readiness, indent=2), encoding="utf-8")
    write_preflight_for(readiness)
    assert operations()["release_chain"]["preflight"]["status"] == "ready"

    refreshed = {**readiness, "generated_at": (now - timedelta(minutes=1)).isoformat()}
    readiness_path.write_text(json.dumps(refreshed), encoding="utf-8")
    result = operations()
    chain = result["release_chain"]
    assert result["generated_at"] == refreshed["generated_at"] and result["release_authorized"] is False
    assert chain["batch_status"] == "aligned" and chain["status"] == "blocked"
    preflight = chain["preflight"]
    assert preflight["status"] == "blocked" and preflight["signature"]["status"] == "present"
    assert "当前报告重新执行最终预检" in preflight["final_check_failures"][0]
    assert "readiness_report_hash" not in json.dumps(result)

    write_preflight_for(refreshed)
    assert operations()["release_chain"]["preflight"]["status"] == "ready"
    readiness_path.unlink()
    assert operations()["release_chain"]["preflight"]["status"] == "blocked"


@pytest.fixture
def production_operations_files(tmp_path, monkeypatch):
    from backend import release_readiness
    from scripts.customer_pilot_preflight import _sign_report
    from test_intake_customer_evidence import _trusted_directory

    now = datetime.now(timezone.utc)
    private, directory = _trusted_directory()
    directory["published_at"] = (now - timedelta(days=1)).isoformat()
    directory["keys"][0].update(not_before=(now - timedelta(days=2)).isoformat(),
                                not_after=(now + timedelta(days=2)).isoformat())
    directory["directory_hash"] = directory_hash(directory)
    trust_path = tmp_path / "trust.json"
    trust_path.write_text(json.dumps(directory), encoding="utf-8")
    # Keep independent execution-chain checks isolated from the gate under test.
    monkeypatch.setattr(release_readiness, "_execution_chain_projection", lambda *a, **kw: {"status": "passed"})

    def prepare(*, execution_bound=True, matched_trust=True, signed=True, acceptance_mode='accepted', archive_mode='current', lifecycle=(), tenant_id=None):
        readiness = report()
        readiness.update(generated_at=now.isoformat(), production_status="ready", release_batch_id="run-prod")
        readiness["intake"] = {
            "status": "passed", "target": "production", "release_batch_id": "run-prod",
            "accepted": ["oidc", "workspace", "backup"], "missing": [], "invalid": [],
            "execution_bound": execution_bound,
        }
        if tenant_id is not None:
            readiness["tenant_id"] = tenant_id
        readiness_path = tmp_path / "readiness.json"
        readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
        preflight = _preflight(target="production", release_batch_id="run-prod", tenant_id=tenant_id)
        preflight["generated_at"] = now.isoformat()
        _preflight_row(preflight, "release_readiness")["observed"] = {
            "readiness_report_hash": hashlib.sha256(canonical_json(readiness).encode()).hexdigest(),
        }
        _preflight_row(preflight, "trust_directory")["observed"] = {
            "directory_hash": directory["directory_hash"] if matched_trust else "0" * 64,
        }
        preflight.pop("report_hash")
        preflight["report_hash"] = hashlib.sha256(canonical_json(preflight).encode()).hexdigest()
        if signed:
            _sign_report(preflight, private, "intake-test-key")
        preflight_path = tmp_path / "preflight.json"
        preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
        options = dict(preflight_path=str(preflight_path), now=now, trust_directory_path=str(trust_path),
                       expected_trust_directory_hash=directory["directory_hash"])
        identity = {"commit_sha": "a" * 40, "migration_head": "20261110_0127", "image_digest": "sha256:" + "a" * 64}
        digest = hashlib.sha256(canonical_json(readiness).encode()).hexdigest()
        archive = {
            "archive_version": "release-evidence-archive-v1", "target": "production", "status": "ready",
            "release_id": "release-fixture", "release_batch_id": "old-batch" if archive_mode == "other_batch" else "run-prod",
            "readiness_report_hash": "0" * 64 if archive_mode == "old_readiness" else digest,
            "deployment_identity": identity, "generated_at": now.isoformat(),
        }
        if tenant_id is not None:
            archive["tenant_id"] = tenant_id
        archive["archive_hash"] = hashlib.sha256(canonical_json(archive).encode()).hexdigest()
        if archive_mode != "missing":
            archive_path = tmp_path / "archive.json"
            archive_path.write_text(json.dumps(archive), encoding="utf-8")
            options["archive_path"] = str(archive_path)
        if acceptance_mode != "missing":
            acceptance_path = tmp_path / "acceptance.json"
            if acceptance_mode == "unreadable":
                acceptance_path.write_text("invalid json", encoding="utf-8")
            else:
                acceptance = build_acceptance(
                    target="production", release_id="release-fixture", release_batch_id="other-batch" if acceptance_mode == "other_batch" else "run-prod",
                    tenant_id="tenant-fixture", decision="conditional" if acceptance_mode == "conditional" else "accepted",
                    operator_id="synthetic-operator", approver_id="synthetic-reviewer", rationale="Synthetic fixture for operations checks only.",
                    artifact_hashes={
                        "readiness": "0" * 64 if acceptance_mode == "mismatch" else digest,
                        "release-archive": "0" * 64 if archive_mode == "acceptance_old_archive" else
                        hashlib.sha256(canonical_json(archive).encode()).hexdigest(),
                    },
                    accepted_at=(now - timedelta(days=8) if acceptance_mode == "stale" else now).isoformat(),
                    deployment_identity=identity,
                )
                acceptance_path.write_text(json.dumps(acceptance), encoding="utf-8")
            options["acceptance_path"] = str(acceptance_path)
        if lifecycle:
            events = [{"event_id": f"event-{i}", "event_type": event, "occurred_at": now.isoformat(), **fields}
                      for i, (event, fields) in enumerate(lifecycle)]
            log = build_release_event_log(
                release_id="release-fixture", target="production", release_batch_id="run-prod",
                events=events, generated_at=now.isoformat(), now=now,
                signing_private_key=private, signing_key_id="intake-test-key",
            )
            log_path = tmp_path / "events.json"
            log_path.write_text(json.dumps(log), encoding="utf-8")
            options["event_log_path"] = str(log_path)
        return str(readiness_path), options

    return prepare


@pytest.mark.parametrize("execution_bound", [False, True])
def test_production_chain_uses_current_production_gate_even_when_preflight_is_ready(production_operations_files, execution_bound):
    readiness_path, options = production_operations_files(execution_bound=execution_bound)
    result = load_release_operations(readiness_path, **options)
    assert result["status"] == "ready"  # The pilot status stays separate.
    assert result["release_authorized"] is False
    assert result["current_gate"]["production"]["passed"] is execution_bound
    chain = result["release_chain"]
    assert chain["target"] == "production" and chain["preflight"]["status"] == "ready"
    assert ("production_readiness_gate_blocked" in chain["failure_codes"]) is (not execution_bound)
    assert chain["status"] == ("ready" if execution_bound else "blocked")


@pytest.mark.parametrize(("policy", "mount", "status", "code"), [
    ("optional", False, "not_configured", None),
    ("optional", True, "blocked", None),
    ("required", False, "incomplete", "final_signoff_required_missing"),
    ("required", True, "blocked", "final_signoff_required_blocked"),
    ("signed", False, "incomplete", "final_signoff_required_missing"),
    ("invalid-policy-sentinel", False, "blocked", "final_signoff_policy_invalid"),
])
def test_production_chain_keeps_technical_gate_separate_from_required_signoff(
    production_operations_files, tmp_path, policy, mount, status, code,
):
    readiness_path, options = production_operations_files(tenant_id="tenant-fixture")
    paths = {}
    if mount:
        unreadable = tmp_path / "unreadable-signoff.json"
        unreadable.write_text("private-detail-sentinel")
        paths = {key: str(unreadable) for key in ("record", "bundle", "reconciliation")}
    result = load_release_operations(
        readiness_path, **options, expected_tenant_id="tenant-fixture",
        final_acceptance_policy=policy, final_acceptance_paths=paths,
    )
    chain = result["release_chain"]
    assert result["current_gate"]["production"]["passed"] is True
    assert result["release_authorized"] is False
    assert chain["preflight"]["status"] == "ready"
    assert chain["final_acceptance"]["status"] == status
    assert chain["failure_codes"] == ([code] if code else [])
    assert chain["status"] == ("blocked" if code else "ready")
    assert result["rollback_decision"]["recommended_action"] == (
        "stop_release_before_activation" if code else "continue_release"
    )
    assert result["rollback_decision"]["can_auto_execute"] is False
    assert "private-detail-sentinel" not in json.dumps(result)
    assert "invalid-policy-sentinel" not in json.dumps(result)


@pytest.mark.parametrize("scenario", ["no_config", "no_directory", "no_digest", "wrong_digest", "unbound", "unsigned", "valid"])
def test_production_console_checks_trust_anchor_and_final_preflight_binding(production_operations_files, scenario):
    readiness_path, options = production_operations_files(matched_trust=scenario != "unbound", signed=scenario != "unsigned")
    if scenario in ("no_config", "no_directory"):
        options.pop("trust_directory_path")
    if scenario in ("no_config", "no_digest"):
        options.pop("expected_trust_directory_hash")
    if scenario == "wrong_digest":
        options["expected_trust_directory_hash"] = "0" * 64
    result = load_release_operations(readiness_path, **options)
    chain = result["release_chain"]
    assert result["current_gate"]["production"]["passed"] is True
    assert result["release_authorized"] is False
    assert chain["status"] == ("ready" if scenario == "valid" else "blocked")
    if scenario in ("no_config", "no_directory", "no_digest", "wrong_digest"):
        assert "trust_directory_invalid" in chain["failure_codes"]
    elif scenario == "unbound":
        assert chain["preflight"]["signature"]["trust_status"] == "verified"
        assert "未绑定" in chain["preflight"]["final_check_failures"][0]
    elif scenario == "unsigned":
        assert chain["preflight"]["status"] == "invalid"
    else:
        assert chain["preflight"]["signature"]["trust_status"] == "verified"


@pytest.mark.parametrize("mode", ["missing", "unreadable", "conditional", "other_batch", "mismatch", "stale", "accepted"])
def test_production_chain_requires_accepted_customer_exercise_record(production_operations_files, mode):
    readiness_path, options = production_operations_files(acceptance_mode=mode)
    result = load_release_operations(readiness_path, **options)
    chain = result["release_chain"]
    assert result["release_authorized"] is False
    assert chain["target"] == "production"
    assert result["current_gate"]["production"]["passed"] is True
    assert chain["preflight"]["status"] == "ready"
    assert chain["status"] == ("ready" if mode == "accepted" else "blocked")
    if mode == "missing":
        assert "production_customer_acceptance_missing" in chain["failure_codes"]
    elif mode != "accepted":
        assert "customer_acceptance_blocked" in chain["failure_codes"]
    if mode == "mismatch":
        assert any("未绑定当前文件" in failure for failure in chain["customer_acceptance"]["failures"])


@pytest.mark.parametrize(("mode", "failure"), [
    ("missing", "production_release_archive_missing"),
    ("other_batch", "archive_blocked"),
    ("old_readiness", "archive_blocked"),
    ("acceptance_old_archive", "customer_acceptance_blocked"),
    ("current", None),
])
def test_production_console_checks_current_archive_and_acceptance_binding(production_operations_files, mode, failure):
    path, options = production_operations_files(archive_mode=mode)
    result = load_release_operations(path, **options)
    chain = result["release_chain"]
    assert chain["preflight"]["status"] == "ready"
    assert result["release_authorized"] is False
    if failure:
        assert chain["status"] == "blocked"
        assert failure in chain["failure_codes"]
    else:
        assert chain["status"] == "ready"
    if mode == "acceptance_old_archive":
        assert result["release_archive"]["status"] == "ready"
        assert "验收记录 artifact release-archive 未绑定当前文件" in chain["customer_acceptance"]["failures"]


@pytest.mark.parametrize(("tail", "state", "code", "action"), [
    ((), "active", None, "continue_release"),
    (("revoked",), "revoked", "production_release_revoked", "stop_release_before_activation"),
    (("rollback_review_requested",), "review", "production_rollback_requires_review", "prepare_manual_rollback_review"),
    (("rollback_review_requested", "rollback_approved", "rollback_executed"), "rollback_executed",
     "production_rollback_requires_review", "prepare_manual_rollback_review"),
    (("rollback_review_requested", "rollback_approved", "rollback_failed"), "rollback_failed",
     "production_rollback_requires_review", "prepare_manual_rollback_review"),
    (("rollback_review_requested", "rollback_approved", "rollback_executed", "restored"), "restored", None, "continue_release"),
])
def test_verified_production_lifecycle_controls_readiness_without_automatic_rollback(
    production_operations_files, tail, state, code, action,
):
    lifecycle = [(event, {}) for event in ("published", *tail)]
    # Later governance notes must not overwrite the most recent lifecycle state.
    lifecycle += [
        ("model_governance_uncertain", {"reason_code": "model_governance_unavailable", "change_ticket_ref": "chg-661"}),
        ("model_governance_reconciled", {"reason_code": "governance_committed_confirmed",
                                         "change_ticket_ref": "chg-661", "resolution_ref": "obs-661"}),
    ]
    path, options = production_operations_files(lifecycle=lifecycle)
    result = load_release_operations(path, **options)
    assert result["release_authorized"] is False
    assert result["release_event_log"]["status"] == "accepted", result["release_event_log"]["failures"]
    assert result["release_event_log"]["rollback_state"] == state
    chain = result["release_chain"]
    assert chain["status"] == ("blocked" if code else "ready")
    if code:
        assert code in chain["failure_codes"]
    assert result["rollback_decision"]["recommended_action"] == action
    assert result["rollback_decision"]["can_auto_execute"] is False


@pytest.mark.parametrize(("configured", "status", "hours"), [
    ("2", "ready", 2),
    ("1", "stale", 1),
    ("invalid-config-secret", "blocked", None),
])
def test_release_readiness_api_applies_evidence_window(tmp_path, configured, status, hours):
    path = tmp_path / "readiness.json"
    payload = report()
    generated_at = datetime.now(timezone.utc) - timedelta(minutes=70)
    payload["generated_at"] = generated_at.isoformat()
    payload["checks"][-2:] = [
        passing_readiness_check(completed_at=generated_at),
        passing_workspace_check(observed_at=generated_at),
    ]
    path.write_text(json.dumps(payload))
    with patch.dict(os.environ, {"PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS": configured,
                                 "PILOT_READINESS_REPORT_PATH": str(path)}):
        app.dependency_overrides[get_current_principal] = lambda: Principal(
            subject="auditor", name="审计人员", roles=("auditor",), permissions=frozenset({"audit:view"}),
            tenant_id="tenant-test", client_id="platform-console",
        )
        try:
            response = TestClient(app).get("/api/v1/operations/release-readiness")
        finally:
            app.dependency_overrides.pop(get_current_principal, None)
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == status
    assert result["current_gate"]["pilot"]["passed"] == (status == "ready")
    assert result["release_chain"]["evidence_max_age_hours"] == hours
    if hours is None:
        assert "invalid_evidence_max_age" in result["release_chain"]["failure_codes"]
        assert result["release_chain"]["final_acceptance"]["status"] == "blocked"
        assert configured not in response.text


def test_release_projection_distinguishes_stale_evidence_from_a_current_report(tmp_path):
    now = datetime.now(timezone.utc)
    payload = report()
    payload["generated_at"] = now.isoformat()
    oidc = next(row for row in payload["checks"] if row["key"] == "oidc_e2e")
    oidc["provenance"]["generated_at"] = (now - timedelta(hours=3)).isoformat()
    path = tmp_path / "readiness.json"
    path.write_text(json.dumps(payload))
    view = load_release_operations(str(path), now=now, evidence_max_age="2")
    assert view["status"] == "blocked"
    checks = {row["key"]: row for row in view["checks"]}
    assert checks["oidc_e2e"]["freshness_issue"] == "expired"
    assert checks["oidc_e2e"]["status"] == "passed"  # historical report result
    assert "freshness_issue" not in checks["workspace_smoke"]


def test_console_reports_missing_original_time_as_production_blocker(tmp_path):
    payload = report()
    payload["production_status"] = "ready"
    payload["checks"][0]["provenance"].pop("generated_at")
    path = tmp_path / "readiness.json"
    path.write_text(json.dumps(payload))
    view = load_release_operations(str(path))
    assert view["checks"][0]["freshness_issue"] == "missing_timestamp"
    assert view["current_gate"]["pilot"]["passed"]
    assert not view["current_gate"]["production"]["passed"]
