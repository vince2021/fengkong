"""Explicit JSON criteria and type-aware sample exclusion, shared by all splits."""
from copy import deepcopy

from rating.rules import get_field_value
from rating.scorecard_input import finite_number


EXCLUSION_MATCHING_VERSION = "scorecard-exclusion-policy-v1"
EXCLUSION_OPERATORS = {"equals", "not_equals", "in", "is_missing", "not_missing"}


def valid_json_criterion(value: object, depth: int = 0) -> bool:
    if depth > 16:
        return False
    if value is None or isinstance(value, (str, bool)):
        return True
    if isinstance(value, (int, float)):
        return finite_number(value)
    if isinstance(value, list):
        return len(value) <= 200 and all(valid_json_criterion(item, depth + 1) for item in value)
    if isinstance(value, dict):
        return len(value) <= 200 and all(isinstance(key, str) and valid_json_criterion(item, depth + 1) for key, item in value.items())
    return False


def normalized_exclusion_rules(value: object) -> list[dict]:
    if not isinstance(value, list) or len(value) > 50:
        raise ValueError("样本排除规则必须是最多50项的 JSON 列表，不能使用 null")
    result = []
    for index, rule in enumerate(value, 1):
        if not isinstance(rule, dict) or set(rule) - {"field_path", "operator", "value", "reason"}:
            raise ValueError(f"排除规则 {index} 格式无效或含未知字段")
        for key, maximum, minimum in (("field_path", 512, 1), ("reason", 256, 2)):
            item = rule.get(key)
            if not isinstance(item, str) or not minimum <= len(item.strip()) <= maximum:
                raise ValueError(f"排除规则 {index} 的 {key} 须填写有效文本")
        operator = rule.get("operator")
        if not isinstance(operator, str) or operator not in EXCLUSION_OPERATORS:
            raise ValueError(f"排除规则 {index} 运算符无效")
        criterion = rule.get("value")
        if operator not in {"is_missing", "not_missing"}:
            if "value" not in rule:
                raise ValueError(f"排除规则 {index} 须明确提供比较值；null须显式填写")
            if not valid_json_criterion(criterion):
                raise ValueError(f"排除规则 {index} 比较值须为有限 JSON 值，嵌套最多16层、每层最多200项")
            if operator == "in" and (not isinstance(criterion, list) or not criterion):
                raise ValueError(f"排除规则 {index} 的 in 比较值须为非空 JSON 列表")
        else:
            # Missing checks deliberately do not depend on a stale form value.
            criterion = None
        result.append({"field_path": rule["field_path"].strip(), "operator": operator,
            "value": deepcopy(criterion), "reason": rule["reason"].strip()})
    return result


def json_values_equal(left: object, right: object) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is bool and type(right) is bool and left == right
    if left is None or right is None:
        return left is None and right is None
    if finite_number(left) and finite_number(right):
        return left == right
    if isinstance(left, str) and isinstance(right, str):
        return left == right
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(json_values_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(json_values_equal(item, right[key]) for key, item in left.items())
    return False


def matching_exclusion_index(sample: dict, rules: list[dict]) -> int | None:
    for index, rule in enumerate(rules):
        actual = get_field_value(sample, rule["field_path"])
        operator = rule["operator"]
        if operator == "is_missing":
            matched = actual is None
        elif operator == "not_missing":
            matched = actual is not None
        else:
            if not valid_json_criterion(actual):
                raise ValueError(f"排除字段 {rule['field_path']} 实际值超出有限 JSON 比较范围，不能据此排除样本")
            expected = rule["value"]
            if operator == "in":
                matched = any(json_values_equal(actual, item) for item in expected)
            else:
                equal = json_values_equal(actual, expected)
                matched = equal if operator == "equals" else not equal
        if matched:
            return index
    return None


def exclusion_split_evidence(snapshot: dict, rules: list[dict]) -> dict:
    counts = [0] * len(rules)
    for entry in snapshot["samples"]:
        index = matching_exclusion_index(entry["sample"], rules)
        if index is not None:
            counts[index] += 1
    excluded = sum(counts)
    return {"snapshot_sample_count": len(snapshot["samples"]), "excluded_count": excluded,
        "included_before_label_window_filter_count": len(snapshot["samples"]) - excluded,
        "rules": [{"rule_index": index + 1, "field_path": rule["field_path"], "operator": rule["operator"],
            "reason": rule["reason"], "excluded_count": counts[index]} for index, rule in enumerate(rules)]}
