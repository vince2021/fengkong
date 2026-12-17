from __future__ import annotations

from datetime import datetime, timezone
import base64
import copy

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend.evidence_signing_trust import TRUST_DIRECTORY_SCHEMA_VERSION, directory_hash
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM, public_key_fingerprint
from scripts.customer_execution_receipt import receipt_hash, sign_customer_execution_receipt, verify_customer_execution_receipt


NOW = datetime(2026, 10, 6, 12, 0, tzinfo=timezone.utc)


def _receipt(*, target: str = "pilot", tenant_id: str | None = "tenant-a") -> dict:
    payload = {
        "receipt_version": "customer-execution-receipt-v1",
        "target": target,
        "execution_id": "customer-run-001",
        "release_batch_id": "run-123",
        "tenant_id": tenant_id,
        "source": "customer-runner",
        "generated_at": "2026-10-06T11:30:00Z",
        "status": "passed",
        "checks": [
            {"key": "oidc", "status": "passed", "reference": "oidc-run-001", "evidence_hash": "a" * 64},
            {"key": "database", "status": "passed", "reference": "db-run-001", "evidence_hash": "b" * 64},
            {"key": "backup_restore", "status": "passed", "reference": "backup-run-001", "evidence_hash": "c" * 64},
        ],
    }
    payload["receipt_hash"] = receipt_hash(payload)
    return payload


def test_execution_receipt_accepts_safe_passed_customer_run():
    passed, failures = verify_customer_execution_receipt(
        _receipt(),
        target="pilot",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        required_checks={"oidc"},
        now=NOW,
    )
    assert passed is True
    assert failures == []


def test_execution_receipt_rejects_batch_tenant_and_hash_drift():
    receipt = _receipt()
    receipt["release_batch_id"] = "run-456"
    receipt["tenant_id"] = "tenant-b"
    passed, failures = verify_customer_execution_receipt(
        receipt,
        target="pilot",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        required_checks={"oidc"},
        now=NOW,
    )
    assert passed is False
    assert any("release_batch_id" in failure for failure in failures)
    assert any("tenant_id" in failure for failure in failures)
    assert any("hash" in failure for failure in failures)


def test_execution_receipt_can_bind_check_hash_to_intake_envelope():
    receipt = _receipt()
    passed, failures = verify_customer_execution_receipt(
        receipt,
        target="pilot",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        required_checks={"oidc"},
        expected_evidence_hashes={"oidc": "a" * 64},
        now=NOW,
    )
    assert passed, failures
    receipt["checks"][0]["evidence_hash"] = "f" * 64
    receipt["receipt_hash"] = receipt_hash(receipt)
    passed, failures = verify_customer_execution_receipt(
        receipt,
        target="pilot",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        required_checks={"oidc"},
        expected_evidence_hashes={"oidc": "a" * 64},
        now=NOW,
    )
    assert not passed
    assert "未绑定已摄取 oidc envelope" in "".join(failures)


def test_execution_receipt_can_bind_runner_summary_hash():
    receipt = _receipt()
    receipt["customer_runner_summary_hash"] = "d" * 64
    receipt["receipt_hash"] = receipt_hash(receipt)
    passed, failures = verify_customer_execution_receipt(
        receipt, target="pilot", expected_release_batch_id="run-123", expected_tenant_id="tenant-a",
        required_checks={"oidc"}, expected_runner_summary_hash="d" * 64, now=NOW,
    )
    assert passed, failures
    passed, failures = verify_customer_execution_receipt(
        receipt, target="pilot", expected_release_batch_id="run-123", expected_tenant_id="tenant-a",
        required_checks={"oidc"}, expected_runner_summary_hash="e" * 64, now=NOW,
    )
    assert not passed
    assert "runner summary" in "".join(failures)


