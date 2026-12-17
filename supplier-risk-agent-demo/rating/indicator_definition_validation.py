"""Domain validation for executable risk-screening indicator definitions.

Validation does not normalize, reorder or evaluate definitions. Numeric bands
keep their ordered first-match semantics; sample coverage and business validity
remain separate model-development and independent-review responsibilities.
"""
from __future__ import annotations

from math import isfinite
from decimal import Decimal
import re

from rating.expression_engine import ExpressionSecurityError, ExpressionSyntaxError, expression_dependencies
from rating.screening_input_contract import validated_screening_contracts


NUMERIC_SCREENING_TYPES = frozenset({"numeric", "count", "years", "amount", "ratio", "percentage", "days"})


def _number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return isfinite(value)
    except OverflowError:
        return False


def _path(value) -> bool:
    return isinstance(value, str) and len(value) <= 512 and all(
        re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", part)
        and part not in {"__proto__", "prototype", "constructor"}
        for part in value.split(".")
    )


def validate_screening_indicator(definition: dict) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(definition, dict):
        return {"valid": False, "errors": ["指标定义必须是JSON对象"], "warnings": []}
    for key, limit in (("code", 128), ("name", 256), ("category", 64)):
        value = definition.get(key)
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            errors.append(f"{key}：必须提供长度不超过{limit}的非空文本")
    code = definition.get("code")
    if isinstance(code, str) and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.:-]*", code):
        errors.append("code：指标编码只能包含字母、数字、下划线、点、冒号或连字符")
    data_type = definition.get("data_type")
    if not isinstance(data_type, str) or data_type not in NUMERIC_SCREENING_TYPES | {"boolean"}:
        errors.append("data_type：当前筛查支持boolean及numeric、count、years、amount、ratio、percentage、days数值类型")

    layer = definition.get("layer")
    expression = definition.get("expression")
    if layer == "atomic":
        if not _path(definition.get("field_path")):
            errors.append("field_path：原子指标必须配置有效的点路径")
        if expression not in (None, ""):
            errors.append("expression：原子指标不能同时配置派生表达式")
    elif isinstance(layer, str) and layer in {"derived", "composite"}:
        if not isinstance(expression, str) or not expression.strip():
            errors.append("expression：派生或复合指标必须配置表达式")
        else:
            try:
                if code in expression_dependencies(expression):
                    errors.append("expression：指标不能读取自身作为输入")
            except (ExpressionSecurityError, ExpressionSyntaxError, TypeError, ValueError, RecursionError):
                errors.append("expression：表达式语法无效或包含不支持的操作")
    else:
        errors.append("layer：必须为atomic、derived或composite")
    dependencies = definition.get("dependencies")
    if dependencies is not None:
        if not isinstance(dependencies, list) or any(not isinstance(item, str) or not item.strip() or len(item) > 128 for item in dependencies):
            errors.append("dependencies：必须是非空指标编码组成的列表")
        elif len(set(dependencies)) != len(dependencies) or definition.get("code") in dependencies:
            errors.append("dependencies：不能重复或依赖自身")

    maximum = definition.get("max_score", 3)
    # The existing aggregate formula is (weighted_score - 1) / 2.
    if not _number(maximum) or maximum != 3:
        errors.append("max_score：当前筛查按1至3分聚合，最大分必须为3")
    weight = definition.get("default_weight", 1)
    if not _number(weight) or not 0.01 <= weight <= 99999999.99 or Decimal(str(weight)).as_tuple().exponent < -2:
        errors.append("default_weight：必须是0.01至99999999.99的有限JSON数字，最多两位小数，与数据库精度一致")

    scoring = definition.get("scoring_json")
    if not isinstance(scoring, dict):
        errors.append("scoring_json：必须是JSON对象")
        return {"valid": False, "errors": errors, "warnings": warnings}
    score_type = scoring.get("type")
    try:
        validated_screening_contracts(definition)
    except (ValueError, TypeError) as exc:
        errors.append(f"scoring_json.input_contracts：{exc}")
    if not isinstance(score_type, str) or score_type not in {"numeric_bands", "boolean_hit", "composite_boolean"}:
        errors.append("scoring_json.type：当前筛查不支持此分箱类型")
        score_type = None
    if score_type == "numeric_bands" and data_type == "boolean":
        errors.append("data_type：数值分箱不能声明为boolean")
    missing = scoring.get("missing_score", 2)
    if not _number(missing) or not 1 <= missing <= 3:
        errors.append("scoring_json.missing_score：必须是1至3之间的有限JSON数字")
    input_fields = scoring.get("input_fields")
    composite_fields = score_type == "composite_boolean" and input_fields is not None
    if composite_fields:
        if not isinstance(input_fields, list) or not input_fields or any(not _path(path) for path in input_fields):
            errors.append("scoring_json.input_fields：必须提供有效的原始输入点路径列表")
        elif len(set(input_fields)) != len(input_fields):
            errors.append("scoring_json.input_fields：不能重复引用同一输入")
        if layer != "atomic":
            errors.append("scoring_json.input_fields：仅原子联合指标使用直接字段；派生或复合层应使用表达式")
    elif input_fields is not None:
        errors.append("scoring_json.input_fields：仅composite_boolean支持直接字段列表")

    bands = scoring.get("bands")
    if not isinstance(bands, list) or not bands:
        errors.append("scoring_json.bands：至少需要一个有效分箱")
        return {"valid": False, "errors": errors, "warnings": warnings}
    operators = {"both_true", "any_true", "none_true"} if score_type == "composite_boolean" else {"==", "!=", "<", "<=", ">", ">="}
    for index, band in enumerate(bands):
        label = f"scoring_json.bands[{index}]"
        if not isinstance(band, dict):
            errors.append(f"{label}：分箱必须是JSON对象")
            continue
        score = band.get("score")
        if not _number(score) or not 1 <= score <= 3:
            errors.append(f"{label}.score：必须是1至3之间的有限JSON数字")
        if not isinstance(band.get("operator"), str) or band["operator"] not in operators:
            errors.append(f"{label}.operator：不支持的分箱运算符")
        if score_type == "boolean_hit" and not isinstance(band.get("value"), bool):
            errors.append(f"{label}.value：布尔分箱边界必须使用true/false")
        elif score_type == "numeric_bands" and not _number(band.get("value")):
            errors.append(f"{label}.value：数值边界必须是有限JSON数字")
    if score_type == "numeric_bands":
        warnings.append("数值分箱按顺序首次命中；本校验不证明区间完整、单调或业务阈值有效，须用固定样本验证")
    return {"valid": not errors, "errors": errors, "warnings": warnings}
