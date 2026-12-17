"""Select evidence for one resolved rating graph; never repair old provenance."""
from __future__ import annotations

from copy import deepcopy
from math import isfinite

from backend.decision_input_readiness import assess_decision_input
from backend.decision_screening_readiness import screening_input_fields
from backend.decision_supply_contract import build_supply_contract
from backend.indicator_observation_contract import validate_observation_integrity
from backend.repository import content_hash
from backend.tenant_asset_repository import TenantAssetError
from rating.enterprise_indicator_pool import get_enterprise_risk_indicator, get_model_indicator_selection
from rating.input_contract import raw_import_target


def _legacy_indicators(assets: dict) -> list[dict]:
    result = []
    for selection in get_model_indicator_selection(assets["model"]["config"]):
        if not selection.get("enabled", True):
            continue
        seed = get_enterprise_risk_indicator(selection["indicator_id"])
        if seed:
            definition = {"field_path": seed["field_path"], "data_type": seed["data_type"], "scoring_json": seed["scoring"]}
            result.append({"code": seed["id"], "version": None, "config_hash": content_hash(definition),
                "definition": definition, "legacy_seed": seed})
    return result


def _validate_values(observation: dict, snapshot: dict, asset: dict) -> None:
    entry = snapshot["entry_contract"]
    definition = asset["definition"]
    if definition.get("layer", "atomic") != "atomic":
        raise ValueError("既有证据入口只承载直接读取字段的原子指标")
    if any(entry.get(key) != definition.get(target) for key, target in (
        ("field_path", "field_path"), ("data_type", "data_type"), ("scoring", "scoring_json"))):
        raise ValueError("录入口径与本次指标字段、类型或分箱不一致")
    scoring = entry.get("scoring") or {}
    paths = scoring.get("input_fields") or [entry.get("field_path")]
    values = observation.get("values")
    if not isinstance(values, dict) or not paths or set(values) != set(paths):
        raise ValueError("实际值未完整匹配冻结录入字段")
    for path, value in values.items():
        # This form only accepts primitive observations, never identity or
        # governance metadata. Preserve numeric zero and strict boolean false.
        if not isinstance(path, str) or len(path.split(".")) < 2 or raw_import_target(path) is None \
                or any(part.startswith("_") for part in path.split(".")):
            raise ValueError("证据字段不属于既有实际值入口")
        if scoring.get("type") == "boolean_hit":
            valid = isinstance(value, bool)
        else:
            valid = isinstance(value, (int, float)) and not isinstance(value, bool)
            try:
                valid = valid and isfinite(value) and value >= 0
            except OverflowError:
                valid = False
        if not valid:
            raise ValueError("实际值类型或范围与冻结录入口径不一致")


