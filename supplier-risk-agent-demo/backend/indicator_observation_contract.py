"""Freeze the input definition understood by the legacy evidence form.

This entry is deliberately conservative: custom tenant definitions are supplied
through versioned ingestion, not interpreted with the static pool's form.
"""
from __future__ import annotations

from copy import deepcopy

from backend.repository import content_hash
from backend.tenant_asset_repository import TenantAssetError
from rating.enterprise_indicator_pool import get_enterprise_risk_indicator


def capture_observation_definition(repository, tenant_id: str, indicator_id: str) -> dict:
    seed = get_enterprise_risk_indicator(indicator_id)
    if not seed:
        raise TenantAssetError("OBSERVATION_INDICATOR_UNKNOWN", "此指标不由既有证据入口承载，请使用版本化供数", 422)
    try:
        resolved = repository.resolve(tenant_id, "indicator", indicator_id)
    except TenantAssetError as exc:
        # Retain the existing no-catalog prototype path, after resolve has
        # checked entitlement. Never bypass an explicit subscription or denial.
        if exc.code != "ASSET_NOT_FOUND" or repository._binding(tenant_id, "indicator", indicator_id) is not None:
            raise
        definition = {"field_path": seed["field_path"], "data_type": seed["data_type"], "scoring_json": deepcopy(seed["scoring"])}
        resolved = {"asset_code": indicator_id, "version": None, "source_scope": "legacy_pool",
            "config": definition, "config_hash": content_hash(definition)}
    definition = resolved["config"]
    if resolved["source_scope"] == "tenant_override" or definition.get("layer", "atomic") != "atomic" \
            or definition.get("field_path") != seed["field_path"] \
            or definition.get("data_type") != seed["data_type"] or definition.get("scoring_json") != seed["scoring"]:
        raise TenantAssetError("OBSERVATION_DEFINITION_UNSUPPORTED", "当前指标口径与既有证据入口不一致，请使用统一供数或版本化接入", 409)
    return {"schema_version": "indicator-observation-definition-v1", "indicator_id": indicator_id,
        "version": resolved["version"], "source_scope": resolved["source_scope"],
        "config_hash": resolved["config_hash"], "definition": deepcopy(definition),
        "entry_contract": {key: deepcopy(seed.get(key)) for key in (
            "field_path", "data_type", "scoring", "statistics_period", "data_scope", "filter_condition", "data_source")}}


def validate_observation_integrity(observation: dict) -> dict:
    if content_hash(observation.get("values")) != observation.get("values_hash"):
        raise TenantAssetError("OBSERVATION_VALUES_INTEGRITY_FAILED", "指标证据实际值完整性校验失败", 409)
    snapshot = observation.get("definition_snapshot")
    if not snapshot or not observation.get("definition_snapshot_hash"):
        raise TenantAssetError("OBSERVATION_DEFINITION_UNVERSIONED", "历史记录未固定指标口径，请重新提交证据；仍可驳回原记录", 409)
    if not isinstance(snapshot, dict) or content_hash(snapshot) != observation["definition_snapshot_hash"]:
        raise TenantAssetError("OBSERVATION_DEFINITION_INTEGRITY_FAILED", "指标证据口径快照完整性校验失败", 409)
    if snapshot.get("schema_version") != "indicator-observation-definition-v1" \
            or snapshot.get("indicator_id") != observation.get("indicator_id") \
            or not isinstance(snapshot.get("definition"), dict) \
            or not isinstance(snapshot.get("entry_contract"), dict) \
            or content_hash(snapshot["definition"]) != snapshot.get("config_hash"):
        raise TenantAssetError("OBSERVATION_DEFINITION_INTEGRITY_FAILED", "指标证据定义与固定配置哈希不一致", 409)
    return snapshot


def validate_observation_definition(observation: dict, current: dict) -> None:
    snapshot = validate_observation_integrity(observation)
    # A catalog registration alone may change source_scope without changing the
    # definition. Compare actual content and entry semantics, not display names.
    keys = ("schema_version", "indicator_id", "config_hash", "entry_contract")
    if any(snapshot.get(key) != current.get(key) for key in keys):
        raise TenantAssetError("OBSERVATION_DEFINITION_CHANGED", "指标定义或录入口径已在提交后改变，请按当前口径重新提交证据", 409)
