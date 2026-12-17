from __future__ import annotations

from tests.workspace_evidence_helpers import passing_workspace_check
from tests.test_postgres_business_evidence import passing_readiness_check, passing_payload

from datetime import datetime, timedelta, timezone
import base64
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts.customer_pilot_preflight import _sign_report
from scripts.intake_customer_evidence import intake_customer_evidence
from scripts.evidence_envelope import build_envelope
from scripts.customer_artifact_custody import build_custody_manifest
from scripts.release_review_receipt import build_receipt, receipt_hash as review_receipt_hash
from scripts.customer_execution_receipt import receipt_hash
from scripts.customer_execution_chain import build_execution_chain, json_hash as chain_json_hash
from scripts.release_event_log import build_release_event_log
from scripts.pilot_release_gate import verify_bundle_report
from scripts.reconcile_release_evidence import reconcile_release_evidence
from scripts.verify_release_bundle import build_bundle_verification, json_hash
from scripts.customer_acceptance_sla_policy import seal_policy
from scripts.customer_evidence_runner import runner_summary_hash


NOW = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)


def _rehearsal_verification() -> dict:
    report = {
        "report_version": "customer-production-rehearsal-verification-v1",
        "target": "production",
        "release_batch_id": "run-123",
        "trusted_signature_required": True,
        "trusted_directory_id": "customer-directory",
        "trusted_directory_hash": "d" * 64,
        "generated_at": NOW.isoformat().replace("+00:00", "Z"),
        "status": "passed",
        "tenant_count": 2,
        "tenants": [
            {
                "tenant_id": tenant_id,
                "status": "passed",
                "required_checks": ["backup_restore", "database", "oidc", "workspace_smoke"],
                "attempt_count": 1,
                "latest_execution_id": f"execution-{tenant_id}",
                "chain_hash": digest * 64,
                "scope_hash": scope * 64,
                "signatures_verified": True,
            }
            for tenant_id, digest, scope in (("tenant-a", "a", "b"), ("tenant-b", "c", "e"))
        ],
        "failures": [],
        "note": "hash-only rehearsal verification",
    }
    report["report_hash"] = json_hash(report)
    return report


