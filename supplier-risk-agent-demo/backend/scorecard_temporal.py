"""Check declared cohort calendar dates; never infer them from outcome dates."""
from datetime import date
import re

from rating.rules import get_field_value


def cohort_time_evidence(snapshots: dict, eligible_splits: dict, field: str | None) -> dict:
    field = field.strip() if isinstance(field, str) else ""
    splits = {}
    for split, snapshot in snapshots.items():
        if snapshot is None:
            splits[split] = None
            continue
        dates = []
        invalid = 0
        for row in eligible_splits[split]:
            value = get_field_value(row["sample"], field) if field else None
            try:
                if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                    raise ValueError("calendar date required")
                day = date.fromisoformat(value)
                # The sample cannot enter the cohort after its frozen cutoff.
                if day > date.fromisoformat(str(snapshot["as_of_date"])[:10]):
                    raise ValueError("cohort after snapshot")
                dates.append(day)
            except (ValueError, TypeError):
                invalid += 1
        splits[split] = {"eligible_count": len(eligible_splits[split]), "valid_date_count": len(dates),
                         "invalid_date_count": invalid,
                         "min_date": min(dates).isoformat() if dates else None,
                         "max_date": max(dates).isoformat() if dates else None}
    oot = splits.get("oot")
    baseline = [splits[key] for key in ("training", "validation") if splits.get(key) is not None]
    complete = bool(field and oot and baseline and all(
        row["eligible_count"] > 0 and row["invalid_date_count"] == 0 for row in [*baseline, oot]))
    latest = max(row["max_date"] for row in baseline) if complete else None
    ordered = bool(complete and oot["min_date"] > latest)
    status = "not_configured" if oot is None else "verified" if ordered else "overlap_or_not_later" if complete else "unverifiable"
    return {"schema_version": "scorecard-cohort-time-v1", "cohort_date_field": field or None,
            "status": status, "passed": ordered, "splits": splits, "baseline_max_date": latest,
            "rule": "oot_min_strictly_after_training_and_validation_max",
            "scope": "eligible_labeled_samples_declared_calendar_dates",
            "limitations": ["仅核验声明的入组日期顺序，不证明来源真实性或特征在决策时已可获取",
                            "标签观察日期与快照截面不能替代样本入组日期；其他样本覆盖门禁仍独立生效"]}
