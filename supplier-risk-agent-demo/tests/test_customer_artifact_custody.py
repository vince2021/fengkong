from __future__ import annotations

from datetime import datetime, timezone
import json

from scripts.customer_artifact_custody import build_custody_manifest, json_hash, verify_custody_manifest
from scripts.evidence_envelope import build_envelope


NOW = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)


def _write(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def test_custody_manifest_is_hash_only_and_rehashes_current_artifacts(tmp_path):
    readiness = tmp_path / "readiness.json"
    preflight = tmp_path / "preflight.json"
    runtime = tmp_path / "runtime-identity-observation.json"
    _write(readiness, {"report_version": "pilot-readiness-v1", "release_batch_id": "run-123"})
    _write(preflight, {"report_version": "customer-pilot-preflight-v1", "release_batch_id": "run-123"})
    runtime.write_text(
        json.dumps(
            build_envelope(
                {
                    "schema_version": "deployment-runtime-observation-evidence-v1",
                    "passed": True,
                    "environment": "customer-runtime",
                    "endpoint_host": "runtime.example.com",
                    "runtime_status": "ready",
                    "release_batch_id": "run-123",
                    "checks": {"https_endpoint": "passed", "runtime_ready": "passed", "expected_identity": "passed"},
                },
                source="pytest",
                commit_sha="commit-1",
                generated_at="2026-10-05T11:00:00Z",
            ),
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    paths = {"readiness": readiness, "preflight": preflight, "runtime-identity": runtime}
    manifest = build_custody_manifest(
        target="pilot",
        custody_id="custody-123",
        received_by="operator-1",
        release_batch_id="run-123",
        artifacts=paths,
        generated_at="2026-10-05T11:30:00Z",
        now=NOW,
    )
    rendered = json.dumps(manifest, ensure_ascii=False)
    assert manifest["status"] == "accepted"
    assert manifest["custody_hash"]
    assert str(tmp_path) not in rendered
    passed, failures = verify_custody_manifest(
        manifest, artifact_paths=paths, target="pilot", expected_batch_id="run-123", now=NOW
    )
    assert passed is True
    assert failures == []


def test_custody_manifest_binds_execution_id(tmp_path):
    readiness = tmp_path / "readiness.json"
    _write(readiness, {"release_batch_id": "run-123"})
    manifest = build_custody_manifest(
        target="pilot", custody_id="custody-execution", received_by="operator-1",
        artifacts={"readiness": readiness}, release_batch_id="run-123", execution_id="execution-123", now=NOW,
    )
    passed, failures = verify_custody_manifest(
        manifest, artifact_paths={"readiness": readiness}, target="pilot",
        expected_batch_id="run-123", expected_execution_id="execution-123", now=NOW,
    )
    assert passed, failures
    passed, failures = verify_custody_manifest(
        manifest, artifact_paths={"readiness": readiness}, target="pilot",
        expected_execution_id="execution-other", now=NOW,
    )
    assert not passed
    assert any("execution_id" in failure for failure in failures)


def test_custody_manifest_detects_replacement_and_batch_drift(tmp_path):
    readiness = tmp_path / "readiness.json"
    _write(readiness, {"release_batch_id": "run-123"})
    manifest = build_custody_manifest(
        target="pilot",
        custody_id="custody-123",
        received_by="operator-1",
        release_batch_id="run-123",
        artifacts={"readiness": readiness},
        generated_at="2026-10-05T11:30:00Z",
        now=NOW,
    )
    _write(readiness, {"release_batch_id": "run-456"})
    passed, failures = verify_custody_manifest(
        manifest, artifact_paths={"readiness": readiness}, target="pilot", expected_batch_id="run-123", now=NOW
    )
    assert passed is False
    assert any("hash 不匹配" in failure for failure in failures)
    assert any("release_batch_id" in failure for failure in failures)


def test_custody_manifest_rejects_stale_or_unsafe_metadata(tmp_path):
    readiness = tmp_path / "readiness.json"
    _write(readiness, {"release_batch_id": "run-123"})
    manifest = build_custody_manifest(
        target="pilot",
        custody_id="custody-123",
        received_by="operator-1",
        release_batch_id="run-123",
        artifacts={"readiness": readiness},
        generated_at="2026-09-01T11:30:00Z",
        now=NOW,
    )
    passed, failures = verify_custody_manifest(manifest, artifact_paths={"readiness": readiness}, target="pilot", now=NOW)
    assert passed is False
    assert "已过期" in "".join(failures)


def test_complete_custody_requires_exact_current_artifact_set(tmp_path):
    readiness = tmp_path / "readiness.json"
    preflight = tmp_path / "preflight.json"
    _write(readiness, {"release_batch_id": "run-123"})
    _write(preflight, {"release_batch_id": "run-123"})
    paths = {"readiness": readiness, "preflight": preflight}
    manifest = build_custody_manifest(
        target="pilot", custody_id="custody-123", received_by="operator-1",
        release_batch_id="run-123", artifacts=paths, now=NOW,
    )

    assert verify_custody_manifest(
        manifest, artifact_paths=paths, require_complete_artifacts=True,
        target="pilot", expected_batch_id="run-123", now=NOW,
    ) == (True, [])
    passed, failures = verify_custody_manifest(
        manifest, artifact_paths={"readiness": readiness}, require_complete_artifacts=True,
        target="pilot", now=NOW,
    )
    assert not passed
    assert any("当前流程之外的 artifact：preflight" in failure for failure in failures)

    partial = build_custody_manifest(
        target="pilot", custody_id="custody-partial", received_by="operator-1",
        release_batch_id="run-123", artifacts={"readiness": readiness}, now=NOW,
    )
    # Legacy diagnostic/pilot verification still allows a partial inventory.
    assert verify_custody_manifest(partial, artifact_paths=paths, target="pilot", now=NOW) == (True, [])
    passed, failures = verify_custody_manifest(
        partial, artifact_paths=paths, require_complete_artifacts=True, target="pilot", now=NOW,
    )
    assert not passed
    assert any("未声明当前 artifact：preflight" in failure for failure in failures)
    passed, failures = verify_custody_manifest(partial, require_complete_artifacts=True, target="pilot", now=NOW)
    assert not passed
    assert any("必须提供当前 artifact 集合" in failure for failure in failures)


def test_custody_manifest_rejects_filename_drift_even_when_hash_matches(tmp_path):
    readiness = tmp_path / "readiness.json"
    _write(readiness, {"release_batch_id": "run-123"})
    manifest = build_custody_manifest(
        target="pilot", custody_id="custody-name", received_by="operator-1",
        release_batch_id="run-123", artifacts={"readiness": readiness}, now=NOW,
    )
    manifest["artifacts"][0]["filename"] = "renamed-readiness.json"
    manifest["custody_hash"] = json_hash({key: value for key, value in manifest.items() if key != "custody_hash"})
    passed, failures = verify_custody_manifest(
        manifest, artifact_paths={"readiness": readiness}, target="pilot", now=NOW,
    )
    assert not passed
    assert any("filename 与当前 artifact 不一致：readiness" in failure for failure in failures)
