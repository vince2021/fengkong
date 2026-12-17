"""Server-owned batch input capture, validation and existing-execution binding."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone

from backend.decision_api import (
    DecisionApiError, DecisionExecutionRepository, _resolve_input,
    _resolve_input_quality_evidence, _resolve_input_quality_policy,
)
from backend.repository import content_hash

SCHEMA = "decision-job-input-snapshot-v1"


def capture_decision_input(request, session, counterparties, principal):
    canonical = request.model_dump(mode="json", exclude_none=False)
    snapshot = {
        "schema_version": SCHEMA, "tenant_id": principal.tenant_id,
        "request_id": request.request_id, "request_hash": content_hash(canonical),
        "captured_at": datetime.now(timezone.utc).isoformat(), "mode": "ready",
        "input": None, "input_source": None, "quality_evidence": None,
        "enforcement_policy": None, "existing_execution": None, "error": None,
    }
    try:
        existing = DecisionExecutionRepository(session).get_by_request_id(principal.tenant_id, request.request_id)
        if existing:
            legacy = deepcopy(canonical)
            if legacy.get("input_evidence") == {"counterparty_import_batch_id": None, "require_quality_evidence": False}:
                legacy.pop("input_evidence")
            if existing.request_hash not in {content_hash(canonical), content_hash(legacy)}:
                raise DecisionApiError("IDEMPOTENCY_CONFLICT", "相同 request_id 的请求内容发生变化，请使用新的 request_id", 409)
            snapshot.update(mode="reused_execution", existing_execution={
                "id": existing.id, "evidence_hash": existing.evidence_hash,
                "input_hash": existing.input_hash, "assets_hash": existing.assets_hash,
            })
        else:
            source, source_mode = _resolve_input(request, counterparties, principal)
            snapshot.update(input=deepcopy(source), input_source=source_mode)
            policy = _resolve_input_quality_policy(request, session, principal)
            snapshot["enforcement_policy"] = deepcopy(policy)
            snapshot["quality_evidence"] = _resolve_input_quality_evidence(
                request, session, principal, source, source_mode, policy,
            )
    except DecisionApiError as exc:
        snapshot.update(mode="blocked", error={
            "code": exc.code, "message": exc.message, "status_code": exc.status_code,
            "details": deepcopy(exc.details),
        })
    return {"snapshot": snapshot, "snapshot_hash": content_hash(snapshot)}


def validate_input_snapshot(envelope, request, tenant_id):
    try:
        snapshot = envelope["snapshot"]
        valid = (snapshot["schema_version"] == SCHEMA and snapshot["tenant_id"] == tenant_id
                 and snapshot["request_id"] == request.request_id
                 and snapshot["request_hash"] == content_hash(request.model_dump(mode="json", exclude_none=False))
                 and envelope["snapshot_hash"] == content_hash(snapshot)
                 and snapshot["mode"] in {"ready", "blocked", "reused_execution"})
        captured = datetime.fromisoformat(snapshot["captured_at"])
        valid = valid and captured.tzinfo is not None
        if snapshot["mode"] == "ready":
            valid = (valid and isinstance(snapshot["input"], dict)
                     and snapshot["input_source"] in {"platform_counterparty", "inline_input"}
                     and isinstance(snapshot["quality_evidence"], dict)
                     and isinstance(snapshot["enforcement_policy"], dict)
                     and snapshot["error"] is None and snapshot["existing_execution"] is None)
        elif snapshot["mode"] == "blocked":
            error = snapshot["error"]
            valid = (valid and isinstance(error["code"], str) and isinstance(error["message"], str)
                     and type(error["status_code"]) is int and 400 <= error["status_code"] <= 599
                     and isinstance(error["details"], dict))
        else:
            binding = snapshot["existing_execution"]
            valid = valid and all(isinstance(binding[key], str) and binding[key] for key in ("id", "evidence_hash", "input_hash", "assets_hash"))
        if valid:
            return deepcopy(snapshot)
    except (KeyError, TypeError, ValueError, AttributeError):
        pass
    raise DecisionApiError("DECISION_JOB_INPUT_SNAPSHOT_INVALID", "批量固定输入与原请求不一致，请保留原任务并核对", 409)


def assert_execution_binding(existing, snapshot, frozen_assets):
    """Never silently adopt a late execution using different data or assets."""
    if snapshot["mode"] == "reused_execution":
        binding = snapshot["existing_execution"]
        valid = (existing is not None and existing.id == binding["id"]
                 and existing.evidence_hash == binding["evidence_hash"]
                 and existing.input_hash == binding["input_hash"] and existing.assets_hash == binding["assets_hash"])
    else:
        valid = (existing is not None and existing.input_hash == content_hash(snapshot["input"])
                 and existing.assets_hash == content_hash(frozen_assets)
                 and existing.trace_json.get("input", {}).get("quality_evidence_hash") == content_hash(snapshot["quality_evidence"]))
    if not valid:
        raise DecisionApiError("DECISION_JOB_EXECUTION_BINDING_CONFLICT", "原请求已有执行证据与本批次固定输入或资产不一致，请核对原结果", 409)


def input_capture_summary(envelope):
    if envelope is None:
        return {"mode": "legacy_unavailable", "snapshot_hash": None}
    snapshot = envelope["snapshot"]
    return {
        "mode": snapshot["mode"], "captured_at": snapshot["captured_at"],
        "snapshot_hash": envelope["snapshot_hash"],
        "input_hash": content_hash(snapshot["input"]) if snapshot["input"] is not None else None,
        "quality_evidence_hash": content_hash(snapshot["quality_evidence"]) if snapshot["quality_evidence"] is not None else None,
    }
