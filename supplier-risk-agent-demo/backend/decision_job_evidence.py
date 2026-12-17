"""Read-only verification of a successful batch item's stored decision evidence."""
from __future__ import annotations

from datetime import timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db_models import DecisionExecutionRecord, DecisionJobRecord
from backend.decision_api import DecisionApiError, serialize_execution
from backend.repository import content_hash
from backend.schemas import DecisionExecuteRequest


def successful_item_evidence(session: Session, tenant_id: str, job_id: str, index: int) -> dict:
    job = session.scalar(select(DecisionJobRecord).where(
        DecisionJobRecord.id == job_id, DecisionJobRecord.tenant_id == tenant_id,
    ))
    if job is None:
        raise DecisionApiError("DECISION_JOB_NOT_FOUND", "批量决策任务不存在", 404)
    if job.status not in {"completed", "completed_with_errors"}:
        raise DecisionApiError("DECISION_JOB_EVIDENCE_NOT_READY", "批量任务尚无可核验的成功项证据", 409)
    try:
        return _verify(session, tenant_id, job, index)
    except DecisionApiError:
        raise
    except (ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
        raise DecisionApiError("DECISION_JOB_EVIDENCE_INTEGRITY_FAILED", "批次或单笔证据结构异常，不能核验", 409) from exc


def _verify(session: Session, tenant_id: str, job: DecisionJobRecord, index: int) -> dict:
    def require(condition: bool):
        if not condition:
            raise DecisionApiError("DECISION_JOB_EVIDENCE_INTEGRITY_FAILED", "批次与单笔存储证据不一致，不能核验", 409)

    require(content_hash(job.request_json) == job.request_hash)
    require(content_hash(job.asset_snapshot_json) == job.assets_hash)
    require(content_hash({"results": job.results_json or [], "failures": job.failures_json or []}) == job.result_hash)
    require(job.completed_at is not None)
    completed = job.completed_at
    if completed.tzinfo is None:
        completed = completed.replace(tzinfo=timezone.utc)
    else:
        completed = completed.astimezone(timezone.utc)
    require(content_hash({"job_id": job.id, "request_hash": job.request_hash, "assets_hash": job.assets_hash,
                          "result_hash": job.result_hash, "completed_at": completed.isoformat()}) == job.evidence_hash)
    requests = job.request_json["requests"]
    results, failures = job.results_json or [], job.failures_json or []
    require(all(type(item["index"]) is int for item in [*results, *failures]))
    require(job.total_count == len(requests) and job.succeeded_count == len(results) and job.failed_count == len(failures))
    require(sorted(item["index"] for item in [*results, *failures]) == list(range(len(requests))))
    rows = [item for item in results if item["index"] == index]
    if not rows or index < 0 or index >= len(requests):
        raise DecisionApiError("DECISION_JOB_SUCCESS_ITEM_NOT_FOUND", "批次成功项不存在", 404)
    require(len(rows) == 1)
    item, source = rows[0], requests[index]
    require(type(item["idempotent"]) is bool)
    require(item["request_id"] == source["request_id"])
    execution = session.scalar(select(DecisionExecutionRecord).where(
        DecisionExecutionRecord.tenant_id == tenant_id,
        DecisionExecutionRecord.request_id == item["request_id"],
    ))
    if execution is None:
        raise DecisionApiError("DECISION_JOB_EXECUTION_EVIDENCE_MISSING", "成功项对应的单笔执行证据缺失", 409)
    for value, expected in ((execution.request_json, execution.request_hash),
                            (execution.normalized_input_json, execution.input_hash),
                            (execution.asset_snapshot_json, execution.assets_hash),
                            (execution.result_json, execution.result_hash), (execution.trace_json, execution.trace_hash)):
        require(content_hash(value) == expected)
    # Normalize defaults for older stored request contracts without rewriting them.
    require(DecisionExecuteRequest.model_validate(source).model_dump(mode="json") ==
            DecisionExecuteRequest.model_validate(execution.request_json).model_dump(mode="json"))
    trace = execution.trace_json
    require(trace["trace_id"] == execution.trace_id and trace["request"]["tenant_id"] == tenant_id
            and trace["request"]["client_id"] == execution.client_id
            and trace["request"]["request_id"] == execution.request_id
            and trace["input"]["input_hash"] == execution.input_hash
            and trace["input"]["counterparty_id"] == execution.counterparty_id
            and trace["output"]["result_hash"] == execution.result_hash)
    hashes = {"request_hash": execution.request_hash, "input_hash": execution.input_hash,
              "assets_hash": execution.assets_hash, "result_hash": execution.result_hash, "trace_hash": execution.trace_hash}
    quality = trace["input"].get("quality_evidence")
    if quality is not None:
        require(content_hash(quality) == trace["input"].get("quality_evidence_hash"))
        hashes["input_quality_hash"] = trace["input"]["quality_evidence_hash"]
    require(content_hash(hashes) == execution.evidence_hash)
    require(item["evidence_hash"] == execution.evidence_hash and item["trace_id"] == execution.trace_id
            and item["counterparty_id"] == execution.counterparty_id)
    require(all(item.get(key) == execution.result_json.get(key) for key in ("rating", "total_score", "final_admission")))
    response = serialize_execution(execution, idempotent=item["idempotent"])
    require(trace["assets"] == response["assets"])
    # A batch may reuse a previously completed request. Its original assets remain
    # authoritative even when the queue captured newer catalog versions.
    if not item["idempotent"]:
        frozen = [row["assets"] for row in job.asset_snapshot_json["items"] if row["request_id"] == item["request_id"]]
        require(len(frozen) == 1 and content_hash(frozen[0]) == execution.assets_hash)
    captured = [row.get("input_snapshot") for row in job.asset_snapshot_json["items"] if row["request_id"] == item["request_id"]]
    if job.asset_snapshot_json.get("input_capture_version"):
        from backend.decision_input_snapshot import validate_input_snapshot, assert_execution_binding, input_capture_summary
        require(len(captured) == 1)
        try:
            snapshot = validate_input_snapshot(captured[0], DecisionExecuteRequest.model_validate(source), tenant_id)
            require(snapshot["mode"] != "blocked")
            frozen_assets = next(row["assets"] for row in job.asset_snapshot_json["items"] if row["request_id"] == item["request_id"])
            assert_execution_binding(execution, snapshot, frozen_assets)
            if not item["idempotent"]:
                require(trace["input"].get("batch_input_capture") == input_capture_summary(captured[0]))
        except DecisionApiError:
            require(False)
    binding = {
        "schema_version": "decision-job-item-evidence-v1", "read_only": True,
        "scope": "stored_content_and_batch_linkage", "verified": True,
        "job_id": job.id, "job_key": job.job_key, "item_index": index,
        "request_id": execution.request_id, "job_evidence_hash": job.evidence_hash,
        "execution_evidence_hash": execution.evidence_hash,
        "execution_origin": "reused_idempotent_execution" if item["idempotent"] else "executed_from_batch_snapshot",
        "limitations": [
            "仅核验当前存储内容与批次关联，不等同于外部签章或客户来源真实性验收",
            "读取冻结证据，不重新执行模型、不修改任务或创建审批",
            "幂等命中保留首次执行资产，不能称为按本批次新快照重算",
        ],
    }
    return {"binding": {**binding, "binding_hash": content_hash(binding)}, "execution": response}
