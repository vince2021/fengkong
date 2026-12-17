from __future__ import annotations

from datetime import datetime, timezone
import importlib
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

import backend.database as database
from backend.db_models import AuditEventRecord, TenantDecisionInputPolicyChangeRecord, TenantRecord
from backend.decision_input_policy import decision_input_policy_changes
from backend.decision_input_policy_governance import DecisionInputPolicyGovernance
from backend.main import app
from backend.repository import clear_persistent_data
from backend.security import Principal
from backend.tenant_admin_repository import TenantAdminRepository
from tests.database_support import IsolatedTestDatabase


class DecisionInputPolicyGovernanceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.database = IsolatedTestDatabase()
        cls.database.start()
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.database.stop()

    def setUp(self):
        with database.SessionLocal() as session:
            clear_persistent_data(session)
        self.maker = {"Authorization": "Bearer dev-admin"}
        self.reviewer = {"Authorization": "Bearer dev-admin-reviewer"}
        response = self.client.get("/api/v1/tenant-admin/tenants/tenant-demo-hengxin", headers=self.maker)
        self.tenant = response.json()
        self.path = "/api/v1/tenant-admin/tenants/tenant-demo-hengxin/decision-input-policy"
        # Reset this fixture between tests, then tighten through the public API.
        with database.SessionLocal() as session:
            tenant = session.get(TenantRecord, self.tenant["id"])
            tenant.decision_input_policy_json = {"default_mode": "observe", "scenario_modes": {}}
            from backend.decision_input_policy import decision_input_policy_hash
            tenant.decision_input_policy_hash = decision_input_policy_hash(tenant.decision_input_policy_json)
            tenant.decision_input_policy_version = 1
            session.commit()
        self.tenant = self.current()
        tightened = self.client.patch(self.path, headers=self.maker, json=self.payload("required"))
        self.assertEqual(tightened.status_code, 200, tightened.text)
        self.tenant = tightened.json()

    def current(self):
        return self.client.get("/api/v1/tenant-admin/tenants/tenant-demo-hengxin", headers=self.maker).json()

    def payload(self, mode="observe", modes=None):
        return {"default_mode": mode, "scenario_modes": modes or {},
                "expected_row_version": self.tenant["row_version"], "reason": "联调观察窗口申请独立复核"}

    def propose(self):
        response = self.client.post(self.path + "/changes", headers=self.maker, json=self.payload())
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def review(self, row, decision="approve", headers=None, version=None):
        return self.client.post(self.path + f"/changes/{row['id']}/review", headers=headers or self.reviewer,
                                json={"decision": decision, "expected_row_version": version or row["row_version"],
                                      "comment": "已核对观察窗口范围与责任人"})

    def test_effective_classification_includes_default_mixed_and_equivalent_policies(self):
        before = {"default_mode": "required", "scenario_modes": {"credit_limit": "required"}}
        self.assertEqual(decision_input_policy_changes(before, {"default_mode": "required"}), [])
        changes = decision_input_policy_changes(before, {"default_mode": "observe", "scenario_modes": {
            "supplier_admission": "required", "enterprise_rating": "required", "credit_limit": "required", "payment_term": "required"}})
        self.assertEqual(changes, [{"scenario": "__default__", "before": "required", "after": "observe", "direction": "relax"}])
        mixed = decision_input_policy_changes({"default_mode": "observe", "scenario_modes": {"credit_limit": "required"}},
                                             {"default_mode": "observe", "scenario_modes": {"payment_term": "required"}})
        self.assertEqual({item["direction"] for item in mixed}, {"relax", "tighten"})

    def test_direct_relaxation_denied_pending_not_applied_and_independent_approval_audited(self):
        denied = self.client.patch(self.path, headers=self.maker, json=self.payload())
        self.assertEqual(denied.status_code, 409, denied.text)
        self.assertEqual(denied.json()["detail"]["code"], "DECISION_INPUT_POLICY_REVIEW_REQUIRED")
        row = self.propose()
        self.assertTrue(row["integrity_valid"] and row["base_current"])
        self.assertEqual(self.current(), self.tenant)
        self_review = self.review(row, headers=self.maker)
        self.assertEqual(self_review.json()["detail"]["code"], "FOUR_EYES_REQUIRED")
        approved = self.review(row)
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["status"], "approved")
        self.assertEqual(approved.json()["reviewed_by"], "admin-reviewer-demo")
        current = self.current()
        self.assertEqual(current["decision_input_policy_version"], self.tenant["decision_input_policy_version"] + 1)
        self.assertEqual(current["row_version"], self.tenant["row_version"] + 1)
        self.assertEqual(current["decision_input_policy"]["default_mode"], "observe")
        stale = self.review(row)
        self.assertEqual(stale.status_code, 409, stale.text)
        with database.SessionLocal() as session:
            events = list(session.scalars(select(AuditEventRecord).where(AuditEventRecord.aggregate_id == row["id"])))
            self.assertEqual([event.event_type for event in events], ["decision_input_policy_change_proposed", "decision_input_policy_change_approved"])
            self.assertEqual(events[0].payload["actor_subject"], "admin-demo")
            self.assertEqual(events[1].payload["actor_subject"], "admin-reviewer-demo")
            self.assertEqual(events[1].payload["after"]["proposal_hash"], row["proposal_hash"])
        history = self.client.get(self.path + "/changes", headers=self.maker).json()
        self.assertEqual(history[0]["status"], "approved")
        self.assertTrue(history[0]["integrity_valid"])

    def test_permissions_path_isolation_pending_uniqueness_and_cancel_owner(self):
        row = self.propose()
        duplicate = self.client.post(self.path + "/changes", headers=self.maker, json=self.payload())
        self.assertEqual(duplicate.status_code, 409, duplicate.text)
        for token in ("dev-risk", "dev-integration", "dev-auditor"):
            headers = {"Authorization": f"Bearer {token}"}
            with self.subTest(token=token):
                self.assertEqual(self.client.get(self.path + "/changes", headers=headers).status_code, 403)
                self.assertEqual(self.client.post(self.path + "/changes", headers=headers, json=self.payload()).status_code, 403)
                self.assertEqual(self.review(row, headers=headers).status_code, 403)
        wrong_path = self.path.replace("tenant-demo-hengxin", "tenant-platform-internal")
        missing = self.client.post(wrong_path + f"/changes/{row['id']}/review", headers=self.reviewer,
                                   json={"decision": "approve", "expected_row_version": 1, "comment": "核对租户边界与权限范围"})
        self.assertEqual(missing.status_code, 404, missing.text)
        self.assertEqual(self.review(row, version=99).status_code, 409)
        cancel_path = self.path + f"/changes/{row['id']}/cancel"
        payload = {"expected_row_version": 1, "reason": "撤回联调观察窗口变更"}
        self.assertEqual(self.client.post(cancel_path, headers=self.reviewer, json=payload).status_code, 403)
        cancelled = self.client.post(cancel_path, headers=self.maker, json=payload)
        self.assertEqual(cancelled.status_code, 200, cancelled.text)
        self.assertEqual(cancelled.json()["status"], "cancelled")
        self.assertEqual(self.current(), self.tenant)
        self.propose()

    def test_stale_baseline_cannot_approve_but_can_reject_and_repropose(self):
        row = self.propose()
        # A semantic no-op still records a new configuration version.
        response = self.client.patch(self.path, headers=self.maker, json=self.payload("required", {"credit_limit": "required"}))
        self.assertEqual(response.status_code, 200, response.text)
        self.tenant = response.json()
        stale = self.review(row)
        self.assertEqual(stale.json()["detail"]["code"], "DECISION_INPUT_POLICY_BASE_STALE")
        self.assertEqual(self.current(), self.tenant)
        rejected = self.review(row, "reject")
        self.assertEqual(rejected.status_code, 200, rejected.text)
        self.assertEqual(rejected.json()["status"], "rejected")
        self.propose()

    def test_tampered_proposal_and_current_policy_fail_closed(self):
        row = self.propose()
        with database.SessionLocal() as session:
            record = session.get(TenantDecisionInputPolicyChangeRecord, row["id"])
            record.change_reason = "篡改已提交变更依据"
            session.commit()
            row["row_version"] = record.row_version
        listed = self.client.get(self.path + "/changes", headers=self.maker).json()[0]
        self.assertFalse(listed["integrity_valid"])
        response = self.review(row)
        self.assertEqual(response.json()["detail"]["code"], "DECISION_INPUT_POLICY_CHANGE_INTEGRITY_FAILED")
        self.assertEqual(self.review(row, "reject").status_code, 200)
        row = self.propose()
        with database.SessionLocal() as session:
            tenant = session.get(TenantRecord, self.tenant["id"])
            tenant.decision_input_policy_hash = "0" * 64
            session.commit()
        self.assertEqual(self.review(row).status_code, 503)

    def test_approval_audit_failure_rolls_back_policy_and_review(self):
        row = self.propose()
        principal = Principal("reviewer", "Reviewer", ("admin",), frozenset({"*"}), "tenant-platform-internal", "test")
        with database.SessionLocal() as session:
            governance = DecisionInputPolicyGovernance(session)
            with patch.object(governance.admin, "_audit", side_effect=RuntimeError("audit unavailable")):
                with self.assertRaisesRegex(RuntimeError, "audit unavailable"):
                    governance.review(self.tenant["id"], row["id"], {"expected_row_version": 1, "decision": "approve", "comment": "核对策略后独立复核通过"}, principal)
            self.assertEqual(session.get(TenantDecisionInputPolicyChangeRecord, row["id"]).status, "pending_review")
            self.assertEqual(session.get(TenantRecord, self.tenant["id"]).decision_input_policy_hash, self.tenant["decision_input_policy_hash"])
        self.assertEqual(self.current(), self.tenant)

    def test_concurrent_tenant_update_causes_atomic_approval_conflict(self):
        row = self.propose()
        original = TenantAdminRepository._set_input_policy

        def concurrent_update(tenant, policy):
            with database.SessionLocal() as other:
                record = other.get(TenantRecord, tenant.id)
                record.name = "并发更新的租户名称"
                other.commit()
            original(tenant, policy)

        with patch.object(TenantAdminRepository, "_set_input_policy", side_effect=concurrent_update):
            response = self.review(row)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["detail"]["code"], "ROW_VERSION_CONFLICT")
        self.assertEqual(self.current()["decision_input_policy_hash"], self.tenant["decision_input_policy_hash"])
        self.assertEqual(self.client.get(self.path + "/changes", headers=self.maker).json()[0]["status"], "pending_review")

    def test_database_rejects_incomplete_review_and_downgrade_preserves_evidence(self):
        row = self.propose()
        for values in ({"status": "approved"}, {"reviewed_by": "admin-demo"},
                       {"status": "approved", "reviewed_by": "reviewer", "reviewed_at": datetime.now(timezone.utc), "review_comment": "核对范围后批准"}):
            with self.subTest(values=values), database.SessionLocal() as session:
                with self.assertRaises(IntegrityError):
                    session.execute(update(TenantDecisionInputPolicyChangeRecord).where(TenantDecisionInputPolicyChangeRecord.id == row["id"]).values(**values))
                    session.commit()
                session.rollback()
        migration = importlib.import_module("migrations.versions.20261010_0122_input_policy_independent_review")
        with self.database.engine.connect() as connection:
            with self.assertRaisesRegex(RuntimeError, "review evidence"):
                migration.downgrade_preflight(connection)

    def test_no_relaxation_cannot_use_review_route(self):
        response = self.client.post(self.path + "/changes", headers=self.maker, json=self.payload("required"))
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(response.json()["detail"]["code"], "DECISION_INPUT_POLICY_REVIEW_NOT_REQUIRED")
