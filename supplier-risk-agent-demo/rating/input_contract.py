"""Shared governed input semantics for scoring and risk screening."""
from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

RESERVED_PROFILE_KEYS = {
    "id",
    "tenant_id",
    "counterparty_id",
    "credit_code",
    "name",
    "counterparty_type",
    "industry",
    "cooperation_status",
    "is_key_counterparty",
    "requested_limit",
    "current_limit",
    "current_payment_term_days",
    "current_rating",
    "current_segment",
    "external",
    "internal",
    "financial",
    "status",
    "source_type",
    "profile_hash",
    "row_version",
    "created_at",
    "updated_at",
    "archived_at",
    "archived_by",
    "archive_reason",
}


class ScorecardInputContract(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_kind: Literal["raw", "derived", "provider"]
    value_scale: Literal["absolute", "fraction", "percent_points", "multiple", "category", "boolean"]
    unit: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)] | None = None
    purpose: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=1000)]
    source_basis: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=1000)]
    import_target: Annotated[str, StringConstraints(min_length=1, max_length=256)] | None = None

    @model_validator(mode="after")
    def source_mapping(self):
        if self.source_kind == "raw" and not self.import_target:
            raise ValueError("原始资料必须显式声明导入目标")
        if self.source_kind != "raw" and self.import_target is not None:
            raise ValueError("派生或外部服务字段不能声明手工导入目标")
        return self


def raw_import_target(path: str) -> str | None:
    """The canonical target must round-trip through the runtime projection exactly."""
    if not isinstance(path, str) or not path or not all(
        re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", part)
        and part not in {"__proto__", "prototype", "constructor"}
        for part in path.split(".")
    ):
        return None
    root, *tail = path.split(".")
    if path == "requested_limit":
        target = path
    elif root in {"external", "internal", "financial"} and tail:
        target = path
    elif root not in RESERVED_PROFILE_KEYS | {"extensions"} and tail:
        target = f"extensions.{path}"
    else:
        return None
    return target if len(target) <= 256 else None


def validated_input_contract(item: dict) -> ScorecardInputContract | None:
    value = item.get("input_contract")
    if value is None:
        return None  # Existing assets keep their historical semantics and hashes.
    contract = ScorecardInputContract.model_validate(value)
    kind = item.get("data_type")
    permitted = {"numeric": {"absolute", "fraction", "percent_points", "multiple"},
                 "categorical": {"category"}, "boolean": {"boolean"}}
    if contract.value_scale not in permitted.get(kind, set()):
        raise ValueError("输入尺度与指标数据类型不一致")
    if kind == "numeric" and not contract.unit:
        raise ValueError("数值输入必须声明单位；无量纲请填写无量纲")
    if contract.value_scale in {"fraction", "percent_points"} and contract.unit != "%":
        raise ValueError("比例尺度的单位必须填写%，具体录入值由尺度区分")
    if contract.value_scale == "multiple" and contract.unit != "倍":
        raise ValueError("倍数尺度的单位必须填写倍")
    if contract.value_scale == "absolute" and contract.unit == "%":
        raise ValueError("百分比必须明确选择小数比例或百分数值尺度")
    if item.get("field_path") == "requested_limit" and (kind != "numeric" or contract.value_scale != "absolute" or contract.unit != "元"):
        raise ValueError("申请额度同时用于授信策略，必须保持数值原值并以元为单位")
    if contract.source_kind == "raw":
        expected = raw_import_target(item.get("field_path"))
        if expected is None or contract.import_target != expected:
            raise ValueError("导入目标必须与运行字段精确对应，不能映射身份、台账或保留字段")
    return contract


def declared_input_errors(indicators: list[dict]) -> list[str]:
    if not isinstance(indicators, list):
        return ["评分卡输入指标必须是列表"]
    errors = []
    semantics_by_path = {}
    for item in indicators:
        if not isinstance(item, dict):
            errors.append("评分卡输入指标必须是对象")
            continue
        try:
            contract = validated_input_contract(item)
            semantics = (item.get("data_type"), contract.source_kind, contract.value_scale,
                contract.unit, contract.import_target) if contract else (item.get("data_type"), None)
            path = item.get("field_path")
            previous = semantics_by_path.get(path)
            if previous and (previous[1] or semantics[1]) and previous != semantics:
                errors.append(f"字段 {path} 的重复引用存在不一致的输入口径")
            semantics_by_path[path] = semantics
        except ValueError as exc:
            errors.append(f"指标 {item.get('indicator_code') or '未命名'} 输入口径无效：{exc}")
    return errors
