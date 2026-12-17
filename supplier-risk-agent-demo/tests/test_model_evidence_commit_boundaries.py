"""Governance signatures keep their original bytes and acknowledge commits once."""
from copy import deepcopy
from unittest.mock import patch

import pytest
from sqlalchemy import event, select, update

from backend.db_models import AuditEventRecord, ModelChangeRecord, ModelValidationReportIssuanceRecord, SupervisedValidationAttachmentRecord
from backend.model_validation_issuance_repository import ModelValidationIssuanceRepository
from backend.repository import ConcurrentUpdateError, ModelGovernanceRepository, content_hash
from tests.test_model_evidence_audit_scope import evidence  # noqa: F401
from tests.test_evidence_storage import TENANT


@pytest.mark.parametrize("action", ["issue", "revoke", "reissue"])
def test_issuance_response_never_queries_after_commit(evidence, action):
    session, attachments, item, issued = evidence
    repo = ModelValidationIssuanceRepository(session, attachments.storage)
    if action in {"issue", "reissue"}:
        source = repo.revoke(TENANT, issued["id"], issued["row_version"], "合成换发准备", "revoker", "撤销人")
    committed = []
    def record_commit(_): committed.append(True)
    def reject_query(execution): assert not committed, "Committed issuance queried its response"
    event.listen(session, "after_commit", record_commit)
    event.listen(session, "do_orm_execute", reject_query)
    try:
        with patch.object(session, "refresh", side_effect=AssertionError("No response refresh")):
            if action == "issue":
                result = repo.issue(TENANT, item["model_change_id"], "third", "新签发人")
            elif action == "revoke":
                result = repo.revoke(TENANT, issued["id"], issued["row_version"], "合成撤销", "revoker", "撤销人")
            else:
                result = repo.reissue(TENANT, issued["id"], source["row_version"], "合成换发", "third", "换发人")
    finally:
        event.remove(session, "after_commit", record_commit)
        event.remove(session, "do_orm_execute", reject_query)
    assert committed == [True] and result["registry_valid"]
    assert result["status"] == ("revoked" if action == "revoke" else "active")


def test_old_issuance_can_be_revoked_after_draft_clears_evidence(evidence):
    session, attachments, item, issued = evidence
    change = session.get(ModelChangeRecord, item["model_change_id"])
    change.supervised_validation_evidence_json = {}
    change.supervised_validation_binding_hash = None
    session.commit()
    result = ModelValidationIssuanceRepository(session, attachments.storage).revoke(
        TENANT, issued["id"], issued["row_version"], "原签发不再适用于修改后的草稿", "revoker", "撤销人")
    assert result["status"] == "revoked" and result["package"] == issued["package"]
    assert result["signature"] == issued["signature"] and result["package_hash"] == issued["package_hash"]


@pytest.mark.parametrize("field,value", [("object_version_id", "changed-version"), ("storage_key", "other/key"),
    ("sha256", "0" * 64), ("size_bytes", 999), ("original_name", "changed.pdf"), ("content_type", "text/plain")])
def test_signing_rechecks_binding_even_without_row_version_change(evidence, field, value):
    session, attachments, item, issued = evidence
    repo = ModelValidationIssuanceRepository(session, attachments.storage)
    revoked = repo.revoke(TENANT, issued["id"], issued["row_version"], "合成重签准备", "revoker", "撤销人")
    before = session.execute(select(AuditEventRecord.__table__).order_by(AuditEventRecord.id)).all()
    original = attachments.storage.get
    def drift(key):
        body = original(key)
        with session.get_bind().begin() as connection:
            connection.execute(update(SupervisedValidationAttachmentRecord).where(
                SupervisedValidationAttachmentRecord.id == item["id"]).values(**{field: value}))
        return body
    with patch.object(attachments.storage, "get", side_effect=drift):
        with pytest.raises(ConcurrentUpdateError, match="附件状态或文件绑定"):
            repo.reissue(TENANT, issued["id"], revoked["row_version"], "合成换发", "third", "换发人")
    session.rollback()
    assert session.execute(select(AuditEventRecord.__table__).order_by(AuditEventRecord.id)).all() == before
    frozen = session.get(ModelValidationReportIssuanceRecord, issued["id"])
    assert frozen.package_json == issued["package"] and frozen.package_hash == issued["package_hash"]


