from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import unittest

from backend.decision_screening_readiness import assess_screening_inputs, screening_input_evidence
from backend.repository import content_hash
from backend.tenant_runtime_assets import TenantRuntimeAssetResolver
from rating.indicator_evaluator import evaluate_indicator_pool_v2
from rating.decision_pipeline import run_decision_pipeline_sandbox
from rating.template_resolver import resolve_template


def definition(code="A", **changes):
    return {
        "code": code, "name": code, "category": "test", "layer": "atomic", "data_type": "numeric",
        "field_path": "financial.cash", "expression": None, "dependencies": [], "seed_source": "test",
        "max_score": 3, "default_weight": 1,
        "scoring_json": {"type": "numeric_bands", "missing_score": 2, "bands": [
            {"operator": ">=", "value": 0, "score": 3}, {"operator": "<", "value": 0, "score": 1},
        ]}, **changes,
    }


def graph(*definitions):
    items = [{"code": item["code"], "version": "1", "definition": item, "config_hash": content_hash(item), "effective_weight": 4} for item in definitions]
    return {
        "resolution_hash": "a" * 64, "model": {"config": {}},
        "pipeline": {"definition": {"stages_json": [{"stage_type": "risk_screening"}]}},
        "indicators": items, "screening_snapshot_version": "tenant-screening-indicators-v1",
        "screening_snapshot_hash": content_hash(items),
    }


