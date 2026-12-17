"""Preserve pre-refactor business outcomes across generic scoring entrances."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from backend.repository import DemoRepository
from rating.decision_pipeline import _run_scoring_stage, run_decision_pipeline_sandbox
from rating.scorecard import rate_counterparty, score_generic_counterparty


class GenericScoringConsistencyTest(unittest.TestCase):
    def setUp(self):
        self.repository = DemoRepository()
        self.config = self.repository.get_template("general")
        self.config["decision_pipeline_code"] = None
        self.config["risk_screening_policy"] = {"enabled": False, "rules": []}
        self.pipeline = {"code": "SYNTHETIC-SCORING-ONLY", "version": "test",
                         "stages_json": [{"stage_type": "scoring"}]}

    def test_pre_refactor_normal_watch_high_and_denied_business_outcomes_are_preserved(self):
        # Captured before unifying the two implementations. Strong-rule effects
        # belong to native rating here; a scoring-only pipeline must not add them.
        cases = [
            ("cp_supplier_low_001", 99.9, "AAA", 800000, 800000, 60, []),
            ("cp_supplier_mid_001", 70.2, "BBB", 1250000, 750000, 15, ["SR-004"]),
            ("cp_supplier_high_001", 41.2, "D", 0, 0, 0, ["SR-003", "SR-004"]),
            ("cp_supplier_reject_001", 42.8, "D", 0, 0, 0, ["SR-001", "SR-002", "SR-003"]),
            ("cp_pharma_watch_001", 96.2, "AAA", 4500000, 4500000, 60, []),
        ]
        for identifier, score, grade, base_limit, final_limit, days, rule_ids in cases:
            with self.subTest(counterparty=identifier):
                sample = self.repository.get_counterparty(identifier)
                original = deepcopy((sample, self.config))
                context = {"counterparty": sample, "config": self.config}
                base = run_decision_pipeline_sandbox(self.pipeline, {}, {}, context)
                native = rate_counterparty(sample, self.config)
                self.assertTrue(base["ok"])
                self.assertTrue(native["ok"])
                for result, limit in ((base, base_limit), (native, final_limit)):
                    self.assertEqual((result["total_score"], result["rating"], result["raw_rating"],
                        result["suggested_limit"], result["suggested_payment_term_days"]), (score, grade, grade, limit, days))
                self.assertEqual([hit["rule_id"] for hit in native["strong_rule_hits"]], rule_ids)
                self.assertEqual(base["strong_rule_hits"], [])
                self.assertEqual(base["dimension_scores"], native["dimension_scores"])
                self.assertEqual(base["indicator_explanations"], native["indicator_explanations"])
                self.assertEqual([stage["stage_type"] for stage in context["pipeline_trace"]["stages"]], ["scoring"])
                self.assertNotIn("enterprise_risk_screening", base)
                self.assertEqual((sample, self.config), original)

    def test_configuration_changes_reach_both_scoring_entrances_with_identical_explanations(self):
        sample = self.repository.get_counterparty("cp_pharma_watch_001")
        for variant, expected in (("baseline", 96.2), ("external_weight", 90.4), ("litigation_threshold", 90.0)):
            with self.subTest(variant=variant):
                config = deepcopy(self.config)
                config["strong_rules"] = []
                if variant == "external_weight":
                    config["weights"] = {name: float(name == "external_risk") for name in config["weights"]}
                elif variant == "litigation_threshold":
                    config["thresholds"]["major_litigation_amount"] = 1000000
                original = deepcopy((sample, config))
                base = score_generic_counterparty(sample, config)
                pipeline = run_decision_pipeline_sandbox(self.pipeline, {}, {}, {"counterparty": sample, "config": config})
                native = rate_counterparty(sample, config)
                self.assertEqual(base["total_score"], expected)
                self.assertEqual(base, pipeline)
                self.assertEqual(base, {key: native[key] for key in base})
                self.assertEqual((sample, config), original)

    def test_specialized_scorecards_keep_their_own_scoring_paths(self):
        for model, identifier in (("tech_enterprise_basic", "cp_tech_mid_001"),
                                   ("corporate_credit_v2", "cp_inalfa_guangzhou_001")):
            with self.subTest(model=model):
                config = self.repository.get_template(model)
                config["decision_pipeline_code"] = None
                sample = self.repository.get_counterparty(identifier)
                with patch("rating.scorecard.score_generic_counterparty", side_effect=AssertionError("specialized scorecard must not use generic scoring")):
                    self.assertTrue(rate_counterparty(sample, config)["ok"])
                    self.assertTrue(_run_scoring_stage({"counterparty": sample, "config": config})["ok"])
