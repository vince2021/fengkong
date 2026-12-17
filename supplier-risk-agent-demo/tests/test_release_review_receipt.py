from datetime import datetime, timezone

import pytest

from scripts.release_review_receipt import build_receipt, json_artifact_hash, verify_receipt


AS_OF = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)


def report():
    return {
        "report_version": "pilot-readiness-v1",
        "generated_at": "2026-10-05T10:00:00Z",
        "pilot_status": "ready",
        "production_status": "blocked",
        "checks": [
            {
                "key": "deployment_identity", "status": "passed",
                "observed": {"image_digest": "sha256:" + "a" * 64, "commit_sha": "commit-1", "migration_head": "20261011_0123"},
            },
            {
                "key": "postgres_schema",
                "status": "passed",
                "pilot_required": True,
                "provenance": {"signature": {"key_id": "ci-kms-v2"}},
            }
        ],
    }


def test_receipt_binds_reviewer_to_exact_report_and_requires_independence():
    receipt = build_receipt(
        report(),
        target="pilot",
        reviewer_id="auditor-17",
        reviewer_role="auditor",
        decision="approved",
        rationale="已复核证据来源、时效、签名和试点必需项。",
        independent=True,
        reviewed_at="2026-10-05T11:00:00Z",
    )
    passed, failures = verify_receipt(receipt, report(), target="pilot", now=AS_OF)
    assert passed is True
    assert failures == []

    changed = dict(report(), pilot_status="blocked")
    passed, failures = verify_receipt(receipt, changed, target="pilot", now=AS_OF)
    assert passed is False
    assert "复核回执未绑定当前 readiness 报告" in failures


def test_receipt_rejects_signer_as_reviewer_and_stale_or_tampered_receipt():
    with pytest.raises(ValueError, match="独立"):
        build_receipt(
            report(), target="pilot", reviewer_id="auditor-17", reviewer_role="auditor",
            decision="approved", rationale="已复核全部发布证据和阻断项。", independent=False,
        )
    receipt = build_receipt(
        report(), target="pilot", reviewer_id="ci-kms-v2", reviewer_role="risk_governance",
        decision="approved", rationale="已复核全部发布证据和阻断项。", independent=True,
        reviewed_at="2026-10-05T11:00:00Z",
    )
    passed, failures = verify_receipt(receipt, report(), target="pilot", now=AS_OF)
    assert passed is False
    assert "复核人不能与证据签发 key id 相同" in failures

    receipt["rationale"] = "篡改"
    passed, failures = verify_receipt(receipt, report(), target="pilot", now=AS_OF)
    assert passed is False
    assert "复核回执哈希不匹配" in failures


def test_rejected_receipt_cannot_pass_required_review():
    receipt = build_receipt(
        report(), target="pilot", reviewer_id="auditor-17", reviewer_role="auditor",
        decision="rejected", rationale="发现证据需要重新生成和独立确认。", independent=True,
    )
    passed, failures = verify_receipt(receipt, report(), target="pilot", now=AS_OF)
    assert passed is False
    assert "复核回执未批准发布" in failures


def test_receipt_can_bind_runtime_observation_hash(tmp_path):
    artifact = tmp_path / "runtime-identity-observation.json"
    artifact.write_text('{"passed":true,"schema_version":"deployment-runtime-observation-evidence-v1"}\n', encoding="utf-8")
    bound_hash = json_artifact_hash(artifact)
    receipt = build_receipt(
        report(), target="pilot", reviewer_id="auditor-17", reviewer_role="auditor",
        decision="approved", rationale="已复核运行时身份观察与本次发布归档哈希。", independent=True,
        reviewed_at="2026-10-05T11:00:00Z", runtime_identity_observation_hash=bound_hash,
    )
    passed, failures = verify_receipt(
        receipt, report(), target="pilot", now=AS_OF,
        runtime_identity_observation_hash=bound_hash,
    )
    assert passed is True
    assert failures == []
    passed, failures = verify_receipt(receipt, report(), target="pilot", now=AS_OF)
    assert passed is True
    assert failures == []
    passed, failures = verify_receipt(
        receipt, report(), target="pilot", now=AS_OF, reject_unbound_runtime_hash=True
    )
    assert passed is False
    assert "bundle 未提供" in "".join(failures)


def test_receipt_inherits_and_binds_readiness_release_batch():
    batch_report = dict(report(), release_batch_id="run-123")
    receipt = build_receipt(
        batch_report,
        target="pilot",
        reviewer_id="auditor-17",
        reviewer_role="auditor",
        decision="approved",
        rationale="已复核同一发布批次内的就绪报告和客户证据。",
        independent=True,
        reviewed_at="2026-10-05T11:00:00Z",
    )
    assert receipt["release_batch_id"] == "run-123"
    passed, failures = verify_receipt(receipt, batch_report, target="pilot", now=AS_OF)
    assert passed is True
    assert failures == []

    receipt["release_batch_id"] = "run-456"
    passed, failures = verify_receipt(receipt, batch_report, target="pilot", now=AS_OF)
    assert passed is False
    assert "release_batch_id" in "".join(failures)


