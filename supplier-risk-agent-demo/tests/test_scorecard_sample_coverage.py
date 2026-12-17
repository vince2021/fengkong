"""Validation approval must account for every eligible labeled sample."""
from copy import deepcopy
from datetime import date
import json
import unittest
from uuid import uuid4

from backend.scorecard_development import DEFAULT_VALIDATION_THRESHOLDS, _score_sample, analyze_scorecard_validation
from backend.repository import content_hash
from rating.governed_scorecard import rate_governed_scorecard
from tests.test_scorecard_center import scorecard
from tests.test_scorecard_definition_validation import bound_model
from tests.test_model_weight_validation import ModelConfigurationApiTestCase


def sample_snapshots():
    return {split: {"id":split, "as_of_date":"2026-06-30", "sample_count":8,
        "content_hash":split, "label_field":"outcome", "observed_at_field":"observed_at",
        "samples":[{"sample":{"id":f"{split}-{index}", "cohort_date":{"training":"2025-10-01","validation":"2025-11-01","oot":"2025-12-01"}[split], "enterprise_risk":{"shareholder_change":0 if index < 4 else 2}},
            "label":"good" if index < 4 else "bad", "observed_at":"2026-01-01"} for index in range(8)]}
        for split in ("training", "validation", "oot")}


def policy():
    return {"positive_labels":["bad"], "observation_start":None, "observation_end":None,
        "maturity_days":30, "performance_window_days":90, "min_sample_count":8,
        "min_event_count":4, "min_non_event_count":4, "subject_id_field":"id", "cohort_date_field":"cohort_date",
        "validation_thresholds":deepcopy(DEFAULT_VALIDATION_THRESHOLDS)}


class ScorecardSampleCoverageTest(unittest.TestCase):
    def test_every_split_reports_unscored_labels_and_blocks_even_when_auc_is_perfect(self):
        for split in ("training", "validation", "oot"):
            with self.subTest(split=split):
                snapshots = sample_snapshots()
                snapshot = snapshots[split]
                snapshot["samples"].extend({"sample":{"id":f"{split}-invalid-{i}", "cohort_date":{"training":"2025-10-01","validation":"2025-11-01","oot":"2025-12-01"}[split],
                    "enterprise_risk":{"shareholder_change":"0"}}, "label":"bad", "observed_at":"2026-01-01"} for i in range(8))
                snapshot["sample_count"] = 16
                report = analyze_scorecard_validation(scorecard(), snapshots, policy())
                metric = report["performance"][split]
                self.assertEqual((metric["eligible_sample_count"], metric["sample_count"], metric["unscored_sample_count"], metric["scoring_coverage_rate"]), (16,8,8,0.5))
                self.assertEqual(metric["auc"], 1)
                self.assertFalse(report["validation_gate"]["passed"])
                self.assertEqual([row["key"] for row in report["validation_gate"]["violations"]], [f"{split}.unscored_sample_count"])
                self.assertEqual(report["evidence_level"], "degraded")
                self.assertTrue(any("8/16" in message for message in report["warnings"]))
                json.dumps(report, allow_nan=False)

    def test_actual_scored_counts_cannot_borrow_eligible_counts_or_other_splits(self):
        snapshots = sample_snapshots()
        snapshots["validation"]["samples"][0]["sample"]["enterprise_risk"]["shareholder_change"] = "0"
        report = analyze_scorecard_validation(scorecard(), snapshots, policy())
        by_key = {row["key"]:row for row in report["validation_gate"]["checks"]}
        self.assertEqual(by_key["validation.sample_count"]["actual"], 7)
        self.assertFalse(by_key["validation.sample_count"]["passed"])
        self.assertEqual(by_key["validation.non_event_count"]["actual"], 3)
        self.assertFalse(by_key["validation.non_event_count"]["passed"])
        self.assertTrue(by_key["training.sample_count"]["passed"])

    def test_missing_bin_is_scored_while_unlabeled_and_empty_populations_are_not_supervised(self):
        snapshots = sample_snapshots()
        for sample in snapshots["training"]["samples"]:
            sample["sample"].pop("enterprise_risk")
        report = analyze_scorecard_validation(scorecard(), snapshots, policy())
        self.assertEqual(report["performance"]["training"]["scoring_coverage_rate"], 1)
        self.assertEqual(report["performance"]["training"]["unscored_sample_count"], 0)
        self.assertEqual(report["indicators"][0]["missing_count"], 8)
        for snapshot in snapshots.values():
            for sample in snapshot["samples"]:
                sample["label"] = None
        report = analyze_scorecard_validation(scorecard(), snapshots, policy())
        self.assertEqual(report["evidence_level"], "unlabeled")
        self.assertIsNone(report["performance"]["training"]["scoring_coverage_rate"])
        self.assertIsNone(report["performance"]["training"]["auc"])
        self.assertFalse(report["validation_gate"]["passed"])

    def test_missing_observation_time_cannot_be_treated_as_mature_labels(self):
        snapshots = sample_snapshots()
        for snapshot in snapshots.values():
            for row in snapshot["samples"]:
                row["observed_at"] = None
        report = analyze_scorecard_validation(scorecard(), snapshots, policy())
        for split in snapshots:
            selection = report["sample_selection_evidence"]["splits"][split]
            self.assertEqual((selection["time_unverifiable_count"], selection["labeled_time_unverifiable_count"], selection["eligible_sample_count"]), (8, 8, 0))
            self.assertEqual(report["performance"][split]["sample_count"], 0)
            self.assertIsNone(report["performance"][split]["scoring_coverage_rate"])
        self.assertFalse(report["validation_gate"]["passed"])
        self.assertTrue(any(item["key"] == "training.labeled_time_unverifiable_count" for item in report["validation_gate"]["violations"]))
        self.assertTrue(any("无法核验观察时间" in warning for warning in report["warnings"]))

    def test_undeclared_observation_field_is_not_authoritative_even_if_rows_have_a_date(self):
        snapshots = sample_snapshots()
        for snapshot in snapshots.values():
            snapshot["observed_at_field"] = None
        report = analyze_scorecard_validation(scorecard(), snapshots, policy())
        self.assertEqual(report["performance"]["training"]["sample_count"], 0)
        self.assertEqual(report["sample_selection_evidence"]["splits"]["training"]["labeled_time_unverifiable_count"], 8)
        self.assertFalse(report["validation_gate"]["passed"])

    def test_normal_and_reverse_sample_scores_share_online_calculation(self):
        definition = scorecard("SYNTHETIC_SCORE_206")
        for reverse in (False, True):
            definition["score_scale"]["higher_is_better"] = not reverse
            for value in (0,1,2,None):
                sample = {"enterprise_risk":{"shareholder_change":value}, "requested_limit":0}
                online = rate_governed_scorecard(sample, bound_model(definition))
                self.assertTrue(online["ok"])
                self.assertEqual(round(_score_sample(definition,sample),1), online["total_score"])
        definition["indicators"][0]["bins"][0]["score"] = 1e308
        sample = {"enterprise_risk":{"shareholder_change":0}}
        self.assertIsNone(_score_sample(definition,sample))
        self.assertEqual(rate_governed_scorecard(sample,bound_model(definition))["error_code"], "SCORECARD_CALCULATION_INVALID")
        report = analyze_scorecard_validation(definition,sample_snapshots(),policy())
        self.assertEqual(report["performance"]["training"]["unscored_sample_count"], 8)
        self.assertFalse(report["validation_gate"]["passed"])
        json.dumps(report,allow_nan=False)

    def test_invalid_old_definition_cannot_generate_a_new_report(self):
        definition = scorecard()
        definition["indicators"][0]["bins"][0]["score"] = float("nan")
        with self.assertRaisesRegex(ValueError,"评分卡定义无效"):
            analyze_scorecard_validation(definition,sample_snapshots(),policy())


