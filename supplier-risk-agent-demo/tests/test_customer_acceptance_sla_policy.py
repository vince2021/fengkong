from __future__ import annotations

from datetime import datetime, timezone

from scripts.customer_acceptance_sla_policy import seal_policy, verify_policy


AS_OF = datetime(2026, 10, 6, 12, tzinfo=timezone.utc)


def _policy(**updates):
    payload = {
        "policy_version": "customer-acceptance-sla-policy-v1",
        "policy_ref": "sla-policy-2026-01",
        "status": "approved",
        "target": "production",
        "tenant_id": "tenant-a",
        "submission_hours": 24,
        "remediation_hours": 48,
        "effective_from": "2026-10-06T10:00:00Z",
        "expires_at": "2027-10-06T10:00:00Z",
        "approved_by": "customer-governance",
        "approved_at": "2026-10-06T09:00:00Z",
        "approval_reference": "change-2026-001",
    }
    payload.update(updates)
    return seal_policy(payload)


def test_approved_policy_binds_target_tenant_hours_and_window():
    policy = _policy()
    valid, failures = verify_policy(
        policy,
        target="production",
        tenant_id="tenant-a",
        now=AS_OF,
    )
    assert valid, failures
    assert len(policy["policy_hash"]) == 64


def test_policy_rejects_tampering_context_drift_and_unapproved_status():
    policy = _policy()
    policy["submission_hours"] = 72
    valid, failures = verify_policy(policy, target="pilot", tenant_id="tenant-b", now=AS_OF)
    assert not valid
    assert "policy_hash 不匹配" in "".join(failures)
    assert "target" in "".join(failures)
    assert "tenant_id" in "".join(failures)

    draft = _policy(status="draft", approved_by=None, approved_at=None)
    valid, failures = verify_policy(draft, target="production", tenant_id="tenant-a", now=AS_OF)
    assert not valid
    assert "未获批准" in "".join(failures)


def test_policy_rejects_invalid_or_expired_governance_window():
    invalid = _policy(submission_hours=0, remediation_hours=True, expires_at="2026-10-06T11:00:00Z")
    valid, failures = verify_policy(invalid, target="production", tenant_id="tenant-a", now=AS_OF)
    assert not valid
    assert "submission_hours" in "".join(failures)
    assert "remediation_hours" in "".join(failures)
    assert "已过期" in "".join(failures)
