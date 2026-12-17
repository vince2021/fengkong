from __future__ import annotations

import unittest
import json
from copy import deepcopy
from datetime import date
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy import select

import backend.database as database
from backend.db_models import DecisionExecutionRecord, ModelChangeRecord, ScorecardDevelopmentRun
from backend.main import app
from backend.repository import DemoRepository, ModelGovernanceRepository, RuleCenterReplayDatasetRepository, clear_persistent_data, content_hash
from backend.scorecard_repository import ScorecardRepository
from tests.database_support import IsolatedTestDatabase
from tests.test_scorecard_center import scorecard
from tests.test_scorecard_input_contract import raw_contract

TENANT_ID = "tenant-demo-hengxin"


class TestModelScorecardBindingApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = IsolatedTestDatabase()
        cls.db.start()
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.db.stop()

    def setUp(self):
        with database.SessionLocal() as session:
            clear_persistent_data(session)
            repository = ScorecardRepository(session)
            draft = repository.create_draft(scorecard("MODEL_BIND_SCORE"), "建立模型绑定评分卡", "maker", "模型管理员")
            submitted = repository.submit(draft["id"], draft["row_version"], "maker", False)
            repository.review(submitted["id"], submitted["row_version"], "publish", "模型绑定复核通过", "reviewer", "风控经理")
            self.asset = repository.list_assets()[0]
        self.headers = {"Authorization": "Bearer dev-model-admin"}

    def _payload(self) -> dict:
        model = self.client.get("/api/v1/models/general", headers=self.headers).json()
        return {
            "template_key": "general", "candidate_version": f"{model['version']}-SCORECARD",
            "change_reason": "绑定已发布评分卡并验证不可变执行快照",
            "weights": model["weights"], "thresholds": model["thresholds"],
            "strong_rules": model["strong_rules"], "strategy_mapping": model["strategy_mapping"],
            "indicator_selection": [{"indicator_id": item["id"], "weight": item["model_weight"], "enabled": item["enabled"]} for item in model["indicator_selection"]],
            "risk_screening_policy": model["risk_screening_policy"], "scorecard_id": self.asset["id"],
        }

    def _approved_validation(self) -> dict:
        with database.SessionLocal() as session:
            datasets = RuleCenterReplayDatasetRepository(session)
            snapshots = []
            for split in ("TRAIN", "VALID", "OOT"):
                dataset = datasets.create_dataset(TENANT_ID, f"MODEL-{split}-{uuid4().hex[:8]}", f"模型{split}样本", "评分卡模型绑定验证", "validator", "模型验证员")
                records = []
                for index in range(8):
                    event = index >= 4
                    records.append({
                        "id": f"{split.lower()}-{index}",
                        "cohort_date": {"TRAIN":"2025-10-01", "VALID":"2025-11-01", "OOT":"2025-12-01"}[split],
                        "name": f"{split}样本{index}",
                        "counterparty_type": "supplier",
                        "enterprise_risk": {"shareholder_change": 2 if event else 0},
                        "observed_at": f"2026-01-{index + 1:02d}",
                        "outcome": "bad" if event else "good",
                        "predicted_pd": 0.8 if event else 0.2,
                    })
                snapshots.append(datasets.import_snapshot(TENANT_ID, dataset["id"], {
                    "source_name": f"{split}固定样本", "schema_version": "1.0", "as_of_date": date(2026, 6, 30),
                    "evidence_reference": f"test://model-scorecard/{split.lower()}", "data_classification": "synthetic",
                    "field_mapping": {}, "label_field": "outcome", "observed_at_field": "observed_at", "records": records,
                }, "validator", "模型验证员"))
            scorecards = ScorecardRepository(session)
            run = scorecards.create_development_run(TENANT_ID, {
                "scorecard_asset_id": self.asset["id"], "dataset_snapshot_id": snapshots[0]["id"],
                "validation_snapshot_id": snapshots[1]["id"], "oot_snapshot_id": snapshots[2]["id"],
                "subject_id_field": "id", "cohort_date_field": "cohort_date", "predicted_probability_field": "predicted_pd",
                "positive_labels": ["bad"], "observation_start": date(2026, 1, 1), "observation_end": date(2026, 3, 31),
                "performance_window_days": 90, "maturity_days": 30, "min_sample_count": 8,
                "min_event_count": 4, "min_non_event_count": 4, "exclusion_rules": [],
            }, "validator", "模型验证员")
            reviewed = scorecards.review_development_run(run["id"], run["row_version"], "approve", "独立复核确认评分卡验证门禁通过", "risk", "风控经理")
            self.assertTrue(reviewed["review_integrity_valid"], "评分卡复核提交后必须保持证据哈希有效")
            return reviewed

    def test_candidate_resolves_published_asset_to_immutable_binding(self):
        response = self.client.post("/api/v1/model-governance/changes", json=self._payload(), headers=self.headers)
        self.assertEqual(response.status_code, 201, response.text)
        change = response.json()
        binding = change["config"]["scorecard_binding"]
        self.assertEqual(binding["scorecard_asset_id"], self.asset["id"])
        self.assertEqual(binding["code"], self.asset["code"])
        self.assertEqual(binding["version"], self.asset["version"])
        self.assertEqual(binding["config_hash"], self.asset["config_hash"])
        self.assertEqual(content_hash(binding["config"]), binding["config_hash"])
        self.assertTrue(change["impact"]["scorecard_binding_changed"])

    def test_declared_custom_input_full_governance_supplement_and_decision_chain(self):
        from backend.dependencies import demo_repository
        from scripts.seed_indicators import seed_from_pool_json
        from scripts.seed_rule_center import seed_all

        # Publish a real reviewed scorecard revision, with explicit input semantics.
        definition = scorecard("MODEL_BIND_SCORE")
        definition["indicators"][0]["input_contract"] = raw_contract()
        created = self.client.post("/api/v1/indicator-center/scorecard-changes", headers=self.headers,
            json={"definition": definition, "change_reason": "为自定义指标建立可复核的原始资料输入口径"})
        self.assertEqual(created.status_code, 201, created.text)
        draft = created.json()
        submitted = self.client.post(f"/api/v1/indicator-center/scorecard-changes/{draft['id']}/submit", headers=self.headers,
            json={"expected_row_version": draft["row_version"]})
        self.assertEqual(submitted.status_code, 200, submitted.text)
        risk = {"Authorization": "Bearer dev-risk"}
        published = self.client.post(f"/api/v1/indicator-center/scorecard-changes/{draft['id']}/review", headers=risk,
            json={"expected_row_version": submitted.json()["row_version"], "decision": "publish", "comment": "独立复核输入来源单位和导入对应关系"})
        self.assertEqual(published.status_code, 200, published.text)
        with database.SessionLocal() as session:
            self.asset = next(item for item in ScorecardRepository(session).list_assets() if item["is_active"])
            seed_from_pool_json(session)
            seed_all(session=session)
        validation = self._approved_validation()
        payload = self._payload()
        payload["scorecard_validation_run_id"] = validation["id"]
        response = self.client.post("/api/v1/model-governance/changes", headers=self.headers, json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        change = response.json()
        self.assertTrue(change["validation"]["valid"], change["validation"])
        self.assertTrue(change["validation"]["model_risk"]["release_gate"]["passed"], change["validation"])

        with database.SessionLocal() as session:
            datasets = RuleCenterReplayDatasetRepository(session)
            dataset = datasets.create_dataset(TENANT_ID, f"CUSTOM-INPUT-{uuid4().hex[:8]}", "自定义供数比较", "合成演练非客户验收", "validator", "模型验证员")
            records = []
            base = demo_repository.get_counterparty("cp_supplier_low_001")
            for index in range(8):
                sample = deepcopy(base)
                sample.update(id=f"custom-{index}", enterprise_risk={"shareholder_change": 0 if index < 4 else 2}, outcome="good" if index < 4 else "bad")
                records.append(sample)
            snapshot = datasets.import_snapshot(TENANT_ID, dataset["id"], {
                "source_name": "自定义指标合成比较样本", "schema_version": "1.0", "as_of_date": date(2026, 6, 30),
                "evidence_reference": "test://custom-input/comparison", "data_classification": "synthetic",
                "field_mapping": {}, "label_field": "outcome", "observed_at_field": None, "records": records,
            }, "validator", "模型验证员")
        comparison = self.client.post(f"/api/v1/model-governance/changes/{change['id']}/comparison-evidence/run", headers=self.headers,
            json={"expected_row_version": change["row_version"], "dataset_snapshot_id": snapshot["id"],
                "champion_pipeline_code": "LEGACY-SCORECARD", "challenger_pipeline_code": "LEGACY-SCORECARD",
                "segment_field": "counterparty_type", "positive_labels": ["bad"], "positive_admissions": ["reject", "禁入"],
                "sample_limit": 500, "max_execution_failure_rate": 0, "max_psi": 100,
                "max_rating_change_rate": 1, "max_admission_change_rate": 1, "max_absolute_average_score_delta": 100,
                "max_segment_absolute_score_delta": 100, "max_ks_drop": 1, "require_labeled_evidence": False, "evidence_valid_days": 30})
        self.assertEqual(comparison.status_code, 200, comparison.text)
        bound = comparison.json()
        self.assertTrue(bound["comparison_evidence"]["gate"]["passed"], bound["comparison_evidence"])
        submitted_model = self.client.post(f"/api/v1/model-governance/changes/{change['id']}/submit", headers=self.headers,
            json={"expected_row_version": bound["row_version"]})
        self.assertEqual(submitted_model.status_code, 200, submitted_model.text)
        published_model = self.client.post(f"/api/v1/model-governance/changes/{change['id']}/review", headers=risk,
            json={"expected_row_version": submitted_model.json()["row_version"], "decision": "publish", "comment": "合成演练验证通过并独立发布模型"})
        self.assertEqual(published_model.status_code, 200, published_model.text)

        detail = self.client.get("/api/v1/models/general", headers=self.headers)
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()["scoring_method"]["code"], "governed_scorecard")
        self.assertFalse(detail.json()["scoring_method"]["model_weights_used"])
        self.assertEqual(detail.json()["native_scoring_method"]["code"], "generic_weighted")

        manager = {"Authorization": "Bearer dev-manager"}
        sample_key = uuid4().hex[:12]
        identifier = f"cp_custom_contract_{sample_key}"
        row = {**deepcopy(base), "id": identifier, "credit_code": f"CUSTOM{sample_key.upper()}", "name": "合成自定义指标企业",
            "current_limit": 300000, "current_payment_term_days": 30}
        row.pop("enterprise_risk", None)
        import_payload = {"import_key": "CUSTOM-INPUT-BASE", "file_name": "custom.json", "file_format": "json",
            "content": json.dumps([row]), "duplicate_strategy": "reject", "field_mapping": {}, "reason": "导入自定义评分卡合成演练企业"}
        checked = self.client.post("/api/v1/counterparties/imports/precheck", headers=manager, json=import_payload)
        self.assertEqual(checked.status_code, 201, checked.text)
        self.assertEqual(checked.json()["status"], "prechecked", checked.text)
        def commit(batch):
            response = self.client.post(f"/api/v1/counterparties/imports/{batch['id']}/commit", headers=manager,
                json={"expected_row_version": batch["row_version"], "preview_hash": batch["preview_hash"], "reason": "显式提交合成企业受控导入"})
            self.assertEqual(response.status_code, 200, response.text)
        commit(checked.json())
        request = {"request_id": "CUSTOM-INPUT-READINESS", "counterparty_id": identifier,
            "assets": {"model_key": "general", "model_version": payload["candidate_version"]}, "metadata": {"scenario": "enterprise_rating"}}
        before = self.client.post("/api/v1/decisions/input-readiness", headers=manager, json=request)
        self.assertEqual(before.status_code, 200, before.text)
        field = next(item for item in before.json()["readiness"]["fields"] if item.get("indicator_code") == "shareholder_change")
        self.assertEqual(field["status"], "missing")
        self.assertEqual(field["field_contract"]["import_target"], raw_contract()["import_target"])
        preview = self.client.post(f"/api/v1/counterparties/{identifier}/supplement-draft", headers=manager,
            json={"assets": request["assets"], "readiness_hash": before.json()["readiness"]["readiness_hash"],
                "values": {raw_contract()["import_target"]: 0}})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["input_comparison"]["available_delta"], 1)
        supplemented = self.client.post("/api/v1/counterparties/imports/precheck", headers=manager,
            json={**import_payload, "import_key": "CUSTOM-INPUT-SUPPLEMENT", "content": preview.json()["content"], "duplicate_strategy": "update"})
        self.assertEqual(supplemented.status_code, 201, supplemented.text)
        self.assertEqual(supplemented.json()["status"], "prechecked")
        commit(supplemented.json())
        request["request_id"] = "CUSTOM-INPUT-DECISION"
        request["input_evidence"] = {"counterparty_import_batch_id": supplemented.json()["id"], "require_quality_evidence": True}
        after = self.client.post("/api/v1/decisions/input-readiness", headers=manager, json=request)
        self.assertEqual(after.status_code, 200, after.text)
        self.assertTrue(after.json()["ready_for_execution_inputs"], after.text)
        decision = self.client.post("/api/v1/decisions", headers=manager, json=request)
        self.assertEqual(decision.status_code, 200, decision.text)
        frozen = decision.json()["trace"]["input"]["model_readiness"]
        self.assertEqual(frozen, after.json()["readiness"])
        execution = decision.json()["decision"]["scorecard_execution"]
        self.assertEqual(str(execution["version"]), str(self.asset["version"]))
        self.assertEqual(execution["config_hash"], self.asset["config_hash"])
        self.assertEqual(execution["details"][0]["actual_value"], 0)
        self.assertEqual(execution["details"][0]["bin_label"], "无变更")
        with database.SessionLocal() as session:
            record = session.scalar(select(DecisionExecutionRecord).where(DecisionExecutionRecord.request_id == request["request_id"]))
            stored = record.asset_snapshot_json["scorecard"]["config"]["indicators"][0]["input_contract"]
            self.assertEqual(stored, raw_contract())
            self.assertEqual(record.normalized_input_json["enterprise_risk"]["shareholder_change"], 0)
        replay = self.client.post("/api/v1/decisions", headers=manager, json=request)
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertTrue(replay.json()["idempotent"])
        self.assertEqual(replay.json()["evidence"], decision.json()["evidence"])
        # The explanation UI consumes these exact frozen fields. Publishing a
        # new scorecard must not replace the old decision's bins or weights.
        revised = scorecard("MODEL_BIND_SCORE")
        revised["indicators"][0]["input_contract"] = raw_contract()
        revised["indicators"][0]["bins"][0]["score"] = 60
        with database.SessionLocal() as session:
            repository = ScorecardRepository(session)
            draft = repository.create_draft(revised, "验证新评分卡不覆盖历史决策解释", "maker", "模型管理员")
            submitted = repository.submit(draft["id"], draft["row_version"], "maker", False)
            repository.review(submitted["id"], submitted["row_version"], "publish", "独立复核新评分卡解释版本", "reviewer", "风控经理")
            active = next(item for item in repository.list_assets() if item["is_active"])
        self.assertNotEqual(active["config_hash"], execution["config_hash"])
        historical = self.client.get(f"/api/v1/decisions/{request['request_id']}", headers=manager)
        self.assertEqual(historical.status_code, 200, historical.text)
        for field in ("scorecard_execution", "main_deductions", "risk_screening_policy"):
            self.assertEqual(historical.json()["decision"].get(field), decision.json()["decision"].get(field))
        self.assertEqual(historical.json()["evidence"], decision.json()["evidence"])

        new_request = {**deepcopy(request), "request_id": "CUSTOM-INPUT-BATCH-NEW"}
        queued = self.client.post("/api/v1/decision-jobs", headers=manager,
            json={"job_key": "CUSTOM-INPUT-EXPLANATION-BATCH", "requests": [request, new_request]})
        self.assertEqual(queued.status_code, 202, queued.text)
        job_id = queued.json()["id"]
        completed = self.client.post(f"/api/v1/decision-jobs/{job_id}/run", headers=manager)
        self.assertEqual(completed.status_code, 200, completed.text)
        self.assertEqual(completed.json()["failures"], [])
        for index, origin in enumerate(("reused_idempotent_execution", "executed_from_batch_snapshot")):
            evidence = self.client.get(f"/api/v1/decision-jobs/{job_id}/results/{index}/evidence", headers=manager)
            self.assertEqual(evidence.status_code, 200, evidence.text)
            self.assertEqual(evidence.json()["binding"]["execution_origin"], origin)
            frozen_result = evidence.json()["execution"]["decision"]
            self.assertEqual(frozen_result["scorecard_execution"], execution)
            self.assertEqual(frozen_result.get("main_deductions"), decision.json()["decision"].get("main_deductions"))
            self.assertEqual(frozen_result.get("risk_screening_policy"), decision.json()["decision"].get("risk_screening_policy"))
            self.assertEqual(content_hash(frozen_result), evidence.json()["execution"]["evidence"]["result_hash"])
        current = self.client.get(f"/api/v1/counterparties/{identifier}", headers=manager).json()
        self.assertEqual(current["enterprise_risk"]["shareholder_change"], 0)
        self.assertEqual((current["current_limit"], current["current_payment_term_days"]), (300000, 30))

    def test_unknown_scorecard_asset_is_rejected(self):
        payload = self._payload()
        payload["scorecard_id"] = "missing-scorecard"
        response = self.client.post("/api/v1/model-governance/changes", json=payload, headers=self.headers)
        self.assertEqual(response.status_code, 404)

    def test_runtime_scorecard_pin_checks_identity_and_catalog_suspension(self):
        from backend.dependencies import demo_repository
        from backend.tenant_asset_repository import TenantAssetError, TenantAssetRepository
        from backend.tenant_runtime_assets import TenantRuntimeAssetResolver

        with database.SessionLocal() as session:
            binding = ScorecardRepository(session).binding_for_asset(self.asset["id"])
            resolver = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository)
            self.assertEqual(resolver._resolve_bound_scorecard(TENANT_ID, binding)["asset_id"], self.asset["id"])
            for field, value in (("scorecard_asset_id", "wrong-asset"), ("config_hash", "0" * 64)):
                with self.subTest(field=field), self.assertRaises(TenantAssetError) as error:
                    resolver._resolve_bound_scorecard(TENANT_ID, {**binding, field: value})
                self.assertEqual(error.exception.code, "ASSET_INTEGRITY_FAILED")
        suspended = self.client.post("/api/v1/tenant-assets/bindings", headers=self.headers,
            json={"asset_type": "scorecard", "asset_code": self.asset["code"], "status": "suspended",
                  "reason": "验证固定评分卡仍受租户停用约束"})
        self.assertEqual(suspended.status_code, 201, suspended.text)
        with database.SessionLocal() as session:
            resolver = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository)
            with self.assertRaises(TenantAssetError) as error:
                resolver._resolve_bound_scorecard(TENANT_ID, binding)
            self.assertEqual(error.exception.code, "ASSET_BINDING_SUSPENDED")

    def test_candidate_binds_matching_approved_pass_validation(self):
        validation = self._approved_validation()
        payload = self._payload()
        payload["scorecard_validation_run_id"] = validation["id"]
        response = self.client.post("/api/v1/model-governance/changes", json=payload, headers=self.headers)

        self.assertEqual(response.status_code, 201, response.text)
        evidence = response.json()["scorecard_validation_evidence"]
        self.assertTrue(evidence["current_valid"])
        self.assertEqual(evidence["validation_run_id"], validation["id"])
        self.assertEqual(evidence["scorecard_asset_id"], self.asset["id"])
        self.assertEqual(evidence["evidence_hash"], validation["evidence_hash"])
        self.assertEqual(evidence["review_hash"], validation["review_hash"])
        self.assertTrue(evidence["binding_hash"])

    def test_scorecard_candidate_without_validation_cannot_submit(self):
        created = self.client.post("/api/v1/model-governance/changes", json=self._payload(), headers=self.headers).json()
        response = self.client.post(
            f"/api/v1/model-governance/changes/{created['id']}/submit",
            json={"expected_row_version": created["row_version"]}, headers=self.headers,
        )
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn("缺少已批准的评分卡开发验证证据", response.text)

    def test_pending_validation_run_cannot_be_bound(self):
        validation = self._approved_validation()
        with database.SessionLocal() as session:
            run = session.get(ScorecardDevelopmentRun, validation["id"])
            run.review_status = "pending_review"
            run.review_hash = None
            session.commit()
        payload = self._payload()
        payload["candidate_version"] += "-PENDING"
        payload["scorecard_validation_run_id"] = validation["id"]
        response = self.client.post("/api/v1/model-governance/changes", json=payload, headers=self.headers)
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn("尚未完成有效的独立批准", response.text)

    def test_tampered_validation_binding_is_reported_and_blocks_submit(self):
        validation = self._approved_validation()
        payload = self._payload()
        payload["scorecard_validation_run_id"] = validation["id"]
        created = self.client.post("/api/v1/model-governance/changes", json=payload, headers=self.headers).json()
        with database.SessionLocal() as session:
            record = session.get(ModelChangeRecord, created["id"])
            record.scorecard_validation_evidence_json["evidence_hash"] = "0" * 64
            flag_modified(record, "scorecard_validation_evidence_json")
            session.commit()

        listed = self.client.get("/api/v1/model-governance/changes?template_key=general", headers=self.headers).json()
        current = next(item for item in listed if item["id"] == created["id"])
        self.assertFalse(current["scorecard_validation_evidence"]["current_valid"])
        self.assertIn("绑定哈希不一致", current["scorecard_validation_evidence"]["current_error"])
        blocked = self.client.post(f"/api/v1/model-governance/changes/{created['id']}/submit", json={"expected_row_version": current["row_version"]}, headers=self.headers)
        self.assertEqual(blocked.status_code, 422, blocked.text)
        self.assertIn("绑定哈希不一致", blocked.text)

    def test_final_publish_revalidates_underlying_scorecard_evidence(self):
        validation = self._approved_validation()
        payload = self._payload()
        payload["scorecard_validation_run_id"] = validation["id"]
        created = self.client.post("/api/v1/model-governance/changes", json=payload, headers=self.headers).json()
        with database.SessionLocal() as session:
            change = session.get(ModelChangeRecord, created["id"])
            change.status = "pending_review"
            run = session.get(ScorecardDevelopmentRun, validation["id"])
            run.report_json["summary"]["eligible_sample_count"] = 999
            flag_modified(run, "report_json")
            session.commit()
            session.refresh(change)
            with self.assertRaisesRegex(ValueError, "证据完整性校验失败"):
                ModelGovernanceRepository(session).review_change(
                    change.id, change.row_version, "publish", "最终审核尝试发布篡改证据",
                    "final-reviewer", "最终审核人", DemoRepository(),
                )

    def test_bound_version_does_not_drift_when_new_scorecard_version_is_published(self):
        from backend.dependencies import demo_repository
        from backend.tenant_asset_repository import TenantAssetRepository
        from backend.tenant_runtime_assets import TenantRuntimeAssetResolver
        from scripts.seed_indicators import seed_from_pool_json
        from scripts.seed_rule_center import seed_all

        with database.SessionLocal() as session:
            repository = ScorecardRepository(session)
            frozen = repository.binding_for_asset(self.asset["id"])
            definition_v2 = scorecard("MODEL_BIND_SCORE")
            definition_v2["indicators"][0]["bins"][0]["score"] = 95
            draft = repository.create_draft(definition_v2, "发布评分卡第二版", "maker", "模型管理员")
            submitted = repository.submit(draft["id"], draft["row_version"], "maker", False)
            repository.review(submitted["id"], submitted["row_version"], "publish", "第二版独立复核通过", "reviewer", "风控经理")
            reloaded = repository.binding_for_asset(self.asset["id"])
            active = next(asset for asset in repository.list_assets() if asset["is_active"])
            seed_from_pool_json(session)
            seed_all(session=session)
            candidate = deepcopy(demo_repository.get_template("general"))
            candidate["scorecard_binding"] = frozen
            graph = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository).resolve_config_graph(
                TENANT_ID, "general", candidate, "fixed-candidate-v1",
                source_scope="model_change_candidate", asset_id="candidate-pin-check")
            self.assertEqual(graph["scorecard"]["asset_id"], self.asset["id"])
            self.assertEqual(graph["scorecard"]["config_hash"], frozen["config_hash"])

        self.assertEqual(reloaded, frozen)
        self.assertEqual(reloaded["version"], 1)
        self.assertEqual(active["version"], 2)
        self.assertNotEqual(active["config_hash"], frozen["config_hash"])

    def test_changing_scorecard_binding_clears_stale_comparison_evidence(self):
        created = self.client.post("/api/v1/model-governance/changes", json=self._payload(), headers=self.headers).json()
        with database.SessionLocal() as session:
            record = session.get(ModelChangeRecord, created["id"])
            record.comparison_evidence_json = {"comparison_run_id": "stale-comparison"}
            session.commit()
            session.refresh(record)
            expected_row_version = record.row_version

        payload = self._payload()
        payload.pop("template_key")
        payload.pop("candidate_version")
        payload["expected_row_version"] = expected_row_version
        payload["scorecard_id"] = None
        response = self.client.put(f"/api/v1/model-governance/changes/{created['id']}", json=payload, headers=self.headers)

        self.assertEqual(response.status_code, 200, response.text)
        updated = response.json()
        self.assertIsNone(updated["config"]["scorecard_binding"])
        self.assertFalse(updated["impact"]["scorecard_binding_changed"])
        self.assertEqual(updated["comparison_evidence"], {})


if __name__ == "__main__":
    unittest.main()
