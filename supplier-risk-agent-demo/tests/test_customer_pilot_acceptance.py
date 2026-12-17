from __future__ import annotations

from datetime import datetime, timezone
import copy

import pytest

from scripts.customer_pilot_acceptance import build_acceptance, verify_acceptance

IDENTITY = {"image_digest": "sha256:" + "a" * 64, "commit_sha": "commit-1", "migration_head": "20261011_0123"}

def _record(decision: str = "accepted") -> dict:
    return build_acceptance(
        target="production",
        deployment_identity=IDENTITY,
        release_id="release-20261006",
        release_batch_id="run-130",
        tenant_id="tenant-a",
        decision=decision,
        operator_id="customer-runner",
        approver_id="customer-auditor",
        rationale="已复核真实客户依赖、下载对账和失败处置记录。",
        artifact_hashes={"bundle": "a" * 64, "reconciliation": "b" * 64},
        events=[{
            "event_type": "retry",
            "occurred_at": "2026-10-06T10:00:00Z",
            "actor_id": "customer-runner",
            "note": "第一次 OIDC 探针超时后重试。",
        }],
        accepted_at="2026-10-06T11:00:00Z",
    )


def test_acceptance_binds_release_context_and_hashes() -> None:
    record = _record()
    passed, failures = verify_acceptance(
        record,
        target="production",
        release_id="release-20261006",
        release_batch_id="run-130",
        tenant_id="tenant-a",
        expected_artifact_hashes=record["artifact_hashes"],
        now=datetime(2026, 10, 6, 12, tzinfo=timezone.utc),
        require_accepted=True,
    )
    assert passed, failures


def test_acceptance_rejects_context_drift_and_tampering() -> None:
    record = _record()
    record["tenant_id"] = "tenant-b"
    passed, failures = verify_acceptance(
        record,
        target="production",
        release_id="release-20261006",
        release_batch_id="run-130",
        tenant_id="tenant-a",
        now=datetime(2026, 10, 6, 12, tzinfo=timezone.utc),
    )
    assert not passed
    assert "客户联演验收记录哈希不匹配" in failures
    assert "验收记录 tenant_id 与当前发布不一致" in failures


def test_production_gate_requires_accepted_decision() -> None:
    record = _record("conditional")
    passed, failures = verify_acceptance(
        record,
        target="production",
        release_id="release-20261006",
        release_batch_id="run-130",
        tenant_id="tenant-a",
        now=datetime(2026, 10, 6, 12, tzinfo=timezone.utc),
        require_accepted=True,
    )
    assert not passed
    assert "生产验收记录未达到 accepted" in failures


def test_operator_and_approver_must_be_separate() -> None:
    try:
        build_acceptance(
            target="pilot",
            release_id="release-1",
            release_batch_id="run-1",
            tenant_id="tenant-a",
            decision="accepted",
            operator_id="same",
            approver_id="same",
            rationale="这是一条足够长的验收说明。",
            artifact_hashes={"bundle": "a" * 64},
        )
    except ValueError as exc:
        assert "不同责任人" in str(exc)
    else:
        raise AssertionError("expected separation of duties validation")


def test_acceptance_can_declare_failure_codes_and_rejects_invalid_codes() -> None:
    record = build_acceptance(
        target="production",
        deployment_identity=IDENTITY,
        release_id="release-20261006",
        release_batch_id="run-130",
        tenant_id="tenant-a",
        decision="conditional",
        operator_id="customer-runner",
        approver_id="customer-auditor",
        rationale="已记录失败原因并安排下一批次完成补测和复核。",
        artifact_hashes={"bundle": "a" * 64},
        acknowledged_failure_codes=["event_duplicate", "event_duplicate"],
    )
    assert record["acknowledged_failure_codes"] == ["event_duplicate"]
    passed, failures = verify_acceptance(record, target="production", now=datetime.now(timezone.utc))
    assert passed, failures

    with pytest.raises(ValueError, match="failure code"):
        build_acceptance(
            target="pilot",
            release_id="release-1",
            release_batch_id="run-1",
            tenant_id="tenant-a",
            decision="conditional",
            operator_id="runner",
            approver_id="auditor",
            rationale="已记录并安排后续整改。",
            artifact_hashes={"bundle": "a" * 64},
            acknowledged_failure_codes=["Event Duplicate"],
        )


def test_acceptance_can_bind_execution_scope_and_reject_drift() -> None:
    scope_hash = "c" * 64
    record = build_acceptance(
        target="production",
        deployment_identity=IDENTITY,
        release_id="release-20261006",
        release_batch_id="run-130",
        tenant_id="tenant-a",
        decision="accepted",
        operator_id="customer-runner",
        approver_id="customer-auditor",
        rationale="已按当前 execution chain 范围完成生产依赖复核。",
        artifact_hashes={"bundle": "a" * 64},
        customer_execution_scope_hash=scope_hash,
    )
    passed, failures = verify_acceptance(
        record,
        target="production",
        expected_customer_execution_scope_hash=scope_hash,
        now=datetime.now(timezone.utc),
    )
    assert passed, failures
    passed, failures = verify_acceptance(
        record,
        target="production",
        expected_customer_execution_scope_hash="d" * 64,
        now=datetime.now(timezone.utc),
    )
    assert not passed
    assert "customer execution scope" in "".join(failures)


