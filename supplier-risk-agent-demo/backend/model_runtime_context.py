"""Project the same resolved graph used by a lab calculation for its controls."""
from __future__ import annotations

from copy import deepcopy

from rating.enterprise_indicator_pool import build_model_indicator_details, get_enterprise_risk_indicator
from rating.model_impact import get_editable_indicators
from rating.model_weight_validation import describe_scoring_method


def build_model_runtime_context(tenant_id: str, assets: dict) -> dict:
    model = assets["model"]
    config = model["config"]
    indicators = []
    if assets.get("pipeline"):
        for item in assets.get("indicators", []):
            definition = item["definition"]
            scoring = deepcopy(definition["scoring_json"])
            seed = get_enterprise_risk_indicator(item["code"])
            observation_supported = bool(seed and definition.get("layer") == "atomic"
                and item["source_scope"] != "tenant_override"
                and definition.get("field_path") == seed["field_path"]
                and definition.get("data_type") == seed["data_type"] and scoring == seed["scoring"])
            contract = next((entry.get("input_contract", {}) for entry in scoring.get("input_contracts", [])
                             if entry.get("field_path") == definition.get("field_path")), {})
            indicators.append({
                "id": item["code"], "name": definition["name"], "version": item["version"],
                "source_scope": item["source_scope"], "config_hash": item["config_hash"],
                "category": definition["category"], "layer": definition["layer"],
                "field_path": definition.get("field_path") or "", "data_type": definition["data_type"],
                "scoring": scoring, "model_weight": item["effective_weight"], "enabled": True,
                "input_unit": contract.get("unit"), "observation_supported": observation_supported,
                "observation_note": "与既有指标证据入口口径一致" if observation_supported else
                    "当前版本未由既有指标证据入口承载，请使用统一供数工作区或版本化数据接入，勿套用旧表单。",
            })
    else:
        # Legacy execution still explicitly uses the legacy pool. Label that
        # source rather than inventing governed indicator versions.
        indicators = [{**item, "layer": "atomic", "version": None, "source_scope": "legacy_pool",
                       "observation_supported": True, "observation_note": "使用既有指标证据入口"}
                      for item in build_model_indicator_details(config) if item["enabled"]]
    rules = {item["code"]: item for item in assets.get("rules", [])}
    rule_sets = {item["code"]: item for item in assets.get("rule_sets", [])}
    stages = []
    for index, stage in enumerate((assets.get("pipeline") or {}).get("definition", {}).get("stages_json", [])):
        code = stage.get("rule_set_code")
        if not code:
            continue
        rule_set = rule_sets[code]
        definition = rule_set["definition"]
        stages.append({"stage_index": index, "stage_type": stage["stage_type"],
            "rule_set_code": code, "rule_set_version": rule_set["version"],
            "evaluation_strategy": definition.get("evaluation_strategy", "most_restrictive"),
            "rules": [{"code": item["code"], "version": item["version"], "source_scope": item["source_scope"],
                       "config_hash": item["config_hash"], "name": item["definition"]["name"],
                       "enabled": item["definition"].get("enabled", True),
                       "condition_relation": item["definition"].get("condition_relation", "all"),
                       "conditions": deepcopy(item["definition"].get("conditions_json", [])),
                       "actions": deepcopy(item["definition"].get("actions_json", []))}
                      for rule_code in definition.get("rule_codes", []) if (item := rules.get(rule_code))],
        })
    return {"schema_version": "model-lab-runtime-context-v1", "read_only": True, "tenant_id": tenant_id,
        "asset_resolution_hash": assets["resolution_hash"],
        "model": {"key": model["key"], "name": config["name"], "version": model["version"],
                  "source_scope": model["source_scope"], "config_hash": model["config_hash"],
                  "weights": deepcopy(config.get("weights", {})), "thresholds": deepcopy(config.get("thresholds", {})),
                  "scoring_method": describe_scoring_method(config),
                  "change_reason": config.get("change_reason", "当前租户解析配置")},
        "editable_indicators": get_editable_indicators(config, screening_indicators=indicators),
        "screening_indicators": indicators, "rule_stages": stages,
        "execution_mode": "resolved_pipeline" if assets.get("pipeline") else "legacy_scorecard",
    }
