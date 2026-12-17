"""Threshold integrity must precede scoring, publication, and rollback."""
from copy import deepcopy
import unittest
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

import backend.database as database
from backend.db_models import ModelChangeRecord, ModelReleaseRecord, TenantAssetOverrideRecord
from backend.dependencies import demo_repository
from backend.model_governance import build_candidate_config, validate_and_assess
from backend.repository import content_hash
from backend.tenant_asset_repository import TenantAssetError, TenantAssetRepository
from backend.tenant_runtime_assets import TenantRuntimeAssetResolver
from rating.decision_pipeline import _run_scoring_stage
from rating.model_threshold_validation import describe_model_thresholds, validate_model_thresholds
from rating.scorecard import rate_counterparty, score_generic_counterparty
from tests.test_model_weight_validation import ModelConfigurationApiTestCase


def invalid_thresholds(config):
    base = config["thresholds"]
    return {
        "nan": {**base, "major_litigation_amount": float("nan")},
        "infinite": {**base, "major_litigation_amount": float("inf")},
        "bool": {**base, "dishonesty_count": False},
        "string": {**base, "major_litigation_amount": "5000000"},
        "huge_integer": {**base, "major_litigation_amount": 10 ** 400},
        "negative": {**base, "major_litigation_amount": -1},
        "null_value": {**base, "overdue_rate": None},
        "missing": {key: value for key, value in base.items() if key != "invoice_match_rate"},
        "empty": {}, "null_object": None, "list": [1, 2],
        "unused_nan": {**base, "unused_custom_threshold": float("nan")},
    }


