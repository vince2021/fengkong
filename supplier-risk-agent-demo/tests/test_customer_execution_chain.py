from __future__ import annotations

from datetime import datetime, timezone
import base64
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend.evidence_signing_trust import TRUST_DIRECTORY_SCHEMA_VERSION, directory_hash
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM, public_key_fingerprint
from scripts.customer_execution_chain import build_execution_chain, json_hash, verify_execution_chain
from scripts.customer_execution_receipt import receipt_hash, sign_customer_execution_receipt


NOW = datetime(2026, 10, 6, 12, 0, tzinfo=timezone.utc)


def _receipt(*, execution_id: str, attempt: int, generated_at: str, status: str, lifecycle_status: str = "active", supersedes: str | None = None, target: str = "pilot", required_checks: list[str] | None = None) -> dict:
    check_status = "passed" if status == "passed" else "failed"
    receipt = {
        "receipt_version": "customer-execution-receipt-v1",
        "target": target,
        "execution_id": execution_id,
        "release_batch_id": "run-123",
        "tenant_id": "tenant-a",
        "source": "customer-runner",
        "generated_at": generated_at,
        "status": status,
        "attempt": attempt,
        "lifecycle_status": lifecycle_status,
        "supersedes_execution_id": supersedes,
        "checks": [
            {"key": key, "status": check_status, "reference": f"{key}-{execution_id}", "evidence_hash": "a" * 64 if status == "passed" else None, "failure_code": None if status == "passed" else "CHECK_FAILED"}
            for key in ("oidc", "workspace_smoke")
        ],
    }
    if required_checks is not None:
        receipt["required_checks"] = required_checks
    receipt["receipt_hash"] = receipt_hash(receipt)
    return receipt


@pytest.mark.parametrize("scope", [42, {"oidc": True}, ["oidc", {}], ["oidc", []]])
def test_invalid_receipt_scope_blocks_chain_without_crashing(tmp_path, scope):
    receipt = _receipt(execution_id="run-1", attempt=1, generated_at="2026-10-06T11:00:00Z", status="passed")
    receipt["required_checks"] = scope
    receipt["receipt_hash"] = receipt_hash(receipt)
    path = tmp_path / "receipt.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    chain = build_execution_chain(target="pilot", receipt_paths=[path], release_batch_id="run-123", tenant_id="tenant-a", now=NOW)
    assert chain["status"] == "blocked"
    assert any("required_checks scope 无效" in failure for failure in chain["failures"])


@pytest.mark.parametrize("field", ["top", "entry"])
@pytest.mark.parametrize("scope", [["oidc", {}], ["oidc", []], 42])
def test_invalid_chain_scope_is_reported_without_crashing(tmp_path, field, scope):
    receipt = _receipt(execution_id="run-1", attempt=1, generated_at="2026-10-06T11:00:00Z", status="passed", required_checks=["oidc", "workspace_smoke"])
    path = tmp_path / "receipt.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    chain = build_execution_chain(target="pilot", receipt_paths=[path], release_batch_id="run-123", tenant_id="tenant-a", now=NOW)
    if field == "top":
        chain["required_checks"] = scope
    else:
        chain["executions"][0]["required_checks"] = scope
    chain["chain_hash"] = json_hash({key: value for key, value in chain.items() if key != "chain_hash"})
    valid, failures = verify_execution_chain(chain, target="pilot", expected_release_batch_id="run-123", expected_tenant_id="tenant-a", require_declared_scope=True, now=NOW)
    assert not valid
    assert any("scope" in failure or "required_checks" in failure for failure in failures)


def test_chain_accepts_failed_attempt_superseded_by_passed_attempt(tmp_path):
    first = tmp_path / "attempt-1.json"
    second = tmp_path / "attempt-2.json"
    first.write_text(json.dumps(_receipt(execution_id="run-1", attempt=1, generated_at="2026-10-06T10:00:00Z", status="failed", lifecycle_status="superseded")), encoding="utf-8")
    second.write_text(json.dumps(_receipt(execution_id="run-2", attempt=2, generated_at="2026-10-06T11:00:00Z", status="passed", supersedes="run-1")), encoding="utf-8")

    chain = build_execution_chain(
        target="pilot",
        receipt_paths=[first, second],
        release_batch_id="run-123",
        tenant_id="tenant-a",
        now=NOW,
    )
    assert chain["status"] == "passed", chain["failures"]
    assert chain["latest_execution_id"] == "run-2"
    assert verify_execution_chain(chain, target="pilot", expected_release_batch_id="run-123", expected_tenant_id="tenant-a", now=NOW) == (True, [])


