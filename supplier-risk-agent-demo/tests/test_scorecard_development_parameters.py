"""Sample counts, time windows and classification cutoffs are not coercible."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import unittest

from sqlalchemy import func, select
from sqlalchemy.orm.attributes import flag_modified

import backend.database as database
from backend.db_models import AuditEventRecord, RuleCenterReplayDatasetSnapshot, ScorecardDevelopmentRun, ScorecardValidationMonitoringPlan
from backend.repository import content_hash
from backend.scorecard_development import analyze_scorecard_development, analyze_scorecard_validation
from backend.scorecard_repository import ScorecardRepository
from rating.scorecard_development_parameters import DEVELOPMENT_INTEGER_PARAMETERS, normalized_development_numbers
from tests.test_model_weight_validation import ModelConfigurationApiTestCase
from tests.test_scorecard_center import scorecard
from tests import test_scorecard_sample_coverage as coverage_cases
from tests.test_scorecard_sample_coverage import policy, sample_snapshots
from tests.test_scorecard_validation_thresholds import policy_payload


class DevelopmentNumberDomainTest(unittest.TestCase):
    def test_integer_parameters_and_classification_cutoff_reject_invalid_types_and_ranges(self):
        for key,(lower,upper,default) in DEVELOPMENT_INTEGER_PARAMETERS.items():
            for value in (True,False,"1",1.0,None,{},[],float("nan"),float("inf"),10**400,lower-1,upper+1):
                with self.subTest(key=key,type=type(value).__name__), self.assertRaisesRegex(ValueError,key):
                    normalized_development_numbers({key:value})
            for value in (lower,upper,default): self.assertEqual(normalized_development_numbers({key:value})[key],value)
        for value in (True,False,"0",None,{},[],float("nan"),float("inf"),10**400,-.01,1.01):
            with self.assertRaisesRegex(ValueError,"classification_threshold"):
                normalized_development_numbers({"classification_threshold":value})
        for value in (0,1,.5): self.assertEqual(normalized_development_numbers({"classification_threshold":value})["classification_threshold"],value)

    def test_analysis_validates_even_unused_parameters_and_preserves_input_and_window_warning(self):
        snapshots=sample_snapshots()
        for key,value in (("min_sample_count",True),("maturity_days",False),("classification_threshold",False),("min_segment_sample_count",1)):
            settings=policy();settings[key]=value
            before=content_hash(settings)
            with self.assertRaisesRegex(ValueError,key): analyze_scorecard_validation(scorecard(),snapshots,settings)
            with self.assertRaisesRegex(ValueError,key): analyze_scorecard_development(scorecard(),snapshots["training"],settings)
            self.assertEqual(content_hash(settings),before)
        settings=policy();settings.update(maturity_days=0,classification_threshold=0)
        before=content_hash(settings)
        self.assertTrue(analyze_scorecard_validation(scorecard(),snapshots,settings)["validation_gate"]["passed"])
        self.assertEqual(content_hash(settings),before)
        settings.update(performance_window_days=1,maturity_days=30)
        self.assertTrue(any("表现窗口短于成熟期" in item for item in analyze_scorecard_validation(scorecard(),snapshots,settings)["warnings"]))


class DevelopmentNumberApiTest(ModelConfigurationApiTestCase):
    def counts(self):
        with database.SessionLocal() as session:
            return tuple(session.scalar(select(func.count()).select_from(model)) for model in
                (ScorecardDevelopmentRun,ScorecardValidationMonitoringPlan,AuditEventRecord))

    def test_http_run_and_monitoring_reject_invalid_parameters_without_writes(self):
        before=self.counts()
        for key in (*DEVELOPMENT_INTEGER_PARAMETERS,"classification_threshold"):
            for value in (False,"0",None,float("nan"),10**400):
                with self.subTest(key=key,type=type(value).__name__):
                    config={"positive_labels":["bad"],key:value}
                    response=self._post_raw("/api/v1/indicator-center/scorecard-development-runs",
                        {**config,"scorecard_asset_id":"missing","dataset_snapshot_id":"missing"},self.maker)
                    self.assertEqual(response.status_code,422,response.text)
                    self.assertIn(key,response.text);json.dumps(response.json(),allow_nan=False)
                    plan={"code":"PARAM_TEST","name":"合成参数计划","description":"仅用于参数校验回归",
                        "scorecard_asset_id":"missing","validation_policy_id":"missing","training_dataset_id":"missing",
                        "cadence":"monthly","timezone_name":"UTC","enabled":True,"next_run_at":"2026-10-12T00:00:00Z",
                        "owner":"maker","run_config":config}
                    response=self._post_raw("/api/v1/indicator-center/scorecard-monitoring-plans",{"plan":plan},self.maker)
                    self.assertEqual(response.status_code,422,response.text)
                    self.assertIn(key,response.text);self.assertEqual(self.counts(),before)

    def test_frozen_invalid_numeric_policy_blocks_new_approval_and_binding_but_can_be_rejected(self):
        run=coverage_cases.ScorecardSampleCoverageApiTest.create_run(self)
        with database.SessionLocal() as session:
            record=session.get(ScorecardDevelopmentRun,run["id"])
            label=deepcopy(record.label_policy_json);label["maturity_days"]=False
            record.label_policy_json=label
            evidence={key:run[key] for key in ("scorecard_asset_id","scorecard_code","scorecard_version","scorecard_config_hash",
                "dataset_snapshot_id","dataset_snapshot_hash","validation_snapshot_id","validation_snapshot_hash","oot_snapshot_id","oot_snapshot_hash","report")}
            evidence["label_policy"]=label;record.evidence_hash=content_hash(evidence);session.commit()
            run=ScorecardRepository(session)._development_run(record)
            self.assertTrue(run["integrity_valid"])
            with self.assertRaisesRegex(ValueError,"maturity_days"):
                ScorecardRepository(session).approved_validation_evidence("tenant-demo-hengxin",run["id"],{})
        before=self.counts()
        url=f"/api/v1/indicator-center/scorecard-development-runs/{run['id']}/review"
        body={"expected_row_version":run["row_version"],"decision":"approve","comment":"非法成熟参数不得新批准"}
        response=self.client.post(url,headers=self.reviewer,json=body)
        self.assertEqual(response.status_code,422,response.text);self.assertEqual(self.counts(),before)
        body["decision"]="reject";response=self.client.post(url,headers=self.reviewer,json=body)
        self.assertEqual(response.status_code,200,response.text)

    def test_monitoring_domain_save_and_update_enforce_numbers_and_keep_explicit_zero(self):
        run=coverage_cases.ScorecardSampleCoverageApiTest.create_run(self)
        with database.SessionLocal() as session:
            repository=ScorecardRepository(session)
            draft=repository.create_validation_policy(policy_payload(),"合成监控参数验证策略","maker","制作者")
            submitted=repository.submit_validation_policy(draft["id"],draft["row_version"],"maker",False)
            published=repository.review_validation_policy(submitted["id"],submitted["row_version"],"publish","独立复核确认参数合同","reviewer","复核人")
            snapshot=session.get(RuleCenterReplayDatasetSnapshot,run["dataset_snapshot_id"])
            config={**run["label_policy"],"maturity_days":0,"classification_threshold":0}
            payload={"code":"PARAM_MONITOR","name":"合成监控参数计划","description":"仅用于监控参数合同验证",
                "scorecard_asset_id":run["scorecard_asset_id"],"validation_policy_id":published["id"],"training_dataset_id":snapshot.dataset_id,
                "run_config":config,"cadence":"monthly","timezone_name":"UTC","enabled":True,
                "next_run_at":datetime(2026,10,12,tzinfo=timezone.utc),"owner":"maker"}
            before=self.counts()
            for bad_config in (None,[],{**config,"min_event_count":False}):
                with self.assertRaises(ValueError):repository.create_monitoring_plan({**payload,"run_config":bad_config},"maker")
                self.assertEqual(self.counts(),before)
            plan=repository.create_monitoring_plan(payload,"maker")
            self.assertEqual((plan["run_config"]["maturity_days"],plan["run_config"]["classification_threshold"]),(0,0))
            before=self.counts()
            with self.assertRaisesRegex(ValueError,"min_sample_count"):
                repository.update_monitoring_plan(plan["id"],plan["row_version"],{**payload,"run_config":{**config,"min_sample_count":True}},"maker")
            self.assertEqual(self.counts(),before)
        with database.SessionLocal() as session:
            stored=session.get(ScorecardValidationMonitoringPlan,plan["id"])
            self.assertEqual(stored.row_version,plan["row_version"])
            self.assertIs(type(stored.run_config_json["maturity_days"]),int)
            self.assertEqual(stored.run_config_json["classification_threshold"],0)
            stored.run_config_json={**stored.run_config_json,"classification_threshold":False}
            flag_modified(stored,"run_config_json");session.commit()
            repository=ScorecardRepository(session)
            plan=repository.update_monitoring_plan(stored.id,stored.row_version,payload,"maker")
        with database.SessionLocal() as session:
            stored=session.get(ScorecardValidationMonitoringPlan,plan["id"])
            self.assertIs(type(stored.run_config_json["classification_threshold"]),float)
            stored.run_config_json={**stored.run_config_json,"min_event_count":False}
            flag_modified(stored,"run_config_json");session.commit()
            before_runs=session.scalar(select(func.count()).select_from(ScorecardDevelopmentRun))
            result=ScorecardRepository(session).run_monitoring_plan(stored.id,stored.row_version,"maker","制作者",
                scheduled_for=datetime(2026,10,12,tzinfo=timezone.utc))
            self.assertIsNone(result["run"])
            self.assertEqual(result["plan"]["last_status"],"failed")
            self.assertIn("min_event_count",result["plan"]["last_error"])
            self.assertEqual(result["events"][0]["event_type"],"scheduled_run_failed")
            self.assertEqual(session.scalar(select(func.count()).select_from(ScorecardDevelopmentRun)),before_runs)
