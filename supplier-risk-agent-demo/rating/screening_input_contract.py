"""Explicit contracts for direct screening inputs; expression names are not paths."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from rating.input_contract import ScorecardInputContract, validated_input_contract


class ScreeningInputBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    field_path: str
    data_type: Literal["numeric", "boolean"]
    input_contract: ScorecardInputContract


def screening_input_paths(definition: dict) -> list[str]:
    if definition.get("layer") != "atomic":
        return []
    scoring = definition.get("scoring_json") or {}
    if scoring.get("type") == "composite_boolean" and isinstance(scoring.get("input_fields"), list):
        return scoring["input_fields"]
    return [definition["field_path"]] if definition.get("field_path") else []


def validated_screening_contracts(definition: dict) -> list[dict]:
    scoring = definition.get("scoring_json") or {}
    if "input_contracts" not in scoring:
        return []
    items = scoring["input_contracts"]
    if not isinstance(items, list) or len(items) > 200:
        raise ValueError("筛查input_contracts必须是最多200项的列表")
    paths = screening_input_paths(definition)
    seen = set()
    result = []
    for item in items:
        binding = ScreeningInputBinding.model_validate(item)
        path = binding.field_path
        if path not in paths or path in seen:
            raise ValueError("筛查输入合同只能逐项声明当前原子指标实际读取的字段，不能重复或推断表达式路径")
        seen.add(path)
        if scoring.get("type") != "composite_boolean":
            expected = "boolean" if definition.get("data_type") == "boolean" else "numeric"
            if binding.data_type != expected:
                raise ValueError("筛查输入合同类型必须与原子指标类型一致")
        entry = binding.model_dump()
        validated_input_contract(entry)
        result.append(entry)
    return result
