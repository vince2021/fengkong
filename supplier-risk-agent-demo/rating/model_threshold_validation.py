"""Model threshold types and known semantics; no customer calibration claims."""
from __future__ import annotations

from math import isfinite

from rating.model_weight_validation import describe_scoring_method


# Labels and units describe existing fields. They do not introduce upper
# bounds, integer-only counts, or replace institution-specific calibration.
THRESHOLD_FIELDS = {
    "major_litigation_amount": ("重大诉讼金额", "元", "absolute", "诉讼暴露的评分或规则比较阈值"),
    "dishonesty_count": ("失信记录数", "条", "absolute", "失信被执行记录的比较阈值"),
    "operating_abnormal_count": ("经营异常数", "条", "absolute", "经营异常记录的评分比较阈值"),
    "delivery_delay_count": ("履约延期次数", "次", "absolute", "延期次数达到阈值时的评分或规则比较"),
    "invoice_match_rate": ("发票匹配率", "比例（0.9 表示 90%）", "ratio", "发票匹配率低于阈值时扣分"),
    "overdue_rate": ("逾期率", "比例（0.1 表示 10%）", "ratio", "逾期率超过阈值时的评分或规则比较"),
    "contract_dispute_count": ("合同争议次数", "次", "absolute", "争议次数达到阈值时的评分或规则比较"),
    "enforcement_count": ("被执行记录数", "条", "absolute", "原生强规则中的被执行记录比较"),
    "revenue_decline_pct": ("营业收入变动", "百分数（-30 表示 -30%）", "percentage", "原生强规则中的收入同比变动比较"),
    "profit_decline_pct": ("利润变动", "百分数（-30 表示 -30%）", "percentage", "原生强规则中的利润同比变动比较"),
    "debt_to_assets_high_pct": ("资产负债率高位", "百分数（80 表示 80%）", "percentage", "原生强规则中的资产负债率比较"),
    "transaction_complete": ("交易样本完整标记", "标记值", "absolute", "保留的交易资料完整标记比较参数"),
    "overdue_rate_high": ("高逾期率", "比例（0.15 表示 15%）", "ratio", "原生强规则中的逾期率比较"),
    "limit_utilization_high": ("高额度使用率", "比例（0.9 表示 90%）", "ratio", "原生强规则中的额度使用率比较"),
    "invoice_match_rate_low": ("低发票匹配率", "比例（0.85 表示 85%）", "ratio", "原生强规则中的发票匹配率比较"),
    "delivery_fulfillment_rate_low": ("低交付达成率", "比例（0.9 表示 90%）", "ratio", "原生强规则中的交付达成率比较"),
    "admin_penalty_high": ("行政处罚高位", "次", "absolute", "原生强规则中的行政处罚次数比较"),
    "short_cooperation_years": ("短合作年限", "年", "absolute", "原生强规则中的合作年限比较"),
    "large_requested_limit": ("大额申请额度", "元", "absolute", "原生强规则中的申请额度比较"),
    "equity_freeze_count": ("股权冻结数", "条", "absolute", "原生强规则中的股权冻结次数比较"),
}
GENERIC_THRESHOLDS = frozenset({
    "major_litigation_amount", "dishonesty_count", "operating_abnormal_count",
    "delivery_delay_count", "invoice_match_rate", "overdue_rate", "contract_dispute_count",
})
SIGNED_THRESHOLDS = frozenset({"revenue_decline_pct", "profit_decline_pct"})
NONNEGATIVE_THRESHOLDS = frozenset(THRESHOLD_FIELDS) - SIGNED_THRESHOLDS


def _finite_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return isfinite(value)
    except OverflowError:
        return False


def threshold_rule_references(config: dict) -> list[tuple[str, dict]]:
    rules = config.get("strong_rules")
    if not isinstance(rules, list):
        return []
    references = []
    for rule in rules:
        if not isinstance(rule, dict) or not isinstance(rule.get("conditions"), list):
            continue
        for condition in rule["conditions"]:
            reference = condition.get("value_ref") if isinstance(condition, dict) else None
            if isinstance(reference, str) and reference.startswith("thresholds."):
                references.append((reference[len("thresholds."):], rule))
    return references


def validate_model_thresholds(config: dict, *, base: dict | None = None,
                             generic_scoring: bool | None = None,
                             check_rule_references: bool = True) -> tuple[bool, str]:
    thresholds = config.get("thresholds", {})
    if not isinstance(thresholds, dict):
        return False, "模型阈值必须是 JSON 对象"
    if generic_scoring is None:
        generic_scoring = describe_scoring_method(config)["code"] == "generic_weighted"
    required = set(GENERIC_THRESHOLDS) if generic_scoring else set()
    if check_rule_references:
        required.update(key for key, rule in threshold_rule_references(config) if rule.get("enabled", True))
    missing = sorted(required - set(thresholds))
    if missing:
        return False, f"模型阈值缺少评分或原生规则引用字段：{','.join(missing)}"
    base_thresholds = (base or {}).get("thresholds", {})
    if not isinstance(base_thresholds, dict):
        base_thresholds = {}
    errors = []
    for key, value in thresholds.items():
        if not _finite_number(value):
            errors.append(f"阈值 {key} 必须是有限 JSON 数值，不能使用布尔值或数字字符串")
            continue
        original = base_thresholds.get(key)
        nonnegative = key in NONNEGATIVE_THRESHOLDS or (_finite_number(original) and original >= 0)
        if nonnegative and value < 0:
            errors.append(f"非负型阈值不能为负数：{key}")
    return not errors, "；".join(errors)


def model_threshold_failure(counterparty: dict, config: dict, **options) -> dict | None:
    valid, error = validate_model_thresholds(config, **options)
    if not valid:
        return {"ok": False, "error_code": "MODEL_THRESHOLDS_INVALID", "error": error,
                "counterparty_id": counterparty.get("id")}
    return None


def describe_model_thresholds(config: dict, *, without_binding: bool = False) -> list[dict]:
    thresholds = config.get("thresholds")
    if not isinstance(thresholds, dict):
        return []
    generic = describe_scoring_method(config, without_binding=without_binding)["code"] == "generic_weighted"
    rows = []
    for key, value in thresholds.items():
        label, unit, scale, purpose = THRESHOLD_FIELDS.get(key, (key, "未声明", "unspecified", "按已声明的原生规则引用核对用途"))
        # Keep the platform's existing sign policy for custom threshold keys.
        allow_negative = key not in NONNEGATIVE_THRESHOLDS and _finite_number(value) and value < 0
        rows.append({"key": key, "label": label, "unit": unit, "value_scale": scale,
                     "allow_negative": allow_negative, "native_scoring_used": generic and key in GENERIC_THRESHOLDS,
                     "purpose": purpose})
    return rows
