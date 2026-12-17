"""Validate weights without coercing JSON booleans or strings into numbers."""
from __future__ import annotations

from math import isfinite


GENERIC_DIMENSIONS = frozenset({
    "external_risk", "internal_performance", "financial_credit", "relationship_stability",
})
CORPORATE_DIMENSIONS = frozenset({
    "business_financial_anchor", "external_credit", "transaction_behavior",
})


def describe_scoring_method(config: dict, *, without_binding: bool = False) -> dict:
    """Describe the scorer selected by native/pipeline dispatch, not a model name."""
    if config.get("scorecard_binding") and not without_binding:
        return {"code": "governed_scorecard", "label": "绑定评分卡",
                "model_weights_used": False,
                "description": "按绑定评分卡中各指标的分箱得分和相对权重归一化计算，再映射业务刻度；模型层维度权重不参与本次评分。"}
    if config.get("scorecard_type") == "tech_enterprise_basic":
        return {"code": "tech_additive", "label": "科创模块加减分",
                "model_weights_used": False,
                "description": "按科创评分规则汇总基础分、加分和扣分，再应用额度映射；模型层维度权重不参与本次评分。"}
    if config.get("scorecard_type") == "corporate_credit_v2":
        return {"code": "corporate_anchor_weighted", "label": "企业信用锚定加权",
                "model_weights_used": True,
                "description": "经营风险与财务风险先通过矩阵形成锚定分，再与外部信用、交易行为按下列权重加权；后续规则可继续调整评分及授信策略。"}
    return {"code": "generic_weighted", "label": "通用维度加权",
            "model_weights_used": True,
            "description": "外部风险、内部履约、财务信用和关联稳定四个维度分按下列权重汇总；后续规则及风险筛查可能继续调整评级、额度和账期。"}


def validate_weights(weights: object, expected_dimensions=GENERIC_DIMENSIONS) -> tuple[bool, str]:
    if not isinstance(weights, dict) or not weights:
        return False, "模型权重必须是非空对象"
    if expected_dimensions is not None and set(weights) != set(expected_dimensions):
        missing = sorted(set(expected_dimensions) - set(weights))
        extra = sorted(set(weights) - set(expected_dimensions), key=str)
        details = []
        if missing:
            details.append(f"缺少：{','.join(missing)}")
        if extra:
            details.append(f"多余：{','.join(map(str, extra))}")
        return False, f"权重字段必须与当前模型的风险维度完整一致（{'；'.join(details)}）"
    for key, value in weights.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False, f"权重 {key} 必须是数值，不能使用布尔值或数字字符串"
        try:
            finite = isfinite(value)
        except OverflowError:
            finite = False
        if not finite:
            return False, f"权重 {key} 必须是有限数值"
        if not 0 <= value <= 1:
            return False, f"单项权重 {key} 必须介于 0% 与 100% 之间"
    total = sum(weights.values())
    if abs(total - 1.0) > 0.0001:
        return False, f"权重合计必须等于 100%，当前为 {total:.2%}"
    return True, ""


def validate_model_weights(config: dict) -> tuple[bool, str]:
    # These scorers use indicator weights or additive points in their own
    # definitions. The model-level legacy weights do not drive their scores.
    method = describe_scoring_method(config)
    if not method["model_weights_used"]:
        return True, ""
    dimensions = CORPORATE_DIMENSIONS if method["code"] == "corporate_anchor_weighted" else GENERIC_DIMENSIONS
    return validate_weights(config.get("weights"), dimensions)


def model_weight_failure(counterparty: dict, config: dict) -> dict | None:
    valid, error = validate_model_weights(config)
    if not valid:
        return {"ok": False, "error_code": "MODEL_WEIGHTS_INVALID", "error": error,
                "counterparty_id": counterparty.get("id")}
    return None