def test_chain_binds_runner_summary_hash_across_attempts(tmp_path):
    summary_hash = "d" * 64
    first_payload = _receipt(execution_id="run-summary-1", attempt=1, generated_at="2026-10-06T10:00:00Z", status="failed", lifecycle_status="superseded")
    second_payload = _receipt(execution_id="run-summary-2", attempt=2, generated_at="2026-10-06T11:00:00Z", status="passed", supersedes="run-summary-1")
    first_payload["customer_runner_summary_hash"] = summary_hash
    second_payload["customer_runner_summary_hash"] = summary_hash
    first_payload["receipt_hash"] = receipt_hash(first_payload)
    second_payload["receipt_hash"] = receipt_hash(second_payload)
    first = tmp_path / "summary-attempt-1.json"
    second = tmp_path / "summary-attempt-2.json"
    first.write_text(json.dumps(first_payload), encoding="utf-8")
    second.write_text(json.dumps(second_payload), encoding="utf-8")
    chain = build_execution_chain(
        target="pilot", receipt_paths=[first, second], release_batch_id="run-123", tenant_id="tenant-a",
        expected_runner_summary_hash=summary_hash, now=NOW,
    )
    assert chain["status"] == "passed", chain["failures"]
    assert chain["customer_runner_summary_hash"] == summary_hash
    assert verify_execution_chain(
        chain, target="pilot", expected_release_batch_id="run-123", expected_tenant_id="tenant-a",
        expected_runner_summary_hash=summary_hash, now=NOW,
    ) == (True, [])


def test_chain_rejects_historical_attempt_runner_summary_drift(tmp_path):
    summary_hash = "e" * 64
    payload = _receipt(execution_id="run-summary-drift", attempt=1, generated_at="2026-10-06T11:00:00Z", status="passed")
    payload["customer_runner_summary_hash"] = summary_hash
    payload["receipt_hash"] = receipt_hash(payload)
    path = tmp_path / "summary-drift.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    chain = build_execution_chain(
        target="pilot", receipt_paths=[path], release_batch_id="run-123", tenant_id="tenant-a",
        expected_runner_summary_hash=summary_hash, now=NOW,
    )
    chain["executions"][0]["customer_runner_summary_hash"] = "f" * 64
    chain["chain_hash"] = json_hash({key: value for key, value in chain.items() if key != "chain_hash"})
    valid, failures = verify_execution_chain(
        chain, target="pilot", expected_release_batch_id="run-123", expected_tenant_id="tenant-a",
        expected_runner_summary_hash=summary_hash, now=NOW,
    )
    assert not valid
    assert "execution 未绑定当前 runner summary" in "".join(failures)


def test_chain_rejects_attempt_gap_and_latest_failed(tmp_path):
    first = tmp_path / "attempt-1.json"
    third = tmp_path / "attempt-3.json"
    first.write_text(json.dumps(_receipt(execution_id="run-1", attempt=1, generated_at="2026-10-06T10:00:00Z", status="failed", lifecycle_status="superseded")), encoding="utf-8")
    third.write_text(json.dumps(_receipt(execution_id="run-3", attempt=3, generated_at="2026-10-06T11:00:00Z", status="failed", supersedes="run-1")), encoding="utf-8")
    chain = build_execution_chain(target="pilot", receipt_paths=[first, third], release_batch_id="run-123", tenant_id="tenant-a", now=NOW)
    assert chain["status"] == "blocked"
    assert any("attempt" in failure for failure in chain["failures"])


def test_chain_hash_and_latest_binding_reject_tampering(tmp_path):
    receipt = tmp_path / "attempt-1.json"
    receipt.write_text(json.dumps(_receipt(execution_id="run-1", attempt=1, generated_at="2026-10-06T11:00:00Z", status="passed")), encoding="utf-8")
    chain = build_execution_chain(target="pilot", receipt_paths=[receipt], release_batch_id="run-123", tenant_id="tenant-a", now=NOW)
    chain["latest_execution_id"] = "run-other"
    assert verify_execution_chain(chain, target="pilot", expected_release_batch_id="run-123", expected_tenant_id="tenant-a", now=NOW)[0] is False


