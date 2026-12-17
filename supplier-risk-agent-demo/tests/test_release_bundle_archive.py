from __future__ import annotations

from datetime import datetime, timezone
import json

import pytest

from scripts.pilot_release_gate import verify_archive_manifest
from scripts.release_bundle_archive import build_archive_manifest as _build_archive_manifest, json_hash
from scripts.verify_release_bundle import build_bundle_verification
from test_verify_release_bundle import _bundle_inputs
from test_delivery_deployment_identity import _delivery


NOW = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)


def build_archive_manifest(**kwargs):
    # All complete fixtures allocate an actual raw PostgreSQL envelope.
    paths = dict(kwargs.pop("artifact_paths", {}) or {})
    paths["postgres-business"] = kwargs["readiness_path"].parent / "evidence/postgres-business-regression.json"
    return _build_archive_manifest(**kwargs, artifact_paths=paths)


def _write_bundle(tmp_path, *, release_batch_id: str | None = None):
    evidence_dir, readiness, readiness_path, preflight_path, manifest_path = _bundle_inputs(
        tmp_path,
        release_batch_id=release_batch_id,
    )
    bundle = build_bundle_verification(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        now=NOW,
    )
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
    return readiness_path, preflight_path, manifest_path, bundle_path, bundle


def test_archive_manifest_is_hash_only_and_binds_bundle(tmp_path):
    readiness_path, preflight_path, manifest_path, bundle_path, bundle = _write_bundle(tmp_path)
    manifest = build_archive_manifest(
        release_id="pilot-20261005-001",
        target="pilot",
        bundle_path=bundle_path,
        readiness_path=readiness_path,
        artifact_paths={"preflight": preflight_path, "intake-manifest": manifest_path},
        generated_at=NOW.isoformat().replace("+00:00", "Z"),
        now=NOW,
    )
    assert manifest["status"] == "ready"
    assert manifest["bundle_verification_hash"] == bundle["verification_hash"]
    assert all(set(item) == {"kind", "filename", "content_hash"} for item in manifest["artifacts"])
    rendered = json.dumps(manifest, ensure_ascii=False)
    assert str(tmp_path) not in rendered
    assert "customer-sandbox" not in rendered
    assert manifest["archive_hash"] == json_hash({key: value for key, value in manifest.items() if key != "archive_hash"})
    passed, failures = verify_archive_manifest(
        manifest,
        bundle,
        json.loads(readiness_path.read_text()),
        target="pilot",
        now=NOW,
    )
    assert passed is True
    assert failures == []


def test_archive_cannot_supply_attempt_missing_from_legacy_bundle(tmp_path):
    readiness_path, preflight_path, manifest_path, bundle_path, bundle = _write_bundle(tmp_path)
    arguments = dict(
        release_id="pilot-20261005-execution", target="pilot",
        bundle_path=bundle_path, readiness_path=readiness_path,
        artifact_paths={"preflight": preflight_path, "intake-manifest": manifest_path},
        generated_at=NOW.isoformat().replace("+00:00", "Z"), now=NOW,
    )
    with pytest.raises(ValueError, match="execution_id"):
        build_archive_manifest(**arguments, execution_id="execution-123")

    archive = build_archive_manifest(**arguments)
    archive["execution_id"] = "execution-123"
    archive["archive_hash"] = json_hash({key: value for key, value in archive.items() if key != "archive_hash"})
    passed, failures = verify_archive_manifest(
        archive, bundle, json.loads(readiness_path.read_text()), target="pilot", now=NOW,
    )
    assert not passed
    assert "release archive execution_id 与 bundle/期望执行不一致" in failures


def test_archive_rejects_blocked_bundle(tmp_path):
    readiness_path, _, _, bundle_path, bundle = _write_bundle(tmp_path)
    bundle["status"] = "blocked"
    bundle["verification_hash"] = json_hash({key: value for key, value in bundle.items() if key != "verification_hash"})
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
    with pytest.raises(ValueError, match="未通过"):
        build_archive_manifest(
            release_id="pilot-20261005-001",
            target="pilot",
            bundle_path=bundle_path,
            readiness_path=readiness_path,
        )