def select_applicable_observations(rating_input: dict, observations: list[dict], assets: dict) -> tuple[list[dict], dict]:
    pipeline = assets.get("pipeline")
    indicators = assets.get("indicators", []) if pipeline else _legacy_indicators(assets)
    by_code = {item["code"]: item for item in indicators}
    eligible: list[tuple[dict, dict]] = []
    excluded = []

    def identity(observation: dict) -> dict:
        snapshot = observation.get("definition_snapshot")
        current = by_code.get(observation["indicator_id"])
        return {"id": observation["id"], "indicator_id": observation["indicator_id"],
            "values_hash": observation.get("values_hash"), "definition_snapshot_hash": observation.get("definition_snapshot_hash"),
            "submitted_version": snapshot.get("version") if isinstance(snapshot, dict) else None,
            "current_version": current.get("version") if current else None,
            "observed_at": observation.get("observed_at"), "reviewed_by": observation.get("reviewed_by")}

    def exclude(observation: dict, code: str, reason: str, paths: list[str] | None = None) -> None:
        excluded.append({**identity(observation), "reason_code": code, "reason": reason, "conflicting_fields": sorted(paths or [])})

    for observation in observations:
        if observation.get("status") != "verified":
            exclude(observation, "OBSERVATION_NOT_VERIFIED", "记录尚未独立核验")
            continue
        try:
            snapshot = validate_observation_integrity(observation)
        except TenantAssetError as exc:
            exclude(observation, exc.code, exc.message)
            continue
        asset = by_code.get(observation["indicator_id"])
        if not asset:
            exclude(observation, "OBSERVATION_INDICATOR_NOT_REFERENCED", "本次固定筛查图未引用此指标；不跨指标覆盖同名字段")
            continue
        if snapshot["config_hash"] != asset["config_hash"] or content_hash(asset["definition"]) != asset["config_hash"]:
            exclude(observation, "OBSERVATION_DEFINITION_CHANGED", "提交时指标定义与本次固定版本不一致，请按当前口径重新供数")
            continue
        if not pipeline:
            seed = asset["legacy_seed"]
            if snapshot.get("source_scope") != "legacy_pool" or snapshot["entry_contract"] != {
                key: seed.get(key) for key in ("field_path", "data_type", "scoring", "statistics_period", "data_scope", "filter_condition", "data_source")
            }:
                exclude(observation, "OBSERVATION_DEFINITION_CHANGED", "旧版静态池无法证明此版本证据适用当前口径")
                continue
        try:
            _validate_values(observation, snapshot, asset)
        except (ValueError, TypeError) as exc:
            exclude(observation, "OBSERVATION_INPUT_INVALID", str(exc))
            continue
        eligible.append((observation, asset))

    conflicts = set()
    if eligible:
        # Reuse the same scoring/screening contracts as controlled supply. This
        # describes input compatibility, without executing a rating or rules.
        contract_assets = assets if pipeline else {**assets, "indicators": [
            {**item, "source_scope": "legacy_pool", "definition": {**item["definition"], "layer": "atomic", "name": item["legacy_seed"]["name"]}}
            for item in indicators]}
        supply = build_supply_contract(assess_decision_input(rating_input, assets), {"input_fields": screening_input_fields(contract_assets)})
        conflicts = {row["field_path"] for row in supply["fields"] if row["conflict_dimensions"]}

    overlaps = set()
    for index, (left, _) in enumerate(eligible):
        for right, _ in eligible[index + 1:]:
            for path in left["values"]:
                for other in right["values"]:
                    if path == other or path.startswith(other + ".") or other.startswith(path + "."):
                        overlaps.update((left["id"], right["id"]))

    applicable = []
    for observation, _ in eligible:
        paths = sorted(set(observation["values"]) & conflicts)
        if paths:
            exclude(observation, "OBSERVATION_INPUT_CONTRACT_CONFLICT", "同一字段的评分或筛查输入合同存在冲突，请修订口径后重新供数", paths)
        elif observation["id"] in overlaps:
            exclude(observation, "OBSERVATION_INPUT_OVERLAP", "多份已核验证据覆盖相同或嵌套字段，须统一供数；不按返回顺序取值", list(observation["values"]))
        else:
            applicable.append(observation)
    applicable.sort(key=lambda row: row["id"])
    excluded.sort(key=lambda row: row["id"])
    evidence = {"schema_version": "indicator-observation-applicability-v1", "scope": "rating_inputs",
        "asset_resolution_hash": assets["resolution_hash"], "applied_count": len(applicable), "excluded_count": len(excluded),
        "applied": [identity(row) for row in applicable], "excluded": excluded,
        "limitations": ["已核验与适用本次固定指标定义分别判断；排除不修改历史审核状态，不回退更旧证据或补0。",
            "只治理既有评级及审批补数入口，不将观测自动注入Decision API、在途任务或历史回放。",
            "口径一致不代表资料仍在有效期或模型已通过客户验证；统计口径及数据来源仍须独立核对。"]}
    return applicable, deepcopy(evidence)
