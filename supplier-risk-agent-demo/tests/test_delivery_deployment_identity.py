"""Synthetic delivery-contract tests; these do not attest external execution."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import json
import sys
from unittest.mock import patch

import pytest

from backend.release_readiness import load_release_operations
from scripts.customer_artifact_custody import build_custody_manifest, verify_custody_manifest
from scripts.customer_pilot_acceptance import build_acceptance, main as acceptance_main, verify_acceptance
from scripts.pilot_release_gate import verify_archive_manifest, verify_bundle_report
from scripts.release_bundle_archive import build_archive_manifest as _build_archive_manifest, json_hash
from scripts.release_review_receipt import build_receipt, verify_receipt


NOW = datetime(2026, 10, 26, 12, tzinfo=timezone.utc)
IDENTITY = {"image_digest": "sha256:" + "a" * 64, "commit_sha": "commit-1", "migration_head": "20261011_0123"}


def _write(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _rehash(value, field):
    value[field] = json_hash({key: item for key, item in value.items() if key != field})


def _acceptance(target, identity=IDENTITY):
    return build_acceptance(
        target=target, release_id="release-1", release_batch_id="run-1", tenant_id="tenant-a",
        decision="accepted", operator_id="operator-1", approver_id="auditor-1",
        rationale="仅用于验证交付版本绑定合同的合成测试记录。",
        artifact_hashes={"readiness": "b" * 64}, accepted_at=NOW.isoformat(),
        deployment_identity=identity,
    )


def _review(readiness, target):
    return build_receipt(
        readiness, target=target, reviewer_id="auditor-1", reviewer_role="auditor",
        decision="approved", rationale="仅用于验证交付版本绑定合同的合成测试记录。",
        independent=True, reviewed_at=NOW.isoformat(),
    )


def build_archive_manifest(**kwargs):
    # Allocate the raw artifact in the static delivery fixture, without claiming
    # a real execution; dedicated binding tests use signed execution records.
    paths = dict(kwargs.pop("artifact_paths", {}) or {})
    paths["postgres-business"] = kwargs["readiness_path"].parent / "postgres-business-regression.json"
    return _build_archive_manifest(**kwargs, artifact_paths=paths)


def _delivery(tmp_path, target="production", identity=IDENTITY):
    readiness = {
        "report_version": "pilot-readiness-v1", "generated_at": NOW.isoformat(),
        "release_batch_id": "run-1", "tenant_id": "tenant-a", "pilot_status": "ready",
        "production_status": "incomplete", "checks": [],
    }
    if identity is not None:
        readiness["checks"].append({"key": "deployment_identity", "status": "passed", "observed": copy.deepcopy(identity)})
    postgres = _write(tmp_path / "postgres-business-regression.json", {"synthetic_static_delivery_fixture": True})
    # A static verifier-result fixture only: no customer probe runs here.
    bundle = {
        "bundle_version": "release-evidence-bundle-verification-v1", "target": target,
        "generated_at": NOW.isoformat(), "status": "passed", "failures": [],
        "artifacts": {"postgres_business_envelope_hash": json_hash(json.loads(postgres.read_text())), "readiness_report_hash": json_hash(readiness), "release_batch_id": "run-1", "tenant_id": "tenant-a"},
    }
    if identity is not None:
        bundle["artifacts"]["deployment_identity"] = copy.deepcopy(identity)
    _rehash(bundle, "verification_hash")
    readiness_path = _write(tmp_path / "readiness.json", readiness)
    bundle_path = _write(tmp_path / "bundle.json", bundle)
    return readiness, bundle, readiness_path, bundle_path


@pytest.mark.parametrize("target", ["pilot", "production"])
def test_all_delivery_artifacts_bind_same_identity(tmp_path, target):
    readiness, bundle, readiness_path, bundle_path = _delivery(tmp_path, target)
    archive = build_archive_manifest(release_id="release-1", target=target, bundle_path=bundle_path, readiness_path=readiness_path, now=NOW)
    custody = build_custody_manifest(target=target, custody_id="custody-1", received_by="operator-1", artifacts={"readiness": readiness_path, "bundle-verification": bundle_path}, now=NOW)
    review = _review(readiness, target)
    acceptance = _acceptance(target)
    for artifact in (archive, custody, review, acceptance):
        assert artifact["deployment_identity"] == IDENTITY
    assert verify_archive_manifest(archive, bundle, readiness, target=target, now=NOW) == (True, [])
    assert verify_custody_manifest(custody, target=target, artifact_paths={"readiness": readiness_path, "bundle-verification": bundle_path}, expected_deployment_identity=IDENTITY, now=NOW) == (True, [])
    assert verify_receipt(review, readiness, target=target, now=NOW) == (True, [])
    assert verify_acceptance(acceptance, target=target, expected_deployment_identity=IDENTITY, now=NOW) == (True, [])


@pytest.mark.parametrize("kind", ["archive", "custody", "review", "acceptance", "bundle"])
@pytest.mark.parametrize("field,changed", [("image_digest", "sha256:" + "b" * 64), ("commit_sha", "commit-2"), ("migration_head", "20261012_0124")])
def test_rehashed_version_drift_is_blocked(tmp_path, kind, field, changed):
    readiness, bundle, readiness_path, bundle_path = _delivery(tmp_path)
    if kind == "archive":
        artifact = build_archive_manifest(release_id="release-1", target="production", bundle_path=bundle_path, readiness_path=readiness_path, now=NOW)
        verify = lambda: verify_archive_manifest(artifact, bundle, readiness, target="production", now=NOW)
        hash_field = "archive_hash"
    elif kind == "custody":
        artifact = build_custody_manifest(target="production", custody_id="custody-1", received_by="operator-1", artifacts={"readiness": readiness_path}, now=NOW)
        verify = lambda: verify_custody_manifest(artifact, target="production", artifact_paths={"readiness": readiness_path}, now=NOW)
        hash_field = "custody_hash"
    elif kind == "review":
        artifact = _review(readiness, "production")
        verify = lambda: verify_receipt(artifact, readiness, target="production", now=NOW)
        hash_field = "receipt_hash"
    elif kind == "acceptance":
        artifact = _acceptance("production")
        verify = lambda: verify_acceptance(artifact, target="production", expected_deployment_identity=IDENTITY, now=NOW)
        hash_field = "acceptance_hash"
    else:
        artifact = bundle
        verify = lambda: verify_bundle_report(artifact, readiness, target="production", now=NOW)
        hash_field = "verification_hash"
    projection = artifact["artifacts"]["deployment_identity"] if kind == "bundle" else artifact["deployment_identity"]
    projection[field] = changed
    _rehash(artifact, hash_field)
    passed, failures = verify()
    assert not passed
    assert any("deployment_identity" in failure and "不一致" in failure for failure in failures), failures
    assert not any("哈希不匹配" in failure or "verification_hash 不匹配" in failure for failure in failures)


@pytest.mark.parametrize("kind", ["archive", "custody", "review", "acceptance", "bundle"])
def test_production_missing_projection_fails_even_with_valid_hash(tmp_path, kind):
    readiness, bundle, readiness_path, bundle_path = _delivery(tmp_path)
    if kind == "archive":
        artifact = build_archive_manifest(release_id="release-1", target="production", bundle_path=bundle_path, readiness_path=readiness_path, now=NOW)
        verify = lambda: verify_archive_manifest(artifact, bundle, readiness, target="production", now=NOW)
        hash_field = "archive_hash"
    elif kind == "custody":
        artifact = build_custody_manifest(target="production", custody_id="custody-1", received_by="operator-1", artifacts={"readiness": readiness_path}, now=NOW)
        verify = lambda: verify_custody_manifest(artifact, target="production", now=NOW)
        hash_field = "custody_hash"
    elif kind == "review":
        artifact = _review(readiness, "production")
        verify = lambda: verify_receipt(artifact, readiness, target="production", now=NOW)
        hash_field = "receipt_hash"
    elif kind == "acceptance":
        artifact = _acceptance("production")
        verify = lambda: verify_acceptance(artifact, target="production", now=NOW)
        hash_field = "acceptance_hash"
    else:
        artifact = bundle
        verify = lambda: verify_bundle_report(artifact, readiness, target="production", now=NOW)
        hash_field = "verification_hash"
    (artifact["artifacts"] if kind == "bundle" else artifact).pop("deployment_identity")
    _rehash(artifact, hash_field)
    passed, failures = verify()
    assert not passed
    assert any("deployment_identity 缺失" in failure for failure in failures), failures


def test_legacy_pilot_records_keep_original_shapes_and_hashes(tmp_path):
    readiness, bundle, readiness_path, bundle_path = _delivery(tmp_path, "pilot", None)
    archive = build_archive_manifest(release_id="release-1", target="pilot", bundle_path=bundle_path, readiness_path=readiness_path, now=NOW)
    custody = build_custody_manifest(target="pilot", custody_id="custody-1", received_by="operator-1", artifacts={"readiness": readiness_path}, now=NOW)
    review = _review(readiness, "pilot")
    acceptance = _acceptance("pilot", None)
    before = copy.deepcopy([archive, custody, review, acceptance, bundle])
    assert verify_archive_manifest(archive, bundle, readiness, target="pilot", now=NOW) == (True, [])
    assert verify_custody_manifest(custody, target="pilot", now=NOW) == (True, [])
    assert verify_receipt(review, readiness, target="pilot", now=NOW) == (True, [])
    assert verify_acceptance(acceptance, target="pilot", now=NOW) == (True, [])
    assert verify_bundle_report(bundle, readiness, target="pilot", now=NOW) == (True, [])
    assert before == [archive, custody, review, acceptance, bundle]
    assert all("deployment_identity" not in item for item in before)


def test_pilot_archive_preserves_identity_from_bundle_without_readiness_identity(tmp_path):
    readiness, bundle, readiness_path, bundle_path = _delivery(tmp_path, "pilot", identity=None)
    bundle["artifacts"]["deployment_identity"] = IDENTITY
    _rehash(bundle, "verification_hash")
    _write(bundle_path, bundle)
    archive = build_archive_manifest(
        release_id="release-1", target="pilot", bundle_path=bundle_path, readiness_path=readiness_path, now=NOW,
    )
    assert archive["deployment_identity"] == IDENTITY


def test_builders_refuse_production_without_source_identity(tmp_path):
    readiness, _, readiness_path, bundle_path = _delivery(tmp_path, "production", None)
    with pytest.raises(ValueError, match="deployment identity|deployment_identity"):
        build_archive_manifest(release_id="release-1", target="production", bundle_path=bundle_path, readiness_path=readiness_path, now=NOW)
    with pytest.raises(ValueError, match="deployment identity|deployment_identity"):
        build_custody_manifest(target="production", custody_id="custody-1", received_by="operator-1", artifacts={"readiness": readiness_path}, now=NOW)
    with pytest.raises(ValueError, match="deployment identity|deployment_identity"):
        _review(readiness, "production")
    with pytest.raises(ValueError, match="deployment_identity"):
        _acceptance("production", None)


def test_custody_refuses_mixed_sources_and_rechecks_replaced_sources(tmp_path):
    readiness, bundle, readiness_path, bundle_path = _delivery(tmp_path)
    custody = build_custody_manifest(target="production", custody_id="custody-1", received_by="operator-1", artifacts={"readiness": readiness_path}, now=NOW)
    readiness["checks"][0]["observed"]["commit_sha"] = "commit-2"
    _write(readiness_path, readiness)
    with pytest.raises(ValueError, match="deployment_identity.*不一致"):
        build_custody_manifest(target="production", custody_id="custody-1", received_by="operator-1", artifacts={"readiness": readiness_path, "bundle-verification": bundle_path}, now=NOW)
    custody["artifacts"][0]["content_hash"] = json_hash(readiness)
    _rehash(custody, "custody_hash")
    passed, failures = verify_custody_manifest(custody, target="production", artifact_paths={"readiness": readiness_path}, now=NOW)
    assert not passed
    assert any("deployment_identity" in value and "不一致" in value for value in failures)


def test_acceptance_cli_derives_and_verifies_identity(tmp_path, monkeypatch, capsys):
    _, _, readiness_path, _ = _delivery(tmp_path)
    output = tmp_path / "acceptance.json"
    argv = ["acceptance", "--target", "production", "--release-id", "release-1", "--release-batch-id", "run-1", "--tenant-id", "tenant-a"]
    monkeypatch.setattr(sys, "argv", argv + ["--decision", "accepted", "--operator-id", "operator-1", "--approver-id", "auditor-1", "--rationale", "仅用于验证交付版本绑定合同的合成测试记录。", "--artifact", f"readiness={readiness_path}", "--output", str(output)])
    assert acceptance_main() == 0
    assert json.loads(output.read_text())["deployment_identity"] == IDENTITY
    expected_path = _write(tmp_path / "identity.json", IDENTITY)
    monkeypatch.setattr(sys, "argv", argv + ["--verify", str(output), "--deployment-identity", str(expected_path)])
    assert acceptance_main() == 0
    _write(expected_path, dict(IDENTITY, commit_sha="commit-2"))
    assert acceptance_main() == 1
    assert "deployment_identity" in capsys.readouterr().out


@pytest.mark.parametrize("kind", ["custody", "archive", "acceptance"])
def test_operations_blocks_cross_version_delivery_and_hides_payload(tmp_path, kind):
    _, _, readiness_path, bundle_path = _delivery(tmp_path, "pilot")
    if kind == "custody":
        artifact = build_custody_manifest(target="pilot", custody_id="custody-1", received_by="operator-1", artifacts={"readiness": readiness_path}, now=NOW)
        hash_field = "custody_hash"
    elif kind == "archive":
        artifact = build_archive_manifest(release_id="release-1", target="pilot", bundle_path=bundle_path, readiness_path=readiness_path, now=NOW)
        hash_field = "archive_hash"
    else:
        artifact = _acceptance("pilot")
        hash_field = "acceptance_hash"
    artifact["deployment_identity"]["commit_sha"] = "commit-2"
    artifact["payload"] = {"secret": "must-not-leak"}
    _rehash(artifact, hash_field)
    path = _write(tmp_path / f"{kind}.json", artifact)
    with patch("backend.release_readiness.datetime", wraps=datetime) as clock:
        clock.now.return_value = NOW
        projected = load_release_operations(str(readiness_path), now=NOW, **{f"{kind}_path": str(path)})
    assert "deployment_identity_mismatch" in projected["release_chain"]["failure_codes"]
    assert projected["release_chain"]["status"] == "blocked"
    assert "must-not-leak" not in json.dumps(projected)
    assert str(tmp_path) not in json.dumps(projected)