def test_archive_gate_rejects_tampered_hash_or_unsafe_filename(tmp_path):
    readiness_path, _, _, bundle_path, bundle = _write_bundle(tmp_path)
    manifest = build_archive_manifest(
        release_id="pilot-20261005-001",
        target="pilot",
        bundle_path=bundle_path,
        readiness_path=readiness_path,
        generated_at=NOW.isoformat().replace("+00:00", "Z"),
        now=NOW,
    )
    manifest["archive_hash"] = json_hash({key: value for key, value in manifest.items() if key != "archive_hash"})
    manifest["artifacts"][0]["filename"] = "../readiness.json"
    passed, failures = verify_archive_manifest(manifest, bundle, json.loads(readiness_path.read_text()), target="pilot")
    assert passed is False
    assert any("不安全" in failure for failure in failures)


def test_archive_builder_rejects_duplicate_basenames(tmp_path):
    readiness_path, _, _, bundle_path, bundle = _write_bundle(tmp_path)
    first = tmp_path / "source-a" / "same.json"
    second = tmp_path / "source-b" / "same.json"
    first.parent.mkdir()
    second.parent.mkdir()
    first.write_text(json.dumps({"source": "a"}), encoding="utf-8")
    second.write_text(json.dumps({"source": "b"}), encoding="utf-8")
    with pytest.raises(ValueError, match="filename 重复"):
        build_archive_manifest(
            release_id="pilot-20261005-duplicate-name",
            target="pilot",
            bundle_path=bundle_path,
            readiness_path=readiness_path,
            artifact_paths={"source-a": first, "source-b": second},
            generated_at=NOW.isoformat().replace("+00:00", "Z"),
            now=NOW,
        )


def test_archive_gate_rejects_duplicate_filenames_after_rehash(tmp_path):
    readiness_path, _, _, bundle_path, bundle = _write_bundle(tmp_path)
    manifest = build_archive_manifest(
        release_id="pilot-20261005-duplicate-gate",
        target="pilot",
        bundle_path=bundle_path,
        readiness_path=readiness_path,
        generated_at=NOW.isoformat().replace("+00:00", "Z"),
        now=NOW,
    )
    manifest["artifacts"][1]["filename"] = manifest["artifacts"][0]["filename"]
    manifest["archive_hash"] = json_hash({key: value for key, value in manifest.items() if key != "archive_hash"})
    passed, failures = verify_archive_manifest(
        manifest, bundle, json.loads(readiness_path.read_text()), target="pilot", now=NOW,
    )
    assert not passed
    assert any("filename 重复" in failure for failure in failures)


def test_archive_builder_strict_mode_requires_bundle_declared_artifacts(tmp_path):
    readiness_path, _, _, bundle_path, _ = _write_bundle(tmp_path)
    with pytest.raises(ValueError, match="缺少 bundle 声明的 artifact"):
        build_archive_manifest(
            release_id="pilot-20261005-bundle-closure",
            target="pilot",
            bundle_path=bundle_path,
            readiness_path=readiness_path,
            require_bundle_artifacts=True,
            generated_at=NOW.isoformat().replace("+00:00", "Z"),
            now=NOW,
        )


def test_archive_gate_strict_mode_rejects_bundle_artifact_omission(tmp_path):
    readiness_path, _, _, bundle_path, bundle = _write_bundle(tmp_path)
    manifest = build_archive_manifest(
        release_id="pilot-20261005-bundle-gate",
        target="pilot",
        bundle_path=bundle_path,
        readiness_path=readiness_path,
        generated_at=NOW.isoformat().replace("+00:00", "Z"),
        now=NOW,
    )
    passed, failures = verify_archive_manifest(
        manifest, bundle, json.loads(readiness_path.read_text()), target="pilot",
        require_bundle_artifacts=True, now=NOW,
    )
    assert not passed
    assert any("缺少 bundle 声明的 preflight entry" in failure for failure in failures)
    assert any("缺少 bundle 声明的 intake-manifest entry" in failure for failure in failures)


