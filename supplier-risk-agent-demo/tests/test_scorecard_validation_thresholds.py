"""A matching hash must not legitimize coercible validation thresholds."""
from copy import deepcopy
import json
import unittest

from sqlalchemy import func, select
from sqlalchemy.orm.attributes import flag_modified

import backend.database as database
from backend.db_models import AuditEventRecord, ScorecardDevelopmentRun, ScorecardValidationPolicy
from backend.repository import content_hash
from backend.scorecard_development import analyze_scorecard_validation
from backend.scorecard_repository import ScorecardRepository
from rating.scorecard_validation_thresholds import DEFAULT_VALIDATION_THRESHOLDS, VALIDATION_THRESHOLD_LIMITS, normalized_validation_thresholds
from tests.test_model_weight_validation import ModelConfigurationApiTestCase
from tests.test_scorecard_center import scorecard
from tests.test_scorecard_sample_coverage import ScorecardSampleCoverageApiTest, policy, sample_snapshots


def policy_payload():
    return {"code":"STRICT_VALIDATION", "name":"合成验证门槛策略", "description":"仅用于严格门槛治理回归",
        "is_default":True, "applicable_scorecard_codes":[], "thresholds":deepcopy(DEFAULT_VALIDATION_THRESHOLDS)}


class ValidationThresholdDomainTest(unittest.TestCase):
    def test_all_numeric_and_boolean_fields_reject_coercion_and_invalid_ranges(self):
        for key, (lower, upper) in VALIDATION_THRESHOLD_LIMITS.items():
            for value in (True,False,"0",None,{},[],float("nan"),float("inf"),-float("inf"),10 ** 400,lower-.01,upper+.01):
                with self.subTest(key=key,type=type(value).__name__):
                    with self.assertRaisesRegex(ValueError,key):
                        normalized_validation_thresholds({key:value})
            for value in (lower,upper):
                self.assertEqual(normalized_validation_thresholds({key:value})[key],value)
        for key in set(DEFAULT_VALIDATION_THRESHOLDS) - set(VALIDATION_THRESHOLD_LIMITS):
            for value in (0,1,"true","false",None,{},[]):
                with self.subTest(key=key,value=value), self.assertRaisesRegex(ValueError,key):
                    normalized_validation_thresholds({key:value})
            for value in (True,False):
                self.assertIs(normalized_validation_thresholds({key:value})[key],value)
        for value in (None,[],True,""):
            with self.assertRaises(ValueError): normalized_validation_thresholds(value)
        with self.assertRaisesRegex(ValueError,"未知"): normalized_validation_thresholds({"min_aucc":0})

    def test_partial_defaults_do_not_mutate_inputs_and_explicit_zero_remains_legal(self):
        thresholds = {"min_auc":0,"require_probability_evidence":False}
        self.assertEqual(normalized_validation_thresholds(thresholds),{**DEFAULT_VALIDATION_THRESHOLDS,**thresholds})
        self.assertEqual(thresholds,{"min_auc":0,"require_probability_evidence":False})
        settings = policy()
        for snapshots in (sample_snapshots(),):
            # Reverse predictive ordering: zero is a legitimate, visibly weak
            # policy; false must never select it accidentally.
            for snapshot in snapshots.values():
                for row in snapshot["samples"]:
                    row["sample"]["enterprise_risk"]["shareholder_change"] = 2 if row["label"] == "good" else 0
            settings["validation_thresholds"].update(min_auc=0,min_ks=0)
            report = analyze_scorecard_validation(scorecard(),snapshots,settings)
            self.assertEqual(report["performance"]["validation"]["auc"],0)
            self.assertTrue(report["validation_gate"]["passed"])
            settings["validation_thresholds"]["min_auc"] = False
            with self.assertRaisesRegex(ValueError,"min_auc"):
                analyze_scorecard_validation(scorecard(),snapshots,settings)
        for invalid in (None,[],{"extra":0}):
            settings["validation_thresholds"] = invalid
            with self.assertRaises(ValueError): analyze_scorecard_validation(scorecard(),sample_snapshots(),settings)
        settings["validation_thresholds"] = {}
        self.assertIn("validation_gate",analyze_scorecard_validation(scorecard(),sample_snapshots(),settings))
        settings.pop("validation_thresholds")
        self.assertNotIn("validation_gate",analyze_scorecard_validation(scorecard(),sample_snapshots(),settings))


