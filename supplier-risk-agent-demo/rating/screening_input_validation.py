"""Shared input boundary for factory and legacy risk screening.

Never coerce strings or containers into business observations. Boolean hit
indicators retain their existing support for numeric flags; composite change
indicators also consume real occurrence counts rather than just booleans.
"""
from __future__ import annotations

from math import isfinite
from typing import Any


class ScreeningInputError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def validate_screening_value(value: Any, scoring_type: str) -> None:
    if value is None or scoring_type not in {"boolean_hit", "composite_boolean", "numeric_bands"}:
        return
    values = value if scoring_type == "composite_boolean" and isinstance(value, (list, tuple)) else [value]
    for item in values:
        if item is None:
            continue
        boolean_allowed = scoring_type in {"boolean_hit", "composite_boolean"}
        if not isinstance(item, (int, float)) or isinstance(item, bool) and not boolean_allowed:
            raise ScreeningInputError("INDICATOR_INPUT_TYPE_INVALID")
        try:
            finite = isfinite(item)
        except OverflowError:
            finite = False
        if not finite:
            raise ScreeningInputError("INDICATOR_NON_FINITE_VALUE")
