from __future__ import annotations

from copy import deepcopy
import unittest

from backend.decision_rule_readiness import assess_rule_inputs
from backend.repository import content_hash


def assets(expressions: list[str], stages: list[dict] | None = None) -> dict:
    return {
        "resolution_hash": "a" * 64,
        "model": {"config": {"thresholds": {"max_days": 30}}},
        "pipeline": {"definition": {"stages_json": stages or [
            {"stage_type": "scoring"}, {"stage_type": "strong_rules", "rule_set_code": "SET"},
        ]}},
        "rule_sets": [{"code": "SET", "definition": {"rule_codes": ["RULE"]}}],
        "rules": [{"code": "RULE", "definition": {"enabled": True, "conditions_json": [
            {"expression": expression} for expression in expressions
        ]}}],
    }


class DecisionRuleReadinessTest(unittest.TestCase):
    def test_raw_config_missing_false_and_runtime_names_are_separate(self):
        graph = assets(["financial_days > config_thresholds_max_days", "external_flag == False", "abs(missing_value) > 0", "current_result_total_score > 60"])
        data = {"financial": {"days": 12}, "external": {"flag": False}, "current_result": {"total_score": 99}}
        original = deepcopy(data)
        result = assess_rule_inputs(data, graph)
        self.assertEqual(data, original)
        self.assertEqual(result["missing_input_names"], ["missing_value"])
        first, second, third, fourth = result["conditions"]
        self.assertEqual(first["status"], "inputs_available")
        self.assertEqual(second["status"], "inputs_available")
        self.assertEqual(third["status"], "attention_required")
        self.assertEqual(fourth["status"], "runtime_pending")
        self.assertEqual(fourth["dependencies"][0]["status"], "deferred")
        self.assertEqual(fourth["dependencies"][0]["field_paths"], [])
        self.assertEqual(first["dependencies"][0]["source"], "config")
        self.assertEqual(first["dependencies"][1]["field_paths"], ["financial.days"])
        self.assertEqual(result["enforcement"], "diagnostic_only")
        payload = {key: value for key, value in result.items() if key != "readiness_hash"}
        self.assertEqual(result["readiness_hash"], content_hash(payload))
        self.assertEqual(result, assess_rule_inputs(data, graph))

    def test_screening_provider_is_stage_sensitive_and_cannot_be_spoofed(self):
        graph = assets(["indicator_screening_completeness > 0.8"])
        data = {"indicator_screening": {"completeness": 1}}
        before = assess_rule_inputs(data, graph)
        self.assertEqual(before["conditions"][0]["dependencies"][0]["status"], "provider_missing")
        graph["pipeline"]["definition"]["stages_json"][1]["stage_type"] = "risk_screening"
        after = assess_rule_inputs(data, graph)
        self.assertEqual(after["status"], "runtime_pending")
        self.assertEqual(after["conditions"][0]["dependencies"][0]["status"], "deferred")
        self.assertNotEqual(before["readiness_hash"], after["readiness_hash"])

    def test_name_collisions_and_invalid_expressions_are_not_claimed_available(self):
        graph = assets(["external_risk_score > 0", "external.days > 0", "1 / 0"])
        result = assess_rule_inputs({"external": {"risk_score": 1}, "external_risk": {"score": 2}}, graph)
        collision, invalid, constant = result["conditions"]
        self.assertEqual(collision["dependencies"][0]["status"], "ambiguous")
        self.assertEqual(collision["dependencies"][0]["field_paths"], ["external.risk_score", "external_risk.score"])
        self.assertEqual(invalid["status"], "expression_invalid")
        # Static dependency checking deliberately does not perform arithmetic.
        self.assertEqual(constant["status"], "inputs_available")
        self.assertEqual(constant["dependencies"], [])

    def test_only_referenced_enabled_rules_and_sets_are_checked(self):
        graph = assets(["missing > 0"])
        graph["rules"][0]["definition"]["enabled"] = False
        graph["rules"].append({"code": "UNREFERENCED", "definition": {"conditions_json": [{"expression": "bad > 0"}]}})
        result = assess_rule_inputs({}, graph)
        self.assertEqual(result["condition_count"], 0)
        self.assertEqual(result["skipped_disabled_count"], 1)
        self.assertIsNone(result["static_coverage_rate"])
        self.assertEqual(result["issue_input_names"], [])

    def test_null_non_finite_and_missing_config_are_reported(self):
        graph = assets(["value > config_absent"])
        for value, status in ((None, "missing"), (float("inf"), "invalid"), (0, "available")):
            with self.subTest(value=value):
                result = assess_rule_inputs({"value": value}, graph)
                self.assertEqual(result["conditions"][0]["dependencies"][1]["status"], status)
                self.assertEqual(result["missing_input_names"][0], "config_absent")
