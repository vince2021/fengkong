from __future__ import annotations

import unittest
import json
from copy import deepcopy

from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, event

import backend.database as database
from backend.db_models import ApiClientRecord, CounterpartyRecord, DecisionExecutionRecord, TenantMembershipRecord, TenantRecord
from backend.decision_input_policy import DEFAULT_POLICY, decision_input_policy_hash
from backend.main import app
from backend.repository import clear_persistent_data
from scripts.seed_indicators import seed_from_pool_json
from scripts.seed_rule_center import seed_all
from tests.database_support import IsolatedTestDatabase


class DecisionApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.test_database = IsolatedTestDatabase()
        cls.test_database.start()
        with database.SessionLocal() as session:
            seed_from_pool_json(session)
            seed_all(session=session)
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.test_database.stop()

    def setUp(self) -> None:
        with database.SessionLocal() as session:
            clear_persistent_data(session)
            session.execute(delete(CounterpartyRecord).where(CounterpartyRecord.counterparty_id.like("cp_decision_quality_%")))
            tenant = session.get(TenantRecord, "tenant-demo-hengxin")
            tenant.decision_input_policy_json = deepcopy(DEFAULT_POLICY)
            tenant.decision_input_policy_hash = decision_input_policy_hash(DEFAULT_POLICY)
            tenant.decision_input_policy_version = 1
            session.commit()
        self.headers = {"Authorization": "Bearer dev-integration"}
        self.payload = {
            "request_id": "ERP-DECISION-20260903-001",
            "counterparty_id": "cp_supplier_low_001",
            "input": None,
            "assets": {
                "model_key": "general",
                "model_version": "MCR-20260711-001",
                "pipeline_code": "PIPELINE-GENERAL",
                "pipeline_version": 1,
                "rule_set_versions": {
                    "STRONG-RULES-GENERAL": 1,
                    "RISK-SCREENING-DEFAULT": 1,
                },
                "rule_versions": {},
            },
            "metadata": {"source_system": "ERP", "scenario": "supplier_admission"},
        }

    def restore_integration_access(self) -> None:
        with database.SessionLocal() as session:
            tenant = session.get(TenantRecord, "tenant-demo-hengxin")
            tenant.status = "active"
            membership = session.scalars(
                select(TenantMembershipRecord).where(
                    TenantMembershipRecord.tenant_id == tenant.id,
                    TenantMembershipRecord.subject == "integration-demo",
                )
            ).one()
            membership.status = "active"
            membership.roles_json = ["integration_admin"]
            client = session.scalars(
                select(ApiClientRecord).where(
                    ApiClientRecord.tenant_id == tenant.id,
                    ApiClientRecord.client_id == "erp-integration-sandbox",
                )
            ).one()
            client.status = "active"
            session.commit()

    def test_readiness_is_read_only_and_execution_freezes_matching_diagnostics(self) -> None:
        writes = []

        def capture(connection, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)

        event.listen(database.engine, "before_cursor_execute", capture)
        try:
            checked = self.client.post("/api/v1/decisions/input-readiness", headers=self.headers, json=self.payload)
        finally:
            event.remove(database.engine, "before_cursor_execute", capture)
        self.assertEqual(checked.status_code, 200, checked.text)
        self.assertEqual(writes, [])
        report = checked.json()
        self.assertTrue(report["read_only"])
        self.assertTrue(report["ready_for_execution_inputs"])
        self.assertTrue(report["readiness"]["ready_for_scoring"])
        self.assertEqual(report["rule_readiness"]["enforcement"], "diagnostic_only")
        self.assertGreater(report["rule_readiness"]["runtime_pending_count"], 0)
        self.assertEqual(report["screening_readiness"]["enforcement"], "diagnostic_only")
        self.assertGreater(report["screening_readiness"]["total_count"], 0)
        with database.SessionLocal() as session:
            self.assertEqual(session.scalar(select(func.count(DecisionExecutionRecord.id))), 0)
        executed = self.client.post("/api/v1/decisions", headers=self.headers, json=self.payload)
        self.assertEqual(executed.status_code, 200, executed.text)
        frozen = executed.json()["trace"]["input"]
        self.assertEqual(frozen["model_readiness"], report["readiness"])
        self.assertEqual(frozen["model_readiness_hash"], report["readiness"]["readiness_hash"])
        self.assertEqual(frozen["rule_readiness"], report["rule_readiness"])
        self.assertEqual(frozen["rule_readiness_hash"], report["rule_readiness"]["readiness_hash"])
        self.assertEqual(frozen["screening_readiness"], report["screening_readiness"])
        self.assertEqual(frozen["screening_readiness_hash"], report["screening_readiness"]["readiness_hash"])
        rule_stages = [stage for stage in executed.json()["trace"]["pipeline"]["stages"] if stage.get("rule_set_code")]
        self.assertGreater(len(rule_stages), 0)
        for stage in rule_stages:
            self.assertIn("evaluation_evidence", stage["output"])
            runtime_evidence = stage["output"]["evaluation_evidence"]
            self.assertEqual(runtime_evidence["schema_version"], "rule-runtime-evaluation-v1")
            self.assertEqual(len(runtime_evidence["rules"]), runtime_evidence["referenced_count"])
        replay = self.client.post("/api/v1/decisions", headers=self.headers, json=self.payload)
        self.assertEqual(replay.json()["trace"]["input"], frozen)

    def test_readiness_missing_field_and_quality_gate_are_independent(self) -> None:
        sample = deepcopy(self.client.get("/api/v1/decisions/sandbox", headers=self.headers).json()["samples"][0]["input"])
        sample["external"].pop("dishonesty_count")
        sample["internal"]["return_rate"] = "not-a-number"
        request = deepcopy(self.payload)
        request.update(counterparty_id=None, input=sample)
        checked = self.client.post("/api/v1/decisions/input-readiness", headers=self.headers, json=request)
        self.assertEqual(checked.status_code, 200, checked.text)
        report = checked.json()
        self.assertFalse(report["ready_for_execution_inputs"])
        self.assertIn("external.dishonesty_count", report["readiness"]["blocking_fields"])
        self.assertIn("internal.return_rate", report["readiness"]["blocking_fields"])
        executed = self.client.post("/api/v1/decisions", headers=self.headers, json=request)
        self.assertEqual(executed.status_code, 422, executed.text)
        self.assertEqual(executed.json()["error"]["code"], "DECISION_INPUT_NOT_READY")
        self.assertEqual(executed.json()["error"]["details"]["readiness"], report["readiness"])
        self.set_quality_policy("required")
        checked = self.client.post("/api/v1/decisions/input-readiness", headers=self.headers, json=self.payload)
        self.assertEqual(checked.status_code, 200, checked.text)
        self.assertTrue(checked.json()["readiness"]["ready_for_scoring"])
        self.assertFalse(checked.json()["quality_gate"]["ready"])
        self.assertEqual(checked.json()["quality_gate"]["error"]["code"], "DECISION_INPUT_QUALITY_REQUIRED")

    def test_readiness_permissions_and_contract_validation(self) -> None:
        denied = self.client.post("/api/v1/decisions/input-readiness", headers={"Authorization": "Bearer dev-auditor"}, json=self.payload)
        self.assertEqual(denied.status_code, 403, denied.text)
        invalid = self.client.post("/api/v1/decisions/input-readiness", headers=self.headers, json={})
        self.assertEqual(invalid.status_code, 422, invalid.text)
        self.assertEqual(invalid.json()["error"]["code"], "DECISION_REQUEST_INVALID")

    def set_quality_policy(self, default_mode: str, scenario_modes: dict | None = None) -> dict:
        admin = {"Authorization": "Bearer dev-admin"}
        tenant = self.client.get(
            "/api/v1/tenant-admin/tenants/tenant-demo-hengxin", headers=admin
        ).json()
        response = self.client.patch(
            "/api/v1/tenant-admin/tenants/tenant-demo-hengxin/decision-input-policy",
            headers=admin,
            json={
                "default_mode": default_mode, "scenario_modes": scenario_modes or {},
                "expected_row_version": tenant["row_version"], "reason": "确认客户在线决策质量门禁",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_tenant_policy_cannot_be_relaxed_by_caller_and_is_scenario_scoped(self) -> None:
        policy = self.set_quality_policy("observe", {"credit_limit": "required"})
        request = deepcopy(self.payload)
        request["request_id"] = "QUALITY-POLICY-CREDIT"
        request["metadata"]["scenario"] = "credit_limit"
        request["input_evidence"] = {"require_quality_evidence": False}
        blocked = self.client.post("/api/v1/decisions", json=request, headers=self.headers)
        self.assertEqual(blocked.status_code, 422, blocked.text)
        self.assertEqual(blocked.json()["error"]["code"], "DECISION_INPUT_QUALITY_REQUIRED")
        self.assertEqual(blocked.json()["error"]["details"]["platform_mode"], "required")
        self.assertEqual(blocked.json()["error"]["details"]["policy_hash"], policy["decision_input_policy_hash"])
        with database.SessionLocal() as session:
            self.assertEqual(session.scalar(select(func.count(DecisionExecutionRecord.id))), 0)
        request["request_id"] = "QUALITY-POLICY-RATING"
        request["metadata"]["scenario"] = "enterprise_rating"
        allowed = self.client.post("/api/v1/decisions", json=request, headers=self.headers)
        self.assertEqual(allowed.status_code, 200, allowed.text)
        frozen = allowed.json()["trace"]["input"]["quality_evidence"]["enforcement_policy"]
        self.assertEqual(frozen["effective_mode"], "observe")
        self.assertFalse(frozen["caller_can_relax"])
        self.assertEqual(frozen["policy_version"], 2)

    def test_policy_change_keeps_idempotent_evidence_and_requires_verified_new_input(self) -> None:
        initial = self.client.post("/api/v1/decisions", json=self.payload, headers=self.headers)
        self.assertEqual(initial.status_code, 200, initial.text)
        policy = self.set_quality_policy("required")
        repeated = self.client.post("/api/v1/decisions", json=self.payload, headers=self.headers)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertTrue(repeated.json()["idempotent"])
        self.assertEqual(initial.json()["evidence"], repeated.json()["evidence"])
        sample, batch = self.import_counterparty()
        request = deepcopy(self.payload)
        request.update({"request_id": "QUALITY-POLICY-VERIFIED", "counterparty_id": sample["id"]})
        verified = self.client.post("/api/v1/decisions", json=request, headers=self.headers)
        self.assertEqual(verified.status_code, 200, verified.text)
        evidence = verified.json()["trace"]["input"]["quality_evidence"]
        self.assertTrue(evidence["required"])
        self.assertEqual(evidence["counterparty_import"]["id"], batch["id"])
        self.assertEqual(evidence["enforcement_policy"]["config_hash"], policy["decision_input_policy_hash"])
        unknown = deepcopy(self.payload)
        unknown["request_id"] = "QUALITY-POLICY-UNKNOWN"
        unknown["metadata"]["scenario"] = "new_business_scenario"
        blocked = self.client.post("/api/v1/decisions", json=unknown, headers=self.headers)
        self.assertEqual(blocked.status_code, 422, blocked.text)

    def test_tampered_tenant_policy_blocks_execution_and_contract(self) -> None:
        with database.SessionLocal() as session:
            tenant = session.get(TenantRecord, "tenant-demo-hengxin")
            tenant.decision_input_policy_hash = "0" * 64
            session.commit()
        response = self.client.post("/api/v1/decisions", json=self.payload, headers=self.headers)
        self.assertEqual(response.status_code, 503, response.text)
        self.assertEqual(response.json()["error"]["code"], "DECISION_INPUT_POLICY_INVALID")
        contract = self.client.get("/api/v1/decisions/contract", headers=self.headers)
        self.assertEqual(contract.status_code, 503, contract.text)

    def test_quality_relaxation_pending_still_blocks_and_approved_applies_only_to_new_decisions(self) -> None:
        original = self.client.post("/api/v1/decisions", json=self.payload, headers=self.headers)
        self.assertEqual(original.status_code, 200, original.text)
        policy = self.set_quality_policy("required")
        path = "/api/v1/tenant-admin/tenants/tenant-demo-hengxin/decision-input-policy/changes"
        pending = self.client.post(path, headers={"Authorization": "Bearer dev-admin"}, json={
            "default_mode": "observe", "scenario_modes": {}, "expected_row_version": policy["row_version"],
            "reason": "临时联调窗口数据来源待验证",
        })
        self.assertEqual(pending.status_code, 201, pending.text)
        request = deepcopy(self.payload)
        request["request_id"] = "QUALITY-INDEPENDENT-REVIEW"
        request["input_evidence"] = {"require_quality_evidence": False}
        blocked = self.client.post("/api/v1/decisions", json=request, headers=self.headers)
        self.assertEqual(blocked.status_code, 422, blocked.text)
        self.assertEqual(blocked.json()["error"]["code"], "DECISION_INPUT_QUALITY_REQUIRED")
        approved = self.client.post(path + f"/{pending.json()['id']}/review", headers={"Authorization": "Bearer dev-admin-reviewer"}, json={
            "decision": "approve", "expected_row_version": 1, "comment": "独立核对联调窗口与责任人",
        })
        self.assertEqual(approved.status_code, 200, approved.text)
        allowed = self.client.post("/api/v1/decisions", json=request, headers=self.headers)
        self.assertEqual(allowed.status_code, 200, allowed.text)
        evidence = allowed.json()["trace"]["input"]["quality_evidence"]
        self.assertEqual(evidence["enforcement_policy"]["policy_version"], policy["decision_input_policy_version"] + 1)
        self.assertEqual(evidence["enforcement_policy"]["effective_mode"], "observe")
        self.assertEqual(evidence["status"], "not_bound")
        repeated = self.client.post("/api/v1/decisions", json=self.payload, headers=self.headers)
        self.assertTrue(repeated.json()["idempotent"])
        self.assertEqual(repeated.json()["evidence"], original.json()["evidence"])

    def import_counterparty(self, counterparty_id: str = "cp_decision_quality_001", credit_code: str | None = None) -> tuple[dict, dict]:
        raw_sample = deepcopy(self.client.get("/api/v1/decisions/sandbox", headers=self.headers).json()["samples"][0]["input"])
        sample = {
            key: deepcopy(raw_sample[key])
            for key in (
                "name", "counterparty_type", "industry", "cooperation_status",
                "is_key_counterparty", "requested_limit", "current_limit",
                "current_payment_term_days", "current_rating", "current_segment",
                "external", "internal", "financial",
            )
            if key in raw_sample
        }
        sample["id"] = counterparty_id
        sample["credit_code"] = credit_code or ("91440300DECQ" + ("000002" if counterparty_id.endswith("002") else "000001"))
        payload = {
            "import_key": f"DECISION-QUALITY-{counterparty_id.upper()}",
            "file_name": "decision-quality.json",
            "file_format": "json",
            "content": json.dumps([sample], ensure_ascii=False),
            "duplicate_strategy": "reject",
            "field_mapping": {},
            "reason": "验证在线决策输入质量证据",
        }
        manager = {"Authorization": "Bearer dev-manager"}
        precheck = self.client.post(
            "/api/v1/counterparties/imports/precheck", json=payload, headers=manager
        )
        self.assertEqual(precheck.status_code, 201, precheck.text)
        batch = precheck.json()
        committed = self.client.post(
            f"/api/v1/counterparties/imports/{batch['id']}/commit",
            json={
                "expected_row_version": batch["row_version"],
                "preview_hash": batch["preview_hash"],
                "reason": "确认在线决策质量来源",
            },
            headers=manager,
        )
        self.assertEqual(committed.status_code, 200, committed.text)
        return sample, committed.json()

    def test_executes_and_persists_version_pinned_evidence(self) -> None:
        response = self.client.post("/api/v1/decisions", json=self.payload, headers=self.headers)

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["tenant_id"], "tenant-demo-hengxin")
        self.assertEqual(body["client_id"], "erp-integration-sandbox")
        self.assertEqual(body["request_id"], self.payload["request_id"])
        self.assertFalse(body["idempotent"])
        self.assertTrue(body["decision"]["ok"])
        self.assertEqual(body["assets"]["model"]["version"], "MCR-20260711-001")
        self.assertEqual(body["assets"]["pipeline"]["version"], 1)
        self.assertEqual(
            {item["code"] for item in body["assets"]["rule_sets"]},
            {"STRONG-RULES-GENERAL", "RISK-SCREENING-DEFAULT"},
        )
        self.assertGreater(len(body["assets"]["rules"]), 1)
        self.assertEqual(body["trace"]["pipeline"]["pipeline_code"], "PIPELINE-GENERAL")
        self.assertEqual(body["trace"]["input"]["quality_evidence"]["status"], "not_bound")
        self.assertEqual(len(body["evidence"]["evidence_hash"]), 64)
        self.assertEqual(len(set(body["evidence"].values())), 7)

        with database.SessionLocal() as session:
            record = session.scalars(select(DecisionExecutionRecord)).one()
            self.assertEqual(record.tenant_id, "tenant-demo-hengxin")
            self.assertEqual(record.client_id, "erp-integration-sandbox")
            self.assertEqual(record.request_id, self.payload["request_id"])
            self.assertEqual(record.asset_snapshot_json["pipeline"]["definition"]["version"], 1)
            self.assertTrue(record.asset_snapshot_json["rules"][0]["definition"]["conditions_json"])

    def test_replays_identically_without_creating_a_second_execution(self) -> None:
        first = self.client.post("/api/v1/decisions", json=self.payload, headers=self.headers)
        second = self.client.post("/api/v1/decisions", json=self.payload, headers=self.headers)

        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertFalse(first.json()["idempotent"])
        self.assertTrue(second.json()["idempotent"])
        self.assertEqual(first.json()["trace_id"], second.json()["trace_id"])
        self.assertEqual(first.json()["evidence"], second.json()["evidence"])
        with database.SessionLocal() as session:
            self.assertEqual(session.scalar(select(func.count(DecisionExecutionRecord.id))), 1)

    def test_rejects_changed_payload_for_same_request_id(self) -> None:
        self.assertEqual(self.client.post("/api/v1/decisions", json=self.payload, headers=self.headers).status_code, 200)
        changed = deepcopy(self.payload)
        changed["metadata"]["scenario"] = "credit_limit"

        response = self.client.post("/api/v1/decisions", json=changed, headers=self.headers)

        self.assertEqual(response.status_code, 409, response.text)
        error = response.json()["error"]
        self.assertEqual(error["code"], "IDEMPOTENCY_CONFLICT")
        self.assertEqual(len(error["trace_id"]), 36)
        self.assertNotEqual(error["details"]["original_request_hash"], error["details"]["incoming_request_hash"])

    def test_same_request_id_is_isolated_between_tenants(self) -> None:
        primary = self.client.post("/api/v1/decisions", json=self.payload, headers=self.headers)
        self.assertEqual(primary.status_code, 200, primary.text)

        alternate_headers = {"Authorization": "Bearer dev-integration-alt"}
        hidden = self.client.get(
            f"/api/v1/decisions/{self.payload['request_id']}",
            headers=alternate_headers,
        )
        self.assertEqual(hidden.status_code, 404, hidden.text)

        alternate = self.client.post(
            "/api/v1/decisions",
            json=self.payload,
            headers=alternate_headers,
        )
        self.assertEqual(alternate.status_code, 200, alternate.text)
        self.assertEqual(alternate.json()["tenant_id"], "tenant-demo-alt")
        self.assertNotEqual(primary.json()["trace_id"], alternate.json()["trace_id"])

        replay = self.client.get(
            f"/api/v1/decisions/{self.payload['request_id']}",
            headers=alternate_headers,
        )
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["trace_id"], alternate.json()["trace_id"])
        with database.SessionLocal() as session:
            rows = session.scalars(
                select(DecisionExecutionRecord).order_by(DecisionExecutionRecord.tenant_id)
            ).all()
            self.assertEqual(
                [(row.tenant_id, row.request_id) for row in rows],
                [
                    ("tenant-demo-alt", self.payload["request_id"]),
                    ("tenant-demo-hengxin", self.payload["request_id"]),
                ],
            )

    def test_authentication_rejects_suspended_tenant_member_role_and_client(self) -> None:
        self.addCleanup(self.restore_integration_access)
        with database.SessionLocal() as session:
            tenant = session.get(TenantRecord, "tenant-demo-hengxin")
            tenant.status = "suspended"
            session.commit()
        denied = self.client.post("/api/v1/decisions", json=self.payload, headers=self.headers)
        self.assertEqual(denied.status_code, 403, denied.text)

        with database.SessionLocal() as session:
            tenant = session.get(TenantRecord, "tenant-demo-hengxin")
            tenant.status = "active"
            membership = session.scalars(
                select(TenantMembershipRecord).where(
                    TenantMembershipRecord.tenant_id == tenant.id,
                    TenantMembershipRecord.subject == "integration-demo",
                )
            ).one()
            membership.roles_json = []
            session.commit()
        denied = self.client.post("/api/v1/decisions", json=self.payload, headers=self.headers)
        self.assertEqual(denied.status_code, 403, denied.text)

        with database.SessionLocal() as session:
            membership = session.scalars(
                select(TenantMembershipRecord).where(
                    TenantMembershipRecord.tenant_id == "tenant-demo-hengxin",
                    TenantMembershipRecord.subject == "integration-demo",
                )
            ).one()
            membership.roles_json = ["integration_admin"]
            client = session.scalars(
                select(ApiClientRecord).where(
                    ApiClientRecord.tenant_id == "tenant-demo-hengxin",
                    ApiClientRecord.client_id == "erp-integration-sandbox",
                )
            ).one()
            client.status = "disabled"
            session.commit()
        denied = self.client.post("/api/v1/decisions", json=self.payload, headers=self.headers)
        self.assertEqual(denied.status_code, 403, denied.text)

        with database.SessionLocal() as session:
            client = session.scalars(
                select(ApiClientRecord).where(
                    ApiClientRecord.tenant_id == "tenant-demo-hengxin",
                    ApiClientRecord.client_id == "erp-integration-sandbox",
                )
            ).one()
            client.status = "active"
            session.commit()

    def test_accepts_normalized_inline_input(self) -> None:
        sample = self.client.get("/api/v1/decisions/sandbox", headers=self.headers).json()["samples"][0]["input"]
        payload = deepcopy(self.payload)
        payload["request_id"] = "ERP-DECISION-INLINE-001"
        payload["counterparty_id"] = None
        payload["input"] = sample

        response = self.client.post("/api/v1/decisions", json=payload, headers=self.headers)

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["trace"]["input"]["source"], "inline_input")
        self.assertEqual(response.json()["trace"]["input"]["quality_evidence"]["status"], "not_bound")

    def test_binds_verified_import_quality_evidence_for_platform_and_inline_inputs(self) -> None:
        sample, batch = self.import_counterparty()
        platform_payload = deepcopy(self.payload)
        platform_payload["request_id"] = "ERP-DECISION-QUALITY-AUTO-001"
        platform_payload["counterparty_id"] = sample["id"]
        platform_response = self.client.post(
            "/api/v1/decisions", json=platform_payload, headers=self.headers
        )

        self.assertEqual(platform_response.status_code, 200, platform_response.text)
        platform_quality = platform_response.json()["trace"]["input"]["quality_evidence"]
        self.assertEqual(platform_quality["status"], "verified")
        self.assertEqual(platform_quality["source_mode"], "automatic_platform_lookup")
        self.assertEqual(platform_quality["counterparty_import"]["id"], batch["id"])
        self.assertEqual(platform_quality["counterparty_import"]["contract_version"], "counterparty-master-v1")
        self.assertEqual(len(platform_response.json()["evidence"]["input_quality_hash"]), 64)

        inline_payload = deepcopy(self.payload)
        inline_payload.update({
            "request_id": "ERP-DECISION-QUALITY-INLINE-001",
            "counterparty_id": None,
            "input": sample,
            "input_evidence": {
                "counterparty_import_batch_id": batch["id"],
                "require_quality_evidence": True,
            },
        })
        inline_response = self.client.post(
            "/api/v1/decisions", json=inline_payload, headers=self.headers
        )
        self.assertEqual(inline_response.status_code, 200, inline_response.text)
        inline_quality = inline_response.json()["trace"]["input"]["quality_evidence"]
        self.assertEqual(inline_quality["status"], "verified")
        self.assertEqual(inline_quality["source_mode"], "explicit_batch")
        self.assertTrue(inline_quality["required"])

    def test_quality_evidence_gate_blocks_missing_or_mismatched_sources_before_execution(self) -> None:
        sample, batch = self.import_counterparty("cp_decision_quality_002")
        strict = deepcopy(self.payload)
        strict["request_id"] = "ERP-DECISION-QUALITY-MISSING-001"
        strict["input_evidence"] = {
            "counterparty_import_batch_id": None,
            "require_quality_evidence": True,
        }
        missing = self.client.post("/api/v1/decisions", json=strict, headers=self.headers)
        self.assertEqual(missing.status_code, 422, missing.text)
        self.assertEqual(missing.json()["error"]["code"], "DECISION_INPUT_QUALITY_REQUIRED")

        mismatched = deepcopy(self.payload)
        mismatched.update({
            "request_id": "ERP-DECISION-QUALITY-MISMATCH-001",
            "counterparty_id": None,
            "input": {**sample, "id": "cp_not_in_import_batch"},
            "input_evidence": {
                "counterparty_import_batch_id": batch["id"],
                "require_quality_evidence": True,
            },
        })
        mismatch = self.client.post("/api/v1/decisions", json=mismatched, headers=self.headers)
        self.assertEqual(mismatch.status_code, 422, mismatch.text)
        self.assertEqual(mismatch.json()["error"]["code"], "DECISION_INPUT_QUALITY_REQUIRED")

        manager = {"Authorization": "Bearer dev-manager"}
        current = self.client.get(
            f"/api/v1/counterparties/{sample['id']}", headers=manager
        ).json()
        changed = self.client.patch(
            f"/api/v1/counterparties/{sample['id']}",
            headers=manager,
            json={
                "name": "导入后被人工修改的企业",
                "expected_row_version": current["row_version"],
                "reason": "验证陈旧批次证据不能冒用",
            },
        )
        self.assertEqual(changed.status_code, 200, changed.text)
        stale = deepcopy(self.payload)
        stale.update({
            "request_id": "ERP-DECISION-QUALITY-STALE-001",
            "counterparty_id": sample["id"],
            "input_evidence": {
                "counterparty_import_batch_id": None,
                "require_quality_evidence": True,
            },
        })
        stale_response = self.client.post("/api/v1/decisions", json=stale, headers=self.headers)
        self.assertEqual(stale_response.status_code, 422, stale_response.text)
        self.assertEqual(stale_response.json()["error"]["code"], "DECISION_INPUT_QUALITY_REQUIRED")
        with database.SessionLocal() as session:
            self.assertEqual(session.scalar(select(func.count(DecisionExecutionRecord.id))), 0)

    def test_returns_standard_errors_for_invalid_requests_and_assets(self) -> None:
        invalid = deepcopy(self.payload)
        invalid["input"] = {"id": "external-1"}
        response = self.client.post("/api/v1/decisions", json=invalid, headers=self.headers)
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(response.json()["error"]["code"], "DECISION_REQUEST_INVALID")

        missing_asset = deepcopy(self.payload)
        missing_asset["request_id"] = "ERP-DECISION-MISSING-001"
        missing_asset["assets"]["pipeline_version"] = 999
        response = self.client.post("/api/v1/decisions", json=missing_asset, headers=self.headers)
        self.assertEqual(response.status_code, 404, response.text)
        self.assertEqual(response.json()["error"]["code"], "ASSET_VERSION_NOT_FOUND")
        self.assertEqual(response.json()["error"]["details"]["asset_type"], "pipeline")

    def test_contract_query_and_read_permissions(self) -> None:
        contract = self.client.get("/api/v1/decisions/contract", headers=self.headers)
        self.assertEqual(contract.status_code, 200, contract.text)
        self.assertEqual(contract.json()["tenant_id"], "tenant-demo-hengxin")
        self.assertIn("IDEMPOTENCY_CONFLICT", contract.json()["error_codes"])
        self.assertIn("ASSET_VERSION_NOT_ALLOWED", contract.json()["error_codes"])
        self.assertIn("DECISION_INPUT_QUALITY_REQUIRED", contract.json()["error_codes"])
        self.assertTrue(contract.json()["input_quality_policy"]["automatic_platform_lookup"])
        self.assertTrue(any(item["code"] == "PIPELINE-GENERAL" for item in contract.json()["pipelines"]))
        general = next(item for item in contract.json()["models"] if item["key"] == "general")
        self.assertEqual(general["versions"], [next(item for item in general["versions"] if item["version"] == general["active_version"])])
        self.assertEqual(len(general["resolution_hash"]), 64)
        self.assertEqual(general["source_scope"], "implicit_platform_default")

        created = self.client.post("/api/v1/decisions", json=self.payload, headers=self.headers)
        read = self.client.get(f"/api/v1/decisions/{self.payload['request_id']}", headers={"Authorization": "Bearer dev-auditor"})
        self.assertEqual(created.status_code, 200, created.text)
        self.assertEqual(read.status_code, 200, read.text)
        self.assertFalse(read.json()["idempotent"])

        forbidden = self.client.post("/api/v1/decisions", json=self.payload, headers={"Authorization": "Bearer dev-auditor"})
        self.assertEqual(forbidden.status_code, 403, forbidden.text)

        missing = self.client.get("/api/v1/decisions/NOT-FOUND", headers=self.headers)
        self.assertEqual(missing.status_code, 404, missing.text)
        self.assertEqual(missing.json()["error"]["code"], "DECISION_NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
