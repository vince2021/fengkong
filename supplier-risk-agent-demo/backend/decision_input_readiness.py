"""Read-only diagnostics for the scoring inputs of a resolved asset graph.

This is not a rating, a data-source verification, or a rule-coverage certificate.
No values are imputed or changed by this module.
"""
from __future__ import annotations

from math import isfinite

from backend.repository import content_hash
from backend.decision_input_contract import describe_model_input, INPUT_CONTRACT_VERSION
from rating.governed_scorecard import evaluate_scorecard_indicator
from rating.scorecard_input import ScorecardInputError, scorecard_input_type
from rating.rules import get_field_value
from rating.generic_input_validation import LEGACY_FIELDS


# Keep the engine's default-valued inputs visible: a default is not observed data.
TECH_NUMBERS = """software_copyright_count invention_patent_count pct_patent_count
utility_model_patent_count other_vc_count previous_startup_count entrepreneurship_years
top_two_natural_person_shareholding_ratio rd_expense_revenue_ratio_3y annual_income_tax_paid
bank_credit_count core_team_shareholding_ratio rd_staff_ratio main_business_revenue
latest_net_assets revenue_growth_rate asset_liability_ratio gross_margin
cash_reserve_to_three_expenses rd_expense_revenue_ratio_current""".split()
TECH_BOOLEANS = """known_vc_invested government_guidance_fund_invested industrial_investor_invested
broker_investor_invested famous_company_order strategic_bank_customer_order government_procurement_order
industry_leader_order aa_minus_customer_order government_industrial_space_support
continuous_government_subsidy_or_reward government_subsidy_or_reward controller_top500_experience
applicant_or_team_industry_expert shareholding_directors_no_exit_3y audited_financial_report
high_level_talent_shareholder top_two_credit_banks_include_major_bank controller_changed_3y
environmental_penalty_2y cfda_new_drug_rd_enterprise gba_registration""".split()


def _lookup(data: dict, path: str) -> tuple[bool, object]:
    cursor = data
    for part in path.split("."):
        if not isinstance(cursor, dict) or part not in cursor:
            return False, None
        cursor = cursor[part]
    return True, cursor


def _valid(value: object, kind: str, numeric_coercion: bool = False) -> bool:
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "string":
        return isinstance(value, str) and bool(value.strip())
    if kind == "object":
        return isinstance(value, dict) and bool(value)
    if isinstance(value, bool) or not isinstance(value, (int, float, str) if numeric_coercion else (int, float)):
        return False
    try:
        return isfinite(float(value))
    except (ValueError, TypeError, OverflowError):
        return False


