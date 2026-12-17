from __future__ import annotations

import base64
import copy
from datetime import datetime, timedelta, timezone
import json

import pytest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend.evidence_signing_trust import TRUST_DIRECTORY_SCHEMA_VERSION, directory_hash
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM, public_key_fingerprint
from scripts.customer_pilot_preflight import _sign_report
from scripts.customer_pilot_release import assemble_release
from scripts.pilot_release_gate import main as release_gate
from scripts.evidence_envelope import build_envelope
from scripts.customer_artifact_custody import build_custody_manifest
from scripts.customer_pilot_acceptance import build_acceptance
from scripts.customer_acceptance_sla_policy import seal_policy
from scripts.reconcile_release_evidence import json_hash, reconcile_release_evidence as _reconcile_release_evidence
from scripts.release_bundle_archive import build_archive_manifest
from scripts.verify_release_bundle import build_bundle_verification
from test_verify_release_bundle import _bundle_inputs, _preflight_row, _rehearsal_verification
from test_intake_customer_evidence import _trusted_directory


NOW = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)


def _write(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def reconcile_release_evidence(**kwargs):
    # Complete synthetic fixtures share the explicitly allocated evidence dir.
    kwargs.setdefault("evidence_dir", kwargs["readiness_path"].parent / "evidence")
    return _reconcile_release_evidence(**kwargs)


def _assembled(tmp_path, *, execution_id=None, schema_evidence_at=None):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(
        tmp_path, release_batch_id="run-123", execution_id=execution_id,
    )
    if execution_id is not None or schema_evidence_at is not None:
        preflight = json.loads(preflight_path.read_text())
        if execution_id is not None:
            manifest = json.loads(manifest_path.read_text())
            preflight["execution_id"] = execution_id
            _preflight_row(preflight, "evidence_intake")["observed"] = {
                "manifest_hash": manifest["manifest_hash"], "execution_id": execution_id,
            }
        if schema_evidence_at is not None:
            readiness = json.loads(readiness_path.read_text())
            schema = next(row for row in readiness["checks"] if row["key"] == "postgres_schema")
            schema["provenance"]["generated_at"] = schema_evidence_at.isoformat()
            _write(readiness_path, readiness)
            _preflight_row(preflight, "release_readiness")["observed"]["readiness_report_hash"] = json_hash(readiness)
        preflight["report_hash"] = json_hash({key: value for key, value in preflight.items() if key != "report_hash"})
        _write(preflight_path, preflight)
    bundle = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        now=NOW,
    )
    bundle_path = tmp_path / "bundle.json"
    _write(bundle_path, bundle)
    archive = build_archive_manifest(
        release_id="pilot-20261005-001",
        target="pilot",
        bundle_path=bundle_path,
        readiness_path=readiness_path,
        artifact_paths={"preflight": preflight_path, "intake-manifest": manifest_path, "postgres-business": evidence_dir / "postgres-business-regression.json"},
        generated_at=NOW.isoformat().replace("+00:00", "Z"),
        now=NOW,
    )
    archive_path = tmp_path / "archive.json"
    _write(archive_path, archive)
    return readiness_path, preflight_path, manifest_path, bundle_path, archive_path


def test_reconciliation_binds_bundle_and_archive(tmp_path):
    readiness, preflight, manifest, bundle, archive = _assembled(tmp_path)
    report = reconcile_release_evidence(
        target="pilot",
        bundle_path=bundle,
        readiness_path=readiness,
        preflight_path=preflight,
        intake_manifest_path=manifest,
        archive_path=archive,
        expected_release_batch_id="run-123",
        now=NOW,
    )
    assert report["status"] == "passed", report["failures"]
    assert report["release_id"] == "pilot-20261005-001"
    assert report["release_batch_id"] == "run-123"
    assert report["artifacts"]["preflight"]["match"] is True
    assert report["reconciliation_hash"] == json_hash(
        {key: value for key, value in report.items() if key != "reconciliation_hash"}
    )


def test_reconciliation_rechecks_original_evidence_age_after_valid_archive(tmp_path):
    readiness, preflight, manifest, bundle, archive = _assembled(
        tmp_path, schema_evidence_at=NOW - timedelta(minutes=45),
    )
    args = dict(target="pilot", bundle_path=bundle, readiness_path=readiness,
                preflight_path=preflight, intake_manifest_path=manifest, archive_path=archive,
                max_age_hours=1)
    boundary = reconcile_release_evidence(**args, now=NOW + timedelta(minutes=15))
    assert boundary["status"] == "passed", boundary["failures"]
    blocked = reconcile_release_evidence(**args, now=NOW + timedelta(minutes=16))
    assert blocked["status"] == "blocked"
    assert blocked["failures"] == ["readiness: postgres_schema: evidence_expired"]
    assert all(item["match"] for item in blocked["artifacts"].values())
    assert reconcile_release_evidence(**{**args, "max_age_hours": 2},
                                     now=NOW + timedelta(minutes=16))["status"] == "passed"


