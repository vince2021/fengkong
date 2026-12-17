"""An accepted config edit must persist JSON types as well as its hash."""
from copy import deepcopy

from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

import backend.database as database
from backend.db_models import ModelChangeRecord, RuleDefinition, ScorecardDefinition, TenantAssetOverrideRecord
from backend.repository import content_hash
from tests.test_model_weight_validation import ModelConfigurationApiTestCase
from tests.test_scorecard_center import scorecard


REASON = "合成配置类型持久化回归检查"


class AssetConfigurationPersistenceTest(ModelConfigurationApiTestCase):
    def _request(self, method, url, payload, expected=200, headers=None):
        response = self.client.request(method, url, json=payload, headers=headers or self.maker)
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def _stored(self, model, identifier):
        # Always reopen a session: an identity-map value is not storage proof.
        with database.SessionLocal() as session:
            record = session.get(model, identifier)
            return deepcopy(record.config_json), record.row_version

    def test_tenant_numeric_representation_edit_keeps_config_and_hash_in_sync(self):
        self._binding()
        config = deepcopy(self.config)
        config["thresholds"]["major_litigation_amount"] = 0
        draft = self._request("POST", "/api/v1/tenant-assets/overrides",
            {**self._override_payload(config), "reason": REASON}, 201)
        for value in (0.0, 0, 0.0):
            with self.subTest(value_type=type(value).__name__):
                previous = draft
                config["thresholds"]["major_litigation_amount"] = value
                draft = self._request("PUT", f"/api/v1/tenant-assets/overrides/{draft['id']}",
                    {"config": config, "reason": REASON, "expected_row_version": draft["row_version"]})
                stored, version = self._stored(TenantAssetOverrideRecord, draft["id"])
                self.assertIs(type(stored["thresholds"]["major_litigation_amount"]), type(value))
                self.assertEqual(content_hash(stored), content_hash(config))
                self.assertEqual(draft["config_hash"], content_hash(stored))
                self.assertEqual(version, previous["row_version"] + 1)
        draft = self._request("POST", f"/api/v1/tenant-assets/overrides/{draft['id']}/submit",
            {"expected_row_version": draft["row_version"], "reason": REASON})
        published = self._request("POST", f"/api/v1/tenant-assets/overrides/{draft['id']}/review",
            {"expected_row_version": draft["row_version"], "decision": "approve", "comment": REASON}, headers=self.reviewer)
        resolved = self.client.get("/api/v1/tenant-assets/model/general/resolve", headers=self.maker)
        self.assertEqual(resolved.status_code, 200, resolved.text)
        self.assertEqual(resolved.json()["config_hash"], content_hash(config))
        self.assertEqual(resolved.json()["override_id"], published["id"])

    def test_platform_model_native_rule_literal_edit_preserves_json_type(self):
        payload = deepcopy(self._platform_payload())
        payload["change_reason"] = REASON
        payload["strong_rules"][0]["conditions"] = [
            {"field": "external.dishonesty_count", "operator": "==", "value": 0, "label": "合成字面值条件"}]
        draft = self._request("POST", "/api/v1/model-governance/changes", payload, 201)
        update = {key: value for key, value in payload.items() if key not in {"template_key", "candidate_version"}}
        update["strong_rules"][0]["conditions"][0]["value"] = False
        update["expected_row_version"] = draft["row_version"]
        saved = self._request("PUT", f"/api/v1/model-governance/changes/{draft['id']}", update)
        stored, version = self._stored(ModelChangeRecord, draft["id"])
        self.assertIs(stored["strong_rules"][0]["conditions"][0]["value"], False)
        self.assertEqual(saved["validation"]["config_hash"], content_hash(stored))
        self.assertEqual(version, draft["row_version"] + 1)
        blocked = self._request("POST", f"/api/v1/model-governance/changes/{draft['id']}/submit",
            {"expected_row_version": saved["row_version"]}, expected=422)
        # A persisted config alone does not supply the required model evidence.
        self.assertIn("Champion/Challenger", blocked["detail"])

    def test_governed_rule_literal_type_survives_update_submit_and_publish(self):
        definition = {"code": "JSON-TYPE-RULE", "name": "配置类型回归规则", "rule_type": "strong_rule",
            "enabled": True, "conditions_json": [{"expression": "requested_limit", "operator": "==", "value": 0}],
            "actions_json": [{"type": "review_required", "value": True}], "priority": 10}
        draft = self._request("POST", "/api/v1/rule-center/governance/changes",
            {"asset_type": "rule", "definition": definition, "change_reason": REASON}, 201)
        definition["conditions_json"][0]["value"] = False
        saved = self._request("PUT", f"/api/v1/rule-center/governance/changes/{draft['id']}",
            {"definition": definition, "change_reason": REASON, "expected_row_version": draft["row_version"]})
        stored, _ = self._stored(ModelChangeRecord, draft["id"])
        self.assertIs(stored["conditions_json"][0]["value"], False)
        self.assertEqual(saved["validation"]["config_hash"], content_hash(stored))
        submitted = self._request("POST", f"/api/v1/rule-center/governance/changes/{draft['id']}/submit",
            {"expected_row_version": saved["row_version"]})
        self._request("POST", f"/api/v1/rule-center/governance/changes/{draft['id']}/review",
            {"expected_row_version": submitted["row_version"], "decision": "publish", "comment": REASON}, headers=self.reviewer)
        with database.SessionLocal() as session:
            active = session.scalar(select(RuleDefinition).where(RuleDefinition.code == definition["code"], RuleDefinition.is_active.is_(True)))
            self.assertIs(active.conditions_json[0]["value"], False)

    def test_scorecard_legacy_integer_score_edit_survives_update_and_independent_publish(self):
        definition = scorecard("JSON_TYPE_SCORE")
        draft = self._request("POST", "/api/v1/indicator-center/scorecard-changes",
            {"definition": definition, "change_reason": REASON}, 201)
        # Older/domain-created definitions can contain legal integer scores;
        # the HTTP schema emits floats on a subsequent edit.
        with database.SessionLocal() as session:
            record = session.get(ModelChangeRecord, draft["id"])
            definition = deepcopy(record.config_json)
            definition["indicators"][0]["bins"][0]["score"] = 80
            record.config_json = deepcopy(definition)
            flag_modified(record, "config_json")
            session.commit()
            draft["row_version"] = record.row_version
        definition["indicators"][0]["bins"][0]["score"] = 80.0
        saved = self._request("PUT", f"/api/v1/indicator-center/scorecard-changes/{draft['id']}",
            {"definition": definition, "change_reason": REASON, "expected_row_version": draft["row_version"]})
        stored, version = self._stored(ModelChangeRecord, draft["id"])
        self.assertIs(type(stored["indicators"][0]["bins"][0]["score"]), float)
        self.assertEqual(content_hash(stored), content_hash(saved["definition"]))
        self.assertEqual(version, draft["row_version"] + 1)
        submitted = self._request("POST", f"/api/v1/indicator-center/scorecard-changes/{draft['id']}/submit",
            {"expected_row_version": saved["row_version"]})
        self._request("POST", f"/api/v1/indicator-center/scorecard-changes/{draft['id']}/review",
            {"expected_row_version": submitted["row_version"], "decision": "publish", "comment": REASON}, headers=self.reviewer)
        with database.SessionLocal() as session:
            active = session.scalar(select(ScorecardDefinition).where(ScorecardDefinition.code == definition["code"], ScorecardDefinition.is_active.is_(True)))
            self.assertIs(type(active.config_json["indicators"][0]["bins"][0]["score"]), float)
            self.assertEqual(active.config_hash, content_hash(active.config_json))

    def test_tenant_nested_literal_edits_distinguish_bools_numbers_and_signed_zero(self):
        self._binding()
        config = deepcopy(self.config)
        condition = config["strong_rules"][0]["conditions"][0]
        condition["value"] = [{"literal": 0}]
        draft = self._request("POST", "/api/v1/tenant-assets/overrides",
            {**self._override_payload(config), "reason": REASON}, 201)
        for value in (False, 0, True, 1, 1.0, True, 0.0, -0.0):
            with self.subTest(value_type=type(value).__name__, value=repr(value)):
                condition["value"] = [{"literal": value}]
                draft = self._request("PUT", f"/api/v1/tenant-assets/overrides/{draft['id']}",
                    {"config": config, "reason": REASON, "expected_row_version": draft["row_version"]})
                stored, _ = self._stored(TenantAssetOverrideRecord, draft["id"])
                self.assertEqual(content_hash(stored), content_hash(config))
                self.assertEqual(draft["config_hash"], content_hash(stored))
                self.assertIs(type(stored["strong_rules"][0]["conditions"][0]["value"][0]["literal"]), type(value))

    def test_type_edit_advances_version_and_stale_update_cannot_overwrite_it(self):
        self._binding()
        config = deepcopy(self.config)
        config["thresholds"]["major_litigation_amount"] = 0
        draft = self._request("POST", "/api/v1/tenant-assets/overrides",
            {**self._override_payload(config), "reason": REASON}, 201)
        config["thresholds"]["major_litigation_amount"] = 0.0
        saved = self._request("PUT", f"/api/v1/tenant-assets/overrides/{draft['id']}",
            {"config": config, "reason": REASON, "expected_row_version": draft["row_version"]})
        before = self._counts()
        config["thresholds"]["major_litigation_amount"] = 3000000
        conflict = self._request("PUT", f"/api/v1/tenant-assets/overrides/{draft['id']}",
            {"config": config, "reason": REASON, "expected_row_version": draft["row_version"]}, expected=409)
        self.assertEqual(conflict["detail"]["code"], "ROW_VERSION_CONFLICT")
        self.assertEqual(self._counts(), before)
        stored, version = self._stored(TenantAssetOverrideRecord, draft["id"])
        self.assertEqual(version, saved["row_version"])
        self.assertEqual(content_hash(stored), saved["config_hash"])
        self.assertIs(type(stored["thresholds"]["major_litigation_amount"]), float)
