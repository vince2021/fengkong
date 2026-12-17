"""Tenant-governed minimum quality requirements for online decisions."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json


POLICY_SCHEMA_VERSION = "decision-input-quality-policy-v1"
SUPPORTED_SCENARIOS = (
    "supplier_admission",
    "enterprise_rating",
    "credit_limit",
    "payment_term",
)
SUPPORTED_MODES = {"observe", "required"}
DEFAULT_POLICY = {
    "schema_version": POLICY_SCHEMA_VERSION,
    "default_mode": "observe",
    "scenario_modes": {},
}


def normalize_decision_input_policy(value: dict | None) -> dict:
    source = DEFAULT_POLICY if value is None else value
    if not isinstance(source, dict) or source.get("schema_version", POLICY_SCHEMA_VERSION) != POLICY_SCHEMA_VERSION:
        raise ValueError("决策输入质量策略版本无效")
    default_mode = str(source.get("default_mode", "observe"))
    if default_mode not in SUPPORTED_MODES:
        raise ValueError("决策输入质量策略默认模式仅支持 observe 或 required")
    scenario_modes = source.get("scenario_modes") or {}
    if not isinstance(scenario_modes, dict):
        raise ValueError("决策输入质量场景策略必须是 JSON 对象")
    unknown = sorted(set(scenario_modes) - set(SUPPORTED_SCENARIOS))
    if unknown:
        raise ValueError(f"不支持的决策业务场景：{', '.join(unknown)}")
    invalid = sorted(key for key, mode in scenario_modes.items() if mode not in SUPPORTED_MODES)
    if invalid:
        raise ValueError(f"场景质量策略仅支持 observe 或 required：{', '.join(invalid)}")
    return {
        "schema_version": POLICY_SCHEMA_VERSION,
        "default_mode": default_mode,
        "scenario_modes": {key: scenario_modes[key] for key in SUPPORTED_SCENARIOS if key in scenario_modes},
    }


def decision_input_policy_hash(policy: dict | None) -> str:
    normalized = normalize_decision_input_policy(policy)
    encoded = json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(encoded.encode("utf-8")).hexdigest()


def decision_input_policy_changes(before: dict, after: dict) -> list[dict]:
    """Compare effective requirements, including all unlisted future scenarios."""
    before = normalize_decision_input_policy(before)
    after = normalize_decision_input_policy(after)
    changes = []
    for scenario in ("__default__", *SUPPORTED_SCENARIOS):
        previous = before["scenario_modes"].get(scenario, before["default_mode"])
        proposed = after["scenario_modes"].get(scenario, after["default_mode"])
        if previous != proposed:
            changes.append({"scenario": scenario, "before": previous, "after": proposed,
                            "direction": "relax" if proposed == "observe" else "tighten"})
    return changes


def effective_decision_input_policy(
    tenant_id: str,
    scenario: str,
    caller_requires_quality: bool,
    policy: dict | None,
    policy_version: int = 1,
    stored_hash: str | None = None,
) -> dict:
    normalized = normalize_decision_input_policy(policy)
    config_hash = decision_input_policy_hash(normalized)
    if stored_hash is not None and stored_hash != config_hash:
        raise ValueError("租户决策输入质量策略哈希校验失败")
    platform_mode = normalized["scenario_modes"].get(scenario, normalized["default_mode"])
    effective_mode = "required" if platform_mode == "required" or caller_requires_quality else "observe"
    return {
        "schema_version": POLICY_SCHEMA_VERSION,
        "tenant_id": tenant_id,
        "policy_version": policy_version,
        "config_hash": config_hash,
        "default_mode": normalized["default_mode"],
        "scenario_modes": deepcopy(normalized["scenario_modes"]),
        "scenario": scenario,
        "platform_mode": platform_mode,
        "caller_mode": "required" if caller_requires_quality else "observe",
        "effective_mode": effective_mode,
        "caller_can_relax": False,
    }