def test_reconciliation_respects_archive_time_even_within_same_second(tmp_path):
    readiness, preflight, manifest, bundle, archive = _assembled(tmp_path)
    payload = json.loads(archive.read_text())
    archive_time = NOW + timedelta(microseconds=500)
    payload["generated_at"] = archive_time.isoformat()
    payload["archive_hash"] = json_hash({key: value for key, value in payload.items() if key != "archive_hash"})
    _write(archive, payload)
    args = dict(target="pilot", bundle_path=bundle, readiness_path=readiness,
                preflight_path=preflight, intake_manifest_path=manifest, archive_path=archive)
    early = reconcile_release_evidence(**args, now=NOW)
    assert early["status"] == "blocked"
    assert early["failures"] == ["archive: 发布归档生成时间晚于本次对账"]
    on_time = reconcile_release_evidence(**args, now=archive_time)
    assert on_time["status"] == "passed", on_time["failures"]
    assert datetime.fromisoformat(on_time["generated_at"]) == archive_time


@pytest.mark.parametrize(("field", "replacement", "reason"), [
    ("target", "production", "target 与发布目标不一致"),
    ("bundle_version", "unsupported", "verification version is unsupported"),
    ("generated_at", "2026-09-20T12:00:00Z", "已过期"),
    ("failures", ["test failure"], "仍包含 failures"),
    ("evidence_max_age_hours", True, "证据有效期无效"),
])
def test_reconciliation_blocks_invalid_bundle_header_without_archive(tmp_path, field, replacement, reason):
    readiness, preflight, manifest, bundle, _ = _assembled(tmp_path)
    payload = json.loads(bundle.read_text())
    payload[field] = replacement
    payload.pop("verification_hash")
    payload["verification_hash"] = json_hash(payload)
    _write(bundle, payload)
    report = reconcile_release_evidence(
        target="pilot", bundle_path=bundle, readiness_path=readiness,
        preflight_path=preflight, intake_manifest_path=manifest, now=NOW,
    )
    assert report["status"] == "blocked"
    assert any(reason in failure for failure in report["failures"])


def test_intake_execution_is_preserved_in_archive_and_reconciliation_without_runner_summary(tmp_path):
    execution_id = "gha-223-2"
    readiness, preflight, manifest, bundle, archive = _assembled(tmp_path, execution_id=execution_id)
    bundle_payload = json.loads(bundle.read_text())
    assert bundle_payload["artifacts"]["customer_runner_summary_hash"] is None
    assert bundle_payload["artifacts"]["customer_intake_execution_id"] == execution_id
    archive_payload = json.loads(archive.read_text())
    assert archive_payload["execution_id"] == execution_id
    options = dict(
        target="pilot", bundle_path=bundle, readiness_path=readiness, preflight_path=preflight,
        intake_manifest_path=manifest, archive_path=archive, now=NOW,
    )
    audit = reconcile_release_evidence(**options)
    assert audit["status"] == "passed", audit["failures"]
    assert audit["execution_id"] == execution_id
    with_other_execution = reconcile_release_evidence(**options, expected_execution_id="gha-223-1")
    assert with_other_execution["status"] == "blocked"
    assert "release bundle execution_id 与期望执行不一致" in with_other_execution["failures"]

    archive_payload["execution_id"] = "gha-223-1"
    archive_payload["archive_hash"] = json_hash({key: value for key, value in archive_payload.items() if key != "archive_hash"})
    _write(archive, archive_payload)
    audit = reconcile_release_evidence(**options)
    assert audit["status"] == "blocked"
    assert "archive: release archive execution_id 与 bundle/期望执行不一致" in audit["failures"]


@pytest.mark.parametrize("expected_execution_id", [None, "gha-223-2"])
def test_reconciliation_rejects_removed_attempt_in_rehashed_bundle(tmp_path, expected_execution_id):
    readiness, preflight, manifest, bundle, _ = _assembled(tmp_path, execution_id="gha-223-2")
    payload = json.loads(bundle.read_text())
    del payload["artifacts"]["customer_intake_execution_id"]
    payload["verification_hash"] = json_hash({key: value for key, value in payload.items() if key != "verification_hash"})
    _write(bundle, payload)
    audit = reconcile_release_evidence(
        target="pilot", bundle_path=bundle, readiness_path=readiness, preflight_path=preflight,
        intake_manifest_path=manifest, expected_execution_id=expected_execution_id, now=NOW,
    )
    assert audit["status"] == "blocked"
    assert "intake manifest execution_id 与 bundle 不一致" in audit["failures"]
    if expected_execution_id:
        assert "release bundle execution_id 与期望执行不一致" in audit["failures"]


def test_reconciliation_rejects_conflicting_execution_ids_in_rehashed_bundle(tmp_path):
    readiness, preflight, manifest, bundle, _ = _assembled(tmp_path, execution_id="gha-223-2")
    payload = json.loads(bundle.read_text())
    payload["artifacts"]["customer_runner_execution_id"] = "gha-223-1"
    payload["verification_hash"] = json_hash({key: value for key, value in payload.items() if key != "verification_hash"})
    _write(bundle, payload)
    audit = reconcile_release_evidence(
        target="pilot", bundle_path=bundle, readiness_path=readiness, preflight_path=preflight,
        intake_manifest_path=manifest, now=NOW,
    )
    assert audit["status"] == "blocked"
    assert "release bundle intake 与 runner 执行编号不一致" in audit["failures"]


