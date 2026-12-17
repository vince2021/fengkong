"""Malformed observations must not become favorable bins or sample evidence."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from backend.decision_input_readiness import assess_decision_input
from backend.repository import content_hash
from backend.scorecard_development import _analyze_indicator, _score_sample
from backend.tenant_runtime_assets import TenantRuntimeAssetResolver
from rating.decision_pipeline import _run_scoring_stage
from rating.governed_scorecard import evaluate_scorecard_indicator, rate_governed_scorecard
from rating.scorecard_input import ScorecardInputError
from tests.test_scorecard_center import scorecard
from tests.test_scorecard_definition_validation import bound_model
from tests.test_model_weight_validation import ModelConfigurationApiTestCase


class GovernedScorecardInputTest(unittest.TestCase):
    def setUp(self):
        self.definition = scorecard("SYNTHETIC_SCORE_206")
        self.item = self.definition["indicators"][0]
        self.sample = {"id": "synthetic-208", "name": "合成输入回归", "counterparty_type": "supplier",
            "enterprise_risk": {"shareholder_change": 0}, "requested_limit": 10000}

    def readiness(self, sample, config):
        return assess_decision_input(sample, {"model": {"config": config,
            "runtime_config_hash": content_hash(config)}, "resolution_hash": "synthetic-208"})

    def assert_invalid(self, value, reason="FIELD_TYPE_INVALID"):
        self.sample["enterprise_risk"]["shareholder_change"] = value
        config = bound_model(self.definition)
        original = content_hash((self.sample, config))
        expected = {"field_path": self.item["field_path"], "expected_type":
            {"numeric":"number", "boolean":"boolean", "categorical":"scalar"}[self.item["data_type"]], "reason": reason}
        # Invalid primary data must stop before strategy actions or strong rules.
        with patch("rating.governed_scorecard.apply_strategy_mapping", side_effect=AssertionError("must not decide")):
            for result in (rate_governed_scorecard(self.sample, config),
                    _run_scoring_stage({"counterparty": self.sample, "config": config}),
                    TenantRuntimeAssetResolver.execute_rating(self.sample, {"model": {"config": config}, "pipeline": None})):
                self.assertFalse(result["ok"])
                self.assertEqual(result["error_code"], "RATING_INPUT_INVALID")
                self.assertEqual(result["input_errors"], [expected])
                self.assertNotIn("total_score", result)
                json.dumps(result, allow_nan=False)
        ready = self.readiness(self.sample, config)
        row = next(row for row in ready["fields"] if row.get("indicator_code"))
        self.assertFalse(ready["ready_for_scoring"])
        self.assertEqual(row["reason"], reason)
        self.assertEqual(row["expected_type"], expected["expected_type"])
        json.dumps(ready, allow_nan=False)
        self.assertIsNone(_score_sample(self.definition, self.sample))
        analysis = _analyze_indicator(self.item, [{"sample": self.sample, "event": True}], 1, 0)
        self.assertEqual((analysis["sample_count"], analysis["unmatched_count"], analysis["missing_count"]), (0, 1, 0))
        self.assertEqual(content_hash((self.sample, config)), original)

    def test_numeric_rejects_coercion_nonfinite_and_huge_values_even_in_unbounded_bins(self):
        self.item["bins"] = [{"kind":"range", "lower":None, "upper":None, "score":80, "label":"无界"},
            {"kind":"missing", "score":0, "label":"缺失"}]
        for value in (True, False, "0", "12.5", "NaN", "Infinity", float("nan"), float("inf"),
                      float("-inf"), 10 ** 400, {}, [], ""):
            with self.subTest(type=type(value).__name__):
                self.assert_invalid(value)

    def test_boolean_requires_actual_bool_and_retains_false_bin(self):
        self.item["data_type"] = "boolean"
        self.item["bins"] = [{"kind":"category", "values":[True], "score":80, "label":"是"},
            {"kind":"category", "values":["false"], "score":20, "label":"否"},
            {"kind":"missing", "score":0, "label":"缺失"}]
        for value in ("true", "false", 0, 1, {}, [], float("nan"), 10 ** 400):
            with self.subTest(type=type(value).__name__):
                self.assert_invalid(value)
        for value, label in ((True,"是"), (False,"否")):
            self.sample["enterprise_risk"]["shareholder_change"] = value
            self.assertEqual(evaluate_scorecard_indicator(self.sample, self.item)["bin_label"], label)
            self.assertTrue(self.readiness(self.sample, bound_model(self.definition))["ready_for_scoring"])
            self.assertTrue(rate_governed_scorecard(self.sample, bound_model(self.definition))["ok"])

    def test_categories_preserve_finite_scalars_case_and_whitespace_but_reject_structures(self):
        self.item["data_type"] = "categorical"
        self.item["bins"] = [{"kind":"category", "values":["NORMAL", 1, False], "score":80, "label":"已知"},
            {"kind":"category", "values":["watch"], "score":20, "label":"关注"},
            {"kind":"missing", "score":0, "label":"缺失"}]
        for value in (" normal ", "NORMAL", 1, "1", False, "False"):
            self.sample["enterprise_risk"]["shareholder_change"] = value
            detail = evaluate_scorecard_indicator(self.sample, self.item)
            self.assertEqual(detail["bin_label"], "已知")
            self.assertEqual(detail["actual_value"], value)
            self.assertTrue(self.readiness(self.sample, bound_model(self.definition))["ready_for_scoring"])
            self.assertEqual(_score_sample(self.definition, self.sample), 100)
        for value in ({}, [], {"status":"normal"}, float("inf"), float("nan"), 10 ** 400):
            with self.subTest(type=type(value).__name__):
                self.assert_invalid(value)
        self.assert_invalid("unknown", "NO_MATCHING_BIN")
        self.assert_invalid("", "NO_MATCHING_BIN")

    def test_missing_and_zero_remain_distinct_and_unmatched_ranges_block(self):
        for value, label, missing in ((None,"缺失",True), (0,"无变更",False), (1,"有变更",False)):
            self.sample["enterprise_risk"]["shareholder_change"] = value
            detail = evaluate_scorecard_indicator(self.sample, self.item)
            self.assertEqual((detail["bin_label"], detail["missing"]), (label,missing))
            self.assertTrue(self.readiness(self.sample, bound_model(self.definition))["ready_for_scoring"])
        self.sample.pop("enterprise_risk")
        self.assertTrue(evaluate_scorecard_indicator(self.sample, self.item)["missing"])
        self.item["bins"].pop()
        with self.assertRaises(ScorecardInputError) as error:
            evaluate_scorecard_indicator(self.sample, self.item)
        self.assertEqual(error.exception.issue["reason"], "FIELD_REQUIRED")
        self.assertFalse(self.readiness(self.sample, bound_model(self.definition))["ready_for_scoring"])
        self.setUp()
        self.item["bins"][0]["lower"] = 0
        self.assert_invalid(-1, "NO_MATCHING_BIN")

    def test_all_invalid_indicators_are_reported_without_observation_values(self):
        second = deepcopy(self.item)
        second.update(indicator_code="OTHER", field_path="enterprise_risk.other")
        self.definition["indicators"].append(second)
        self.sample["enterprise_risk"] = {"shareholder_change":"0", "other":True}
        result = rate_governed_scorecard(self.sample, bound_model(self.definition))
        self.assertEqual([row["field_path"] for row in result["input_errors"]], [self.item["field_path"], second["field_path"]])
        self.assertTrue(all(set(row) == {"field_path","expected_type","reason"} for row in result["input_errors"]))


class GovernedScorecardInputApiTest(ModelConfigurationApiTestCase):
    def test_real_rating_endpoints_return_field_errors_without_saving_rating(self):
        from sqlalchemy import select
        import backend.database as database
        from backend.db_models import ModelReleaseRecord
        from backend.scorecard_repository import ScorecardRepository
        definition = scorecard("SYNTHETIC208_API")
        with database.SessionLocal() as session:
            repository = ScorecardRepository(session)
            draft = repository.create_draft(definition, "合成实际输入校验回归", "synthetic-maker", "合成制作者")
            submitted = repository.submit(draft["id"], draft["row_version"], "synthetic-maker", False)
            repository.review(draft["id"], submitted["row_version"], "publish", "合成独立复核通过", "synthetic-reviewer", "合成复核人")
            asset = repository.list_assets()[0]
            record = session.scalar(select(ModelReleaseRecord).where(ModelReleaseRecord.template_key == "general"))
            config = deepcopy(record.config_json)
            config["scorecard_binding"] = {"scorecard_asset_id":asset["id"], "code":asset["code"],
                "version":asset["version"], "config":definition, "config_hash":content_hash(definition)}
            config["strong_rules"] = []
            config["decision_pipeline_code"] = None
            config["risk_screening_policy"] = {"enabled":False, "rules":[]}
            # Simulate an existing active binding; this test does not bypass a
            # candidate's validation-evidence gate or publish an actual model.
            record.config_json = config
            record.config_hash = content_hash(config)
            session.commit()
        manager = {"Authorization":"Bearer dev-manager"}
        created = self.client.post("/api/v1/counterparties", headers=manager, json={
            "counterparty_id":"cp_synthetic208", "credit_code":"SYNTHETIC208CODE", "name":"合成评分输入企业",
            "counterparty_type":"supplier", "extensions":{"enterprise_risk":{"shareholder_change":"0"}},
            "reason":"建立合成输入类型校验资料"})
        self.assertEqual(created.status_code, 201, created.text)
        before = self._counts()
        for endpoint in ("run", "trace"):
            response = self.client.post(f"/api/v1/ratings/{endpoint}", headers=manager,
                json={"counterparty_id":"cp_synthetic208", "template_key":"general"})
            self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(response.json()["detail"]["code"], "RATING_INPUT_INVALID")
            self.assertEqual(response.json()["detail"]["input_errors"], [{"field_path":"enterprise_risk.shareholder_change",
                "expected_type":"number", "reason":"FIELD_TYPE_INVALID"}])
        self.assertEqual(self._counts(), before)