def test_chain_rejects_revoked_latest_attempt(tmp_path):
    receipt = tmp_path / "attempt-1.json"
    payload = _receipt(execution_id="run-1", attempt=1, generated_at="2026-10-06T11:00:00Z", status="passed", lifecycle_status="revoked")
    payload["revoked_at"] = "2026-10-06T11:30:00Z"
    payload["receipt_hash"] = receipt_hash(payload)
    receipt.write_text(json.dumps(payload), encoding="utf-8")
    chain = build_execution_chain(target="pilot", receipt_paths=[receipt], release_batch_id="run-123", tenant_id="tenant-a", now=NOW)
    assert chain["status"] == "blocked"
    assert any("撤销" in failure for failure in chain["failures"])


def test_chain_can_add_object_storage_gate_without_relaxing_oidc(tmp_path):
    receipt = _receipt(execution_id="run-storage", attempt=1, generated_at="2026-10-06T11:00:00Z", status="passed")
    receipt["checks"].append({
        "key": "object_storage",
        "status": "passed",
        "reference": "storage-run-1",
        "evidence_hash": "b" * 64,
        "retention_mode": "compliance",
        "retention_until": "2026-12-31T00:00:00Z",
        "retention_lock_reference": "retention-lock-1",
        "retention_lock_evidence_hash": "c" * 64,
        "download_audit_reference": "download-audit-1",
        "download_audit_evidence_hash": "d" * 64,
        "cross_tenant_denial_reference": "tenant-denial-1",
        "cross_tenant_denial_evidence_hash": "e" * 64,
    })
    receipt["receipt_hash"] = receipt_hash(receipt)
    path = tmp_path / "storage.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    chain = build_execution_chain(target="pilot", receipt_paths=[path], release_batch_id="run-123", tenant_id="tenant-a", required_checks={"object_storage"}, now=NOW)
    assert chain["status"] == "passed", chain["failures"]
    assert chain["required_checks"] == ["object_storage", "oidc", "workspace_smoke"]
    assert verify_execution_chain(chain, target="pilot", expected_release_batch_id="run-123", expected_tenant_id="tenant-a", required_checks={"object_storage"}, now=NOW) == (True, [])


def test_chain_binds_customer_trusted_signature_policy(tmp_path):
    private = Ed25519PrivateKey.generate()
    private_b64 = base64.b64encode(private.private_bytes_raw()).decode("ascii")
    public_key = base64.b64encode(private.public_key().public_bytes_raw()).decode("ascii")
    entry = {
        "key_id": "chain-runner-key-v1",
        "algorithm": ED25519_SIGNATURE_ALGORITHM,
        "public_key": public_key,
        "public_key_fingerprint": public_key_fingerprint(public_key),
        "status": "active",
        "not_before": "2026-01-01T00:00:00Z",
        "not_after": "2026-12-31T00:00:00Z",
    }
    directory = {
        "schema_version": TRUST_DIRECTORY_SCHEMA_VERSION,
        "directory_id": "chain-runner-directory",
        "issuer": "customer-kms",
        "published_at": "2026-10-01T00:00:00Z",
        "keys": [entry],
    }
    directory["directory_hash"] = directory_hash(directory)
    signed = sign_customer_execution_receipt(_receipt(execution_id="signed-run", attempt=1, generated_at="2026-10-06T11:00:00Z", status="passed"), signing_private_key=private_b64, signing_key_id=entry["key_id"])
    path = tmp_path / "signed.json"
    path.write_text(json.dumps(signed), encoding="utf-8")
    chain = build_execution_chain(target="pilot", receipt_paths=[path], release_batch_id="run-123", tenant_id="tenant-a", trusted_directory=directory, require_trusted_signature=True, now=NOW)
    assert chain["status"] == "passed", chain["failures"]
    assert chain["signature_policy"] == "trusted_directory"
    assert chain["signatures_verified"] is True
    assert verify_execution_chain(chain, target="pilot", expected_release_batch_id="run-123", expected_tenant_id="tenant-a", trusted_directory=directory, require_trusted_signature=True, now=NOW) == (True, [])

    signed["signature"]["value"] = base64.b64encode(bytes(64)).decode("ascii")
    path.write_text(json.dumps(signed), encoding="utf-8")
    rejected = build_execution_chain(target="pilot", receipt_paths=[path], release_batch_id="run-123", tenant_id="tenant-a", trusted_directory=directory, require_trusted_signature=True, now=NOW)
    assert rejected["status"] == "blocked"
    assert rejected["signatures_verified"] is False


