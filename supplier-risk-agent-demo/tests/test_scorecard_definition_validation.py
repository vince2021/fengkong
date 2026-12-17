"""Invalid scorecard assets cannot become plausible scores or approved overrides."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from sqlalchemy import select

import backend.database as database
from backend.db_models import ModelChangeRecord, ModelReleaseRecord, ScorecardDefinition, TenantAssetOverrideRecord
from backend.repository import content_hash
from backend.scorecard_repository import ScorecardRepository
from backend.tenant_asset_repository import TenantAssetError, TenantAssetRepository
from backend.tenant_runtime_assets import TenantRuntimeAssetResolver
from rating.decision_pipeline import _run_scoring_stage
from rating.governed_scorecard import rate_governed_scorecard, validate_scorecard_binding
from rating.scorecard_validation import validate_scorecard
from tests.test_model_weight_validation import ModelConfigurationApiTestCase
from tests.test_scorecard_center import scorecard


def invalid_definitions():
    base = scorecard("SYNTHETIC_SCORE_206")
    cases = {}
    for field in ("weight", "score", "lower", "woe"):
        for label, value in (("nan", float("nan")), ("inf", float("inf")),
                             ("bool", True), ("string", "1"), ("huge", 10 ** 400)):
            config = deepcopy(base)
            target = config["indicators"][0] if field == "weight" else config["indicators"][0]["bins"][0]
            target[field] = value
            cases[f"{field}_{label}"] = config
    for label, value in (("nan", float("nan")), ("inf", float("inf")), ("bool", True), ("string", "900")):
        config = deepcopy(base)
        config["score_scale"]["max"] = value
        cases[f"scale_{label}"] = config
    for label, key, value in (("indicator_object", "indicators", [None]),
                             ("indicator_list", "indicators", {}), ("scale_object", "score_scale", [1]),
                             ("direction_number", "score_scale", {"min": 300, "max": 900, "higher_is_better": 0})):
        cases[label] = {**deepcopy(base), key: value}
    for label, value in (("bins_list", {}), ("bin_object", [None]), ("missing_bin", base["indicators"][0]["bins"][:2])):
        config = deepcopy(base)
        config["indicators"][0]["bins"] = deepcopy(value)
        cases[label] = config
    config = deepcopy(base)
    config["score_scale"] = {"min": -10 ** 308, "max": 10 ** 308}
    cases["scale_span_overflow"] = config
    return cases


def bound_model(definition):
    # A synthetic complete binding; recomputing its hash must not confer validity.
    from backend.dependencies import demo_repository
    config = demo_repository.get_template("general")
    config["strong_rules"] = []
    config["scorecard_binding"] = {"scorecard_asset_id": "synthetic-206", "code": "SYNTHETIC_SCORE_206",
        "version": 1, "config": deepcopy(definition), "config_hash": content_hash(definition)}
    return config


class ScorecardDefinitionDomainTest(unittest.TestCase):
    def test_invalid_definitions_fail_before_scoring_even_with_matching_hash(self):
        sample = {"id": "synthetic", "enterprise_risk": {"shareholder_change": 0}}
        for label, definition in invalid_definitions().items():
            with self.subTest(label=label):
                original = content_hash(definition)
                validation = validate_scorecard(definition)
                self.assertFalse(validation["valid"])
                json.dumps(validation, allow_nan=False)
                config = bound_model(definition)
                self.assertTrue(validate_scorecard_binding(config["scorecard_binding"]))
                with patch("rating.governed_scorecard.evaluate_scorecard_indicator", side_effect=AssertionError("must not score")):
                    for result in (rate_governed_scorecard(sample, config),
                            _run_scoring_stage({"config": config, "counterparty": sample}),
                            TenantRuntimeAssetResolver.execute_rating(sample, {"model": {"config": config}, "pipeline": None})):
                        self.assertFalse(result["ok"])
                        self.assertEqual(result["error_code"], "SCORECARD_CONFIG_INVALID")
                        self.assertNotIn("total_score", result)
                self.assertEqual(content_hash(definition), original)

    def test_malformed_definition_and_binding_do_not_raise(self):
        for definition in (None, [], "invalid", {"indicators": [None]}, {"indicators": [{"field_path": [], "data_type": []}]}):
            with self.subTest(definition=definition):
                self.assertFalse(validate_scorecard(definition)["valid"])
                config = bound_model(definition)
                self.assertFalse(rate_governed_scorecard({}, config)["ok"])
        self.assertFalse(rate_governed_scorecard({}, {"thresholds": {}, "strong_rules": []})["ok"])

    def test_normal_zero_missing_and_reverse_direction_keep_existing_algorithm(self):
        from backend.dependencies import demo_repository
        sample = demo_repository.get_counterparty("cp_pharma_watch_001")
        definition = scorecard("SYNTHETIC_SCORE_206")
        config = bound_model(definition)
        for value, expected, scaled in ((0, 100, 900), (2, 14.3, 385.71), (None, 0, 300)):
            with self.subTest(value=value):
                sample["enterprise_risk"] = {"shareholder_change": value}
                result = rate_governed_scorecard(sample, config)
                self.assertTrue(result["ok"], result)
                self.assertEqual((result["total_score"], result["scorecard_score"]), (expected, scaled))
        definition["score_scale"]["higher_is_better"] = False
        sample["enterprise_risk"] = {"shareholder_change": 2}
        result = rate_governed_scorecard(sample, bound_model(definition))
        self.assertEqual((result["total_score"], result["scorecard_score"]), (85.7, 814.29))
        definition["score_scale"].pop("higher_is_better")
        self.assertTrue(validate_scorecard(definition)["valid"])

    def test_enumeration_collisions_use_runtime_case_and_whitespace_semantics(self):
        definition = scorecard("SYNTHETIC_SCORE_206")
        item = definition["indicators"][0]
        item["data_type"] = "categorical"
        item["bins"] = [{"kind": "category", "label": "一档", "values": ["NORMAL"], "score": 80},
            {"kind": "category", "label": "二档", "values": [" normal "], "score": 20},
            {"kind": "missing", "label": "缺失", "score": 0}]
        self.assertFalse(validate_scorecard(definition)["valid"])
        item["bins"][1]["values"] = ["watch"]
        self.assertTrue(validate_scorecard(definition)["valid"])

    def test_finite_but_overflowing_weighted_calculation_cannot_be_clamped_to_100(self):
        definition = scorecard("SYNTHETIC_SCORE_206")
        definition["indicators"][0]["bins"][0]["score"] = 1e308
        self.assertTrue(validate_scorecard(definition)["valid"])
        result = rate_governed_scorecard({"enterprise_risk": {"shareholder_change": 0}}, bound_model(definition))
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_code"], "SCORECARD_CALCULATION_INVALID")
        self.assertNotIn("total_score", result)


class ScorecardDefinitionApiTest(ModelConfigurationApiTestCase):
    def _create_valid_asset(self):
        definition = scorecard("SYNTHETIC_SCORE_206")
        with database.SessionLocal() as session:
            repository = ScorecardRepository(session)
            draft = repository.create_draft(definition, "合成评分卡校验回归", "synthetic-maker", "合成制作者")
            submitted = repository.submit(draft["id"], draft["row_version"], "synthetic-maker", False)
            repository.review(draft["id"], submitted["row_version"], "publish", "合成评分卡独立复核", "synthetic-reviewer", "合成复核人")
            self.asset = repository.list_assets()[0]
        response = self.client.post("/api/v1/tenant-assets/bindings", headers=self.maker, json={
            "asset_type": "scorecard", "asset_code": definition["code"], "allow_tenant_override": True, "reason": "合成评分卡覆盖校验"})
        self.assertEqual(response.status_code, 201, response.text)
        return definition

    def test_invalid_platform_and_tenant_creations_have_no_business_writes(self):
        self._create_valid_asset()
        before = self._counts()
        for label, definition in invalid_definitions().items():
            with self.subTest(label=label):
                platform = self._post_raw("/api/v1/indicator-center/scorecard-changes",
                    {"definition": definition, "change_reason": "合成错误配置拒绝检查"}, self.maker)
                self.assertEqual(platform.status_code, 422, platform.text)
                tenant = self._post_raw("/api/v1/tenant-assets/overrides", {"asset_type": "scorecard",
                    "asset_code": "SYNTHETIC_SCORE_206", "config": definition, "reason": "合成错误覆盖拒绝检查"}, self.maker)
                self.assertEqual(tenant.status_code, 422, tenant.text)
                self.assertEqual(self._counts(), before)

    def test_invalid_update_keeps_original_platform_and_tenant_drafts(self):
        definition = self._create_valid_asset()
        platform = self.client.post("/api/v1/indicator-center/scorecard-changes", headers=self.maker,
            json={"definition": definition, "change_reason": "合成合法平台草稿"}).json()
        tenant = self.client.post("/api/v1/tenant-assets/overrides", headers=self.maker, json={"asset_type": "scorecard",
            "asset_code": definition["code"], "config": definition, "reason": "合成合法租户草稿"}).json()
        before = self._counts()
        for label in ("score_nan", "lower_nan", "weight_bool", "scale_inf"):
            with self.subTest(label=label):
                invalid = invalid_definitions()[label]
                response = self.client.put(f"/api/v1/indicator-center/scorecard-changes/{platform['id']}", headers=self.maker,
                    content=json.dumps({"expected_row_version": platform["row_version"], "definition": invalid, "change_reason": "合成错误平台更新"}))
                self.assertEqual(response.status_code, 422, response.text)
                response = self.client.put(f"/api/v1/tenant-assets/overrides/{tenant['id']}", headers=self.maker,
                    content=json.dumps({"expected_row_version": tenant["row_version"], "config": invalid, "reason": "合成错误租户更新"}))
                self.assertEqual(response.status_code, 422, response.text)
                with database.SessionLocal() as session:
                    record = session.get(ModelChangeRecord, platform["id"])
                    self.assertEqual((record.row_version, content_hash(record.config_json)), (platform["row_version"], content_hash(platform["definition"])))
                    record = session.get(TenantAssetOverrideRecord, tenant["id"])
                    self.assertEqual((record.row_version, record.config_hash), (tenant["row_version"], tenant["config_hash"]))
                self.assertEqual(self._counts(), before)

    def test_active_historical_and_candidate_resolution_reject_corrupt_scorecard(self):
        definition = self._create_valid_asset()
        config = bound_model(definition)
        with database.SessionLocal() as session:
            active = session.scalar(select(ModelReleaseRecord).where(ModelReleaseRecord.is_active.is_(True)))
            active.config_json = deepcopy(config)
            active.config_hash = content_hash(config)
            asset = session.get(ScorecardDefinition, self.asset["id"])
            asset.config_json = invalid_definitions()["score_nan"]
            asset.config_hash = content_hash(asset.config_json)
            session.commit()
        with database.SessionLocal() as session:
            from backend.dependencies import demo_repository
            resolver = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository)
            for historical in (False, True):
                with self.subTest(historical=historical):
                    with self.assertRaises(TenantAssetError) as raised:
                        resolver.resolve_model("tenant-demo-hengxin", "general", allow_historical=historical)
                    self.assertEqual(raised.exception.code, "SCORECARD_CONFIG_INVALID")
            with self.assertRaises(TenantAssetError) as raised:
                resolver.resolve_config_graph("tenant-demo-hengxin", "general", config, "SYNTHETIC-206",
                    source_scope="candidate", asset_id="synthetic")
            self.assertEqual(raised.exception.code, "SCORECARD_CONFIG_INVALID")

    def test_legacy_invalid_tenant_draft_cannot_submit_or_approve_and_can_be_rejected(self):
        definition = self._create_valid_asset()
        response = self.client.post("/api/v1/tenant-assets/overrides", headers=self.maker, json={"asset_type": "scorecard",
            "asset_code": definition["code"], "config": definition, "reason": "合成旧草稿复验"})
        self.assertEqual(response.status_code, 201, response.text)
        draft = response.json()
        with database.SessionLocal() as session:
            record = session.get(TenantAssetOverrideRecord, draft["id"])
            record.config_json = invalid_definitions()["lower_nan"]
            record.config_hash = content_hash(record.config_json)
            session.commit()
            version = record.row_version
        before = self._counts()
        response = self.client.post(f"/api/v1/tenant-assets/overrides/{draft['id']}/submit", headers=self.maker,
            json={"expected_row_version": version, "reason": "合成旧草稿提交复验"})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self._counts(), before)
        with database.SessionLocal() as session:
            record = session.get(TenantAssetOverrideRecord, draft["id"])
            record.status = "pending_review"
            session.commit()
            version = record.row_version
        response = self.client.post(f"/api/v1/tenant-assets/overrides/{draft['id']}/review", headers=self.reviewer,
            json={"expected_row_version": version, "decision": "approve", "comment": "合成旧草稿批准复验"})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self._counts(), before)
        response = self.client.post(f"/api/v1/tenant-assets/overrides/{draft['id']}/review", headers=self.reviewer,
            json={"expected_row_version": version, "decision": "reject", "comment": "拒绝错误旧配置并保留历史"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "rejected")

    def test_legacy_model_binding_is_rechecked_before_submit_and_publish(self):
        response = self.client.post("/api/v1/model-governance/changes", headers=self.maker, json=self._platform_payload())
        self.assertEqual(response.status_code, 201, response.text)
        draft = response.json()
        with database.SessionLocal() as session:
            record = session.get(ModelChangeRecord, draft["id"])
            record.config_json = {**record.config_json, "scorecard_binding": bound_model(invalid_definitions()["score_nan"])["scorecard_binding"]}
            record.validation_json = {**record.validation_json, "config_hash": content_hash(record.config_json)}
            session.commit()
            version = record.row_version
        before = self._counts()
        response = self.client.post(f"/api/v1/model-governance/changes/{draft['id']}/submit", headers=self.maker,
            json={"expected_row_version": version})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn("评分卡配置", response.json()["detail"])
        self.assertEqual(self._counts(), before)
        with database.SessionLocal() as session:
            record = session.get(ModelChangeRecord, draft["id"])
            record.status = "pending_review"
            session.commit()
            version = record.row_version
        response = self.client.post(f"/api/v1/model-governance/changes/{draft['id']}/review", headers=self.reviewer,
            json={"expected_row_version": version, "decision": "publish", "comment": "合成错误绑定发布复验"})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn("评分卡配置", response.json()["detail"])
        self.assertEqual(self._counts(), before)
