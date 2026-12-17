from __future__ import annotations

from math import isfinite
from typing import Any

from rating.input_contract import declared_input_errors


def _number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return isfinite(value)
    except (OverflowError, TypeError, ValueError):
        return False


def validate_scorecard(definition: Any) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(definition, dict):
        errors.append("评分卡定义必须是JSON对象")
        definition = {}
    indicators = definition.get("indicators")
    if not isinstance(indicators, list) or not indicators:
        errors.append("评分卡至少需要绑定一个指标，指标配置必须是列表")
        indicators = []

    total_weight = 0.0
    seen: set[tuple[str, str]] = set()
    bin_count = 0
    input_items = []
    for index, item in enumerate(indicators):
        if not isinstance(item, dict):
            errors.append(f"指标[{index}]配置必须是对象")
            continue
        code, version = item.get("indicator_code"), item.get("indicator_version")
        if not all(isinstance(value, str) and value.strip() for value in (code, version)):
            errors.append("每个指标必须固定指标编码和版本")
            code = f"未命名[{index}]"
        else:
            key = (code.strip(), version.strip())
            if key in seen:
                errors.append(f"指标 {code}@{version} 重复绑定")
            seen.add(key)
        path, kind = item.get("field_path"), item.get("data_type")
        if not isinstance(path, str) or not path.strip():
            errors.append(f"指标 {code} 必须固定取值字段路径")
        elif isinstance(kind, str):
            input_items.append(item)
        if not isinstance(item.get("indicator_name"), str) or not item["indicator_name"].strip():
            errors.append(f"指标 {code} 必须配置名称")
        if kind not in ("numeric", "categorical", "boolean"):
            errors.append(f"指标 {code} 数据类型无效")
        weight = item.get("weight")
        if not _number(weight) or not 0 < weight <= 1000:
            errors.append(f"指标 {code} 的权重必须是大于0且不超过1000的有限JSON数值")
        else:
            total_weight += float(weight)
        bins = item.get("bins")
        if not isinstance(bins, list) or not bins:
            errors.append(f"指标 {code} 分箱必须是非空列表")
            continue
        bin_count += len(bins)
        bin_errors = _validate_bins(code, kind, bins)
        errors.extend(bin_errors)
        if not bin_errors:
            warnings.extend(_monotonic_warnings(code, bins))
    errors.extend(declared_input_errors(input_items))

    if not isfinite(total_weight):
        errors.append("评分卡指标权重合计超出有限数值范围")
        total_weight = 0.0
    elif total_weight > 0 and abs(total_weight - 100) > 0.01:
        warnings.append(f"当前指标权重合计 {total_weight:.2f}%，发布时将按比例归一化")

    scale = definition.get("score_scale")
    minimum, maximum = (scale.get("min"), scale.get("max")) if isinstance(scale, dict) else (None, None)
    if not (_number(minimum) and _number(maximum) and maximum > minimum and _number(maximum - minimum)):
        errors.append("总分刻度必须包含有限JSON数值且递增的最小值和最大值")
        minimum, maximum = 0.0, 100.0
    if isinstance(scale, dict) and "higher_is_better" in scale and not isinstance(scale["higher_is_better"], bool):
        errors.append("总分刻度higher_is_better必须是布尔值")

    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "indicator_count": len(indicators),
            "total_weight": round(total_weight, 4),
            "score_min": minimum,
            "score_max": maximum,
            "bin_count": bin_count,
        },
    }


def _validate_bins(code: str, data_type: str | None, bins: list) -> list[str]:
    errors: list[str] = []
    rows = []
    for index, item in enumerate(bins):
        if not isinstance(item, dict):
            errors.append(f"指标 {code} 分箱[{index}]必须是对象")
            continue
        rows.append(item)
        if item.get("kind") not in ("range", "category", "missing"):
            errors.append(f"指标 {code} 分箱[{index}]类型无效")
        if not isinstance(item.get("label"), str) or not item["label"].strip():
            errors.append(f"指标 {code} 分箱[{index}]必须配置名称")
        if not _number(item.get("score")):
            errors.append(f"指标 {code} 分箱[{index}]分数必须是有限JSON数值")
        if item.get("woe") is not None and not _number(item["woe"]):
            errors.append(f"指标 {code} 分箱[{index}]WOE必须是有限JSON数值或空值")
    missing_count = sum(item.get("kind") == "missing" for item in rows)
    if missing_count != 1:
        errors.append(f"指标 {code} 必须且只能配置一个缺失箱")
    regular = [item for item in rows if item.get("kind") != "missing"]
    if not regular:
        errors.append(f"指标 {code} 至少需要一个非缺失分箱")
    if data_type == "numeric":
        ranges = []
        for item in regular:
            if item.get("kind") != "range":
                errors.append(f"数值指标 {code} 只能使用连续区间分箱")
                continue
            lower, upper = item.get("lower"), item.get("upper")
            if (lower is not None and not _number(lower)) or (upper is not None and not _number(upper)):
                errors.append(f"指标 {code} 存在无效区间边界，须为有限JSON数值或空值")
                continue
            if any(key in item and not isinstance(item[key], bool) for key in ("lower_inclusive", "upper_inclusive")):
                errors.append(f"指标 {code} 区间包含边界开关必须是布尔值")
                continue
            low = float("-inf") if lower is None else lower
            high = float("inf") if upper is None else upper
            if low >= high:
                errors.append(f"指标 {code} 存在无效区间边界")
                continue
            ranges.append((low, high, item.get("lower_inclusive", True), item.get("upper_inclusive", False)))
        ranges.sort(key=lambda value: value[0])
        for previous, current in zip(ranges, ranges[1:]):
            if current[0] < previous[1] or current[0] == previous[1] and previous[3] and current[2]:
                errors.append(f"指标 {code} 的连续分箱存在重叠")
                break
    elif data_type in ("categorical", "boolean"):
        values: set[str] = set()
        for item in regular:
            choices = item.get("values")
            if item.get("kind") != "category" or not isinstance(choices, list) or not choices:
                errors.append(f"离散指标 {code} 的分箱必须配置枚举值列表")
                continue
            if any(not isinstance(value, (str, int, float, bool)) or
                   isinstance(value, (int, float)) and not _number(value) and not isinstance(value, bool) for value in choices):
                errors.append(f"离散指标 {code} 的枚举值须为有限数值、文本或布尔值")
                continue
            normalized = {str(value).strip().lower() for value in choices}
            if "" in normalized or len(normalized) != len(choices) or values & normalized:
                errors.append(f"指标 {code} 的离散分箱存在空白或重复枚举值")
            values |= normalized
    return errors


def _monotonic_warnings(code: str, bins: list[dict]) -> list[str]:
    ordered = [item for item in bins if item.get("kind") == "range"]
    ordered.sort(key=lambda item: float("-inf") if item.get("lower") is None else float(item["lower"]))
    scores = [float(item["score"]) for item in ordered if item.get("score") is not None]
    if len(scores) > 2 and not (scores == sorted(scores) or scores == sorted(scores, reverse=True)):
        return [f"指标 {code} 的区间分数非单调，请确认业务依据"]
    return []