def test_chain_rejects_historical_entry_without_trusted_signature_metadata(tmp_path):
    private = Ed25519PrivateKey.generate()
    private_b64 = base64.b64encode(private.private_bytes_raw()).decode("ascii")
    public_key = base64.b64encode(private.public_key().public_bytes_raw()).decode("ascii")
    entry = {
        "key_id": "chain-runner-key-v1", "algorithm": ED25519_SIGNATURE_ALGORITHM,
        "public_key": public_key, "public_key_fingerprint": public_key_fingerprint(public_key),
        "status": "active", "not_before": "2026-01-01T00:00:00Z", "not_after": "2026-12-31T00:00:00Z",
    }
    directory = {
        "schema_version": TRUST_DIRECTORY_SCHEMA_VERSION, "directory_id": "chain-runner-directory",
        "issuer": "customer-kms", "published_at": "2026-10-01T00:00:00Z", "keys": [entry],
    }
    directory["directory_hash"] = directory_hash(directory)
    signed = sign_customer_execution_receipt(
        _receipt(execution_id="signed-run", attempt=1, generated_at="2026-10-06T11:00:00Z", status="passed"),
        signing_private_key=private_b64, signing_key_id=entry["key_id"],
    )
    path = tmp_path / "signed.json"
    path.write_text(json.dumps(signed), encoding="utf-8")
    chain = build_execution_chain(target="pilot", receipt_paths=[path], release_batch_id="run-123", tenant_id="tenant-a",
                                  trusted_directory=directory, require_trusted_signature=True, now=NOW)
    chain["executions"][0]["signature_present"] = False
    chain["chain_hash"] = json_hash({key: value for key, value in chain.items() if key != "chain_hash"})
    valid, failures = verify_execution_chain(
        chain, target="pilot", expected_release_batch_id="run-123", expected_tenant_id="tenant-a",
        trusted_directory=directory, require_trusted_signature=True, now=NOW,
    )
    assert not valid
    assert "execution 未声明签名已验证" in "".join(failures)


def test_production_chain_propagates_and_requires_declared_scope(tmp_path):
    receipt = _receipt(
        execution_id="production-run",
        attempt=1,
        generated_at="2026-10-06T11:00:00Z",
        status="passed",
        target="production",
        required_checks=["backup_restore", "database", "oidc", "workspace_smoke"],
    )
    receipt["checks"] = [
        {"key": key, "status": "passed", "reference": f"{key}-1", "evidence_hash": "a" * 64}
        for key in ("oidc", "database", "backup_restore", "workspace_smoke")
    ]
    receipt["deployment_identity"] = {
        "image_digest": "sha256:" + "1" * 64,
        "commit_sha": "commit-20261006",
        "migration_head": "20261001_0118",
    }
    receipt["receipt_hash"] = receipt_hash(receipt)
    path = tmp_path / "production.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")

    chain = build_execution_chain(
        target="production",
        receipt_paths=[path],
        release_batch_id="run-123",
        tenant_id="tenant-a",
        now=NOW,
    )
    assert chain["status"] == "passed", chain["failures"]
    assert chain["deployment_identity"]["commit_sha"] == "commit-20261006"
    assert chain["required_checks"] == ["backup_restore", "database", "oidc", "workspace_smoke"]
    assert chain["executions"][0]["required_checks"] == ["backup_restore", "database", "oidc", "workspace_smoke"]
    assert verify_execution_chain(
        chain,
        target="production",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        now=NOW,
    ) == (True, [])


def test_chain_rejects_identity_drift_between_attempts(tmp_path):
    first_payload = _receipt(execution_id="identity-run-1", attempt=1, generated_at="2026-10-06T10:00:00Z", status="failed", lifecycle_status="superseded")
    second_payload = _receipt(execution_id="identity-run-2", attempt=2, generated_at="2026-10-06T11:00:00Z", status="passed", supersedes="identity-run-1")
    for payload, digest in ((first_payload, "3"), (second_payload, "4")):
        payload["deployment_identity"] = {
            "image_digest": "sha256:" + digest * 64,
            "commit_sha": "commit-20261006",
            "migration_head": "20261001_0118",
        }
        payload["receipt_hash"] = receipt_hash(payload)
    first = tmp_path / "identity-1.json"
    second = tmp_path / "identity-2.json"
    first.write_text(json.dumps(first_payload), encoding="utf-8")
    second.write_text(json.dumps(second_payload), encoding="utf-8")
    chain = build_execution_chain(target="pilot", receipt_paths=[first, second], release_batch_id="run-123", tenant_id="tenant-a", now=NOW)
    assert chain["status"] == "blocked"
    assert any("deployment identity" in failure for failure in chain["failures"])


