"""Refresh governance evidence under transaction-scoped row locks.

Commands lock the model change first, then attachments in ID order. Object I/O
must finish before these short authorization/commit sections begin.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db_models import ModelChangeRecord, SupervisedValidationAttachmentRecord


def lock_model_change(session: Session, change_id: str) -> ModelChangeRecord | None:
    with session.no_autoflush:
        return session.scalar(select(ModelChangeRecord).where(
            ModelChangeRecord.id == change_id,
        ).with_for_update().execution_options(populate_existing=True))


def lock_validation_attachments(session: Session, tenant_id: str, change_id: str, attachment_ids) -> dict[str, SupervisedValidationAttachmentRecord]:
    records = {}
    with session.no_autoflush:
        for attachment_id in sorted(set(attachment_ids)):
            record = session.scalar(select(SupervisedValidationAttachmentRecord).where(
                SupervisedValidationAttachmentRecord.tenant_id == tenant_id,
                SupervisedValidationAttachmentRecord.model_change_id == change_id,
                SupervisedValidationAttachmentRecord.id == attachment_id,
            ).with_for_update().execution_options(populate_existing=True))
            if record is None:
                raise ValueError("验证附件不存在或不属于当前租户和变更单")
            records[attachment_id] = record
    return records