class ModelThresholdDomainTest(unittest.TestCase):
    def test_invalid_thresholds_fail_before_scoring_inputs_and_downstream_rules(self):
        base = demo_repository.get_template("general")
        for label, thresholds in invalid_thresholds(base).items():
            with self.subTest(label=label):
                config = {**deepcopy(base), "thresholds": thresholds}
                original = content_hash(config)
                self.assertFalse(validate_model_thresholds(config)[0])
                with patch("rating.scorecard.calculate_dimension_scores", side_effect=AssertionError("must not score")), \
                     patch("rating.decision_pipeline.run_decision_pipeline", side_effect=AssertionError("must not start pipeline")):
                    for result in (rate_counterparty({}, config), score_generic_counterparty({}, config),
                            _run_scoring_stage({"counterparty": {}, "config": config}),
                            TenantRuntimeAssetResolver.execute_rating({}, {"model": {"config": config}, "pipeline": None}),
                            TenantRuntimeAssetResolver.execute_rating({}, {"model": {"config": config}, "pipeline": {"code": "unused"}})):
                        self.assertFalse(result["ok"])
                        self.assertEqual(result["error_code"], "MODEL_THRESHOLDS_INVALID")
                        self.assertNotIn("total_score", result)
                self.assertEqual(content_hash(config), original)

    def test_governance_does_not_assess_samples_with_invalid_thresholds(self):
        base = demo_repository.get_template("general")
        for label, thresholds in invalid_thresholds(base).items():
            with self.subTest(label=label):
                candidate = build_candidate_config(base, {"candidate_version": "SYNTHETIC-THRESHOLDS-204",
                    "weights": base["weights"], "thresholds": thresholds, "strong_rules": base["strong_rules"],
                    "change_reason": "合成阈值校验回归"})
                with patch("backend.model_governance.rate_counterparty", side_effect=AssertionError("must not score")):
                    validation, impact = validate_and_assess(base, candidate, [{}], "general")
                self.assertFalse(validation["valid"])
                self.assertEqual(impact["sample_count"], 0)

    def test_legal_zero_and_signed_corporate_thresholds_keep_existing_policy(self):
        config = demo_repository.get_template("general")
        config["thresholds"]["major_litigation_amount"] = 0
        sample = demo_repository.get_counterparty("cp_pharma_watch_001")
        self.assertTrue(validate_model_thresholds(config)[0])
        self.assertEqual(score_generic_counterparty(sample, config)["total_score"], 90)
        sample["external"]["major_litigation_amount"] = 0
        self.assertEqual(score_generic_counterparty(sample, config)["total_score"], 97.2)
        corporate = demo_repository.get_template("corporate_credit_v2")
        corporate["thresholds"].update(revenue_decline_pct=-35, profit_decline_pct=-40)
        self.assertTrue(validate_model_thresholds(corporate)[0])
        self.assertTrue(_run_scoring_stage({"config": corporate,
            "counterparty": demo_repository.get_counterparty("cp_inalfa_guangzhou_001")})["ok"])
        # Preserve the existing platform policy for custom signed fields.
        base = {**corporate, "thresholds": {**corporate["thresholds"], "custom_signed": -2}}
        candidate = {**base, "thresholds": {**base["thresholds"], "custom_signed": -3}}
        self.assertTrue(validate_model_thresholds(candidate, base=base)[0])
        self.assertFalse(validate_model_thresholds(candidate, base={**base, "thresholds": {"custom_signed": 2}})[0])

    def test_native_rule_references_are_checked_and_disabled_rules_do_not_require_values(self):
        config = demo_repository.get_template("tech_enterprise_basic")
        config["strong_rules"] = [{"id": "SYNTHETIC-CUSTOM", "conditions": [{"value_ref": "thresholds.custom"}]}]
        self.assertFalse(validate_model_thresholds(config)[0])
        config["strong_rules"][0]["enabled"] = False
        self.assertTrue(validate_model_thresholds(config)[0])
        config["strong_rules"][0]["enabled"] = True
        config["thresholds"]["custom"] = 0
        self.assertTrue(validate_model_thresholds(config)[0])

    def test_specialized_scorers_reject_nonfinite_metadata_without_generic_missing_field_policy(self):
        for key, identifier in (("tech_enterprise_basic", "cp_tech_mid_001"),
                                ("corporate_credit_v2", "cp_inalfa_guangzhou_001")):
            with self.subTest(model=key):
                config = demo_repository.get_template(key)
                config["thresholds"]["major_litigation_amount"] = float("nan")
                result = _run_scoring_stage({"config": config, "counterparty": demo_repository.get_counterparty(identifier)})
                self.assertFalse(result["ok"])
                self.assertEqual(result["error_code"], "MODEL_THRESHOLDS_INVALID")
        bound = {"scorecard_binding": {"code": "SYNTHETIC"}, "thresholds": {}, "strong_rules": []}
        self.assertTrue(validate_model_thresholds(bound)[0])

    def test_descriptions_keep_ratio_and_percentage_units_and_do_not_invent_scoring_usage(self):
        generic = demo_repository.get_template("general")
        rows = {row["key"]: row for row in describe_model_thresholds(generic)}
        self.assertTrue(rows["overdue_rate"]["native_scoring_used"])
        self.assertEqual(rows["overdue_rate"]["value_scale"], "ratio")
        corporate = demo_repository.get_template("corporate_credit_v2")
        rows = {row["key"]: row for row in describe_model_thresholds(corporate)}
        self.assertEqual(rows["revenue_decline_pct"]["value_scale"], "percentage")
        self.assertTrue(rows["revenue_decline_pct"]["allow_negative"])
        self.assertFalse(rows["revenue_decline_pct"]["native_scoring_used"])
        bound = {**generic, "scorecard_binding": {"code": "SYNTHETIC"}}
        self.assertFalse(any(row["native_scoring_used"] for row in describe_model_thresholds(bound)))
        self.assertTrue(all(row["native_scoring_used"] for row in describe_model_thresholds(bound, without_binding=True)))


