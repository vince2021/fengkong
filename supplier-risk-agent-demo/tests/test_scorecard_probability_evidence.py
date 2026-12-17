"""Probability inputs are evidence, not coercible score-derived defaults."""
from copy import deepcopy
import json
import unittest

from backend.scorecard_development import _scored_rows, analyze_scorecard_validation
from tests.test_scorecard_center import scorecard
from tests.test_scorecard_sample_coverage import policy, sample_snapshots


class ScorecardProbabilityEvidenceTest(unittest.TestCase):
    def report(self, snapshots, *, required=True, configured=True):
        settings = policy()
        settings["validation_thresholds"]["require_probability_evidence"] = required
        if configured:
            settings["predicted_probability_field"] = "predicted_pd"
        return analyze_scorecard_validation(scorecard(), snapshots, settings)

    def snapshots(self):
        snapshots = sample_snapshots()
        for snapshot in snapshots.values():
            for row in snapshot["samples"]:
                row["sample"]["predicted_pd"] = 0 if row["label"] == "good" else 1
        return snapshots

    def test_invalid_probabilities_remain_scored_but_never_become_probability_evidence(self):
        for value in (True,False,"0.5",{},[],float("nan"),float("inf"),10 ** 400,-0.1,1.1,""):
            with self.subTest(type=type(value).__name__):
                snapshots = self.snapshots()
                snapshots["validation"]["samples"][0]["sample"]["predicted_pd"] = value
                original = deepcopy(snapshots)
                report = self.report(snapshots)
                metric = report["performance"]["validation"]
                self.assertEqual(metric["sample_count"],8)
                self.assertEqual(metric["auc"],1)
                self.assertEqual(metric["brier"],0)
                self.assertEqual(metric["probability_coverage_rate"],0.875)
                self.assertEqual(metric["probability_evidence"], {"schema_version":"scorecard-probability-input-v1",
                    "field_path":"predicted_pd","status":"partial","evaluated_sample_count":8,
                    "valid_sample_count":7,"missing_sample_count":0,"invalid_sample_count":1})
                self.assertFalse(report["validation_gate"]["passed"])
                self.assertEqual([row["key"] for row in report["validation_gate"]["violations"]], ["validation.probability_evidence_complete"])
                json.dumps(report,allow_nan=False)
                # Hash comparison also handles NaN without value equality assumptions.
                from backend.repository import content_hash
                self.assertEqual(content_hash(snapshots),content_hash(original))

    def test_missing_null_and_unconfigured_probability_are_distinct_without_imputation(self):
        for missing in (True,False):
            snapshots = self.snapshots()
            sample = snapshots["training"]["samples"][0]["sample"]
            if missing:
                sample.pop("predicted_pd")
            else:
                sample["predicted_pd"] = None
            report = self.report(snapshots)
            evidence = report["performance"]["training"]["probability_evidence"]
            self.assertEqual((evidence["missing_sample_count"],evidence["invalid_sample_count"]),(1,0))
            self.assertFalse(report["validation_gate"]["passed"])
        report = self.report(self.snapshots(),configured=False)
        self.assertIsNone(report["performance"]["training"]["brier"])
        self.assertIsNone(report["performance"]["training"]["probability_coverage_rate"])
        self.assertEqual(report["performance"]["training"]["probability_evidence"]["status"],"not_configured")
        self.assertFalse(report["validation_gate"]["passed"])

    def test_zero_and_one_are_valid_and_all_three_splits_require_complete_evidence(self):
        snapshots = self.snapshots()
        report = self.report(snapshots)
        self.assertTrue(report["validation_gate"]["passed"])
        for split in snapshots:
            self.assertEqual(report["performance"][split]["probability_evidence"]["status"],"complete")
            self.assertEqual(report["performance"][split]["brier"],0)
            altered = deepcopy(snapshots)
            altered[split]["samples"][0]["sample"]["predicted_pd"] = True
            blocked = self.report(altered)
            self.assertIn(f"{split}.probability_evidence_complete",[item["key"] for item in blocked["validation_gate"]["violations"]])

    def test_optional_partial_probabilities_keep_rank_metrics_and_explain_subset(self):
        snapshots = self.snapshots()
        snapshots["validation"]["samples"][0]["sample"]["predicted_pd"] = "0"
        report = self.report(snapshots,required=False)
        self.assertTrue(report["validation_gate"]["passed"])
        self.assertTrue(any("7/8" in warning and "不能推断整体校准" in warning for warning in report["warnings"]))
        self.assertEqual(report["performance"]["validation"]["auc"],1)
        self.assertEqual(report["performance"]["validation"]["brier"],0)
        for snapshot in snapshots.values():
            for entry in snapshot["samples"]:
                entry["sample"]["predicted_pd"] = "0.5"
        report = self.report(snapshots,required=False)
        self.assertTrue(report["validation_gate"]["passed"])
        self.assertIsNone(report["performance"]["training"]["brier"])
        self.assertTrue(all(point["sample_count"] == 0 and point["predicted_rate"] is None
            and point["actual_rate"] is None for point in report["performance"]["training"]["calibration"]))
        self.assertEqual(report["performance"]["training"]["probability_evidence"]["status"],"unavailable")

    def test_empty_labels_are_untestable_and_probabilities_do_not_create_labels(self):
        snapshots = self.snapshots()
        for snapshot in snapshots.values():
            for entry in snapshot["samples"]:
                entry["label"] = None
        report = self.report(snapshots)
        metric = report["performance"]["training"]
        self.assertEqual(metric["probability_evidence"]["status"],"untestable")
        self.assertIsNone(metric["probability_coverage_rate"])
        self.assertIsNone(metric["brier"])
        self.assertEqual(report["evidence_level"],"unlabeled")
        self.assertFalse(report["validation_gate"]["passed"])

    def test_row_diagnostics_do_not_expose_invalid_probability_values(self):
        entry = {"sample":{"enterprise_risk":{"shareholder_change":0},"predicted_pd":{"private":"value"}},"event":False}
        row = _scored_rows(scorecard(),[entry],{"predicted_probability_field":"predicted_pd"})[0]
        self.assertEqual((row["probability"],row["probability_status"]),(None,"invalid"))
