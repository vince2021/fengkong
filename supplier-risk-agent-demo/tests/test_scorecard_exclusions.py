"""Excluding validation samples must preserve JSON types and reviewable counts."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import unittest

from sqlalchemy import func, select

import backend.database as database
from backend.db_models import AuditEventRecord, RuleCenterReplayDatasetSnapshot, ScorecardDevelopmentRun, ScorecardValidationMonitoringPlan
from backend.repository import content_hash
from sqlalchemy.orm.attributes import flag_modified
from backend.scorecard_development import analyze_scorecard_validation
from backend.scorecard_repository import ScorecardRepository
from rating.scorecard_exclusions import json_values_equal, matching_exclusion_index, normalized_exclusion_rules
from tests.test_model_weight_validation import ModelConfigurationApiTestCase
from tests.test_scorecard_center import scorecard
from tests import test_scorecard_sample_coverage as coverage_cases
from tests.test_scorecard_sample_coverage import policy, sample_snapshots
from tests.test_scorecard_validation_thresholds import policy_payload


def rule(value, operator="equals", field="x", reason="合成排除原因"):
    return {"field_path":field,"operator":operator,"value":value,"reason":reason}


class ScorecardExclusionDomainTest(unittest.TestCase):
    def test_json_equality_separates_booleans_numbers_text_and_nested_values(self):
        pairs=((0,False,False),(1,True,False),(0,"0",False),(False,"false",False),(0,0.0,True),
            (False,False,True),(None,None,True),(None,"",False),(" a","a",False),("A","a",False),
            ([0],[False],False),({"flag":0},{"flag":False},False),({"x":1},{"x":1.0},True))
        for left,right,equal in pairs:
            with self.subTest(left=left,right=right):
                self.assertEqual(json_values_equal(left,right),equal)
                for operator in ("equals","not_equals","in"):
                    criteria=normalized_exclusion_rules([rule([right] if operator=="in" else right,operator)])
                    self.assertEqual(matching_exclusion_index({"x":left},criteria) is not None,not equal if operator=="not_equals" else equal)

    def test_missing_checks_ignore_stale_values_and_first_match_wins(self):
        for sample in ({},{"x":None}):
            self.assertEqual(matching_exclusion_index(sample,normalized_exclusion_rules([rule("unused","is_missing")])),0)
            self.assertIsNone(matching_exclusion_index(sample,normalized_exclusion_rules([rule("unused","not_missing")])))
        for value in (False,0,"",[],{}):
            self.assertIsNone(matching_exclusion_index({"x":value},normalized_exclusion_rules([rule(None,"is_missing")])))
            self.assertEqual(matching_exclusion_index({"x":value},normalized_exclusion_rules([rule(None,"not_missing")])),0)
        rules=normalized_exclusion_rules([rule(False,reason="第一条排除"),rule(False,reason="第二条排除")])
        self.assertEqual(matching_exclusion_index({"x":False},rules),0)
        original=[rule(float("nan"),"is_missing")]
        normalized=normalized_exclusion_rules(original)
        self.assertIsNone(normalized[0]["value"])
        json.dumps(normalized,allow_nan=False)

    def test_invalid_criteria_and_nonfinite_actual_values_cannot_hide_samples(self):
        invalid=[None,{},[None],[rule("a,b","in")],[rule([],"in")],[rule(0,"unknown")],
            [{"field_path":"x","operator":"equals","reason":"漏填比较值"}],
            [rule(float("nan"))],[rule({"nested":float("inf")} )],[rule(10**400)],
            [{**rule(0),"extra":"private"}],[rule(0,field=" ")],[rule(0,reason="")]]
        for criteria in invalid:
            with self.subTest(type=type(criteria).__name__),self.assertRaises(ValueError):normalized_exclusion_rules(criteria)
        for value in (float("nan"),float("inf"),10**400):
            with self.assertRaisesRegex(ValueError,"实际值"):
                matching_exclusion_index({"x":value},normalized_exclusion_rules([rule(0,"not_equals")]))

    def test_all_splits_report_exclusions_before_label_and_window_filters_without_double_counting(self):
        snapshots=sample_snapshots()
        for snapshot in snapshots.values():
            for index,entry in enumerate(snapshot["samples"]):entry["sample"]["x"]=False if index<2 else 0
            snapshot["samples"][0]["label"]=None
        settings=policy();settings["exclusion_rules"]=[rule(False),rule([False,0],"in",reason="后续列表排除")]
        before=content_hash((snapshots,settings))
        report=analyze_scorecard_validation(scorecard(),snapshots,settings)
        self.assertEqual(report["schema_version"],"scorecard-development-report-v9")
        for split in snapshots:
            evidence=report["exclusion_evidence"]["splits"][split]
            self.assertEqual((evidence["snapshot_sample_count"],evidence["excluded_count"],evidence["included_before_label_window_filter_count"]),(8,8,0))
            self.assertEqual([item["excluded_count"] for item in evidence["rules"]],[2,6])
            self.assertEqual(report["performance"][split]["sample_count"],0)
        self.assertFalse(report["validation_gate"]["passed"])
        self.assertEqual(report["summary"]["excluded_count"],8)
        self.assertEqual(content_hash((snapshots,settings)),before)
        json.dumps(report,allow_nan=False)


class ScorecardExclusionApiTest(ModelConfigurationApiTestCase):
    def counts(self):
        with database.SessionLocal() as session:
            return tuple(session.scalar(select(func.count()).select_from(model)) for model in
                (ScorecardDevelopmentRun,ScorecardValidationMonitoringPlan,AuditEventRecord))

    def run_payload(self,run):
        return {**deepcopy(run["label_policy"]),"scorecard_asset_id":run["scorecard_asset_id"],
            "dataset_snapshot_id":run["dataset_snapshot_id"],"validation_snapshot_id":run["validation_snapshot_id"],"oot_snapshot_id":run["oot_snapshot_id"]}

    def test_invalid_api_criteria_return_safe_422_for_development_and_monitoring_without_writes(self):
        before=self.counts()
        for criteria in (None,[rule("a,b","in")],[rule([],"in")],[rule(float("nan"))],
            [rule({"private":float("inf")})],[{**rule(0),"extra":"never echo"}],
            [{"field_path":"x","operator":"equals","reason":"未提供比较值"}]):
            with self.subTest(type=type(criteria).__name__):
                config={"positive_labels":["bad"],"exclusion_rules":criteria}
                response=self._post_raw("/api/v1/indicator-center/scorecard-development-runs",
                    {**config,"scorecard_asset_id":"missing","dataset_snapshot_id":"missing"},self.maker)
                self.assertEqual(response.status_code,422,response.text)
                self.assertNotIn("never echo",response.text);json.dumps(response.json(),allow_nan=False)
                plan={"code":"EXCLUSION_TEST","name":"合成排除监控计划","description":"仅用于排除规则请求校验",
                    "scorecard_asset_id":"missing","validation_policy_id":"missing","training_dataset_id":"missing",
                    "next_run_at":"2026-10-12T00:00:00Z","owner":"maker","run_config":config}
                response=self._post_raw("/api/v1/indicator-center/scorecard-monitoring-plans",{"plan":plan},self.maker)
                self.assertEqual(response.status_code,422,response.text);self.assertEqual(self.counts(),before)

    def test_real_api_keeps_zero_for_boolean_criterion_but_numeric_list_removes_numeric_samples(self):
        base=coverage_cases.ScorecardSampleCoverageApiTest.create_run(self)
        for value,operator,excluded in ((False,"equals",0),("0","equals",0),([False],"in",0),([0],"in",4)):
            with self.subTest(value=value,operator=operator):
                payload=self.run_payload(base)
                payload["exclusion_rules"]=[rule(value,operator,field="enterprise_risk.shareholder_change")]
                response=self.client.post("/api/v1/indicator-center/scorecard-development-runs",headers=self.maker,json=payload)
                self.assertEqual(response.status_code,201,response.text)
                run=response.json();self.assertTrue(run["integrity_valid"])
                self.assertEqual(run["label_policy"]["exclusion_rules"][0]["value"],value)
                for split in ("training","validation","oot"):
                    self.assertEqual(run["report"]["exclusion_evidence"]["splits"][split]["excluded_count"],excluded)
                    self.assertEqual(run["report"]["performance"][split]["sample_count"],8-excluded)
                self.assertEqual(run["report"]["validation_gate"]["passed"],excluded==0)
                if value is False and operator=="equals":
                    approved=self.client.post(f"/api/v1/indicator-center/scorecard-development-runs/{run['id']}/review",headers=self.reviewer,
                        json={"expected_row_version":run["row_version"],"decision":"approve","comment":"类型明确排除样本，独立复核通过"})
                    self.assertEqual(approved.status_code,200,approved.text)
                    with database.SessionLocal() as session:
                        evidence=ScorecardRepository(session).approved_validation_evidence("tenant-demo-hengxin",run["id"],
                            {"scorecard_asset_id":run["scorecard_asset_id"],"code":run["scorecard_code"],
                            "version":run["scorecard_version"],"config_hash":run["scorecard_config_hash"]})
                        self.assertEqual(evidence["validation_run_id"],run["id"])
                if excluded:
                    before=self.counts()
                    approved=self.client.post(f"/api/v1/indicator-center/scorecard-development-runs/{run['id']}/review",headers=self.reviewer,
                        json={"expected_row_version":run["row_version"],"decision":"approve","comment":"排除非事件后样本不足不得批准"})
                    self.assertEqual(approved.status_code,422,approved.text);self.assertEqual(self.counts(),before)

    def make_legacy(self,run):
        with database.SessionLocal() as session:
            record=session.get(ScorecardDevelopmentRun,run["id"])
            report=deepcopy(record.report_json);report["schema_version"]="scorecard-development-report-v6";report.pop("exclusion_evidence")
            record.report_json=report
            evidence={key:run[key] for key in ("scorecard_asset_id","scorecard_code","scorecard_version","scorecard_config_hash",
                "dataset_snapshot_id","dataset_snapshot_hash","validation_snapshot_id","validation_snapshot_hash","oot_snapshot_id","oot_snapshot_hash","label_policy")}
            evidence["report"]=report;record.evidence_hash=content_hash(evidence)
            if record.review_status=="approved":record.review_hash=content_hash(ScorecardRepository(session)._review_evidence(record))
            session.commit();legacy=ScorecardRepository(session)._development_run(record)
            self.assertTrue(legacy["integrity_valid"])
            self.assertTrue(legacy["review_integrity_valid"])
            return legacy

    def test_monitoring_runs_type_aware_exclusions_and_reports_invalid_legacy_criteria_as_failure(self):
        base=coverage_cases.ScorecardSampleCoverageApiTest.create_run(self)
        with database.SessionLocal() as session:
            repository=ScorecardRepository(session)
            draft=repository.create_validation_policy(policy_payload(),"合成排除监控策略","maker","制作者")
            submitted=repository.submit_validation_policy(draft["id"],draft["row_version"],"maker",False)
            published=repository.review_validation_policy(submitted["id"],submitted["row_version"],"publish","独立复核排除监控策略","reviewer","复核人")
            datasets={split:session.get(RuleCenterReplayDatasetSnapshot,base[key]).dataset_id for split,key in
                (("training","dataset_snapshot_id"),("validation","validation_snapshot_id"),("oot","oot_snapshot_id"))}
            config={**base["label_policy"],"exclusion_rules":[rule(False,field="enterprise_risk.shareholder_change")]}
            payload={"code":"EXCLUSION_MONITOR","name":"合成排除监控计划","description":"验证类型明确的持续监控样本取舍",
                "scorecard_asset_id":base["scorecard_asset_id"],"validation_policy_id":published["id"],
                "training_dataset_id":datasets["training"],"validation_dataset_id":datasets["validation"],"oot_dataset_id":datasets["oot"],
                "run_config":config,"cadence":"monthly","timezone_name":"UTC","enabled":True,
                "next_run_at":datetime(2026,10,12,tzinfo=timezone.utc),"owner":"maker"}
            before=self.counts()
            with self.assertRaisesRegex(ValueError,"in 比较值"):
                repository.create_monitoring_plan({**payload,"run_config":{**config,"exclusion_rules":[rule("a,b","in")]}},"maker")
            self.assertEqual(self.counts(),before)
            plan=repository.create_monitoring_plan(payload,"maker")
            result=repository.run_monitoring_plan(plan["id"],plan["row_version"],"maker","制作者",scheduled_for=datetime(2026,10,12,tzinfo=timezone.utc))
            self.assertTrue(result["run"]["report"]["validation_gate"]["passed"])
            self.assertTrue(result["run"]["integrity_valid"])
            for split in datasets:self.assertEqual(result["run"]["report"]["exclusion_evidence"]["splits"][split]["excluded_count"],0)
            stored=session.get(ScorecardValidationMonitoringPlan,plan["id"])
            stored.run_config_json={**stored.run_config_json,"exclusion_rules":[rule("a,b","in")]}
            flag_modified(stored,"run_config_json");session.commit()
            before_runs=session.scalar(select(func.count()).select_from(ScorecardDevelopmentRun))
            failed=repository.run_monitoring_plan(stored.id,stored.row_version,"maker","制作者",scheduled_for=datetime(2026,10,13,tzinfo=timezone.utc))
            self.assertIsNone(failed["run"])
            self.assertEqual(failed["events"][0]["event_type"],"scheduled_run_failed")
            self.assertEqual(session.scalar(select(func.count()).select_from(ScorecardDevelopmentRun)),before_runs)

    def test_legacy_v6_hash_and_snapshots_are_preserved_but_no_new_approval(self):
        run=self.make_legacy(coverage_cases.ScorecardSampleCoverageApiTest.create_run(self))
        before=self.counts();url=f"/api/v1/indicator-center/scorecard-development-runs/{run['id']}/review"
        body={"expected_row_version":run["row_version"],"decision":"approve","comment":"历史排除语义须重新运行验证"}
        response=self.client.post(url,headers=self.reviewer,json=body)
        self.assertEqual(response.status_code,422,response.text);self.assertEqual(self.counts(),before)
        body["decision"]="reject";response=self.client.post(url,headers=self.reviewer,json=body)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()["evidence_hash"],run["evidence_hash"])
        self.assertEqual(response.json()["report"]["schema_version"],"scorecard-development-report-v6")

    def test_legacy_approved_v6_cannot_bind_new_model_candidate_even_with_valid_review_hash(self):
        run=coverage_cases.ScorecardSampleCoverageApiTest.create_run(self)
        response=self.client.post(f"/api/v1/indicator-center/scorecard-development-runs/{run['id']}/review",headers=self.reviewer,
            json={"expected_row_version":run["row_version"],"decision":"approve","comment":"当前完整证据独立复核通过"})
        self.assertEqual(response.status_code,200,response.text)
        legacy=self.make_legacy(response.json())
        with database.SessionLocal() as session:
            with self.assertRaisesRegex(ValueError,"入组日期顺序"):
                ScorecardRepository(session).approved_validation_evidence("tenant-demo-hengxin",legacy["id"],{})
