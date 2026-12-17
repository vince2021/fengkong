"""Read-only recovery drafts and verified links to failed batch items."""
from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db_models import DecisionJobRecord
from backend.repository import content_hash


class DecisionRecoveryError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 409):
        self.code, self.message, self.status_code = code, message, status_code
        super().__init__(message)


class RecoveryOrigin(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    job_id: str = Field(min_length=1, max_length=64)
    item_index: int = Field(ge=0, le=99)
    request_id: str = Field(min_length=4, max_length=128)
    job_evidence_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


def _failed_item(session: Session, tenant_id: str, job_id: str, index: int):
    record = session.scalar(select(DecisionJobRecord).where(
        DecisionJobRecord.id == job_id, DecisionJobRecord.tenant_id == tenant_id,
    ))
    if record is None:
        raise DecisionRecoveryError("DECISION_JOB_NOT_FOUND", "批量决策任务不存在", 404)
    if record.status not in {"failed", "completed_with_errors"}:
        raise DecisionRecoveryError("DECISION_RECOVERY_NOT_ALLOWED", "只有已完成的失败项可以生成修正请求")
    if content_hash(record.request_json) != record.request_hash or content_hash({
        "results": record.results_json or [], "failures": record.failures_json or [],
    }) != record.result_hash:
        raise DecisionRecoveryError("DECISION_RECOVERY_INTEGRITY_FAILED", "原批次请求或结果证据不一致")
    requests = record.request_json.get("requests", [])
    failure = next((item for item in record.failures_json or [] if item.get("index") == index), None)
    if failure is None or index < 0 or index >= len(requests):
        raise DecisionRecoveryError("DECISION_RECOVERY_ITEM_NOT_FOUND", "批次失败项不存在", 404)
    source = requests[index]
    if failure.get("request_id") != source.get("request_id") or not record.evidence_hash:
        raise DecisionRecoveryError("DECISION_RECOVERY_INTEGRITY_FAILED", "失败项与原始请求无法对应")
    return record, failure, source


def recovery_draft(session: Session, tenant_id: str, job_id: str, index: int) -> dict:
    record, failure, source = _failed_item(session, tenant_id, job_id, index)
    draft = deepcopy(source)
    draft["request_id"] = f"RECOVERY-{uuid4()}"
    draft["assets"].update(model_version=None, pipeline_version=None, rule_set_versions={}, rule_versions={})
    draft.setdefault("metadata", {})["recovery_origin"] = {
        "job_id": record.id, "item_index": index, "request_id": source["request_id"],
        "job_evidence_hash": record.evidence_hash,
    }
    return {
        "schema_version": "decision-recovery-draft-v1", "read_only": True,
        "source_job_key": record.job_key, "original_request_id": source["request_id"],
        "failure": deepcopy(failure), "asset_policy": "resolve_current_catalog",
        "quality_policy": "recheck_current_policy", "draft": draft,
    }


def resolve_recovery_origin(session: Session, tenant_id: str, request: dict) -> dict | None:
    origin = request.get("metadata", {}).get("recovery_origin")
    if origin is None:
        return None
    try:
        parsed = RecoveryOrigin.model_validate(origin)
    except ValidationError as exc:
        raise DecisionRecoveryError("DECISION_RECOVERY_ORIGIN_INVALID", "修正来源格式无效", 422) from exc
    record, _, source = _failed_item(session, tenant_id, parsed.job_id, parsed.item_index)
    if parsed.request_id != source["request_id"] or parsed.job_evidence_hash != record.evidence_hash or request["request_id"] == source["request_id"]:
        raise DecisionRecoveryError("DECISION_RECOVERY_ORIGIN_INVALID", "修正来源不匹配，且必须使用新request_id", 422)
    return {
        "schema_version": "decision-recovery-origin-v1", "verified": True,
        **parsed.model_dump(), "source_request_hash": content_hash(source),
        "input_source_changed": content_hash({key: request.get(key) for key in ("input", "counterparty_id")}) != content_hash({key: source.get(key) for key in ("input", "counterparty_id")}),
        "asset_selection_changed": content_hash(request.get("assets")) != content_hash(source.get("assets")),
    }
