"""Static rule dependencies: availability is not evaluation or risk clearance."""
from __future__ import annotations

from math import isfinite

from backend.repository import content_hash
from rating.expression_engine import ExpressionSecurityError, ExpressionSyntaxError, expression_dependencies


def _flatten_with_paths(data: dict, prefix: tuple[str, ...] = ()) -> dict[str, list[tuple[str, object]]]:
    result: dict[str, list[tuple[str, object]]] = {}
    for key, value in data.items():
        path = (*prefix, str(key))
        if isinstance(value, dict):
            entries = _flatten_with_paths(value, path)
        else:
            entries = {"_".join(path): [(".".join(path), value)]}
        for name, entries_for_name in entries.items():
            result.setdefault(name, []).extend(entries_for_name)
    return result


def assess_rule_inputs(counterparty: dict, assets: dict) -> dict:
    # Match _build_rule_context reserved namespaces; never accept caller-supplied
    # scoring or screening results as a checked runtime input.
    data = {key: value for key, value in counterparty.items() if key not in {"config", "current_result", "indicator_screening"}}
    data["config"] = assets["model"]["config"]
    flat = _flatten_with_paths(data)
    rules = {item["code"]: item["definition"] for item in assets["rules"]}
    rule_sets = {item["code"]: item["definition"] for item in assets["rule_sets"]}
    stages = assets["pipeline"]["definition"].get("stages_json") or []
    rows: list[dict] = []
    providers: set[str] = set()
    skipped_disabled = 0
    for index, stage in enumerate(stages):
        stage_type = stage.get("stage_type")
        if stage_type == "scoring":
            providers.add("current_result")
        if stage_type == "risk_screening":
            providers.add("indicator_screening")
        if stage_type not in {"strong_rules", "risk_screening", "strategy_mapping", "admission"}:
            continue
        set_code = stage.get("rule_set_code")
        if not set_code:
            continue
        for code in rule_sets.get(set_code, {}).get("rule_codes", []):
            rule = rules.get(code)
            if rule is None:
                rows.append({"stage_index": index, "stage_type": stage_type, "rule_set_code": set_code,
                             "rule_code": code, "condition_index": None, "dependencies": [], "status": "definition_missing"})
                continue
            if not rule.get("enabled", True):
                skipped_disabled += 1
                continue
            for condition_index, condition in enumerate(rule.get("conditions_json") or []):
                row = {
                    "stage_index": index, "stage_type": stage_type, "rule_set_code": set_code,
                    "rule_code": code, "condition_index": condition_index, "label": condition.get("label", ""),
                    "expression": condition.get("expression", ""), "dependencies": [], "status": "inputs_available",
                }
                try:
                    names = expression_dependencies(row["expression"])
                except (ExpressionSecurityError, ExpressionSyntaxError, TypeError, ValueError):
                    row["status"] = "expression_invalid"
                    rows.append(row)
                    continue
                for name in names:
                    source = "input"
                    status = "missing"
                    paths = []
                    provider = None
                    if name == "current_result" or name.startswith("current_result_"):
                        source, provider = "runtime", "current_result"
                    elif name == "indicator_screening" or name.startswith("indicator_screening_"):
                        source, provider = "runtime", "indicator_screening"
                    elif name == "config" or name.startswith("config_"):
                        source = "config"
                    if provider:
                        status = "deferred" if provider in providers else "provider_missing"
                    else:
                        entries = flat.get(name, [])
                        paths = sorted({path for path, _ in entries})
                        if len(entries) > 1:
                            status = "ambiguous"
                        elif entries:
                            value = entries[0][1]
                            status = "missing" if value is None else "invalid" if isinstance(value, float) and not isfinite(value) else "available"
                    row["dependencies"].append({
                        "input_name": name, "source": source, "field_paths": paths,
                        "status": status, "provider": provider,
                    })
                if any(item["status"] in {"missing", "invalid", "ambiguous", "provider_missing"} for item in row["dependencies"]):
                    row["status"] = "attention_required"
                elif any(item["status"] == "deferred" for item in row["dependencies"]):
                    row["status"] = "runtime_pending"
                rows.append(row)
    dependencies = [dependency for row in rows for dependency in row["dependencies"]]
    static_names = sorted({item["input_name"] for item in dependencies if item["source"] != "runtime"})
    missing_names = sorted({item["input_name"] for item in dependencies if item["status"] == "missing"})
    issue_names = sorted({item["input_name"] for item in dependencies if item["status"] in {"missing", "invalid", "ambiguous", "provider_missing"}})
    static_available = len({item["input_name"] for item in dependencies if item["source"] != "runtime" and item["status"] == "available"})
    payload = {
        "schema_version": "decision-rule-input-readiness-v1", "scope": "static_rule_dependencies",
        "read_only": True, "enforcement": "diagnostic_only",
        "input_hash": content_hash(counterparty), "asset_resolution_hash": assets["resolution_hash"],
        "status": "attention_required" if issue_names or any(row["status"] in {"expression_invalid", "definition_missing"} for row in rows) else "runtime_pending" if any(row["status"] == "runtime_pending" for row in rows) else "inputs_available",
        "condition_count": len(rows), "skipped_disabled_count": skipped_disabled,
        "static_dependency_count": len(static_names), "static_available_count": static_available,
        "static_coverage_rate": round(static_available / len(static_names), 4) if static_names else None,
        "missing_input_names": missing_names, "issue_input_names": issue_names,
        "runtime_pending_count": sum(row["status"] == "runtime_pending" for row in rows),
        "conditions": rows,
        "limitations": [
            "静态检查不求值表达式，不判定规则命中或风险不存在，也不承诺运行时类型与算术有效",
            "缺失名称使用规则引擎的扁平变量名；无法唯一还原点路径时不猜测字段映射",
            "current_result 与 indicator_screening 必须由相应阶段产生，调用方同名输入不计为已验证",
            "风险筛查指标原始依赖与目录版本尚未纳入此诊断；运行时派生字段保留待检查",
        ],
    }
    return {**payload, "readiness_hash": content_hash(payload)}
