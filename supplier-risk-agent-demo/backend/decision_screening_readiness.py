"""Screening diagnostics reuse the frozen indicator evaluator, without rule actions."""
from __future__ import annotations

from backend.repository import content_hash
from backend.tenant_runtime_assets import TenantRuntimeAssetResolver
from rating.indicator_evaluator import evaluate_indicator_pool_v2
from rating.screening_input_contract import screening_input_paths, validated_screening_contracts
from backend.decision_input_contract import INPUT_CONTRACT_VERSION, _NOTES


def screening_input_fields(assets: dict) -> list[dict]:
    """Describe fixed direct fields without evaluating any counterparty or expression."""
    input_fields = []
    for asset in assets.get("indicators", []):
        definition = asset["definition"]
        contracts = {item["field_path"]: item for item in validated_screening_contracts(definition)}
        for path in screening_input_paths(definition):
            binding = contracts.get(path)
            declared = binding["input_contract"] if binding else None
            field_contract = None
            if declared:
                field_contract = {
                    "contract_version": INPUT_CONTRACT_VERSION, "label": f"{definition['name']} · {path}",
                    **declared, "input_type": "number" if binding["data_type"] == "numeric" else "boolean",
                    "recognized_values": ["true", "false"] if binding["data_type"] == "boolean" else [],
                    "definition_status": "documented",
                    "note": _NOTES[declared["value_scale"]] + " 来源声明须独立核验，不自动换算或建立数据接入。",
                }
            input_fields.append({"field_path": path, "indicator_code": asset["code"],
                "indicator_version": asset["version"], "expected_type": field_contract["input_type"] if field_contract else "unknown",
                "required": False, "field_contract": field_contract,
                "configuration_asset": {"asset_type": "indicator", "asset_code": asset["code"],
                    "version": asset["version"], "config_hash": asset.get("config_hash"), "source_scope": asset.get("source_scope")}})
    return input_fields


def screening_input_evidence(counterparty: dict, assets: dict, screening: dict | None) -> dict:
    """Project evaluator evidence without exposing the underlying field values."""
    applicable = any(
        stage.get("stage_type") == "risk_screening"
        for stage in ((assets.get("pipeline") or {}).get("definition") or {}).get("stages_json", [])
    )
    definitions = {item["code"]: item for item in assets.get("indicators", [])}
    rows = []
    input_fields = screening_input_fields(assets)
    for detail in (screening or {}).get("details", []):
        asset = definitions[detail["indicator_id"]]
        rows.append({
            "indicator_code": detail["indicator_id"], "name": detail["name"],
            "version": asset["version"], "field_path": detail["field_path"],
            "dependencies": asset["definition"].get("dependencies") or [],
            "effective_weight": asset["effective_weight"],
            "evaluation_status": detail["evaluation_status"], "error_code": detail["error_code"],
            "missing_inputs": detail["missing_inputs"],
            "missing_score": asset["definition"]["scoring_json"].get("missing_score", 2),
        })
    degraded = [row for row in rows if row["evaluation_status"] != "evaluated"]
    complete = applicable and bool(rows) and len(rows) == len(definitions)
    payload = {
        "schema_version": "decision-screening-input-evidence-v1",
        "scope": "frozen_screening_indicators", "enforcement": "diagnostic_only",
        "input_hash": content_hash(counterparty), "asset_resolution_hash": assets["resolution_hash"],
        "screening_snapshot_hash": assets.get("screening_snapshot_hash"),
        "status": "not_applicable" if not applicable else "evidence_incomplete" if not complete else "degraded" if degraded else "evaluated",
        "total_count": len(rows), "evaluated_count": len(rows) - len(degraded), "degraded_count": len(degraded),
        "missing_input_names": sorted({name for row in degraded for name in row["missing_inputs"]}),
        "indicators": rows,
        "input_fields": input_fields,
        "limitations": [
            "使用同一冻结指标求值器；预检仅计算筛查诊断，不执行模型评分、规则动作或生成决策",
            "缺失、表达式和分箱异常沿用指标missing_score，不自动增加拒绝或复核政策",
            "已求值仅代表当前引擎能够计算，不代表字段来源真实、风险不存在或授信已批准",
            "表达式保留短路语义，missing_inputs仅列实际访问失败字段或不可用依赖，不代表全部缺失字段",
        ],
    }
    return {**payload, "readiness_hash": content_hash(payload)}


def compare_screening_inputs(before: dict, after: dict) -> dict:
    if before["asset_resolution_hash"] != after["asset_resolution_hash"]:
        raise ValueError("筛查比较必须使用同一资产图")
    fields = ("status", "total_count", "evaluated_count", "degraded_count", "readiness_hash")
    return {"scope": "frozen_screening_indicators", "read_only": True, "enforcement": "diagnostic_only",
        "before": {key: before[key] for key in fields}, "after": {key: after[key] for key in fields},
        "evaluated_delta": after["evaluated_count"] - before["evaluated_count"],
        "limitations": ["仅比较同一固定筛查指标的求值诊断，不计入评分覆盖率；未执行规则动作或生成决策。"]}


def assess_screening_inputs(counterparty: dict, assets: dict) -> dict:
    runtime = TenantRuntimeAssetResolver.pipeline_context(counterparty, assets)
    screening = None
    if runtime.get("indicator_definitions") is not None:
        screening = evaluate_indicator_pool_v2(
            counterparty, runtime["config"], indicator_definitions=runtime["indicator_definitions"],
            frozen_selection=runtime["indicator_selection"],
        )
    return screening_input_evidence(counterparty, assets, screening)
