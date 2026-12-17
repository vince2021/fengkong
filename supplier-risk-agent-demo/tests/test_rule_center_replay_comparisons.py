from __future__ import annotations

import unittest
from datetime import date, timedelta
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

import backend.database as database
from backend.database import Base
from backend.db_models import (
    AuditEventRecord,
    ModelChangeRecord,
    RuleCenterReplayComparisonException,
    RuleCenterReplayComparisonRun,
    RuleCenterReplayDataset,
    RuleCenterReplayDatasetSnapshot,
    ScorecardDefinition,
)
from backend.main import app
from backend.repository import DemoRepository, RuleCenterReplayComparisonRepository, RuleCenterReplayDatasetRepository
from backend.scorecard_repository import ScorecardRepository
from tests.database_support import IsolatedTestDatabase
from tests.test_scorecard_center import scorecard
from rating.model_weight_validation import GENERIC_DIMENSIONS

TENANT_ID = "tenant-demo-hengxin"


class _Models:
    def get_config(self, _demo, key):
        if key not in {"champion", "challenger"}:
            return None
        return {"version": "1.0" if key == "champion" else "2.0", "decision_pipeline_code": "",
                "weights": {key: 0.25 for key in GENERIC_DIMENSIONS},
                "thresholds": DemoRepository().get_template("general")["thresholds"]}


def _rate(sample, config):
    side = "champion" if config["version"] == "1.0" else "challenger"
    return {
        "ok": True,
        "total_score": sample[f"{side}_score"],
        "rating": sample[f"{side}_rating"],
        "access_strategy": sample[f"{side}_admission"],
    }


class _CrossScaleModels:
    def __init__(self, binding):
        self.binding = binding

    def get_config(self, _demo, key):
        if key == "champion":
            return {"version": "1.0", "decision_pipeline_code": "",
                    "weights": {key: 0.25 for key in GENERIC_DIMENSIONS},
                    "thresholds": DemoRepository().get_template("general")["thresholds"]}
        if key == "challenger":
            return {
                "version": "2.0",
                "decision_pipeline_code": "",
                "scorecard_binding": self.binding,
            }
        return None


def _rate_cross_scale(sample, config):
    if config["version"] == "1.0":
        score = sample["champion_score"]
        side = "champion"
        execution = None
    else:
        score = sample["challenger_score"]
        side = "challenger"
        execution = {
            "normalized_score": score,
            "scaled_score": 300 + score * 6,
        }
    result = {
        "ok": True,
        "total_score": score,
        "rating": sample[f"{side}_rating"],
        "access_strategy": sample[f"{side}_admission"],
    }
    if execution:
        result["scorecard_execution"] = execution
    return result