def test_receipt_rejects_batch_when_readiness_does_not_declare_one():
    receipt = build_receipt(
        report(),
        target="pilot",
        reviewer_id="auditor-17",
        reviewer_role="auditor",
        decision="approved",
        rationale="已复核证据来源、时效和发布门禁结果。",
        independent=True,
        reviewed_at="2026-10-05T11:00:00Z",
        release_batch_id="run-123",
    )
    passed, failures = verify_receipt(receipt, report(), target="pilot", now=AS_OF)
    assert passed is False
    assert "readiness 未声明" in "".join(failures)


def test_receipt_can_bind_customer_execution_artifacts_and_rejects_hash_drift():
    receipt = build_receipt(
        report(),
        target="pilot",
        reviewer_id="auditor-17",
        reviewer_role="auditor",
        decision="approved",
        rationale="已复核 readiness 与客户执行回执的精确哈希绑定。",
        independent=True,
        reviewed_at="2026-10-05T11:00:00Z",
        customer_execution_receipt_hash="a" * 64,
        customer_execution_chain_hash="b" * 64,
    )
    passed, failures = verify_receipt(
        receipt,
        report(),
        target="pilot",
        now=AS_OF,
        customer_execution_receipt_hash="a" * 64,
        customer_execution_chain_hash="b" * 64,
    )
    assert passed is True, failures
    passed, failures = verify_receipt(
        receipt,
        report(),
        target="pilot",
        now=AS_OF,
        customer_execution_receipt_hash="c" * 64,
        customer_execution_chain_hash="b" * 64,
    )
    assert passed is False
    assert any("customer_execution_receipt_hash" in failure for failure in failures)


def test_receipt_can_bind_customer_runner_summary_hash():
    receipt = build_receipt(
        report(), target="pilot", reviewer_id="auditor-17", reviewer_role="auditor",
        decision="approved", rationale="已复核客户 runner 摘要与来源执行范围的精确哈希绑定。", independent=True,
        reviewed_at="2026-10-05T11:00:00Z", customer_runner_summary_hash="a" * 64,
    )
    passed, failures = verify_receipt(
        receipt, report(), target="pilot", now=AS_OF, customer_runner_summary_hash="a" * 64,
    )
    assert passed, failures
    passed, failures = verify_receipt(
        receipt, report(), target="pilot", now=AS_OF, customer_runner_summary_hash="b" * 64,
    )
    assert not passed
    assert "customer_runner_summary_hash" in "".join(failures)
    passed, failures = verify_receipt(
        receipt, report(), target="pilot", now=AS_OF, reject_unbound_customer_runner_summary=True,
    )
    assert not passed


def test_receipt_can_bind_customer_execution_scope_hash():
    receipt = build_receipt(
        report(), target="production", reviewer_id="auditor-17", reviewer_role="auditor",
        decision="approved", rationale="已复核生产 execution chain 声明的依赖检查范围。", independent=True,
        reviewed_at="2026-10-05T11:00:00Z", customer_execution_scope_hash="a" * 64,
    )
    passed, failures = verify_receipt(
        receipt, report(), target="production", now=AS_OF, customer_execution_scope_hash="a" * 64,
    )
    assert passed, failures
    passed, failures = verify_receipt(
        receipt, report(), target="production", now=AS_OF, customer_execution_scope_hash="b" * 64,
    )
    assert not passed
    assert "customer_execution_scope_hash" in "".join(failures)


def test_receipt_can_bind_customer_rehearsal_verification():
    receipt = build_receipt(
        report(), target="production", reviewer_id="auditor-17", reviewer_role="auditor",
        decision="approved", rationale="已复核双租户 production rehearsal verification 报告。", independent=True,
        reviewed_at="2026-10-05T11:00:00Z", customer_rehearsal_verification_hash="c" * 64,
    )
    passed, failures = verify_receipt(
        receipt, report(), target="production", now=AS_OF,
        customer_rehearsal_verification_hash="c" * 64,
    )
    assert passed, failures
    passed, failures = verify_receipt(
        receipt, report(), target="production", now=AS_OF,
        customer_rehearsal_verification_hash="d" * 64,
    )
    assert not passed
    assert "customer_rehearsal_verification_hash" in "".join(failures)
    passed, failures = verify_receipt(
        receipt, report(), target="production", now=AS_OF,
        reject_unbound_customer_rehearsal=True,
    )
    assert not passed
    assert "bundle 未提供" in "".join(failures)


