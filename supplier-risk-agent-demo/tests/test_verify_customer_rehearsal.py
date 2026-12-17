from __future__ import annotations

from datetime import datetime, timezone
import json

from scripts.customer_execution_chain import build_execution_chain, json_hash
from scripts.customer_execution_receipt import receipt_hash
from scripts.verify_customer_rehearsal import verify_customer_rehearsal, verify_customer_rehearsal_report


NOW = datetime(2026, 10, 6, 12, 0, tzinfo=timezone.utc)


def _receipt(*, tenant_id: str, execution_id: str) -> dict:
    receipt = {
        "receipt_version": "customer-execution-receipt-v1",
        "target": "production",
        "execution_id": execution_id,
        "release_batch_id": "run-rehearsal",
        "tenant_id": tenant_id,
        "source": "customer-runner",
        "generated_at": "2026-10-06T11:00:00Z",
        "status": "passed",
        "deployment_identity": {
            "image_digest": "sha256:" + "a" * 64,
            "commit_sha": "commit-rehearsal-20261006",
            "migration_head": "20261001_0118",
        },
        "attempt": 1,
        "lifecycle_status": "active",
        "supersedes_execution_id": None,
        "required_checks": ["backup_restore", "database", "oidc", "workspace_smoke"],
        "checks": [
            {"key": key, "status": "passed", "reference": f"{key}-{tenant_id}", "evidence_hash": "a" * 64}
            for key in ("oidc", "database", "backup_restore", "workspace_smoke")
        ],
    }
    receipt["receipt_hash"] = receipt_hash(receipt)
    return receipt


def _chains(tmp_path, *, duplicate_execution_id: bool = False):
    paths = {}
    for index, tenant_id in enumerate(("tenant-a", "tenant-b"), start=1):
        execution_id = "same-execution" if duplicate_execution_id else f"execution-{index}"
        receipt_path = tmp_path / f"{tenant_id}-receipt.json"
        receipt_path.write_text(json.dumps(_receipt(tenant_id=tenant_id, execution_id=execution_id)), encoding="utf-8")
        chain = build_execution_chain(
            target="production",
            receipt_paths=[receipt_path],
            release_batch_id="run-rehearsal",
            tenant_id=tenant_id,
            now=NOW,
        )
        chain_path = tmp_path / f"{tenant_id}-chain.json"
        chain_path.write_text(json.dumps(chain), encoding="utf-8")
        paths[tenant_id] = chain_path
    return paths


def test_rehearsal_verifies_two_tenants_and_shared_scope(tmp_path):
    report = verify_customer_rehearsal(
        _chains(tmp_path),
        release_batch_id="run-rehearsal",
        require_trusted_signature=False,
        now=NOW,
    )
    assert report["status"] == "passed", report["failures"]
    assert report["tenant_count"] == 2
    assert {tuple(item["required_checks"]) for item in report["tenants"]} == {
        ("backup_restore", "database", "oidc", "workspace_smoke"),
    }
    assert len({item["scope_hash"] for item in report["tenants"]}) == 2


def test_rehearsal_rejects_cross_tenant_duplicate_execution_id(tmp_path):
    report = verify_customer_rehearsal(
        _chains(tmp_path, duplicate_execution_id=True),
        release_batch_id="run-rehearsal",
        require_trusted_signature=False,
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("跨租户重复" in failure for failure in report["failures"])


def test_rehearsal_allows_different_retry_counts_with_same_scope(tmp_path):
    paths = _chains(tmp_path)
    first_receipt_path = tmp_path / "tenant-b-receipt.json"
    first_receipt = json.loads(first_receipt_path.read_text(encoding="utf-8"))
    first_receipt["lifecycle_status"] = "superseded"
    first_receipt["receipt_hash"] = receipt_hash(first_receipt)
    first_receipt_path.write_text(json.dumps(first_receipt), encoding="utf-8")
    second_receipt = _receipt(tenant_id="tenant-b", execution_id="execution-b-2")
    second_receipt["attempt"] = 2
    second_receipt["supersedes_execution_id"] = "execution-2"
    second_receipt["generated_at"] = "2026-10-06T11:30:00Z"
    second_receipt["receipt_hash"] = receipt_hash(second_receipt)
    receipt_path = tmp_path / "tenant-b-receipt-2.json"
    receipt_path.write_text(json.dumps(second_receipt), encoding="utf-8")
    chain = build_execution_chain(
        target="production",
        receipt_paths=[tmp_path / "tenant-b-receipt.json", receipt_path],
        release_batch_id="run-rehearsal",
        tenant_id="tenant-b",
        now=NOW,
    )
    paths["tenant-b"].write_text(json.dumps(chain), encoding="utf-8")
    report = verify_customer_rehearsal(
        paths,
        release_batch_id="run-rehearsal",
        require_trusted_signature=False,
        now=NOW,
    )
    assert report["status"] == "passed", report["failures"]


def test_rehearsal_requires_trusted_signature_for_production(tmp_path):
    report = verify_customer_rehearsal(
        _chains(tmp_path),
        release_batch_id="run-rehearsal",
        now=NOW,
    )
    assert report["status"] == "blocked"
    assert any("受信目录" in failure for failure in report["failures"])


def test_rehearsal_report_verifier_binds_batch_tenant_and_directory(tmp_path):
    report = verify_customer_rehearsal(
        _chains(tmp_path),
        release_batch_id="run-rehearsal",
        require_trusted_signature=False,
        now=NOW,
    )
    report["trusted_signature_required"] = True
    report["trusted_directory_id"] = "customer-directory"
    report["trusted_directory_hash"] = "d" * 64
    for tenant in report["tenants"]:
        tenant["signatures_verified"] = True
    report["report_hash"] = json_hash({key: value for key, value in report.items() if key != "report_hash"})
    valid, failures = verify_customer_rehearsal_report(
        report,
        expected_release_batch_id="run-rehearsal",
        expected_tenant_id="tenant-a",
        expected_trust_directory_hash="d" * 64,
        now=NOW,
    )
    assert valid, failures

    report["release_batch_id"] = "run-other"
    valid, failures = verify_customer_rehearsal_report(
        report,
        expected_release_batch_id="run-rehearsal",
        expected_tenant_id="tenant-a",
        expected_trust_directory_hash="d" * 64,
        now=NOW,
    )
    assert not valid
    assert any("report_hash" in failure for failure in failures)
    assert any("release_batch_id" in failure for failure in failures)
