"""Batch diagnostics reuse the single-decision read-only input preflight."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from backend.counterparty_repository import CounterpartyRepository
from backend.decision_api import DecisionApiError, preflight_decision_input
from backend.repository import DemoRepository, content_hash
from backend.schemas import DecisionJobCreate
from backend.security import Principal


def preflight_batch(request: DecisionJobCreate, session: Session, demo: DemoRepository,
                    counterparties: CounterpartyRepository, principal: Principal) -> dict:
    items = []
    for index, item in enumerate(request.requests):
        try:
            report = preflight_decision_input(item, session, demo, counterparties, principal)
            diagnostics = (report["readiness"]["status"] != "ready"
                           or report["rule_readiness"]["status"] == "attention_required"
                           or report["screening_readiness"]["degraded_count"] > 0
                           or (report["quality_gate"]["evidence"] or {}).get("status") != "verified")
            status = "blocked" if not report["ready_for_execution_inputs"] else "ready_with_diagnostics" if diagnostics else "ready"
            items.append({"index": index, "request_id": item.request_id, "counterparty_id": item.counterparty_id,
                          "status": status, "report": report, "error": None})
        except DecisionApiError as exc:
            items.append({"index": index, "request_id": item.request_id, "counterparty_id": item.counterparty_id,
                          "status": "error", "report": None,
                          "error": {"code": exc.code, "message": exc.message, "details": exc.details}})
    ready = sum(item["status"] in {"ready", "ready_with_diagnostics"} for item in items)
    payload = {
        "schema_version": "decision-batch-input-readiness-v1", "read_only": True,
        "tenant_id": principal.tenant_id, "job_key": request.job_key,
        "request_hash": content_hash(request.model_dump(mode="json", exclude_none=False)),
        "checked_at": datetime.now(timezone.utc).isoformat(), "total_count": len(items),
        "ready_count": ready, "blocked_count": sum(item["status"] == "blocked" for item in items),
        "error_count": sum(item["status"] == "error" for item in items),
        "diagnostic_count": sum(item["status"] == "ready_with_diagnostics" for item in items),
        "ready_for_execution_inputs": ready == len(items), "items": items,
        "limitations": [
            "只读诊断，不创建批次、决策、灰度路由、审批、用量或回调",
            "不保留或冻结当前资产与客商画像，实际入队与执行会重新检查",
            "不预留job_key/request_id，不检查幂等占用、实时配额或回调投递能力",
            "可计算不等同于准入或授信通过，规则与筛查诊断不新增业务拒绝政策",
        ],
    }
    return {**payload, "readiness_hash": content_hash(payload)}
