"""Numeric sample-selection and classification parameters are explicit inputs."""
from rating.scorecard_input import finite_number


# lower, upper, default; all counts and day windows require JSON integers.
DEVELOPMENT_INTEGER_PARAMETERS = {
    "min_segment_sample_count": (2, 5000, 30),
    "performance_window_days": (1, 3650, 180), "maturity_days": (0, 3650, 90),
    "min_sample_count": (1, 5000, 100), "min_event_count": (1, 5000, 20),
    "min_non_event_count": (1, 5000, 20),
}


def normalized_development_numbers(policy: dict) -> dict:
    if not isinstance(policy, dict):
        raise ValueError("评分卡开发参数必须是 JSON 对象")
    result = {}
    for key, (lower, upper, default) in DEVELOPMENT_INTEGER_PARAMETERS.items():
        value = policy.get(key, default)
        if type(value) is not int or not lower <= value <= upper:
            raise ValueError(f"开发参数 {key} 必须是 {lower} 至 {upper} 的 JSON 整数，不能使用布尔值、浮点数或数字字符串")
        result[key] = value
    threshold = policy.get("classification_threshold", 0.5)
    if not finite_number(threshold) or not 0 <= threshold <= 1:
        raise ValueError("开发参数 classification_threshold 必须是 0 至 1 的有限 JSON 数值，不能使用布尔值或数字字符串")
    result["classification_threshold"] = float(threshold)
    return result
