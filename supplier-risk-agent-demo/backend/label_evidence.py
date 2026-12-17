"""Shared label provenance contract for replay and tenant outcome evidence."""
from __future__ import annotations

from datetime import date, datetime
from copy import deepcopy


LABEL_EVIDENCE_SCHEMA_VERSION = "label-evidence-v1"
LABEL_PROVENANCES = frozenset({
    "customer_confirmed", "customer_system", "internal_derived", "synthetic", "unknown",
})
CUSTOMER_LABEL_PROVENANCES = frozenset({"customer_confirmed", "customer_system"})


def _as_date(value, field: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
    except (TypeError, ValueError) as exc:
        raise ValueError(f"标签证据{field}格式无效") from exc


def normalize_label_evidence(
    value: dict | None,
    *,
    as_of: date | datetime | str | None = None,
    data_classification: str | None = None,
) -> dict | None:
    """Normalize and validate provenance without inferring customer truth."""
    if value in (None, {}):
        return None
    if not isinstance(value, dict):
        raise ValueError("标签证据必须是对象")
    evidence = deepcopy(value)
    if evidence.get("schema_version", LABEL_EVIDENCE_SCHEMA_VERSION) != LABEL_EVIDENCE_SCHEMA_VERSION:
        raise ValueError("标签证据版本不受支持")
    provenance = evidence.get("provenance")
    if provenance not in LABEL_PROVENANCES:
        raise ValueError("标签证据来源类型无效")
    source_reference = str(evidence.get("source_reference") or "").strip()
    event_definition_reference = str(evidence.get("event_definition_reference") or "").strip()
    if len(source_reference) < 3:
        raise ValueError("标签证据缺少来源引用")
    if len(event_definition_reference) < 3:
        raise ValueError("标签证据缺少事件定义引用")
    generated_at = _as_date(evidence.get("generated_at"), "生成时间")
    if as_of is not None and generated_at > _as_date(as_of, "快照时间截面"):
        raise ValueError("标签证据生成时间不能晚于数据集时间截面")
    confirmed_at = evidence.get("confirmed_at")
    confirmed_by = str(evidence.get("confirmed_by") or "").strip()
    if provenance == "customer_confirmed":
        if confirmed_at in (None, "") or len(confirmed_by) < 2:
            raise ValueError("客户确认标签必须同时提供确认时间和确认人")
        confirmed_date = _as_date(confirmed_at, "确认时间")
        if as_of is not None and confirmed_date > _as_date(as_of, "快照时间截面"):
            raise ValueError("标签确认时间不能晚于数据集时间截面")
        evidence["confirmed_at"] = confirmed_date.isoformat()
        evidence["confirmed_by"] = confirmed_by
    elif confirmed_at not in (None, "") or confirmed_by:
        raise ValueError("只有 customer_confirmed 标签允许填写确认人和确认时间")
    if data_classification == "synthetic" and provenance != "synthetic":
        raise ValueError("合成数据只能声明 synthetic 标签来源")
    if data_classification == "deidentified" and provenance == "synthetic":
        raise ValueError("已脱敏客户数据不能声明 synthetic 标签来源")
    evidence.update({
        "schema_version": LABEL_EVIDENCE_SCHEMA_VERSION,
        "provenance": provenance,
        "source_reference": source_reference,
        "generated_at": generated_at.isoformat(),
        "event_definition_reference": event_definition_reference,
    })
    return evidence


def label_evidence_provenance(value: dict | None) -> str:
    return str((value or {}).get("provenance") or "missing")


def is_customer_label_evidence(value: dict | None) -> bool:
    return label_evidence_provenance(value) in CUSTOMER_LABEL_PROVENANCES