class ScorecardSampleCoverageApiTest(ModelConfigurationApiTestCase):
    def create_run(self, *, invalid=False, invalid_probability=False, overlapping_cohort=False):
        import backend.database as database
        from backend.repository import RuleCenterReplayDatasetRepository
        from backend.scorecard_repository import ScorecardRepository
        with database.SessionLocal() as session:
            repository = ScorecardRepository(session)
            draft = repository.create_draft(scorecard("SYNTHETIC209_API"), "合成覆盖门禁回归", "maker", "制作者")
            submitted = repository.submit(draft["id"],draft["row_version"],"maker",False)
            repository.review(draft["id"],submitted["row_version"],"publish","合成独立复核通过","reviewer","复核人")
            asset = repository.list_assets()[0]
            datasets = RuleCenterReplayDatasetRepository(session)
            snapshots = {}
            for split, snapshot in sample_snapshots().items():
                dataset = datasets.create_dataset("tenant-demo-hengxin",f"COVERAGE-{split}-{uuid4().hex[:8]}","合成覆盖样本","仅用于测试","maker","制作者")
                records = [{**sample["sample"],"name":"合成覆盖测试企业","counterparty_type":"supplier", "outcome":sample["label"],"observed_at":sample["observed_at"]} for sample in snapshot["samples"]]
                if overlapping_cohort:
                    for record in records:
                        record["cohort_date"] = "2025-10-01"
                if invalid and split == "validation":
                    records[0]["enterprise_risk"]["shareholder_change"] = "0"
                if invalid_probability:
                    for record in records:
                        record["predicted_pd"] = 0 if record["outcome"] == "good" else 1
                    if split == "validation":
                        records[0]["predicted_pd"] = True
                snapshots[split] = datasets.import_snapshot("tenant-demo-hengxin", dataset["id"],{
                    "source_name":"合成覆盖回归", "schema_version":"1.0", "as_of_date":date(2026,6,30),
                    "evidence_reference":"test://coverage-209", "data_classification":"synthetic", "field_mapping":{},
                    "label_field":"outcome", "observed_at_field":"observed_at", "records":records},"maker","制作者")
            request = {**policy(),"scorecard_asset_id":asset["id"],"dataset_snapshot_id":snapshots["training"]["id"],
                "validation_snapshot_id":snapshots["validation"]["id"],"oot_snapshot_id":snapshots["oot"]["id"]}
            if invalid_probability:
                request["predicted_probability_field"] = "predicted_pd"
                request["validation_thresholds"]["require_probability_evidence"] = True
            return repository.create_development_run("tenant-demo-hengxin",request,"maker","制作者")

    def test_required_probability_coverage_blocks_real_approval_without_dropping_scored_samples(self):
        run = self.create_run(invalid_probability=True)
        self.assertEqual(run["report"]["schema_version"],"scorecard-development-report-v9")
        self.assertTrue(run["integrity_valid"])
        metric = run["report"]["performance"]["validation"]
        self.assertEqual((metric["sample_count"],metric["probability_evidence"]["invalid_sample_count"]),(8,1))
        self.assertEqual(metric["brier"],0)
        self.assertFalse(run["report"]["validation_gate"]["passed"])
        before = self._counts()
        response = self.client.post(f"/api/v1/indicator-center/scorecard-development-runs/{run['id']}/review",
            headers=self.reviewer,json={"expected_row_version":run["row_version"],"decision":"approve","comment":"部分概率不能代表整体校准"})
        self.assertEqual(response.status_code,422,response.text)
        self.assertEqual(self._counts(),before)

    def test_real_api_rejects_coverage_failure_then_allows_independent_rejection(self):
        run = self.create_run(invalid=True)
        self.assertTrue(run["integrity_valid"])
        before = self._counts()
        url = f"/api/v1/indicator-center/scorecard-development-runs/{run['id']}/review"
        response = self.client.post(url,headers=self.reviewer,json={"expected_row_version":run["row_version"],"decision":"approve","comment":"尝试批准计分不完整证据"})
        self.assertEqual(response.status_code,422,response.text)
        self.assertIn("门禁未通过",response.text)
        self.assertEqual(self._counts(),before)
        rejected = self.client.post(url,headers=self.reviewer,json={"expected_row_version":run["row_version"],"decision":"reject","comment":"资料类型错误，修正后重新验证"})
        self.assertEqual(rejected.status_code,200,rejected.text)
        self.assertEqual(rejected.json()["review_status"],"rejected")

    def test_legacy_report_hash_is_preserved_but_cannot_receive_new_approval(self):
        import backend.database as database
        from backend.db_models import ScorecardDevelopmentRun
        from backend.scorecard_repository import ScorecardRepository
        run = self.create_run()
        with database.SessionLocal() as session:
            record = session.get(ScorecardDevelopmentRun,run["id"])
            report = deepcopy(record.report_json)
            report["schema_version"] = "scorecard-development-report-v4"
            report["validation_gate"]["checks"] = [item for item in report["validation_gate"]["checks"] if item["key"].split(".")[-1] not in {"unscored_sample_count","sample_count","event_count","non_event_count"}]
            for metric in report["performance"].values():
                for key in ("eligible_sample_count","unscored_sample_count","scoring_coverage_rate"):
                    metric.pop(key)
            record.report_json = report
            evidence = {key:run[key] for key in ("scorecard_asset_id","scorecard_code","scorecard_version","scorecard_config_hash",
                "dataset_snapshot_id","dataset_snapshot_hash","label_policy","validation_snapshot_id","validation_snapshot_hash","oot_snapshot_id","oot_snapshot_hash")}
            evidence["report"] = report
            record.evidence_hash = original_hash = content_hash(evidence)
            session.commit()
            legacy = ScorecardRepository(session)._development_run(record)
            self.assertTrue(legacy["integrity_valid"])
            run = legacy
        url = f"/api/v1/indicator-center/scorecard-development-runs/{run['id']}/review"
        response = self.client.post(url,headers=self.reviewer,json={"expected_row_version":run["row_version"],"decision":"approve","comment":"尝试批准历史缺少覆盖证据"})
        self.assertEqual(response.status_code,422,response.text)
        self.assertIn("计分覆盖门禁",response.text)
        with database.SessionLocal() as session:
            record = session.get(ScorecardDevelopmentRun,run["id"])
            self.assertEqual(record.evidence_hash,original_hash)
            self.assertEqual(record.review_status,"pending_review")
        rejected = self.client.post(url,headers=self.reviewer,json={"expected_row_version":run["row_version"],"decision":"reject","comment":"历史缺少计分覆盖，重新运行验证"})
        self.assertEqual(rejected.status_code,200,rejected.text)
