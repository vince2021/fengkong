"""Read-only previews must match the actual frozen validation evidence."""
from copy import deepcopy

from sqlalchemy import func, select

import backend.database as database
from backend.db_models import AuditEventRecord, ScorecardDevelopmentRun, ScorecardDefinition
from backend.scorecard_repository import ScorecardRepository
from tests.test_model_weight_validation import ModelConfigurationApiTestCase
from tests import test_scorecard_sample_coverage as coverage_cases
from tests.test_scorecard_validation_thresholds import policy_payload


class ScorecardDevelopmentPreflightApiTest(ModelConfigurationApiTestCase):
    preview_url = "/api/v1/indicator-center/scorecard-development-preflight"
    run_url = "/api/v1/indicator-center/scorecard-development-runs"

    def counts(self):
        with database.SessionLocal() as session:
            return tuple(session.scalar(select(func.count()).select_from(model))
                         for model in (ScorecardDevelopmentRun, AuditEventRecord))

    def payload(self, *, invalid=False):
        run = coverage_cases.ScorecardSampleCoverageApiTest.create_run(self, invalid=invalid)
        return {**deepcopy(run["label_policy"]), "scorecard_asset_id": run["scorecard_asset_id"],
                "dataset_snapshot_id": run["dataset_snapshot_id"], "validation_snapshot_id": run["validation_snapshot_id"],
                "oot_snapshot_id": run["oot_snapshot_id"]}

    def preview(self, payload):
        response = self.client.post(self.preview_url, headers=self.maker, json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_repeated_preflight_is_read_only_and_formal_evidence_matches_exactly(self):
        payload = self.payload(); payload["min_sample_count"] = 7
        before = self.counts()
        preview = self.preview(payload)
        self.assertEqual(preview, self.preview(payload))
        self.assertEqual(self.counts(), before)
        self.assertTrue(preview["read_only"])
        self.assertNotIn("id", preview); self.assertNotIn("review_status", preview)
        response = self.client.post(self.run_url, headers=self.maker,
            json={**payload, "expected_preflight_hash": preview["preflight_hash"]})
        self.assertEqual(response.status_code, 201, response.text)
        run = response.json()
        for key in ("report", "label_policy", "scorecard_config_hash", "dataset_snapshot_hash", "validation_snapshot_hash", "oot_snapshot_hash"):
            self.assertEqual(run[key], preview[key])
        self.assertTrue(run["integrity_valid"])
        self.assertEqual(run["review_status"], "pending_review")
        self.assertEqual(self.counts(), (before[0]+1, before[1]+1))
        again = self.client.post(self.run_url, headers=self.maker,
            json={**payload, "expected_preflight_hash": preview["preflight_hash"]})
        self.assertEqual(again.json()["id"], run["id"])
        self.assertEqual(self.counts(), (before[0]+1, before[1]+1))

    def test_changed_configuration_or_exclusions_reject_stale_preflight_before_writes(self):
        payload = self.payload(); preview = self.preview(payload)
        before = self.counts()
        for change in ({"maturity_days": 0}, {"min_sample_count": 7},
                {"exclusion_rules": [{"field_path":"enterprise_risk.shareholder_change","operator":"equals","value":0,"reason":"合成排除非事件"}]}):
            with self.subTest(change=change):
                response = self.client.post(self.run_url, headers=self.maker,
                    json={**payload, **change, "expected_preflight_hash":preview["preflight_hash"]})
                self.assertEqual(response.status_code, 409, response.text)
                self.assertIn("重新预检", response.text)
                self.assertEqual(self.counts(), before)

    def test_new_default_policy_requires_new_preview_instead_of_silently_changing_evidence(self):
        payload = self.payload(); preview = self.preview(payload)
        with database.SessionLocal() as session:
            repo = ScorecardRepository(session)
            draft = repo.create_validation_policy(policy_payload(), "合成默认策略变更", "maker", "制作者")
            submitted = repo.submit_validation_policy(draft["id"], draft["row_version"], "maker", False)
            repo.review_validation_policy(draft["id"], submitted["row_version"], "publish", "合成独立策略复核", "reviewer", "复核人")
        before = self.counts()
        response = self.client.post(self.run_url, headers=self.maker,
            json={**payload, "expected_preflight_hash":preview["preflight_hash"]})
        self.assertEqual(response.status_code, 409, response.text)
        fresh = self.preview(payload)
        self.assertNotEqual(fresh["preflight_hash"], preview["preflight_hash"])
        self.assertEqual(fresh["validation_policy_id"], draft["id"])
        self.assertEqual(self.counts(), before)

    def test_hash_corruption_and_cross_tenant_snapshot_access_fail_without_writes(self):
        payload = self.payload(); before = self.counts()
        with database.SessionLocal() as session:
            with self.assertRaises(LookupError):
                ScorecardRepository(session).preflight_development_run("other-tenant", payload)
            asset = session.get(ScorecardDefinition, payload["scorecard_asset_id"])
            asset.config_hash = "0"*64; session.commit()
        response = self.client.post(self.preview_url, headers=self.maker, json=payload)
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.counts(), before)

    def test_preflight_keeps_same_permissions_and_invalid_request_does_not_write(self):
        payload = self.payload(); before = self.counts()
        for headers, expected in (({},401), ({"Authorization":"Bearer dev-client"},403)):
            response = self.client.post(self.preview_url, headers=headers, json=payload)
            self.assertEqual(response.status_code, expected, response.text)
        for change in ({"maturity_days":False}, {"exclusion_rules":[{"field_path":"x","operator":"in","value":"a,b","reason":"合成错误列表"}]}):
            response = self.client.post(self.preview_url, headers=self.maker, json={**payload, **change})
            self.assertEqual(response.status_code, 422, response.text)
        response = self.client.post(self.run_url, headers=self.maker,
            json={**payload, "expected_preflight_hash":"bad"})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.counts(), before)

    def test_coverage_failure_and_exclusions_are_visible_and_remain_unapprovable(self):
        payload = self.payload(invalid=True); before = self.counts()
        preview = self.preview(payload)
        metrics = preview["report"]["performance"]["validation"]
        self.assertEqual((metrics["eligible_sample_count"], metrics["sample_count"], metrics["unscored_sample_count"]), (8,7,1))
        self.assertFalse(preview["report"]["validation_gate"]["passed"])
        self.assertEqual(self.counts(), before)
        payload["exclusion_rules"] = [{"field_path":"enterprise_risk.shareholder_change","operator":"equals","value":0,"reason":"合成排除非事件"}]
        preview = self.preview(payload)
        self.assertEqual(preview["report"]["exclusion_evidence"]["splits"]["training"]["excluded_count"], 4)
        self.assertFalse(preview["report"]["validation_gate"]["passed"])
        response = self.client.post(self.run_url, headers=self.maker,
            json={**payload,"expected_preflight_hash":preview["preflight_hash"]})
        self.assertEqual(response.status_code, 201, response.text)
        run = response.json()
        response = self.client.post(f"{self.run_url}/{run['id']}/review", headers=self.reviewer,
            json={"expected_row_version":run["row_version"],"decision":"approve","comment":"合成门禁未通过不应批准"})
        self.assertEqual(response.status_code, 422, response.text)

    def test_preflight_hash_is_bound_to_tenant_and_never_saved_as_label_policy(self):
        payload = self.payload(); preview = self.preview(payload)
        evidence = {key:value for key,value in preview.items() if key not in {"schema_version","read_only","preflight_hash"}}
        wrong = ScorecardRepository._development_preflight_hash("other-tenant", evidence)
        self.assertNotEqual(wrong, preview["preflight_hash"])
        before = self.counts()
        response = self.client.post(self.run_url, headers=self.maker,
            json={**payload,"expected_preflight_hash":wrong})
        self.assertEqual(response.status_code,409,response.text)
        self.assertEqual(self.counts(),before)
        response = self.client.post(self.run_url, headers=self.maker,
            json={**payload,"expected_preflight_hash":preview["preflight_hash"]})
        self.assertEqual(response.status_code,201,response.text)
        self.assertNotIn("expected_preflight_hash",response.json()["label_policy"])
