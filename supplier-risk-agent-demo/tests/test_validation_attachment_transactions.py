"""Evidence mutations and body responses require a committed matching audit."""
from unittest.mock import patch

import pytest
from sqlalchemy import event, select, update
from sqlalchemy.exc import IntegrityError, OperationalError

from backend.db_models import AuditEventRecord, SupervisedValidationAttachmentRecord
from backend.supervised_validation_attachment_repository import ValidationAttachmentError
from tests.test_model_evidence_audit_scope import evidence  # noqa: F401
from tests.test_evidence_storage import TENANT


def _operation(repository, item, operation):
    if operation == "download":
        return repository.download(TENANT, item["id"], "reader")
    if operation == "revoke":
        return repository.revoke(TENANT, item["id"], "合成事务测试", "revoker")
    return repository.update_scan(TENANT, item["id"], item["row_version"], "rejected",
                                  "synthetic", "仅合成回写", "scanner", "合成扫描器")


def _snapshot(session):
    return tuple(session.execute(select(model.__table__).order_by(model.id)).all()
                 for model in (SupervisedValidationAttachmentRecord, AuditEventRecord))


@pytest.mark.parametrize("operation", ["download", "revoke", "scan"])
@pytest.mark.parametrize("phase", ["audit", "commit"])
@pytest.mark.parametrize("error_type,status", [(IntegrityError, 409), (OperationalError, 503)])
def test_database_failure_rolls_back_both_metadata_and_audit(evidence, operation, phase, error_type, status):
    session, repository, item, _ = evidence
    before = _snapshot(session)
    error = error_type("synthetic", {}, RuntimeError("private-statement-and-endpoint"))
    original = repository.audit.append
    def fail_after_flush(*args, **kwargs):
        original(*args, **kwargs)
        raise error
    with patch.object(repository.audit if phase == "audit" else session, "append" if phase == "audit" else "commit",
                      side_effect=fail_after_flush if phase == "audit" else error):
        with pytest.raises(ValidationAttachmentError) as failure:
            _operation(repository, item, operation)
    assert failure.value.status_code == status and "private-statement" not in str(failure.value)
    assert _snapshot(session) == before
    assert session.is_active


@pytest.mark.parametrize("operation", ["download", "revoke", "scan"])
def test_response_is_built_before_commit_without_later_refresh_or_query(evidence, operation):
    session, repository, item, _ = evidence
    committed = []
    def after_commit(_): committed.append(True)
    def reject_postcommit_query(execution):
        assert not committed, "A committed operation attempted a response refresh"
    event.listen(session, "after_commit", after_commit)
    event.listen(session, "do_orm_execute", reject_postcommit_query)
    try:
        with patch.object(session, "refresh", side_effect=AssertionError("No postcommit refresh allowed")):
            response = _operation(repository, item, operation)
    finally:
        event.remove(session, "after_commit", after_commit)
        event.remove(session, "do_orm_execute", reject_postcommit_query)
    assert committed == [True]
    metadata = response[0] if operation == "download" else response
    assert metadata["row_version"] == item["row_version"] + int(operation != "download")
    assert metadata["object_version_id"] == item["object_version_id"]


@pytest.mark.parametrize("field,value", [("object_version_id", "other-version"), ("sha256", "0" * 64)])
def test_file_binding_drift_without_version_increment_still_blocks_read(evidence, field, value):
    session, repository, item, _ = evidence
    original = repository.storage.get
    def changed(key):
        content = original(key)
        with session.get_bind().begin() as connection:
            connection.execute(update(SupervisedValidationAttachmentRecord).where(
                SupervisedValidationAttachmentRecord.id == item["id"]).values(**{field: value}))
        return content
    before = session.execute(select(AuditEventRecord.__table__).order_by(AuditEventRecord.id)).all()
    with patch.object(repository.storage, "get", side_effect=changed):
        with pytest.raises(ValidationAttachmentError, match="绑定已变化") as failure:
            repository.download(TENANT, item["id"], "reader")
    assert failure.value.status_code == 409
    assert session.execute(select(AuditEventRecord.__table__).order_by(AuditEventRecord.id)).all() == before
    record = repository.get(TENANT, item["id"])
    assert record.row_version == item["row_version"] and getattr(record, field) == value
