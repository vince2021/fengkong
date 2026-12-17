"""Finite score normalization shared by online scoring and validation samples."""
from math import isfinite


class ScorecardCalculationError(ValueError):
    pass


def calculate_scorecard_scores(definition: dict, details: list[dict]) -> dict:
    total_weight = sum(float(item["weight"]) for item in definition["indicators"])
    if not isfinite(total_weight) or total_weight <= 0:
        raise ScorecardCalculationError("评分卡指标权重合计必须是大于0的有限数值")
    raw = sum(item["score"] * item["weight"] for item in details) / total_weight
    low = sum(min(float(row["score"]) for row in item["bins"]) * float(item["weight"]) for item in definition["indicators"]) / total_weight
    high = sum(max(float(row["score"]) for row in item["bins"]) * float(item["weight"]) for item in definition["indicators"]) / total_weight
    if not all(isfinite(value) for value in (raw, low, high, high - low)):
        raise ScorecardCalculationError("评分卡加权计算超出有限数值范围")
    if high <= low:
        raise ScorecardCalculationError("评分卡理论分数范围无效")
    normalized = (raw - low) / (high - low) * 100
    if not isfinite(normalized):
        raise ScorecardCalculationError("评分卡归一化计算超出有限数值范围")
    normalized = max(0.0, min(100.0, normalized))
    scale = definition["score_scale"]
    if not scale.get("higher_is_better", True):
        normalized = 100 - normalized
    scaled = float(scale["min"]) + normalized / 100 * (float(scale["max"]) - float(scale["min"]))
    if not isfinite(scaled):
        raise ScorecardCalculationError("评分卡刻度计算超出有限数值范围")
    return {"raw": raw, "low": low, "high": high, "normalized": normalized, "scaled": scaled}
