"""One supply dictionary shared by templates and controlled supplementation."""
from __future__ import annotations

from copy import deepcopy

from backend.repository import content_hash


def build_supply_contract(readiness: dict, screening: dict) -> dict:
    rows = []
    by_path = {}
    for scope, fields in (("scoring", readiness["fields"]), ("screening", screening.get("input_fields", []))):
        for field in fields:
            contract = field.get("field_contract")
            kind = (contract or {}).get("input_type") or field["expected_type"]
            semantics = (kind, (contract or {}).get("source_kind") or ("raw" if (contract or {}).get("import_target") else None),
                (contract or {}).get("value_scale"), (contract or {}).get("unit"), (contract or {}).get("import_target"))
            path = field["field_path"]
            ref = {"scope": scope, "indicator_code": field.get("indicator_code"), "input_type": kind,
                "indicator_version": field.get("indicator_version"), "field_contract": deepcopy(contract),
                "configuration_asset": deepcopy(field.get("configuration_asset"))}
            if path in by_path:
                row, previous = by_path[path]
                row["references"].append(ref)
                row["required"] = row["required"] or (scope == "scoring" and field["required"])
                if scope not in row["scopes"]:
                    row["scopes"].append(scope)
                # Undeclared screening inputs cannot silently inherit a scoring unit.
                if semantics != previous:
                    row["exclusion_reason"] = "同一字段的评分或筛查引用存在类型、尺度、单位、来源或映射冲突，须修订配置后重新预检"
                    for index, dimension in enumerate(("input_type", "source_kind", "value_scale", "unit", "import_target")):
                        if semantics[index] != previous[index] and dimension not in row["conflict_dimensions"]:
                            row["conflict_dimensions"].append(dimension)
                continue
            row = {"field_path": path, "expected_type": kind,
                "required": scope == "scoring" and field["required"], "field_contract": deepcopy(contract),
                "scopes": [scope], "references": [ref], "conflict_dimensions": [],
                "exclusion_reason": None if contract and contract.get("import_target") else "未声明可用的原始资料导入合同；派生或外部服务字段由相应计算链或服务提供"}
            rows.append(row)
            by_path[path] = (row, semantics)
    payload = {"schema_version": "decision-supply-contract-v1", "read_only": True,
        "asset_resolution_hash": readiness["asset_resolution_hash"], "fields": rows,
        "limitations": ["仅合并已解析的评分与直接筛查输入合同，不推断规则表达式或派生量路径。",
            "冲突字段不生成供数映射；不改变评分覆盖率或筛查诊断政策。"]}
    return {**payload, "contract_hash": content_hash(payload)}