def test_receipt_can_bind_customer_acceptance_sla_policy():
    receipt = build_receipt(
        report(), target="production", reviewer_id="auditor-17", reviewer_role="auditor",
        decision="approved", rationale="已复核客户批准的验收 SLA policy 与当前发布目标。", independent=True,
        reviewed_at="2026-10-05T11:00:00Z", customer_acceptance_sla_policy_hash="e" * 64,
    )
    passed, failures = verify_receipt(
        receipt, report(), target="production", now=AS_OF,
        customer_acceptance_sla_policy_hash="e" * 64,
    )
    assert passed, failures
    passed, failures = verify_receipt(
        receipt, report(), target="production", now=AS_OF,
        customer_acceptance_sla_policy_hash="f" * 64,
    )
    assert not passed
    assert "customer_acceptance_sla_policy_hash" in "".join(failures)


def test_receipt_rejects_unbound_customer_artifact_when_bundle_requires_binding():
    receipt = build_receipt(
        report(), target="pilot", reviewer_id="auditor-17", reviewer_role="auditor",
        decision="approved", rationale="已复核发布报告和独立客户证据。", independent=True,
        reviewed_at="2026-10-05T11:00:00Z", customer_execution_receipt_hash="a" * 64,
    )
    passed, failures = verify_receipt(
        receipt,
        report(),
        target="pilot",
        now=AS_OF,
        reject_unbound_customer_execution=True,
    )
    assert passed is False
    assert any("bundle 未提供" in failure for failure in failures)


def test_receipt_can_bind_customer_acceptance_and_reject_unbound_record():
    receipt = build_receipt(
        report(), target="pilot", reviewer_id="auditor-17", reviewer_role="auditor",
        decision="approved", rationale="已复核客户联演验收记录及其发布 artifact 哈希。", independent=True,
        reviewed_at="2026-10-05T11:00:00Z", customer_acceptance_hash="c" * 64,
    )
    passed, failures = verify_receipt(
        receipt, report(), target="pilot", now=AS_OF, customer_acceptance_hash="c" * 64,
    )
    assert passed is True, failures
    passed, failures = verify_receipt(
        receipt, report(), target="pilot", now=AS_OF, customer_acceptance_hash="d" * 64,
    )
    assert passed is False
    assert "customer_acceptance_hash" in "".join(failures)
    passed, failures = verify_receipt(
        receipt, report(), target="pilot", now=AS_OF, reject_unbound_customer_acceptance=True,
    )
    assert passed is False
    assert "bundle 未提供" in "".join(failures)


def test_receipt_can_bind_intake_envelope_hashes_and_rejects_drift():
    evidence_hashes = {"oidc": "a" * 64, "backup_restore": "b" * 64}
    receipt = build_receipt(
        report(), target="pilot", reviewer_id="auditor-17", reviewer_role="auditor",
        decision="approved", rationale="已复核每个客户 intake envelope 的签名与当前发布批次。", independent=True,
        reviewed_at="2026-10-05T11:00:00Z", customer_evidence_hashes=evidence_hashes,
    )
    passed, failures = verify_receipt(
        receipt, report(), target="pilot", now=AS_OF, customer_evidence_hashes=evidence_hashes,
    )
    assert passed is True, failures
    passed, failures = verify_receipt(
        receipt, report(), target="pilot", now=AS_OF,
        customer_evidence_hashes={"oidc": "c" * 64, "backup_restore": "b" * 64},
    )
    assert passed is False
    assert any("customer evidence envelope" in failure for failure in failures)
    passed, failures = verify_receipt(
        receipt, report(), target="pilot", now=AS_OF, reject_unbound_customer_evidence=True,
    )
    assert passed is False
    assert any("bundle 未提供" in failure for failure in failures)


def test_receipt_binds_release_event_log_for_governance_reconciliation(tmp_path):
    event_log = tmp_path / "release-events.json"
    event_log.write_text('{"event_log_version":"release-event-log-v1","events":[]}', encoding="utf-8")
    event_hash = json_artifact_hash(event_log)
    receipt = build_receipt(
        report(), target="pilot", reviewer_id="auditor-17", reviewer_role="auditor",
        decision="approved", rationale="已复核治理提交不确定结果的状态与审计核对事件。", independent=True,
        reviewed_at="2026-10-05T11:00:00Z", release_event_log_hash=event_hash,
    )
    passed, failures = verify_receipt(
        receipt, report(), target="pilot", now=AS_OF, release_event_log_hash=event_hash,
    )
    assert passed, failures
    passed, failures = verify_receipt(
        receipt, report(), target="pilot", now=AS_OF,
        release_event_log_hash="0" * 64,
    )
    assert not passed
    assert "release_event_log_hash" in "".join(failures)
    passed, failures = verify_receipt(
        receipt, report(), target="pilot", now=AS_OF,
        reject_unbound_release_event_log=True,
    )
    assert not passed
    assert "bundle 未提供" in "".join(failures)
