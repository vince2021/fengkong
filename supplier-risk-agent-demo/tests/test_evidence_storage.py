"""SDK-backed version and transaction boundaries for model evidence."""
import io
from unittest.mock import patch
from uuid import uuid4

import boto3
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, OperationalError

import backend.database as database
from backend.db_models import AuditEventRecord, ModelChangeRecord, ModelValidationReportIssuanceRecord, SupervisedValidationAttachmentRecord
from backend.model_validation_issuance_repository import ModelValidationIssuanceRepository
from backend.repository import ModelGovernanceRepository, content_hash
from backend.storage import S3ObjectStorage
from backend.supervised_validation_attachment_repository import SupervisedValidationAttachmentRepository, ValidationAttachmentError
from tests.database_support import IsolatedTestDatabase


TENANT = "tenant-demo-hengxin"
CONTENT = b"%PDF-1.7\nversion-bound-model-evidence"


def approved_evidence(session, change, item):
    evidence = {"tenant_id": TENANT, "evaluation_id": "synthetic-evaluation", "report_hash": "a" * 64,
        "report_template_version": "supervised-model-validation-v2", "evidence_level": "supervised",
        "independent_validation": {"status": "approved", "risk_level": "medium", "attachments": [{"attachment_id": item["id"], "sha256": item["sha256"]}]}}
    change.supervised_validation_evidence_json = evidence
    change.supervised_validation_binding_hash = content_hash(evidence)
    session.commit()


@pytest.fixture
def context():
    isolated = IsolatedTestDatabase()
    isolated.start()
    storage = S3ObjectStorage.__new__(S3ObjectStorage)
    storage.bucket = "synthetic-evidence"
    storage.client = boto3.client("s3", endpoint_url="https://storage.invalid", region_name="us-east-1",
                                 aws_access_key_id="synthetic", aws_secret_access_key="synthetic")
    try:
        with database.SessionLocal() as session:
            change = ModelChangeRecord(id=str(uuid4()), template_key="general", base_version="v1", candidate_version="v2",
                status="draft", config_json={}, validation_json={}, impact_json={}, comparison_evidence_json={},
                change_reason="版本测试", created_by="maker", created_by_name="合成制作者", entity_type="model")
            session.add(change)
            session.commit()
            yield session, storage, change
    finally:
        storage.client.close()
        isolated.stop()


def upload(stub, session, storage, change):
    stub.add_response("put_object", {"VersionId": "original-version"},
        {"Bucket": storage.bucket, "Key": ANY, "Body": CONTENT, "ContentType": "application/pdf"})
    repo = SupervisedValidationAttachmentRepository(session, storage)
    item = repo.upload(TENANT, change.id, "验证材料.pdf", "application/pdf", CONTENT, "maker", "合成制作者")
    assert item["object_version_id"] == "original-version"
    record = session.get(SupervisedValidationAttachmentRecord, item["id"])
    return repo, item, record


def body(stub, storage, record):
    stub.add_response("get_object", {"VersionId": "original-version", "Body": StreamingBody(io.BytesIO(CONTENT), len(CONTENT))},
        {"Bucket": storage.bucket, "Key": record.storage_key, "VersionId": "original-version"})


def test_scan_download_issuance_and_release_gate_share_frozen_attachment_version(context):
    session, storage, change = context
    with Stubber(storage.client) as stub:
        repo, item, record = upload(stub, session, storage, change)
        body(stub, storage, record)
        item = repo.update_scan(TENANT, item["id"], item["row_version"], "passed", "synthetic-scanner", "合成检查", "scanner", "扫描器")
        body(stub, storage, record)
        assert repo.download(TENANT, item["id"], "reader")[1] == CONTENT
        approved_evidence(session, change, item)
        body(stub, storage, record)
        issued = ModelValidationIssuanceRepository(session, storage).issue(TENANT, change.id, "validator", "独立验证人")
        assert issued["package"]["attachments"][0]["object_version_id"] == "original-version"
        assert issued["signature_valid"] and issued["package_hash_valid"]
        assert ModelGovernanceRepository(session)._assert_supervised_validation_evidence(change)
        events = session.scalars(select(AuditEventRecord).where(AuditEventRecord.aggregate_type == "model_validation_attachment")).all()
        assert len(events) == 3 and all(event.payload["object_version_id"] == "original-version" for event in events)
        original_hash = issued["package_hash"]
        record.object_version_id = "changed-version"
        session.commit()
        with pytest.raises(ValueError, match="附件版本"):
            ModelGovernanceRepository(session)._assert_supervised_validation_evidence(change)
        assert session.get(ModelValidationReportIssuanceRecord, issued["id"]).package_hash == original_hash
        stub.assert_no_pending_responses()


def test_missing_pinned_version_blocks_download_scan_and_issuance_without_success_audit(context):
    session, storage, change = context
    with Stubber(storage.client) as stub:
        repo, item, record = upload(stub, session, storage, change)
        record.scan_status = "passed"  # Isolated fixture: no claim of a real scan.
        session.commit()
        approved_evidence(session, change, item)
        previous_version = record.row_version
        before = session.scalar(select(func.count()).select_from(AuditEventRecord))
        for operation in (lambda: repo.download(TENANT, item["id"], "reader"),
                          lambda: repo.update_scan(TENANT, item["id"], previous_version, "passed", "synthetic-scanner", "重新检查", "scanner", "扫描器"),
                          lambda: ModelValidationIssuanceRepository(session, storage).issue(TENANT, change.id, "validator", "验证人")):
            stub.add_client_error("get_object", service_error_code="NoSuchVersion", http_status_code=404,
                expected_params={"Bucket": storage.bucket, "Key": record.storage_key, "VersionId": "original-version"})
            with pytest.raises((ValidationAttachmentError, ValueError), match="不存在"):
                operation()
        assert session.scalar(select(func.count()).select_from(AuditEventRecord)) == before
        assert session.scalar(select(func.count()).select_from(ModelValidationReportIssuanceRecord)) == 0
        session.refresh(record)
        assert record.row_version == previous_version and record.object_version_id == "original-version"
        stub.assert_no_pending_responses()


@pytest.mark.parametrize("failure", ["flush", "commit", "refresh"])
def test_failed_metadata_cleans_exact_version_but_postcommit_refresh_preserves_it(context, failure):
    session, storage, change = context
    with Stubber(storage.client) as stub:
        stub.add_response("put_object", {"VersionId": "created-version"},
            {"Bucket": storage.bucket, "Key": ANY, "Body": CONTENT, "ContentType": "application/pdf"})
        if failure != "refresh":
            stub.add_response("delete_object", {}, {"Bucket": storage.bucket, "Key": ANY, "VersionId": "created-version"})
        error = IntegrityError("synthetic", {}, Exception("synthetic")) if failure == "flush" else OperationalError("synthetic", {}, Exception("synthetic"))
        with patch.object(session, failure, side_effect=error):
            with pytest.raises((ValidationAttachmentError, OperationalError)):
                SupervisedValidationAttachmentRepository(session, storage).upload(TENANT, change.id, "test.pdf", "application/pdf", CONTENT, "maker", "制作者")
        rows = session.scalars(select(SupervisedValidationAttachmentRecord)).all()
        assert len(rows) == int(failure == "refresh")
        if rows:
            assert rows[0].object_version_id == "created-version"
        stub.assert_no_pending_responses()