def test_production_receipt_requires_database_and_backup_checks():
    receipt = _receipt(target="production")
    receipt["checks"] = [receipt["checks"][0]]
    receipt["receipt_hash"] = receipt_hash(receipt)
    passed, failures = verify_customer_execution_receipt(
        receipt,
        target="production",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        required_checks={"oidc", "database", "backup_restore"},
        now=NOW,
    )
    assert passed is False
    assert any("缺少检查项" in failure for failure in failures)


def test_production_receipt_declares_exact_execution_scope():
    receipt = _receipt(target="production")
    receipt["deployment_identity"] = {
        "image_digest": "sha256:" + "1" * 64,
        "commit_sha": "commit-20261006",
        "migration_head": "20261001_0118",
    }
    receipt["required_checks"] = ["oidc", "database", "backup_restore"]
    receipt["receipt_hash"] = receipt_hash(receipt)
    passed, failures = verify_customer_execution_receipt(
        receipt,
        target="production",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        required_checks={"oidc", "database", "backup_restore"},
        require_declared_scope=True,
        now=NOW,
    )
    assert passed, failures
    receipt["required_checks"] = ["oidc"]
    receipt["receipt_hash"] = receipt_hash(receipt)
    passed, failures = verify_customer_execution_receipt(
        receipt,
        target="production",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        required_checks={"oidc", "database", "backup_restore"},
        require_declared_scope=True,
        now=NOW,
    )
    assert not passed
    assert any("scope 与发布门禁不一致" in failure for failure in failures)


def test_production_receipt_requires_deployment_identity():
    receipt = _receipt(target="production")
    receipt["required_checks"] = ["oidc", "database", "backup_restore"]
    receipt["receipt_hash"] = receipt_hash(receipt)
    passed, failures = verify_customer_execution_receipt(
        receipt,
        target="production",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        required_checks={"oidc", "database", "backup_restore"},
        require_declared_scope=True,
        now=NOW,
    )
    assert not passed
    assert any("必须声明 deployment_identity" in failure for failure in failures)


def test_pilot_receipt_identity_is_optional_but_validated_when_declared():
    receipt = _receipt()
    receipt["deployment_identity"] = {
        "image_digest": "sha256:" + "2" * 64,
        "commit_sha": "commit-20261006",
        "migration_head": "20261001_0118",
    }
    receipt["receipt_hash"] = receipt_hash(receipt)
    passed, failures = verify_customer_execution_receipt(
        receipt,
        target="pilot",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        required_checks={"oidc"},
        now=NOW,
    )
    assert passed, failures
    receipt["deployment_identity"]["image_digest"] = "sha256:bad"
    receipt["receipt_hash"] = receipt_hash(receipt)
    passed, failures = verify_customer_execution_receipt(
        receipt,
        target="pilot",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        required_checks={"oidc"},
        now=NOW,
    )
    assert not passed
    assert any("image_digest" in failure for failure in failures)


def test_production_receipt_requires_tenant_binding():
    receipt = _receipt(target="production")
    receipt.pop("tenant_id")
    receipt["receipt_hash"] = receipt_hash(receipt)
    passed, failures = verify_customer_execution_receipt(
        receipt,
        target="production",
        expected_release_batch_id="run-123",
        now=NOW,
    )
    assert not passed
    assert any("必须声明 tenant_id" in failure for failure in failures)


def test_execution_receipt_rejects_sensitive_fields_and_invalid_pass_status():
    receipt = _receipt()
    receipt["token_reference"] = "should-never-be-accepted"
    receipt["status"] = "failed"
    receipt["receipt_hash"] = receipt_hash(receipt)
    passed, failures = verify_customer_execution_receipt(
        receipt,
        target="pilot",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        required_checks={"oidc"},
        now=NOW,
    )
    assert passed is False
    assert any("敏感字段" in failure for failure in failures)
    assert any("failed 但没有" in failure for failure in failures)