def test_chain_rejects_top_level_identity_drift_from_latest_entry(tmp_path):
    payload = _receipt(execution_id="identity-run", attempt=1, generated_at="2026-10-06T11:00:00Z", status="passed")
    payload["deployment_identity"] = {
        "image_digest": "sha256:" + "5" * 64,
        "commit_sha": "commit-20261006",
        "migration_head": "20261001_0118",
    }
    payload["receipt_hash"] = receipt_hash(payload)
    path = tmp_path / "identity.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    chain = build_execution_chain(target="pilot", receipt_paths=[path], release_batch_id="run-123", tenant_id="tenant-a", now=NOW)
    chain["deployment_identity"] = {
        **chain["deployment_identity"],
        "commit_sha": "commit-drift",
    }
    chain["chain_hash"] = json_hash({key: value for key, value in chain.items() if key != "chain_hash"})
    valid, failures = verify_execution_chain(chain, target="pilot", expected_release_batch_id="run-123", expected_tenant_id="tenant-a", now=NOW)
    assert not valid
    assert any("deployment identity" in failure for failure in failures)


def test_production_chain_blocks_missing_or_drifted_scope(tmp_path):
    receipt = _receipt(
        execution_id="production-run",
        attempt=1,
        generated_at="2026-10-06T11:00:00Z",
        status="passed",
        target="production",
        required_checks=["oidc", "database"],
    )
    receipt["checks"] = [
        {"key": key, "status": "passed", "reference": f"{key}-1", "evidence_hash": "a" * 64}
        for key in ("oidc", "database", "backup_restore", "workspace_smoke")
    ]
    receipt["receipt_hash"] = receipt_hash(receipt)
    path = tmp_path / "production-drifted.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")

    chain = build_execution_chain(
        target="production",
        receipt_paths=[path],
        release_batch_id="run-123",
        tenant_id="tenant-a",
        now=NOW,
    )
    assert chain["status"] == "blocked"
    assert any("required_checks" in failure for failure in chain["failures"])


def test_pilot_chain_remains_compatible_with_legacy_scope_omission(tmp_path):
    receipt = _receipt(execution_id="pilot-legacy", attempt=1, generated_at="2026-10-06T11:00:00Z", status="passed")
    path = tmp_path / "pilot-legacy.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")

    chain = build_execution_chain(target="pilot", receipt_paths=[path], release_batch_id="run-123", tenant_id="tenant-a", now=NOW)
    assert chain["status"] == "passed", chain["failures"]
    assert chain["executions"][0]["required_checks"] == []


def test_chain_rejects_cross_tenant_receipt_stitching(tmp_path):
    receipt = _receipt(
        execution_id="cross-tenant",
        attempt=1,
        generated_at="2026-10-06T11:00:00Z",
        status="passed",
    )
    receipt["tenant_id"] = "tenant-b"
    receipt["receipt_hash"] = receipt_hash(receipt)
    path = tmp_path / "cross-tenant.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")

    chain = build_execution_chain(
        target="pilot",
        receipt_paths=[path],
        release_batch_id="run-123",
        tenant_id="tenant-a",
        now=NOW,
    )
    assert chain["status"] == "blocked"
    assert any("tenant_id" in failure for failure in chain["failures"])


def test_production_chain_requires_tenant_binding(tmp_path):
    receipt = _receipt(
        execution_id="production-no-tenant",
        attempt=1,
        generated_at="2026-10-06T11:00:00Z",
        status="passed",
        target="production",
        required_checks=["backup_restore", "database", "oidc", "workspace_smoke"],
    )
    receipt.pop("tenant_id")
    receipt["checks"] = [
        {"key": key, "status": "passed", "reference": f"{key}-1", "evidence_hash": "a" * 64}
        for key in ("oidc", "database", "backup_restore", "workspace_smoke")
    ]
    receipt["receipt_hash"] = receipt_hash(receipt)
    path = tmp_path / "production-no-tenant.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    chain = build_execution_chain(
        target="production",
        receipt_paths=[path],
        release_batch_id="run-123",
        now=NOW,
    )
    assert chain["status"] == "blocked"
    assert any("必须声明 tenant_id" in failure for failure in chain["failures"])
