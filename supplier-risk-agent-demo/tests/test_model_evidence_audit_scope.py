"""New tenant evidence events never fall through the platform model_ prefix."""
from uuid import uuid4

import pytest
from sqlalchemy import select

import backend.database as database
from backend.db_models import AuditEventRecord, ModelChangeRecord
from backend.model_validation_issuance_repository import ModelValidationIssuanceRepository
from backend.repository import AuditRepository, AuditTenantResolutionError, audit_event_hash
from backend.storage import LocalObjectStorage
from backend.supervised_validation_attachment_repository import SupervisedValidationAttachmentRepository
from tests.database_support import IsolatedTestDatabase
from tests.test_evidence_storage import TENANT, approved_evidence


@pytest.fixture
def evidence(tmp_path):
    isolated = IsolatedTestDatabase()
    isolated.start()
    try:
        with database.SessionLocal() as session:
            storage = LocalObjectStorage(tmp_path / "objects")
            change = ModelChangeRecord(id=str(uuid4()), template_key="general", base_version="v1", candidate_version="v2",
                status="draft", config_json={}, validation_json={}, impact_json={}, comparison_evidence_json={},
                change_reason="合成审计归属检查", created_by="maker", created_by_name="合成制作者", entity_type="model")
            session.add(change)
            session.commit()
            attachments = SupervisedValidationAttachmentRepository(session, storage)
            item = attachments.upload(TENANT, change.id, "附件.pdf", "application/pdf", b"%PDF-synthetic-audit", "maker", "合成制作者")
            item = attachments.update_scan(TENANT, item["id"], item["row_version"], "passed", "synthetic", "仅合成回写", "scanner", "合成扫描器")
            approved_evidence(session, change, item)
            issued = ModelValidationIssuanceRepository(session, storage).issue(TENANT, change.id, "validator", "合成验证人")
            yield session, attachments, item, issued
    finally:
        isolated.stop()


def test_upload_scan_issue_download_and_revoke_events_belong_to_evidence_tenant(evidence):
    session, repository, item, issued = evidence
    repository.download(TENANT, item["id"], "reader")
    repository.revoke(TENANT, item["id"], "合成撤销", "revoker")
    rows = session.scalars(select(AuditEventRecord)).all()
    assert len(rows) == 5
    assert {row.tenant_id for row in rows} == {TENANT}
    assert {row.scope_type for row in rows} == {"tenant"}
    assert len(AuditRepository(session).list(TENANT, item["id"])) == 4
    assert len(AuditRepository(session).list(TENANT, issued["id"])) == 1
    assert AuditRepository(session).list("tenant-platform-internal") == []


@pytest.mark.parametrize("kind", ["model_validation_attachment", "model_validation_report_issuance"])
def test_evidence_audit_uses_stored_owner_and_rejects_conflicting_payload(evidence, kind):
    session, _, item, issued = evidence
    identity = item["id"] if kind == "model_validation_attachment" else issued["id"]
    audit = AuditRepository(session)
    with pytest.raises(AuditTenantResolutionError):
        audit.append(kind, identity, "synthetic_conflicting_owner", "reader", {"tenant_id": "tenant-demo-alt"})
    with pytest.raises(AuditTenantResolutionError):
        audit.append(kind, "missing-evidence", "synthetic_unknown_owner", "reader", {})
    event = audit.append(kind, identity, "synthetic_stored_owner", "reader", {})
    session.commit()
    assert event["tenant_id"] == TENANT and event["scope_type"] == "tenant"


@pytest.mark.parametrize("kind", ["model_validation_attachment", "model_validation_report_issuance"])
def test_historical_platform_chain_is_preserved_and_new_event_extends_only_tenant_chain(evidence, kind):
    session, _, item, issued = evidence
    identity = item["id"] if kind == "model_validation_attachment" else issued["id"]
    event_id = str(uuid4())
    old = dict(tenant_id="tenant-platform-internal", scope_type="platform", aggregate_type=kind,
               aggregate_id=identity, event_type="synthetic_historical_event", actor="historical", payload={"tenant_id": TENANT}, previous_hash="")
    old_hash = audit_event_hash(event_id=event_id, **old)
    session.add(AuditEventRecord(id=event_id, **old, event_hash=old_hash))
    session.commit()
    audit = AuditRepository(session)
    previous = audit.list(TENANT, identity)[-1]["event_hash"]
    historical = audit.list("tenant-platform-internal", identity)
    event = audit.append(kind, identity, "synthetic_new_event", "reader", {"tenant_id": TENANT})
    session.commit()
    assert event["tenant_id"] == TENANT and event["previous_hash"] == previous
    assert audit.list("tenant-platform-internal", identity) == historical
    assert session.get(AuditEventRecord, event_id).event_hash == old_hash