def test_production_acceptance_must_bind_rehearsal_artifact_when_required() -> None:
    record = _record()
    passed, failures = verify_acceptance(
        record,
        target="production",
        expected_artifact_hashes={"customer-rehearsal-verification": "f" * 64},
        now=datetime(2026, 10, 6, 12, tzinfo=timezone.utc),
    )
    assert not passed
    assert any("customer-rehearsal-verification" in failure for failure in failures)


def test_acceptance_binds_customer_sla_policy_and_rejects_drift() -> None:
    policy_hash = "e" * 64
    record = build_acceptance(
        target="production",
        deployment_identity=IDENTITY,
        release_id="release-20261006",
        release_batch_id="run-130",
        tenant_id="tenant-a",
        decision="accepted",
        operator_id="customer-runner",
        approver_id="customer-auditor",
        rationale="已按客户批准的验收 SLA policy 完成联演复核。",
        artifact_hashes={"bundle": "a" * 64},
        customer_acceptance_sla_policy_hash=policy_hash,
    )
    passed, failures = verify_acceptance(
        record,
        target="production",
        expected_customer_acceptance_sla_policy_hash=policy_hash,
        now=datetime.now(timezone.utc),
    )
    assert passed, failures
    passed, failures = verify_acceptance(
        record,
        target="production",
        expected_customer_acceptance_sla_policy_hash="f" * 64,
        now=datetime.now(timezone.utc),
    )
    assert not passed
    assert "SLA policy" in "".join(failures)


def test_acceptance_requires_ordered_non_future_events_and_valid_actor() -> None:
    record = _record()
    record["events"] = [
        {"event_type": "retry", "occurred_at": "2026-10-06T10:30:00Z", "actor_id": "runner", "note": "later"},
        {"event_type": "passed", "occurred_at": "2026-10-06T10:00:00Z", "actor_id": "auditor", "note": "earlier"},
    ]
    from scripts.customer_pilot_acceptance import json_hash
    record["acceptance_hash"] = json_hash({key: value for key, value in record.items() if key != "acceptance_hash"})
    passed, failures = verify_acceptance(
        record, target="production", release_id="release-20261006", release_batch_id="run-130",
        tenant_id="tenant-a", now=datetime(2026, 10, 6, 12, tzinfo=timezone.utc), require_accepted=True,
    )
    assert not passed
    assert "验收记录事件 occurred_at 必须按时间顺序排列" in failures

    future = copy.deepcopy(_record())
    future["events"][0]["occurred_at"] = "2026-10-06T12:01:00Z"
    future["acceptance_hash"] = json_hash({key: value for key, value in future.items() if key != "acceptance_hash"})
    passed, failures = verify_acceptance(
        future, target="production", release_id="release-20261006", release_batch_id="run-130",
        tenant_id="tenant-a", now=datetime(2026, 10, 6, 12, tzinfo=timezone.utc), require_accepted=True,
    )
    assert not passed
    assert "验收记录事件不得晚于 accepted_at" in failures

    invalid_actor = copy.deepcopy(_record())
    invalid_actor["events"][0]["actor_id"] = "bad actor"
    invalid_actor["acceptance_hash"] = json_hash({key: value for key, value in invalid_actor.items() if key != "acceptance_hash"})
    passed, failures = verify_acceptance(
        invalid_actor, target="production", release_id="release-20261006", release_batch_id="run-130",
        tenant_id="tenant-a", now=datetime(2026, 10, 6, 12, tzinfo=timezone.utc), require_accepted=True,
    )
    assert not passed
    assert "验收记录事件 actor_id 无效" in failures


def test_acceptance_can_reject_artifacts_not_present_in_current_reconciliation() -> None:
    record = _record()
    record["artifact_hashes"]["unreviewed-export"] = "c" * 64
    from scripts.customer_pilot_acceptance import json_hash
    record["acceptance_hash"] = json_hash({key: value for key, value in record.items() if key != "acceptance_hash"})
    passed, failures = verify_acceptance(
        record, target="production", release_id="release-20261006", release_batch_id="run-130",
        tenant_id="tenant-a", expected_artifact_hashes={"bundle": "a" * 64, "reconciliation": "b" * 64},
        now=datetime(2026, 10, 6, 12, tzinfo=timezone.utc), require_accepted=True,
        reject_unexpected_artifacts=True,
    )
    assert not passed
    assert "未对账 artifact" in "".join(failures)