def test_reconciliation_rechecks_evidence_commit_against_bundle_identity(tmp_path):
    readiness, preflight, manifest, bundle, _ = _assembled(tmp_path)
    payload = json.loads(bundle.read_text())
    payload["artifacts"]["deployment_identity"] = {
        "commit_sha": "other-commit", "image_digest": "sha256:" + "1" * 64, "migration_head": "20261001_0118",
    }
    payload["verification_hash"] = json_hash({key: value for key, value in payload.items() if key != "verification_hash"})
    _write(bundle, payload)
    audit = reconcile_release_evidence(
        target="pilot", bundle_path=bundle, readiness_path=readiness, preflight_path=preflight,
        intake_manifest_path=manifest, now=NOW,
    )
    assert audit["status"] == "blocked"
    assert any("intake manifest commit_sha" in failure for failure in audit["failures"])


@pytest.mark.parametrize("migration_head", ["20261110_0127", "20261027_0125"])
def test_reconciliation_checks_trusted_runtime_against_bundle_identity(tmp_path, migration_head):
    readiness, preflight, manifest, bundle, _ = _assembled(tmp_path)
    private, directory = _trusted_directory()
    directory_path = tmp_path / "trust.json"
    _write(directory_path, directory)
    identity = {"commit_sha": "test-commit", "migration_head": "20261110_0127", "image_digest": "sha256:" + "a" * 64}
    observation = {"schema_version": "deployment-runtime-observation-evidence-v1", "passed": True,
                   "environment": "synthetic-customer", "endpoint_host": "runtime.customer.example", "runtime_status": "ready",
                   "checks": {key: "passed" for key in ("https_endpoint", "runtime_ready", "expected_identity")},
                   "tenant_id": "tenant-a", "release_batch_id": "run-123", **dict(identity, migration_head=migration_head)}
    envelope = build_envelope(observation, source="pytest", commit_sha=identity["commit_sha"],
                              tenant_id="tenant-a", release_batch_id="run-123", generated_at=NOW.isoformat(),
                              signing_private_key=private, signing_key_id="intake-test-key")
    runtime_path = tmp_path / "runtime.json"
    _write(runtime_path, envelope)
    report = json.loads(bundle.read_text())
    report["artifacts"].update({"deployment_identity": identity, "runtime_identity_observation_hash": json_hash(envelope),
                                "trust_directory_hash": directory["directory_hash"]})
    report["verification_hash"] = json_hash({key: value for key, value in report.items() if key != "verification_hash"})
    _write(bundle, report)
    audit = reconcile_release_evidence(
        target="pilot", bundle_path=bundle, readiness_path=readiness, preflight_path=preflight,
        intake_manifest_path=manifest, runtime_identity_observation_path=runtime_path, trust_directory_path=directory_path,
        expected_trust_directory_hash=directory["directory_hash"], now=NOW,
    )
    runtime_failures = [failure for failure in audit["failures"] if failure.startswith("runtime-identity:")]
    assert audit["artifacts"]["runtime-identity"]["match"] is True
    if migration_head == identity["migration_head"]:
        assert runtime_failures == []
    else:
        assert runtime_failures == ["runtime-identity: runtime_observation_identity_mismatch"]


def test_reconciliation_compares_preflight_identity_even_when_bundle_hashes_match(tmp_path):
    readiness, preflight, manifest, bundle, _ = _assembled(tmp_path)
    identity = {"commit_sha": "test-commit", "migration_head": "20261110_0127", "image_digest": "sha256:" + "a" * 64}
    preflight_payload = json.loads(preflight.read_text())
    _preflight_row(preflight_payload, "deployment_identity").update(
        status="passed", observed=dict(identity, migration_head="20261027_0125"),
    )
    preflight_payload["report_hash"] = json_hash({key: value for key, value in preflight_payload.items() if key != "report_hash"})
    _write(preflight, preflight_payload)
    report = json.loads(bundle.read_text())
    report["artifacts"].update({"deployment_identity": identity, "preflight_report_hash": json_hash(preflight_payload)})
    report["verification_hash"] = json_hash({key: value for key, value in report.items() if key != "verification_hash"})
    _write(bundle, report)
    audit = reconcile_release_evidence(
        target="pilot", bundle_path=bundle, readiness_path=readiness, preflight_path=preflight,
        intake_manifest_path=manifest, now=NOW,
    )
    assert audit["artifacts"]["preflight"]["match"] is True
    assert audit["status"] == "blocked"
    assert "preflight deployment_identity 与 bundle 不一致" in audit["failures"]


def test_reconciliation_normalizes_custody_manifest_archive_kind(tmp_path):
    readiness, preflight, manifest, bundle, archive = _assembled(tmp_path)
    custody = build_custody_manifest(
        target="pilot", custody_id="custody-alias", received_by="operator-1",
        release_batch_id="run-123", artifacts={"readiness": readiness}, now=NOW,
    )
    custody_path = tmp_path / "custody.json"
    _write(custody_path, custody)
    bundle_payload = json.loads(bundle.read_text(encoding="utf-8"))
    bundle_payload["artifacts"]["custody_manifest_hash"] = json_hash(custody)
    bundle_payload["verification_hash"] = json_hash({key: value for key, value in bundle_payload.items() if key != "verification_hash"})
    _write(bundle, bundle_payload)
    archive_payload = json.loads(archive.read_text(encoding="utf-8"))
    archive_payload["bundle_verification_hash"] = bundle_payload["verification_hash"]
    archive_payload["artifacts"].append({
        "kind": "custody-manifest", "filename": custody_path.name, "content_hash": json_hash(custody),
    })
    for archive_entry in archive_payload["artifacts"]:
        if archive_entry.get("kind") == "bundle-verification":
            archive_entry["content_hash"] = json_hash(bundle_payload)
    archive_payload["archive_hash"] = json_hash({key: value for key, value in archive_payload.items() if key != "archive_hash"})
    _write(archive, archive_payload)
    report = reconcile_release_evidence(
        target="pilot", bundle_path=bundle, readiness_path=readiness, preflight_path=preflight,
        intake_manifest_path=manifest, archive_path=archive, custody_path=custody_path,
        expected_release_batch_id="run-123", now=NOW,
    )
    assert report["status"] == "passed", report["failures"]


