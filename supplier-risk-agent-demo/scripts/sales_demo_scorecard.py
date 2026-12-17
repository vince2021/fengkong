"""Prepare a reviewed, unbound scorecard for the isolated sales demo."""
from __future__ import annotations

CODE = "DEMO-SUPPLIER-SCORECARD"
ROOT = "/api/v1/indicator-center"
MAKER = {"Authorization": "Bearer dev-model-admin"}
REVIEWER = {"Authorization": "Bearer dev-risk"}
REASON = "本机合成演示：展示制造业供应商评分卡分箱、权重与独立复核"
REVIEW_COMMENT = "同意作为本机演示资产发布；不绑定模型，不证明客户验证通过"


def _bins(split: float, low_label: str, low_score: int, high_label: str, high_score: int) -> list[dict]:
    return [
        {"kind": "range", "label": low_label, "upper": split, "score": low_score},
        {"kind": "range", "label": high_label, "lower": split, "score": high_score},
        {"kind": "missing", "label": "缺失（演示保守分）", "score": 10},
    ]


def _json(response, expected=200):
    if response.status_code != expected:
        raise RuntimeError(f"演示评分卡请求失败：HTTP {response.status_code} {response.text[:500]}")
    return response.json()


def prepare_scorecard_demo(client, counterparties: list[dict]) -> dict:
    from backend.schemas import ScorecardDefinitionPayload
    from rating.governed_scorecard import evaluate_scorecard_indicator
    from rating.scorecard_calculation import calculate_scorecard_scores

    maker = _json(client.get("/api/v1/auth/me", headers=MAKER))
    reviewer = _json(client.get("/api/v1/auth/me", headers=REVIEWER))
    catalog = {item["code"]: item for item in _json(client.get(f"{ROOT}/catalog", headers=MAKER))["items"]}
    inputs = (
        ("eri_tx_delivery_fulfillment_rate", "internal.delivery_fulfillment_rate", 45,
         _bins(0.95, "低于 95%", 30, "至少 95%", 100)),
        ("eri_exp_overdue_rate", "financial.overdue_rate", 35,
         _bins(0.05, "低于 5%", 100, "至少 5%", 30)),
        ("eri_registration_years", "external.established_years", 20,
         _bins(5, "不足 5 年", 40, "至少 5 年", 100)),
    )
    indicators = []
    for code, path, weight, bins in inputs:
        row = catalog.get(code) or {}
        if (row.get("version_source"), row.get("version"), row.get("field_path"), row.get("data_type")) != (
            "indicator_factory", "1", path, "numeric"
        ):
            raise RuntimeError(f"演示评分卡要求已发布的固定指标版本：{code}@1")
        indicators.append({
            "indicator_code": code, "indicator_version": "1", "indicator_name": row["name"],
            "field_path": path, "data_type": "numeric", "weight": weight, "bins": bins,
        })

    definition = ScorecardDefinitionPayload(
        code=CODE, name="制造业供应商准入评分卡（合成演示）",
        description="演示交付达成、应收逾期和注册年限如何影响评分。仅供本机演示，未绑定生效模型，不用于实际授信。",
        score_scale={"min": 300, "max": 900, "higher_is_better": True}, indicators=indicators,
    ).model_dump()
    changes = [item for item in _json(client.get(f"{ROOT}/scorecard-changes", headers=MAKER)) if item["code"] == CODE]
    if not changes:
        change = _json(client.post(f"{ROOT}/scorecard-changes", headers=MAKER, json={
            "definition": definition, "change_reason": REASON,
        }), 201)
    else:
        change = changes[0]
        if (len(changes) != 1 or change["definition"] != definition or change["change_reason"] != REASON
            or change["created_by"] != maker["subject"]):
            raise RuntimeError("演示评分卡已有非预期变更；请使用新的隔离演示库")
    if change["status"] == "draft":
        change = _json(client.post(f"{ROOT}/scorecard-changes/{change['id']}/submit", headers=MAKER,
                                   json={"expected_row_version": change["row_version"]}))
    if change["status"] == "submitted":
        change = _json(client.post(f"{ROOT}/scorecard-changes/{change['id']}/review", headers=REVIEWER, json={
            "expected_row_version": change["row_version"], "decision": "publish", "comment": REVIEW_COMMENT,
        }))
    assets = [item for item in _json(client.get(f"{ROOT}/scorecards", headers=MAKER)) if item["code"] == CODE]
    if (change["status"] != "published" or change["review_comment"] != REVIEW_COMMENT
        or change["reviewed_by_name"] != reviewer["name"] or change["reviewed_by_name"] == change["created_by_name"]
        or len(assets) != 1 or assets[0]["version"] != 1 or assets[0]["status"] != "published"
        or not assets[0]["is_active"] or assets[0]["change_id"] != change["id"] or assets[0]["config"] != definition):
        raise RuntimeError("演示评分卡发布状态不符合预期")
    asset = assets[0]

    counterparties_by_id = {item["id"]: item for item in counterparties}
    examples = {}
    for name, identifier in {"stable": "cp_manufacturing_supplier_001", "review": "cp_supplier_mid_001"}.items():
        details = [evaluate_scorecard_indicator(counterparties_by_id[identifier], item) for item in asset["config"]["indicators"]]
        if any(item["missing"] for item in details):
            raise RuntimeError("演示评分卡样本缺少输入")
        score = calculate_scorecard_scores(asset["config"], details)
        examples[name] = {"score": round(score["scaled"], 2), "bins": [item["bin_label"] for item in details]}
    if examples["stable"]["score"] <= examples["review"]["score"]:
        raise RuntimeError("演示评分卡样本未体现分箱及权重差异")
    return {
        "scope": "local-synthetic-sales-demo", "code": CODE, "version": asset["version"],
        "config_hash": asset["config_hash"], "maker": change["created_by_name"], "reviewer": change["reviewed_by_name"],
        "examples": examples,
    }
