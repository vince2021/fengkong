from __future__ import annotations

import json
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from tempfile import TemporaryDirectory
from unittest.mock import patch
import hashlib

from fastapi.testclient import TestClient
from sqlalchemy import func, select

import backend.database as database
from backend.db_models import ApprovalCaseRecord, AuditEventRecord, CreditFacilityRecord, CreditUsageRecord, DecisionExecutionRecord, DecisionVarianceRecord, FacilityAlertRecord, RatingRunRecord
from backend.dependencies import demo_repository, get_object_storage
from backend.main import app
from backend.repository import ApprovalCaseRepository, audit_event_hash, clear_persistent_data, content_hash
from backend.storage import LocalObjectStorage
from scripts.seed_indicators import seed_from_pool_json
from scripts.seed_rule_center import seed_all
from tests.database_support import IsolatedTestDatabase


class CorporateCreditGoldenPathScenario:
    """The same API assertions run against SQLite and migrated PostgreSQL."""

    def setUp(self) -> None:
        with database.SessionLocal() as session:
            clear_persistent_data(session)
        self.storage = TemporaryDirectory()
        self.addCleanup(self.storage.cleanup)
        storage_root = getattr(self, "storage_root", self.storage.name)
        app.dependency_overrides[get_object_storage] = lambda: LocalObjectStorage(storage_root)
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.counterparty = next(
            item for item in demo_repository.list_counterparties()
            if item["id"] == "cp_supplier_low_001"
        )
        self.manager = {"Authorization": "Bearer dev-manager"}
        self.risk = {"Authorization": "Bearer dev-risk"}
        self.approver = {"Authorization": "Bearer dev-approver"}
        self.integration = {"Authorization": "Bearer dev-integration"}

    def request(self, method: str, path: str, headers: dict, **kwargs) -> dict:
        response = self.client.request(method, path, headers=headers, **kwargs)
        self.assertIn(response.status_code, (200, 201), response.text)
        return response.json()

    def advance(self, case: dict, headers: dict, payload: dict) -> dict:
        return self.request(
            "POST", f"/api/v1/approval-cases/{case['case_id']}/advance", headers,
            json={"expected_row_version": case["row_version"], "payload": payload},
        )

    def automate(self, case: dict, headers: dict, **extra) -> dict:
        return self.request(
            "POST", f"/api/v1/approval-cases/{case['case_id']}/automate", headers,
            json={"expected_row_version": case["row_version"], **extra},
        )

    def credit_state(self) -> dict:
        with database.SessionLocal() as session:
            return {
                model.__tablename__: deepcopy(session.execute(
                    select(*model.__table__.columns).order_by(*model.__table__.primary_key.columns)
                ).mappings().all())
                for model in (ApprovalCaseRecord, CreditFacilityRecord, CreditUsageRecord,
                              DecisionVarianceRecord, AuditEventRecord, FacilityAlertRecord)
            }

    def assert_invalid_commands_unchanged(self, path: str, headers: dict, commands: list[dict], status: int = 422) -> None:
        baseline = self.credit_state()
        for command in commands:
            with self.subTest(path=path, command=command):
                # Raw bodies also exercise non-finite values accepted by the
                # JSON parser but forbidden by the credit input contract.
                response = self.client.post(path, headers={**headers, "Content-Type": "application/json"}, content=json.dumps(command))
                self.assertEqual(response.status_code, status, response.text)
                self.assertEqual(self.credit_state(), baseline)

    def upload_document(self, case: dict, document_type: str) -> dict:
        return self.request(
            "POST", "/api/v1/documents", self.manager,
            data={"counterparty_id": self.counterparty["id"], "case_id": case["case_id"], "document_type": document_type},
            files={"file": ("evidence.pdf", b"%PDF-1.7\nsynthetic-golden-path", "application/pdf")},
        )
    def upload_and_verify(self, case: dict, document_type: str) -> None:
        self.verify_document(self.upload_document(case, document_type))

    def verify_document(self, document: dict) -> dict:
        checks = [
            {"key": key, "label": label, "status": "pass", "note": "合成验收资料"}
            for key, label in (
                ("integrity", "文件格式与指纹完整"),
                ("entity_match", "企业名称及统一信用代码一致"),
                ("validity", "证照、报告或证明仍在有效期"),
                ("completeness", "关键页、签章和附件完整"),
                ("legibility", "内容清晰可读且不存在明显涂改"),
            )
        ]
        return self.request(
            "POST", f"/api/v1/documents/{document['id']}/review", self.risk,
            json={"decision": "verify", "comment": "合成资料独立核验", "checks": checks, "expected_row_version": document["row_version"]},
        )

    def test_committed_decision_and_application_recover_after_discarded_responses(self) -> None:
        # The API commits normally. Only the simulated caller discards the
        # successful response; no result, transaction or evidence is mocked.
        def discard_successful_response(path: str, headers: dict, payload: dict) -> None:
            response = self.client.post(path, headers=headers, json=payload)
            self.assertIn(response.status_code, (200, 201), response.text)
            raise ConnectionError("synthetic caller discarded the committed response")

        payload = {
            "request_id": "GOLDEN-LOST-RESPONSE", "counterparty_id": self.counterparty["id"], "input": None,
            "assets": {
                "model_key": "general", "model_version": "MCR-20260711-001",
                "pipeline_code": "PIPELINE-GENERAL", "pipeline_version": 1,
                "rule_set_versions": {"STRONG-RULES-GENERAL": 1, "RISK-SCREENING-DEFAULT": 1},
                "rule_versions": {},
            },
            "metadata": {"source_system": "pilot-recovery-test", "scenario": "supplier_admission"},
        }
        with self.assertRaises(ConnectionError):
            discard_successful_response("/api/v1/decisions", self.integration, payload)
        stored = self.request("GET", f"/api/v1/decisions/{payload['request_id']}", self.manager)
        replay = self.request("POST", "/api/v1/decisions", self.integration, json=payload)
        self.assertTrue(replay["idempotent"])
        self.assertEqual(replay["trace_id"], stored["trace_id"])
        self.assertEqual(replay["evidence"], stored["evidence"])
        self.assertEqual(replay["assets"], stored["assets"])
        changed = deepcopy(payload)
        changed["metadata"]["scenario"] = "credit_limit"
        self.assertEqual(self.client.post("/api/v1/decisions", headers=self.integration, json=changed).status_code, 409)

        origin_request = {"counterparty_id": self.counterparty["id"], "decision_request_id": payload["request_id"]}
        with self.assertRaises(ConnectionError):
            discard_successful_response("/api/v1/approval-cases", self.manager, origin_request)
        linked = self.request("GET", f"/api/v1/decisions/{payload['request_id']}", self.manager)
        case_id = linked["approval_case_id"]
        case = self.request("GET", f"/api/v1/approval-cases/{case_id}", self.manager)
        baseline = self.credit_state()
        retry = self.request("POST", "/api/v1/approval-cases", self.manager, json=origin_request)
        self.assertTrue(retry["idempotent"])
        self.assertEqual(retry["case_id"], case_id)
        self.assertEqual(retry["row_version"], case["row_version"])
        self.assertEqual(self.credit_state(), baseline)
        origin = retry["data"]["_workflow"]["decision_origin"]
        self.assertEqual(origin["trace_id"], stored["trace_id"])
        self.assertEqual(origin["evidence_hash"], stored["evidence"]["evidence_hash"])
        self.assertEqual(origin["status"], "reference_only")
        self.assertEqual(retry["current_stage"], "registration")
        self.assertNotEqual(retry["status"], "已完成")
        self.assertEqual(linked["evidence"], stored["evidence"])
        with database.SessionLocal() as session:
            self.assertEqual(session.scalar(select(func.count(DecisionExecutionRecord.id))), 1)
            self.assertEqual(session.scalar(select(func.count(ApprovalCaseRecord.case_id))), 1)
            self.assertEqual(session.scalar(select(func.count(CreditFacilityRecord.id))), 0)
            self.assertEqual(session.scalar(select(func.count(RatingRunRecord.id))), 0)

    def test_pinned_decision_to_approved_facility(self) -> None:
        decision_payload = {
            "request_id": "GOLDEN-PATH-001", "counterparty_id": self.counterparty["id"], "input": None,
            "assets": {
                "model_key": "general", "model_version": "MCR-20260711-001",
                "pipeline_code": "PIPELINE-GENERAL", "pipeline_version": 1,
                "rule_set_versions": {"STRONG-RULES-GENERAL": 1, "RISK-SCREENING-DEFAULT": 1},
                "rule_versions": {},
            },
            "metadata": {"source_system": "pilot-test", "scenario": "supplier_admission"},
        }
        decision = self.request("POST", "/api/v1/decisions", self.integration, json=decision_payload)
        replay = self.request("POST", "/api/v1/decisions", self.integration, json=decision_payload)
        self.assertTrue(decision["decision"]["ok"])
        self.assertTrue(replay["idempotent"])
        self.assertEqual(decision["evidence"], replay["evidence"])
        self.assertEqual(decision["assets"]["pipeline"]["version"], 1)
        self.assertEqual(len(decision["evidence"]["evidence_hash"]), 64)

        # UAT-01 uses an automatic admission sample; the approval workflow below
        # deliberately keeps its original manual review sample.
        auto_payload = {
            **decision_payload,
            "request_id": "GOLDEN-PATH-AUTO",
            "counterparty_id": "cp_manufacturing_supplier_001",
        }
        first = self.request("POST", "/api/v1/decisions", self.integration, json=auto_payload)
        replay = self.request("POST", "/api/v1/decisions", self.integration, json=auto_payload)
        self.assertFalse(first["idempotent"])
        self.assertTrue(replay["idempotent"])
        self.assertEqual(replay["trace_id"], first["trace_id"])
        self.assertEqual(replay["evidence"], first["evidence"])
        rerun = self.request("POST", "/api/v1/decisions", self.integration,
                             json={**auto_payload, "request_id": "GOLDEN-PATH-INDEPENDENT"})
        self.assertFalse(rerun["idempotent"])
        self.assertNotEqual(rerun["trace_id"], first["trace_id"])
        self.assertNotEqual(rerun["evidence"]["evidence_hash"], first["evidence"]["evidence_hash"])
        for field in ("input_hash", "assets_hash", "result_hash"):
            self.assertEqual(rerun["evidence"][field], first["evidence"][field], field)
        self.assertEqual(rerun["assets"], first["assets"])
        self.assertEqual(rerun["decision"], first["decision"])
        self.assertEqual(first["decision"]["final_admission"], "approve")
        for execution in (first, rerun):
            stored = self.request("GET", f"/api/v1/decisions/{execution['request_id']}", self.integration)
            self.assertEqual(stored["trace_id"], execution["trace_id"])
            self.assertEqual(stored["evidence"], execution["evidence"])
        with database.SessionLocal() as session:
            for record in (ApprovalCaseRecord, CreditFacilityRecord):
                self.assertEqual(session.scalar(select(func.count()).select_from(record).where(
                    record.tenant_id == first["tenant_id"],
                    record.counterparty_id == auto_payload["counterparty_id"],
                )), 0, record.__tablename__)

        origin_request = {"counterparty_id": self.counterparty["id"], "decision_request_id": decision["request_id"]}
        self.assertEqual(self.client.post("/api/v1/approval-cases", headers=self.integration, json=origin_request).status_code, 403)
        self.assertEqual(self.client.post(
            "/api/v1/approval-cases", headers=self.manager,
            json={**origin_request, "counterparty_id": "cp_supplier_mid_001"},
        ).status_code, 409)
        self.assertEqual(self.client.post(
            "/api/v1/approval-cases", headers=self.manager,
            json={**origin_request, "decision_request_id": "UNKNOWN"},
        ).status_code, 404)
        case = self.request("POST", "/api/v1/approval-cases", self.manager, json=origin_request)
        self.assertFalse(case["idempotent"])
        origin = case["data"]["_workflow"]["decision_origin"]
        linked_decision = self.request("GET", f"/api/v1/decisions/{decision['request_id']}", self.manager)
        self.assertEqual(linked_decision["approval_case_id"], case["case_id"])
        self.assertTrue(case["decision_execution_id"])
        self.assertEqual(origin["evidence_hash"], decision["evidence"]["evidence_hash"])
        self.assertEqual(origin["trace_id"], decision["trace_id"])
        self.assertEqual(origin["status"], "reference_only")
        verification_url = f"/api/v1/approval-cases/{case['case_id']}/decision-origin-verification"
        self.assertEqual(self.request("GET", verification_url, self.approver), {"status": "verified"})
        self.assertEqual(self.client.get(f"/api/v1/decisions/{decision['request_id']}", headers=self.approver).status_code, 403)
        self.assertEqual(self.client.get(verification_url, headers={"Authorization": "Bearer dev-operations"}).status_code, 403)
        self.assertEqual(self.client.get(verification_url, headers={"Authorization": "Bearer dev-admin"}).status_code, 404)
        with database.SessionLocal() as session:
            tampered = deepcopy(case)
            tampered["data"]["_workflow"]["decision_origin"]["evidence_hash"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "不允许变更来源决策证据"):
                ApprovalCaseRepository(session).save(
                    case["tenant_id"], tampered, expected_row_version=case["row_version"]
                )
            statement = ApprovalCaseRecord.__table__.update().where(
                ApprovalCaseRecord.case_id == case["case_id"]
            )
            session.execute(statement.values(data=tampered["data"]))
            session.commit()
            try:
                self.assertEqual(self.request("GET", verification_url, self.approver), {"status": "mismatch"})
            finally:
                session.execute(statement.values(data=case["data"]))
                session.commit()
        duplicate = self.request("POST", "/api/v1/approval-cases", self.manager, json=origin_request)
        self.assertTrue(duplicate["idempotent"])
        self.assertEqual(duplicate["case_id"], case["case_id"])
        self.assertNotIn("approval_case_id", self.request(
            "GET", f"/api/v1/decisions/{decision['request_id']}", self.integration,
        ))
        self.assertEqual(self.client.get(
            f"/api/v1/decisions/{decision['request_id']}",
            headers={"Authorization": "Bearer dev-integration-alt"},
        ).status_code, 404)
        rejected_payload = deepcopy(decision_payload)
        rejected_payload["request_id"] = "GOLDEN-PATH-REJECTED"
        rejected_payload["counterparty_id"] = "cp_supplier_reject_001"
        rejected = self.request("POST", "/api/v1/decisions", self.integration, json=rejected_payload)
        self.assertEqual(rejected["status"], "completed")
        self.assertEqual(rejected["decision"]["final_admission"], "reject")
        triggered = [
            rule
            for stage in rejected["trace"]["pipeline"]["stages"]
            for rule in stage["output"].get("evaluation_evidence", {}).get("rules", [])
            if rule["triggered"] is True
        ]
        self.assertTrue(triggered, "拒绝样本应保留可复核的逐规则命中记录")
        denied = self.client.post(
            "/api/v1/approval-cases", headers=self.manager,
            json={"counterparty_id": rejected_payload["counterparty_id"],
                  "decision_request_id": rejected_payload["request_id"]},
        )
        self.assertEqual(denied.status_code, 422)
        stored_rejection = self.request(
            "GET", f"/api/v1/decisions/{rejected['request_id']}", self.manager,
        )
        self.assertEqual(stored_rejection["evidence"], rejected["evidence"])
        self.assertEqual(stored_rejection["trace_id"], rejected["trace_id"])
        self.assertFalse(stored_rejection.get("approval_case_id"))
        with database.SessionLocal() as session:
            for record in (ApprovalCaseRecord, CreditFacilityRecord):
                self.assertEqual(session.scalar(select(func.count()).select_from(record).where(
                    record.tenant_id == rejected["tenant_id"],
                    record.counterparty_id == rejected_payload["counterparty_id"],
                )), 0, record.__tablename__)
        registration = {
            "registered_name": self.counterparty["name"],
            "unified_social_credit_code": self.counterparty["credit_code"], "contact_name": "试点联系人",
        }
        self.assert_invalid_commands_unchanged(
            f"/api/v1/approval-cases/{case['case_id']}/advance", self.manager,
            [{"expected_row_version": version, "payload": registration}
             for version in (True, 1.0, "1", None, 0, 1.5)],
        )
        case = self.advance(case, self.manager, registration)
        for document_type in ("营业执照", "近三年审计报告"):
            self.upload_and_verify(case, document_type)
        case = self.automate(case, self.manager)
        self.assertEqual(case["current_stage"], "supplement")
        base = f"/api/v1/approval-cases/{case['case_id']}"
        command = {"expected_row_version": case["row_version"]}
        for bucket in ("missing", "pending"):
            gate = self.request("GET", f"{base}/document-gate", self.manager)["approval_gate"]
            self.assertFalse(gate["ready"])
            self.assertIn("征信授权书", gate[bucket])
            self.assert_invalid_commands_unchanged(f"{base}/automate", self.manager, [command])
            if bucket == "missing":
                supplement = self.upload_document(case, "征信授权书")
        verified = self.verify_document(supplement)
        case = self.automate(case, self.manager)
        snapshot = case["data"]["supplement"]["document_gate_snapshot"]
        self.assertEqual(snapshot["case_row_version"], command["expected_row_version"])
        self.assertEqual(snapshot["snapshot_hash"], content_hash({k: v for k, v in snapshot.items() if k != "snapshot_hash"}))
        evidence = next(row for row in snapshot["verified_documents"] if row["id"] == verified["id"])
        for key in ("row_version", "sha256", "reviewed_by_name", "reviewed_at"):
            self.assertEqual(evidence[key], verified[key])
        with database.SessionLocal() as session:
            event = session.scalar(select(AuditEventRecord).where(
                AuditEventRecord.tenant_id == case["tenant_id"],
                AuditEventRecord.aggregate_id == case["case_id"],
                AuditEventRecord.event_type == "approval_supplement_automated",
            ))
            self.assertEqual(event.payload["document_gate_snapshot_hash"], snapshot["snapshot_hash"])
        self.assertEqual(self.request("GET", base, self.manager)["data"]["supplement"]["document_gate_snapshot"], snapshot)
        application = {
            "business_type": "供应链赊销",
            "requested_limit": getattr(self, "application_limit", self.counterparty["requested_limit"]),
            "requested_term_days": 30,
        }
        self.assert_invalid_commands_unchanged(
            f"/api/v1/approval-cases/{case['case_id']}/advance", self.manager,
            [{"expected_row_version": case["row_version"], "payload": {**application, field: value}}
             for field, values in (
                 ("requested_limit", (True, "100000", -1, 1e20, 0.001, float("nan"), float("inf"))),
                 ("requested_term_days", (True, "30", 30.5, -1, 366, float("nan"), float("inf"))),
             ) for value in values],
        )
        case = self.advance(case, self.manager, application)
        case = self.automate(case, self.risk, template_key="general")
        case = self.automate(case, self.risk)
        rating_run_id = case["data"]["scoring"]["rating_run_id"]
        rating_run = self.request("GET", f"/api/v1/ratings/runs/{rating_run_id}", self.risk)
        self.assertEqual(rating_run["case_id"], case["case_id"])
        self.assertEqual(len(rating_run["result_hash"]), 64)
        case = self.automate(case, self.approver)
        proposal = case["data"]["credit_proposal"]
        self.assertEqual(proposal["rating_run_id"], rating_run_id)
        self.assertEqual(proposal["suggested_limit"], min(
            rating_run["result"]["suggested_limit"], application["requested_limit"],
        ))
        self.assertEqual(case["current_stage"], "final_strategy")
        self.assertEqual(proposal["access_strategy"], "人工复核")
        approved_limit = float(proposal["suggested_limit"])
        self.assertGreater(approved_limit, 0)
        final_payload = {
            "decision": "有条件通过", "access_strategy": proposal["access_strategy"],
            "approved_limit": approved_limit,
            "approved_payment_term_days": proposal["suggested_payment_term_days"],
            "monitoring_frequency": proposal["monitoring_frequency"], "facility_validity_days": 365,
        }

        premature = self.client.post(
            f"/api/v1/approval-cases/{case['case_id']}/advance", headers=self.approver,
            json={"expected_row_version": case["row_version"], "payload": final_payload},
        )
        self.assertEqual(premature.status_code, 422)
        self.assertIn("会签", premature.json()["detail"])
        signers = {"risk_manager": self.risk, "approver": self.approver}
        while case["data"]["_workflow"]["credit_authority"]["status"] == "pending":
            authority = case["data"]["_workflow"]["credit_authority"]
            slot = next(item for item in authority["slots"] if item["status"] == "pending")
            case = self.request(
                "POST", f"/api/v1/approval-cases/{case['case_id']}/signoffs", signers[slot["role"]],
                json={"expected_row_version": case["row_version"], "slot_key": slot["key"],
                      "decision": "approve", "comment": "独立核对模型建议和业务资料"},
            )
        self.assertEqual(case["data"]["_workflow"]["credit_authority"]["status"], "approved")
        if getattr(self, "use_legacy_proposal", False):
            legacy_limit = rating_run["result"]["suggested_limit"]
            self.assertGreater(legacy_limit, approved_limit)
            # Emulate a proposal and its signed authority basis saved before
            # the application limit was applied at proposal time.
            with database.SessionLocal() as session:
                record = session.scalar(select(ApprovalCaseRecord).where(ApprovalCaseRecord.case_id == case["case_id"]))
                legacy_data = deepcopy(record.case_data)
                legacy_data["credit_proposal"]["suggested_limit"] = legacy_limit
                legacy_data["_workflow"]["credit_authority"]["basis"]["suggested_limit"] = legacy_limit
                record.case_data = legacy_data
                session.commit()
                case["row_version"] = record.row_version
            final_path = f"/api/v1/approval-cases/{case['case_id']}/advance"
            baseline = self.credit_state()
            response = self.client.post(final_path, headers=self.approver, json={
                "expected_row_version": case["row_version"],
                "payload": {**final_payload, "approved_limit": legacy_limit},
            })
            self.assertEqual(response.status_code, 422, response.text)
            self.assertIn("最终批准额度不能高于本次申请额度", response.json()["detail"])
            self.assertEqual(self.credit_state(), baseline)
            final_payload.update(adjustment_reason_category="审慎下调", adjustment_reason="按本次申请金额下调历史授信建议额度")
        self.assert_invalid_commands_unchanged(
            f"/api/v1/approval-cases/{case['case_id']}/advance", self.approver,
            [{"expected_row_version": case["row_version"], "payload": {**final_payload, field: value}}
             for field, values in (
                 ("approved_limit", (True, "100000", -1, 1e20, 0.001, float("nan"), float("inf"))),
                 ("approved_payment_term_days", (True, "30", 30.5, -1, 366, float("nan"), float("inf"))),
                 ("facility_validity_days", (True, "365", 365.5, 29, 1826, float("nan"), float("inf"))),
                 ("decision", ("未知结论", True, ["通过"], {"value": "通过"})),
                 ("access_strategy", ("未知准入", True, ["准入"], {"value": "准入"})),
                 ("monitoring_frequency", ("未知频率", True, ["月度"], {"value": "月度"})),
             ) for value in values],
        )
        case = self.advance(case, self.approver, final_payload)
        self.assertEqual(case["status"], "已完成")
        for action, command in (
            ("advance", {"payload": final_payload}),
            ("automate", {}),
            ("actions", {"action": "reject", "reason": "完成后不可更改决定"}),
            ("signoffs", {"slot_key": "completed-slot", "decision": "approve", "comment": "完成后不可重复会签"}),
        ):
            self.assert_invalid_commands_unchanged(
                f"/api/v1/approval-cases/{case['case_id']}/{action}", self.approver,
                [{"expected_row_version": case["row_version"], **command}], status=409,
            )
        self.assertEqual(case["data"]["_workflow"]["decision_origin"], origin)
        facility = case["credit_facility"]
        self.assertEqual(facility["approved_limit"], approved_limit)
        self.assertEqual(facility["payment_term_days"], final_payload["approved_payment_term_days"])
        self.assertEqual(facility["rating"], rating_run["result"]["rating"])
        self.assertEqual(facility["case_id"], case["case_id"])
        self.assertEqual(case["decision_variance_record"]["direction"],
                         "stricter" if getattr(self, "use_legacy_proposal", False) else "aligned")
        self.assertEqual(
            self.request("GET", f"/api/v1/credit-facilities/{facility['id']}", self.risk)["id"],
            facility["id"],
        )
        transaction_path = f"/api/v1/credit-facilities/{facility['id']}/transactions"
        draw_amount = (Decimal(str(approved_limit)) / 2).quantize(Decimal("0.01"))
        draw_payload = {
            "transaction_ref": "GOLDEN-PATH-DRAW-001", "transaction_type": "drawdown",
            "amount": float(draw_amount), "expected_row_version": facility["row_version"],
            "reason": "合成订单占用额度",
        }
        self.assert_invalid_commands_unchanged(
            transaction_path, self.manager,
            [{**draw_payload, field: value}
             for field, values in (
                 ("amount", (True, "100", -1, 1e20, 0.001, float("nan"), float("inf"))),
                 ("expected_row_version", (True, 1.0, "1", None, 0, 1.5)),
             ) for value in values],
        )
        facility_path = f"/api/v1/credit-facilities/{facility['id']}"
        for endpoint, headers, command, invalid_fields in (
            ("controls", self.risk, {"expected_row_version": facility["row_version"], "action": "reduce_limit", "target_limit": approved_limit / 2, "reason": "测试额度管控"}, (
                ("target_limit", (True, "100", -1, 1e20, float("nan"), float("inf"))),
                ("expected_row_version", (True, 1.0, "1")),
            )),
            ("renewals", self.manager, {"expected_row_version": facility["row_version"], "requested_limit": approved_limit, "requested_term_days": 30, "renewal_reason": "测试续授信申请"}, (
                ("requested_limit", (True, "100", -1, 1e20, 0.001, float("nan"), float("inf"))),
                ("requested_term_days", (True, "30", 30.5, 366)),
                ("expected_row_version", (True, 1.0, "1")),
            )),
            ("reviews", self.risk, {"expected_row_version": facility["row_version"], "rating": facility["rating"], "next_review_days": 30, "conclusion": "测试定期复评输入"}, (
                ("next_review_days", (True, "30", 30.5, 366)),
                ("expected_row_version", (True, 1.0, "1")),
            )),
        ):
            self.assert_invalid_commands_unchanged(
                f"{facility_path}/{endpoint}", headers,
                [{**command, field: value} for field, values in invalid_fields for value in values],
            )
        self.assertEqual(self.client.post(transaction_path,
            headers={"Authorization": "Bearer dev-client"}, json=draw_payload).status_code, 403)
        draw = self.request("POST", transaction_path, self.manager, json=draw_payload)
        self.assertFalse(draw["idempotent"])
        self.assertEqual(draw["facility"]["used_limit"], float(draw_amount))
        drawn_summary = self.request("GET", "/api/v1/credit-facilities/summary", self.risk)
        self.assertEqual(drawn_summary["used_limit"], float(draw_amount))
        self.assertEqual(drawn_summary["available_limit"], float(Decimal(str(approved_limit)) - draw_amount))
        repeated = self.request("POST", transaction_path, self.manager, json=draw_payload)
        self.assertTrue(repeated["idempotent"])
        self.assertEqual(repeated["transaction"]["id"], draw["transaction"]["id"])
        self.assertEqual(repeated["facility"]["row_version"], draw["facility"]["row_version"])
        self.assertEqual(self.client.post(transaction_path, headers=self.manager,
            json={**draw_payload, "transaction_ref": "GOLDEN-PATH-STALE"}).status_code, 409)
        self.assertEqual(self.client.post(transaction_path, headers=self.manager, json={
            **draw_payload, "transaction_ref": "GOLDEN-PATH-OVERDRAW", "amount": approved_limit,
            "expected_row_version": draw["facility"]["row_version"],
        }).status_code, 422)
        repayment = self.request("POST", transaction_path, self.manager, json={
            "transaction_ref": "GOLDEN-PATH-REPAY-001", "transaction_type": "repayment",
            "amount": float(draw_amount), "expected_row_version": draw["facility"]["row_version"],
            "reason": "合成回款释放额度",
        })
        self.assertFalse(repayment["idempotent"])
        # A lost receipt must be recoverable even after its version becomes
        # stale; a changed amount under the same reference must never post.
        repaid_state = self.credit_state()
        repayment_retry = self.request("POST", transaction_path, self.manager, json={
            "transaction_ref": "GOLDEN-PATH-REPAY-001", "transaction_type": "repayment",
            "amount": float(draw_amount), "expected_row_version": draw["facility"]["row_version"],
            "reason": "合成回款释放额度",
        })
        self.assertTrue(repayment_retry["idempotent"])
        self.assertEqual(repayment_retry["transaction"]["id"], repayment["transaction"]["id"])
        self.assertEqual(self.credit_state(), repaid_state)
        self.assert_invalid_commands_unchanged(transaction_path, self.manager, [{
            "transaction_ref": "GOLDEN-PATH-REPAY-001", "transaction_type": "repayment",
            "amount": float(draw_amount + Decimal("0.01")),
            "expected_row_version": repayment["facility"]["row_version"], "reason": "禁止同号变更回款金额",
        }])
        repaid_summary = self.request("GET", "/api/v1/credit-facilities/summary", self.risk)
        self.assertEqual(repaid_summary["used_limit"], 0)
        self.assertEqual(repaid_summary["available_limit"], approved_limit)
        refreshed = self.request("GET", f"/api/v1/credit-facilities/{facility['id']}", self.risk)
        self.assertEqual(refreshed["used_limit"], 0)
        self.assertEqual(refreshed["available_limit"], approved_limit)
        self.assertEqual(refreshed["payment_term_days"], final_payload["approved_payment_term_days"])
        self.assertEqual(len(refreshed["transactions"]), 2)
        with database.SessionLocal() as session:
            self.assertCountEqual(session.scalars(select(DecisionExecutionRecord.request_id)).all(), [
                decision["request_id"], rejected["request_id"], first["request_id"], rerun["request_id"],
            ])
            self.assertEqual(session.scalar(select(func.count(ApprovalCaseRecord.case_id))), 1)
            self.assertEqual(session.scalar(select(func.count(RatingRunRecord.id))), 1)
            self.assertEqual(session.scalar(select(func.count(CreditFacilityRecord.id))), 1)
            self.assertEqual(session.scalar(select(func.count(CreditUsageRecord.id))), 2)
            persisted_case = session.get(ApprovalCaseRecord, case["case_id"])
            persisted_decision = session.get(DecisionExecutionRecord, case["decision_execution_id"])
            persisted_rating = session.get(RatingRunRecord, rating_run_id)
            persisted_facility = session.get(CreditFacilityRecord, facility["id"])
            self.assertEqual(persisted_case.case_data["_workflow"]["decision_origin"], origin)
            self.assertEqual(persisted_decision.evidence_hash, origin["evidence_hash"])
            self.assertEqual(persisted_rating.case_id, persisted_case.case_id)
            self.assertEqual(persisted_rating.result_hash, rating_run["result_hash"])
            self.assertEqual(persisted_facility.case_id, persisted_case.case_id)
            self.assertEqual(persisted_facility.approved_limit, Decimal(str(approved_limit)))
            self.assertEqual(persisted_facility.used_limit, Decimal("0.00"))
            self.assertEqual(persisted_facility.payment_term_days, final_payload["approved_payment_term_days"])
            self.assertEqual({persisted_case.tenant_id, persisted_decision.tenant_id,
                persisted_rating.tenant_id, persisted_facility.tenant_id}, {case["tenant_id"]})
        self.completed_workflow = {
            "case_id": case["case_id"], "facility_id": facility["id"], "rating_run_id": rating_run_id,
            "decision_request_id": decision["request_id"], "evidence_hash": origin["evidence_hash"],
            "approved_limit": approved_limit, "payment_term_days": final_payload["approved_payment_term_days"],
        }

    def test_legacy_proposal_cannot_deliver_above_application_limit(self) -> None:
        self.application_limit = 123456.78
        self.use_legacy_proposal = True
        self.test_pinned_decision_to_approved_facility()
        self.assertEqual(self.completed_workflow["approved_limit"], self.application_limit)

    def prepare_open_balance_renewal(self, opening_ratio: Decimal = Decimal("0.40")) -> dict:
        """Reach signed renewal approval through the real API and evidence flow."""
        self.test_pinned_decision_to_approved_facility()
        context = self.completed_workflow
        path = f"/api/v1/credit-facilities/{context['facility_id']}"
        source = self.request("GET", path, self.manager)
        opening = (Decimal(str(source["approved_limit"])) * opening_ratio).quantize(Decimal("0.01"))
        draw_command = {"transaction_ref": "RENEWAL-SOURCE-DRAW", "transaction_type": "drawdown",
                        "amount": float(opening), "expected_row_version": source["row_version"],
                        "reason": "合成续授信承接前占用"}
        draw = self.request("POST", path + "/transactions", self.manager, json=draw_command)
        source = draw["facility"]
        case = self.request("POST", path + "/renewals", self.manager, json={
            "expected_row_version": source["row_version"], "requested_limit": source["approved_limit"],
            "requested_term_days": source["payment_term_days"], "renewal_reason": "合成业务续授信和实时余额承接验证",
        })
        baseline = deepcopy(case["data"]["_workflow"]["renewal_request"])
        for document_type in ("营业执照", "近三年审计报告"):
            self.upload_and_verify(case, document_type)
        case = self.automate(case, self.manager)
        self.assertEqual(case["current_stage"], "supplement")
        self.upload_and_verify(case, "征信授权书")
        case = self.automate(case, self.manager)
        case = self.advance(case, self.manager, {
            "business_type": "供应链赊销", "requested_limit": source["approved_limit"],
            "requested_term_days": source["payment_term_days"],
        })
        case = self.automate(case, self.risk, template_key="general")
        case = self.request("POST", f"/api/v1/approval-cases/{case['case_id']}/renewal-risk-review", self.risk, json={
            "expected_row_version": case["row_version"], "conclusion": "cleared",
            "review_note": "合成资料及当前风险状态已独立核对", "control_measures": [],
        })
        case = self.automate(case, self.risk)
        case = self.automate(case, self.approver)
        self.assertEqual(case["current_stage"], "final_strategy")
        signers = {"risk_manager": self.risk, "approver": self.approver}
        while case["data"]["_workflow"]["credit_authority"]["status"] == "pending":
            slot = next(item for item in case["data"]["_workflow"]["credit_authority"]["slots"] if item["status"] == "pending")
            case = self.request("POST", f"/api/v1/approval-cases/{case['case_id']}/signoffs", signers[slot["role"]], json={
                "expected_row_version": case["row_version"], "slot_key": slot["key"],
                "decision": "approve", "comment": "独立核对续授信资料及实时余额承接要求",
            })
        proposal = case["data"]["credit_proposal"]
        command = {"expected_row_version": case["row_version"], "payload": {
            "decision": "有条件通过", "access_strategy": proposal["access_strategy"],
            "approved_limit": proposal["suggested_limit"], "approved_payment_term_days": proposal["suggested_payment_term_days"],
            "monitoring_frequency": proposal["monitoring_frequency"], "facility_validity_days": 365,
        }}
        return {"source": source, "case": case, "baseline": baseline, "final_command": command,
                "draw": draw, "draw_command": draw_command}

    def test_renewal_transfers_current_balance_and_keeps_original_transaction_receipt(self) -> None:
        context = self.prepare_open_balance_renewal()
        source = context["source"]
        path = f"/api/v1/credit-facilities/{source['id']}"
        balance = Decimal(str(source["used_limit"]))
        for kind, value in (("drawdown", Decimal("100.01")), ("repayment", Decimal("25.02"))):
            result = self.request("POST", path + "/transactions", self.manager, json={
                "transaction_ref": f"RENEWAL-IN-PROGRESS-{kind}", "transaction_type": kind,
                "amount": float(value), "expected_row_version": source["row_version"], "reason": "续授信在途期间正常业务交易",
            })
            source = result["facility"]
            balance += value if kind == "drawdown" else -value
        before = self.request("GET", "/api/v1/credit-facilities/summary", self.risk)
        approved = self.request("POST", f"/api/v1/approval-cases/{context['case']['case_id']}/advance", self.approver, json=context["final_command"])
        successor = approved["credit_facility"]
        self.assertEqual(approved["status"], "已完成")
        self.assertEqual(approved["data"]["_workflow"]["renewal_request"], context["baseline"])
        self.assertNotEqual(Decimal(str(context["baseline"]["current_used_limit"])), balance)
        self.assertEqual(Decimal(str(successor["opening_balance"])), balance)
        self.assertEqual(Decimal(str(successor["used_limit"])), balance)
        self.assertEqual(successor["supersedes_facility_id"], source["id"])
        closed = self.request("GET", path, self.risk)
        self.assertEqual(closed["status"], "closed")
        self.assertEqual(closed["used_limit"], 0)
        self.assertEqual(closed["row_version"], source["row_version"] + 1)
        after = self.request("GET", "/api/v1/credit-facilities/summary", self.risk)
        self.assertEqual(after["used_limit"], before["used_limit"])
        self.assertEqual(Decimal(str(after["used_limit"])), balance)
        self.assertEqual(after["active_facilities"], 1)
        self.assertEqual(after["closed_used_limit"], 0)
        self.assertEqual(after["approved_limit"], successor["approved_limit"])
        self.assertEqual(Decimal(str(after["available_limit"])), Decimal(str(successor["approved_limit"])) - balance)
        self.assertFalse(any(row["facility_id"] == successor["id"] and row["alert_type"] == "high_utilization"
                             for row in self.request("GET", "/api/v1/credit-facilities/alerts", self.risk)))
        baseline = self.credit_state()
        receipt = self.request("POST", path + "/transactions", self.manager, json=context["draw_command"])
        self.assertTrue(receipt["idempotent"])
        self.assertEqual(receipt["transaction"], context["draw"]["transaction"])
        self.assertEqual(receipt["facility"]["status"], "closed")
        self.assertEqual(self.credit_state(), baseline)
        self.assert_invalid_commands_unchanged(path + "/transactions", self.manager, [{
            "transaction_ref": f"RENEWAL-CLOSED-{kind}", "transaction_type": kind, "amount": 1,
            "expected_row_version": closed["row_version"], "reason": "承接完成后不能向旧台账新增交易",
        } for kind in ("drawdown", "repayment")])
        self.assert_invalid_commands_unchanged(f"/api/v1/approval-cases/{context['case']['case_id']}/advance", self.approver,
                                               [context["final_command"]], status=409)
        for facility in (closed, successor):
            audit = self.request("GET", f"/api/v1/audit-events?aggregate_id={facility['id']}", self.risk)
            for previous, row in zip([None, *audit[:-1]], audit):
                self.assertEqual(row["previous_hash"], previous["event_hash"] if previous else "")
                self.assertEqual(row["event_hash"], audit_event_hash(event_id=row["id"], tenant_id=row["tenant_id"],
                    scope_type=row["scope_type"], aggregate_type=row["aggregate_type"], aggregate_id=row["aggregate_id"],
                    event_type=row["event_type"], actor=row["actor"], payload=row["payload"], previous_hash=row["previous_hash"]))

    def test_renewal_immediately_opens_utilization_alert_and_keeps_risk_tasks(self) -> None:
        context = self.prepare_open_balance_renewal(Decimal("0.90"))
        source = context["source"]
        source_path = f"/api/v1/credit-facilities/{source['id']}"
        source_alert = next(row for row in self.request("GET", "/api/v1/credit-facilities/alerts", self.risk)
                            if row["facility_id"] == source["id"] and row["alert_type"] == "high_utilization")
        external = self.request("POST", source_path + "/risk-events", self.manager, json={
            "external_event_id": "RENEWAL-RETAIN-LITIGATION", "event_type": "litigation", "source": "合成司法监控",
            "severity": "critical", "occurred_at": datetime.now(timezone.utc).isoformat(),
            "title": "续授信前尚待处理的司法风险", "description": "余额承接不得自动清除此风险事实", "payload": {},
        })
        measures = ["按周核对回款计划", "独立核查司法风险处置进展"]
        case = self.request("POST", f"/api/v1/approval-cases/{context['case']['case_id']}/renewal-risk-review", self.risk, json={
            "expected_row_version": context["case"]["row_version"], "conclusion": "controls_required",
            "review_note": "已独立核对高使用率及司法风险，须持续执行控制措施", "control_measures": measures,
        })
        signers = {"risk_manager": self.risk, "approver": self.approver}
        while case["data"]["_workflow"]["credit_authority"]["status"] == "pending":
            slot = next(item for item in case["data"]["_workflow"]["credit_authority"]["slots"] if item["status"] == "pending")
            case = self.request("POST", f"/api/v1/approval-cases/{case['case_id']}/signoffs", signers[slot["role"]], json={
                "expected_row_version": case["row_version"], "slot_key": slot["key"],
                "decision": "approve", "comment": "重新核对最新司法风险及需持续执行的控制措施",
            })
        approved = self.request("POST", f"/api/v1/approval-cases/{case['case_id']}/advance", self.approver,
                                json={**context["final_command"], "expected_row_version": case["row_version"]})
        successor = approved["credit_facility"]
        self.assertEqual(Decimal(str(successor["used_limit"])) / Decimal(str(successor["approved_limit"])), Decimal("0.90"))
        alerts = self.request("GET", "/api/v1/credit-facilities/alerts", self.risk)
        new_alerts = [row for row in alerts if row["facility_id"] == successor["id"] and row["alert_type"] == "high_utilization"]
        with self.subTest(boundary="immediate-successor-alert-before-any-scan"):
            self.assertEqual(len(new_alerts), 1)
            self.assertEqual(new_alerts[0]["status"], "open")
            self.assertEqual(new_alerts[0]["severity"], "critical")
        with self.subTest(boundary="only-source-utilization-resolved"):
            old_alert = next(row for row in alerts if row["id"] == source_alert["id"])
            self.assertEqual(old_alert["status"], "resolved")
            self.assertIn(successor["id"], old_alert["disposition_note"])
            self.assertEqual(next(row for row in alerts if row["id"] == external["alert"]["id"]), external["alert"] | {
                "counterparty_id": self.counterparty["id"], "counterparty_name": self.counterparty["name"],
            })
        events = self.request("GET", "/api/v1/credit-facilities/risk-events", self.risk)
        self.assertEqual(next(row for row in events if row["id"] == external["risk_event"]["id"])["status"], "active")
        detail = self.request("GET", f"/api/v1/credit-facilities/{successor['id']}", self.risk)
        self.assertEqual([row["measure"] for row in detail["control_conditions"]], measures)
        self.assertEqual(detail["pending_control_count"], 2)
        tasks = self.request("GET", "/api/v1/operations/my-tasks", self.risk)["tasks"]
        control_ids = {row["id"] for row in detail["control_conditions"]}
        task_ids = {row["condition_id"] for row in tasks if row["task_type"] == "facility_control" and row["facility_id"] == successor["id"]}
        self.assertEqual(task_ids, control_ids)
        summary = self.request("GET", "/api/v1/credit-facilities/summary", self.risk)
        self.assertEqual(summary["high_utilization_facilities"], 1)
        self.assertEqual(summary["critical_alerts"], 2)
        self.assertEqual(summary["pending_control_conditions"], 2)
        for _ in range(2):
            self.request("POST", "/api/v1/credit-facilities/scan", self.risk)
        after_scan = self.request("GET", "/api/v1/credit-facilities/alerts", self.risk)
        self.assertEqual(len([row for row in after_scan if row["facility_id"] == successor["id"] and row["alert_type"] == "high_utilization"]), 1)
        self.assertEqual(next(row for row in after_scan if row["id"] == source_alert["id"])["status"], "resolved")
        repayment = (Decimal(str(successor["used_limit"])) * Decimal("0.20")).quantize(Decimal("0.01"))
        self.request("POST", f"/api/v1/credit-facilities/{successor['id']}/transactions", self.manager, json={
            "transaction_ref": "RENEWAL-UTILIZATION-REPAY", "transaction_type": "repayment", "amount": float(repayment),
            "expected_row_version": successor["row_version"], "reason": "合成回款解除新授信高使用率",
        })
        final_alerts = self.request("GET", "/api/v1/credit-facilities/alerts", self.risk)
        self.assertTrue(all(row["status"] == "resolved" for row in final_alerts if row["alert_type"] == "high_utilization"))
        self.assertEqual(next(row for row in final_alerts if row["id"] == external["alert"]["id"])["status"], "open")
        self.assertEqual(self.request("GET", f"/api/v1/credit-facilities/{successor['id']}", self.risk)["pending_control_count"], 2)
        final_tasks = self.request("GET", "/api/v1/operations/my-tasks", self.risk)["tasks"]
        self.assertEqual({row["condition_id"] for row in final_tasks if row["task_type"] == "facility_control" and row["facility_id"] == successor["id"]}, control_ids)
        audit = self.request("GET", f"/api/v1/audit-events?aggregate_id={source['id']}", self.risk)
        transferred = next(row for row in audit if row["event_type"] == "credit_facility_superseded")
        with self.subTest(boundary="transfer-audit-carries-alert-provenance"):
            self.assertEqual(transferred["payload"]["resolved_utilization_alert_ids"], [source_alert["id"]])
        successor_audit = self.request("GET", f"/api/v1/audit-events?aggregate_id={successor['id']}", self.risk)
        self.assertTrue(next(row for row in successor_audit if row["event_type"] == "credit_facility_activated")["payload"]["utilization_alert_opened"])

    def test_limit_reductions_immediately_update_utilization_alerts(self) -> None:
        self.test_pinned_decision_to_approved_facility()
        path = f"/api/v1/credit-facilities/{self.completed_workflow['facility_id']}"
        facility = self.request("GET", path, self.risk)
        original_limit = Decimal(str(facility["approved_limit"]))
        facility = self.request("POST", path + "/transactions", self.manager, json={
            "transaction_ref": "REDUCE-UTILIZATION-DRAW", "transaction_type": "drawdown",
            "amount": float(original_limit * Decimal("0.45")), "expected_row_version": facility["row_version"], "reason": "合成额度压降前用信",
        })["facility"]
        facility = self.request("POST", path + "/controls", self.risk, json={
            "expected_row_version": facility["row_version"], "action": "reduce_limit",
            "target_limit": float(original_limit * Decimal("0.50")), "reason": "合成额度压降触发90%使用率",
        })
        alerts = self.request("GET", "/api/v1/credit-facilities/alerts", self.risk)
        high = [row for row in alerts if row["facility_id"] == facility["id"] and row["alert_type"] == "high_utilization"]
        with self.subTest(boundary="direct-reduction-alert-before-scan"):
            self.assertEqual(len(high), 1)
            self.assertEqual(high[0]["status"], "open")
            self.assertEqual(high[0]["severity"], "critical")
        # Continue through the existing scan even on the pre-fix implementation
        # to independently exercise the disposition entry point below.
        self.request("POST", "/api/v1/credit-facilities/scan", self.risk)
        high = next(row for row in self.request("GET", "/api/v1/credit-facilities/alerts", self.risk)
                    if row["facility_id"] == facility["id"] and row["alert_type"] == "high_utilization")
        self.request("POST", f"/api/v1/credit-facilities/alerts/{high['id']}/dispose", self.risk, json={
            "expected_alert_version": high["row_version"], "expected_facility_version": facility["row_version"],
            "action": "monitor", "conclusion": "人工登记监控安排，数值触发条件仍须继续检查",
        })
        self.request("POST", "/api/v1/credit-facilities/scan", self.risk)
        reopened = next(row for row in self.request("GET", "/api/v1/credit-facilities/alerts", self.risk) if row["id"] == high["id"])
        self.assertEqual(reopened["status"], "open")
        self.assertIsNone(reopened["resolved_at"])
        previous_version = facility["row_version"]
        facility = self.request("GET", path, self.risk)
        self.assertEqual(facility["row_version"], previous_version + 1)
        repayment = Decimal(str(facility["used_limit"])) - Decimal(str(facility["approved_limit"])) * Decimal("0.80")
        self.assert_invalid_commands_unchanged(path + "/transactions", self.manager, [{
            "transaction_ref": "REDUCE-UTILIZATION-REPAY", "transaction_type": "repayment", "amount": float(repayment),
            "expected_row_version": previous_version, "reason": "扫描已重开预警，旧版本回款必须先刷新核对",
        }], status=409)
        facility = self.request("POST", path + "/transactions", self.manager, json={
            "transaction_ref": "REDUCE-UTILIZATION-REPAY", "transaction_type": "repayment", "amount": float(repayment),
            "expected_row_version": facility["row_version"], "reason": "合成回款将使用率降至80%",
        })["facility"]
        external = self.request("POST", path + "/risk-events", self.manager, json={
            "external_event_id": "REDUCE-RISK-DISPOSITION", "event_type": "litigation", "source": "合成司法监控",
            "severity": "warning", "occurred_at": datetime.now(timezone.utc).isoformat(),
            "title": "合成风险处置压降", "description": "验证处置压降同样即时同步使用率", "payload": {},
        })
        disposed = self.request("POST", f"/api/v1/credit-facilities/alerts/{external['alert']['id']}/dispose", self.risk, json={
            "expected_alert_version": external["alert"]["row_version"], "expected_facility_version": facility["row_version"],
            "action": "reduce_limit", "target_limit": facility["used_limit"], "conclusion": "已核查风险并将批准额度压降到存量余额",
        })
        facility = disposed["facility"]
        self.assertEqual(disposed["alert"]["status"], "resolved")
        alerts = self.request("GET", "/api/v1/credit-facilities/alerts", self.risk)
        with self.subTest(boundary="disposition-reduction-alert-before-scan"):
            self.assertEqual(next(row for row in alerts if row["id"] == high["id"])["status"], "open")
        facility = self.request("POST", path + "/controls", self.risk, json={
            "expected_row_version": facility["row_version"], "action": "freeze", "reason": "合成冻结台账压降场景",
        })
        facility = self.request("POST", path + "/transactions", self.manager, json={
            "transaction_ref": "FROZEN-REDUCE-REPAY", "transaction_type": "repayment", "amount": facility["used_limit"] / 2,
            "expected_row_version": facility["row_version"], "reason": "冻结台账先归还部分存量余额",
        })["facility"]
        facility = self.request("POST", path + "/controls", self.risk, json={
            "expected_row_version": facility["row_version"], "action": "reduce_limit", "target_limit": facility["used_limit"],
            "reason": "冻结台账压降到存量余额",
        })
        self.assertEqual(facility["status"], "frozen")
        alerts = self.request("GET", "/api/v1/credit-facilities/alerts", self.risk)
        with self.subTest(boundary="frozen-reduction-alert-before-scan"):
            self.assertEqual(next(row for row in alerts if row["id"] == high["id"])["status"], "open")
        self.assertEqual(len([row for row in alerts if row["facility_id"] == facility["id"] and row["alert_type"] == "high_utilization"]), 1)
        baseline = self.credit_state()
        self.assert_invalid_commands_unchanged(path + "/controls", self.risk, [{
            "expected_row_version": facility["row_version"], "action": "reduce_limit", "target_limit": facility["used_limit"] - 1,
            "reason": "不能压降到存量余额以下",
        }])
        self.assertEqual(self.credit_state(), baseline)
        audit = self.request("GET", f"/api/v1/audit-events?aggregate_id={facility['id']}", self.risk)
        self.assertTrue(any(row["event_type"] == "facility_alert_disposed" and row["payload"]["alert_id"] == high["id"] for row in audit))
        for previous, row in zip([None, *audit[:-1]], audit):
            self.assertEqual(row["previous_hash"], previous["event_hash"] if previous else "")
            self.assertEqual(row["event_hash"], audit_event_hash(event_id=row["id"], tenant_id=row["tenant_id"],
                scope_type=row["scope_type"], aggregate_type=row["aggregate_type"], aggregate_id=row["aggregate_id"],
                event_type=row["event_type"], actor=row["actor"], payload=row["payload"], previous_hash=row["previous_hash"]))

    def test_nonactive_facility_accepts_repayment_without_reopening(self) -> None:
        self.test_pinned_decision_to_approved_facility()
        context = self.completed_workflow
        path = f"/api/v1/credit-facilities/{context['facility_id']}"
        facility = self.request("GET", path, self.manager)
        draw_amount = (Decimal(str(context["approved_limit"])) * Decimal("0.95")).quantize(Decimal("0.01"))
        facility = self.request("POST", path + "/transactions", self.manager, json={
            "transaction_ref": "STATE-DRAW", "transaction_type": "drawdown", "amount": float(draw_amount),
            "expected_row_version": facility["row_version"], "reason": "合成授信回款生命周期占用",
        })["facility"]
        facility = self.request("POST", path + "/controls", self.risk, json={
            "expected_row_version": facility["row_version"], "action": "freeze", "reason": "合成风险冻结",
        })
        quarter = (draw_amount / 4).quantize(Decimal("0.01"))
        for stage in ("frozen", "elapsed-before-scan", "expired"):
            with self.subTest(stage=stage):
                if stage == "elapsed-before-scan":
                    facility = self.request("POST", path + "/controls", self.risk, json={
                        "expected_row_version": facility["row_version"], "action": "unfreeze", "reason": "合成冻结风险排除",
                    })
                    # Move the clock boundary, keeping the real workflow,
                    # transaction commands and persistence implementation.
                    with database.SessionLocal() as session:
                        record = session.get(CreditFacilityRecord, facility["id"])
                        record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
                        session.commit()
                    facility = self.request("GET", path, self.manager)
                elif stage == "expired":
                    self.request("POST", "/api/v1/credit-facilities/scan", self.risk)
                    facility = self.request("GET", path, self.manager)
                expected_status = "active" if stage == "elapsed-before-scan" else stage
                self.assertEqual(facility["status"], expected_status)
                balance = Decimal(str(facility["used_limit"]))
                summary = self.request("GET", "/api/v1/credit-facilities/summary", self.risk)
                self.assertEqual(Decimal(str(summary["used_limit"])), balance)
                self.assertEqual(summary["active_facilities"], 0)
                self.assertEqual(summary["approved_limit"], 0)
                self.assertEqual(summary["available_limit"], 0)
                repay_amount = balance if stage == "expired" else quarter
                payload = {"transaction_ref": f"STATE-REPAY-{stage}", "transaction_type": "repayment",
                           "amount": float(repay_amount), "expected_row_version": facility["row_version"], "reason": "合成存量余额回款"}
                baseline = self.credit_state()
                unauthorized = self.client.post(path + "/transactions", headers={"Authorization": "Bearer dev-client"}, json=payload)
                self.assertEqual(unauthorized.status_code, 403)
                stale = self.client.post(path + "/transactions", headers=self.manager, json={**payload, "expected_row_version": facility["row_version"] - 1})
                self.assertEqual(stale.status_code, 409)
                self.assertEqual(self.credit_state(), baseline)
                self.assert_invalid_commands_unchanged(path + "/transactions", self.manager, [
                    {**payload, "transaction_ref": f"STATE-DENIED-DRAW-{stage}", "transaction_type": "drawdown", "amount": 1},
                    {**payload, "transaction_ref": f"STATE-OVERPAY-{stage}", "amount": float(balance + 1)},
                ])
                self.assert_invalid_commands_unchanged(path + "/controls", self.risk, [{
                    "expected_row_version": facility["row_version"], "action": "close", "reason": "不能关闭有余额授信",
                }])
                audit_before = self.request("GET", f"/api/v1/audit-events?aggregate_id={facility['id']}", self.risk)
                repayment = self.request("POST", path + "/transactions", self.manager, json=payload)
                current = repayment["facility"]
                self.assertFalse(repayment["idempotent"])
                self.assertEqual(current["status"], expected_status)
                self.assertEqual(Decimal(str(current["used_limit"])), balance - repay_amount)
                self.assertEqual(current["row_version"], facility["row_version"] + 1)
                self.assertEqual(current["expires_at"], facility["expires_at"])
                self.assertEqual(current["approved_limit"], facility["approved_limit"])
                self.assertEqual(current["payment_term_days"], context["payment_term_days"])
                summary = self.request("GET", "/api/v1/credit-facilities/summary", self.risk)
                self.assertEqual(Decimal(str(summary["used_limit"])), balance - repay_amount)
                self.assertEqual(Decimal(str(summary["restricted_used_limit"])), balance - repay_amount)
                self.assertEqual(Decimal(str(summary["frozen_used_limit" if stage == "frozen" else "expired_used_limit"])), balance - repay_amount)
                baseline = self.credit_state()
                repeated = self.request("POST", path + "/transactions", self.manager, json=payload)
                self.assertTrue(repeated["idempotent"])
                self.assertEqual(repeated["transaction"]["id"], repayment["transaction"]["id"])
                self.assertEqual(self.credit_state(), baseline)
                self.assert_invalid_commands_unchanged(path + "/transactions", self.manager, [{**payload, "amount": float(repay_amount + 1)}])
                audit = self.request("GET", f"/api/v1/audit-events?aggregate_id={facility['id']}", self.risk)
                self.assertEqual(audit[:-1], audit_before)
                self.assertEqual(audit[-1]["payload"]["transaction_id"], repayment["transaction"]["id"])
                facility = current
        self.assertEqual(facility["used_limit"], 0)
        self.assert_invalid_commands_unchanged(path + "/transactions", self.manager, [{
            "transaction_ref": "STATE-EMPTY-REPAY", "transaction_type": "repayment", "amount": 1,
            "expected_row_version": facility["row_version"], "reason": "零余额不能归还",
        }])
        alerts = self.request("GET", "/api/v1/credit-facilities/alerts", self.risk)
        self.assertTrue(any(row["facility_id"] == facility["id"] and row["alert_type"] == "high_utilization" and row["status"] == "resolved" for row in alerts))
        self.assertTrue(any(row["facility_id"] == facility["id"] and row["alert_type"] == "expired" and row["status"] != "resolved" for row in alerts))
        facility = self.request("POST", path + "/controls", self.risk, json={
            "expected_row_version": facility["row_version"], "action": "close", "reason": "到期授信回款结清后关闭",
        })
        self.assertEqual(facility["status"], "closed")
        baseline = self.credit_state()
        confirmed = self.request("POST", path + "/transactions", self.manager, json=payload)
        self.assertTrue(confirmed["idempotent"])
        self.assertEqual(confirmed["transaction"]["id"], repayment["transaction"]["id"])
        self.assertEqual(confirmed["facility"]["status"], "closed")
        self.assertEqual(self.credit_state(), baseline)
        self.assert_invalid_commands_unchanged(path + "/transactions", self.manager, [{
            "transaction_ref": f"STATE-CLOSED-{kind}", "transaction_type": kind, "amount": 1,
            "expected_row_version": facility["row_version"], "reason": "关闭台账不能新增交易",
        } for kind in ("repayment", "drawdown")])
        audit = self.request("GET", f"/api/v1/audit-events?aggregate_id={facility['id']}", self.risk)
        for previous, row in zip([None, *audit[:-1]], audit):
            self.assertEqual(row["previous_hash"], previous["event_hash"] if previous else "")
            self.assertEqual(row["event_hash"], audit_event_hash(event_id=row["id"], tenant_id=row["tenant_id"],
                scope_type=row["scope_type"], aggregate_type=row["aggregate_type"], aggregate_id=row["aggregate_id"],
                event_type=row["event_type"], actor=row["actor"], payload=row["payload"], previous_hash=row["previous_hash"]))


    def test_restored_probe_against_real_business_api(self) -> None:
        from scripts import restored_business_probe as probe

        self.test_pinned_decision_to_approved_facility()
        principal = self.request("GET", "/api/v1/auth/me", self.risk)
        selection = {key: self.completed_workflow[key] for key in probe.SELECTION
                     if key not in ("tenant_id", "client_id")}
        selection.update(tenant_id=principal["tenant_id"], client_id=principal["client_id"])
        calls = []

        def fetch(endpoint, path, token, timeout, *, binary=False):
            calls.append((path, bool(token)))
            headers = {"Authorization": "Bearer " + token} if token else {}
            response = self.client.get("/api/v1" + path, headers=headers)
            if response.status_code != 200:
                return response.status_code, dict(response.headers), None
            if binary:
                value = (len(response.content), hashlib.sha256(response.content).hexdigest())
            else:
                value = response.json()
                # SQLite exercises the API comparison contract with a runtime
                # fixture. The opt-in PostgreSQL suite must observe its actual
                # database dialect and migration head through the same API.
                if path == "/health/workspace" and database.engine.dialect.name != "postgresql":
                    value["status"] = "ready"
                    value["database"] = {"dialect": "postgresql", "at_head": True, "current_heads": ["test-head"]}
            return response.status_code, dict(response.headers), value

        with patch.object(probe, "_fetch", side_effect=fetch):
            captured, expectation = probe.probe("http://127.0.0.1:5811/api/v1", token="dev-risk", selection=selection)
            self.assertTrue(captured["passed"], captured)
            self.assertEqual(captured["checks"]["business_recheck"], "passed")
            if database.engine.dialect.name == "postgresql":
                runtime = self.request("GET", "/api/v1/health/workspace", self.risk)
                self.assertTrue(runtime["database"]["at_head"])
                self.assertEqual(expectation["migration_head"], runtime["database"]["current_heads"][0])
                self.assertNotEqual(expectation["migration_head"], "test-head")
            compared, observed = probe.probe("http://127.0.0.1:5811/api/v1", token="dev-risk",
                                             expectation=expectation, expected_hash=captured["expectation_hash"])
        self.assertTrue(compared["passed"], compared)
        self.assertTrue(compared["comparison_passed"])
        self.assertEqual(observed, expectation)
        self.assertEqual(sum(path == "/credit-facilities/" + selection["facility_id"] and authenticated
                             for path, authenticated in calls), 4)


class CorporateCreditGoldenPathTest(CorporateCreditGoldenPathScenario, unittest.TestCase):
    def test_application_limit_caps_proposal_and_facility(self) -> None:
        self.application_limit = 123456.78
        self.test_pinned_decision_to_approved_facility()
        self.assertEqual(self.completed_workflow["approved_limit"], self.application_limit)
        run = self.request("GET", f"/api/v1/ratings/runs/{self.completed_workflow['rating_run_id']}", self.risk)
        self.assertGreater(run["result"]["suggested_limit"], self.application_limit)

    @classmethod
    def setUpClass(cls) -> None:
        cls.test_database = IsolatedTestDatabase()
        cls.test_database.start()
        with database.SessionLocal() as session:
            seed_from_pool_json(session)
            seed_all(session=session)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.test_database.stop()


if __name__ == "__main__":
    unittest.main()