def test_object_storage_pass_requires_retention_and_access_evidence():
    receipt = _receipt()
    receipt["checks"].append({
        "key": "object_storage",
        "status": "passed",
        "reference": "storage-run-1",
        "evidence_hash": "d" * 64,
        "retention_mode": "compliance",
        "retention_until": "2026-12-31T00:00:00Z",
        "retention_lock_reference": "retention-lock-1",
        "retention_lock_evidence_hash": "e" * 64,
        "download_audit_reference": "download-audit-1",
        "download_audit_evidence_hash": "f" * 64,
        "cross_tenant_denial_reference": "tenant-denial-1",
        "cross_tenant_denial_evidence_hash": "a" * 64,
    })
    receipt["receipt_hash"] = receipt_hash(receipt)
    passed, failures = verify_customer_execution_receipt(
        receipt,
        target="pilot",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        required_checks={"oidc", "object_storage"},
        now=NOW,
    )
    assert passed, failures

    receipt["checks"][-1].pop("cross_tenant_denial_evidence_hash")
    receipt["receipt_hash"] = receipt_hash(receipt)
    passed, failures = verify_customer_execution_receipt(
        receipt,
        target="pilot",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        required_checks={"oidc", "object_storage"},
        now=NOW,
    )
    assert not passed
    assert any("cross_tenant_denial_evidence_hash" in failure for failure in failures)


def _signed_receipt_and_directory(*, status: str = "active"):
    private = Ed25519PrivateKey.generate()
    private_bytes = private.private_bytes_raw()
    private_b64 = base64.b64encode(private_bytes).decode("ascii")
    public_key = base64.b64encode(private.public_key().public_bytes_raw()).decode("ascii")
    entry = {
        "key_id": "customer-runner-key-v1",
        "algorithm": ED25519_SIGNATURE_ALGORITHM,
        "public_key": public_key,
        "public_key_fingerprint": public_key_fingerprint(public_key),
        "status": status,
        "not_before": "2026-01-01T00:00:00Z",
        "not_after": "2026-12-31T00:00:00Z",
    }
    if status == "revoked":
        entry["revocation_reference"] = "change-customer-key-001"
    directory = {
        "schema_version": TRUST_DIRECTORY_SCHEMA_VERSION,
        "directory_id": "customer-runner-keys-2026q4",
        "issuer": "customer-kms",
        "published_at": "2026-10-01T00:00:00Z",
        "keys": [entry],
    }
    directory["directory_hash"] = directory_hash(directory)
    signed = sign_customer_execution_receipt(
        _receipt(),
        signing_private_key=private_b64,
        signing_key_id=entry["key_id"],
    )
    return signed, directory


def test_execution_receipt_accepts_customer_signature_from_trusted_directory():
    receipt, directory = _signed_receipt_and_directory()
    passed, failures = verify_customer_execution_receipt(
        receipt,
        target="pilot",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        required_checks={"oidc"},
        trusted_directory=directory,
        require_trusted_signature=True,
        now=NOW,
    )
    assert passed, failures
    assert receipt["signature"]["key_id"] == "customer-runner-key-v1"
    assert "private" not in str(receipt).lower()


def test_execution_receipt_rejects_signature_tamper_and_revoked_customer_key():
    receipt, directory = _signed_receipt_and_directory()
    tampered = copy.deepcopy(receipt)
    tampered["status"] = "failed"
    tampered["receipt_hash"] = receipt_hash(tampered)
    passed, failures = verify_customer_execution_receipt(
        tampered,
        target="pilot",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        required_checks={"oidc"},
        trusted_directory=directory,
        now=NOW,
    )
    assert not passed
    assert any("签名" in failure for failure in failures)

    revoked_receipt, revoked_directory = _signed_receipt_and_directory(status="revoked")
    passed, failures = verify_customer_execution_receipt(
        revoked_receipt,
        target="pilot",
        expected_release_batch_id="run-123",
        expected_tenant_id="tenant-a",
        required_checks={"oidc"},
        trusted_directory=revoked_directory,
        allow_non_active_lifecycle=True,
        now=NOW,
    )
    assert not passed
    assert any("受信目录" in failure for failure in failures)
