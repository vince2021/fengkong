from copy import deepcopy
import json
from pathlib import Path
import unittest

from rating.indicator_definition_validation import validate_screening_indicator
from scripts.seed_indicators import pool_indicator_to_definition


def definition():
    return {"code": "COUNT", "name": "近一年变更", "category": "stability", "layer": "atomic",
            "data_type": "count", "field_path": "external.changes", "dependencies": [],
            "max_score": 3, "default_weight": 1, "scoring_json": {"type": "numeric_bands",
            "missing_score": 2, "bands": [{"operator": "==", "value": 0, "score": 3},
            {"operator": "<=", "value": 2, "score": 2}, {"operator": ">", "value": 2, "score": 1}]}}


class ScreeningIndicatorValidationTest(unittest.TestCase):
    def test_entire_builtin_pool_is_valid_without_reordering_or_rewriting(self):
        pool = json.loads((Path(__file__).resolve().parents[1] / "data/enterprise_risk_indicator_pool.json").read_text(encoding="utf-8"))
        self.assertEqual(len(pool["indicators"]), 201)
        for item in pool["indicators"]:
            with self.subTest(code=item["id"]):
                config = pool_indicator_to_definition(item)
                before = deepcopy(config)
                report = validate_screening_indicator(config)
                self.assertTrue(report["valid"], report)
                self.assertEqual(config, before)

    def test_invalid_numbers_cannot_be_published_as_scores_weights_or_boundaries(self):
        cases = (("default_weight", 0), ("default_weight", -1), ("default_weight", True),
                 ("default_weight", "1"), ("default_weight", float("nan")), ("max_score", 4),
                 ("default_weight", 0.001), ("default_weight", 1.234), ("default_weight", 100000000),
                 ("max_score", float("inf")), ("max_score", 10**1000))
        for key, value in cases:
            with self.subTest(key=key, value=value):
                config = definition()
                config[key] = value
                self.assertFalse(validate_screening_indicator(config)["valid"])
        for key in ("score", "value"):
            for value in ("3", True, None, float("inf"), float("nan"), {}, []):
                with self.subTest(key=key, value=value):
                    config = definition()
                    config["scoring_json"]["bands"][-1][key] = value
                    self.assertFalse(validate_screening_indicator(config)["valid"])
        for value in (0, 4, "2", True, float("nan")):
            config = definition()
            config["scoring_json"]["missing_score"] = value
            self.assertFalse(validate_screening_indicator(config)["valid"])

    def test_new_enterprise_metadata_matches_registration_years_not_a_boolean_flag(self):
        pool = json.loads((Path(__file__).resolve().parents[1] / "data/enterprise_risk_indicator_pool.json").read_text(encoding="utf-8"))
        item = next(item for item in pool["indicators"] if item["id"] == "eri_4a0579982909")
        self.assertEqual((item["field_path"], item["data_type"], item["scoring"]["type"]),
                         ("external.established_years", "years", "numeric_bands"))
        self.assertTrue(validate_screening_indicator(pool_indicator_to_definition(item))["valid"])

    def test_wrong_json_shapes_return_errors_instead_of_raising(self):
        for key, value in (("code", {}), ("name", []), ("category", None), ("layer", []),
                           ("data_type", {}), ("dependencies", [{}]), ("dependencies", "A"),
                           ("field_path", "external..flag"), ("scoring_json", [])):
            with self.subTest(key=key):
                self.assertFalse(validate_screening_indicator({**definition(), key: value})["valid"])
        for key, value in (("type", {}), ("bands", None), ("bands", [1]), ("bands", []),
                           ("bands", [{"operator": [], "value": 1, "score": 2}])):
            with self.subTest(key=key, value=value):
                config = definition()
                config["scoring_json"][key] = value
                self.assertFalse(validate_screening_indicator(config)["valid"])

    def test_boolean_boundary_is_explicit_and_every_band_is_checked(self):
        config = definition()
        config["data_type"] = "boolean"
        config["scoring_json"] = {"type": "boolean_hit", "bands": [
            {"operator": "==", "value": False, "score": 3},
            {"operator": "==", "value": True, "score": 1}]}
        self.assertTrue(validate_screening_indicator(config)["valid"])
        config["scoring_json"]["bands"][1]["value"] = "false"
        report = validate_screening_indicator(config)
        self.assertFalse(report["valid"])
        self.assertIn("bands[1].value", " ".join(report["errors"]))

    def test_dependencies_and_expression_use_the_existing_security_parser(self):
        config = {**definition(), "layer": "derived", "field_path": None, "expression": "A / denominator", "dependencies": ["A"]}
        self.assertTrue(validate_screening_indicator(config)["valid"])
        for expression in ("A.__class__", "open('x')", "A +", "COUNT + 1"):
            self.assertFalse(validate_screening_indicator({**config, "expression": expression})["valid"])
        for dependencies in (["A", "A"], ["COUNT"], [{}]):
            self.assertFalse(validate_screening_indicator({**config, "dependencies": dependencies})["valid"])

    def test_ordered_numeric_bands_remain_first_match_and_require_sample_validation(self):
        config = definition()
        original = deepcopy(config)
        report = validate_screening_indicator(config)
        self.assertTrue(report["valid"])
        self.assertIn("按顺序首次命中", report["warnings"][0])
        self.assertEqual(config, original)

    def test_composite_input_paths_and_operators_match_the_existing_evaluator(self):
        config = definition()
        config["scoring_json"] = {"type": "composite_boolean", "input_fields": ["external.one", "external.two"], "bands": [
            {"operator": "both_true", "score": 1}, {"operator": "any_true", "score": 2}, {"operator": "none_true", "score": 3}]}
        self.assertTrue(validate_screening_indicator(config)["valid"])
        for fields in ([], "external.one", ["external.one", "external.one"], ["external.__proto__"], [{}]):
            changed = deepcopy(config)
            changed["scoring_json"]["input_fields"] = fields
            self.assertFalse(validate_screening_indicator(changed)["valid"])
        config["scoring_json"]["bands"][0]["operator"] = "=="
        self.assertFalse(validate_screening_indicator(config)["valid"])