def test_direct_independent_review_rejects_other_tenant_before_mutation(evidence):
    session, _, item, _ = evidence
    change = session.get(ModelChangeRecord, item["model_change_id"])
    current = deepcopy(change.supervised_validation_evidence_json)
    current["independent_validation"]["status"] = "pending"
    change.supervised_validation_evidence_json = current
    change.supervised_validation_binding_hash = content_hash(current)
    session.commit()
    before = session.execute(select(AuditEventRecord.__table__).order_by(AuditEventRecord.id)).all()
    with pytest.raises(LookupError, match="当前租户"):
        ModelGovernanceRepository(session).review_supervised_validation(change.id, {
            "expected_row_version": change.row_version,
        }, "validator", "合成复核人", "tenant-demo-alt")
    session.rollback()
    assert change.supervised_validation_evidence_json == current
    assert session.execute(select(AuditEventRecord.__table__).order_by(AuditEventRecord.id)).all() == before


@pytest.mark.parametrize("kind", ["comparison", "scorecard", "calibration"])
def test_response_validation_never_serializes_database_errors_as_evidence(evidence, kind):
    from sqlalchemy.exc import OperationalError
    from backend.repository import RuleCenterReplayComparisonRepository
    session, _, item, _ = evidence
    change = session.get(ModelChangeRecord, item["model_change_id"])
    error = OperationalError("private-query", {}, RuntimeError("private-endpoint"))
    if kind == "comparison":
        change.comparison_evidence_json = {"comparison_run_id": "synthetic", "tenant_id": TENANT}
        owner, method = RuleCenterReplayComparisonRepository, "_verified_comparison"
    elif kind == "scorecard":
        change.config_json = {"scorecard_binding": {"synthetic": True}}
        owner, method = ModelGovernanceRepository, "_assert_scorecard_validation_evidence"
    else:
        change.calibration_evidence_json = {"synthetic": True}
        owner, method = ModelGovernanceRepository, "_assert_calibration_evidence"
    with patch.object(owner, method, side_effect=error):
        with pytest.raises(OperationalError):
            ModelGovernanceRepository(session)._change_to_dict(change)
    session.rollback()


@pytest.mark.parametrize("action", ["issue", "revoke", "reissue"])
@pytest.mark.parametrize("failure", [ValueError, RuntimeError])
def test_failed_issuance_response_discards_flushed_state_in_reusable_session(evidence, action, failure):
    session, attachments, item, issued = evidence
    repo = ModelValidationIssuanceRepository(session, attachments.storage)
    if action in {"issue", "reissue"}:
        source = repo.revoke(TENANT, issued["id"], issued["row_version"], "合成重签准备", "revoker", "撤销人")
    models = (ModelChangeRecord, ModelValidationReportIssuanceRecord, SupervisedValidationAttachmentRecord, AuditEventRecord)
    def snapshot():
        return tuple(session.execute(select(model.__table__).order_by(model.id)).all() for model in models)
    before = snapshot()
    original_audit, original_view = repo.audit.append, repo._view
    ready = []
    def audited(*args, **kwargs):
        result = original_audit(*args, **kwargs)
        ready.append(True)
        return result
    def fail_response(*args, **kwargs):
        if ready: raise failure("synthetic-response-failure")
        return original_view(*args, **kwargs)
    with patch.object(repo.audit, "append", side_effect=audited), patch.object(repo, "_view", side_effect=fail_response):
        with pytest.raises(failure, match="synthetic-response-failure"):
            if action == "issue":
                repo.issue(TENANT, item["model_change_id"], "third", "新签发人")
            elif action == "revoke":
                repo.revoke(TENANT, issued["id"], issued["row_version"], "合成撤销验证", "revoker", "撤销人")
            else:
                repo.reissue(TENANT, issued["id"], source["row_version"], "合成换发验证", "third", "换发人")
    assert ready == [True] and session.is_active and snapshot() == before
    # A caller reusing this session must not accidentally commit the failed
    # command's already-flushed issuance or audit in a later transaction.
    session.commit()
    assert snapshot() == before
