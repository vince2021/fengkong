"""Shared bounds for release evidence freshness."""
from argparse import ArgumentTypeError


DEFAULT_DELIVERY_MAX_AGE_HOURS = 168


def valid_delivery_max_age(value: object) -> bool:
    return type(value) is int and 1 <= value <= DEFAULT_DELIVERY_MAX_AGE_HOURS


def bounded_evidence_age(configured: int, *declared: object) -> int:
    """Accept declarations only as caps; artifact validators reject malformed declarations."""
    if not valid_delivery_max_age(configured):
        raise ValueError("证据有效期须为 1 至 168 小时的整数")
    return min([configured, *(value for value in declared if type(value) is int and valid_delivery_max_age(value))])


def parse_evidence_age_hours(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if not valid_delivery_max_age(value):
        raise ArgumentTypeError("证据有效期须为 1 至 168 小时的整数")
    return value
