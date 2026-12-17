from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from backend.decision_input_readiness import assess_decision_input
from backend.repository import content_hash
from rating.decision_pipeline import _run_generic_scoring, run_decision_pipeline_sandbox
from rating.generic_input_validation import generic_input_errors
from rating.scorecard import rate_counterparty


class GenericRatingInputValidationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.config = json.loads((root / "data/model_templates.json").read_text())["templates"]["general"]
        cls.config = {**cls.config, "decision_pipeline_code": None}
        cls.sample = next(item for item in json.loads((root / "data/counterparties.json").read_text()) if item["id"] == "cp_supplier_low_001")

    def assert_invalid(self, sample, path, reason):
        original = deepcopy(sample)
        errors = generic_input_errors(sample)
        self.assertEqual([(item["field_path"], item["reason"]) for item in errors], [(path, reason)])
        assets = {"model": {"config": self.config, "runtime_config_hash": content_hash(self.config)}, "resolution_hash": "graph"}
        readiness = assess_decision_input(sample, assets)
        self.assertEqual(readiness["blocking_fields"], [path])
        for result in (rate_counterparty(sample, self.config), _run_generic_scoring(sample, self.config)):
            self.assertFalse(result["ok"])
            self.assertEqual(result["error_code"], "RATING_INPUT_INVALID")
            self.assertEqual(result["input_errors"], errors)
            self.assertNotIn("total_score", result)
            self.assertNotIn("value", result["input_errors"][0])
        self.assertEqual(sample, original)

    def test_numbers_are_finite_and_strict_booleans_never_participate_as_numbers(self):
        for index, value in enumerate((True, False, "0", [], {}, float("inf"), float("-inf"), 10**1000)):
            with self.subTest(case=index):
                sample = deepcopy(self.sample); sample["external"]["dishonesty_count"] = value
                self.assert_invalid(sample, "external.dishonesty_count", "FIELD_TYPE_INVALID")
        sample = deepcopy(self.sample); sample["external"]["dishonesty_count"] = float("nan")
        self.assertEqual(generic_input_errors(sample)[0]["reason"], "FIELD_TYPE_INVALID")

    def test_missing_and_false_are_distinct_without_changing_defaulted_requested_limit(self):
        for field in ("dishonesty_count", "tax_credit_level", "related_party_high_risk"):
            with self.subTest(field=field):
                for null in (True, False):
                    sample = deepcopy(self.sample)
                    if null: sample["external"][field] = None
                    else: sample["external"].pop(field)
                    self.assert_invalid(sample, f"external.{field}", "FIELD_REQUIRED")
        for value in ("false", 0, 1):
            sample = deepcopy(self.sample); sample["financial"]["bad_debt_flag"] = value
            self.assert_invalid(sample, "financial.bad_debt_flag", "FIELD_TYPE_INVALID")
        sample = deepcopy(self.sample); sample["external"]["related_party_high_risk"] = False
        sample["financial"]["bad_debt_flag"] = False; sample["external"]["dishonesty_count"] = 0
        self.assertEqual(generic_input_errors(sample), [])
        self.assertTrue(_run_generic_scoring(sample, self.config)["ok"])
        sample.pop("requested_limit")
        self.assertEqual(generic_input_errors(sample), [])
        self.assertEqual(_run_generic_scoring(sample, self.config)["suggested_limit"], 0)
        sample["requested_limit"] = None
        self.assert_invalid(sample, "requested_limit", "FIELD_TYPE_INVALID")

    def test_invalid_scoring_stops_before_rules_and_screening_and_preserves_field_errors(self):
        sample = deepcopy(self.sample); sample["internal"]["return_rate"] = "0.05"
        pipeline = {"code": "SYNTHETIC", "version": 1, "stages_json": [
            {"stage_type": "scoring"}, {"stage_type": "risk_screening", "rule_set_code": "UNREACHED"}]}
        with patch("rating.indicator_evaluator.evaluate_indicator_pool_v2", side_effect=AssertionError("no screening on invalid primary score")):
            result = run_decision_pipeline_sandbox(pipeline, {}, {}, {"counterparty": sample, "config": self.config})
        self.assertFalse(result["ok"])
        self.assertEqual(result["input_errors"], [{"field_path": "internal.return_rate", "expected_type": "number", "reason": "FIELD_TYPE_INVALID"}])
