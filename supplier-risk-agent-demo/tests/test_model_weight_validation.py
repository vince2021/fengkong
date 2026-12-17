"""Invalid weights must not become drafts, published assets, or plausible scores."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select

import backend.database as database
from backend.db_models import AuditEventRecord, ModelChangeRecord, ModelReleaseRecord, RatingRunRecord, TenantAssetOverrideRecord
from backend.dependencies import demo_repository
from backend.main import app
from backend.model_governance import build_candidate_config, validate_and_assess
from backend.repository import clear_persistent_data, content_hash
from backend.tenant_runtime_assets import TenantRuntimeAssetResolver
from rating.decision_pipeline import _run_scoring_stage
from rating.model_weight_validation import describe_scoring_method, validate_model_weights, validate_weights
from rating.scorecard import rate_counterparty, score_generic_counterparty
from tests.database_support import IsolatedTestDatabase


def invalid_weights(config):
    keys = list(config["weights"])
    return {
        "negative_balanced": dict(zip(keys, [-0.1, 0.6, 0.3, 0.2])),
        "above_one_balanced": dict(zip(keys, [1.1, -0.1, 0, 0])),
        "nan": {**config["weights"], keys[0]: float("nan")},
        "infinity": {**config["weights"], keys[0]: float("inf")},
        "boolean": dict(zip(keys, [True, False, False, False])),
        "string": {key: str(value) for key, value in config["weights"].items()},
        "huge_integer": {**config["weights"], keys[0]: 10 ** 400},
        "missing": {keys[0]: 1},
        "extra": {**config["weights"], "unused": 0},
        "wrong_total": {**config["weights"], keys[0]: 0},
        "empty": {}, "null": None, "list": [1, 0, 0, 0],
    }


class ModelWeightDomainTest(unittest.TestCase):
    def test_scoring_description_follows_execution_branch_and_binding_precedence(self):
        for key, expected, uses_weights in (("general", "generic_weighted", True),
                ("corporate_credit_v2", "corporate_anchor_weighted", True),
                ("tech_enterprise_basic", "tech_additive", False)):
            with self.subTest(model=key):
                config = demo_repository.get_template(key)
                original = content_hash(config)
                method = describe_scoring_method(config)
                self.assertEqual((method["code"], method["model_weights_used"]), (expected, uses_weights))
                bound = {**config, "scorecard_binding": {"code": "SYNTHETIC-BOUND"}}
                self.assertEqual(describe_scoring_method(bound)["code"], "governed_scorecard")
                self.assertFalse(describe_scoring_method(bound)["model_weights_used"])
                self.assertEqual(describe_scoring_method(bound, without_binding=True), method)
                self.assertEqual(content_hash(config), original)

    def test_invalid_weights_fail_before_inputs_rules_or_pipeline_execution(self):
        config = demo_repository.get_template("general")
        for label, weights in invalid_weights(config).items():
            with self.subTest(label=label):
                candidate = {**deepcopy(config), "weights": weights}
                before = content_hash(candidate)
                self.assertFalse(validate_weights(weights)[0])
                with patch("rating.scorecard.calculate_dimension_scores", side_effect=AssertionError("must not score")), \
                     patch("rating.decision_pipeline.run_decision_pipeline", side_effect=AssertionError("must not start pipeline")):
                    for result in (
                        score_generic_counterparty({}, candidate),
                        rate_counterparty({}, candidate),
                        _run_scoring_stage({"counterparty": {}, "config": candidate}),
                        TenantRuntimeAssetResolver.execute_rating({}, {"model": {"config": candidate}, "pipeline": None}),
                        TenantRuntimeAssetResolver.execute_rating({}, {"model": {"config": candidate}, "pipeline": {"code": "unused"}}),
                    ):
                        self.assertFalse(result["ok"])
                        self.assertEqual(result["error_code"], "MODEL_WEIGHTS_INVALID")
                        self.assertNotIn("total_score", result)
                self.assertEqual(content_hash(candidate), before)

    def test_model_families_and_zero_weight_preserve_their_own_calculation(self):
        generic = demo_repository.get_template("general")
        generic["decision_pipeline_code"] = None
        generic["risk_screening_policy"] = {"enabled": False, "rules": []}
        generic["weights"] = {key: int(key == "external_risk") for key in generic["weights"]}
        sample = demo_repository.get_counterparty("cp_pharma_watch_001")
        self.assertTrue(validate_model_weights(generic)[0])
        self.assertEqual(score_generic_counterparty(sample, generic)["total_score"], 90.4)
        corporate = demo_repository.get_template("corporate_credit_v2")
        self.assertTrue(validate_model_weights(corporate)[0])
        corporate["weights"] = generic["weights"]
        self.assertFalse(validate_model_weights(corporate)[0])
        corporate["weights"] = {"business_financial_anchor": 1, "external_credit": 0, "transaction_behavior": 0}
        self.assertTrue(validate_model_weights(corporate)[0])
        self.assertTrue(_run_scoring_stage({"counterparty": demo_repository.get_counterparty("cp_inalfa_guangzhou_001"), "config": corporate})["ok"])
        tech = demo_repository.get_template("tech_enterprise_basic")
        # The additive tech scorer does not consume legacy model weights.
        tech["weights"] = {}
        self.assertTrue(validate_model_weights(tech)[0])
        self.assertEqual(_run_scoring_stage({"counterparty": demo_repository.get_counterparty("cp_tech_mid_001"), "config": tech})["total_score"], 90)
        self.assertTrue(validate_model_weights({"scorecard_binding": {"code": "BOUND-SCORECARD"}})[0])

    def test_governance_rejects_raw_invalid_weights_without_sample_execution(self):
        base = demo_repository.get_template("general")
        for label, weights in invalid_weights(base).items():
            with self.subTest(label=label):
                candidate = build_candidate_config(base, {"candidate_version": "SYNTHETIC-WEIGHTS-201",
                    "weights": weights, "thresholds": base["thresholds"], "strong_rules": base["strong_rules"],
                    "change_reason": "合成权重校验回归"})
                with patch("backend.model_governance.rate_counterparty", side_effect=AssertionError("must not score")):
                    validation, impact = validate_and_assess(base, candidate, [{}], "general")
                self.assertFalse(validation["valid"])
                self.assertEqual(impact["sample_count"], 0)


class ModelConfigurationApiTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = IsolatedTestDatabase()
        cls.db.start()
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.db.stop()

    def setUp(self):
        self.maker = {"Authorization": "Bearer dev-model-admin"}
        self.reviewer = {"Authorization": "Bearer dev-risk"}
        self.config = demo_repository.get_template("general")
        with database.SessionLocal() as session:
            clear_persistent_data(session)
            session.add(ModelReleaseRecord(id=str(uuid4()), template_key="general", model_version=self.config["version"],
                config_json=deepcopy(self.config), config_hash=content_hash(self.config), is_active=True, published_by="synthetic-test"))
            session.commit()

    def _counts(self):
        with database.SessionLocal() as session:
            return tuple(session.scalar(select(func.count()).select_from(model)) for model in
                (ModelChangeRecord, TenantAssetOverrideRecord, ModelReleaseRecord, AuditEventRecord, RatingRunRecord))

    def _platform_payload(self):
        return {"template_key": "general", "candidate_version": "SYNTHETIC-WEIGHTS-201",
            "change_reason": "合成权重发布校验回归", "weights": deepcopy(self.config["weights"]),
            "thresholds": self.config["thresholds"], "strong_rules": self.config["strong_rules"],
            "strategy_mapping": self.config["strategy_mapping"]}

    def _post_raw(self, url, payload, headers):
        # Exercise JSON parsers that accept NaN/Infinity; never return them in
        # error response bodies or save them to an asset record.
        return self.client.post(url, content=json.dumps(payload), headers={**headers, "Content-Type": "application/json"})

    def _binding(self):
        response = self.client.post("/api/v1/tenant-assets/bindings", headers=self.maker, json={
            "asset_type": "model", "asset_code": "general", "allow_tenant_override": True,
            "reason": "合成租户权重校验回归"})
        self.assertEqual(response.status_code, 201, response.text)

    def _override_payload(self, config=None):
        return {"asset_type": "model", "asset_code": "general", "config": config or self.config,
            "reason": "合成租户权重校验回归"}


class ModelWeightApiTest(ModelConfigurationApiTestCase):
    def test_invalid_creation_has_no_draft_release_or_audit_write(self):
        self._binding()
        before = self._counts()
        for label, weights in invalid_weights(self.config).items():
            with self.subTest(label=label):
                response = self._post_raw("/api/v1/model-governance/changes",
                    {**self._platform_payload(), "weights": weights}, self.maker)
                self.assertEqual(response.status_code, 422, response.text)
                response = self._post_raw("/api/v1/tenant-assets/overrides",
                    self._override_payload({**self.config, "weights": weights}), self.maker)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(self._counts(), before)

    def test_model_details_explain_actual_and_unbound_scoring_without_writes(self):
        before = self._counts()
        for key, expected, used in (("general", "generic_weighted", True),
                ("corporate_credit_v2", "corporate_anchor_weighted", True),
                ("tech_enterprise_basic", "tech_additive", False)):
            with self.subTest(model=key):
                response = self.client.get(f"/api/v1/models/{key}", headers=self.maker)
                self.assertEqual(response.status_code, 200, response.text)
                detail = response.json()
                self.assertEqual((detail["scoring_method"]["code"], detail["scoring_method"]["model_weights_used"]), (expected, used))
                self.assertEqual(detail["scoring_method"], detail["native_scoring_method"])
                self.assertEqual(detail["weights"], demo_repository.get_template(key)["weights"])
        self.assertEqual(self._counts(), before)

    def test_invalid_update_preserves_valid_draft_version_hash_and_audit(self):
        self._binding()
        response = self.client.post("/api/v1/model-governance/changes", headers=self.maker, json=self._platform_payload())
        self.assertEqual(response.status_code, 201, response.text)
        platform = response.json()
        response = self.client.post("/api/v1/tenant-assets/overrides", headers=self.maker, json=self._override_payload())
        self.assertEqual(response.status_code, 201, response.text)
        tenant = response.json()
        before = self._counts()
        for label in ("boolean", "string", "negative_balanced", "missing"):
            with self.subTest(label=label):
                weights = invalid_weights(self.config)[label]
                payload = self._platform_payload()
                payload.pop("template_key")
                payload.pop("candidate_version")
                payload.update(expected_row_version=platform["row_version"], weights=weights)
                response = self.client.put(f"/api/v1/model-governance/changes/{platform['id']}", headers=self.maker, json=payload)
                self.assertEqual(response.status_code, 422, response.text)
                response = self.client.put(f"/api/v1/tenant-assets/overrides/{tenant['id']}", headers=self.maker,
                    json={"config": {**self.config, "weights": weights}, "expected_row_version": tenant["row_version"], "reason": "合成错误权重更新回归"})
                self.assertEqual(response.status_code, 422, response.text)
                with database.SessionLocal() as session:
                    record = session.get(ModelChangeRecord, platform["id"])
                    self.assertEqual((record.row_version, content_hash(record.config_json)), (platform["row_version"], platform["validation"]["config_hash"]))
                    record = session.get(TenantAssetOverrideRecord, tenant["id"])
                    self.assertEqual((record.row_version, content_hash(record.config_json)), (tenant["row_version"], tenant["config_hash"]))
                self.assertEqual(self._counts(), before)

    def test_legacy_invalid_tenant_draft_cannot_submit_or_activate_but_can_be_rejected(self):
        self._binding()
        response = self.client.post("/api/v1/tenant-assets/overrides", headers=self.maker, json=self._override_payload())
        self.assertEqual(response.status_code, 201, response.text)
        draft = response.json()
        with database.SessionLocal() as session:
            record = session.get(TenantAssetOverrideRecord, draft["id"])
            record.config_json = {**self.config, "weights": invalid_weights(self.config)["negative_balanced"]}
            record.config_hash = content_hash(record.config_json)
            session.commit()
            version = record.row_version
        before = self._counts()
        response = self.client.post(f"/api/v1/tenant-assets/overrides/{draft['id']}/submit", headers=self.maker,
            json={"expected_row_version": version, "reason": "合成旧草稿提交检查"})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self._counts(), before)
        with database.SessionLocal() as session:
            record = session.get(TenantAssetOverrideRecord, draft["id"])
            self.assertEqual(record.status, "draft")
            record.status = "pending_review"
            session.commit()
            version = record.row_version
        response = self.client.post(f"/api/v1/tenant-assets/overrides/{draft['id']}/review", headers=self.reviewer,
            json={"expected_row_version": version, "decision": "approve", "comment": "合成旧草稿批准检查"})
        self.assertEqual(response.status_code, 422, response.text)
        response = self.client.post(f"/api/v1/tenant-assets/overrides/{draft['id']}/review", headers=self.reviewer,
            json={"expected_row_version": version, "decision": "reject", "comment": "合成错误草稿独立驳回"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "rejected")
        self.assertFalse(response.json()["is_active"])

    def test_platform_rechecks_legacy_configuration_and_validation_hash_at_submit_and_publish(self):
        response = self.client.post("/api/v1/model-governance/changes", headers=self.maker, json=self._platform_payload())
        self.assertEqual(response.status_code, 201, response.text)
        draft = response.json()
        with database.SessionLocal() as session:
            record = session.get(ModelChangeRecord, draft["id"])
            original = deepcopy(record.config_json)
            record.config_json = {**original, "weights": invalid_weights(self.config)["negative_balanced"]}
            record.validation_json = {**record.validation_json, "config_hash": content_hash(record.config_json)}
            session.commit()
            version = record.row_version
        before = self._counts()
        response = self.client.post(f"/api/v1/model-governance/changes/{draft['id']}/submit", headers=self.maker,
            json={"expected_row_version": version})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn("权重", response.text)
        self.assertEqual(self._counts(), before)
        with database.SessionLocal() as session:
            record = session.get(ModelChangeRecord, draft["id"])
            record.status = "pending_review"
            session.commit()
            version = record.row_version
        response = self.client.post(f"/api/v1/model-governance/changes/{draft['id']}/review", headers=self.reviewer,
            json={"expected_row_version": version, "decision": "publish", "comment": "合成旧草稿发布检查"})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self._counts(), before)
        # Valid numeric weights cannot reuse a stale validation snapshot either.
        with database.SessionLocal() as session:
            record = session.get(ModelChangeRecord, draft["id"])
            record.config_json = original
            record.status = "draft"
            session.commit()
            version = record.row_version
        response = self.client.post(f"/api/v1/model-governance/changes/{draft['id']}/submit", headers=self.maker,
            json={"expected_row_version": version})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn("哈希", response.text)

    def test_rehashed_invalid_active_release_fails_before_rating_is_saved(self):
        with database.SessionLocal() as session:
            record = session.scalar(select(ModelReleaseRecord).where(ModelReleaseRecord.is_active.is_(True)))
            record.config_json = {**self.config, "weights": {"external_risk": 1}}
            record.config_hash = content_hash(record.config_json)
            session.commit()
        before = self._counts()
        response = self.client.post("/api/v1/ratings/trace", headers=self.maker,
            json={"counterparty_id": "cp_pharma_watch_001", "template_key": "general"})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn("权重", response.text)
        self.assertEqual(self._counts(), before)

    def test_rollback_rejects_invalid_or_tampered_target_and_keeps_current_release(self):
        for label in ("invalid_weights", "tampered_hash"):
            with self.subTest(label=label):
                config = {**deepcopy(self.config), "version": f"SYNTHETIC-OLD-{label}"}
                if label == "invalid_weights":
                    config["weights"] = invalid_weights(self.config)["negative_balanced"]
                with database.SessionLocal() as session:
                    target = ModelReleaseRecord(id=str(uuid4()), template_key="general", model_version=config["version"],
                        config_json=config, config_hash=content_hash(config) if label == "invalid_weights" else "0" * 64,
                        is_active=False, published_by="synthetic-test")
                    session.add(target)
                    session.commit()
                    target_id = target.id
                before = self._counts()
                response = self.client.post(f"/api/v1/model-governance/releases/{target_id}/rollback", headers=self.reviewer,
                    json={"comment": "合成旧版本回滚安全检查"})
                self.assertEqual(response.status_code, 409, response.text)
                self.assertEqual(self._counts(), before)
                with database.SessionLocal() as session:
                    self.assertFalse(session.get(ModelReleaseRecord, target_id).is_active)
                    active = session.scalars(select(ModelReleaseRecord).where(ModelReleaseRecord.is_active.is_(True))).all()
                    self.assertEqual([record.model_version for record in active], [self.config["version"]])