class ModelThresholdApiTest(ModelConfigurationApiTestCase):
    def test_invalid_create_does_not_save_draft_release_or_audit(self):
        self._binding()
        before = self._counts()
        for label, thresholds in invalid_thresholds(self.config).items():
            with self.subTest(label=label):
                response = self._post_raw("/api/v1/model-governance/changes",
                    {**self._platform_payload(), "thresholds": thresholds}, self.maker)
                self.assertEqual(response.status_code, 422, response.text)
                response = self._post_raw("/api/v1/tenant-assets/overrides",
                    self._override_payload({**self.config, "thresholds": thresholds}), self.maker)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(self._counts(), before)

    def test_invalid_update_preserves_valid_draft_and_zero_threshold_roundtrips(self):
        self._binding()
        config = deepcopy(self.config)
        config["thresholds"]["major_litigation_amount"] = 0
        payload = {**self._platform_payload(), "thresholds": config["thresholds"]}
        response = self.client.post("/api/v1/model-governance/changes", headers=self.maker, json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        platform = response.json()
        response = self.client.post("/api/v1/tenant-assets/overrides", headers=self.maker, json=self._override_payload(config))
        self.assertEqual(response.status_code, 201, response.text)
        tenant = response.json()
        self.assertEqual(tenant["config"]["thresholds"]["major_litigation_amount"], 0)
        before = self._counts()
        for label in ("bool", "string", "negative", "missing"):
            with self.subTest(label=label):
                thresholds = invalid_thresholds(self.config)[label]
                update = {key: value for key, value in payload.items() if key not in {"template_key", "candidate_version"}}
                update.update(expected_row_version=platform["row_version"], thresholds=thresholds)
                response = self.client.put(f"/api/v1/model-governance/changes/{platform['id']}", headers=self.maker, json=update)
                self.assertEqual(response.status_code, 422, response.text)
                response = self.client.put(f"/api/v1/tenant-assets/overrides/{tenant['id']}", headers=self.maker,
                    json={"config": {**config, "thresholds": thresholds}, "expected_row_version": tenant["row_version"], "reason": "合成错误阈值更新检查"})
                self.assertEqual(response.status_code, 422, response.text)
                with database.SessionLocal() as session:
                    record = session.get(ModelChangeRecord, platform["id"])
                    self.assertEqual((record.row_version, content_hash(record.config_json)), (platform["row_version"], platform["validation"]["config_hash"]))
                    record = session.get(TenantAssetOverrideRecord, tenant["id"])
                    self.assertEqual((record.row_version, content_hash(record.config_json)), (tenant["row_version"], tenant["config_hash"]))
                self.assertEqual(self._counts(), before)

    def test_legacy_platform_thresholds_are_rechecked_on_submit_publish_and_rollback(self):
        response = self.client.post("/api/v1/model-governance/changes", headers=self.maker, json=self._platform_payload())
        self.assertEqual(response.status_code, 201, response.text)
        draft = response.json()
        with database.SessionLocal() as session:
            record = session.get(ModelChangeRecord, draft["id"])
            record.config_json = {**record.config_json, "thresholds": invalid_thresholds(self.config)["infinite"]}
            record.validation_json = {**record.validation_json, "config_hash": content_hash(record.config_json)}
            session.commit()
            version = record.row_version
        before = self._counts()
        response = self.client.post(f"/api/v1/model-governance/changes/{draft['id']}/submit", headers=self.maker, json={"expected_row_version": version})
        self.assertEqual(response.status_code, 422, response.text)
        with database.SessionLocal() as session:
            record = session.get(ModelChangeRecord, draft["id"])
            self.assertEqual(record.status, "draft")
            record.status = "pending_review"
            session.commit()
            version = record.row_version
        response = self.client.post(f"/api/v1/model-governance/changes/{draft['id']}/review", headers=self.reviewer,
            json={"expected_row_version": version, "decision": "publish", "comment": "合成旧阈值发布检查"})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self._counts(), before)
        with database.SessionLocal() as session:
            config = {**self.config, "version": "SYNTHETIC-OLD-THRESHOLDS", "thresholds": invalid_thresholds(self.config)["infinite"]}
            target = ModelReleaseRecord(id=str(uuid4()), template_key="general", model_version=config["version"],
                config_json=config, config_hash=content_hash(config), is_active=False, published_by="synthetic-test")
            session.add(target)
            session.commit()
            target_id = target.id
        before = self._counts()
        response = self.client.post(f"/api/v1/model-governance/releases/{target_id}/rollback", headers=self.reviewer, json={"comment": "合成旧阈值回滚检查"})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self._counts(), before)
        with database.SessionLocal() as session:
            self.assertFalse(session.get(ModelReleaseRecord, target_id).is_active)
            active = session.scalar(select(ModelReleaseRecord).where(ModelReleaseRecord.is_active.is_(True)))
            self.assertEqual(active.model_version, self.config["version"])

    def test_legacy_tenant_thresholds_cannot_submit_or_activate_and_can_be_rejected(self):
        self._binding()
        response = self.client.post("/api/v1/tenant-assets/overrides", headers=self.maker, json=self._override_payload())
        self.assertEqual(response.status_code, 201, response.text)
        draft = response.json()
        with database.SessionLocal() as session:
            record = session.get(TenantAssetOverrideRecord, draft["id"])
            record.config_json = {**self.config, "thresholds": invalid_thresholds(self.config)["bool"]}
            # Simulate an actually persisted legacy bool. ORM equality treats
            # False == 0, so plain assignment alone would not create that fixture.
            flag_modified(record, "config_json")
            record.config_hash = content_hash(record.config_json)
            session.commit()
            version = record.row_version
        response = self.client.post(f"/api/v1/tenant-assets/overrides/{draft['id']}/submit", headers=self.maker,
            json={"expected_row_version": version, "reason": "合成旧阈值提交检查"})
        self.assertEqual(response.status_code, 422, response.text)
        with database.SessionLocal() as session:
            record = session.get(TenantAssetOverrideRecord, draft["id"])
            self.assertEqual(record.status, "draft")
            record.status = "pending_review"
            session.commit()
            version = record.row_version
        response = self.client.post(f"/api/v1/tenant-assets/overrides/{draft['id']}/review", headers=self.reviewer,
            json={"expected_row_version": version, "decision": "approve", "comment": "合成旧阈值批准检查"})
        self.assertEqual(response.status_code, 422, response.text)
        response = self.client.post(f"/api/v1/tenant-assets/overrides/{draft['id']}/review", headers=self.reviewer,
            json={"expected_row_version": version, "decision": "reject", "comment": "合成旧阈值独立驳回"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["is_active"])

    def test_rehashed_invalid_release_fails_for_current_historical_and_candidate_resolution(self):
        with database.SessionLocal() as session:
            record = session.scalar(select(ModelReleaseRecord).where(ModelReleaseRecord.is_active.is_(True)))
            record.config_json = {**self.config, "thresholds": invalid_thresholds(self.config)["infinite"]}
            record.config_hash = content_hash(record.config_json)
            session.commit()
        before = self._counts()
        response = self.client.post("/api/v1/ratings/trace", headers=self.maker,
            json={"counterparty_id": "cp_pharma_watch_001", "template_key": "general"})
        self.assertEqual(response.status_code, 422, response.text)
        with database.SessionLocal() as session:
            resolver = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository)
            for callback in (lambda: resolver.resolve_model("tenant-demo-hengxin", "general", self.config["version"], allow_historical=True),
                             lambda: resolver.resolve_config_graph("tenant-demo-hengxin", "general", record.config_json, "SYNTHETIC-CANDIDATE",
                                 source_scope="candidate", asset_id="synthetic-candidate")):
                with self.assertRaises(TenantAssetError) as caught:
                    callback()
                self.assertEqual(caught.exception.code, "MODEL_THRESHOLDS_INVALID")
        self.assertEqual(self._counts(), before)

    def test_model_detail_supplies_units_sign_policy_and_real_native_scoring_usage(self):
        before = self._counts()
        for key in ("general", "corporate_credit_v2", "tech_enterprise_basic"):
            response = self.client.get(f"/api/v1/models/{key}", headers=self.maker)
            self.assertEqual(response.status_code, 200, response.text)
            detail = response.json()
            self.assertEqual({row["key"] for row in detail["threshold_definitions"]}, set(detail["thresholds"]))
            self.assertEqual(any(row["native_scoring_used"] for row in detail["threshold_definitions"]), key == "general")
        self.assertEqual(self._counts(), before)
