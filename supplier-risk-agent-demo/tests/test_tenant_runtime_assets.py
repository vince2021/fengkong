from __future__ import annotations

import unittest
from copy import deepcopy
from uuid import uuid4
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select

import backend.database as database
from backend.db_models import DecisionExecutionRecord, DecisionJobRecord, DecisionPipelineDefinition, IndicatorDefinition, ModelReleaseRecord, RatingRunRecord, TenantAssetOverrideRecord
from backend.dependencies import demo_repository
from backend.main import app
from backend.repository import IndicatorDefinitionRepository, clear_persistent_data, content_hash
from backend.tenant_asset_repository import TenantAssetError, TenantAssetRepository
from backend.tenant_runtime_assets import TenantRuntimeAssetResolver
from scripts.seed_indicators import seed_from_pool_json
from scripts.seed_rule_center import seed_all
from tests.database_support import IsolatedTestDatabase


class TenantRuntimeAssetIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.test_database = IsolatedTestDatabase()
        cls.test_database.start()
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.test_database.stop()

    def setUp(self) -> None:
        with database.SessionLocal() as session:
            clear_persistent_data(session)
            seed_from_pool_json(session)
            seed_all(session=session)
            config = demo_repository.get_template("general")
            session.add(ModelReleaseRecord(
                id=str(uuid4()), template_key="general", model_version=config["version"],
                config_json=deepcopy(config), config_hash=content_hash(config), source_change_id=None,
                is_active=True, published_by="runtime-test",
            ))
            session.commit()
        self.model_admin = {"Authorization": "Bearer dev-model-admin"}
        self.risk = {"Authorization": "Bearer dev-risk"}
        self.manager = {"Authorization": "Bearer dev-manager"}
        self.integration = {"Authorization": "Bearer dev-integration"}

    def _publish_model_override(self) -> dict:
        binding = self.client.post(
            "/api/v1/tenant-assets/bindings",
            headers=self.model_admin,
            json={
                "asset_type": "model", "asset_code": "general", "binding_mode": "inherit_active",
                "pinned_version": None, "allow_tenant_override": True, "status": "active",
                "reason": "租户评级运行时覆盖验证",
            },
        )
        self.assertEqual(binding.status_code, 201, binding.text)
        config = demo_repository.get_template("general")
        config["thresholds"]["overdue_rate"] = 0.07
        created = self.client.post(
            "/api/v1/tenant-assets/overrides",
            headers=self.model_admin,
            json={"asset_type": "model", "asset_code": "general", "config": config, "reason": "租户风险偏好阈值调整"},
        )
        self.assertEqual(created.status_code, 201, created.text)
        submitted = self.client.post(
            f"/api/v1/tenant-assets/overrides/{created.json()['id']}/submit",
            headers=self.model_admin,
            json={"expected_row_version": created.json()["row_version"], "reason": "提交独立复核"},
        )
        self.assertEqual(submitted.status_code, 200, submitted.text)
        reviewed = self.client.post(
            f"/api/v1/tenant-assets/overrides/{created.json()['id']}/review",
            headers=self.risk,
            json={"expected_row_version": submitted.json()["row_version"], "decision": "approve", "comment": "覆盖配置验证通过"},
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        return reviewed.json()

    def _indicator_override_candidate(self, code="eri_shareholder_changes_1y") -> tuple[str, dict]:
        with database.SessionLocal() as session:
            config = TenantAssetRepository(session).resolve("tenant-demo-hengxin", "indicator", code)["config"]
        binding = self.client.post("/api/v1/tenant-assets/bindings", headers=self.model_admin, json={
            "asset_type": "indicator", "asset_code": code, "binding_mode": "inherit_active",
            "allow_tenant_override": True, "status": "active", "reason": "筛查指标发布校验测试",
        })
        self.assertEqual(binding.status_code, 201, binding.text)
        return code, config

    def _publish_runtime_override(self, asset_type: str, code: str, config: dict) -> dict:
        response = self.client.post("/api/v1/tenant-assets/bindings", headers=self.model_admin, json={
            "asset_type": asset_type, "asset_code": code, "binding_mode": "inherit_active",
            "allow_tenant_override": True, "status": "active", "reason": "验证实验室与正式执行固定资产一致",
        })
        self.assertEqual(response.status_code, 201, response.text)
        response = self.client.post("/api/v1/tenant-assets/overrides", headers=self.model_admin, json={
            "asset_type": asset_type, "asset_code": code, "config": config, "reason": "独立发布租户运行资产测试",
        })
        self.assertEqual(response.status_code, 201, response.text)
        candidate = response.json()
        response = self.client.post(f"/api/v1/tenant-assets/overrides/{candidate['id']}/submit", headers=self.model_admin, json={
            "expected_row_version": candidate["row_version"], "reason": "提交独立运行资产复核",
        })
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.post(f"/api/v1/tenant-assets/overrides/{candidate['id']}/review", headers=self.risk, json={
            "expected_row_version": response.json()["row_version"], "decision": "approve", "comment": "核对固定资产执行与实验室轨迹一致",
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_lab_trace_simulation_and_saved_rating_share_executed_tenant_rule_and_screening(self):
        with database.SessionLocal() as session:
            config = TenantAssetRepository(session).resolve("tenant-demo-hengxin", "rule", "RSP-CRITICAL")["config"]
        actions = [{"type": "limit_multiplier_cap", "value": 0.2}, {"type": "payment_term_days_cap", "value": 7}]
        config["conditions_json"] = [{"expression": "1 == 1", "operator": "bool", "label": "确定性测试命中"}]
        config["actions_json"] = actions
        published = self._publish_runtime_override("rule", "RSP-CRITICAL", config)
        request = {"counterparty_id": "cp_supplier_low_001", "template_key": "general"}
        with patch("rating.model_impact.rate_counterparty", side_effect=AssertionError("must execute resolved graph")), \
             patch("rating.indicator_evaluator.load_active_indicators", side_effect=AssertionError("must use frozen screening")):
            response = self.client.post("/api/v1/ratings/trace", headers=self.model_admin, json=request)
            self.assertEqual(response.status_code, 200, response.text)
            trace = response.json()
            response = self.client.post("/api/v1/models/impact", headers=self.model_admin, json={
                **request, "field_path": "external.major_litigation_amount", "new_value": 1000000,
            })
            self.assertEqual(response.status_code, 200, response.text)
            impact = response.json()
            response = self.client.post("/api/v1/ratings/run", headers=self.manager, json=request)
            self.assertEqual(response.status_code, 200, response.text)
            saved = response.json()
        self.assertEqual(trace["result"], impact["before"])
        context = trace["runtime_context"]
        self.assertEqual(context["tenant_id"], "tenant-demo-hengxin")
        self.assertEqual(context["asset_resolution_hash"], trace["asset_resolution"]["resolution_hash"])
        self.assertEqual(context["model"]["scoring_method"]["code"], "generic_weighted")
        self.assertTrue(context["model"]["scoring_method"]["model_weights_used"])
        configured_rule = next(rule for stage in context["rule_stages"] for rule in stage["rules"] if rule["code"] == "RSP-CRITICAL")
        self.assertEqual(configured_rule["version"], "tenant-v1")
        self.assertEqual(configured_rule["actions"], actions)
        self.assertEqual(trace["enterprise_risk_screening"], trace["result"]["enterprise_risk_screening"])
        self.assertEqual(saved["enterprise_risk_screening"], trace["enterprise_risk_screening"])
        self.assertEqual(saved["enterprise_risk_screening"]["definition_source"], "frozen_snapshot")
        self.assertEqual(saved["enterprise_risk_screening"]["snapshot_hash"], trace["asset_resolution"]["screening_snapshot_hash"])
        self.assertEqual(trace["asset_resolution"], impact["asset_resolution"])
        self.assertEqual(trace["asset_resolution"], saved["asset_resolution"])
        for result in (trace["result"], impact["before"], impact["after"], saved):
            hit = next(row for row in result["risk_screening_policy"]["hits"] if row["id"] == "RSP-CRITICAL")
            self.assertEqual(hit["rule_version"], f"tenant-v{published['version']}")
            self.assertEqual(hit["actions"], actions)
            self.assertEqual(hit["action_schema"], "rule-actions-v1")
            self.assertEqual(result["suggested_payment_term_days"], 7)
        self.assertEqual(saved["suggested_limit"], trace["result"]["suggested_limit"])
        response = self.client.post("/api/v1/decisions", headers=self.integration, json={
            "request_id": "STAGE191-RULE-PROVENANCE", "counterparty_id": request["counterparty_id"],
            "assets": {"model_key": "general"},
        })
        self.assertEqual(response.status_code, 200, response.text[:1500])
        rule_stage = next(stage for stage in response.json()["trace"]["pipeline"]["stages"] if stage["stage_type"] == "risk_screening")
        actual_rule = next(hit for hit in rule_stage["output"]["triggered_rules"] if hit["code"] == "RSP-CRITICAL")
        self.assertEqual(actual_rule["version"], "tenant-v1")
        self.assertEqual(actual_rule["actions"], actions)
        evidence = next(row for row in rule_stage["output"]["evaluation_evidence"]["rules"] if row["code"] == "RSP-CRITICAL")
        self.assertEqual(evidence["version"], "tenant-v1")
        with database.SessionLocal() as session:
            run = session.get(RatingRunRecord, saved["rating_run_id"])
            self.assertEqual(run.result_json["enterprise_risk_screening"], saved["enterprise_risk_screening"])

    def test_scoring_only_pipeline_does_not_invent_screening_in_lab_or_simulation(self):
        with database.SessionLocal() as session:
            config = TenantAssetRepository(session).resolve("tenant-demo-hengxin", "pipeline", "PIPELINE-GENERAL")["config"]
        config["stages_json"] = [{"stage_type": "scoring"}]
        self._publish_runtime_override("pipeline", "PIPELINE-GENERAL", config)
        request = {"counterparty_id": "cp_supplier_low_001", "template_key": "general"}
        response = self.client.post("/api/v1/ratings/trace", headers=self.model_admin, json=request)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json()["enterprise_risk_screening"])
        self.assertEqual(response.json()["runtime_context"]["screening_indicators"], [])
        self.assertEqual(response.json()["runtime_context"]["rule_stages"], [])
        self.assertFalse(any(item["source"] == "enterprise_risk_pool" for item in response.json()["runtime_context"]["editable_indicators"] if "source" in item))
        self.assertEqual(response.json()["result"]["decision_pipeline_trace"]["pipeline_version"], "tenant-v1")
        self.assertNotIn("risk_screening_policy", response.json()["result"])
        response = self.client.post("/api/v1/models/impact", headers=self.model_admin, json={
            **request, "field_path": "external.major_litigation_amount", "new_value": 1000000,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json()["before_enterprise_risk_screening"])
        self.assertIsNone(response.json()["after_enterprise_risk_screening"])
        self.assertIsNone(response.json()["impact"]["企业风险筛查分变化"])

    def test_multiple_screening_stages_preserve_first_baseline_each_effect_and_duplicate_actions(self):
        from rating.decision_pipeline import run_decision_pipeline_sandbox
        from rating.scorecard import _decorate_pipeline_result
        with database.SessionLocal() as session:
            resolver = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository)
            assets = resolver.resolve_graph("tenant-demo-hengxin", "general")
            sample = demo_repository.get_counterparty("cp_supplier_low_001")
            runtime = resolver.pipeline_context(sample, assets)
        pipeline = {"code": "MULTI-SCREEN", "version": 2, "stages_json": [{"stage_type": "scoring"},
            {"stage_type": "risk_screening", "rule_set_code": "S1"}, {"stage_type": "risk_screening", "rule_set_code": "S2"}]}
        rule_sets = {code: {"code": code, "version": 1, "rule_codes": ["DUP"], "evaluation_strategy": "most_restrictive"} for code in ("S1", "S2")}
        actions = [{"type": "score_adjustment", "value": -2}, {"type": "score_adjustment", "value": -3}]
        rules = {"DUP": {"code": "DUP", "name": "重复扣分动作", "version": "tenant-v5", "conditions_json": [{"expression": "1 == 1"}], "actions_json": actions}}
        original = deepcopy(runtime)
        result = run_decision_pipeline_sandbox(pipeline, rule_sets, rules, runtime)
        self.assertTrue(result["ok"])
        trace_before = deepcopy(runtime["pipeline_trace"])
        decorated = _decorate_pipeline_result(result, runtime)
        policy = decorated["risk_screening_policy"]
        initial_score = runtime["pipeline_trace"]["stages"][0]["output"]["result"]["total_score"]
        self.assertEqual(policy["before"]["total_score"], initial_score)
        self.assertEqual(policy["after"]["total_score"], initial_score - 10)
        self.assertTrue(policy["changed"])
        self.assertEqual([row["stage_index"] for row in policy["stage_effects"]], [1, 2])
        for effect in policy["stage_effects"]:
            self.assertEqual(effect["before"]["total_score"] - effect["after"]["total_score"], 5)
        for hit in policy["hits"]:
            self.assertEqual(hit["actions"], actions)
            self.assertEqual(hit["rule_version"], "tenant-v5")
        self.assertEqual(runtime["pipeline_trace"], trace_before)
        self.assertEqual(runtime["counterparty"], original["counterparty"])

    def test_runtime_context_uses_tenant_model_and_indicator_without_changing_platform_governance_baseline(self):
        from sqlalchemy import event
        from tests.test_screening_input_contract import input_binding
        published_model = self._publish_model_override()
        with database.SessionLocal() as session:
            definition = TenantAssetRepository(session).resolve("tenant-demo-hengxin", "indicator", "eri_registration_years")["config"]
        definition["name"] = "租户特有注册年限"
        definition["field_path"] = "external.stage192_years"
        definition["scoring_json"]["input_contracts"] = [input_binding("external.stage192_years", unit="年")]
        self._publish_runtime_override("indicator", "eri_registration_years", definition)
        writes = []

        def capture(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)

        event.listen(database.engine, "before_cursor_execute", capture)
        try:
            response = self.client.post("/api/v1/ratings/trace", headers=self.model_admin, json={
                "counterparty_id": "cp_supplier_low_001", "template_key": "general",
            })
        finally:
            event.remove(database.engine, "before_cursor_execute", capture)
        self.assertEqual(response.status_code, 200, response.text[:1500])
        self.assertEqual(writes, [])
        context = response.json()["runtime_context"]
        self.assertEqual(context["model"]["version"], f"tenant-v{published_model['version']}")
        self.assertEqual(context["model"]["thresholds"]["overdue_rate"], 0.07)
        selected = next(row for row in context["screening_indicators"] if row["id"] == "eri_registration_years")
        self.assertEqual((selected["name"], selected["version"], selected["field_path"]),
                         ("租户特有注册年限", "tenant-v1", "external.stage192_years"))
        self.assertFalse(selected["observation_supported"])
        editable = next(row for row in context["editable_indicators"] if row["path"] == "external.stage192_years")
        self.assertEqual(editable["unit"], "年")
        self.assertIsNone(response.json()["simulation_inputs"]["external.stage192_years"])
        self.assertIn("租户特有注册年限", editable["label"])
        baseline = self.client.get("/api/v1/models/general", headers=self.model_admin)
        self.assertEqual(baseline.status_code, 200, baseline.text)
        self.assertNotEqual(baseline.json()["version"], context["model"]["version"])
        self.assertNotEqual(baseline.json()["thresholds"]["overdue_rate"], 0.07)
        response = self.client.post("/api/v1/models/impact", headers=self.model_admin, json={
            "counterparty_id": "cp_supplier_low_001", "template_key": "general",
            "field_path": "external.stage192_years", "new_value": 6,
        })
        self.assertEqual(response.status_code, 200, response.text[:1500])
        detail = next(row for row in response.json()["after_enterprise_risk_screening"]["details"] if row["indicator_id"] == selected["id"])
        self.assertEqual(detail["name"], "租户特有注册年限")
        self.assertEqual(detail["actual_value"], 6)

    def test_lab_simulation_inputs_preserve_missing_and_zero_without_exposing_the_whole_profile(self):
        from backend.routers.models import _prepare_governed_input
        request = {"counterparty_id": "cp_supplier_low_001", "template_key": "general"}
        # Use real preparation and execution. A numeric control must not claim
        # a missing or boolean input is a valid numeric baseline.
        screening_value = None
        def prepared(*args, **kwargs):
            sample, readiness = _prepare_governed_input(*args, **kwargs)
            sample["external"].update({"major_litigation_amount": 0, "shareholder_change_count_1y": screening_value})
            sample["private_test_field"] = "must not be exposed"
            return sample, readiness

        for screening_value in (None, False):
            with self.subTest(screening_value=screening_value), patch("backend.routers.models._prepare_governed_input", side_effect=prepared):
                response = self.client.post("/api/v1/ratings/trace", headers=self.model_admin, json=request)
                self.assertEqual(response.status_code, 200, response.text[:1500])
                inputs = response.json()["simulation_inputs"]
                self.assertEqual(inputs["external.major_litigation_amount"], 0)
                self.assertIsNone(inputs["external.shareholder_change_count_1y"])
                self.assertEqual(set(inputs), {row["path"] for row in response.json()["runtime_context"]["editable_indicators"]})
                self.assertNotIn("private_test_field", inputs)

        # Primary scoring has no missing-score downgrade: an invalid numeric
        # input must stop calculation, even though optional screening can degrade.
        def invalid_primary(*args, **kwargs):
            sample, readiness = prepared(*args, **kwargs)
            sample["external"]["admin_penalty_count"] = False
            return sample, readiness
        with patch("backend.routers.models._prepare_governed_input", side_effect=invalid_primary):
            response = self.client.post("/api/v1/ratings/trace", headers=self.model_admin, json=request)
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(response.json()["detail"]["input_errors"], [{"field_path": "external.admin_penalty_count", "expected_type": "number", "reason": "FIELD_TYPE_INVALID"}])

    def _create_indicator_draft(self, code: str, config: dict) -> dict:
        response = self.client.post("/api/v1/tenant-assets/overrides", headers=self.model_admin, json={
            "asset_type": "indicator", "asset_code": code, "config": config, "reason": "调整本租户指标缺失策略",
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_candidate_contract_preview_is_read_only_tenant_scoped_and_resolves_repairs(self):
        from sqlalchemy import event
        from tests.test_screening_input_contract import input_binding
        from backend.security import Principal, ROLE_PERMISSIONS, get_current_principal
        code, config = self._indicator_override_candidate("eri_registration_years")
        config["field_path"] = "external.established_years"
        config["scoring_json"]["input_contracts"] = [input_binding("external.established_years", unit="月")]
        created = self._create_indicator_draft(code, config)
        path = f"/api/v1/tenant-assets/overrides/{created['id']}/input-contract-preview"
        request = {"expected_row_version": created["row_version"], "assets": {"model_key": "general"}}
        writes = []
        def capture(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)
        event.listen(database.engine, "before_cursor_execute", capture)
        try:
            with patch("backend.decision_screening_readiness.evaluate_indicator_pool_v2", side_effect=AssertionError("must not evaluate screening")):
                response = self.client.post(path, headers=self.model_admin, json=request)
        finally:
            event.remove(database.engine, "before_cursor_execute", capture)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(writes, [])
        report = response.json()
        self.assertTrue(report["referenced"])
        self.assertEqual(report["scope"], "selected_model_and_pipeline_only")
        # The live registration-years input has no declaration yet. Do not
        # misattribute its existing cross-scope ambiguity to this candidate.
        self.assertIn("external.established_years", report["remaining_conflict_fields"])
        self.assertNotIn("external.established_years", report["new_conflict_fields"])
        field = next(item for item in report["after"]["fields"] if item["field_path"] == "external.established_years")
        self.assertIn("unit", field["conflict_dimensions"])
        self.assertEqual([ref["field_contract"]["unit"] for ref in field["references"]], ["年", "月"])
        self.assertEqual(field["references"][1]["configuration_asset"]["asset_code"], code)
        self.assertEqual(content_hash({k:v for k,v in report.items() if k != "preview_hash"}), report["preview_hash"])
        with database.SessionLocal() as session:
            row = session.get(TenantAssetOverrideRecord, created["id"])
            self.assertEqual(row.status, "draft")
            self.assertFalse(row.is_active)
            self.assertEqual(row.row_version, created["row_version"])
            self.assertEqual(row.config_hash, created["config_hash"])
            current = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository).resolve_graph("tenant-demo-hengxin", "general")
            self.assertEqual(current["resolution_hash"], report["before"]["asset_resolution_hash"])
        self.assertEqual(self.client.post(path, headers=self.model_admin, json={**request,"expected_row_version":999}).status_code, 409)
        self.assertEqual(self.client.post(path, headers={"Authorization":"Bearer dev-client"}, json=request).status_code, 403)
        alternate = Principal(subject="alt-model-admin", name="独立租户", roles=("model_admin",),
            permissions=frozenset(ROLE_PERMISSIONS["model_admin"]), tenant_id="tenant-demo-alt", client_id="alt-contract-preview")
        app.dependency_overrides[get_current_principal] = lambda: alternate
        try:
            denied = self.client.post(path, json=request)
            self.assertEqual(denied.status_code, 404, denied.text)
            self.assertNotIn(created["config_hash"], denied.text)
        finally:
            app.dependency_overrides.pop(get_current_principal, None)
        config["scoring_json"]["input_contracts"][0]["input_contract"]["unit"] = "年"
        saved = self.client.put(f"/api/v1/tenant-assets/overrides/{created['id']}", headers=self.model_admin,
            json={"expected_row_version":created["row_version"],"config":config,"reason":"修订筛查年限与模型单位一致"})
        self.assertEqual(saved.status_code, 200, saved.text)
        fixed = self.client.post(path, headers=self.model_admin, json={**request,"expected_row_version":saved.json()["row_version"]})
        self.assertEqual(fixed.status_code, 200, fixed.text)
        repaired = next(item for item in fixed.json()["after"]["fields"] if item["field_path"] == "external.established_years")
        self.assertEqual(repaired["conflict_dimensions"], [])
        self.assertIsNone(repaired["exclusion_reason"])
        self.assertIn("external.established_years", fixed.json()["resolved_conflict_fields"])
        submitted = self.client.post(f"/api/v1/tenant-assets/overrides/{created['id']}/submit", headers=self.model_admin,
            json={"expected_row_version":saved.json()["row_version"],"reason":"修订口径后提交独立复核"})
        self.assertEqual(submitted.status_code, 200, submitted.text)
        approved = self.client.post(f"/api/v1/tenant-assets/overrides/{created['id']}/review", headers=self.risk,
            json={"expected_row_version":submitted.json()["row_version"],"decision":"approve","comment":"已核对原生模型与筛查采用同一年单位"})
        self.assertEqual(approved.status_code, 200, approved.text)
        checked = self.client.post("/api/v1/decisions/input-readiness", headers=self.manager, json={
            "request_id":"CONTRACT-REPAIR-CHECK-001","counterparty_id":"cp_supplier_low_001","assets":{"model_key":"general"}})
        self.assertEqual(checked.status_code, 200, checked.text)
        published = next(item for item in checked.json()["supply_contract"]["fields"] if item["field_path"] == "external.established_years")
        self.assertEqual(published["conflict_dimensions"], [])
        self.assertIsNone(published["exclusion_reason"])
        self.assertEqual(published["references"][1]["configuration_asset"]["config_hash"], saved.json()["config_hash"])
        self.assertEqual(published["references"][1]["configuration_asset"]["source_scope"], "tenant_override")

    def test_unreferenced_candidate_preview_does_not_claim_all_consumers_are_safe(self):
        code = "eri_003e886d33c7"
        with database.SessionLocal() as session:
            config = TenantAssetRepository(session).resolve("tenant-demo-hengxin", "indicator", code)["config"]
        bound = self.client.post("/api/v1/tenant-assets/bindings", headers=self.model_admin, json={
            "asset_type":"indicator","asset_code":code,"allow_tenant_override":True,"reason":"检查未被所选模型引用的指标"})
        self.assertEqual(bound.status_code, 201, bound.text)
        created = self._create_indicator_draft(code, config)
        response = self.client.post(f"/api/v1/tenant-assets/overrides/{created['id']}/input-contract-preview", headers=self.model_admin,
            json={"expected_row_version":created["row_version"],"assets":{"model_key":"general"}})
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertEqual(report["status"], "not_referenced")
        self.assertFalse(report["referenced"])
        self.assertEqual(report["field_changes"], [])
        self.assertEqual(report["before"], report["after"])
        self.assertIn("未枚举全部依赖消费者", " ".join(report["limitations"]))

    def test_consumer_preview_enumerates_default_models_and_pinned_subscriptions_without_writes(self):
        from sqlalchemy import event
        from tests.test_screening_input_contract import input_binding
        code, config = self._indicator_override_candidate("eri_registration_years")
        config["scoring_json"]["input_contracts"] = [input_binding("external.established_years", unit="月")]
        created = self._create_indicator_draft(code, config)
        secondary = deepcopy(demo_repository.get_template("general"))
        secondary["name"] = "当前固定订阅的第二消费者"
        with database.SessionLocal() as session:
            session.add(ModelReleaseRecord(id=str(uuid4()), template_key="consumer-stage194", model_version="consumer-v1",
                config_json=secondary, config_hash=content_hash(secondary), is_active=True, published_by="consumer-test"))
            session.commit()
        binding = self.client.post("/api/v1/tenant-assets/bindings", headers=self.model_admin, json={
            "asset_type":"model", "asset_code":"consumer-stage194", "binding_mode":"pinned", "pinned_version":"consumer-v1",
            "reason":"验证模型固定订阅仍解析当前指标覆盖候选"})
        self.assertEqual(binding.status_code, 201, binding.text)
        path = f"/api/v1/tenant-assets/overrides/{created['id']}/input-contract-consumers"
        request = {"expected_row_version":created["row_version"]}
        writes = []
        def capture(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)
        event.listen(database.engine, "before_cursor_execute", capture)
        try:
            with patch.object(TenantRuntimeAssetResolver, "execute_rating", side_effect=AssertionError("must not score")), \
                 patch("backend.decision_screening_readiness.evaluate_indicator_pool_v2", side_effect=AssertionError("must not screen")):
                response = self.client.post(path, headers=self.model_admin, json=request)
        finally:
            event.remove(database.engine, "before_cursor_execute", capture)
        self.assertEqual(response.status_code, 200, response.text[:2000])
        report = response.json()
        self.assertEqual(writes, [])
        self.assertEqual(report["scope"], "current_model_default_routes")
        self.assertTrue(report["coverage"]["coverage_complete"])
        self.assertGreaterEqual(report["coverage"]["referenced_models"], 2)
        rows = {row["model_key"]:row for row in report["models"]}
        self.assertEqual(set(rows), {item["key"] for item in demo_repository.list_templates()} | {"consumer-stage194"})
        for key in ("general", "consumer-stage194"):
            self.assertTrue(rows[key]["referenced"])
            self.assertEqual(rows[key]["status"], "conflicts_detected")
            self.assertIn("external.established_years", rows[key]["remaining_conflict_fields"])
            with database.SessionLocal() as session:
                graph = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository).resolve_rating("tenant-demo-hengxin", key)
                self.assertEqual(graph["resolution_hash"], rows[key]["before_asset_resolution_hash"])
            self.assertNotEqual(rows[key]["before_asset_resolution_hash"], rows[key]["after_asset_resolution_hash"])
        self.assertEqual(rows["consumer-stage194"]["current_model_version"], "consumer-v1")
        self.assertEqual(content_hash({k:v for k,v in report.items() if k != "preview_hash"}), report["preview_hash"])
        paged = self.client.post(path, headers=self.model_admin, json={**request,"limit":1})
        self.assertEqual(paged.status_code, 200, paged.text)
        self.assertEqual(paged.json()["status"], "incomplete")
        self.assertFalse(paged.json()["coverage"]["coverage_complete"])
        self.assertGreater(paged.json()["coverage"]["remaining_models"], 0)
        self.assertEqual(len(paged.json()["models"]), 1)
        self.assertEqual(self.client.post(path, headers=self.model_admin, json={**request,"expected_row_version":999}).status_code, 409)
        self.assertEqual(self.client.post(path, headers=self.model_admin, json={**request,"limit":101}).status_code, 422)
        self.assertEqual(self.client.post(path, headers=self.model_admin, json={**request,"limit":"1"}).status_code, 422)
        self.assertEqual(self.client.post(path, headers=self.manager, json=request).status_code, 403)
        with database.SessionLocal() as session:
            record = session.get(TenantAssetOverrideRecord, created["id"])
            self.assertEqual((record.status,record.row_version,record.config_hash), ("draft",created["row_version"],created["config_hash"]))

    def test_consumer_preview_reports_candidate_and_current_failures_without_claiming_no_impact(self):
        bound = self.client.post("/api/v1/tenant-assets/bindings", headers=self.model_admin, json={
            "asset_type":"model","asset_code":"general","allow_tenant_override":True,"reason":"测试候选运行链依赖缺失"})
        self.assertEqual(bound.status_code, 201, bound.text)
        config = deepcopy(demo_repository.get_template("general"))
        config["decision_pipeline_code"] = "PIPELINE-STAGE194-NOT-FOUND"
        created = self.client.post("/api/v1/tenant-assets/overrides", headers=self.model_admin, json={
            "asset_type":"model","asset_code":"general","config":config,"reason":"保存合法结构但依赖缺失的候选"})
        self.assertEqual(created.status_code, 201, created.text)
        suspended = self.client.post("/api/v1/tenant-assets/bindings", headers=self.model_admin, json={
            "asset_type":"pipeline","asset_code":"PIPELINE-TECH","status":"suspended","reason":"验证另一个模型当前链不可解析"})
        self.assertEqual(suspended.status_code, 201, suspended.text)
        path = f"/api/v1/tenant-assets/overrides/{created.json()['id']}/input-contract-consumers"
        request = {"expected_row_version":created.json()["row_version"]}
        response = self.client.post(path, headers=self.model_admin, json=request)
        self.assertEqual(response.status_code, 200, response.text[:1500])
        report = response.json()
        rows = {row["model_key"]:row for row in report["models"]}
        self.assertEqual(rows["general"]["status"], "candidate_unavailable")
        self.assertEqual(rows["general"]["error"]["code"], "ASSET_NOT_FOUND")
        self.assertIsNone(rows["general"]["referenced"])
        self.assertEqual(rows["tech_enterprise_basic"]["status"], "current_unavailable")
        self.assertEqual(rows["tech_enterprise_basic"]["error"]["code"], "ASSET_BINDING_SUSPENDED")
        self.assertFalse(report["coverage"]["coverage_complete"])
        self.assertEqual(report["status"], "incomplete")
        self.assertGreaterEqual(report["coverage"]["failed_models"], 2)
        from backend.security import Principal, ROLE_PERMISSIONS, get_current_principal
        alternate = Principal(subject="alt-consumer-review",name="独立租户",roles=("model_admin",),
            permissions=frozenset(ROLE_PERMISSIONS["model_admin"]),tenant_id="tenant-demo-alt",client_id="alt-consumer")
        app.dependency_overrides[get_current_principal] = lambda: alternate
        try:
            denied = self.client.post(path, json=request)
            self.assertEqual(denied.status_code, 404, denied.text)
            self.assertNotIn(created.json()["config_hash"], denied.text)
        finally:
            app.dependency_overrides.pop(get_current_principal, None)

    def test_consumer_preview_keeps_authorization_exclusions_and_contract_errors_out_of_success_counts(self):
        code, config = self._indicator_override_candidate("eri_registration_years")
        created = self._create_indicator_draft(code, config)
        path = f"/api/v1/tenant-assets/overrides/{created['id']}/input-contract-consumers"
        request = {"expected_row_version":created["row_version"]}
        require = TenantAssetRepository._require_entitlement
        def only_model_excluded(repository, tenant_id, asset_type, asset_code):
            if asset_type == "model":
                raise TenantAssetError("ASSET_NOT_ENTITLED", "当前产品授权不包含该模型", 403)
            return require(repository, tenant_id, asset_type, asset_code)
        with patch.object(TenantAssetRepository, "_require_entitlement", only_model_excluded):
            response = self.client.post(path, headers=self.model_admin, json=request)
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertEqual(report["coverage"]["checked_models"], 0)
        self.assertEqual(report["coverage"]["excluded_models"], report["coverage"]["total_models"])
        self.assertEqual(report["coverage"]["failed_models"], 0)
        self.assertEqual(report["status"], "incomplete")
        self.assertFalse(report["coverage"]["coverage_complete"])
        for row in report["models"]:
            self.assertIsNone(row["referenced"])
            self.assertNotIn("before_asset_resolution_hash", row)
            self.assertNotIn("candidate_conflicts", row)
        with patch("backend.tenant_input_contract_preview.assess_decision_input", side_effect=ValueError("invalid configuration")):
            response = self.client.post(path, headers=self.model_admin, json=request)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["coverage"]["checked_models"], 0)
        for row in response.json()["models"]:
            self.assertEqual(row["status"], "comparison_unavailable")
            self.assertEqual(row["error"]["code"], "INPUT_CONTRACT_COMPARISON_FAILED")

    def test_model_and_scorecard_candidates_use_resolved_asset_identity_and_fixed_indicator_version(self):
        from backend.scorecard_repository import ScorecardRepository
        from tests.test_scorecard_center import scorecard
        from tests.test_scorecard_input_contract import raw_contract
        definition = scorecard("CONTRACT_PREVIEW_SCORE")
        definition["indicators"][0]["input_contract"] = raw_contract()
        with database.SessionLocal() as session:
            scorecards = ScorecardRepository(session)
            draft = scorecards.create_draft(definition, "建立候选口径检查评分卡", "maker", "模型管理员")
            submitted = scorecards.submit(draft["id"], draft["row_version"], "maker", False)
            scorecards.review(submitted["id"], submitted["row_version"], "publish", "验证评分卡口径检查", "reviewer", "风控经理")
            asset = next(item for item in scorecards.list_assets() if item["code"] == definition["code"])
            model = deepcopy(demo_repository.get_template("general"))
            model["scorecard_binding"] = scorecards.binding_for_asset(asset["id"])
            # Exercise catalog normalization, rather than assuming callers use uppercase codes.
            model["scorecard_binding"]["code"] = definition["code"].lower()
            release = session.scalars(select(ModelReleaseRecord).where(ModelReleaseRecord.template_key == "general", ModelReleaseRecord.is_active.is_(True))).one()
            release.config_json, release.config_hash = deepcopy(model), content_hash(model)
            session.commit()
        for kind, code, config in (("scorecard", definition["code"], definition), ("model", "general", model)):
            with self.subTest(kind=kind):
                bound = self.client.post("/api/v1/tenant-assets/bindings", headers=self.model_admin, json={
                    "asset_type":kind,"asset_code":code,"allow_tenant_override":True,"reason":"检查模型与评分卡候选口径"})
                self.assertEqual(bound.status_code, 201, bound.text)
                candidate = deepcopy(config)
                candidate["name"] = "候选口径检查专用版本"
                if kind == "scorecard":
                    candidate["indicators"][0]["input_contract"]["unit"] = "元"
                created = self.client.post("/api/v1/tenant-assets/overrides", headers=self.model_admin, json={
                    "asset_type":kind,"asset_code":code,"config":candidate,"reason":"候选只在内存中替代目标资产"})
                self.assertEqual(created.status_code, 201, created.text)
                response = self.client.post(f"/api/v1/tenant-assets/overrides/{created.json()['id']}/input-contract-preview", headers=self.model_admin,
                    json={"expected_row_version":created.json()["row_version"],"assets":{"model_key":"general"}})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertTrue(response.json()["referenced"])
                target_path = definition["indicators"][0]["field_path"] if kind == "scorecard" else "requested_limit"
                field = next(item for item in response.json()["after"]["fields"] if item["field_path"] == target_path)
                origin = field["references"][0]["configuration_asset"]
                self.assertEqual(origin["asset_type"], kind)
                self.assertEqual(origin["asset_code"], code)
                self.assertEqual(origin["config_hash"], created.json()["config_hash"])
                self.assertEqual(origin["source_scope"], "tenant_override_candidate")
                if kind == "scorecard":
                    self.assertEqual(field["references"][0]["indicator_version"], definition["indicators"][0]["indicator_version"])
                    self.assertEqual(field["field_contract"]["unit"], "元")

    def test_indicator_invalid_create_and_update_preserve_the_valid_draft(self):
        code, config = self._indicator_override_candidate()
        for key, value in (("default_weight", 0), ("max_score", 4), ("dependencies", [code]), ("data_type", [])):
            with self.subTest(key=key):
                response = self.client.post("/api/v1/tenant-assets/overrides", headers=self.model_admin, json={
                    "asset_type": "indicator", "asset_code": code, "config": {**config, key: value}, "reason": "错误配置必须明确阻断",
                })
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["detail"]["code"], "TENANT_OVERRIDE_CONFIG_INVALID")
                self.assertFalse(response.json()["detail"]["details"]["validation"]["valid"])
        created = self._create_indicator_draft(code, config)
        invalid = deepcopy(config)
        invalid["scoring_json"]["bands"][-1]["value"] = "Infinity"
        response = self.client.put(f"/api/v1/tenant-assets/overrides/{created['id']}", headers=self.model_admin, json={
            "config": invalid, "expected_row_version": created["row_version"], "reason": "错误边界不能覆盖有效草稿",
        })
        self.assertEqual(response.status_code, 422, response.text)
        with database.SessionLocal() as session:
            row = session.get(TenantAssetOverrideRecord, created["id"])
            self.assertEqual(row.config_json, config)
            self.assertEqual(row.config_hash, created["config_hash"])
            self.assertEqual(row.row_version, created["row_version"])
            self.assertEqual(session.query(TenantAssetOverrideRecord).count(), 1)

    def test_indicator_submit_rechecks_legacy_invalid_drafts(self):
        code, config = self._indicator_override_candidate()
        created = self._create_indicator_draft(code, config)
        # Simulate a pre-existing invalid draft saved before domain validation.
        with database.SessionLocal() as session:
            row = session.get(TenantAssetOverrideRecord, created["id"])
            config["scoring_json"]["missing_score"] = 0
            row.config_json, row.config_hash = deepcopy(config), content_hash(config)
            session.commit()
            version = row.row_version
        response = self.client.post(f"/api/v1/tenant-assets/overrides/{created['id']}/submit", headers=self.model_admin, json={
            "expected_row_version": version, "reason": "历史草稿提交时重新校验",
        })
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn("missing_score", response.json()["detail"]["message"])
        with database.SessionLocal() as session:
            row = session.get(TenantAssetOverrideRecord, created["id"])
            self.assertEqual(row.status, "draft")
            self.assertIsNone(row.submitted_at)

    def test_sparse_indicator_override_uses_declared_defaults_without_rewriting_frozen_config(self):
        code, config = self._indicator_override_candidate()
        for key in ("expression", "dependencies", "max_score", "default_weight", "seed_source"):
            config.pop(key)
        created = self._create_indicator_draft(code, config)
        submitted = self.client.post(f"/api/v1/tenant-assets/overrides/{created['id']}/submit", headers=self.model_admin, json={
            "expected_row_version": created["row_version"], "reason": "提交稀疏指标配置独立复核",
        })
        self.assertEqual(submitted.status_code, 200, submitted.text)
        reviewed = self.client.post(f"/api/v1/tenant-assets/overrides/{created['id']}/review", headers=self.risk, json={
            "expected_row_version": submitted.json()["row_version"], "decision": "approve", "comment": "按已声明默认值验证可选字段",
        })
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        with database.SessionLocal() as session:
            resolver = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository)
            assets = resolver.resolve_graph("tenant-demo-hengxin", "general")
            item = next(item for item in assets["indicators"] if item["code"] == code)
            self.assertEqual(item["definition"], config)
            self.assertEqual(item["config_hash"], content_hash(config))
            original = deepcopy(assets)
            runtime = resolver.pipeline_context({"external": {"shareholder_change_count_1y": 0}}, assets)
            from rating.indicator_evaluator import evaluate_indicator_pool_v2
            screening = evaluate_indicator_pool_v2(runtime["counterparty"], runtime["config"], indicator_definitions=runtime["indicator_definitions"], frozen_selection=runtime["indicator_selection"])
            detail = next(item for item in screening["details"] if item["indicator_id"] == code)
            self.assertEqual((detail["score"], detail["data_status"]), (3, "已取得"))
            self.assertEqual(assets, original)

    def test_indicator_review_rechecks_content_despite_a_matching_hash_and_allows_rejection(self):
        code, config = self._indicator_override_candidate()
        created = self._create_indicator_draft(code, config)
        response = self.client.post(f"/api/v1/tenant-assets/overrides/{created['id']}/submit", headers=self.model_admin, json={
            "expected_row_version": created["row_version"], "reason": "提交独立配置复核",
        })
        self.assertEqual(response.status_code, 200, response.text)
        with database.SessionLocal() as session:
            row = session.get(TenantAssetOverrideRecord, created["id"])
            config["scoring_json"]["bands"][-1]["score"] = "Infinity"
            row.config_json, row.config_hash = deepcopy(config), content_hash(config)
            session.commit()
            version = row.row_version
        response = self.client.post(f"/api/v1/tenant-assets/overrides/{created['id']}/review", headers=self.risk, json={
            "expected_row_version": version, "decision": "approve", "comment": "匹配哈希仍不能批准错误配置",
        })
        self.assertEqual(response.status_code, 422, response.text)
        with database.SessionLocal() as session:
            row = session.get(TenantAssetOverrideRecord, created["id"])
            self.assertEqual(row.status, "pending_review")
            self.assertFalse(row.is_active)
        response = self.client.post(f"/api/v1/tenant-assets/overrides/{created['id']}/review", headers=self.risk, json={
            "expected_row_version": version, "decision": "reject", "comment": "退回错误配置供创建人修订",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "rejected")

    def test_old_invalid_published_indicator_cannot_enter_a_new_runtime_snapshot(self):
        with database.SessionLocal() as session:
            row = session.scalars(select(IndicatorDefinition).where(IndicatorDefinition.code == "eri_shareholder_changes_1y", IndicatorDefinition.is_active.is_(True))).one()
            original = deepcopy(row.scoring_json)
            try:
                config = deepcopy(original)
                config["bands"][-1]["score"] = 100
                row.scoring_json = config
                session.commit()
                resolver = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository)
                with self.assertRaises(TenantAssetError) as raised:
                    resolver.resolve_graph("tenant-demo-hengxin", "general")
                self.assertEqual(raised.exception.code, "ASSET_DEPENDENCY_INVALID")
                self.assertEqual(raised.exception.details["indicator_code"], row.code)
                self.assertIn("bands[2].score", raised.exception.message)
            finally:
                row.scoring_json = original
                session.commit()

    def _publish_pipeline_override(self) -> dict:
        binding = self.client.post(
            "/api/v1/tenant-assets/bindings",
            headers=self.model_admin,
            json={
                "asset_type": "pipeline", "asset_code": "PIPELINE-GENERAL", "binding_mode": "inherit_active",
                "pinned_version": None, "allow_tenant_override": True, "status": "active",
                "reason": "租户决策管线运行时覆盖验证",
            },
        )
        self.assertEqual(binding.status_code, 201, binding.text)
        with database.SessionLocal() as session:
            row = session.scalars(select(DecisionPipelineDefinition).where(
                DecisionPipelineDefinition.code == "PIPELINE-GENERAL",
                DecisionPipelineDefinition.is_active.is_(True),
            )).one()
            config = {
                "code": row.code,
                "name": "租户供应商准入管线",
                "version": row.version,
                "stages_json": deepcopy(row.stages_json),
            }
        created = self.client.post(
            "/api/v1/tenant-assets/overrides",
            headers=self.model_admin,
            json={"asset_type": "pipeline", "asset_code": "PIPELINE-GENERAL", "config": config, "reason": "租户管线展示名称调整"},
        )
        self.assertEqual(created.status_code, 201, created.text)
        submitted = self.client.post(
            f"/api/v1/tenant-assets/overrides/{created.json()['id']}/submit",
            headers=self.model_admin,
            json={"expected_row_version": created.json()["row_version"], "reason": "提交租户管线独立复核"},
        )
        self.assertEqual(submitted.status_code, 200, submitted.text)
        reviewed = self.client.post(
            f"/api/v1/tenant-assets/overrides/{created.json()['id']}/review",
            headers=self.risk,
            json={"expected_row_version": submitted.json()["row_version"], "decision": "approve", "comment": "租户管线覆盖验证通过"},
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        return reviewed.json()

    def test_rating_and_sync_decision_use_tenant_override_and_freeze_evidence(self) -> None:
        override = self._publish_model_override()
        contract = self.client.get("/api/v1/decisions/contract", headers=self.integration)
        self.assertEqual(contract.status_code, 200, contract.text)
        contract_model = next(item for item in contract.json()["models"] if item["key"] == "general")
        self.assertEqual(contract_model["active_version"], f"tenant-v{override['version']}")
        self.assertEqual(contract_model["source_scope"], "tenant_override")
        self.assertEqual(contract_model["versions"][0]["override_id"], override["id"])
        self.assertEqual(contract_model["resolution_hash"], contract_model["versions"][0]["resolution_hash"])
        sandbox = self.client.get("/api/v1/decisions/sandbox", headers=self.integration)
        self.assertEqual(sandbox.status_code, 200, sandbox.text)
        self.assertEqual(sandbox.json()["request_example"]["assets"]["model_version"], contract_model["active_version"])
        rated = self.client.post(
            "/api/v1/ratings/run",
            headers=self.manager,
            json={"counterparty_id": "cp_supplier_low_001", "template_key": "general"},
        )
        self.assertEqual(rated.status_code, 200, rated.text)
        body = rated.json()
        self.assertEqual(body["model_version"], f"tenant-v{override['version']}")
        self.assertEqual(body["asset_resolution"]["model"]["source_scope"], "tenant_override")
        self.assertEqual(body["asset_resolution"]["model"]["override_id"], override["id"])
        self.assertEqual(len(body["assets_hash"]), 64)
        with database.SessionLocal() as session:
            run = session.scalars(select(RatingRunRecord)).one()
            self.assertEqual(content_hash(run.asset_snapshot_json), run.assets_hash)
            self.assertEqual(run.asset_snapshot_json["resolution_hash"], body["asset_resolution"]["resolution_hash"])

        request = {
            "request_id": "TENANT-OVERRIDE-SYNC-001", "counterparty_id": "cp_supplier_low_001", "input": None,
            "assets": {"model_key": "general", "pipeline_code": "PIPELINE-GENERAL", "rule_set_versions": {}, "rule_versions": {}},
            "metadata": {"source_system": "ERP", "scenario": "supplier_admission"},
        }
        decided = self.client.post("/api/v1/decisions", headers=self.integration, json=request)
        self.assertEqual(decided.status_code, 200, decided.text)
        self.assertEqual(decided.json()["assets"]["model"]["source_scope"], "tenant_override")
        self.assertEqual(decided.json()["assets"]["model"]["version"], f"tenant-v{override['version']}")
        pinned = deepcopy(request)
        pinned["request_id"] = "TENANT-OVERRIDE-SYNC-002"
        pinned["assets"]["model_version"] = demo_repository.get_template("general")["version"]
        denied = self.client.post("/api/v1/decisions", headers=self.integration, json=pinned)
        self.assertEqual(denied.status_code, 409, denied.text)
        self.assertEqual(denied.json()["error"]["code"], "ASSET_VERSION_NOT_ALLOWED")

    def test_decision_job_executes_the_asset_graph_frozen_when_queued(self) -> None:
        payload = {
            "job_key": "TENANT-FROZEN-JOB-001",
            "requests": [{
                "request_id": "TENANT-FROZEN-ITEM-001", "counterparty_id": "cp_supplier_low_001", "input": None,
                "assets": {"model_key": "general", "pipeline_code": "PIPELINE-GENERAL", "rule_set_versions": {}, "rule_versions": {}},
                "metadata": {"source_system": "ERP", "scenario": "supplier_admission"},
            }],
            "callback": {"mode": "none", "endpoint_url": "", "secret_reference": "", "simulate_status_sequence": [200], "max_attempts": 3},
        }
        queued = self.client.post("/api/v1/decision-jobs", headers=self.integration, json=payload)
        self.assertEqual(queued.status_code, 202, queued.text)
        with database.SessionLocal() as session:
            job = session.get(DecisionJobRecord, queued.json()["id"])
            self.assertEqual(content_hash(job.asset_snapshot_json), job.assets_hash)
            frozen = job.asset_snapshot_json["items"][0]["assets"]
            indicator = frozen["indicators"][0]
            definition = deepcopy(indicator["definition"])
            definition["default_weight"] = 77
            definition["name"] = "入队后发布的指标定义"
            IndicatorDefinitionRepository(session).publish_indicator(definition, "test", "test")
            original = session.scalars(select(DecisionPipelineDefinition).where(
                DecisionPipelineDefinition.code == "PIPELINE-GENERAL",
                DecisionPipelineDefinition.is_active.is_(True),
            )).one()
            original.is_active = False
            session.flush()
            session.add(DecisionPipelineDefinition(
                id=str(uuid4()), code=original.code, name="切换后的平台管线",
                version=original.version + 1, stages_json=deepcopy(original.stages_json), status="published",
                is_active=True, created_by="runtime-test",
            ))
            session.commit()

        with patch("rating.indicator_evaluator.load_active_indicators", side_effect=AssertionError("frozen execution must not read live indicators")):
            completed = self.client.post(f"/api/v1/decision-jobs/{queued.json()['id']}/run", headers=self.integration)
        self.assertEqual(completed.status_code, 200, completed.text)
        self.assertEqual(completed.json()["status"], "completed")
        with database.SessionLocal() as session:
            execution = session.scalars(select(DecisionExecutionRecord)).one()
            self.assertEqual(execution.asset_snapshot_json["pipeline"]["version"], "1")
            self.assertEqual(content_hash(execution.asset_snapshot_json), execution.assets_hash)
            active_version = session.scalar(select(DecisionPipelineDefinition.version).where(
                DecisionPipelineDefinition.code == "PIPELINE-GENERAL",
                DecisionPipelineDefinition.is_active.is_(True),
            ))
            self.assertEqual(active_version, 2)
            self.assertEqual(execution.asset_snapshot_json["indicators"], frozen["indicators"])
            self.assertEqual(execution.asset_snapshot_json["screening_snapshot_hash"], frozen["screening_snapshot_hash"])
            resolver = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository)
            current = resolver.resolve_graph("tenant-demo-hengxin", "general")
            current_indicator = next(item for item in current["indicators"] if item["code"] == indicator["code"])
            self.assertEqual(int(current_indicator["version"]), int(indicator["version"]) + 1)
            self.assertEqual(current_indicator["definition"]["default_weight"], 77)
            # The model's explicit/default selection weights take precedence.
            self.assertEqual(current_indicator["effective_weight"], indicator["effective_weight"])

    def test_frozen_screening_ignores_live_catalog_and_default_selection_changes(self) -> None:
        with database.SessionLocal() as session:
            resolver = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository)
            assets = resolver.resolve_graph("tenant-demo-hengxin", "general")
            sample = demo_repository.get_counterparty("cp_supplier_low_001")
            expected = resolver.execute_rating(sample, assets)
            with patch("rating.indicator_evaluator.load_active_indicators", side_effect=AssertionError("live catalog")), patch("rating.indicator_evaluator.get_model_indicator_selection", side_effect=AssertionError("new defaults")):
                actual = resolver.execute_rating(sample, assets)
            self.assertEqual(actual, expected)
            public = resolver.public_snapshot(assets)
            self.assertEqual(public["screening_snapshot_hash"], content_hash(assets["indicators"]))
            self.assertEqual(len(public["indicators"]), len(assets["indicators"]))
            self.assertNotIn("definition", public["indicators"][0])

    def test_screening_snapshot_missing_or_tampered_is_explicitly_rejected(self) -> None:
        with database.SessionLocal() as session:
            resolver = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository)
            assets = resolver.resolve_graph("tenant-demo-hengxin", "general")
            for key in ("indicators", "screening_snapshot_version", "screening_snapshot_hash"):
                changed = deepcopy(assets)
                changed.pop(key)
                with self.subTest(missing=key), self.assertRaises(TenantAssetError) as caught:
                    resolver.pipeline_context({}, changed)
                self.assertEqual(caught.exception.code, "ASSET_SNAPSHOT_INCOMPLETE")
            for field, value in (("effective_weight", 900), ("definition", {})):
                changed = deepcopy(assets)
                changed["indicators"][0][field] = value
                with self.subTest(tampered=field), self.assertRaises(TenantAssetError) as caught:
                    resolver.pipeline_context({}, changed)
                self.assertEqual(caught.exception.code, "ASSET_INTEGRITY_FAILED")
            # The per-definition check remains independent of the enclosing hash.
            changed["screening_snapshot_hash"] = content_hash(changed["indicators"])
            with self.assertRaises(TenantAssetError) as caught:
                resolver.pipeline_context({}, changed)
            self.assertEqual(caught.exception.code, "ASSET_INTEGRITY_FAILED")

    def test_indicator_override_changes_only_its_tenant_and_suspension_blocks_resolution(self) -> None:
        with database.SessionLocal() as session:
            resolver = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository)
            baseline = resolver.resolve_graph("tenant-demo-hengxin", "general")
            indicator = next(item for item in baseline["indicators"] if item["definition"]["layer"] == "atomic")
        code = indicator["code"]
        binding = self.client.post("/api/v1/tenant-assets/bindings", headers=self.model_admin, json={
            "asset_type": "indicator", "asset_code": code, "binding_mode": "inherit_active",
            "allow_tenant_override": True, "status": "active", "reason": "租户筛查指标隔离验证",
        })
        self.assertEqual(binding.status_code, 201, binding.text)
        config = deepcopy(indicator["definition"])
        config["name"] = "本租户专用筛查指标"
        config["field_path"] = "stage167.missing_field"
        config["scoring_json"]["missing_score"] = 1
        config["default_weight"] = 23
        created = self.client.post("/api/v1/tenant-assets/overrides", headers=self.model_admin, json={
            "asset_type": "indicator", "asset_code": code, "config": config, "reason": "固定缺资料策略测试",
        })
        self.assertEqual(created.status_code, 201, created.text)
        submitted = self.client.post(f"/api/v1/tenant-assets/overrides/{created.json()['id']}/submit", headers=self.model_admin, json={
            "expected_row_version": created.json()["row_version"], "reason": "提交独立复核",
        })
        self.assertEqual(submitted.status_code, 200, submitted.text)
        reviewed = self.client.post(f"/api/v1/tenant-assets/overrides/{created.json()['id']}/review", headers=self.risk, json={
            "expected_row_version": submitted.json()["row_version"], "decision": "approve", "comment": "隔离验证通过",
        })
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        with database.SessionLocal() as session:
            resolver = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository)
            own = resolver.resolve_graph("tenant-demo-hengxin", "general")
            other = resolver.resolve_graph("tenant-demo-alt", "general")
            own_indicator = next(item for item in own["indicators"] if item["code"] == code)
            other_indicator = next(item for item in other["indicators"] if item["code"] == code)
            self.assertEqual(own_indicator["source_scope"], "tenant_override")
            self.assertEqual(own_indicator["definition"]["default_weight"], 23)
            self.assertEqual(own_indicator["effective_weight"], indicator["effective_weight"])
            self.assertEqual(other_indicator["definition"], indicator["definition"])
            from rating.indicator_evaluator import evaluate_indicator_pool_v2
            runtime = resolver.pipeline_context({}, own)
            screening = evaluate_indicator_pool_v2({}, runtime["config"], indicator_definitions=runtime["indicator_definitions"], frozen_selection=runtime["indicator_selection"])
            detail = next(item for item in screening["details"] if item["indicator_id"] == code)
            self.assertEqual((detail["score"], detail["model_weight"]), (1, indicator["effective_weight"]))
        catalog = self.client.get("/api/v1/tenant-assets?asset_type=indicator", headers=self.model_admin)
        current_binding = next(item["binding"] for item in catalog.json()["items"] if item["asset_code"] == code)
        suspended = self.client.patch(f"/api/v1/tenant-assets/bindings/{binding.json()['id']}", headers=self.model_admin, json={
            "status": "suspended", "expected_row_version": current_binding["row_version"], "reason": "暂停筛查依赖测试",
        })
        self.assertEqual(suspended.status_code, 200, suspended.text)
        with database.SessionLocal() as session:
            resolver = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository)
            with self.assertRaises(TenantAssetError) as caught:
                resolver.resolve_graph("tenant-demo-hengxin", "general")
            self.assertEqual(caught.exception.code, "ASSET_BINDING_SUSPENDED")
            self.assertTrue(resolver.resolve_graph("tenant-demo-alt", "general")["indicators"])

    def test_contract_tenant_pipeline_version_can_be_executed_verbatim(self) -> None:
        override = self._publish_pipeline_override()
        contract = self.client.get("/api/v1/decisions/contract", headers=self.integration)
        self.assertEqual(contract.status_code, 200, contract.text)
        pipeline = next(item for item in contract.json()["pipelines"] if item["code"] == "PIPELINE-GENERAL")
        self.assertEqual(pipeline["version"], f"tenant-v{override['version']}")
        self.assertEqual(pipeline["source_scope"], "tenant_override")
        self.assertEqual(pipeline["override_id"], override["id"])

        decided = self.client.post(
            "/api/v1/decisions",
            headers=self.integration,
            json={
                "request_id": "TENANT-PIPELINE-CONTRACT-001",
                "counterparty_id": "cp_supplier_low_001",
                "input": None,
                "assets": {
                    "model_key": "general",
                    "pipeline_code": pipeline["code"],
                    "pipeline_version": pipeline["version"],
                    "rule_set_versions": {},
                    "rule_versions": {},
                },
                "metadata": {"source_system": "ERP", "scenario": "supplier_admission"},
            },
        )
        self.assertEqual(decided.status_code, 200, decided.text)
        self.assertEqual(decided.json()["assets"]["pipeline"]["version"], pipeline["version"])
        self.assertEqual(decided.json()["assets"]["pipeline"]["resolution_hash"], pipeline["resolution_hash"])

    def test_rating_analysis_catalog_uses_override_and_separates_governance_baseline(self):
        override = self._publish_model_override()
        from sqlalchemy import event
        writes = []
        def capture(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)
        event.listen(database.engine, "before_cursor_execute", capture)
        try:
            catalog = self.client.get("/api/v1/ratings/models", headers=self.risk)
            metadata = self.client.get("/api/v1/ratings/models/general", headers=self.risk)
        finally:
            event.remove(database.engine, "before_cursor_execute", capture)
        self.assertEqual(catalog.status_code, 200, catalog.text)
        self.assertEqual(metadata.status_code, 200, metadata.text)
        item = next(row for row in catalog.json()["items"] if row["key"] == "general")
        self.assertEqual(item["version"], f"tenant-v{override['version']}")
        self.assertEqual(item["source_scope"], "tenant_override")
        self.assertTrue(item["analysis_available"])
        self.assertFalse(catalog.json()["input_checked"])
        detail = metadata.json()
        self.assertEqual(detail["model"]["thresholds"]["overdue_rate"], 0.07)
        self.assertNotEqual(detail["model"]["version"], detail["platform_baseline"]["version"])
        self.assertEqual(detail["model"]["version"], detail["asset_resolution"]["model"]["version"])
        self.assertEqual(writes, [])
        trace = self.client.post("/api/v1/ratings/trace", headers=self.risk, json={"counterparty_id":"cp_supplier_low_001","template_key":"general"})
        self.assertEqual(trace.status_code, 200, trace.text)
        self.assertEqual(detail["asset_resolution"]["resolution_hash"], trace.json()["asset_resolution"]["resolution_hash"])

    def test_rating_analysis_catalog_blocks_suspended_dependencies_and_never_copies_failure_details(self):
        response = self.client.post("/api/v1/tenant-assets/bindings", headers=self.model_admin, json={
            "asset_type":"pipeline", "asset_code":"PIPELINE-GENERAL", "status":"suspended", "reason":"分析目录依赖暂停测试"})
        self.assertEqual(response.status_code, 201, response.text)
        catalog = self.client.get("/api/v1/ratings/models", headers=self.risk)
        self.assertEqual(catalog.status_code, 200, catalog.text)
        item = next(row for row in catalog.json()["items"] if row["key"] == "general")
        self.assertFalse(item["analysis_available"])
        self.assertEqual(item["reason_code"], "ASSET_BINDING_SUSPENDED")
        metadata = self.client.get("/api/v1/ratings/models/general", headers=self.risk)
        self.assertEqual(metadata.status_code, 409, metadata.text)
        self.assertEqual(metadata.json()["detail"]["code"], "ASSET_BINDING_SUSPENDED")
        original = TenantRuntimeAssetResolver.resolve_rating
        def secret_error(resolver, tenant, key, *args, **kwargs):
            if key == "general":
                raise TenantAssetError("ASSET_INTEGRITY_FAILED", "private-config-sentinel", 409, {"secret":"private-config-sentinel"})
            return original(resolver, tenant, key, *args, **kwargs)
        with patch.object(TenantRuntimeAssetResolver, "resolve_rating", secret_error):
            catalog = self.client.get("/api/v1/ratings/models", headers=self.risk)
            metadata = self.client.get("/api/v1/ratings/models/general", headers=self.risk)
        self.assertNotIn("private-config-sentinel", catalog.text + metadata.text)

    def test_rating_analysis_catalog_includes_fixed_custom_model_without_a_governance_baseline(self):
        config = deepcopy(demo_repository.get_template("general"))
        config["name"] = "仅固定版本模型"
        config["version"] = "fixed-v1"
        with database.SessionLocal() as session:
            session.add(ModelReleaseRecord(id=str(uuid4()), template_key="analysis-custom", model_version="fixed-v1",
                config_json=config, config_hash=content_hash(config), is_active=False, published_by="analysis-test"))
            session.commit()
        bound = self.client.post("/api/v1/tenant-assets/bindings", headers=self.model_admin, json={
            "asset_type":"model", "asset_code":"analysis-custom", "binding_mode":"pinned", "pinned_version":"fixed-v1", "reason":"验证无平台治理基线的固定分析"})
        self.assertEqual(bound.status_code, 201, bound.text)
        catalog = self.client.get("/api/v1/ratings/models", headers=self.risk)
        item = next(row for row in catalog.json()["items"] if row["key"] == "analysis-custom")
        self.assertTrue(item["analysis_available"])
        self.assertEqual(item["version"], "fixed-v1")
        detail = self.client.get("/api/v1/ratings/models/analysis-custom", headers=self.risk)
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertIsNone(detail.json()["platform_baseline"])
        self.assertEqual(detail.json()["model"]["name"], "仅固定版本模型")
        self.assertEqual(self.client.get("/api/v1/models/analysis-custom", headers=self.risk).status_code, 404)

    def test_rating_analysis_catalog_excludes_other_tenant_bindings_and_enforces_permissions(self):
        from backend.db_models import TenantAssetBindingRecord
        with database.SessionLocal() as session:
            session.add(TenantAssetBindingRecord(id=str(uuid4()),tenant_id="tenant-demo-alt",asset_type="model",
                asset_code="foreign-private-only",binding_mode="inherit_active",status="active",change_reason="隔离测试",
                created_by="test",created_by_name="test",updated_by="test",updated_by_name="test"))
            session.commit()
        catalog = self.client.get("/api/v1/ratings/models", headers=self.risk)
        self.assertEqual(catalog.status_code, 200, catalog.text)
        self.assertEqual(catalog.json()["tenant_id"], "tenant-demo-hengxin")
        self.assertNotIn("foreign-private-only", catalog.text)
        self.assertEqual(self.client.get("/api/v1/ratings/models", headers={"Authorization":"Bearer dev-client"}).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/ratings/models/general", headers=self.integration).status_code, 403)


if __name__ == "__main__":
    unittest.main()
