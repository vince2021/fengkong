"""Input types and bin matching shared by governed scoring and sample evidence."""
from __future__ import annotations

from math import isfinite
from typing import Any


class ScorecardInputError(ValueError):
    def __init__(self, item: dict, reason: str):
        self.issue = {"field_path": item["field_path"],
            "expected_type": scorecard_input_type(item), "reason": reason}
        messages = {"FIELD_REQUIRED": "缺少必需值且未配置缺失箱",
            "FIELD_TYPE_INVALID": "实际值类型或有限性不正确",
            "NO_MATCHING_BIN": "实际值未命中任何已配置分箱"}
        super().__init__(f"指标 {item['indicator_code']}：{messages[reason]}")


def scorecard_input_type(item: dict) -> str:
    kind = item.get("data_type")
    if kind is None:
        # Read-only diagnostics can also examine historical partial definitions.
        bins = item.get("bins") or []
        kind = "numeric" if any(row["kind"] == "range" for row in bins) else "categorical" if any(row["kind"] == "category" for row in bins) else None
    return {"numeric": "number", "boolean": "boolean", "categorical": "scalar"}.get(kind, "unknown")


def finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return isfinite(value)
    except (TypeError, ValueError, OverflowError):
        return False


def matching_scorecard_bin(value: Any, item: dict) -> int | None:
    if value is None:
        return next((index for index, row in enumerate(item["bins"]) if row["kind"] == "missing"), None)
    kind = scorecard_input_type(item)
    if kind == "number":
        valid = finite_number(value)
    elif kind == "boolean":
        valid = isinstance(value, bool)
    else:
        valid = kind == "scalar" and (isinstance(value, (str, bool)) or finite_number(value))
    if not valid:
        raise ScorecardInputError(item, "FIELD_TYPE_INVALID")
    for index, row in enumerate(item["bins"]):
        if row["kind"] == "range" and _in_range(value, row):
            return index
        if row["kind"] == "category" and str(value).strip().lower() in {
            str(choice).strip().lower() for choice in row.get("values") or []
        }:
            return index
    return None


def _in_range(value: Any, row: dict) -> bool:
    if not finite_number(value):
        return False
    actual = float(value)
    lower, upper = row.get("lower"), row.get("upper")
    lower_ok = lower is None or actual > float(lower) or row.get("lower_inclusive", True) and actual == float(lower)
    upper_ok = upper is None or actual < float(upper) or row.get("upper_inclusive", False) and actual == float(upper)
    return lower_ok and upper_ok
