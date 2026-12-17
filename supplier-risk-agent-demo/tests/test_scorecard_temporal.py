"""Declared cohort dates must prove chronological independence before approval."""
from copy import deepcopy
import unittest

from backend.scorecard_development import analyze_scorecard_validation
from tests.test_scorecard_center import scorecard
from tests.test_scorecard_sample_coverage import sample_snapshots, policy


class ScorecardTemporalTest(unittest.TestCase):
    def report(self, snapshots, config=None):
        return analyze_scorecard_validation(scorecard(), snapshots, config or policy())

    def test_later_oot_passes_without_mutating_inputs(self):
        snapshots = sample_snapshots()
        before = deepcopy(snapshots)
        report = self.report(snapshots)
        evidence = report["cohort_time_evidence"]
        self.assertEqual(evidence["status"], "verified")
        self.assertEqual(evidence["baseline_max_date"], "2025-11-01")
        self.assertTrue(report["validation_gate"]["passed"])
        self.assertEqual(snapshots, before)

    def test_each_baseline_limits_oot_even_when_oot_is_optional(self):
        for split, day in (("oot", "2025-11-01"), ("oot", "2025-10-15"),
                           ("training", "2025-12-01"), ("validation", "2025-12-02")):
            with self.subTest(split=split, day=day):
                snapshots = sample_snapshots()
                snapshots[split]["samples"][0]["sample"]["cohort_date"] = day
                config = policy()
                config["validation_thresholds"]["require_oot_snapshot"] = False
                report = self.report(snapshots, config)
                self.assertEqual(report["cohort_time_evidence"]["status"], "overlap_or_not_later")
                self.assertEqual(report["evidence_level"], "degraded")
                self.assertIn("oot.cohort_time_order", [r["key"] for r in report["validation_gate"]["violations"]])

    def test_missing_invalid_or_future_dates_in_any_split_block(self):
        for split in ("training", "validation", "oot"):
            for value in (None, True, 20250101, "", "2025-2-01", "2025-02-30",
                          "2025-12-01T00:00:00Z", "2026-07-01"):
                with self.subTest(split=split, value=value):
                    snapshots = sample_snapshots()
                    snapshots[split]["samples"][0]["sample"]["cohort_date"] = value
                    report = self.report(snapshots)
                    evidence = report["cohort_time_evidence"]
                    self.assertEqual(evidence["status"], "unverifiable")
                    self.assertEqual(evidence["splits"][split]["invalid_date_count"], 1)
                    self.assertFalse(report["validation_gate"]["passed"])

    def test_no_fallback_to_observation_or_snapshot_dates(self):
        config = policy()
        del config["cohort_date_field"]
        report = self.report(sample_snapshots(), config)
        self.assertEqual(report["cohort_time_evidence"]["status"], "unverifiable")
        self.assertFalse(report["validation_gate"]["passed"])

    def test_absent_validation_and_nested_field_and_empty_oot(self):
        snapshots = sample_snapshots()
        snapshots["validation"] = None
        for snapshot in snapshots.values():
            if snapshot:
                for row in snapshot["samples"]:
                    row["sample"]["cohort"] = {"day": row["sample"].pop("cohort_date")}
        config = policy()
        config["cohort_date_field"] = "cohort.day"
        config["validation_thresholds"]["require_validation_snapshot"] = False
        self.assertTrue(self.report(snapshots, config)["validation_gate"]["passed"])
        snapshots["oot"]["samples"] = []
        self.assertFalse(self.report(snapshots, config)["cohort_time_evidence"]["passed"])

    def test_absent_oot_is_not_temporal_proof_and_obeys_existing_snapshot_policy(self):
        snapshots = sample_snapshots()
        snapshots["oot"] = None
        config = policy()
        config["validation_thresholds"]["require_oot_snapshot"] = False
        report = self.report(snapshots, config)
        self.assertEqual(report["cohort_time_evidence"]["status"], "not_configured")
        self.assertFalse(report["cohort_time_evidence"]["passed"])
        self.assertTrue(report["validation_gate"]["passed"])
        config["validation_thresholds"]["require_oot_snapshot"] = True
        self.assertFalse(self.report(snapshots, config)["validation_gate"]["passed"])


import tests.test_scorecard_sample_coverage as coverage_cases
from tests.test_model_weight_validation import ModelConfigurationApiTestCase
from backend.repository import content_hash
from backend.scorecard_repository import ScorecardRepository
from backend.db_models import ScorecardDevelopmentRun
import backend.database as database


class ScorecardTemporalApiTest(ModelConfigurationApiTestCase):
    def test_overlapping_dates_block_approval_with_no_review_write(self):
        run = coverage_cases.ScorecardSampleCoverageApiTest.create_run(self, overlapping_cohort=True)
        self.assertTrue(run["integrity_valid"])
        self.assertEqual(run["report"]["cohort_time_evidence"]["status"], "overlap_or_not_later")
        before = self._counts()
        response = self.client.post(f"/api/v1/indicator-center/scorecard-development-runs/{run['id']}/review",
            headers=self.reviewer, json={"expected_row_version":run["row_version"],"decision":"approve","comment":"相同入组日期不能批准"})
        self.assertEqual(response.status_code,422,response.text)
        self.assertEqual(self._counts(),before)

    def test_v8_approved_history_preserves_hash_but_cannot_bind_again(self):
        run = coverage_cases.ScorecardSampleCoverageApiTest.create_run(self)
        with database.SessionLocal() as session:
            repository = ScorecardRepository(session)
            record = session.get(ScorecardDevelopmentRun,run["id"])
            report = deepcopy(record.report_json)
            report["schema_version"] = "scorecard-development-report-v8"
            report.pop("cohort_time_evidence")
            report["validation_gate"]["checks"] = [row for row in report["validation_gate"]["checks"] if row["key"] != "oot.cohort_time_order"]
            record.report_json = report
            evidence = {key:run[key] for key in ("scorecard_asset_id","scorecard_code","scorecard_version","scorecard_config_hash",
                "dataset_snapshot_id","dataset_snapshot_hash","label_policy","validation_snapshot_id","validation_snapshot_hash","oot_snapshot_id","oot_snapshot_hash")}
            evidence["report"] = report
            record.evidence_hash = original_hash = content_hash(evidence)
            session.commit()
            self.assertTrue(repository._development_run(record)["integrity_valid"])
            with self.assertRaisesRegex(ValueError,"入组日期顺序"):
                repository.review_development_run(record.id,record.row_version,"approve","历史缺少入组日期顺序证据","reviewer","复核人")
            self.assertEqual(record.evidence_hash, original_hash)
            # Existing historical approval remains readable; new candidate binding is forbidden.
            record.review_status = "approved"
            record.review_hash = content_hash(repository._review_evidence(record))
            session.commit()
            historical = repository._development_run(record)
            self.assertTrue(historical["integrity_valid"])
            self.assertTrue(historical["review_integrity_valid"])
            with self.assertRaisesRegex(ValueError,"入组日期顺序"):
                repository.approved_validation_evidence("tenant-demo-hengxin",record.id,{})
            self.assertEqual(record.report_json, report)
