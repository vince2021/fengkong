"""One threshold contract for drafts, governance and validation execution."""
from __future__ import annotations

from rating.scorecard_input import finite_number


DEFAULT_VALIDATION_THRESHOLDS = {
    "require_validation_snapshot": True, "require_oot_snapshot": True,
    "require_probability_evidence": False, "require_sensitive_attribute_evidence": False,
    "min_auc": 0.6, "min_ks": 0.2, "max_brier": 0.25, "max_score_psi": 0.25,
    "min_segment_coverage": 0.8, "max_event_rate_gap": 0.2, "max_average_score_gap": 15.0,
    "max_auc_gap": 0.15, "max_ks_gap": 0.15,
    "max_false_positive_rate_gap": 0.15, "max_false_negative_rate_gap": 0.15,
}
VALIDATION_THRESHOLD_LIMITS = {
    key: (0, 10 if key == "max_score_psi" else 100 if key == "max_average_score_gap" else 1)
    for key, value in DEFAULT_VALIDATION_THRESHOLDS.items() if type(value) is not bool
}


def normalized_validation_thresholds(value: object) -> dict:
    if not isinstance(value, dict):
        raise ValueError("验证门槛必须是 JSON 对象，不能使用 null 或列表")
    if any(key not in DEFAULT_VALIDATION_THRESHOLDS for key in value):
        raise ValueError("验证门槛含未知字段，请核对字段名称")
    result = {**DEFAULT_VALIDATION_THRESHOLDS, **value}
    for key, item in result.items():
        if key not in VALIDATION_THRESHOLD_LIMITS:
            if type(item) is not bool:
                raise ValueError(f"验证门槛 {key} 必须是 JSON 布尔值")
        else:
            lower, upper = VALIDATION_THRESHOLD_LIMITS[key]
            if not finite_number(item) or not lower <= item <= upper:
                raise ValueError(f"验证门槛 {key} 必须是 {lower} 至 {upper} 的有限 JSON 数值，不能使用布尔值或数字字符串")
            result[key] = float(item)
    return result
