from copy import deepcopy
from datetime import datetime, timezone
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import event, func, select

import backend.database as database
from backend.db_models import ApprovalCaseRecord, EnterpriseIndicatorObservationRecord, ModelReleaseRecord, RatingRunRecord
from backend.dependencies import demo_repository
from backend.counterparty_repository import CounterpartyRepository
from backend.indicator_observations import apply_effective_observations
from backend.main import app
from backend.repository import clear_persistent_data, content_hash
from backend.tenant_asset_repository import TenantAssetRepository
from backend.tenant_runtime_assets import TenantRuntimeAssetResolver
from rating.enterprise_indicator_pool import get_enterprise_risk_indicator, get_model_indicator_selection, get_indicator_pool
from scripts.seed_indicators import seed_from_pool_json
from scripts.seed_rule_center import seed_all
from tests.database_support import IsolatedTestDatabase


class IndicatorObservationApplicabilityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.database = IsolatedTestDatabase(); cls.database.start(); cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.database.stop()

    def setUp(self):
        with database.SessionLocal() as session:
            clear_persistent_data(session); seed_from_pool_json(session); seed_all(session=session)
            # Master-data edits persist independently of workflow cleanup. Restore
            # the synthetic sample so tests do not inherit another test's values.
            sample = demo_repository.get_counterparty("cp_supplier_low_001")
            record = CounterpartyRepository(session)._record("tenant-demo-hengxin", sample["id"])
            for section in ("external", "internal", "financial"):
                CounterpartyRepository.set_profile_json(record, f"{section}_json", sample[section])
            record.requested_limit = sample["requested_limit"]
            record.profile_hash = CounterpartyRepository._profile_hash(record)
            config = demo_repository.get_template("general")
            session.add(ModelReleaseRecord(id=str(uuid4()), template_key="general", model_version=config["version"],
                config_json=deepcopy(config), config_hash=content_hash(config), source_change_id=None, is_active=True, published_by="test"))
            session.commit()
        self.manager = {"Authorization": "Bearer dev-manager"}
        self.risk = {"Authorization": "Bearer dev-risk"}
        self.admin = {"Authorization": "Bearer dev-model-admin"}
        self.request = {"counterparty_id": "cp_supplier_low_001", "template_key": "general"}
        self.code = "eri_shareholder_changes_1y"
        self.path = "external.shareholder_change_count_1y"

    def response(self, method, path, headers=None, **kwargs):
        response = self.client.request(method, path, headers=headers or self.risk, **kwargs)
        self.assertIn(response.status_code, (200, 201), response.text)
        return response.json()

    def observation(self, code=None, values=None):
        code = code or self.code
        seed = get_enterprise_risk_indicator(code)
        values = values or {path: 0 for path in seed["scoring"].get("input_fields", [seed["field_path"]])}
        row = self.response("POST", "/api/v1/indicator-observations", self.manager, json={
            "counterparty_id": self.request["counterparty_id"], "indicator_id": code, "values": values,
            "evidence_reference": "合成回归证据，验证固定口径适用性，不代表客户资料", "as_of_date": datetime.now(timezone.utc).date().isoformat()})
        return self.response("POST", f"/api/v1/indicator-observations/{row['id']}/review", json={
            "expected_row_version": row["row_version"], "decision": "verify", "comment": "独立核对合成证据与冻结口径"})

    def publish(self, kind, code, config):
        self.response("POST", "/api/v1/tenant-assets/bindings", self.admin, json={
            "asset_type": kind, "asset_code": code, "allow_tenant_override": True, "reason": "合成回归口径变更"})
        row = self.response("POST", "/api/v1/tenant-assets/overrides", self.admin, json={
            "asset_type": kind, "asset_code": code, "config": config, "reason": "验证历史证据不能污染新口径"})
        row = self.response("POST", f"/api/v1/tenant-assets/overrides/{row['id']}/submit", self.admin, json={
            "expected_row_version": row["row_version"], "reason": "独立提交合成资产复核"})
        return self.response("POST", f"/api/v1/tenant-assets/overrides/{row['id']}/review", json={
            "expected_row_version": row["row_version"], "decision": "approve", "comment": "核对冻结图和本次运行区别"})

    def assets(self):
        with database.SessionLocal() as session:
            return TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository).resolve_rating("tenant-demo-hengxin", "general")

    def trace(self):
        return self.response("POST", "/api/v1/ratings/trace", json=self.request)

    def selection(self):
        case = self.response("POST", "/api/v1/approval-cases", self.manager, json={"counterparty_id": self.request["counterparty_id"]})
        # Earlier document gates are covered by the golden path. Start here to
        # exercise real automated selection and scoring, not a fabricated graph.
        with database.SessionLocal() as session:
            record = session.get(ApprovalCaseRecord, case["case_id"])
            record.current_stage = "model_selection"; record.status = "处理中"
            record.completed_stages = ["registration", "document_upload", "supplement", "approval_submit"]
            session.commit(); version = record.row_version
        return self.response("POST", f"/api/v1/approval-cases/{case['case_id']}/automate", json={
            "expected_row_version": version, "template_key": "general"})

    def test_matching_evidence_is_used_by_trace_impact_saved_rating_and_readiness_without_read_writes(self):
        row = self.observation()
        statements = []
        def capture(_connection, _cursor, statement, _params, _context, _many):
            if statement.lstrip().split()[0].upper() in {"INSERT", "UPDATE", "DELETE"}: statements.append(statement)
        event.listen(database.engine, "before_cursor_execute", capture)
        try:
            trace = self.trace()
            readiness = self.response("GET", f"/api/v1/data-governance/counterparties/{self.request['counterparty_id']}/rating-readiness?template_key=general")
        finally:
            event.remove(database.engine, "before_cursor_execute", capture)
        self.assertEqual(statements, [])
        self.assertEqual(readiness["data_snapshot_hash"], trace["input_readiness"]["data_snapshot_hash"])
        evidence = trace["input_readiness"]["indicator_observation_applicability"]
        self.assertEqual((evidence["applied_count"], evidence["excluded_count"]), (1, 0))
        self.assertEqual(evidence["applied"][0]["id"], row["id"])
        self.assertEqual(evidence["asset_resolution_hash"], trace["asset_resolution"]["resolution_hash"])
        self.assertEqual(trace["simulation_inputs"][self.path], 0)
        impact = self.response("POST", "/api/v1/models/impact", json={**self.request, "field_path": self.path, "new_value": 3})
        self.assertEqual(impact["old_value"], 0)
        saved = self.response("POST", "/api/v1/ratings/run", self.manager, json=self.request)
        run = self.response("GET", f"/api/v1/ratings/runs/{saved['rating_run_id']}")
        self.assertEqual(run["input"]["external"]["shareholder_change_count_1y"], 0)
        self.assertEqual(run["input"]["_indicator_observation_sources"][self.path]["observation_id"], row["id"])
        self.assertEqual(saved["enterprise_risk_screening"], trace["enterprise_risk_screening"])
        self.assertEqual(saved["input_readiness"]["indicator_observation_count"], 1)

    def test_drift_excludes_current_evidence_but_approval_uses_frozen_definition_and_screening(self):
        row = self.observation()
        case = self.selection()
        frozen = case["data"]["model_selection"]["asset_execution_snapshot"]
        definition = next(item["definition"] for item in self.assets()["indicators"] if item["code"] == self.code)
        changed = deepcopy(definition); changed["scoring_json"]["missing_score"] = 1
        self.publish("indicator", self.code, changed)
        trace = self.trace()
        evidence = trace["input_readiness"]["indicator_observation_applicability"]
        self.assertEqual(evidence["applied_count"], 0)
        self.assertEqual(evidence["excluded"][0]["reason_code"], "OBSERVATION_DEFINITION_CHANGED")
        self.assertIsNone(trace["simulation_inputs"][self.path])
        with patch("rating.indicator_evaluator.load_active_indicators", side_effect=AssertionError("frozen graph only")), \
                patch("rating.enterprise_indicator_pool.evaluate_indicator_pool", side_effect=AssertionError("no legacy overwrite")):
            scored = self.response("POST", f"/api/v1/approval-cases/{case['case_id']}/automate", json={"expected_row_version": case["row_version"]})
        run = self.response("GET", f"/api/v1/ratings/runs/{scored['data']['scoring']['rating_run_id']}")
        self.assertEqual(run["input"]["external"]["shareholder_change_count_1y"], 0)
        self.assertEqual(run["result"]["input_readiness"]["indicator_observation_applicability"]["applied"][0]["id"], row["id"])
        self.assertEqual(run["result"]["enterprise_risk_screening"]["snapshot_hash"], frozen["screening_snapshot_hash"])
        with database.SessionLocal() as session:
            record = session.get(EnterpriseIndicatorObservationRecord, row["id"])
            self.assertEqual(record.status, "verified")
            self.assertEqual(record.definition_snapshot_hash, row["definition_snapshot_hash"])

    def test_unversioned_or_corrupt_verified_history_is_excluded_without_zero_or_history_repair(self):
        for case in ("unversioned", "snapshot", "values", "shape"):
            with self.subTest(case=case):
                row = self.observation()
                with database.SessionLocal() as session:
                    record = session.get(EnterpriseIndicatorObservationRecord, row["id"])
                    if case == "unversioned": record.definition_snapshot_json = None; record.definition_snapshot_hash = None
                    elif case == "snapshot": record.definition_snapshot_json = {**record.definition_snapshot_json, "config_hash": "changed"}
                    elif case == "values": record.values_json = {self.path: 200}
                    else: record.definition_snapshot_json = ["invalid-shape"]; record.definition_snapshot_hash = content_hash(["invalid-shape"])
                    session.commit(); version = record.row_version
                trace = self.trace()
                evidence = trace["input_readiness"]["indicator_observation_applicability"]
                self.assertEqual((evidence["applied_count"], evidence["excluded_count"]), (0, 1))
                self.assertIn(evidence["excluded"][0]["reason_code"], {"OBSERVATION_DEFINITION_UNVERSIONED", "OBSERVATION_DEFINITION_INTEGRITY_FAILED", "OBSERVATION_VALUES_INTEGRITY_FAILED"})
                self.assertIsNone(trace["simulation_inputs"][self.path])
                with database.SessionLocal() as session:
                    record = session.get(EnterpriseIndicatorObservationRecord, row["id"])
                    self.assertEqual((record.status, record.row_version), ("verified", version))

    def test_scoring_only_pipeline_does_not_apply_evidence_or_invent_approval_screening(self):
        row = self.observation()
        pipeline = deepcopy(self.assets()["pipeline"]["definition"])
        pipeline["stages_json"] = [item for item in pipeline["stages_json"] if item["stage_type"] == "scoring"]
        self.publish("pipeline", "PIPELINE-GENERAL", pipeline)
        trace = self.trace()
        evidence = trace["input_readiness"]["indicator_observation_applicability"]
        self.assertEqual(evidence["excluded"][0]["id"], row["id"])
        self.assertEqual(evidence["excluded"][0]["reason_code"], "OBSERVATION_INDICATOR_NOT_REFERENCED")
        self.assertIsNone(trace["enterprise_risk_screening"])
        case = self.selection()
        scored = self.response("POST", f"/api/v1/approval-cases/{case['case_id']}/automate", json={"expected_row_version": case["row_version"]})
        run = self.response("GET", f"/api/v1/ratings/runs/{scored['data']['scoring']['rating_run_id']}")
        self.assertIsNone(run["result"].get("enterprise_risk_screening"))
        self.assertEqual(run["result"]["input_readiness"]["indicator_observation_count"], 0)
        self.assertNotIn("shareholder_change_count_1y", run["input"]["external"])

    def test_conflicting_contracts_and_overlapping_evidence_never_use_last_write_wins(self):
        registration = self.observation("eri_registration_years")
        trace = self.trace()
        evidence = trace["input_readiness"]["indicator_observation_applicability"]
        self.assertEqual(evidence["excluded"][0]["id"], registration["id"])
        self.assertEqual(evidence["excluded"][0]["reason_code"], "OBSERVATION_INPUT_CONTRACT_CONFLICT")
        self.assertEqual(evidence["excluded"][0]["conflicting_fields"], ["external.established_years"])
        self.assertNotEqual(trace["simulation_inputs"]["external.established_years"], 0)
        joint = next(item for item in get_indicator_pool()["indicators"] if item["scoring"]["type"] == "composite_boolean")
        config = demo_repository.get_template("general")
        config["indicator_selection"] = get_model_indicator_selection(config) + [{"indicator_id": "eri_legal_representative_changes_1y", "weight": 1, "enabled": True}]
        self.publish("model", "general", config)
        first = self.observation("eri_legal_representative_changes_1y", {"external.legal_representative_change_count_1y": 2})
        second = self.observation(joint["id"])
        assets = self.assets()
        original = deepcopy(demo_repository.get_counterparty(self.request["counterparty_id"]))
        rows = [first, second]; original_rows = deepcopy(rows); original_assets = deepcopy(assets)
        prepared, readiness = apply_effective_observations(original, {"data_snapshot_hash": "base"}, rows, assets=assets)
        reversed_input, reversed_ready = apply_effective_observations(original, {"data_snapshot_hash": "base"}, rows[::-1], assets=assets)
        self.assertEqual(prepared, reversed_input); self.assertEqual(readiness, reversed_ready)
        self.assertEqual(prepared["external"], original["external"])
        self.assertEqual(rows, original_rows); self.assertEqual(assets, original_assets)
        self.assertEqual({item["reason_code"] for item in readiness["indicator_observation_applicability"]["excluded"]}, {"OBSERVATION_INPUT_OVERLAP"})
        self.assertEqual(readiness["indicator_observation_count"], 0)

    def test_evidence_change_after_real_selection_invalidates_data_snapshot_before_scoring(self):
        row = self.observation()
        case = self.selection()
        with database.SessionLocal() as session:
            record = session.get(EnterpriseIndicatorObservationRecord, row["id"])
            record.values_json = {self.path: 100}; session.commit()
        response = self.client.post(f"/api/v1/approval-cases/{case['case_id']}/automate", headers=self.risk, json={"expected_row_version": case["row_version"]})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertIn("治理数据已在选模后发生变化", response.text)
        with database.SessionLocal() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(RatingRunRecord)), 0)

    def test_legacy_pool_requires_explicit_frozen_legacy_contract_and_preserves_false(self):
        assets = self.assets(); assets["pipeline"] = None; assets["indicators"] = []
        seed = next(item for item in get_indicator_pool()["indicators"] if item["name"] == "债券违约")
        assets["model"]["config"]["indicator_selection"] = [{"indicator_id": seed["id"], "enabled": True, "weight": 1}]
        definition = {"field_path": seed["field_path"], "data_type": seed["data_type"], "scoring_json": seed["scoring"]}
        snapshot = {"schema_version": "indicator-observation-definition-v1", "indicator_id": seed["id"], "version": None,
            "source_scope": "legacy_pool", "definition": definition, "config_hash": content_hash(definition),
            "entry_contract": {key: seed.get(key) for key in ("field_path", "data_type", "scoring", "statistics_period", "data_scope", "filter_condition", "data_source")}}
        row = {"id": "legacy-frozen", "indicator_id": seed["id"], "status": "verified", "values": {seed["field_path"]: False},
            "definition_snapshot": snapshot, "definition_snapshot_hash": content_hash(snapshot)}
        row["values_hash"] = content_hash(row["values"])
        original = demo_repository.get_counterparty(self.request["counterparty_id"])
        prepared, readiness = apply_effective_observations(original, {"data_snapshot_hash": "base"}, [row], assets=assets)
        self.assertEqual(readiness["indicator_observation_count"], 1)
        root, leaf = seed["field_path"].split(".")
        self.assertIs(prepared[root][leaf], False)
        row = deepcopy(row); row["definition_snapshot"]["entry_contract"]["statistics_period"] = "改变周期"
        row["definition_snapshot_hash"] = content_hash(row["definition_snapshot"])
        prepared, readiness = apply_effective_observations(original, {"data_snapshot_hash": "base"}, [row], assets=assets)
        self.assertEqual(readiness["indicator_observation_count"], 0)
        self.assertEqual(prepared.get(root), original.get(root))

    def impact(self, baseline, **changes):
        return self.client.post("/api/v1/models/impact", headers=self.risk, json={**self.request,
            "field_path": "external.major_litigation_amount", "new_value": 1000000, "baseline": baseline, **changes})

    def test_impact_baseline_matches_trace_and_remains_read_only_while_legacy_calls_are_explicit(self):
        baseline = self.trace()["simulation_baseline"]
        statements = []
        def capture(_connection, _cursor, statement, _params, _context, _many):
            if statement.lstrip().split()[0].upper() in {"INSERT", "UPDATE", "DELETE"}: statements.append(statement)
        event.listen(database.engine, "before_cursor_execute", capture)
        try:
            response = self.impact(baseline)
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            self.assertEqual(result["baseline_check"], {**baseline, "status": "matched"})
            self.assertEqual(result["asset_resolution"]["resolution_hash"], baseline["asset_resolution_hash"])
            self.assertEqual(self.impact(None).json()["baseline_check"]["status"], "not_requested")
        finally:
            event.remove(database.engine, "before_cursor_execute", capture)
        self.assertEqual(statements, [])
        for value in (True, False, "1", "Infinity"):
            with self.subTest(value=value): self.assertEqual(self.impact(baseline, new_value=value).status_code, 422)
        for invalid in ({**baseline, "input_hash": "not-a-hash"}, {**baseline, "unexpected": True}, {**baseline, "schema_version": "future"}):
            self.assertEqual(self.impact(invalid).status_code, 422)
        denied = self.client.post("/api/v1/models/impact", headers={"Authorization": "Bearer dev-auditor"}, json={**self.request,
            "field_path": self.path, "new_value": 0, "baseline": baseline})
        self.assertEqual(denied.status_code, 403)

    def test_impact_detects_actual_counterparty_change_before_simulation_and_requires_reloading(self):
        baseline = self.trace()["simulation_baseline"]
        counterparty = self.response("GET", f"/api/v1/counterparties/{self.request['counterparty_id']}", self.manager)
        self.response("PATCH", f"/api/v1/counterparties/{self.request['counterparty_id']}", self.manager, json={
            "expected_row_version": counterparty["row_version"], "requested_limit": counterparty["requested_limit"] + 10000,
            "reason": "合成测试验证分析后真实主数据变更"})
        with patch("backend.routers.models.simulate_indicator_change", side_effect=AssertionError("stale baseline must not execute")):
            response = self.impact(baseline)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["detail"]["code"], "MODEL_IMPACT_BASELINE_CHANGED")
        refreshed = self.trace()["simulation_baseline"]
        self.assertNotEqual(refreshed["input_hash"], baseline["input_hash"])
        self.assertEqual(refreshed["asset_resolution_hash"], baseline["asset_resolution_hash"])
        self.assertEqual(self.impact(refreshed).status_code, 200)

    def test_impact_detects_actual_rule_release_and_cannot_ignore_expected_asset_hash(self):
        baseline = self.trace()["simulation_baseline"]
        with database.SessionLocal() as session:
            config = TenantAssetRepository(session).resolve("tenant-demo-hengxin", "rule", "RSP-CRITICAL")["config"]
        config["actions_json"] = [{"type": "score_adjustment", "value": -2}]
        self.publish("rule", "RSP-CRITICAL", config)
        with patch("backend.routers.models.simulate_indicator_change", side_effect=AssertionError("stale assets must not execute")):
            response = self.impact(baseline)
        self.assertEqual(response.status_code, 409, response.text)
        refreshed = self.trace()["simulation_baseline"]
        self.assertNotEqual(refreshed["asset_resolution_hash"], baseline["asset_resolution_hash"])
        self.assertEqual(self.impact({**refreshed, "asset_resolution_hash": "0" * 64}).status_code, 409)
        self.assertEqual(self.impact({**refreshed, "input_hash": "0" * 64}).status_code, 409)
        self.assertEqual(self.impact(refreshed).json()["baseline_check"]["status"], "matched")

    def test_impact_baseline_includes_verified_observation_changes_without_saving_ratings(self):
        baseline = self.trace()["simulation_baseline"]
        self.observation()
        with patch("backend.routers.models.simulate_indicator_change", side_effect=AssertionError("new evidence requires reload")):
            response = self.impact(baseline)
        self.assertEqual(response.status_code, 409, response.text)
        refreshed = self.trace()["simulation_baseline"]
        self.assertNotEqual(refreshed["input_hash"], baseline["input_hash"])
        self.assertEqual(self.impact(refreshed).status_code, 200)
        with database.SessionLocal() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(RatingRunRecord)), 0)

    def test_impact_baseline_unavailable_when_new_governed_data_fails_existing_gate(self):
        self.request = {"counterparty_id": "cp_inalfa_guangzhou_001", "template_key": "corporate_credit_v2"}
        baseline = self.trace()["simulation_baseline"]
        counterparty = self.response("GET", f"/api/v1/counterparties/{self.request['counterparty_id']}", self.manager)
        self.response("POST", "/api/v1/data-governance/imports", self.manager, json={
            "import_key": "STAGE197-INCOMPLETE", "counterparty_id": self.request["counterparty_id"],
            "source_type": "official_registry", "source_name": "合成不完整资料测试", "schema_version": "1.0",
            "as_of_date": datetime.now(timezone.utc).date().isoformat(), "evidence_reference": "test://stage197-incomplete",
            "payload": {"entity": {"unified_social_credit_code": counterparty["credit_code"]}}})
        with patch("backend.routers.models.simulate_indicator_change", side_effect=AssertionError("unavailable baseline must not execute")):
            response = self.impact(baseline)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["detail"]["code"], "MODEL_IMPACT_BASELINE_UNAVAILABLE")

    def test_primary_input_errors_are_structured_across_trace_rating_impact_and_approval(self):
        case = self.selection()
        counterparty = self.response("GET", f"/api/v1/counterparties/{self.request['counterparty_id']}", self.manager)
        self.response("PATCH", f"/api/v1/counterparties/{self.request['counterparty_id']}", self.manager, json={
            "expected_row_version": counterparty["row_version"], "external": {**counterparty["external"], "dishonesty_count": False},
            "reason": "合成测试，错误布尔不得参与主评分数值运算"})
        for endpoint in ("/ratings/trace", "/ratings/run", "/models/impact"):
            with self.subTest(endpoint=endpoint):
                payload = {**self.request, **({"field_path": "external.major_litigation_amount", "new_value": 1000000} if endpoint.endswith("impact") else {})}
                response = self.client.post(f"/api/v1{endpoint}", headers=self.risk, json=payload)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["detail"]["code"], "RATING_INPUT_INVALID")
                self.assertEqual(response.json()["detail"]["input_errors"], [{"field_path": "external.dishonesty_count", "expected_type": "number", "reason": "FIELD_TYPE_INVALID"}])
        response = self.client.post(f"/api/v1/approval-cases/{case['case_id']}/automate", headers=self.risk, json={"expected_row_version": case["row_version"]})
        self.assertEqual(response.status_code, 409, response.text[:1200])
        # Legacy selections lacking a data hash must still reject invalid types.
        # Modern selections above retain their existing drift protection.
        with database.SessionLocal() as session:
            record = session.get(ApprovalCaseRecord, case["case_id"])
            data = deepcopy(record.case_data); data["model_selection"]["input_readiness"].pop("data_snapshot_hash")
            record.case_data = data; session.commit(); version = record.row_version
        response = self.client.post(f"/api/v1/approval-cases/{case['case_id']}/automate", headers=self.risk, json={"expected_row_version": version})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(response.json()["detail"]["input_errors"][0]["field_path"], "external.dishonesty_count")
        with database.SessionLocal() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(RatingRunRecord)), 0)
