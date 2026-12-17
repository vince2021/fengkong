"""Run an unlabeled supplier replay without releasing the demo candidate."""
from __future__ import annotations

from scripts.sales_demo_scorecard import CODE, MAKER, ROOT, _json

CHALLENGER = "DEMO-SUPPLIER-CHALLENGER-V1"
DATASET = "DEMO-SUPPLIER-REPLAY-V1"
REASON = "本机合成演示：比较已生效模型与供应商评分卡候选，不申请发布"
REPLAY = "/api/v1/rule-center/governance"
MODELS = "/api/v1/model-governance/changes"
SAMPLE_IDS = ("cp_manufacturing_supplier_001", "cp_supplier_mid_001", "cp_supplier_reject_001")


def _existing(items, key, value):
    matches = [row for row in items if row.get(key) == value]
    if len(matches) > 1:
        raise RuntimeError("演示记录存在重复项，请使用新的隔离演示库")
    return matches[0] if matches else None


def prepare_challenger_demo(client, counterparties, pinned_assets, scorecard_demo):
    active = _json(client.get("/api/v1/models/general", headers=MAKER))
    if active["version"] != pinned_assets["model_version"] or active.get("scorecard_binding"):
        raise RuntimeError("演示要求保持原有生效模型")
    asset = _existing(_json(client.get(f"{ROOT}/scorecards", headers=MAKER)), "code", CODE)
    draft = _existing(_json(client.get(MODELS, headers=MAKER)), "candidate_version", CHALLENGER)
    if draft is None:
        fields = ("weights", "thresholds", "strong_rules", "strategy_mapping", "risk_screening_policy")
        draft = _json(client.post(MODELS, headers=MAKER, json={
            **{key: active[key] for key in fields},
            "template_key": "general", "candidate_version": CHALLENGER, "change_reason": REASON,
            "indicator_selection": [
                {"indicator_id": item["id"], "weight": item["model_weight"], "enabled": item["enabled"]}
                for item in active["indicator_selection"]
            ],
            "scorecard_id": asset["id"],
        }), 201)
    binding = draft["config"].get("scorecard_binding") or {}
    if (draft["status"] != "draft" or draft["base_version"] != active["version"]
        or binding.get("scorecard_asset_id") != asset["id"] or binding.get("config_hash") != asset["config_hash"]
        or draft["change_reason"] != REASON):
        raise RuntimeError("评分卡候选偏离演示契约")

    datasets = f"{REPLAY}/replay-datasets"
    dataset = _existing(_json(client.get(datasets, headers=MAKER)), "code", DATASET)
    if dataset is None:
        dataset = _json(client.post(datasets, headers=MAKER, json={
            "code": DATASET, "name": "制造业供应商三条黄金路径（合成无标签）", "description": REASON,
        }), 201)
    url = f"{datasets}/{dataset['id']}/snapshots"
    snapshots = _json(client.get(url, headers=MAKER))
    if not snapshots:
        by_id = {row["id"]: row for row in counterparties}
        snapshots = [_json(client.post(url, headers=MAKER, json={
            "source_name": "隔离演示库固定客商", "as_of_date": "2026-08-24",
            "evidence_reference": "local-demo://supplier-replay/v1", "data_classification": "synthetic",
            "records": [by_id[identifier] for identifier in SAMPLE_IDS],
        }), 201)]
    snapshot = snapshots[0]
    if (len(snapshots) != 1 or snapshot["data_classification"] != "synthetic"
        or snapshot["label_field"] is not None or snapshot["sample_count"] != len(SAMPLE_IDS)
        or snapshot["evidence_reference"] != "local-demo://supplier-replay/v1"):
        raise RuntimeError("演示回放快照偏离固定无标签契约")
    evidence = draft.get("comparison_evidence") or {}
    pipeline = pinned_assets["pipeline_code"]
    if not evidence:
        draft = _json(client.post(f"{MODELS}/{draft['id']}/comparison-evidence/run", headers=MAKER, json={
            "expected_row_version": draft["row_version"], "dataset_snapshot_id": snapshot["id"],
            "champion_pipeline_code": pipeline, "challenger_pipeline_code": pipeline,
            "require_labeled_evidence": True,
        }))
        evidence = draft["comparison_evidence"]
    comparison = _existing(_json(client.get(f"{REPLAY}/replay-comparisons", headers=MAKER)),
                           "id", evidence["comparison_run_id"])
    if (comparison["effective_status"] != "blocked" or comparison["evidence_level"] != "unlabeled"
        or comparison["evidence_hash"] != evidence["comparison_evidence_hash"]
        or comparison["dataset_snapshot_hash"] != snapshot["content_hash"]
        or comparison["challenger_change_id"] != draft["id"]
        or not any(row["key"] == "labeled_evidence" for row in comparison["gate"]["violations"])
        or any((comparison[f"{side}_pipeline_code"], str(comparison[f"{side}_pipeline_version"]))
               != (pipeline, str(pinned_assets["pipeline_version"])) for side in ("champion", "challenger"))):
        raise RuntimeError("演示比较没有保留固定版本或无标签门禁")
    details = {row["sample_id"]: row for row in comparison["details"]}
    if set(details) != set(SAMPLE_IDS) or not all(
        details[sample][side]["ok"] for sample in SAMPLE_IDS for side in ("champion", "challenger")
    ):
        raise RuntimeError("供应商演示样本未完成双模型回放")
    for case, identifier in zip(("stable", "review"), SAMPLE_IDS):
        result = details[identifier]["challenger"]
        example = scorecard_demo["examples"][case]
        if (result["business_score"] != example["score"]
            or [row["bin_label"] for row in result.get("scorecard_bins", [])] != example["bins"]):
            raise RuntimeError("候选模型回放分数与已发布评分卡试算不一致")
    return {
        "scope": "local-synthetic-sales-demo", "candidate_version": CHALLENGER, "candidate_status": draft["status"],
        "champion_version": comparison["champion_model_version"], "pipeline_code": pipeline,
        "pipeline_version": comparison["champion_pipeline_version"],
        "evidence_level": comparison["evidence_level"], "gate_status": comparison["effective_status"],
        "evidence_hash": comparison["evidence_hash"], "sample_count": comparison["metrics"]["sample_count"],
        "examples": {identifier: {side: details[identifier][side] for side in ("champion", "challenger")}
                     for identifier in SAMPLE_IDS},
    }
