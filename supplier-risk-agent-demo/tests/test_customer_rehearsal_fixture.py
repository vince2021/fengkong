from __future__ import annotations

import pytest

from scripts.customer_rehearsal_fixture import build_rehearsal_fixture


def test_fixture_requires_two_tenants_and_is_explicitly_non_evidence() -> None:
    fixture = build_rehearsal_fixture(
        tenant_ids=["tenant-b", "tenant-a"],
        release_batch_id="run-rehearsal",
        generated_at="2026-10-06T12:00:00Z",
    )
    assert fixture["fixture_only"] is True
    assert fixture["prohibited_for_release"] is True
    assert [item["tenant_id"] for item in fixture["tenants"]] == ["tenant-a", "tenant-b"]
    for item in fixture["tenants"]:
        chain = item["execution_chain_template"]
        assert chain["status"] == "blocked"
        assert chain["attempt_count"] == 0
        assert chain["required_checks"] == ["backup_restore", "database", "oidc", "workspace_smoke"]
        assert chain["failures"] == ["fixture_only_no_customer_receipt"]


def test_fixture_rejects_duplicate_or_missing_tenants() -> None:
    with pytest.raises(ValueError, match="恰好包含两个"):
        build_rehearsal_fixture(tenant_ids=["tenant-a"], release_batch_id="run-1")
    with pytest.raises(ValueError, match="恰好包含两个"):
        build_rehearsal_fixture(tenant_ids=["tenant-a", "tenant-a"], release_batch_id="run-1")
