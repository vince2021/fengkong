"""Numeric boundaries shared by credit workflow and persistence commands."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


MAX_CREDIT_AMOUNT = Decimal("9999999999999999.99")  # NUMERIC(18, 2)


def credit_amount(value: object, label: str, *, allow_zero: bool = False) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError(f"{label}必须是数字，不能使用文本或布尔值")
    try:
        number = Decimal(str(value))
        if not number.is_finite():
            raise ValueError(f"{label}必须是有限数字")
        if number < 0 or number > MAX_CREDIT_AMOUNT:
            raise ValueError(f"{label}超出支持的金额范围")
        rounded = number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, OverflowError) as exc:
        raise ValueError(f"{label}必须是有效金额") from exc
    if not allow_zero and rounded <= 0:
        raise ValueError(f"{label}按分计量后必须大于 0")
    return rounded


def credit_days(value: object, label: str, *, minimum: int = 0, maximum: int = 365) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label}必须是整数天数")
    if not minimum <= value <= maximum:
        raise ValueError(f"{label}必须介于 {minimum} 至 {maximum} 天")
    return value