class ValidationThresholdApiTest(ModelConfigurationApiTestCase):
    base = "/api/v1/indicator-center/validation-policies"

    def counts(self):
        with database.SessionLocal() as session:
            return tuple(session.scalar(select(func.count()).select_from(model)) for model in
                (ScorecardValidationPolicy,ScorecardDevelopmentRun,AuditEventRecord))

    def create_policy(self):
        response = self.client.post(self.base,headers=self.maker,json={"policy":policy_payload(),"change_reason":"严格门槛合成回归检查"})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()

    def action(self, record, action, *, decision=None, status=200):
        payload = {"expected_row_version":record["row_version"]}
        if decision: payload.update(decision=decision,comment="严格门槛独立复核检查")
        response = self.client.post(f"{self.base}/{record['id']}/{action}",headers=self.reviewer if decision else self.maker,json=payload)
        self.assertEqual(response.status_code,status,response.text)
        return response.json()

    def corrupt_policy(self, identifier):
        with database.SessionLocal() as session:
            record = session.get(ScorecardValidationPolicy,identifier)
            record.thresholds_json = {**record.thresholds_json,"min_auc":False}
            flag_modified(record,"thresholds_json")
            record.config_hash = content_hash(ScorecardRepository._policy_config(record))
            session.commit()
            return ScorecardRepository(session)._validation_policy(record)

    def test_http_rejects_invalid_values_without_writes_or_unsafe_error_echo(self):
        before = self.counts()
        for thresholds in (None,[],{"min_auc":False},{"min_ks":"0"},{"require_oot_snapshot":"false"},
                {"min_auc":float("nan")},{"min_auc":float("inf")},{"min_auc":10 ** 400},
                {"min_auc":1.01},{"max_score_psi":10.01},{"max_average_score_gap":100.01},
                {"unknown":{"private":"never echo"}},{"min_auc":False,"max_brier":float("nan")}):
            with self.subTest(type=type(thresholds).__name__):
                request = {"policy":{**policy_payload(),"thresholds":thresholds},"change_reason":"非法值合成回归检查"}
                response = self._post_raw(self.base,request,self.maker)
                self.assertEqual(response.status_code,422,response.text)
                json.dumps(response.json(),allow_nan=False)
                self.assertNotIn("never echo",response.text)
                self.assertTrue(all("input" not in error and "ctx" not in error for error in response.json()["detail"]))
                development = {"scorecard_asset_id":"missing", "dataset_snapshot_id":"missing", "positive_labels":["bad"], "validation_thresholds":thresholds}
                response = self._post_raw("/api/v1/indicator-center/scorecard-development-runs",development,self.maker)
                self.assertEqual(response.status_code,422,response.text)
                self.assertEqual(self.counts(),before)

    def test_invalid_update_leaves_draft_hash_and_version_unchanged(self):
        draft = self.create_policy()
        before = self.counts()
        payload = {"expected_row_version":draft["row_version"], "policy":{**policy_payload(),"thresholds":{"min_auc":False}}, "change_reason":"非法更新合成回归检查"}
        response = self.client.put(f"{self.base}/{draft['id']}",headers=self.maker,json=payload)
        self.assertEqual(response.status_code,422,response.text)
        self.assertEqual(self.counts(),before)
        with database.SessionLocal() as session:
            stored = session.get(ScorecardValidationPolicy,draft["id"])
            self.assertEqual((stored.config_hash,stored.row_version),(draft["config_hash"],draft["row_version"]))

    def test_semantically_invalid_matching_hash_cannot_submit_publish_or_retire_default(self):
        active = self.action(self.action(self.create_policy(),"submit"),"review",decision="publish")
        new_payload = policy_payload(); new_payload["code"] = "OTHER_DEFAULT"
        response = self.client.post(self.base,headers=self.maker,json={"policy":new_payload,"change_reason":"第二机构默认候选策略"})
        draft = self.corrupt_policy(response.json()["id"])
        before = self.counts()
        self.action(draft,"submit",status=422)
        self.assertEqual(self.counts(),before)
        # A historical submitted record with a matching hash is still rejected
        # on publication. Rejection remains available for remediation.
        with database.SessionLocal() as session:
            record = session.get(ScorecardValidationPolicy,draft["id"])
            record.status = "submitted"; session.commit()
            draft = ScorecardRepository(session)._validation_policy(record)
        self.action(draft,"review",decision="publish",status=422)
        self.assertEqual(self.counts(),before)
        with database.SessionLocal() as session:
            self.assertTrue(session.get(ScorecardValidationPolicy,active["id"]).is_active)
            self.assertEqual(session.get(ScorecardValidationPolicy,draft["id"]).status,"submitted")
        self.corrupt_policy(active["id"])
        with database.SessionLocal() as session:
            with self.assertRaisesRegex(ValueError,"min_auc"):
                ScorecardRepository(session)._resolve_validation_policy(active["id"],"ANY")
        rejected = self.action(draft,"review",decision="reject")
        self.assertEqual(rejected["status"],"rejected")

    def test_frozen_invalid_thresholds_cannot_be_approved_or_bound_but_can_be_rejected(self):
        run = ScorecardSampleCoverageApiTest.create_run(self)
        with database.SessionLocal() as session:
            record = session.get(ScorecardDevelopmentRun,run["id"])
            label_policy = deepcopy(record.label_policy_json)
            label_policy["validation_thresholds"]["min_auc"] = False
            report = deepcopy(record.report_json); report["validation_gate"]["thresholds"]["min_auc"] = False
            record.label_policy_json, record.report_json = label_policy,report
            evidence = {key:run[key] for key in ("scorecard_asset_id","scorecard_code","scorecard_version","scorecard_config_hash",
                "dataset_snapshot_id","dataset_snapshot_hash","validation_snapshot_id","validation_snapshot_hash","oot_snapshot_id","oot_snapshot_hash")}
            evidence.update(label_policy=label_policy,report=report)
            record.evidence_hash = content_hash(evidence); session.commit()
            run = ScorecardRepository(session)._development_run(record)
            self.assertTrue(run["integrity_valid"])
            with self.assertRaisesRegex(ValueError,"min_auc"):
                ScorecardRepository(session).approved_validation_evidence("tenant-demo-hengxin",run["id"],{})
        before = self.counts()
        url = f"/api/v1/indicator-center/scorecard-development-runs/{run['id']}/review"
        payload = {"expected_row_version":run["row_version"],"decision":"approve","comment":"禁止非法固定门槛重新批准"}
        response = self.client.post(url,headers=self.reviewer,json=payload)
        self.assertEqual(response.status_code,422,response.text)
        self.assertIn("min_auc",response.text); self.assertEqual(self.counts(),before)
        payload["decision"] = "reject"
        response = self.client.post(url,headers=self.reviewer,json=payload)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()["review_status"],"rejected")

    def test_legacy_equal_integer_float_edit_is_persisted_and_zero_can_publish(self):
        draft = self.create_policy()
        with database.SessionLocal() as session:
            record = session.get(ScorecardValidationPolicy,draft["id"])
            record.thresholds_json = {**record.thresholds_json,"min_auc":0,"min_ks":0,"max_average_score_gap":15}
            flag_modified(record,"thresholds_json")
            record.config_hash = content_hash(ScorecardRepository._policy_config(record)); session.commit()
            draft = ScorecardRepository(session)._validation_policy(record)
        payload = policy_payload(); payload["thresholds"].update(min_auc=0,min_ks=0)
        response = self.client.put(f"{self.base}/{draft['id']}",headers=self.maker,json={"policy":payload,"expected_row_version":draft["row_version"],"change_reason":"合法零门槛合成回归更新"})
        self.assertEqual(response.status_code,200,response.text)
        draft = response.json()
        with database.SessionLocal() as session:
            record = session.get(ScorecardValidationPolicy,draft["id"])
            self.assertIs(type(record.thresholds_json["min_auc"]),float)
            self.assertEqual(content_hash(ScorecardRepository._policy_config(record)),draft["config_hash"])
        published = self.action(self.action(draft,"submit"),"review",decision="publish")
        self.assertEqual(published["thresholds"]["min_auc"],0)
