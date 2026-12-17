from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import unittest

from backend.decision_input_readiness import assess_decision_input, compare_model_input_readiness
from backend.decision_input_contract import INPUT_CONTRACT_VERSION
from backend.repository import content_hash
from rating.governed_scorecard import evaluate_scorecard_indicator


class DecisionInputReadinessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.templates = list(json.loads((root / "data/model_templates.json").read_text())["templates"].values())
        cls.counterparties = json.loads((root / "data/counterparties.json").read_text())

    def assess(self, data, config):
        return assess_decision_input(data, {"model": {"config": config, "runtime_config_hash": content_hash(config)}, "resolution_hash": "a" * 64})

    def test_legacy_missing_invalid_and_finite_numbers(self):
        sample = {"id": "supplier", "name": "测试", "counterparty_type": "supplier"}
        result = self.assess(sample, {})
        self.assertFalse(result["ready_for_scoring"])
        self.assertIn("external.registration_status", result["blocking_fields"])
        self.assertIn("requested_limit", result["degraded_fields"])
        for value in (True, "1", [], float("inf"), float("nan")):
            with self.subTest(value=value):
                sample["external"] = {"dishonesty_count": value}
                result = self.assess(sample, {})
                row = next(row for row in result["fields"] if row["field_path"] == "external.dishonesty_count")
                self.assertEqual(row["status"], "invalid")

    def test_fixed_graph_comparison_reports_new_bin_blockers_and_unchanged_coverage_honestly(self):
        config = {"scorecard_binding": {"config": {"indicators": [{
            "indicator_code": "CASH", "indicator_version": 1, "indicator_name": "现金",
            "field_path": "financial.cash", "weight": 100,
            "bins": [{"kind": "range", "lower": 0, "upper": 10, "lower_inclusive": True,
                "upper_inclusive": False, "score": 100, "label": "有效区间"}]}]}}}
        data = {"id": "CP-1", "name": "合成企业", "counterparty_type": "supplier", "financial": {"cash": 0}}
        before = self.assess(data, config)
        after = self.assess({**data, "financial": {"cash": 10}}, config)
        compared = compare_model_input_readiness(before, after)
        self.assertEqual(compared["new_blocking_fields"], ["financial.cash"])
        self.assertEqual(compared["available_delta"], -1)
        self.assertFalse(compared["after"]["ready_for_scoring"])
        same_status = compare_model_input_readiness(before, self.assess({**data, "financial": {"cash": 5}}, config))
        self.assertEqual(same_status["field_changes"], [])
        self.assertEqual(same_status["coverage_delta_percentage_points"], 0)
        for key in ("runtime_config_hash", "asset_resolution_hash", "input_contract_version"):
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    compare_model_input_readiness(before, {**after, key: "different"})

    def test_governed_bins_share_execution_and_do_not_mutate_input(self):
        indicator = {
            "indicator_code": "TEST", "indicator_version": 1, "indicator_name": "测试",
            "field_path": "financial.cash", "weight": 100,
            "bins": [
                {"kind": "range", "lower": 0, "upper": 10, "lower_inclusive": True, "upper_inclusive": False, "score": 100, "label": "0-10"},
                {"kind": "missing", "score": 50, "label": "缺失"},
            ],
        }
        config = {"scorecard_binding": {"config": {"indicators": [indicator]}}}
        data = {"id": "supplier", "name": "测试", "counterparty_type": "supplier"}
        original = deepcopy(data)
        first = self.assess(data, config)
        self.assertTrue(first["ready_for_scoring"])
        self.assertEqual(first["status"], "ready_with_degradation")
        self.assertEqual(data, original)
        self.assertEqual(first, self.assess(data, config))
        payload = {key: value for key, value in first.items() if key != "readiness_hash"}
        self.assertEqual(content_hash(payload), first["readiness_hash"])
        for value, ready in ((0, True), (9.9, True), (10, False), (-1, False), ("bad", False)):
            with self.subTest(value=value):
                data["financial"] = {"cash": value}
                result = self.assess(data, config)
                self.assertEqual(result["ready_for_scoring"], ready)
                if ready:
                    self.assertEqual(evaluate_scorecard_indicator(data, indicator)["bin_label"], "0-10")
        indicator["bins"].pop()
        self.assertIn("financial.cash", self.assess(original, config)["blocking_fields"])

    def test_corporate_missing_is_neutral_and_transaction_unavailability_visible(self):
        config = next(item for item in self.templates if item.get("scorecard_type") == "corporate_credit_v2")
        sample = {"id": "supplier", "name": "测试", "counterparty_type": "supplier"}
        result = self.assess(sample, config)
        self.assertTrue(result["ready_for_scoring"])
        self.assertEqual(result["status"], "ready_with_degradation")
        self.assertTrue(any(row["status"] == "unavailable" for row in result["fields"]))
        sample["corporate_profile"] = {"business": {"revenue_yi": "not-numeric"}}
        self.assertIn("corporate_profile.business.revenue_yi", self.assess(sample, config)["blocking_fields"])

    def test_tech_missing_domain_blocks_and_defaults_are_not_observed(self):
        config = {"scorecard_type": "tech_enterprise_basic"}
        data = {"id": "supplier", "name": "测试", "counterparty_type": "supplier"}
        self.assertIn("tech_enterprise", self.assess(data, config)["blocking_fields"])
        data["tech_enterprise"] = {"software_copyright_count": 0}
        result = self.assess(data, config)
        self.assertTrue(result["ready_for_scoring"])
        self.assertIn("tech_enterprise.invention_patent_count", result["degraded_fields"])
        data["tech_enterprise"]["invention_patent_count"] = None
        self.assertIn("tech_enterprise.invention_patent_count", self.assess(data, config)["blocking_fields"])

    def test_seed_models_and_counterparties_remain_compatible(self):
        for config in self.templates:
            for data in self.counterparties:
                if config.get("scorecard_type") == "tech_enterprise_basic" and not data.get("tech_enterprise"):
                    continue
                with self.subTest(model=config.get("key"), counterparty=data["id"]):
                    self.assertTrue(self.assess(data, config)["ready_for_scoring"])

    def test_native_contracts_cover_fields_without_changing_inputs_or_config(self):
        data = {"id": "contract", "name": "口径测试", "counterparty_type": "supplier"}
        for config in self.templates:
            with self.subTest(model=config.get("key")):
                original = deepcopy((data, config))
                result = self.assess(data, config)
                self.assertEqual((data, config), original)
                self.assertEqual(result["input_contract_version"], INPUT_CONTRACT_VERSION)
                self.assertEqual(result, self.assess(data, config))
                for row in result["fields"]:
                    contract = row["field_contract"]
                    self.assertEqual(contract["definition_status"], "documented", row["field_path"])
                    self.assertNotEqual(contract["label"], row["field_path"])
                    self.assertTrue(contract["source_basis"])
                    self.assertNotIn("actual_value", contract)
                self.assertEqual(content_hash({k:v for k,v in result.items() if k != "readiness_hash"}), result["readiness_hash"])

    def test_native_fraction_percent_and_currency_are_explicit(self):
        tech = {row["field_path"]: row["field_contract"] for row in self.assess({}, {"scorecard_type": "tech_enterprise_basic"})["fields"]}
        config = next(item for item in self.templates if item.get("scorecard_type") == "corporate_credit_v2")
        corporate = {row["field_path"]: row["field_contract"] for row in self.assess({}, config)["fields"]}
        self.assertEqual(tech["tech_enterprise.asset_liability_ratio"]["value_scale"], "fraction")
        self.assertIn("0.07", tech["tech_enterprise.asset_liability_ratio"]["note"])
        self.assertEqual(corporate["corporate_profile.financial.debt_to_assets_pct"]["value_scale"], "percent_points")
        self.assertIn("70%填写70", corporate["corporate_profile.financial.debt_to_assets_pct"]["note"])
        self.assertEqual(corporate["internal.invoice_match_rate"]["value_scale"], "fraction")
        self.assertEqual(tech["tech_enterprise.main_business_revenue"]["unit"], "元")
        self.assertIn("1000000", tech["tech_enterprise.main_business_revenue"]["note"])
        self.assertEqual(corporate["corporate_profile.business.revenue_yi"]["unit"], "亿元")
        self.assertIn("1亿元填写1", corporate["corporate_profile.business.revenue_yi"]["note"])
        self.assertEqual(tech["requested_limit"]["unit"], "元")
        self.assertEqual(tech["tech_enterprise.cash_reserve_to_three_expenses"]["value_scale"], "multiple")
        self.assertEqual(tech["id"]["import_target"], "counterparty_id")
        self.assertEqual(tech["tech_enterprise.main_business_revenue"]["import_target"], "extensions.tech_enterprise.main_business_revenue")
        self.assertEqual(corporate["corporate_profile.business.revenue_yi"]["import_target"], "extensions.corporate_profile.business.revenue_yi")

    def test_enumeration_and_current_native_definition_remain_version_specific(self):
        tech = {row["field_path"]: row["field_contract"] for row in self.assess({}, {"scorecard_type": "tech_enterprise_basic"})["fields"]}
        self.assertEqual(tech["tech_enterprise.controller_education_level"]["recognized_values"], ["none", "bachelor", "master", "doctor"])
        self.assertEqual(tech["tech_enterprise.specialized_new_enterprise_level"]["recognized_values"], ["none", "municipal", "provincial", "national"])
        self.assertEqual(tech["tech_enterprise.audited_financial_report"]["recognized_values"], ["true", "false"])
        config = deepcopy(next(item for item in self.templates if item.get("scorecard_type") == "corporate_credit_v2"))
        before = self.assess({}, config)
        item = config["indicator_model"]["dimensions"]["business_risk"]["groups"][0]["indicators"][0]
        item["label"] = "客户版本专属字段名称"
        item["unit"] = "自定义单位"
        after = self.assess({}, config)
        contract = next(row["field_contract"] for row in after["fields"] if row["field_path"] == item["path"])
        self.assertEqual(contract["label"], item["label"])
        self.assertEqual(contract["unit"], item["unit"])
        self.assertNotEqual(before["readiness_hash"], after["readiness_hash"])

    def test_governed_numeric_never_borrows_native_unit_and_null_bin_values_are_safe(self):
        numeric = {"indicator_code":"CUSTOM", "indicator_version":"v1", "indicator_name":"客户自定义金额", "field_path":"tech_enterprise.main_business_revenue", "data_type":"numeric", "weight":100,
                   "bins":[{"kind":"range", "lower":0, "upper":10, "score":100, "label":"低", "values":None}, {"kind":"missing", "score":50, "label":"缺失", "values":None}]}
        category = {"indicator_code":"CATEGORY", "indicator_version":"v1", "indicator_name":"客户自定义类别", "field_path":"provider.signal", "data_type":"categorical", "weight":100,
                    "bins":[{"kind":"category", "values":["a","b"], "score":100, "label":"优"}, {"kind":"missing", "values":None, "score":50, "label":"缺失"}]}
        config = {"scorecard_type":"tech_enterprise_basic", "scorecard_binding":{"config":{"indicators":[numeric,category]}}}
        original = deepcopy(config)
        result = self.assess({}, config)
        self.assertEqual(config, original)
        contracts = {row.get("indicator_code"):row["field_contract"] for row in result["fields"] if row.get("indicator_code")}
        self.assertIsNone(contracts["CUSTOM"]["unit"])
        self.assertEqual(contracts["CUSTOM"]["definition_status"], "needs_confirmation")
        self.assertEqual(contracts["CUSTOM"]["value_scale"], "unspecified")
        self.assertEqual(contracts["CUSTOM"]["input_type"], "number")
        self.assertEqual(contracts["CATEGORY"]["recognized_values"], ["a","b"])
        self.assertEqual(contracts["CATEGORY"]["input_type"], "scalar")
        self.assertIn("不接受对象或列表", contracts["CATEGORY"]["note"])
        self.assertIsNone(contracts["CATEGORY"]["import_target"])
        self.assertEqual(contracts["CATEGORY"]["definition_status"], "documented")