def _oidc_payload(*, tenant_id: str | None = None) -> dict:
    payload = {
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
    if tenant_id is not None:
        payload["tenant_id"] = tenant_id
    return payload


def _pilot_execution_checks(*, oidc_hash: str = "a" * 64, workspace_hash: str = "b" * 64) -> list[dict]:
    return [
        {"key": "oidc", "status": "passed", "reference": "oidc-run-001", "evidence_hash": oidc_hash},
        {"key": "workspace_smoke", "status": "passed", "reference": "workspace-run-001", "evidence_hash": workspace_hash},
    ]


def _readiness(
    manifest_hash: str,
    *,
    generated_at: datetime = NOW,
    target: str = "pilot",
    tenant_id: str | None = None,
    release_batch_id: str | None = None,
) -> dict:
    report = {
        "report_version": "pilot-readiness-v1",
        "generated_at": generated_at.isoformat().replace("+00:00", "Z"),
        "evidence_dir": "ci-evidence",
        "pilot_status": "ready",
        "production_status": "ready" if target == "production" else "incomplete",
        "pilot_missing": [],
        "pilot_failures": [],
        "production_missing": [] if target == "production" else ["backup_restore"],
        "production_failures": [],
        "production_degradations": [],
        "checks": [
            {"key": "postgres_schema", "provenance": {"generated_at": generated_at.isoformat()}, "status": "passed", "pilot_required": True, "production_required": False},
            passing_readiness_check(completed_at=generated_at),
            {"key": "container_smoke", "provenance": {"generated_at": generated_at.isoformat()}, "status": "passed", "pilot_required": True, "production_required": False},
            {"key": "oidc_e2e", "provenance": {"generated_at": generated_at.isoformat()}, "status": "passed", "pilot_required": True, "production_required": False},
            passing_workspace_check(observed_at=generated_at),
            {"key": "backup_restore", "provenance": {"generated_at": generated_at.isoformat()}, "status": "passed", "pilot_required": False, "production_required": target == "production"},
        ],
        "intake": {
            "status": "passed",
            "accepted": ["oidc", "workspace", "backup"],
            "missing": [],
            "invalid": [],
            "manifest_hash": manifest_hash,
            "target": target,
            "release_batch_id": release_batch_id,
            "execution_bound": target == "production",
        },
    }
    if tenant_id is not None:
        report["tenant_id"] = tenant_id
    if release_batch_id is not None:
        report["release_batch_id"] = release_batch_id
    return report


def _preflight_row(report, key):
    return next(row for row in report["checks"] if row["key"] == key)


def _preflight(*, target: str = "pilot", status: str = "ready", release_batch_id: str | None = None, tenant_id: str | None = None) -> dict:
    report = {
        "report_version": "customer-pilot-preflight-v1",
        "generated_at": NOW.isoformat().replace("+00:00", "Z"),
        "target": target,
        "status": status,
        "failed": [],
        "not_run": [],
        "checks": [
            {"key": key, "required": required, "status": "passed" if required else "not_run", "observed": {}}
            for key, required in (
                ("runtime_config", True), ("database_config", True), ("database_probe", True),
                ("oidc_metadata_probe", True), ("runtime_identity_probe", False), ("evidence_intake", True),
                ("trust_directory", target == "production"), ("release_readiness", True),
                ("deployment_identity", target == "production"), ("independent_review", target == "production"),
                ("docker_toolchain", False),
            )
        ],
    }
    if release_batch_id is not None:
        report["release_batch_id"] = release_batch_id
    if tenant_id is not None:
        report["tenant_id"] = tenant_id
    report["report_hash"] = json_hash({key: value for key, value in report.items() if key != "report_hash"})
    return report


def _event_log(tmp_path, *, release_batch_id: str | None = None, release_id: str = "pilot-123"):
    path = tmp_path / "release-events.json"
    payload = build_release_event_log(
        release_id=release_id,
        target="pilot",
        release_batch_id=release_batch_id,
        events=[{
            "event_id": "evt-001",
            "event_type": "published",
            "occurred_at": (NOW - timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
            "actor_role": "release-bot",
            "change_ticket_ref": "chg-1001",
            "reason_code": "approved_release",
        }],
        generated_at=NOW.isoformat().replace("+00:00", "Z"),
        now=NOW,
    )
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _bundle_inputs(
    tmp_path,
    *,
    target: str = "pilot",
    tenant_id: str | None = None,
    release_batch_id: str | None = None,
    execution_id: str | None = None,
    include_optional_backup: bool = False,
):
    input_dir = tmp_path / "payloads"
    input_dir.mkdir()
    oidc = _oidc_payload(tenant_id=tenant_id)
    if execution_id is not None:
        oidc["test_run_id"] = execution_id
    (input_dir / "oidc-e2e.payload.json").write_text(
        json.dumps(oidc),
        encoding="utf-8",
    )
    workspace = {
        "schema_version": "running-workspace-smoke-v1",
        "target": target,
        "observed_at": "2026-10-05T11:55:00Z",
        "status": "passed",
        "passed": True,
        "endpoint_host": "risk.customer.example",
        "transport": "https",
        "read_only": True,
        "tenant_id": tenant_id or "tenant-a",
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
    (input_dir / "workspace-smoke.payload.json").write_text(json.dumps(workspace), encoding="utf-8")
    if target == "production" or include_optional_backup:
        backup = {
            "schema_version": "backup-restore-evidence-v1",
            "passed": True,
            "environment": "customer-sandbox",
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
        if tenant_id is not None:
            backup["tenant_id"] = tenant_id
        if execution_id is not None:
            backup["execution_id"] = execution_id
        (input_dir / "backup-restore.payload.json").write_text(json.dumps(backup), encoding="utf-8")
    evidence_dir = tmp_path / "evidence"
    manifest = intake_customer_evidence(
        input_dir,
        evidence_dir,
        target=target,
        source="pytest",
        commit_sha="test-commit",
        tenant_id=tenant_id,
        release_batch_id=release_batch_id,
        execution_id=execution_id,
        strict=target == "production",
        generated_at=NOW.isoformat().replace("+00:00", "Z"),
    )
    readiness = _readiness(
        manifest["manifest_hash"],
        target=target,
        tenant_id=tenant_id,
        release_batch_id=release_batch_id,
    )
    postgres_item = next(row for row in readiness["checks"] if row["key"] == "postgres_business")
    postgres_payload = passing_payload(completed_at=NOW)
    postgres_payload["execution_context"] = postgres_item["observed"]["execution_context"]
    postgres_envelope = build_envelope(postgres_payload, source="synthetic-test", commit_sha="a" * 40,
        generated_at=NOW.isoformat(), tenant_id=tenant_id, release_batch_id=release_batch_id)
    postgres_item["provenance"] = postgres_envelope["provenance"]
    (evidence_dir / "postgres-business-regression.json").write_text(json.dumps(postgres_envelope))
    readiness_path = tmp_path / "readiness.json"
    readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
    preflight_path = tmp_path / "preflight.json"
    preflight = _preflight(target=target, release_batch_id=release_batch_id, tenant_id=tenant_id)
    _preflight_row(preflight, "evidence_intake")["observed"] = {
        "manifest_hash": manifest["manifest_hash"], "execution_id": execution_id,
    }
    _preflight_row(preflight, "release_readiness")["observed"] = {"readiness_report_hash": json_hash(readiness)}
    if execution_id is not None:
        preflight["execution_id"] = execution_id
    preflight["report_hash"] = json_hash({key: value for key, value in preflight.items() if key != "report_hash"})
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    return evidence_dir, readiness, readiness_path, preflight_path, evidence_dir / "intake-manifest.json"


def _verify(tmp_path, *, target: str = "pilot", **kwargs):
    evidence_dir, readiness, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path, target=target)
    return build_bundle_verification(
        target=target,
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        now=NOW,
        **kwargs,
    ), readiness, readiness_path, preflight_path, manifest_path


def test_pilot_bundle_passes_and_contains_only_safe_hashes(tmp_path):
    report, _, _, _, _ = _verify(tmp_path)
    assert report["status"] == "passed"
    rendered = json.dumps(report, ensure_ascii=False)
    assert str(tmp_path) not in rendered
    assert "customer-sandbox" not in rendered
    assert report["verification_hash"] == json_hash({key: value for key, value in report.items() if key != "verification_hash"})


@pytest.mark.parametrize("mutation,expected_failure", [
    (None, None),
    ("missing_execution", "preflight execution_id"),
    ("other_execution", "preflight execution_id"),
    ("other_manifest", "preflight evidence_intake"),
    ("missing_observed_execution", "preflight evidence_intake 观测执行编号"),
    ("other_observed_execution", "preflight evidence_intake 观测执行编号"),
])
def test_bundle_checks_preflight_intake_binding_without_runner_summary(tmp_path, mutation, expected_failure):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(
        tmp_path, tenant_id="tenant-a", release_batch_id="run-123", execution_id="gha-223-2",
    )
    manifest = json.loads(manifest_path.read_text())
    preflight = json.loads(preflight_path.read_text())
    if mutation == "missing_execution":
        preflight.pop("execution_id")
    else:
        preflight["execution_id"] = "gha-223-1" if mutation == "other_execution" else manifest["execution_id"]
    observed_hash = "b" * 64 if mutation == "other_manifest" else manifest["manifest_hash"]
    observed = {"manifest_hash": observed_hash}
    if mutation != "missing_observed_execution":
        observed["execution_id"] = "gha-223-1" if mutation == "other_observed_execution" else manifest["execution_id"]
    _preflight_row(preflight, "evidence_intake")["observed"] = observed
    preflight["report_hash"] = json_hash({key: value for key, value in preflight.items() if key != "report_hash"})
    preflight_path.write_text(json.dumps(preflight))
    report = build_bundle_verification(
        target="pilot", readiness_report_path=readiness_path, preflight_report_path=preflight_path,
        evidence_dir=evidence_dir, intake_manifest_path=manifest_path, now=NOW,
    )
    if expected_failure is None:
        assert report["status"] == "passed", report["failures"]
    else:
        assert report["status"] == "blocked"
        assert any(expected_failure in failure for failure in report["failures"])


def test_bundle_binds_customer_runner_summary_hash(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(
        tmp_path, tenant_id="tenant-a", release_batch_id="run-123"
    )
    manifest = json.loads(manifest_path.read_text())
    summary = {
        "run_version": "customer-evidence-run-v1", "target": "pilot", "tenant_id": "tenant-a",
        "release_batch_id": "run-123", "execution_id": "gha-223-2", "commit_sha": "test-commit",
        "started_at": "2026-10-05T11:50:00+00:00", "config_hash": "a" * 64,
        "status": "completed", "release_authorized": False,
        "adapters": [{"kind": "oidc", "status": "completed"}, {"kind": "workspace", "status": "completed"}],
        "not_run": [], "intake_manifest_hash": manifest["manifest_hash"],
        "finished_at": "2026-10-05T11:55:00+00:00",
    }
    summary["summary_hash"] = runner_summary_hash(summary)
    summary_path = tmp_path / "runner-summary.json"
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot", readiness_report_path=readiness_path, preflight_report_path=preflight_path,
        evidence_dir=evidence_dir, intake_manifest_path=manifest_path,
        customer_runner_summary_path=summary_path, now=NOW,
    )
    assert report["status"] == "passed", report["failures"]
    assert report["artifacts"]["customer_runner_summary_hash"]
    assert report["artifacts"]["customer_runner_execution_id"] == "gha-223-2"

    preflight = json.loads(preflight_path.read_text())
    preflight["execution_id"] = "different-execution"
    preflight["report_hash"] = json_hash({key: value for key, value in preflight.items() if key != "report_hash"})
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    drifted_preflight = build_bundle_verification(
        target="pilot", readiness_report_path=readiness_path, preflight_report_path=preflight_path,
        evidence_dir=evidence_dir, intake_manifest_path=manifest_path,
        customer_runner_summary_path=summary_path, now=NOW,
    )
    assert drifted_preflight["status"] == "blocked"
    assert any("preflight execution_id" in failure for failure in drifted_preflight["failures"])

    summary["tenant_id"] = "tenant-b"
    summary["summary_hash"] = runner_summary_hash(summary)
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    blocked = build_bundle_verification(
        target="pilot", readiness_report_path=readiness_path, preflight_report_path=preflight_path,
        evidence_dir=evidence_dir, intake_manifest_path=manifest_path,
        customer_runner_summary_path=summary_path, now=NOW,
    )
    assert blocked["status"] == "blocked"
    assert any("tenant_id" in failure for failure in blocked["failures"])


def test_bundle_rejects_runner_summary_adapter_set_drift(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(
        tmp_path, tenant_id="tenant-a", release_batch_id="run-123"
    )
    manifest = json.loads(manifest_path.read_text())
    summary = {
        "run_version": "customer-evidence-run-v1", "target": "pilot", "tenant_id": "tenant-a",
        "release_batch_id": "run-123", "execution_id": "gha-223-2", "commit_sha": "test-commit",
        "started_at": "2026-10-05T11:50:00+00:00", "config_hash": "a" * 64,
        "status": "completed", "release_authorized": False,
        "adapters": [{"kind": "oidc", "status": "completed"}],
        "not_run": [], "intake_manifest_hash": manifest["manifest_hash"],
        "finished_at": "2026-10-05T11:55:00+00:00",
    }
    summary["summary_hash"] = runner_summary_hash(summary)
    summary_path = tmp_path / "runner-summary.json"
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot", readiness_report_path=readiness_path, preflight_report_path=preflight_path,
        evidence_dir=evidence_dir, intake_manifest_path=manifest_path,
        customer_runner_summary_path=summary_path, now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("adapters 集合" in failure for failure in report["failures"])


def test_bundle_rejects_mismatched_readiness_and_preflight_deployment_identity(tmp_path):
    evidence_dir, readiness, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    identity = {
        "key": "deployment_identity",
        "status": "passed",
        "observed": {
            "image_digest": "sha256:" + "a" * 64,
            "commit_sha": "test-commit",
            "migration_head": "20261001_0118",
        },
    }
    readiness["checks"].append(identity)
    readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
    preflight = json.loads(preflight_path.read_text(encoding="utf-8"))
    _preflight_row(preflight, "deployment_identity").update({**identity, "observed": {**identity["observed"], "migration_head": "20261011_0123"}})
    preflight["report_hash"] = json_hash({key: value for key, value in preflight.items() if key != "report_hash"})
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("deployment identity migration_head 不一致" in failure for failure in report["failures"])


def test_bundle_rejects_customer_execution_identity_drift_from_readiness(tmp_path):
    evidence_dir, readiness, readiness_path, preflight_path, manifest_path = _bundle_inputs(
        tmp_path,
        tenant_id="tenant-a",
        release_batch_id="run-123",
    )
    readiness_identity = {
        "image_digest": "sha256:" + "a" * 64,
        "commit_sha": "test-commit",
        "migration_head": "20261001_0118",
    }
    readiness["checks"].append({"key": "deployment_identity", "status": "passed", "observed": readiness_identity})
    readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
    receipt = {
        "receipt_version": "customer-execution-receipt-v1",
        "target": "pilot",
        "execution_id": "customer-run-identity-drift",
        "release_batch_id": "run-123",
        "tenant_id": "tenant-a",
        "source": "customer-runner",
        "generated_at": "2026-10-05T11:30:00Z",
        "status": "passed",
        "deployment_identity": {
            "image_digest": "sha256:" + "b" * 64,
            "commit_sha": "test-commit",
            "migration_head": "20261001_0118",
        },
        "checks": _pilot_execution_checks(),
    }
    receipt["receipt_hash"] = receipt_hash(receipt)
    receipt_path = tmp_path / "identity-drift-receipt.json"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        customer_execution_receipt_path=receipt_path,
        expected_tenant_id="tenant-a",
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("customer execution receipt deployment identity 与 release identity 不一致" in failure for failure in report["failures"])


@pytest.mark.parametrize("receipt_head", [None, "20261110_0127", "20261027_0125"])
def test_pilot_execution_chain_and_receipt_match_preflight_only_identity(tmp_path, receipt_head):
    evidence, _, readiness, preflight_path, manifest = _bundle_inputs(
        tmp_path, tenant_id="tenant-a", release_batch_id="run-123",
    )
    identity = {"commit_sha": "test-commit", "migration_head": "20261110_0127", "image_digest": "sha256:" + "a" * 64}
    preflight = json.loads(preflight_path.read_text())
    _preflight_row(preflight, "deployment_identity").update(status="passed", observed=identity)
    preflight["report_hash"] = json_hash({key: value for key, value in preflight.items() if key != "report_hash"})
    preflight_path.write_text(json.dumps(preflight))
    receipt = {
        "receipt_version": "customer-execution-receipt-v1", "target": "pilot",
        "execution_id": "execution-526", "release_batch_id": "run-123", "tenant_id": "tenant-a",
        "source": "synthetic-runner", "generated_at": NOW.isoformat(), "status": "passed",
        "checks": _pilot_execution_checks(),
    }
    if receipt_head is not None:
        receipt["deployment_identity"] = dict(identity, migration_head=receipt_head)
    receipt["receipt_hash"] = receipt_hash(receipt)
    receipt_path = tmp_path / "execution.json"
    receipt_path.write_text(json.dumps(receipt))
    chain = build_execution_chain(
        target="pilot", receipt_paths=[receipt_path], release_batch_id="run-123", tenant_id="tenant-a", now=NOW,
    )
    chain_path = tmp_path / "chain.json"
    chain_path.write_text(json.dumps(chain))
    report = build_bundle_verification(
        target="pilot", readiness_report_path=readiness, preflight_report_path=preflight_path,
        evidence_dir=evidence, intake_manifest_path=manifest, customer_execution_receipt_path=receipt_path,
        customer_execution_chain_path=chain_path, expected_tenant_id="tenant-a", now=NOW,
    )
    if receipt_head in (None, identity["migration_head"]):
        assert report["status"] == "passed", report["failures"]
    else:
        assert report["status"] == "blocked"
        for kind in ("receipt", "chain"):
            assert any(f"customer execution {kind} deployment identity 与 release identity 不一致" in failure
                       for failure in report["failures"])


    # Model a previously accepted bundle with correct artifact hashes. The
    # downloaded files still have to agree with its deployment identity.
    report["status"] = "passed"
    report["failures"] = []
    report["verification_hash"] = json_hash({key: value for key, value in report.items() if key != "verification_hash"})
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(json.dumps(report))
    audit = reconcile_release_evidence(
        target="pilot", bundle_path=bundle_path, readiness_path=readiness, preflight_path=preflight_path,
        evidence_dir=evidence, intake_manifest_path=manifest, customer_execution_receipt_path=receipt_path,
        customer_execution_chain_path=chain_path, expected_tenant_id="tenant-a", now=NOW,
    )
    if receipt_head in (None, identity["migration_head"]):
        assert audit["status"] == "passed", audit["failures"]
    else:
        assert audit["status"] == "blocked"
        for kind in ("receipt", "chain"):
            assert any(f"customer execution {kind} deployment identity 与 release identity 不一致" in failure
                       for failure in audit["failures"])


def test_bundle_rejects_mismatched_release_batch_ids(tmp_path):
    report, _, readiness_path, preflight_path, _ = _verify(tmp_path)
    assert report["status"] == "passed"
    readiness = json.loads(readiness_path.read_text(encoding="utf-8"))
    preflight = json.loads(preflight_path.read_text(encoding="utf-8"))
    readiness["release_batch_id"] = "run-123"
    preflight["release_batch_id"] = "run-456"
    readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
    preflight["report_hash"] = json_hash({key: value for key, value in preflight.items() if key != "report_hash"})
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=tmp_path / "evidence",
        intake_manifest_path=tmp_path / "evidence" / "intake-manifest.json",
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("release_batch_id" in failure for failure in report["failures"])


@pytest.mark.parametrize(("change", "reason"), [
    (None, None),
    ("migration_head", "runtime_observation_identity_mismatch"),
    ("provenance", "runtime_observation_envelope_invalid"),
    ("unsigned", "runtime_observation_envelope_invalid"),
    ("expired", "runtime_observation_envelope_invalid"),
    ("failed", "runtime_observation_failed"),
    ("no-trust", "runtime_observation_trust_directory_missing"),
    ("changed-after-hash", "runtime_observation_artifact_hash_mismatch"),
])
def test_bundle_rechecks_runtime_observation_before_release(tmp_path, monkeypatch, change, reason):
    from test_customer_review_handoff import IDENTITY, _inputs
    from scripts.customer_pilot_preflight import build_preflight_report

    inputs = _inputs(tmp_path, monkeypatch, target="pilot")
    readiness_path = inputs["readiness"]
    readiness = json.loads(readiness_path.read_text())
    options = inputs["options"]
    payload = {
        "schema_version": "deployment-runtime-observation-evidence-v1", "passed": change != "failed",
        "runtime_status": "ready", "environment": "synthetic-customer", "endpoint_host": "runtime.customer.example",
        "checks": {key: "passed" for key in ("https_endpoint", "runtime_ready", "expected_identity")},
        "tenant_id": "tenant-a", "release_batch_id": "batch-225", **IDENTITY,
    }
    if change == "migration_head":
        payload["migration_head"] = "20261027_0125"
    signing = {} if change == "unsigned" else {
        "signing_private_key": options["signing_private_key"], "signing_key_id": options["signing_key_id"],
    }
    runtime = build_envelope(
        payload, source="pytest", commit_sha="b" * 40 if change == "provenance" else IDENTITY["commit_sha"],
        tenant_id="tenant-a", release_batch_id="batch-225",
        generated_at=(NOW - timedelta(days=8) if change == "expired" else NOW).isoformat(), **signing,
    )
    runtime_path = tmp_path / "runtime.json"
    runtime_path.write_text(json.dumps(runtime))
    review = build_receipt(
        readiness, target="pilot", reviewer_id="auditor", reviewer_role="auditor", decision="approved",
        independent=True, rationale="Synthetic evidence review for the runtime identity contract.",
        reviewed_at=NOW.isoformat(), runtime_identity_observation_hash=json_hash(runtime),
    )
    review_path = tmp_path / "review.json"
    review_path.write_text(json.dumps(review))
    preflight_path = tmp_path / "final-preflight.json"
    preflight_path.write_text(json.dumps(build_preflight_report(**options, review_receipt=review_path)))
    if change == "changed-after-hash":
        original = build_envelope(
            payload, source="prior-observation", commit_sha=IDENTITY["commit_sha"], tenant_id="tenant-a",
            release_batch_id="batch-225", generated_at=NOW.isoformat(), **signing,
        )
        monkeypatch.setattr("scripts.verify_release_bundle.json_artifact_hash", lambda path: json_hash(original))
    result = build_bundle_verification(
        target="pilot", readiness_report_path=readiness_path, preflight_report_path=preflight_path,
        evidence_dir=inputs["evidence"], intake_manifest_path=options["intake_manifest"],
        runtime_identity_observation_path=runtime_path, review_receipt_path=review_path, now=NOW,
        trust_directory_path=None if change == "no-trust" else options["trust_directory"], expected_tenant_id="tenant-a",
    )
    if reason is None:
        assert result["status"] == "passed", result["failures"]
        assert result["artifacts"]["runtime_identity_observation_hash"] == json_hash(runtime)
    else:
        assert result["status"] == "blocked"
        assert f"runtime-identity: {reason}" in result["failures"]


def test_bundle_rejects_runtime_file_without_trust_directory(tmp_path):
    _, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    runtime_path = tmp_path / "runtime-identity-observation.json"
    runtime_path.write_text("{}\n", encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=tmp_path / "evidence",
        intake_manifest_path=manifest_path,
        runtime_identity_observation_path=runtime_path,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert "runtime-identity: runtime_observation_trust_directory_missing" in report["failures"]


def test_bundle_accepts_and_hash_binds_optional_release_event_log(tmp_path):
    report, *_ = _verify(tmp_path, release_event_log_path=_event_log(tmp_path))
    assert report["status"] == "passed"
    assert report["artifacts"]["release_event_log_hash"]


def test_bundle_requires_review_receipt_to_bind_event_log(tmp_path):
    event_path = _event_log(tmp_path)
    event_hash = json_hash(json.loads(event_path.read_text(encoding="utf-8")))
    evidence_dir, readiness, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    review = build_receipt(
        readiness, target="pilot", reviewer_id="auditor-event", reviewer_role="auditor",
        decision="approved", rationale="已复核治理不确定提交事件及其核对状态。", independent=True,
        reviewed_at=NOW.isoformat().replace("+00:00", "Z"), release_event_log_hash=event_hash,
    )
    review_path = tmp_path / "review-event.json"
    review_path.write_text(json.dumps(review), encoding="utf-8")
    passed = build_bundle_verification(
        target="pilot", readiness_report_path=readiness_path, preflight_report_path=preflight_path,
        evidence_dir=evidence_dir, intake_manifest_path=manifest_path,
        release_event_log_path=event_path, review_receipt_path=review_path, now=NOW,
    )
    assert passed["status"] == "passed", passed["failures"]

    review.pop("release_event_log_hash")
    review["receipt_hash"] = review_receipt_hash(review)
    review_path.write_text(json.dumps(review), encoding="utf-8")
    blocked = build_bundle_verification(
        target="pilot", readiness_report_path=readiness_path, preflight_report_path=preflight_path,
        evidence_dir=evidence_dir, intake_manifest_path=manifest_path,
        release_event_log_path=event_path, review_receipt_path=review_path, now=NOW,
    )
    assert blocked["status"] == "blocked"
    assert any("release_event_log_hash" in failure for failure in blocked["failures"])


def test_bundle_blocks_readiness_and_intake_without_matching_tenant_binding(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        expected_tenant_id="tenant-a",
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("tenant_id" in failure for failure in report["failures"])
    assert report["artifacts"]["tenant_id"] == "tenant-a"


def test_bundle_accepts_consistent_readiness_intake_and_evidence_tenant_binding(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(
        tmp_path,
        tenant_id="tenant-a",
    )

    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        expected_tenant_id="tenant-a",
        now=NOW,
    )
    assert report["status"] == "passed", report["failures"]


def test_bundle_binds_customer_execution_receipt_to_batch_and_tenant(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(
        tmp_path,
        tenant_id="tenant-a",
        release_batch_id="run-123",
    )
    receipt = {
        "receipt_version": "customer-execution-receipt-v1",
        "target": "pilot",
        "execution_id": "customer-run-001",
        "release_batch_id": "run-123",
        "tenant_id": "tenant-a",
        "source": "customer-runner",
        "generated_at": "2026-10-05T11:30:00Z",
        "status": "passed",
        "checks": _pilot_execution_checks(),
    }
    receipt["receipt_hash"] = receipt_hash(receipt)
    receipt_path = tmp_path / "customer-execution-receipt.json"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        customer_execution_receipt_path=receipt_path,
        expected_tenant_id="tenant-a",
        now=NOW,
    )
    assert report["status"] == "passed", report["failures"]
    assert report["artifacts"]["customer_execution_receipt_hash"]

    receipt["release_batch_id"] = "run-456"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        customer_execution_receipt_path=receipt_path,
        expected_tenant_id="tenant-a",
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("customer-execution" in failure for failure in report["failures"])


def test_bundle_can_require_execution_receipt_to_bind_intake_envelope_hash(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(
        tmp_path,
        tenant_id="tenant-a",
        release_batch_id="run-123",
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    oidc_hash = next(item["envelope_hash"] for item in manifest["entries"] if item["kind"] == "oidc")
    workspace_hash = next(item["envelope_hash"] for item in manifest["entries"] if item["kind"] == "workspace")
    receipt = {
        "receipt_version": "customer-execution-receipt-v1",
        "target": "pilot",
        "execution_id": "customer-run-bound",
        "release_batch_id": "run-123",
        "tenant_id": "tenant-a",
        "source": "customer-runner",
        "generated_at": "2026-10-05T11:30:00Z",
        "status": "passed",
        "checks": _pilot_execution_checks(oidc_hash=oidc_hash, workspace_hash=workspace_hash),
    }
    receipt["receipt_hash"] = receipt_hash(receipt)
    receipt_path = tmp_path / "bound-receipt.json"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        customer_execution_receipt_path=receipt_path,
        expected_tenant_id="tenant-a",
        require_intake_evidence_binding=True,
        now=NOW,
    )
    assert report["status"] == "passed", report["failures"]
    receipt["checks"][0]["evidence_hash"] = "0" * 64
    receipt["receipt_hash"] = receipt_hash(receipt)
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    blocked = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        customer_execution_receipt_path=receipt_path,
        expected_tenant_id="tenant-a",
        require_intake_evidence_binding=True,
        now=NOW,
    )
    assert blocked["status"] == "blocked"
    assert any("未绑定已摄取 oidc envelope" in failure for failure in blocked["failures"])


def test_bundle_binds_customer_execution_chain_and_latest_receipt(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(
        tmp_path,
        tenant_id="tenant-a",
        release_batch_id="run-123",
    )
    receipt = {
        "receipt_version": "customer-execution-receipt-v1",
        "target": "pilot",
        "execution_id": "customer-run-chain-001",
        "release_batch_id": "run-123",
        "tenant_id": "tenant-a",
        "source": "customer-runner",
        "generated_at": "2026-10-05T11:30:00Z",
        "status": "passed",
        "checks": _pilot_execution_checks(),
    }
    receipt["receipt_hash"] = receipt_hash(receipt)
    receipt_path = tmp_path / "customer-execution-chain-latest.json"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    chain = build_execution_chain(
        target="pilot",
        receipt_paths=[receipt_path],
        release_batch_id="run-123",
        tenant_id="tenant-a",
        now=NOW,
    )
    chain_path = tmp_path / "customer-execution-chain.json"
    chain_path.write_text(json.dumps(chain), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        customer_execution_receipt_path=receipt_path,
        customer_execution_chain_path=chain_path,
        expected_tenant_id="tenant-a",
        now=NOW,
    )
    assert report["status"] == "passed", report["failures"]
    assert report["artifacts"]["customer_execution_chain_hash"]
    assert report["artifacts"]["customer_execution_scope_hash"]

    chain["latest_receipt_hash"] = "0" * 64
    chain["chain_hash"] = chain_json_hash({key: value for key, value in chain.items() if key != "chain_hash"})
    chain_path.write_text(json.dumps(chain), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        customer_execution_receipt_path=receipt_path,
        customer_execution_chain_path=chain_path,
        expected_tenant_id="tenant-a",
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("latest receipt hash" in failure for failure in report["failures"])


def test_bundle_binds_rehearsal_verification_and_rejects_pilot_target(tmp_path):
    path = tmp_path / "rehearsal-verification.json"
    payload = _rehearsal_verification()
    path.write_text(json.dumps(payload), encoding="utf-8")
    report, *_ = _verify(tmp_path, customer_rehearsal_verification_path=path)
    assert report["status"] == "blocked"
    assert report["artifacts"]["customer_rehearsal_verification_hash"] == json_hash(payload)
    assert any("只能用于 production bundle" in failure for failure in report["failures"])


def test_bundle_validates_and_binds_customer_acceptance_sla_policy(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(
        tmp_path,
        tenant_id="tenant-a",
    )
    policy = seal_policy({
        "policy_version": "customer-acceptance-sla-policy-v1",
        "policy_ref": "pilot-sla-2026-01",
        "status": "approved",
        "target": "pilot",
        "tenant_id": "tenant-a",
        "submission_hours": 24,
        "remediation_hours": 48,
        "effective_from": "2026-10-05T09:00:00Z",
        "expires_at": "2027-10-05T09:00:00Z",
        "approved_by": "customer-governance",
        "approved_at": "2026-10-05T08:00:00Z",
        "approval_reference": "change-2026-001",
    })
    policy_path = tmp_path / "customer-acceptance-sla-policy.json"
    policy_path.write_text(json.dumps(policy), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        customer_acceptance_sla_policy_path=policy_path,
        expected_tenant_id="tenant-a",
        now=NOW,
    )
    assert report["status"] == "passed", report["failures"]
    assert report["artifacts"]["customer_acceptance_sla_policy_hash"] == json_hash(policy)

    policy["submission_hours"] = 72
    policy_path.write_text(json.dumps(policy), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        customer_acceptance_sla_policy_path=policy_path,
        expected_tenant_id="tenant-a",
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("policy_hash" in failure for failure in report["failures"])


def test_bundle_requires_review_receipt_to_bind_customer_execution_artifact(tmp_path):
    evidence_dir, readiness, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path, release_batch_id="run-123")
    customer_receipt = {
        "receipt_version": "customer-execution-receipt-v1",
        "target": "pilot",
        "execution_id": "customer-review-bound-001",
        "release_batch_id": "run-123",
        "source": "customer-runner",
        "generated_at": "2026-10-05T11:30:00Z",
        "status": "passed",
        "checks": _pilot_execution_checks(),
    }
    customer_receipt["receipt_hash"] = receipt_hash(customer_receipt)
    customer_path = tmp_path / "customer-review-bound.json"
    customer_path.write_text(json.dumps(customer_receipt), encoding="utf-8")
    review = build_receipt(
        readiness,
        target="pilot",
        reviewer_id="auditor-17",
        reviewer_role="auditor",
        decision="approved",
        rationale="已复核 readiness 与客户执行回执的精确哈希绑定。",
        independent=True,
        reviewed_at=NOW.isoformat().replace("+00:00", "Z"),
        customer_execution_receipt_hash=json_hash(customer_receipt),
    )
    review_path = tmp_path / "review-bound.json"
    review_path.write_text(json.dumps(review), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        review_receipt_path=review_path,
        customer_execution_receipt_path=customer_path,
        now=NOW,
    )
    assert report["status"] == "passed", report["failures"]

    review["customer_execution_receipt_hash"] = "0" * 64
    review["receipt_hash"] = review_receipt_hash(review)
    review_path.write_text(json.dumps(review), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        review_receipt_path=review_path,
        customer_execution_receipt_path=customer_path,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("customer_execution_receipt_hash" in failure for failure in report["failures"])


def test_bundle_requires_receipt_or_chain_for_explicit_customer_check(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        required_customer_checks={"object_storage"},
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("必须提供 customer execution receipt 或 chain" in failure for failure in report["failures"])


def test_bundle_rejects_event_log_batch_drift(tmp_path):
    evidence_dir, readiness, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    readiness["release_batch_id"] = "run-123"
    readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
    preflight = _preflight()
    preflight["release_batch_id"] = "run-123"
    preflight["report_hash"] = json_hash({key: value for key, value in preflight.items() if key != "report_hash"})
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        release_event_log_path=_event_log(tmp_path, release_batch_id="run-456"),
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("release_batch_id" in failure for failure in report["failures"])


def test_bundle_accepts_and_binds_customer_custody_manifest(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    custody = build_custody_manifest(
        target="pilot",
        custody_id="custody-123",
        received_by="operator-1",
        artifacts={"readiness": readiness_path, "preflight": preflight_path},
        generated_at=NOW.isoformat().replace("+00:00", "Z"),
        now=NOW,
    )
    custody_path = tmp_path / "custody.json"
    custody_path.write_text(json.dumps(custody), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        custody_manifest_path=custody_path,
        now=NOW,
    )
    assert report["status"] == "passed"
    assert report["artifacts"]["custody_manifest_hash"]


@pytest.mark.parametrize("custody_head", [None, "20261110_0127", "20261027_0125"])
def test_pilot_partial_custody_uses_effective_release_identity(tmp_path, custody_head):
    evidence, _, readiness, preflight_path, manifest = _bundle_inputs(tmp_path, release_batch_id="run-123")
    identity = {"commit_sha": "test-commit", "migration_head": "20261110_0127", "image_digest": "sha256:" + "a" * 64}
    preflight = json.loads(preflight_path.read_text())
    _preflight_row(preflight, "deployment_identity").update(status="passed", observed=identity)
    preflight["report_hash"] = json_hash({key: value for key, value in preflight.items() if key != "report_hash"})
    preflight_path.write_text(json.dumps(preflight))
    custody = build_custody_manifest(
        target="pilot", custody_id="custody-527", received_by="operator-1",
        artifacts={"readiness": readiness}, release_batch_id="run-123", now=NOW,
    )
    if custody_head is not None:
        custody["deployment_identity"] = dict(identity, migration_head=custody_head)
        custody["custody_hash"] = json_hash({key: value for key, value in custody.items() if key != "custody_hash"})
    custody_path = tmp_path / "custody.json"
    custody_path.write_text(json.dumps(custody))
    report = build_bundle_verification(
        target="pilot", readiness_report_path=readiness, preflight_report_path=preflight_path,
        evidence_dir=evidence, intake_manifest_path=manifest, custody_manifest_path=custody_path, now=NOW,
    )
    expected = "passed" if custody_head in (None, identity["migration_head"]) else "blocked"
    assert report["status"] == expected, report["failures"]
    if expected == "blocked":
        assert "custody: custody manifest deployment_identity 与 release 不一致" in report["failures"]
        report["status"] = "passed"
        report["failures"] = []
        report["verification_hash"] = json_hash({key: value for key, value in report.items() if key != "verification_hash"})
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(json.dumps(report))
    audit = reconcile_release_evidence(
        target="pilot", bundle_path=bundle_path, readiness_path=readiness, preflight_path=preflight_path,
        evidence_dir=evidence, intake_manifest_path=manifest, custody_path=custody_path, now=NOW,
    )
    assert audit["status"] == expected, audit["failures"]
    if expected == "blocked":
        assert "custody: custody manifest deployment_identity 与 release 不一致" in audit["failures"]


def test_production_bundle_rejects_partial_custody_inventory(tmp_path):
    evidence_dir, readiness, readiness_path, preflight_path, manifest_path = _bundle_inputs(
        tmp_path, target="production", tenant_id="tenant-a", release_batch_id="run-123"
    )
    identity = {"image_digest": "sha256:" + "a" * 64, "commit_sha": "test-commit", "migration_head": "20261001_0118"}
    readiness["checks"].append({"key": "deployment_identity", "status": "passed", "observed": identity})
    readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
    custody = build_custody_manifest(
        target="production", custody_id="custody-123", received_by="operator-1",
        release_batch_id="run-123", artifacts={"readiness": readiness_path}, now=NOW,
    )
    custody_path = tmp_path / "custody.json"
    custody_path.write_text(json.dumps(custody), encoding="utf-8")
    report = build_bundle_verification(
        target="production", readiness_report_path=readiness_path, preflight_report_path=preflight_path,
        evidence_dir=evidence_dir, intake_manifest_path=manifest_path,
        custody_manifest_path=custody_path, expected_tenant_id="tenant-a", now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("custody: custody manifest 未声明当前 artifact：preflight" in item for item in report["failures"])
    assert any("custody: custody manifest 未声明当前 artifact：intake-manifest" in item for item in report["failures"])


def test_custody_manifest_can_bind_release_event_log(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    event_path = _event_log(tmp_path)
    custody = build_custody_manifest(
        target="pilot",
        custody_id="custody-events-123",
        received_by="operator-1",
        artifacts={"readiness": readiness_path, "preflight": preflight_path, "release-event-log": event_path},
        generated_at=NOW.isoformat().replace("+00:00", "Z"),
        now=NOW,
    )
    custody_path = tmp_path / "custody-events.json"
    custody_path.write_text(json.dumps(custody), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        release_event_log_path=event_path,
        custody_manifest_path=custody_path,
        now=NOW,
    )
    assert report["status"] == "passed"


def test_readiness_tampering_is_rejected_by_bound_review_receipt(tmp_path):
    _, readiness, readiness_path, preflight_path, manifest_path = _verify(tmp_path)
    receipt = build_receipt(
        readiness,
        target="pilot",
        reviewer_id="auditor-17",
        reviewer_role="auditor",
        decision="approved",
        rationale="已复核当前发布批次的证据和时效。",
        independent=True,
        reviewed_at=NOW.isoformat().replace("+00:00", "Z"),
    )
    readiness["pilot_status"] = "blocked"
    readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
    (tmp_path / "review.json").write_text(json.dumps(receipt), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=tmp_path / "evidence",
        intake_manifest_path=manifest_path,
        review_receipt_path=tmp_path / "review.json",
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("readiness" in failure or "review" in failure for failure in report["failures"])


def test_preflight_report_hash_tampering_is_rejected(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    preflight = json.loads(preflight_path.read_text(encoding="utf-8"))
    preflight["status"] = "blocked"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("report_hash" in failure for failure in report["failures"])


def test_local_preflight_diagnostic_cannot_enter_release_bundle(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    preflight = json.loads(preflight_path.read_text(encoding="utf-8"))
    preflight["customer_evidence"] = False
    preflight["execution_scope"] = "local-postgresql-read-only"
    preflight["status"] = "ready"
    preflight["report_hash"] = json_hash({key: value for key, value in preflight.items() if key != "report_hash"})
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("非客户 evidence" in failure for failure in report["failures"])


def test_intake_manifest_and_envelope_hash_mismatch_is_rejected(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    tampered_manifest = manifest_path
    payload = json.loads(tampered_manifest.read_text())
    payload["entries"][0]["envelope_hash"] = "0" * 64
    payload["manifest_hash"] = json_hash({key: value for key, value in payload.items() if key != "manifest_hash"})
    tampered_manifest.write_text(json.dumps(payload), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=tampered_manifest,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("envelope hash" in failure for failure in report["failures"])


def test_readiness_intake_hash_mismatch_is_rejected(tmp_path):
    evidence_dir, readiness, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    readiness["intake"]["manifest_hash"] = "0" * 64
    readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("manifest hash" in failure for failure in report["failures"])


def test_production_requires_trust_directory_and_independent_review(tmp_path):
    report, *_ = _verify(tmp_path, target="production")
    assert report["status"] == "blocked"
    assert any("受信签名目录" in failure for failure in report["failures"])
    assert any("独立复核" in failure for failure in report["failures"])
    assert any("customer execution receipt 或 chain" in failure for failure in report["failures"])
    assert any("deployment identity" in failure for failure in report["failures"])
    assert "readiness release_batch_id 缺失或格式无效" in report["failures"]
    assert "preflight release_batch_id 缺失或格式无效" in report["failures"]
    assert "production bundle 的 intake manifest 缺少 execution_id" in report["failures"]


def test_bundle_rejects_mixed_declared_tenants_without_external_anchor(tmp_path):
    evidence_dir, readiness, readiness_path, preflight_path, manifest_path = _bundle_inputs(
        tmp_path,
        tenant_id="tenant-a",
    )
    readiness["tenant_id"] = "tenant-b"
    readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("readiness、preflight 与 intake manifest tenant_id 不一致" in failure for failure in report["failures"])


def test_bundle_can_require_signed_preflight_report(tmp_path):
    report, *_ = _verify(tmp_path, require_signed_preflight=True)
    assert report["status"] == "blocked"
    assert any("preflight 缺少" in failure for failure in report["failures"])


def test_bundle_rejects_self_signed_preflight_without_trust_directory(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    preflight = json.loads(preflight_path.read_text(encoding="utf-8"))
    private = Ed25519PrivateKey.generate()
    _sign_report(preflight, base64.b64encode(private.private_bytes_raw()).decode("ascii"), "untrusted-key")
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        require_signed_preflight=True,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("缺少受信目录" in failure for failure in report["failures"])


def test_review_receipt_binding_error_is_rejected(tmp_path):
    report, readiness, readiness_path, preflight_path, manifest_path = _verify(tmp_path)
    receipt = build_receipt(
        readiness,
        target="pilot",
        reviewer_id="auditor-17",
        reviewer_role="auditor",
        decision="approved",
        rationale="已复核当前发布批次的证据和时效。",
        independent=True,
        reviewed_at=NOW.isoformat().replace("+00:00", "Z"),
    )
    receipt["report_hash"] = "0" * 64
    receipt_path = tmp_path / "review.json"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=tmp_path / "evidence",
        intake_manifest_path=manifest_path,
        review_receipt_path=receipt_path,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("复核" in failure for failure in report["failures"])


def test_expired_readiness_report_is_rejected(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    readiness = _readiness(json.loads(manifest_path.read_text())["manifest_hash"], generated_at=NOW - timedelta(days=8))
    readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("stale" in failure for failure in report["failures"])


def test_expired_preflight_report_is_rejected(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    preflight = _preflight()
    preflight["generated_at"] = (NOW - timedelta(days=8)).isoformat().replace("+00:00", "Z")
    preflight["report_hash"] = json_hash({key: value for key, value in preflight.items() if key != "report_hash"})
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    report = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("preflight" in failure and "过期" in failure for failure in report["failures"])


def test_expired_bundle_report_is_rejected_by_release_gate(tmp_path):
    evidence_dir, readiness, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    bundle = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        now=NOW,
    )
    bundle["generated_at"] = (NOW - timedelta(days=8)).isoformat().replace("+00:00", "Z")
    bundle["verification_hash"] = json_hash({key: value for key, value in bundle.items() if key != "verification_hash"})
    passed, failures = verify_bundle_report(bundle, readiness, target="pilot", now=NOW)
    assert passed is False
    assert any("release bundle 已过期" in failure for failure in failures)
