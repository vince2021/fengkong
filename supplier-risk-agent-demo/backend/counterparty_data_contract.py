"""Versioned data contract and quality evidence for counterparty imports."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from typing import Any

from backend.repository import content_hash


CONTRACT_VERSION = "counterparty-master-v1"
QUALITY_REPORT_VERSION = "counterparty-import-quality-v2"
REQUIRED_TARGETS = ("counterparty_id", "credit_code", "name", "counterparty_type")

CONTRACT_FIELDS: tuple[dict[str, Any], ...] = (
    {"target_field": "counterparty_id", "label": "客商编号", "data_type": "string", "required": True, "unit": None, "enum_values": [], "purpose": "租户内稳定且唯一的业务主体编号"},
    {"target_field": "credit_code", "label": "统一社会信用代码", "data_type": "string", "required": True, "unit": None, "enum_values": [], "purpose": "主体身份去重与企业证据关联"},
    {"target_field": "name", "label": "企业名称", "data_type": "string", "required": True, "unit": None, "enum_values": [], "purpose": "评级、审批和报告展示名称"},
    {"target_field": "counterparty_type", "label": "客商类型", "data_type": "enum", "required": True, "unit": None, "enum_values": ["supplier", "customer"], "purpose": "区分供应商和客户的模型及规则路径"},
    {"target_field": "industry", "label": "行业", "data_type": "string", "required": False, "unit": None, "enum_values": [], "purpose": "行业模型、阈值和同业分群"},
    {"target_field": "cooperation_status", "label": "合作状态", "data_type": "string", "required": False, "unit": None, "enum_values": [], "purpose": "准入及存量合作状态判断"},
    {"target_field": "is_key_counterparty", "label": "重点客商", "data_type": "boolean", "required": False, "unit": None, "enum_values": [], "purpose": "重点主体差异化治理"},
    {"target_field": "requested_limit", "label": "申请额度", "data_type": "number", "required": False, "unit": "CNY_yuan", "enum_values": [], "purpose": "授信额度建议的申请口径，必须按元提供"},
    {"target_field": "current_limit", "label": "当前额度", "data_type": "number", "required": False, "unit": "CNY_yuan", "enum_values": [], "purpose": "当前已批额度及敞口控制口径，必须按元提供"},
    {"target_field": "current_payment_term_days", "label": "当前账期", "data_type": "integer", "required": False, "unit": "day", "enum_values": [], "purpose": "现行账期天数，用于账期建议与偏差分析"},
    {"target_field": "current_rating", "label": "当前评级", "data_type": "string", "required": False, "unit": None, "enum_values": [], "purpose": "存量评级迁移与迁徙分析"},
    {"target_field": "current_segment", "label": "当前分群", "data_type": "string", "required": False, "unit": None, "enum_values": [], "purpose": "客户自定义分群与策略路由"},
    {"target_field": "external", "label": "外部信息", "data_type": "object", "required": False, "unit": None, "enum_values": [], "purpose": "工商、司法、舆情等外部指标原始字段"},
    {"target_field": "internal", "label": "内部行为", "data_type": "object", "required": False, "unit": None, "enum_values": [], "purpose": "交易、履约、回款等内部指标原始字段"},
    {"target_field": "financial", "label": "财务信息", "data_type": "object", "required": False, "unit": None, "enum_values": [], "purpose": "财务报表和衍生指标原始字段"},
    {"target_field": "extensions", "label": "扩展字段", "data_type": "object", "required": False, "unit": None, "enum_values": [], "purpose": "暂未标准化但需要保留和追溯的客户字段"},
)


def contract_catalog(*, max_rows: int, max_bytes: int) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema_version": "counterparty-import-contract-v1",
        "contract_version": CONTRACT_VERSION,
        "file_formats": ["json", "csv"],
        "max_rows": max_rows,
        "max_bytes": max_bytes,
        "commit_mode": "atomic_all_or_nothing",
        "unknown_field_policy": "preserve_as_extension",
        "quality_gate": {"max_invalid_rate": 0, "required_value_coverage_rate": 1},
        "fields": deepcopy(CONTRACT_FIELDS),
    }
    payload["contract_hash"] = content_hash(payload)
    return payload


def build_quality_report(
    *,
    raw_rows: list[dict[str, Any]],
    normalized_rows: list[dict[str, Any]],
    receipts: list[dict[str, Any]],
    mapping: dict[str, str],
) -> dict[str, Any]:
    total = len(receipts)
    source_fields = sorted({str(key) for row in raw_rows for key in row})
    mapped_sources = set(mapping)
    mapped_targets = {"counterparty_id" if target == "id" else target for target in mapping.values()}
    direct_targets: set[str] = set()
    for field in CONTRACT_FIELDS:
        target = field["target_field"]
        if target == "counterparty_id" and any("counterparty_id" in row or "id" in row for row in raw_rows):
            direct_targets.add(target)
        elif any(target in row for row in raw_rows):
            direct_targets.add(target)
    mapped_targets.update(direct_targets)
    recognized_sources = mapped_sources | {field["target_field"] for field in CONTRACT_FIELDS} | {"id"}
    unmapped_source_fields = sorted(set(source_fields) - recognized_sources)

    source_paths_by_target: dict[str, list[str]] = {}
    for source, target in mapping.items():
        canonical_target = "counterparty_id" if target == "id" else target
        source_paths_by_target.setdefault(canonical_target.split(".", 1)[0], []).append(source)
    for target in direct_targets:
        if target == "counterparty_id":
            source_paths_by_target.setdefault(target, []).extend(
                source for source in ("counterparty_id", "id") if source in source_fields
            )
        else:
            source_paths_by_target.setdefault(target, []).append(target)

    field_metrics: list[dict[str, Any]] = []
    required_populated = 0
    for spec in CONTRACT_FIELDS:
        target = spec["target_field"]
        if spec["required"]:
            # Required coverage represents values that survived normalization and validation.
            populated = sum(_present(row.get(target)) for row in normalized_rows if row)
        else:
            # Optional coverage represents customer-provided source values. Model defaults
            # must never be presented as evidence that the customer supplied a field.
            source_paths = source_paths_by_target.get(target, [])
            populated = sum(
                any(found and _present(value) for source in source_paths for value, found in [_read_path(row, source)])
                for row in raw_rows
            )
        missing = max(total - populated, 0)
        if spec["required"]:
            required_populated += populated
        detected = sorted({
            _type_name(value)
            for row in raw_rows
            for source in source_paths_by_target.get(target, [])
            for value, found in [_read_path(row, source)]
            if found
        })
        field_metrics.append({
            **deepcopy(spec),
            "source_fields": sorted(set(source_paths_by_target.get(target, []))),
            "populated_rows": populated,
            "missing_rows": missing,
            "completeness_rate": round(populated / total, 4) if total else 0,
            "detected_source_types": detected,
        })

    issue_counts: Counter[tuple[str, str, str, str]] = Counter()
    for receipt in receipts:
        for issue in receipt.get("errors") or []:
            issue_counts[("error", str(issue.get("field") or "row"), str(issue.get("code") or "UNKNOWN"), str(issue.get("message") or ""))] += 1
        for issue in receipt.get("warnings") or []:
            issue_counts[("warning", str(issue.get("field") or "row"), str(issue.get("code") or "UNKNOWN"), str(issue.get("message") or ""))] += 1
    issues = [
        {"severity": severity, "field": field, "code": code, "message": message, "count": count}
        for (severity, field, code, message), count in sorted(issue_counts.items())
    ]
    invalid_rows = sum(bool(receipt.get("errors")) for receipt in receipts)
    required_cell_count = total * len(REQUIRED_TARGETS)
    required_value_coverage = round(required_populated / required_cell_count, 4) if required_cell_count else 0
    mapped_required = len(set(REQUIRED_TARGETS).intersection(mapped_targets))
    report: dict[str, Any] = {
        "schema_version": QUALITY_REPORT_VERSION,
        "contract_version": CONTRACT_VERSION,
        "status": "passed" if invalid_rows == 0 and mapped_required == len(REQUIRED_TARGETS) else "blocked",
        "mapping_hash": content_hash(mapping),
        "total_rows": total,
        "valid_rows": total - invalid_rows,
        "invalid_rows": invalid_rows,
        "invalid_rate": round(invalid_rows / total, 4) if total else 0,
        "required_field_count": len(REQUIRED_TARGETS),
        "mapped_required_count": mapped_required,
        "required_mapping_coverage_rate": round(mapped_required / len(REQUIRED_TARGETS), 4),
        "required_value_coverage_rate": required_value_coverage,
        "source_fields": source_fields,
        "mapped_targets": sorted(mapped_targets),
        "unmapped_source_fields": unmapped_source_fields,
        "field_metrics": field_metrics,
        "issues": issues,
        "gate": {
            "max_invalid_rate": 0,
            "required_value_coverage_rate": 1,
            "passed": invalid_rows == 0 and required_value_coverage == 1,
        },
    }
    report["report_hash"] = content_hash(report)
    return report


def _present(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, str):
        return int(bool(value.strip()))
    if isinstance(value, (dict, list, tuple, set)):
        return int(bool(value))
    return 1


def _type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    return type(value).__name__


def _read_path(source: dict[str, Any], path: str) -> tuple[Any, bool]:
    current: Any = source
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None, False
        current = current[part]
    return current, True