class TestRuleCenterReplayComparisons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = IsolatedTestDatabase()
        cls.db.start()
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        cls.db.stop()

    def setUp(self):
        Base.metadata.create_all(self.db.engine)
        self._clear()

    def tearDown(self):
        self._clear()

    def _clear(self):
        with database.SessionLocal() as session:
            session.query(RuleCenterReplayComparisonException).delete()
            session.query(RuleCenterReplayComparisonRun).delete()
            session.query(ScorecardDefinition).filter(ScorecardDefinition.code == "CROSS_SCALE_SCORE").delete()
            session.query(ModelChangeRecord).filter(ModelChangeRecord.entity_type == "scorecard", ModelChangeRecord.template_key == "CROSS_SCALE_SCORE").delete()
            session.query(RuleCenterReplayDatasetSnapshot).delete()
            session.query(RuleCenterReplayDataset).delete()
            session.query(AuditEventRecord).delete()
            session.commit()

    def _snapshot(self, labels=("good", "bad", "good", "bad")):
        with database.SessionLocal() as session:
            dataset = RuleCenterReplayDataset(
                id=str(uuid4()), tenant_id=TENANT_ID,
                code=f"CMP-{uuid4().hex[:8]}", name="比较样本",
                description="Champion Challenger 验证", status="active",
                created_by="maker", created_by_name="制作者",
            )
            rows = []
            values = [
                (80, 85, "A", "A", "approve", "approve", "supplier"),
                (30, 20, "C", "D", "reject", "reject", "supplier"),
                (70, 55, "A", "BBB", "approve", "manual_review", "customer"),
                (40, 25, "BB", "C", "manual_review", "reject", "customer"),
            ]
            for index, value in enumerate(values):
                c_score, n_score, c_rating, n_rating, c_admission, n_admission, segment = value
                rows.append({
                    "sample": {
                        "id": f"S-{index}", "name": f"企业{index}", "counterparty_type": segment,
                        "champion_score": c_score, "challenger_score": n_score,
                        "champion_rating": c_rating, "challenger_rating": n_rating,
                        "champion_admission": c_admission, "challenger_admission": n_admission,
                    },
                    "label": labels[index] if labels else None, "observed_at": "2026-06-01",
                })
            snapshot = RuleCenterReplayDatasetSnapshot(
                id=str(uuid4()), tenant_id=TENANT_ID,
                dataset_id=dataset.id, version=1, source_name="test",
                schema_version="1", as_of_date=date(2026, 6, 30), evidence_reference="test://comparison",
                data_classification="synthetic", field_mapping_json={}, label_field="label" if labels else None,
                observed_at_field="observed_at", sample_count=len(rows), samples_json=rows,
                coverage_json={}, source_hash="a" * 64, content_hash="pending",
                created_by="maker", created_by_name="制作者",
            )
            session.add_all([dataset, snapshot])
            session.flush()
            snapshot.content_hash = RuleCenterReplayDatasetRepository.snapshot_content_hash(snapshot)
            snapshot_id = snapshot.id
            session.commit()
        return snapshot_id

    @staticmethod
    def _payload(snapshot_id):
        return {
            "dataset_snapshot_id": snapshot_id, "champion_model_key": "champion",
            "challenger_model_key": "challenger", "champion_pipeline_code": None,
            "challenger_pipeline_code": None, "segment_field": "counterparty_type",
            "positive_labels": ["bad"], "positive_admissions": ["reject"],
            "sample_limit": 500, "max_execution_failure_rate": 0,
            "max_psi": 0.25, "max_rating_change_rate": 0.25,
            "max_admission_change_rate": 0.15,
            "max_absolute_average_score_delta": 10,
            "max_segment_absolute_score_delta": 15,
            "max_ks_drop": 0.05, "require_labeled_evidence": False,
        }

    @patch("rating.scorecard.rate_counterparty", side_effect=_rate)
    def test_labeled_run_calculates_ks_confusion_psi_and_segments(self, _mock):
        snapshot_id = self._snapshot()
        with database.SessionLocal() as session:
            result = RuleCenterReplayComparisonRepository(session).run(
                TENANT_ID, self._payload(snapshot_id), object(), _Models(), "maker", "制作者"
            )
        self.assertEqual(result["evidence_level"], "labeled")
        self.assertEqual(result["champion_model_version"], "1.0")
        self.assertEqual(result["challenger_model_version"], "2.0")
        self.assertIsInstance(result["metrics"]["psi"], float)
        self.assertEqual(len(result["metrics"]["segments"]), 2)
        self.assertEqual(result["metrics"]["champion"]["ks"], 1)
        self.assertEqual(result["metrics"]["challenger"]["confusion_matrix"], {"tp": 2, "fp": 0, "tn": 2, "fn": 0})
        self.assertEqual(len(result["evidence_hash"]), 64)
        self.assertEqual(len(result["assets_hash"]), 64)
        self.assertEqual(result["asset_snapshot"]["tenant_id"], TENANT_ID)
        self.assertEqual(result["asset_snapshot"]["champion"]["model"]["key"], "champion")
        self.assertEqual(result["asset_snapshot"]["challenger"]["model"]["key"], "challenger")
        self.assertFalse(result["gate"]["passed"])
        self.assertTrue(any(item["key"] == "rating_change_rate" for item in result["gate"]["violations"]))

    @patch("rating.scorecard.rate_counterparty", side_effect=_rate)
    def test_unlabeled_run_explicitly_downgrades_supervised_evidence(self, _mock):
        snapshot_id = self._snapshot(labels=())
        with database.SessionLocal() as session:
            result = RuleCenterReplayComparisonRepository(session).run(
                TENANT_ID, self._payload(snapshot_id), object(), _Models(), "maker", "制作者"
            )
        self.assertEqual(result["evidence_level"], "unlabeled")
        self.assertIsNone(result["metrics"]["champion"]["ks"])
        self.assertIsNone(result["metrics"]["challenger"]["confusion_matrix"])
        self.assertIn("非监督稳定性证据", result["metrics"]["warning"])
        self.assertTrue(any("不能验证 Challenger" in item for item in result["gate"]["warnings"]))

    @patch("rating.scorecard.rate_counterparty", side_effect=_rate)
    def test_quality_evidence_requirement_blocks_unbound_snapshot(self, _mock):
        snapshot_id = self._snapshot()
        payload = self._payload(snapshot_id)
        payload["require_quality_evidence"] = True
        with database.SessionLocal() as session:
            with self.assertRaisesRegex(ValueError, "要求已通过的数据合同质量证据"):
                RuleCenterReplayComparisonRepository(session).run(
                    TENANT_ID, payload, object(), _Models(), "maker", "制作者"
                )

    @patch("rating.scorecard.rate_counterparty", side_effect=_rate)
    def test_legacy_comparison_without_gate_requires_rerun(self, _mock):
        snapshot_id = self._snapshot()
        with database.SessionLocal() as session:
            repository = RuleCenterReplayComparisonRepository(session)
            result = repository.run(TENANT_ID, self._payload(snapshot_id), object(), _Models(), "maker", "制作者")
            record = session.get(RuleCenterReplayComparisonRun, result["id"])
            record.gate_json = None
            session.commit()

            listed = repository.list_runs(TENANT_ID)[0]
            self.assertFalse(listed["gate"]["passed"])
            self.assertIn("历史比较证据未配置门禁", listed["gate"]["summary"])
            with self.assertRaisesRegex(ValueError, "请使用当前阈值重新运行"):
                repository.request_exception(TENANT_ID, result["id"], {
                    "reason": "旧证据不能直接进入例外审批流程",
                    "business_impact": "必须先基于当前阈值重新生成比较证据",
                    "compensating_controls": "重新运行前维持现有模型和人工复核",
                    "valid_until": date.today() + timedelta(days=30),
                }, "maker", "制作者")

    @patch("rating.scorecard.rate_counterparty", side_effect=_rate)
    def test_failed_gate_requires_governed_time_limited_exception(self, _mock):
        snapshot_id = self._snapshot()
        with database.SessionLocal() as session:
            repository = RuleCenterReplayComparisonRepository(session)
            result = repository.run(TENANT_ID, self._payload(snapshot_id), object(), _Models(), "maker", "制作者")
            exception = repository.request_exception(TENANT_ID, result["id"], {
                "reason": "新模型覆盖企业信用数据缺口，需要限期观察",
                "business_impact": "若立即阻断会延迟重点客户的模型切换计划",
                "compensating_controls": "例外期间全部进入人工复核并每日监控准入变化",
                "valid_until": date.today() + timedelta(days=30),
            }, "maker", "制作者")
            self.assertEqual(exception["status"], "pending_review")
            with self.assertRaisesRegex(PermissionError, "必须分离"):
                repository.review_exception(TENANT_ID, result["id"], exception["id"], 1, "approve", "同意限期例外", "maker", "制作者")
            approved = repository.review_exception(
                TENANT_ID, result["id"], exception["id"], 1, "approve", "同意限期例外并持续监控", "risk", "风控经理"
            )
            self.assertEqual(approved["status"], "approved")
            refreshed = repository.list_runs(TENANT_ID)[0]
            self.assertEqual(refreshed["effective_status"], "exception_approved")
            self.assertFalse(refreshed["gate"]["passed"])

    @patch("rating.scorecard.rate_counterparty", side_effect=_rate)
    def test_passed_gate_rejects_unnecessary_exception(self, _mock):
        snapshot_id = self._snapshot()
        payload = self._payload(snapshot_id)
        payload.update({
            "max_psi": 100, "max_rating_change_rate": 1,
            "max_admission_change_rate": 1,
            "max_absolute_average_score_delta": 100,
            "max_segment_absolute_score_delta": 100, "max_ks_drop": 1,
        })
        with database.SessionLocal() as session:
            repository = RuleCenterReplayComparisonRepository(session)
            result = repository.run(TENANT_ID, payload, object(), _Models(), "maker", "制作者")
            self.assertTrue(result["gate"]["passed"])
            with self.assertRaisesRegex(ValueError, "无需申请例外"):
                repository.request_exception(TENANT_ID, result["id"], {
                    "reason": "无需申请但尝试创建例外申请记录",
                    "business_impact": "测试门禁通过时不允许创建例外申请",
                    "compensating_controls": "继续执行常规模型监控和复核机制",
                    "valid_until": date.today() + timedelta(days=30),
                }, "maker", "制作者")

    @patch("rating.scorecard.rate_counterparty", side_effect=_rate_cross_scale)
    def test_cross_scale_scores_are_standardized_before_comparison(self, _mock):
        snapshot_id = self._snapshot()
        payload = self._payload(snapshot_id)
        payload.update({
            "max_psi": 100,
            "max_rating_change_rate": 1,
            "max_admission_change_rate": 1,
            "max_absolute_average_score_delta": 100,
            "max_segment_absolute_score_delta": 100,
            "max_ks_drop": 1,
        })
        with database.SessionLocal() as session:
            scorecards = ScorecardRepository(session)
            draft = scorecards.create_draft(scorecard("CROSS_SCALE_SCORE"), "合成跨刻度评分卡", "synthetic-maker", "合成制作者")
            submitted = scorecards.submit(draft["id"], draft["row_version"], "synthetic-maker", False)
            scorecards.review(draft["id"], submitted["row_version"], "publish", "跨刻度评分卡独立复核", "synthetic-reviewer", "合成复核人")
            models = _CrossScaleModels(scorecards.binding_for_asset(scorecards.list_assets()[0]["id"]))
            result = RuleCenterReplayComparisonRepository(session).run(
                TENANT_ID, payload, object(), models, "maker", "制作者"
            )
        self.assertTrue(result["gate"]["passed"])
        self.assertEqual(result["config"]["score_comparison_basis"], "standardized_0_100")
        self.assertEqual(result["config"]["score_scales"]["challenger"]["max"], 900)
        self.assertGreater(result["metrics"]["challenger"]["business_score_mean"], 300)
        self.assertLessEqual(result["metrics"]["challenger"]["score_max"], 100)
        self.assertEqual(result["details"][0]["challenger"]["score"], 85)
        self.assertEqual(result["details"][0]["challenger"]["business_score"], 810)
        self.assertEqual(result["details"][0]["challenger"]["standard_score"], 85)

    @patch("rating.scorecard.rate_counterparty", side_effect=_rate)
    def test_tampered_snapshot_is_rejected(self, _mock):
        snapshot_id = self._snapshot()
        with database.SessionLocal() as session:
            snapshot = session.get(RuleCenterReplayDatasetSnapshot, snapshot_id)
            snapshot.samples_json[0]["sample"]["champion_score"] = 99
            from sqlalchemy.orm.attributes import flag_modified
            flag_modified(snapshot, "samples_json")
            session.commit()
            with self.assertRaisesRegex(ValueError, "哈希不一致"):
                RuleCenterReplayComparisonRepository(session).run(
                    TENANT_ID, self._payload(snapshot_id), object(), _Models(), "maker", "制作者"
                )

    def test_permissions_fail_closed(self):
        viewer = {"Authorization": "Bearer dev-auditor"}
        listed = self.client.get("/api/v1/rule-center/governance/replay-comparisons", headers=viewer)
        self.assertEqual(listed.status_code, 200, listed.text)
        forbidden = self.client.post(
            "/api/v1/rule-center/governance/replay-comparisons",
            json=self._payload(str(uuid4())), headers=viewer,
        )
        self.assertEqual(forbidden.status_code, 403, forbidden.text)
        review_forbidden = self.client.post(
            f"/api/v1/rule-center/governance/replay-comparisons/{uuid4()}/exceptions/{uuid4()}/review",
            json={"expected_row_version": 1, "decision": "approve", "comment": "同意例外申请"},
            headers={"Authorization": "Bearer dev-model-admin"},
        )
        self.assertEqual(review_forbidden.status_code, 403, review_forbidden.text)

    @patch("rating.scorecard.rate_counterparty", side_effect=_rate)
    def test_comparison_and_exception_access_are_tenant_scoped(self, _mock):
        snapshot_id = self._snapshot()
        with database.SessionLocal() as session:
            repository = RuleCenterReplayComparisonRepository(session)
            result = repository.run(
                TENANT_ID, self._payload(snapshot_id), object(), _Models(), "maker", "制作者"
            )
            self.assertEqual(repository.list_runs("tenant-demo-alt"), [])
            with self.assertRaisesRegex(LookupError, "不存在"):
                repository.run(
                    "tenant-demo-alt", self._payload(snapshot_id), object(), _Models(),
                    "alt-maker", "另一租户制作者",
                )
            with self.assertRaisesRegex(LookupError, "不存在"):
                repository.list_exceptions("tenant-demo-alt", result["id"])
            with self.assertRaisesRegex(LookupError, "不存在"):
                repository.request_exception(
                    "tenant-demo-alt", result["id"], {
                        "reason": "跨租户证据不能申请例外审批",
                        "business_impact": "验证所有权边界",
                        "compensating_controls": "保持现有模型",
                        "valid_until": date.today() + timedelta(days=30),
                    }, "alt-maker", "另一租户制作者",
                )


if __name__ == "__main__":
    unittest.main()
