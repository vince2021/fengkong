from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from typing import Any

from rating.explanations import split_explanations
from rating.rules import apply_rule_actions, evaluate_strong_rules, get_field_value
from rating.strategies import apply_strategy_mapping, get_mapping_for_score
from rating.model_threshold_validation import model_threshold_failure
from rating.scorecard_validation import validate_scorecard
from rating.scorecard_input import ScorecardInputError, matching_scorecard_bin
from rating.scorecard_calculation import ScorecardCalculationError, calculate_scorecard_scores


def stable_hash(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def validate_scorecard_binding(binding: Any) -> list[str]:
    if binding is None:
        return []
    if not isinstance(binding, dict):
        return ["评分卡绑定格式无效"]
    required = {"scorecard_asset_id", "code", "version", "config_hash", "config"}
    missing = sorted(required - set(binding))
    if missing:
        return [f"评分卡绑定缺少字段：{','.join(missing)}"]
    config = binding["config"]
    if not isinstance(config, dict):
        return ["评分卡绑定配置必须是JSON对象"]
    if stable_hash(config) != binding["config_hash"]:
        return ["评分卡绑定配置哈希不一致"]
    if binding["code"] != config.get("code"):
        return ["评分卡绑定编码与配置不一致"]
    return validate_scorecard(config)["errors"]


def rate_governed_scorecard(counterparty: dict, config: dict) -> dict:
    invalid = model_threshold_failure(counterparty, config)
    if invalid:
        return invalid
    binding = config.get("scorecard_binding")
    errors = validate_scorecard_binding(binding) if binding is not None else ["评分卡绑定不能为空"]
    if errors:
        return {"ok": False, "error_code": "SCORECARD_CONFIG_INVALID", "error": "；".join(errors), "counterparty_id": counterparty.get("id")}
    definition = binding["config"]
    details, input_errors = [], []
    for item in definition["indicators"]:
        try:
            details.append(evaluate_scorecard_indicator(counterparty, item))
        except ScorecardInputError as exc:
            input_errors.append(exc.issue)
    if input_errors:
        return {"ok": False, "error_code": "RATING_INPUT_INVALID", "input_errors": input_errors,
            "error": "治理评分卡输入无效：" + "；".join(row["field_path"] for row in input_errors[:5]),
            "counterparty_id": counterparty.get("id")}
    try:
        calculated = calculate_scorecard_scores(definition, details)
    except ScorecardCalculationError as exc:
        return {"ok": False, "error_code": "SCORECARD_CALCULATION_INVALID", "error": str(exc), "counterparty_id": counterparty.get("id")}
    raw_score, theoretical_min, theoretical_max = calculated["raw"], calculated["low"], calculated["high"]
    normalized, scaled = calculated["normalized"], calculated["scaled"]
    scale = definition["score_scale"]
    total_score = round(normalized, 1)
    rating = get_mapping_for_score(total_score, config["strategy_mapping"])["rating"]
    strategy = apply_strategy_mapping(counterparty, rating, config)
    strong_rule_hits = evaluate_strong_rules(counterparty, config)
    final_strategy = apply_rule_actions(strategy, strong_rule_hits, counterparty)
    explanations = [_explanation(item) for item in details]
    summary = split_explanations(explanations)
    return {
        "ok": True,
        "counterparty_id": counterparty.get("id"),
        "counterparty_name": counterparty.get("name", ""),
        "counterparty_type": counterparty.get("counterparty_type", ""),
        "model_version": config.get("version"),
        "total_score": total_score,
        "scorecard_score": round(scaled, 2),
        "scorecard_raw_score": round(raw_score, 4),
        "rating": final_strategy["rating"],
        "raw_rating": rating,
        "risk_segment": final_strategy["risk_segment"],
        "access_strategy": final_strategy["access_strategy"],
        "suggested_limit": final_strategy["suggested_limit"],
        "suggested_payment_term_days": final_strategy["payment_term_days"],
        "monitoring_frequency": final_strategy["monitoring_frequency"],
        "dimension_scores": {"governed_scorecard": total_score},
        "indicator_explanations": explanations,
        "strong_rule_hits": strong_rule_hits,
        "review_required": final_strategy["review_required"] or bool(strong_rule_hits),
        "main_deductions": summary["main_deductions"],
        "main_positive_factors": summary["main_positive_factors"],
        "scorecard_execution": {
            "scorecard_asset_id": binding["scorecard_asset_id"],
            "code": binding["code"], "version": binding["version"],
            "config_hash": binding["config_hash"], "binding_hash": stable_hash(binding),
            "score_scale": deepcopy(scale), "raw_range": {"min": theoretical_min, "max": theoretical_max},
            "raw_score": round(raw_score, 4), "normalized_score": total_score,
            "scaled_score": round(scaled, 2), "missing_count": sum(item["missing"] for item in details),
            "details": details,
        },
    }


def evaluate_scorecard_indicator(counterparty: dict, item: dict) -> dict:
    return evaluate_scorecard_value(get_field_value(counterparty, item["field_path"]), item)


def evaluate_scorecard_value(value: Any, item: dict) -> dict:
    index = matching_scorecard_bin(value, item)
    if index is None:
        raise ScorecardInputError(item, "FIELD_REQUIRED" if value is None else "NO_MATCHING_BIN")
    selected = item["bins"][index]
    weight = float(item["weight"])
    return {
        "indicator_code": item["indicator_code"], "indicator_version": item["indicator_version"],
        "indicator_name": item["indicator_name"], "field_path": item["field_path"],
        "actual_value": value, "bin_kind": selected["kind"], "bin_label": selected["label"],
        "score": float(selected["score"]), "woe": selected.get("woe"), "weight": weight,
        "max_score": max(float(row["score"]) for row in item["bins"]),
        "weighted_score": round(float(selected["score"]) * weight, 4), "missing": value is None,
    }


def _explanation(item: dict) -> dict:
    return {
        "dimension": "governed_scorecard", "dimension_label": "治理评分卡", "indicator_group": "评分卡指标", "indicator": item["indicator_name"],
        "value": item["actual_value"], "threshold": item["bin_label"],
        "points": round(max(0, item["max_score"] - item["score"]) * item["weight"] / 100, 2),
        "reason": f"命中分箱：{item['bin_label']}",
        "evidence": f"{item['field_path']} @ {item['indicator_version']}",
        "calculation": f"分箱 {item['bin_label']} × 权重 {item['weight']:g}%",
        "contribution": item["weighted_score"], "data_status": "missing" if item["missing"] else "available",
    }