def assess_decision_input(counterparty: dict, assets: dict) -> dict:
    config = assets["model"]["config"]
    rows: list[dict] = []

    def add(path: str, kind: str, required: bool = True, policy: str = "required", *, null_missing: bool = True, coerce: bool = False) -> dict:
        present, value = _lookup(counterparty, path)
        missing = not present or (null_missing and value is None)
        status = "missing" if missing else "available" if _valid(value, kind, coerce) else "invalid"
        row = {
            "field_path": path, "expected_type": kind, "required": required,
            "status": status, "missing_policy": policy,
            "blocking": status == "invalid" or (missing and required),
            "reason": "FIELD_REQUIRED" if missing and required else "MISSING_POLICY_APPLIES" if missing else "FIELD_TYPE_INVALID" if status == "invalid" else None,
        }
        rows.append(row)
        return row

    for path in ("id", "name", "counterparty_type"):
        add(path, "string")
    # apply_strategy_mapping consumes this as a number; absent means zero, null does not.
    add("requested_limit", "number", False, "default_zero", null_missing=False)
    binding = config.get("scorecard_binding")
    model_kind = config.get("scorecard_type") or "legacy_generic"
    if binding:
        model_kind = "governed_scorecard"
        for item in binding["config"]["indicators"]:
            path = item["field_path"]
            value = get_field_value(counterparty, path)
            allows_missing = any(row["kind"] == "missing" for row in item["bins"])
            row = {
                "field_path": path, "indicator_code": item["indicator_code"],
                "indicator_version": item.get("indicator_version"),
                "expected_type": scorecard_input_type(item), "required": not allows_missing,
                "missing_policy": "configured_missing_bin" if allows_missing else "required",
                "status": "missing" if value is None else "available", "blocking": False, "reason": None,
            }
            try:
                # Shared with execution, including category and boundary matching.
                evaluate_scorecard_indicator(counterparty, item)
                if value is None:
                    row["reason"] = "MISSING_POLICY_APPLIES"
            except ScorecardInputError as exc:
                row.update(status="missing" if value is None else "invalid", blocking=True,
                           reason=exc.issue["reason"])
            except (ValueError, TypeError, OverflowError):
                row.update(status="missing" if value is None else "invalid", blocking=True,
                           reason="FIELD_REQUIRED" if value is None else "NO_MATCHING_BIN")
            rows.append(row)
    elif model_kind == "corporate_credit_v2":
        for dimension_key, dimension in config["indicator_model"]["dimensions"].items():
            for group in dimension["groups"]:
                for item in group["indicators"]:
                    scoring_kind = item["scoring"]["type"]
                    kind = "boolean" if scoring_kind == "boolean" else "string" if scoring_kind == "categorical" else "number"
                    row = add(item["path"], kind, False, "neutral_50_and_completeness_review", coerce=True)
                    if dimension_key == "transaction_behavior" and not get_field_value(counterparty, "data_quality.internal_transaction_complete"):
                        row.update(status="unavailable", blocking=False, reason="TRANSACTION_DATA_INCOMPLETE")
        add("internal.order_amount_12m", "number", False, "default_zero", coerce=True)
        add("data_quality.internal_transaction_complete", "boolean", False, "transaction_indicators_unavailable")
    elif model_kind == "tech_enterprise_basic":
        add("tech_enterprise", "object")
        add("external.established_years", "number", False, "default_zero", null_missing=False)
        for key in TECH_NUMBERS:
            add(f"tech_enterprise.{key}", "number", False, "engine_default_not_observed", null_missing=False)
        for key in TECH_BOOLEANS:
            add(f"tech_enterprise.{key}", "boolean", False, "engine_default_not_observed", null_missing=False)
        for key in ("controller_education_level", "specialized_new_enterprise_level"):
            add(f"tech_enterprise.{key}", "string", False, "engine_default_not_observed", null_missing=False)
    else:
        for section, fields in LEGACY_FIELDS.items():
            for field, kind in fields.items():
                add(f"{section}.{field}", kind)

    for row in rows:
        row["field_contract"] = describe_model_input(row, config)
        if row.get("indicator_code") and binding:
            row["configuration_asset"] = {"asset_type": "scorecard", "asset_code": binding.get("code"),
                "version": binding.get("version"), "config_hash": binding.get("config_hash"),
                "source_scope": binding.get("source_scope")}
        else:
            model = assets["model"]
            row["configuration_asset"] = {"asset_type": "model", "asset_code": model.get("key"),
                "version": model.get("version"), "config_hash": model.get("config_hash"),
                "source_scope": model.get("source_scope")}
    blocking = [row for row in rows if row["blocking"]]
    degraded = [row for row in rows if not row["blocking"] and row["status"] != "available"]
    payload = {
        "schema_version": "decision-model-input-readiness-v1",
        "scope": "scoring_inputs_only", "read_only": True,
        "input_contract_version": INPUT_CONTRACT_VERSION,
        "model_kind": model_kind, "input_hash": content_hash(counterparty),
        "asset_resolution_hash": assets["resolution_hash"],
        "runtime_config_hash": assets["model"]["runtime_config_hash"],
        "status": "blocked" if blocking else "ready_with_degradation" if degraded else "ready",
        "ready_for_scoring": not blocking, "total_count": len(rows),
        "available_count": sum(row["status"] == "available" for row in rows),
        "coverage_rate": round(sum(row["status"] == "available" for row in rows) / len(rows), 4),
        "blocking_fields": sorted({row["field_path"] for row in blocking}),
        "degraded_fields": sorted({row["field_path"] for row in degraded}),
        "fields": rows,
        "limitations": [
            "仅检查评分和基础额度输入，不替代规则表达式与外部指标覆盖检查",
            "可计算不代表准入、授信审批或客户数据来源真实性已通过",
            "字段合同说明当前模型口径，不自动换算单位或验证客户字段定义；未知口径须经客户确认",
            "预检按目录固定版本解析，不创建灰度路由；实际执行再次检查最终路由资产",
        ],
    }
    return {**payload, "readiness_hash": content_hash(payload)}


def compare_model_input_readiness(before: dict, after: dict) -> dict:
    """Compare diagnostics on a single resolved asset graph, never scores or approvals."""
    fixed = ("input_contract_version", "runtime_config_hash", "asset_resolution_hash", "model_kind")
    if any(before[key] != after[key] for key in fixed):
        raise ValueError("Input diagnostics must use the same resolved assets and contract")
    def indexed(report: dict) -> dict:
        # A model may consume the same source in several indicator positions.
        return {(field["field_path"], field.get("indicator_code"), index): field for index, field in enumerate(report["fields"])}
    original, candidate = indexed(before), indexed(after)
    if original.keys() != candidate.keys():
        raise ValueError("Input diagnostics must contain the same model fields")
    def summary(report: dict) -> dict:
        return {**{key: report[key] for key in ("status", "total_count", "available_count", "coverage_rate", "ready_for_scoring", "input_hash", "readiness_hash")},
            "blocking_count": len(report["blocking_fields"]), "degraded_count": len(report["degraded_fields"])}
    changes = []
    for key, previous in original.items():
        current = candidate[key]
        if any(previous.get(name) != current.get(name) for name in ("status", "blocking", "reason")):
            changes.append({"field_path": key[0], "indicator_code": key[1], "field_index": key[2],
                "label": current["field_contract"]["label"],
                "before": {name: previous.get(name) for name in ("status", "blocking", "reason")},
                "after": {name: current.get(name) for name in ("status", "blocking", "reason")}})
    payload = {
        "schema_version": "decision-model-input-comparison-v1", "scope": "scoring_inputs_only", "read_only": True,
        **{key: before[key] for key in fixed}, "before": summary(before), "after": summary(after),
        "available_delta": after["available_count"] - before["available_count"],
        "coverage_delta_percentage_points": round((after["coverage_rate"] - before["coverage_rate"]) * 100, 2),
        "resolved_blocking_fields": sorted(set(before["blocking_fields"]) - set(after["blocking_fields"])),
        "new_blocking_fields": sorted(set(after["blocking_fields"]) - set(before["blocking_fields"])),
        "field_changes": changes,
        "limitations": ["只对比同一固定资产下的评分输入诊断，不执行评分、规则或筛查。",
            "合并后是尚未提交的草稿；来源质量仍须统一导入预检、提交和正式决策重新核验。",
            "覆盖提升不等于评分提高、模型有效性通过或授信批准。"],
    }
    return {**payload, "comparison_hash": content_hash(payload)}
