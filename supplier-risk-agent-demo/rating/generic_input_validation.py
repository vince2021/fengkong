"""Native generic scorecard inputs, shared by diagnostics and execution."""
from __future__ import annotations

from math import isfinite


LEGACY_FIELDS = {
    "external": {
        "registration_status": "string", "dishonesty_count": "number",
        "major_litigation_amount": "number", "operating_abnormal_count": "number",
        "admin_penalty_count": "number", "equity_freeze_count": "number",
        "tax_credit_level": "string", "related_party_high_risk": "boolean",
        "established_years": "number",
    },
    "internal": {
        "cooperation_years": "number", "delivery_delay_count": "number",
        "contract_dispute_count": "number", "quality_issue_count": "number",
        "return_rate": "number", "invoice_match_rate": "number",
        "delivery_fulfillment_rate": "number",
    },
    "financial": {
        "bad_debt_flag": "boolean", "overdue_rate": "number",
        "avg_collection_days": "number", "limit_utilization_rate": "number",
    },
}


def generic_input_errors(counterparty: dict) -> list[dict]:
    errors = []

    def check(path: str, kind: str, *, required: bool = True, null_missing: bool = True):
        cursor = counterparty
        present = True
        for part in path.split("."):
            if not isinstance(cursor, dict) or part not in cursor:
                present = False; cursor = None; break
            cursor = cursor[part]
        if not present or cursor is None and null_missing:
            if required: errors.append({"field_path": path, "expected_type": kind, "reason": "FIELD_REQUIRED"})
            return
        if kind == "boolean":
            valid = isinstance(cursor, bool)
        elif kind == "string":
            valid = isinstance(cursor, str) and bool(cursor.strip())
        else:
            valid = isinstance(cursor, (int, float)) and not isinstance(cursor, bool)
            try:
                valid = valid and isfinite(cursor)
            except OverflowError:
                valid = False
        if not valid: errors.append({"field_path": path, "expected_type": kind, "reason": "FIELD_TYPE_INVALID"})

    for path in ("id", "name", "counterparty_type"):
        check(path, "string")
    check("requested_limit", "number", required=False, null_missing=False)
    for section, fields in LEGACY_FIELDS.items():
        for field, kind in fields.items():
            check(f"{section}.{field}", kind)
    return errors


def generic_input_failure(counterparty: dict) -> dict | None:
    errors = generic_input_errors(counterparty)
    if not errors:
        return None
    reasons = {"FIELD_REQUIRED": "缺少必需值", "FIELD_TYPE_INVALID": "实际值类型或有限性不正确"}
    return {"ok": False, "error_code": "RATING_INPUT_INVALID", "input_errors": errors,
        "error": "通用评分输入无效：" + "；".join(f"{row['field_path']}（{reasons[row['reason']]}）" for row in errors[:5]),
        "counterparty_id": counterparty.get("id")}