def test_reconciliation_rehashes_rehearsal_verification(tmp_path):
    readiness, preflight, manifest, bundle, _ = _assembled(tmp_path)
    rehearsal = _rehearsal_verification()
    rehearsal_path = tmp_path / "rehearsal-verification.json"
    _write(rehearsal_path, rehearsal)
    bundle_payload = json.loads(bundle.read_text(encoding="utf-8"))
    bundle_payload["artifacts"]["customer_rehearsal_verification_hash"] = json_hash(rehearsal)
    bundle_payload["verification_hash"] = json_hash({key: value for key, value in bundle_payload.items() if key != "verification_hash"})
    _write(bundle, bundle_payload)

    report = reconcile_release_evidence(
        target="pilot",
        bundle_path=bundle,
        readiness_path=readiness,
        preflight_path=preflight,
        intake_manifest_path=manifest,
        customer_rehearsal_verification_path=rehearsal_path,
        expected_release_batch_id="run-123",
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert report["artifacts"]["customer-rehearsal-verification"]["match"] is True
    assert any("只能用于 production reconciliation" in failure for failure in report["failures"])


def test_reconciliation_revalidates_customer_acceptance_sla_policy(tmp_path):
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
    _write(policy_path, policy)
    bundle_payload = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        customer_acceptance_sla_policy_path=policy_path,
        expected_tenant_id="tenant-a",
        now=NOW,
    )
    bundle_path = tmp_path / "bundle-with-sla-policy.json"
    _write(bundle_path, bundle_payload)

    report = reconcile_release_evidence(
        target="pilot",
        bundle_path=bundle_path,
        readiness_path=readiness_path,
        preflight_path=preflight_path,
        intake_manifest_path=manifest_path,
        customer_acceptance_sla_policy_path=policy_path,
        expected_tenant_id="tenant-a",
        now=NOW,
    )
    assert report["status"] == "passed", report["failures"]
    assert report["artifacts"]["customer-acceptance-sla-policy"]["match"] is True

    policy["submission_hours"] = 72
    _write(policy_path, policy)
    report = reconcile_release_evidence(
        target="pilot",
        bundle_path=bundle_path,
        readiness_path=readiness_path,
        preflight_path=preflight_path,
        intake_manifest_path=manifest_path,
        customer_acceptance_sla_policy_path=policy_path,
        expected_tenant_id="tenant-a",
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("hash 与 bundle 不一致" in failure for failure in report["failures"])


def test_production_reconciliation_requires_trust_directory_and_envelope_directory(tmp_path):
    readiness, preflight, manifest, bundle, _ = _assembled(tmp_path)
    report = reconcile_release_evidence(
        target="production",
        bundle_path=bundle,
        readiness_path=readiness,
        preflight_path=preflight,
        intake_manifest_path=manifest,
        evidence_dir=None,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("缺少受信签名目录" in failure for failure in report["failures"])
    assert any("必须同时提供 evidence_dir" in failure for failure in report["failures"])


def test_reconciliation_rejects_local_preflight_diagnostic(tmp_path):
    readiness, preflight, manifest, bundle, _ = _assembled(tmp_path)
    payload = json.loads(preflight.read_text(encoding="utf-8"))
    payload["customer_evidence"] = False
    payload["execution_scope"] = "local-postgresql-read-only"
    payload["status"] = "ready"
    payload["report_hash"] = json_hash({key: value for key, value in payload.items() if key != "report_hash"})
    _write(preflight, payload)
    report = reconcile_release_evidence(
        target="pilot", bundle_path=bundle, readiness_path=readiness,
        preflight_path=preflight, intake_manifest_path=manifest, now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("非客户 evidence" in failure for failure in report["failures"])


def test_production_reconciliation_checks_complete_custody_without_self_reference(tmp_path):
    readiness, preflight, manifest, bundle, _ = _assembled(tmp_path)
    identity = {"image_digest": "sha256:" + "a" * 64, "commit_sha": "test-commit", "migration_head": "20261001_0118"}
    readiness_payload = json.loads(readiness.read_text(encoding="utf-8"))
    readiness_payload["checks"].append({"key": "deployment_identity", "status": "passed", "observed": identity})
    _write(readiness, readiness_payload)
    preflight_payload = json.loads(preflight.read_text(encoding="utf-8"))
    _preflight_row(preflight_payload, "deployment_identity").update(status="passed", observed=identity)
    _write(preflight, preflight_payload)
    paths = {"readiness": readiness, "preflight": preflight, "intake-manifest": manifest, "postgres-business": manifest.parent / "postgres-business-regression.json"}
    custody_path = tmp_path / "custody.json"

    def reconcile_with(artifacts):
        custody = build_custody_manifest(
            target="production", custody_id="custody-123", received_by="operator-1",
            release_batch_id="run-123", artifacts=artifacts, now=NOW,
        )
        _write(custody_path, custody)
        return reconcile_release_evidence(
            target="production", bundle_path=bundle, readiness_path=readiness,
            preflight_path=preflight, intake_manifest_path=manifest, custody_path=custody_path, now=NOW,
        )

    # Other production contracts are intentionally not satisfied by this
    # synthetic pilot fixture; custody must not demand its own output or the
    # bundle that depends on it.
    complete = reconcile_with(paths)
    assert not any(item.startswith("custody:") for item in complete["failures"]), complete["failures"]
    partial = reconcile_with({"readiness": readiness})
    assert any("custody: custody manifest 未声明当前 artifact：preflight" in item for item in partial["failures"])
    assert any("custody: custody manifest 未声明当前 artifact：intake-manifest" in item for item in partial["failures"])


def test_reconciliation_verifies_customer_acceptance_record(tmp_path):
    readiness, preflight, manifest, bundle, archive = _assembled(tmp_path)
    acceptance = build_acceptance(
        target="pilot",
        release_id="pilot-20261005-001",
        release_batch_id="run-123",
        tenant_id="tenant-a",
        decision="accepted",
        operator_id="runner-a",
        approver_id="auditor-a",
        rationale="已完成下载对账并复核失败处置记录。",
        artifact_hashes={
            "bundle-verification": json_hash(json.loads(bundle.read_text(encoding="utf-8"))),
            "release-archive": json_hash(json.loads(archive.read_text(encoding="utf-8"))),
        },
        accepted_at="2026-10-05T12:00:00Z",
    )
    acceptance_path = tmp_path / "acceptance.json"
    _write(acceptance_path, acceptance)
    report = reconcile_release_evidence(
        target="pilot",
        bundle_path=bundle,
        readiness_path=readiness,
        preflight_path=preflight,
        intake_manifest_path=manifest,
        archive_path=archive,
        acceptance_path=acceptance_path,
        expected_release_batch_id="run-123",
        now=NOW,
    )
    assert report["status"] == "passed", report["failures"]


def test_reconciliation_blocks_production_conditional_acceptance(tmp_path):
    readiness, preflight, manifest, bundle, archive = _assembled(tmp_path)
    acceptance = build_acceptance(
        target="production",
        deployment_identity={"image_digest": "sha256:" + "a" * 64, "commit_sha": "commit-1", "migration_head": "20261011_0123"},
        release_id="pilot-20261005-001",
        release_batch_id="run-123",
        tenant_id="tenant-a",
        decision="conditional",
        operator_id="runner-a",
        approver_id="auditor-a",
        rationale="仍有客户备份恢复项需要补充证据。",
        artifact_hashes={"bundle-verification": json_hash(json.loads(bundle.read_text(encoding="utf-8")))},
        accepted_at="2026-10-05T12:00:00Z",
    )
    acceptance_path = tmp_path / "acceptance.json"
    _write(acceptance_path, acceptance)
    report = reconcile_release_evidence(
        target="production",
        bundle_path=bundle,
        readiness_path=readiness,
        archive_path=archive,
        acceptance_path=acceptance_path,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("生产验收记录未达到 accepted" in item for item in report["failures"])


def test_reconciliation_blocks_archive_binding_drift(tmp_path):
    readiness, preflight, manifest, bundle, archive = _assembled(tmp_path)
    payload = json.loads(archive.read_text(encoding="utf-8"))
    payload["bundle_verification_hash"] = "0" * 64
    payload["archive_hash"] = json_hash({key: value for key, value in payload.items() if key != "archive_hash"})
    _write(archive, payload)
    report = reconcile_release_evidence(
        target="pilot",
        bundle_path=bundle,
        readiness_path=readiness,
        preflight_path=preflight,
        intake_manifest_path=manifest,
        archive_path=archive,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("archive: release archive 未绑定当前 release bundle" in item for item in report["failures"])


def test_reconciliation_rehashes_archive_entries(tmp_path):
    readiness, preflight, manifest, bundle, archive = _assembled(tmp_path)
    payload = json.loads(archive.read_text(encoding="utf-8"))
    preflight_entry = next(item for item in payload["artifacts"] if item["kind"] == "preflight")
    preflight_entry["content_hash"] = "f" * 64
    payload["archive_hash"] = json_hash({key: value for key, value in payload.items() if key != "archive_hash"})
    _write(archive, payload)
    report = reconcile_release_evidence(
        target="pilot",
        bundle_path=bundle,
        readiness_path=readiness,
        preflight_path=preflight,
        intake_manifest_path=manifest,
        archive_path=archive,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("archive preflight content_hash" in item for item in report["failures"])


def test_reconciliation_binds_intake_manifest_hash(tmp_path):
    readiness, preflight, manifest, bundle, archive = _assembled(tmp_path)
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["source"] = "tampered-source"
    payload["manifest_hash"] = json_hash({key: value for key, value in payload.items() if key != "manifest_hash"})
    _write(manifest, payload)
    report = reconcile_release_evidence(
        target="pilot",
        bundle_path=bundle,
        readiness_path=readiness,
        preflight_path=preflight,
        intake_manifest_path=manifest,
        archive_path=archive,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("intake-manifest hash 与 bundle" in item for item in report["failures"])


def test_reconciliation_rejects_preflight_for_different_manifest_even_if_bundle_hash_matches(tmp_path):
    readiness, preflight, manifest, bundle, _ = _assembled(tmp_path)
    report = json.loads(preflight.read_text())
    report["checks"] = [{"key": "evidence_intake", "status": "passed", "observed": {"manifest_hash": "b" * 64}}]
    report["report_hash"] = json_hash({key: value for key, value in report.items() if key != "report_hash"})
    _write(preflight, report)
    bundle_report = json.loads(bundle.read_text())
    bundle_report["artifacts"]["preflight_report_hash"] = json_hash(report)
    bundle_report["verification_hash"] = json_hash({key: value for key, value in bundle_report.items() if key != "verification_hash"})
    _write(bundle, bundle_report)
    audit = reconcile_release_evidence(
        target="pilot", bundle_path=bundle, readiness_path=readiness,
        preflight_path=preflight, intake_manifest_path=manifest, now=NOW,
    )
    assert audit["status"] == "blocked"
    assert "preflight evidence_intake 与实际 intake manifest hash 不一致" in audit["failures"]
    assert "preflight hash 与 bundle 不一致" not in audit["failures"]


def test_reconciliation_rejects_intake_without_expected_execution_id(tmp_path):
    readiness, preflight, manifest, bundle, _ = _assembled(tmp_path)
    report = reconcile_release_evidence(
        target="pilot",
        bundle_path=bundle,
        readiness_path=readiness,
        preflight_path=preflight,
        intake_manifest_path=manifest,
        expected_execution_id="execution-current",
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert report["execution_id"] == "execution-current"
    assert any("execution_id" in item for item in report["failures"])


def test_reconciliation_blocks_intake_manifest_target_drift_even_when_hash_is_rewritten(tmp_path):
    readiness, preflight, manifest, bundle, archive = _assembled(tmp_path)
    manifest_payload = json.loads(manifest.read_text(encoding="utf-8"))
    manifest_payload["target"] = "production"
    manifest_payload["manifest_hash"] = json_hash({key: value for key, value in manifest_payload.items() if key != "manifest_hash"})
    _write(manifest, manifest_payload)
    bundle_payload = json.loads(bundle.read_text(encoding="utf-8"))
    bundle_payload["artifacts"]["intake_manifest_hash"] = manifest_payload["manifest_hash"]
    bundle_payload["verification_hash"] = json_hash({key: value for key, value in bundle_payload.items() if key != "verification_hash"})
    _write(bundle, bundle_payload)

    report = reconcile_release_evidence(
        target="pilot",
        bundle_path=bundle,
        readiness_path=readiness,
        preflight_path=preflight,
        intake_manifest_path=manifest,
        archive_path=archive,
        now=NOW,
    )

    assert report["status"] == "blocked"
    assert any("intake manifest target 与当前发布目标不一致" in item for item in report["failures"])


def test_reconciliation_requires_archive_entry_for_bundle_declared_artifact(tmp_path):
    readiness, preflight, manifest, bundle, archive = _assembled(tmp_path)
    archive_payload = json.loads(archive.read_text(encoding="utf-8"))
    archive_payload["artifacts"] = [
        item for item in archive_payload["artifacts"] if item.get("kind") != "preflight"
    ]
    archive_payload["archive_hash"] = json_hash({key: value for key, value in archive_payload.items() if key != "archive_hash"})
    _write(archive, archive_payload)

    report = reconcile_release_evidence(
        target="pilot",
        bundle_path=bundle,
        readiness_path=readiness,
        preflight_path=preflight,
        intake_manifest_path=manifest,
        archive_path=archive,
        now=NOW,
    )

    assert report["status"] == "blocked"
    assert any("archive 缺少 bundle 声明的 preflight entry" in item for item in report["failures"])


def test_reconciliation_blocks_missing_bundle_declared_customer_artifact(tmp_path):
    readiness, preflight, manifest, bundle, archive = _assembled(tmp_path)
    payload = json.loads(bundle.read_text(encoding="utf-8"))
    payload["artifacts"]["customer_execution_chain_hash"] = "a" * 64
    payload["verification_hash"] = json_hash({key: value for key, value in payload.items() if key != "verification_hash"})
    _write(bundle, payload)
    report = reconcile_release_evidence(
        target="pilot",
        bundle_path=bundle,
        readiness_path=readiness,
        preflight_path=preflight,
        intake_manifest_path=manifest,
        archive_path=archive,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("customer-execution-chain" in item for item in report["failures"])


def test_reconciliation_rechecks_signed_preflight_against_trust_directory(tmp_path, capsys):
    readiness, preflight, manifest, bundle, _ = _assembled(tmp_path)
    private = Ed25519PrivateKey.generate()
    private_b64 = base64.b64encode(private.private_bytes_raw()).decode("ascii")
    preflight_payload = json.loads(preflight.read_text(encoding="utf-8"))
    _sign_report(preflight_payload, private_b64, "preflight-key-v1")
    preflight.write_text(json.dumps(preflight_payload), encoding="utf-8")
    public_key = preflight_payload["signature"]["public_key"]
    trust_directory = {
        "schema_version": TRUST_DIRECTORY_SCHEMA_VERSION,
        "directory_id": "customer-preflight-keys-2026q4",
        "issuer": "customer-kms",
        "published_at": "2026-10-01T00:00:00Z",
        "keys": [{
            "key_id": "preflight-key-v1",
            "algorithm": ED25519_SIGNATURE_ALGORITHM,
            "public_key": public_key,
            "public_key_fingerprint": public_key_fingerprint(public_key),
            "status": "active",
            "not_before": "2026-01-01T00:00:00Z",
            "not_after": "2027-01-01T00:00:00Z",
        }],
    }
    trust_directory["directory_hash"] = directory_hash(trust_directory)
    trust_path = tmp_path / "trust-directory.json"
    _write(trust_path, trust_directory)
    bundle_payload = json.loads(bundle.read_text(encoding="utf-8"))
    # Use the readiness builder with signed customer and CI envelopes.
    from scripts.intake_customer_evidence import intake_customer_evidence
    from scripts.pilot_readiness import build_report
    from test_pilot_readiness import backup_payload

    signing = {"signing_private_key": private_b64, "signing_key_id": "preflight-key-v1"}
    preflight_payload["evidence_max_age_hours"] = 1
    signed_dir = tmp_path / "signed-evidence"
    _write(tmp_path / "payloads" / "backup-restore.payload.json", backup_payload())
    signed_manifest = intake_customer_evidence(tmp_path / "payloads", signed_dir, target="pilot", source="pytest",
        commit_sha="test-commit", release_batch_id="run-123", generated_at=NOW.isoformat(), **signing)
    for path in signed_dir.iterdir():
        (manifest.parent / path.name).write_bytes(path.read_bytes())
    postgres_path = manifest.parent / "postgres-business-regression.json"
    postgres = json.loads(postgres_path.read_text())
    postgres = build_envelope(postgres["payload"], **postgres["provenance"], **signing)
    _write(postgres_path, postgres)
    for filename, payload in {
        "postgres-schema-report.json": {"passed": True},
        "container-readiness.json": {"status": "ready", "checks": {"database": {"state": "ready"}}},
    }.items():
        _write(manifest.parent / filename, build_envelope(
            payload, source="pytest", commit_sha="a" * 40,
            release_batch_id="run-123", generated_at=(
                NOW - timedelta(minutes=45) if filename == "postgres-schema-report.json" else NOW
            ).isoformat(), **signing,
        ))
    readiness_payload = build_report(
        manifest.parent, now=NOW, trusted_directory=trust_directory,
        intake_manifest=manifest, intake_target="pilot", release_batch_id="run-123",
    )
    _write(readiness, readiness_payload)
    _preflight_row(preflight_payload, "evidence_intake")["observed"]["manifest_hash"] = signed_manifest["manifest_hash"]
    _preflight_row(preflight_payload, "release_readiness")["observed"]["readiness_report_hash"] = json_hash(readiness_payload)
    preflight_payload.pop("signature")
    preflight_payload["report_hash"] = json_hash({key: value for key, value in preflight_payload.items() if key != "report_hash"})
    _sign_report(preflight_payload, private_b64, "preflight-key-v1")
    _write(preflight, preflight_payload)
    bundle_payload["artifacts"]["readiness_report_hash"] = json_hash(readiness_payload)
    bundle_payload["artifacts"]["intake_manifest_hash"] = signed_manifest["manifest_hash"]
    execution_keys = {"oidc": "oidc", "workspace": "workspace_smoke", "backup": "backup_restore"}
    bundle_payload["artifacts"]["customer_evidence_hashes"] = {
        execution_keys[entry["kind"]]: entry["envelope_hash"]
        for entry in signed_manifest["entries"] if entry["status"] == "accepted"
    }
    bundle_payload["artifacts"]["postgres_business_envelope_hash"] = json_hash(postgres)
    bundle_payload["artifacts"]["preflight_report_hash"] = json_hash(preflight_payload)
    bundle_payload["artifacts"]["trust_directory_hash"] = trust_directory["directory_hash"]
    bundle_payload["verification_hash"] = json_hash({key: value for key, value in bundle_payload.items() if key != "verification_hash"})
    _write(bundle, bundle_payload)

    report = reconcile_release_evidence(
        target="pilot",
        bundle_path=bundle,
        readiness_path=readiness,
        preflight_path=preflight,
        intake_manifest_path=manifest,
        trust_directory_path=trust_path,
        expected_trust_directory_hash=trust_directory["directory_hash"],
        require_signed_preflight=True,
        now=NOW,
    )

    assert report["status"] == "passed", report["failures"]

    assert report["evidence_max_age_hours"] == 1

    assembly_args = dict(
        target="pilot", readiness_report_path=readiness, preflight_report_path=preflight,
        intake_manifest_path=manifest, evidence_dir=manifest.parent,
        trust_directory_path=trust_path, expected_trust_directory_hash=trust_directory["directory_hash"],
        require_signed_preflight=True, release_id="pilot-signed-age", require_archive=True,
        archive_artifacts={"preflight": preflight, "intake-manifest": manifest, "trust-directory": trust_path},
    )
    signed_bundle = tmp_path / "bundle-signed-age.json"
    signed_archive = tmp_path / "archive-signed-age.json"
    assembled = assemble_release(**assembly_args, bundle_output_path=signed_bundle,
                                 archive_output_path=signed_archive, now=NOW)
    assert assembled["status"] == "passed", assembled["failures"]
    assert assembled["evidence_max_age_hours"] == 1
    assert json.loads(signed_bundle.read_text())["evidence_max_age_hours"] == 1

    later = NOW + timedelta(minutes=16)
    late_archive = tmp_path / "archive-late.json"
    late_assembly = assemble_release(**assembly_args, bundle_output_path=tmp_path / "bundle-late.json",
                                      archive_output_path=late_archive, now=later)
    assert late_assembly["status"] == "blocked" and not late_archive.exists()
    assert late_assembly["failures"] == ["readiness: postgres_schema: evidence_expired"]

    late_reconciliation = reconcile_release_evidence(
        target="pilot", bundle_path=signed_bundle, readiness_path=readiness, preflight_path=preflight,
        intake_manifest_path=manifest, trust_directory_path=trust_path,
        expected_trust_directory_hash=trust_directory["directory_hash"],
        archive_path=signed_archive, require_signed_preflight=True, now=later,
    )
    assert late_reconciliation["failures"] == ["readiness: postgres_schema: evidence_expired"]
    assert late_reconciliation["evidence_max_age_hours"] == 1

    gate_args = ["--report", str(readiness), "--bundle-verification", str(signed_bundle),
                 "--archive-manifest", str(signed_archive), "--trusted-key-directory", str(trust_path),
                 "--expected-trust-directory-hash", trust_directory["directory_hash"]]
    assert release_gate(gate_args, now=NOW) == 0
    assert json.loads(capsys.readouterr().out)["evidence_max_age_hours"] == 1
    assert release_gate(gate_args, now=later) == 1
    assert json.loads(capsys.readouterr().out)["failures"] == ["postgres_schema: evidence_expired"]

    tampered = copy.deepcopy(preflight_payload)
    tampered["signature"]["value"] = tampered["signature"]["value"][:-2] + "aa"
    preflight.write_text(json.dumps(tampered), encoding="utf-8")
    bundle_payload["artifacts"]["preflight_report_hash"] = json_hash(tampered)
    bundle_payload["verification_hash"] = json_hash({key: value for key, value in bundle_payload.items() if key != "verification_hash"})
    _write(bundle, bundle_payload)
    blocked = reconcile_release_evidence(
        target="pilot",
        bundle_path=bundle,
        readiness_path=readiness,
        preflight_path=preflight,
        intake_manifest_path=manifest,
        trust_directory_path=trust_path,
        expected_trust_directory_hash=trust_directory["directory_hash"],
        require_signed_preflight=True,
        now=NOW,
    )
    assert blocked["status"] == "blocked"
    assert any("preflight: preflight 数字签名校验失败" in item for item in blocked["failures"])


@pytest.mark.parametrize("changed_check", ["missing", "optional_probe", "optional_failure", "prepared"])
def test_signed_ready_preflight_requires_complete_final_checks_at_assembly_and_reconciliation(tmp_path, changed_check):
    from scripts.customer_pilot_preflight import verify_preflight_report

    readiness, preflight, manifest, bundle, _ = _assembled(tmp_path)
    report = json.loads(preflight.read_text())
    if changed_check == "missing":
        report["checks"].remove(_preflight_row(report, "runtime_config"))
    elif changed_check == "optional_probe":
        _preflight_row(report, "database_probe").update(required=False, status="not_run")
    elif changed_check == "optional_failure":
        _preflight_row(report, "runtime_identity_probe").update(required=False, status="failed")
    else:
        report.update(purpose="review_preparation", release_authorized=False)
    report["report_hash"] = json_hash({key: value for key, value in report.items() if key != "report_hash"})
    private = base64.b64encode(Ed25519PrivateKey.generate().private_bytes_raw()).decode("ascii")
    _sign_report(report, private, "synthetic-test-key")
    ok, reasons = verify_preflight_report(report, target="pilot", now=NOW)
    assert ok, reasons  # The reissued report passes hash and signature checks.
    _write(preflight, report)
    expected = "仍是复核准备报告" if changed_check == "prepared" else "明细未满足最终预检要求"
    assembly = build_bundle_verification(
        target="pilot", readiness_report_path=readiness, preflight_report_path=preflight,
        evidence_dir=manifest.parent, intake_manifest_path=manifest, now=NOW,
    )
    assert assembly["status"] == "blocked"
    assert any(expected in reason for reason in assembly["failures"])

    bundle_payload = json.loads(bundle.read_text())
    bundle_payload["artifacts"]["preflight_report_hash"] = json_hash(report)
    bundle_payload["verification_hash"] = json_hash({k: v for k, v in bundle_payload.items() if k != "verification_hash"})
    _write(bundle, bundle_payload)
    audit = reconcile_release_evidence(
        target="pilot", bundle_path=bundle, readiness_path=readiness, preflight_path=preflight,
        intake_manifest_path=manifest, now=NOW,
    )
    assert audit["artifacts"]["preflight"]["match"] is True
    assert audit["status"] == "blocked"
    assert any(expected in reason for reason in audit["failures"])