class DecisionScreeningReadinessTest(unittest.TestCase):
    def test_zero_false_and_short_circuit_are_evaluated_without_mutation_or_raw_values(self):
        boolean = {"type": "boolean_hit", "missing_score": 2, "bands": [
            {"operator": "==", "value": False, "score": 3}, {"operator": "==", "value": True, "score": 1},
        ]}
        assets = graph(definition(), definition("B", field_path="flag", scoring_json=boolean),
                       definition("C", layer="derived", field_path=None, expression="False and never_provided", scoring_json=boolean))
        data = {"financial": {"cash": 0}, "flag": False, "private": "must-not-appear"}
        original = deepcopy(data)
        result = assess_screening_inputs(data, assets)
        self.assertEqual(data, original)
        self.assertEqual(result["status"], "evaluated")
        self.assertEqual(result["evaluated_count"], 3)
        self.assertEqual(result["missing_input_names"], [])
        self.assertEqual(result["enforcement"], "diagnostic_only")
        self.assertNotIn("must-not-appear", str(result))
        self.assertNotIn("actual_value", str(result))
        self.assertEqual(result["readiness_hash"], content_hash({k: v for k, v in result.items() if k != "readiness_hash"}))

    def test_missing_and_unavailable_dependencies_do_not_accept_spoofed_indicator_values(self):
        assets = graph(definition(), definition("B", layer="derived", field_path=None, expression="A / denominator", dependencies=["A"]))
        result = assess_screening_inputs({"A": 999, "denominator": 1}, assets)
        first, dependent = result["indicators"]
        self.assertEqual(first["error_code"], "INDICATOR_INPUT_MISSING")
        self.assertEqual(first["missing_inputs"], ["financial.cash"])
        self.assertEqual(dependent["error_code"], "INDICATOR_DEPENDENCY_UNAVAILABLE")
        self.assertEqual(dependent["missing_inputs"], ["A"])
        self.assertEqual(result["degraded_count"], 2)
        self.assertEqual(dependent["missing_score"], 2)
        result = assess_screening_inputs({"financial": {"cash": 5}}, assets)
        self.assertEqual(result["indicators"][1]["missing_inputs"], ["denominator"])

    def test_expression_arithmetic_invalid_value_and_non_finite_causes_are_distinct(self):
        assets = graph(definition(), definition("B", layer="derived", field_path=None, expression="A / denominator", dependencies=["A"]),
                       definition("C", layer="derived", field_path=None, expression="A.__class__"))
        result = assess_screening_inputs({"financial": {"cash": 0}, "denominator": 0}, assets)
        self.assertEqual(result["indicators"][1]["error_code"], "INDICATOR_ARITHMETIC_ERROR")
        self.assertEqual(result["indicators"][2]["error_code"], "INDICATOR_EXPRESSION_INVALID")
        for value, error in (("bad", "INDICATOR_INPUT_TYPE_INVALID"), (float("inf"), "INDICATOR_NON_FINITE_VALUE"), (float("nan"), "INDICATOR_NON_FINITE_VALUE"), (True, "INDICATOR_INPUT_TYPE_INVALID")):
            with self.subTest(value=value):
                result = assess_screening_inputs({"financial": {"cash": value}}, graph(definition()))
                self.assertEqual(result["indicators"][0]["error_code"], error)
                self.assertEqual(result["status"], "degraded")

    def test_type_errors_degrade_frozen_runtime_and_dependants_without_coercion(self):
        boolean = {"type": "boolean_hit", "missing_score": 2, "bands": [
            {"operator": "==", "value": False, "score": 3}, {"operator": "==", "value": True, "score": 1},
        ]}
        assets = graph(definition("A", field_path="flag", scoring_json=boolean),
                       definition("B", layer="derived", field_path=None, expression="A", dependencies=["A"], scoring_json=boolean))
        for value in ("false", "true", "0", "", [], {}, [False]):
            with self.subTest(value=value):
                data = {"flag": value, "A": False}
                original = deepcopy(data)
                preview = assess_screening_inputs(data, assets)
                self.assertEqual(preview["indicators"][0]["error_code"], "INDICATOR_INPUT_TYPE_INVALID")
                self.assertEqual(preview["indicators"][1]["error_code"], "INDICATOR_DEPENDENCY_UNAVAILABLE")
                self.assertEqual(preview["evaluated_count"], 0)
                runtime = TenantRuntimeAssetResolver.pipeline_context(data, assets)
                actual = evaluate_indicator_pool_v2(data, runtime["config"], indicator_definitions=runtime["indicator_definitions"], frozen_selection=runtime["indicator_selection"])
                self.assertEqual(actual["available_count"], 0)
                self.assertEqual([row["score"] for row in actual["details"]], [2, 2])
                self.assertEqual(screening_input_evidence(data, assets, actual), preview)
                self.assertEqual(data, original)
                self.assertNotIn("actual_value", str(preview))

    def test_numeric_text_is_not_a_finite_observation_and_boolean_band_text_is_invalid(self):
        for value in ("0", "1e309", "NaN", "Infinity", " 7 ", {}, []):
            with self.subTest(value=value):
                report = assess_screening_inputs({"financial": {"cash": value}}, graph(definition()))
                self.assertEqual(report["indicators"][0]["error_code"], "INDICATOR_INPUT_TYPE_INVALID")
                self.assertEqual(report["evaluated_count"], 0)
        boolean = {"type": "boolean_hit", "missing_score": 2, "bands": [
            {"operator": "==", "value": "false", "score": 3},
        ]}
        report = assess_screening_inputs({"flag": True}, graph(definition(field_path="flag", scoring_json=boolean)))
        self.assertEqual(report["indicators"][0]["error_code"], "INDICATOR_VALUE_OR_SCORING_INVALID")

    def test_real_pipeline_freezes_the_same_type_diagnostic_and_does_not_count_a_false_text_hit(self):
        base = Path(__file__).resolve().parents[1]
        templates = json.loads((base / "data/model_templates.json").read_text(encoding="utf-8"))["templates"]
        counterparty = json.loads((base / "data/counterparties.json").read_text(encoding="utf-8"))[0]
        boolean = {"type": "boolean_hit", "missing_score": 2, "bands": [
            {"operator": "==", "value": False, "score": 3}, {"operator": "==", "value": True, "score": 1},
        ]}
        assets = graph(definition("FLAG", field_path="flag", scoring_json=boolean))
        assets["model"]["config"] = resolve_template("general", templates)
        assets["pipeline"]["definition"] = {"code": "TYPE-CHECK", "version": 1, "stages_json": [
            {"stage_type": "scoring"}, {"stage_type": "risk_screening", "rule_set_code": "SCREEN"},
        ]}
        rule_sets = {"SCREEN": {"code": "SCREEN", "version": 1, "rule_codes": [], "evaluation_strategy": "most_restrictive"}}
        for value, available, score, critical in (("false", 0, 2, 0), (False, 1, 3, 0), (True, 1, 1, 1)):
            with self.subTest(value=value):
                data = {**deepcopy(counterparty), "flag": value}
                preview = assess_screening_inputs(data, assets)
                runtime = TenantRuntimeAssetResolver.pipeline_context(data, assets)
                result = run_decision_pipeline_sandbox(assets["pipeline"]["definition"], rule_sets, {}, runtime)
                self.assertTrue(result["ok"])
                screening = runtime["pipeline_trace"]["stages"][1]["output"]["screening"]
                self.assertEqual(screening["definition_source"], "frozen_snapshot")
                self.assertEqual(screening["snapshot_hash"], assets["screening_snapshot_hash"])
                self.assertEqual(screening["available_count"], available)
                self.assertEqual(screening["details"][0]["score"], score)
                self.assertEqual(screening["critical_indicator_count"], critical)
                self.assertEqual(screening_input_evidence(data, assets, screening), preview)

    def test_composite_missing_fields_are_listed_and_frozen_runtime_evidence_matches(self):
        assets = graph(definition(scoring_json={"type": "composite_boolean", "input_fields": ["one", "two"], "missing_score": 1, "bands": [
            {"operator": "both_true", "score": 1}, {"operator": "none_true", "score": 3}, {"operator": "any_true", "score": 2},
        ]}))
        data = {"one": False}
        preview = assess_screening_inputs(data, assets)
        self.assertEqual(preview["indicators"][0]["missing_inputs"], ["two"])
        runtime = TenantRuntimeAssetResolver.pipeline_context(data, assets)
        actual = evaluate_indicator_pool_v2(data, runtime["config"], indicator_definitions=runtime["indicator_definitions"], frozen_selection=runtime["indicator_selection"])
        self.assertEqual(actual["details"][0]["score"], 1)
        self.assertEqual(screening_input_evidence(data, assets, actual), preview)

    def test_no_screening_stage_is_different_from_missing_runtime_evidence(self):
        assets = graph(definition())
        self.assertEqual(screening_input_evidence({}, assets, None)["status"], "evidence_incomplete")
        assets["pipeline"]["definition"]["stages_json"] = [{"stage_type": "scoring"}]
        result = assess_screening_inputs({}, assets)
        self.assertEqual(result["status"], "not_applicable")
        self.assertEqual(result["total_count"], 0)

    def test_unused_missing_dependency_is_not_blame_for_an_arithmetic_error(self):
        assets = graph(definition(), definition("B", layer="derived", field_path=None, expression="1 / 0", dependencies=["A"]))
        result = assess_screening_inputs({}, assets)
        self.assertEqual(result["indicators"][1]["error_code"], "INDICATOR_ARITHMETIC_ERROR")
        self.assertEqual(result["indicators"][1]["missing_inputs"], [])
        assets = graph(definition(), definition("B", layer="derived", field_path=None, expression="A", dependencies=["A"]))
        result = assess_screening_inputs({}, assets)
        self.assertEqual(result["indicators"][1]["error_code"], "INDICATOR_DEPENDENCY_UNAVAILABLE")
        self.assertEqual(result["indicators"][1]["missing_inputs"], ["A"])