def test_production_archive_defaults_to_bundle_closure(tmp_path):
    _, bundle, readiness_path, bundle_path = _delivery(tmp_path)
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps({"status": "ready"}), encoding="utf-8")
    bundle["artifacts"]["preflight_report_hash"] = json_hash(json.loads(preflight_path.read_text()))
    bundle["verification_hash"] = json_hash({key: value for key, value in bundle.items() if key != "verification_hash"})
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
    with pytest.raises(ValueError, match="缺少 bundle 声明的 artifact.*preflight"):
        build_archive_manifest(
            release_id="release-production-closure",
            target="production",
            bundle_path=bundle_path,
            readiness_path=readiness_path,
            now=datetime(2026, 10, 26, 12, 0, tzinfo=timezone.utc),
        )


def test_archive_gate_rejects_expired_manifest(tmp_path):
    readiness_path, _, _, bundle_path, bundle = _write_bundle(tmp_path)
    manifest = build_archive_manifest(
        release_id="pilot-20261005-001",
        target="pilot",
        bundle_path=bundle_path,
        readiness_path=readiness_path,
        generated_at=NOW.isoformat().replace("+00:00", "Z"),
        now=NOW,
    )
    manifest["generated_at"] = "2026-09-20T12:00:00Z"
    manifest["archive_hash"] = json_hash({key: value for key, value in manifest.items() if key != "archive_hash"})
    passed, failures = verify_archive_manifest(
        manifest,
        bundle,
        json.loads(readiness_path.read_text()),
        target="pilot",
        now=NOW,
    )
    assert passed is False
    assert any("release archive 已过期" in failure for failure in failures)


def test_archive_supports_tenant_and_retention_metadata(tmp_path):
    readiness_path, _, _, bundle_path, bundle = _write_bundle(tmp_path)
    manifest = build_archive_manifest(
        release_id="pilot-20261005-tenant-a",
        target="pilot",
        bundle_path=bundle_path,
        readiness_path=readiness_path,
        tenant_id="tenant-a",
        retention_until="2026-12-31T00:00:00Z",
        retention_policy_ref="customer-30d-v1",
        generated_at=NOW.isoformat().replace("+00:00", "Z"),
        now=NOW,
    )
    passed, failures = verify_archive_manifest(
        manifest,
        bundle,
        json.loads(readiness_path.read_text()),
        target="pilot",
        expected_tenant_id="tenant-a",
        now=NOW,
    )
    assert passed, failures
    assert manifest["tenant_id"] == "tenant-a"
    assert manifest["retention_policy_ref"] == "customer-30d-v1"

    passed, failures = verify_archive_manifest(
        manifest,
        bundle,
        json.loads(readiness_path.read_text()),
        target="pilot",
        expected_tenant_id="tenant-b",
        now=NOW,
    )
    assert not passed
    assert any("tenant_id" in failure for failure in failures)


def test_archive_rejects_invalid_retention_window(tmp_path):
    readiness_path, _, _, bundle_path, _ = _write_bundle(tmp_path)
    with pytest.raises(ValueError, match="retention_until"):
        build_archive_manifest(
            release_id="pilot-20261005-001",
            target="pilot",
            bundle_path=bundle_path,
            readiness_path=readiness_path,
            retention_until="2026-10-04T00:00:00Z",
            generated_at=NOW.isoformat().replace("+00:00", "Z"),
            now=NOW,
        )


def test_archive_binds_release_batch_from_bundle_and_readiness(tmp_path):
    readiness_path, _, _, bundle_path, bundle = _write_bundle(tmp_path, release_batch_id="run-123")
    manifest = build_archive_manifest(
        release_id="pilot-20261005-batch",
        target="pilot",
        bundle_path=bundle_path,
        readiness_path=readiness_path,
        generated_at=NOW.isoformat().replace("+00:00", "Z"),
        now=NOW,
    )
    assert manifest["release_batch_id"] == "run-123"
    passed, failures = verify_archive_manifest(
        manifest,
        bundle,
        json.loads(readiness_path.read_text()),
        target="pilot",
        now=NOW,
    )
    assert passed is True, failures

    manifest["release_batch_id"] = "run-456"
    manifest["archive_hash"] = json_hash({key: value for key, value in manifest.items() if key != "archive_hash"})
    passed, failures = verify_archive_manifest(
        manifest,
        bundle,
        json.loads(readiness_path.read_text()),
        target="pilot",
        now=NOW,
    )
    assert passed is False
    assert any("release_batch_id" in failure for failure in failures)
