from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select, event

import backend.database as database
from backend.db_models import ApiClientRecord, AuditEventRecord, CounterpartyRecord, DecisionExecutionRecord, DecisionJobRecord, DecisionJobItemRecord, DecisionWebhookDeliveryRecord, TenantRecord
from backend.decision_input_policy import DEFAULT_POLICY, decision_input_policy_hash
from backend.decision_jobs import DecisionJobRepository, job_rate_limiter, job_item_outcome
from backend.decision_api import DecisionApiError
from backend.main import app
from backend.repository import clear_persistent_data, content_hash
from scripts.seed_indicators import seed_from_pool_json
from scripts.seed_rule_center import seed_all
from tests.database_support import IsolatedTestDatabase


class DecisionJobApiTest(unittest.TestCase):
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
        job_rate_limiter.clear()
        self.headers = {"Authorization": "Bearer dev-integration"}
        self.item = {
            "request_id": "ERP-BATCH-ITEM-001",
            "counterparty_id": "cp_supplier_low_001",
            "input": None,
            "assets": {
                "model_key": "general", "model_version": "MCR-20260711-001",
                "pipeline_code": "PIPELINE-GENERAL", "pipeline_version": 1,
                "rule_set_versions": {}, "rule_versions": {},
            },
            "metadata": {"source_system": "ERP", "scenario": "supplier_admission"},
        }
        self.payload = {
            "job_key": "ERP-BATCH-20260903-001",
            "requests": [self.item],
            "callback": {
                "mode": "sandbox", "endpoint_url": "sandbox://customer-it/callback",
                "secret_reference": "sandbox-webhook-v1", "simulate_status_sequence": [503, 200], "max_attempts": 3,
            },
        }

    def create(self, payload: dict | None = None):
        return self.client.post("/api/v1/decision-jobs", json=payload or self.payload, headers=self.headers)

    def expire_job_lease(self, job_id):
        from backend.decision_job_ownership import database_now
        with database.SessionLocal() as session:
            job = session.get(DecisionJobRecord, job_id)
            job.execution_lease_expires_at = database_now(session) - timedelta(seconds=1)
            session.commit()

    def interrupted_mixed_job(self):
        payload = deepcopy(self.payload)
        payload["requests"] = []
        for index, counterparty in enumerate(["cp_supplier_low_001", "missing-counterparty", "cp_supplier_low_001"]):
            item = deepcopy(self.item)
            item.update(request_id=f"RECOVERY-ITEM-{index}", counterparty_id=counterparty)
            payload["requests"].append(item)
        created = self.create(payload)
        self.assertEqual(created.status_code, 202, created.text)
        job_id = created.json()["id"]
        original = DecisionJobRepository._settle_item
        def interrupt(repository, *args, **kwargs):
            original(repository, *args, **kwargs)
            if args[1] == 1:
                raise RuntimeError("controlled interruption after two settled items")
        with patch.object(DecisionJobRepository, "_settle_item", interrupt):
            response = self.client.post(f"/api/v1/decision-jobs/{job_id}/run", headers=self.headers)
        self.assertEqual(response.status_code, 500, response.text)
        return job_id

    def recovery_state(self, job_id):
        with database.SessionLocal() as session:
            return {model.__tablename__: [dict(row) for row in session.execute(select(model.__table__).order_by(*model.__table__.primary_key.columns)).mappings()]
                    for model in [DecisionJobRecord, DecisionJobItemRecord, DecisionExecutionRecord, AuditEventRecord, DecisionWebhookDeliveryRecord]}

    def test_recover_only_pending_and_preserve_original_mixed_evidence(self):
        from backend.decision_api import execute_decision
        job_id = self.interrupted_mixed_job()
        self.expire_job_lease(job_id)
        before = self.recovery_state(job_id)
        readiness = self.client.get(f"/api/v1/decision-jobs/{job_id}/recovery-readiness", headers=self.headers)
        self.assertEqual(readiness.status_code, 200, readiness.text)
        report = readiness.json()
        self.assertTrue(report["eligible"])
        self.assertTrue(report["can_recover"])
        self.assertEqual((report["pending_count"], report["settled_count"], report["execution_generation"]), (1, 2, 1))
        self.assertEqual(readiness.headers["cache-control"], "no-store")
        self.assertNotIn("token", readiness.text)
        self.assertEqual(self.recovery_state(job_id), before)
        reason = "已核对原任务与逐项证据，继续未结算项"
        with patch("backend.decision_jobs.execute_decision", wraps=execute_decision) as execute:
            response = self.client.post(f"/api/v1/decision-jobs/{job_id}/recover", headers=self.headers,
                                        json={"expected_generation": 1, "reason": reason})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "completed_with_errors")
        self.assertEqual((response.json()["succeeded_count"], response.json()["failed_count"]), (2, 1))
        self.assertEqual(execute.call_count, 1)
        self.assertEqual(execute.call_args.args[0].request_id, "RECOVERY-ITEM-2")
        after = self.recovery_state(job_id)
        self.assertEqual(after["decision_job_items"][:2], before["decision_job_items"][:2])
        self.assertTrue(all(row in after["decision_executions"] for row in before["decision_executions"]))
        self.assertEqual(after["decision_jobs"][0]["asset_snapshot_json"], before["decision_jobs"][0]["asset_snapshot_json"])
        self.assertEqual([row["execution_generation"] for row in after["decision_job_items"]], [1, 1, 2])
        claims = [row for row in after["audit_events"] if row["event_type"] == "decision_job_execution_reclaimed"]
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0]["payload"]["reason"], reason)
        self.assertEqual(len(after["decision_webhook_deliveries"]), 1)
        self.assertEqual(self.client.get(f"/api/v1/decision-jobs/{job_id}/progress", headers=self.headers).status_code, 200)
        repeated = self.client.post(f"/api/v1/decision-jobs/{job_id}/recover", headers=self.headers,
                                   json={"expected_generation": 2, "reason": reason})
        self.assertEqual(repeated.status_code, 409, repeated.text)
        self.assertEqual(self.recovery_state(job_id), after)

    def test_interrupted_recovery_keeps_newly_committed_items_for_next_generation(self):
        job_id = self.interrupted_mixed_job()
        self.expire_job_lease(job_id)
        path = f"/api/v1/decision-jobs/{job_id}/recover"
        original = DecisionJobRepository._settle_item
        def interrupt_after_commit(repository, *args, **kwargs):
            original(repository, *args, **kwargs)
            raise RuntimeError("controlled recovery interruption after committed item")
        with patch.object(DecisionJobRepository, "_settle_item", interrupt_after_commit):
            response = self.client.post(path, headers=self.headers,
                json={"expected_generation": 1, "reason": "核对已有结算项，继续原任务未完成部分"})
        self.assertEqual(response.status_code, 500, response.text)
        with database.SessionLocal() as session:
            job = session.get(DecisionJobRecord, job_id)
            self.assertEqual((job.status, job.execution_generation), ("running", 2))
        self.expire_job_lease(job_id)
        before = self.recovery_state(job_id)
        with patch("backend.decision_jobs.execute_decision") as execute:
            response = self.client.post(path, headers=self.headers,
                json={"expected_generation": 2, "reason": "恢复中断后已核对原条目全部结算，仅执行收尾"})
        self.assertEqual(response.status_code, 200, response.text)
        execute.assert_not_called()
        after = self.recovery_state(job_id)
        self.assertEqual(after["decision_job_items"], before["decision_job_items"])
        self.assertEqual(after["decision_executions"], before["decision_executions"])
        self.assertEqual(after["decision_jobs"][0]["execution_generation"], 3)
        self.assertEqual(len(after["decision_webhook_deliveries"]), 1)

    def test_recover_all_settled_only_finalizes_without_executing_items(self):
        created = self.create()
        self.assertEqual(created.status_code, 202, created.text)
        job_id = created.json()["id"]
        with patch.object(DecisionJobRepository, "_create_and_attempt_webhook", side_effect=RuntimeError("controlled completion interruption")):
            self.assertEqual(self.client.post(f"/api/v1/decision-jobs/{job_id}/run", headers=self.headers).status_code, 500)
        self.expire_job_lease(job_id)
        before = self.recovery_state(job_id)
        with patch("backend.decision_jobs.execute_decision") as execute:
            response = self.client.post(f"/api/v1/decision-jobs/{job_id}/recover", headers=self.headers,
                json={"expected_generation": 1, "reason": "原条目全部结算，仅恢复完成证据与模拟回调"})
        self.assertEqual(response.status_code, 200, response.text)
        execute.assert_not_called()
        after = self.recovery_state(job_id)
        self.assertEqual(after["decision_job_items"], before["decision_job_items"])
        self.assertEqual(after["decision_executions"], before["decision_executions"])
        self.assertEqual(len(after["decision_webhook_deliveries"]), 1)

    def test_recovery_rejects_active_stale_and_invalid_requests_without_writes(self):
        job_id = self.interrupted_mixed_job()
        path = f"/api/v1/decision-jobs/{job_id}/recover"
        body = {"expected_generation": 1, "reason": "已核对原任务记录后申请受控恢复"}
        before = self.recovery_state(job_id)
        active = self.client.post(path, headers=self.headers, json=body)
        self.assertEqual(active.status_code, 409, active.text)
        self.assertEqual(active.json()["error"]["code"], "DECISION_JOB_NOT_RECOVERABLE")
        self.assertEqual(self.recovery_state(job_id), before)
        self.expire_job_lease(job_id)
        before = self.recovery_state(job_id)
        for invalid in [{**body, "expected_generation": 2}, {**body, "expected_generation": "1"}, {**body, "reason": "短原因"}, {**body, "execution_token": "forged"}]:
            with self.subTest(invalid=invalid):
                response = self.client.post(path, headers=self.headers, json=invalid)
                self.assertIn(response.status_code, [409, 422], response.text)
                self.assertEqual(self.recovery_state(job_id), before)

    def test_recovery_permission_tenant_and_read_only_auditor(self):
        job_id = self.interrupted_mixed_job()
        self.expire_job_lease(job_id)
        path = f"/api/v1/decision-jobs/{job_id}"
        body = {"expected_generation": 1, "reason": "原租户负责人已核对中断任务，继续原任务"}
        before = self.recovery_state(job_id)
        for token, status in [(None, 401), ("dev-auditor", 403), ("dev-risk", 403), ("dev-integration-alt", 404)]:
            with self.subTest(token=token):
                headers = {"Authorization": f"Bearer {token}"} if token else {}
                response = self.client.post(path + "/recover", headers=headers, json=body)
                self.assertEqual(response.status_code, status, response.text)
        auditor = self.client.get(path + "/recovery-readiness", headers={"Authorization": "Bearer dev-auditor"})
        self.assertEqual(auditor.status_code, 200, auditor.text)
        self.assertFalse(auditor.json()["can_recover"])
        self.assertEqual(self.client.get(path + "/recovery-readiness", headers={"Authorization": "Bearer dev-integration-alt"}).status_code, 404)
        self.assertEqual(self.recovery_state(job_id), before)

    def test_recovery_changed_policy_blocks_before_claim_and_keeps_pending(self):
        job_id = self.interrupted_mixed_job()
        self.expire_job_lease(job_id)
        with database.SessionLocal() as session:
            tenant = session.get(TenantRecord, "tenant-demo-hengxin")
            tenant.decision_input_policy_version += 1
            session.commit()
        before = self.recovery_state(job_id)
        path = f"/api/v1/decision-jobs/{job_id}"
        readiness = self.client.get(path + "/recovery-readiness", headers=self.headers)
        self.assertEqual(readiness.status_code, 200, readiness.text)
        self.assertFalse(readiness.json()["eligible"])
        self.assertIn("DECISION_JOB_INPUT_POLICY_CHANGED", readiness.json()["blockers"])
        response = self.client.post(path + "/recover", headers=self.headers,
            json={"expected_generation": 1, "reason": "核对原任务中断位置后继续处理未结算项"})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["error"]["code"], "DECISION_JOB_INPUT_POLICY_CHANGED")
        self.assertEqual(self.recovery_state(job_id), before)

    def reclaim_expired_job(self, job_id):
        from backend.decision_job_ownership import database_now, claim_expired_execution
        from backend.security import Principal
        principal = Principal(subject="integration-demo", name="集成管理员",
            roles=("integration_admin",), permissions=frozenset({"decision_api:execute"}),
            tenant_id="tenant-demo-hengxin", client_id="erp-integration-sandbox")
        with database.SessionLocal() as session:
            job = session.get(DecisionJobRecord, job_id)
            job.execution_lease_expires_at = database_now(session) - timedelta(seconds=1)
            session.commit()
            return claim_expired_execution(session, job_id, principal)

    def test_reclaimed_owner_cannot_execute_first_item(self):
        from backend.decision_job_ownership import guard_ownership
        created = self.create()
        self.assertEqual(created.status_code, 202, created.text)
        job_id = created.json()["id"]
        reclaimed = []
        def reclaim_before_guard(session, lease, **kwargs):
            if not reclaimed:
                reclaimed.append(self.reclaim_expired_job(job_id))
            return guard_ownership(session, lease, **kwargs)
        with patch("backend.decision_jobs.guard_ownership", side_effect=reclaim_before_guard), patch("backend.decision_jobs.execute_decision") as execute:
            response = self.client.post(f"/api/v1/decision-jobs/{job_id}/run", headers=self.headers)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["error"]["code"], "DECISION_JOB_OWNERSHIP_LOST")
        execute.assert_not_called()
        self.assert_fenced_job(job_id, settled=False)

    def assert_fenced_job(self, job_id, *, settled):
        with database.SessionLocal() as session:
            job = session.get(DecisionJobRecord, job_id)
            self.assertEqual((job.status, job.execution_generation), ("running", 2))
            self.assertIsNone(job.completed_at)
            self.assertFalse(job.results_json)
            item = session.get(DecisionJobItemRecord, (job_id, 0))
            self.assertEqual(item.status, "succeeded" if settled else "pending")
            self.assertEqual(item.execution_generation, 1 if settled else 0)
            self.assertEqual(len(session.scalars(select(DecisionExecutionRecord)).all()), int(settled))
            self.assertEqual(len(session.scalars(select(DecisionWebhookDeliveryRecord)).all()), 0)
            events = session.scalars(select(AuditEventRecord).where(AuditEventRecord.aggregate_id == job_id)).all()
            self.assertEqual(sum(e.event_type == "decision_job_execution_reclaimed" for e in events), 1)
            self.assertFalse(any(e.event_type == "decision_job_completed" for e in events))

    def test_reclaimed_owner_cannot_save_failure_after_execution_rollback(self):
        created = self.create()
        self.assertEqual(created.status_code, 202, created.text)
        job_id = created.json()["id"]
        original = DecisionJobRepository._settle_item
        def reclaim_before_failure(repository, *args, **kwargs):
            self.reclaim_expired_job(job_id)
            return original(repository, *args, **kwargs)
        with patch("backend.decision_jobs.execute_decision", side_effect=RuntimeError("controlled execution failure")), patch.object(DecisionJobRepository, "_settle_item", reclaim_before_failure):
            response = self.client.post(f"/api/v1/decision-jobs/{job_id}/run", headers=self.headers)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["error"]["code"], "DECISION_JOB_OWNERSHIP_LOST")
        self.assert_fenced_job(job_id, settled=False)

    def test_reclaimed_owner_cannot_complete_after_committed_success(self):
        created = self.create()
        self.assertEqual(created.status_code, 202, created.text)
        job_id = created.json()["id"]
        original = DecisionJobRepository._settle_item
        def reclaim_after_success(repository, *args, **kwargs):
            original(repository, *args, **kwargs)
            self.reclaim_expired_job(job_id)
        with patch.object(DecisionJobRepository, "_settle_item", reclaim_after_success):
            response = self.client.post(f"/api/v1/decision-jobs/{job_id}/run", headers=self.headers)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["error"]["code"], "DECISION_JOB_OWNERSHIP_LOST")
        self.assert_fenced_job(job_id, settled=True)
        progress = self.client.get(f"/api/v1/decision-jobs/{job_id}/progress", headers=self.headers)
        self.assertEqual(progress.status_code, 200, progress.text)
        self.assertEqual(progress.json()["settled_count"], 1)

    def test_expiry_at_item_commit_rolls_back_decision_and_journal(self):
        from backend.decision_job_ownership import database_now, guard_ownership
        created = self.create()
        self.assertEqual(created.status_code, 202, created.text)
        job_id = created.json()["id"]
        def expire_before_commit(session, lease, **kwargs):
            if kwargs.get("renew"):
                # Controlled DB expiry inside this transaction; no fake claim
                # that a real 300-second wall-clock interval elapsed.
                job = session.get(DecisionJobRecord, job_id)
                job.execution_lease_expires_at = database_now(session) - timedelta(seconds=1)
                session.flush()
            return guard_ownership(session, lease, **kwargs)
        with patch("backend.decision_jobs.guard_ownership", side_effect=expire_before_commit):
            response = self.client.post(f"/api/v1/decision-jobs/{job_id}/run", headers=self.headers)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["error"]["code"], "DECISION_JOB_OWNERSHIP_LOST")
        with database.SessionLocal() as session:
            job = session.get(DecisionJobRecord, job_id)
            self.assertEqual((job.status, job.execution_generation), ("running", 1))
            self.assertEqual(session.get(DecisionJobItemRecord, (job_id, 0)).status, "pending")
            self.assertEqual(len(session.scalars(select(DecisionExecutionRecord)).all()), 0)
            self.assertEqual(len(session.scalars(select(DecisionWebhookDeliveryRecord)).all()), 0)
            self.assertFalse(session.scalars(select(AuditEventRecord).where(AuditEventRecord.event_type == "decision_executed")).all())

    def test_stale_run_claim_returns_conflict_without_replacing_completed_evidence(self):
        created = self.create()
        self.assertEqual(created.status_code, 202, created.text)
        job_id = created.json()["id"]
        path = f"/api/v1/decision-jobs/{job_id}/run"
        winners = []
        triggered = False

        def complete_competing_request(session, flush_context, instances):
            nonlocal triggered
            if triggered or not any(isinstance(row, DecisionJobRecord) and row.id == job_id and row.status == "running" for row in session.dirty):
                return
            triggered = True
            # The outer request already read queued/version 1. A real second
            # request commits its claim and completion before that stale flush.
            response = self.client.post(path, headers=self.headers)
            self.assertEqual(response.status_code, 200, response.text)
            winners.append(response.json())

        event.listen(database.SessionLocal, "before_flush", complete_competing_request)
        try:
            stale = self.client.post(path, headers=self.headers)
        finally:
            event.remove(database.SessionLocal, "before_flush", complete_competing_request)
        self.assertTrue(triggered)
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(stale.json()["error"]["code"], "DECISION_JOB_STATE_CONFLICT")
        current = self.client.get(f"/api/v1/decision-jobs/{job_id}", headers=self.headers).json()
        for field in ("status", "results", "failures", "evidence", "row_version"):
            self.assertEqual(current[field], winners[0][field])
        with database.SessionLocal() as session:
            self.assertEqual(len(session.scalars(select(DecisionExecutionRecord)).all()), 1)
            self.assertEqual(len(session.scalars(select(DecisionWebhookDeliveryRecord)).all()), 1)
            self.assertEqual(len(session.scalars(select(AuditEventRecord).where(
                AuditEventRecord.aggregate_id == job_id, AuditEventRecord.event_type == "decision_job_completed",
            )).all()), 1)

    def test_all_failed_job_replay_keeps_original_failure_evidence_and_callback(self):
        payload = deepcopy(self.payload)
        payload["requests"][0]["counterparty_id"] = "not-found"
        created = self.create(payload)
        self.assertEqual(created.status_code, 202, created.text)
        job_id = created.json()["id"]
        path = f"/api/v1/decision-jobs/{job_id}"
        first = self.client.post(path + "/run", headers=self.headers)
        self.assertEqual(first.status_code, 200, first.text)
        original = first.json()
        self.assertEqual(original["status"], "failed")
        self.assertEqual((original["succeeded_count"], original["failed_count"]), (0, 1))
        before_callback = self.client.get(path + "/webhooks", headers=self.headers).json()
        self.assertEqual(len(before_callback), 1)
        with database.SessionLocal() as session:
            before_audit = [(row.id, row.event_hash) for row in session.scalars(select(AuditEventRecord).where(
                AuditEventRecord.aggregate_id == job_id,
            ).order_by(AuditEventRecord.id)).all()]
        replay = self.client.post(path + "/run", headers=self.headers)
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertTrue(replay.json()["idempotent"])
        self.assertEqual({**replay.json(), "idempotent": False}, original)
        self.assertEqual(self.client.get(path + "/webhooks", headers=self.headers).json(), before_callback)
        with database.SessionLocal() as session:
            after_audit = [(row.id, row.event_hash) for row in session.scalars(select(AuditEventRecord).where(
                AuditEventRecord.aggregate_id == job_id,
            ).order_by(AuditEventRecord.id)).all()]
            self.assertEqual(after_audit, before_audit)
            self.assertEqual(len(session.scalars(select(DecisionExecutionRecord)).all()), 0)

    def test_callback_failure_rolls_back_completion_and_callback_but_keeps_committed_items(self):
        created = self.create()
        self.assertEqual(created.status_code, 202, created.text)
        job_id = created.json()["id"]
        path = f"/api/v1/decision-jobs/{job_id}"
        original_attempt = DecisionJobRepository._attempt_delivery

        def interrupt_after_attempt(repository, *args, **kwargs):
            original_attempt(repository, *args, **kwargs)
            raise RuntimeError("controlled interruption before completion transaction returns")

        with patch.object(DecisionJobRepository, "_attempt_delivery", interrupt_after_attempt):
            with TestClient(app, raise_server_exceptions=False) as client:
                response = client.post(path + "/run", headers=self.headers)
        self.assertEqual(response.status_code, 500)
        current = self.client.get(path, headers=self.headers).json()
        self.assertEqual(current["status"], "running")
        self.assertIsNone(current["completed_at"])
        self.assertIsNone(current["evidence"]["result_hash"])
        self.assertIsNone(current["evidence"]["evidence_hash"])
        self.assertEqual(current["results"], [])
        progress = self.client.get(path + "/progress", headers=self.headers)
        self.assertEqual(progress.status_code, 200, progress.text)
        self.assertEqual(progress.json()["settled_count"], 1)
        self.assertEqual(progress.json()["items"][0]["status"], "succeeded")
        self.assertEqual(self.client.get(path + "/webhooks", headers=self.headers).json(), [])
        with database.SessionLocal() as session:
            self.assertEqual(len(session.scalars(select(DecisionExecutionRecord)).all()), 1)
            self.assertEqual(session.scalars(select(AuditEventRecord).where(
                AuditEventRecord.aggregate_id == job_id,
                AuditEventRecord.event_type == "decision_job_completed",
            )).all(), [])
            self.assertEqual(session.scalars(select(AuditEventRecord).where(
                AuditEventRecord.aggregate_type == "decision_webhook",
            )).all(), [])
        blocked = self.client.post(path + "/run", headers=self.headers)
        self.assertEqual(blocked.status_code, 409, blocked.text)
        self.assertEqual(blocked.json()["error"]["code"], "DECISION_JOB_ALREADY_RUNNING")

    def test_item_journal_failure_rolls_back_uncommitted_decision(self):
        job_id = self.create().json()["id"]
        path = f"/api/v1/decision-jobs/{job_id}"
        with patch.object(DecisionJobRepository, "_settle_item", side_effect=RuntimeError("controlled journal failure")):
            with TestClient(app, raise_server_exceptions=False) as client:
                response = client.post(path + "/run", headers=self.headers)
        self.assertEqual(response.status_code, 500)
        progress = self.client.get(path + "/progress", headers=self.headers)
        self.assertEqual(progress.status_code, 200, progress.text)
        self.assertEqual(progress.json()["job_status"], "running")
        self.assertEqual(progress.json()["settled_count"], 0)
        self.assertEqual(progress.json()["items"][0]["status"], "pending")
        with database.SessionLocal() as session:
            self.assertEqual(session.scalars(select(DecisionExecutionRecord)).all(), [])
            self.assertEqual(session.scalars(select(AuditEventRecord).where(
                AuditEventRecord.aggregate_type == "decision_execution",
            )).all(), [])
        self.assertEqual(self.client.post(path + "/run", headers=self.headers).status_code, 409)

    def test_failed_item_journal_survives_interruption_before_next_item(self):
        payload = deepcopy(self.payload)
        bad = deepcopy(self.item)
        bad.update(request_id="DURABLE-FAILED-ITEM", counterparty_id="not-found")
        payload["requests"] = [bad, self.item]
        job_id = self.create(payload).json()["id"]
        path = f"/api/v1/decision-jobs/{job_id}"
        original = DecisionJobRepository._settle_item

        def interrupt_after_settlement(repository, *args, **kwargs):
            original(repository, *args, **kwargs)
            raise RuntimeError("controlled interruption after first durable item")

        with patch.object(DecisionJobRepository, "_settle_item", interrupt_after_settlement):
            with TestClient(app, raise_server_exceptions=False) as client:
                response = client.post(path + "/run", headers=self.headers)
        self.assertEqual(response.status_code, 500)
        progress = self.client.get(path + "/progress", headers=self.headers).json()
        self.assertEqual(progress["job_status"], "running")
        self.assertEqual(progress["settled_count"], 1)
        self.assertEqual([row["status"] for row in progress["items"]], ["failed", "pending"])
        self.assertEqual(progress["items"][0]["failure"]["code"], "DECISION_INPUT_INVALID")
        self.assertEqual(self.client.post(path + "/run", headers=self.headers).status_code, 409)
        self.assertEqual(self.client.get(path + "/progress", headers=self.headers).json(), progress)
        with database.SessionLocal() as session:
            self.assertEqual(session.scalars(select(DecisionExecutionRecord)).all(), [])

    def test_item_journal_is_read_only_scoped_and_rejects_tampering(self):
        job, _ = self._job_with_failed_input()
        path = f"/api/v1/decision-jobs/{job['id']}/progress"
        writes = []

        def observe(connection, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)

        event.listen(database.engine, "before_cursor_execute", observe)
        try:
            response = self.client.get(path, headers={"Authorization": "Bearer dev-auditor"})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(self.client.get(path, headers={"Authorization": "Bearer dev-integration-alt"}).status_code, 404)
            self.assertEqual(self.client.get(path).status_code, 401)
        finally:
            event.remove(database.engine, "before_cursor_execute", observe)
        self.assertEqual(writes, [])
        self.assertEqual(response.headers["cache-control"], "no-store")
        progress = response.json()
        self.assertTrue(progress["journal_available"])
        self.assertEqual(progress["settled_count"], 2)
        self.assertEqual([row["status"] for row in progress["items"]], ["succeeded", "failed"])
        self.assertEqual(progress["items"][0]["result"], job["results"][0])
        self.assertEqual(progress["items"][1]["failure"], job["failures"][0])
        with database.SessionLocal() as session:
            row = session.get(DecisionJobItemRecord, (job["id"], 1))
            row.failure_json = {**row.failure_json, "code": "TAMPERED"}
            session.commit()
        rejected = self.client.get(path, headers=self.headers)
        self.assertEqual(rejected.status_code, 409, rejected.text)
        self.assertEqual(rejected.json()["error"]["code"], "DECISION_JOB_JOURNAL_INTEGRITY_FAILED")

    def test_item_outcome_hash_normalizes_database_session_timezone(self):
        row = DecisionJobItemRecord(
            job_id="timezone-test", item_index=0, tenant_id="tenant-test", request_id="TZ-ITEM",
            request_hash="a" * 64, assets_hash="b" * 64, status="failed", result_json={}, failure_json={"code": "TEST"},
            completed_at=datetime(2026, 11, 10, 4, 0, tzinfo=timezone.utc),
        )
        original = job_item_outcome(row)
        for value in (datetime(2026, 11, 10, 12, 0, tzinfo=timezone(timedelta(hours=8))),
                      datetime(2026, 11, 10, 4, 0)):
            row.completed_at = value
            self.assertEqual(job_item_outcome(row), original)
            self.assertEqual(content_hash(job_item_outcome(row)), content_hash(original))

    def test_queue_input_stays_fixed_after_platform_profile_changes(self):
        job_id = self.create().json()["id"]
        with database.SessionLocal() as session:
            job = session.get(DecisionJobRecord, job_id)
            captured = deepcopy(job.asset_snapshot_json["items"][0]["input_snapshot"])
            row = session.scalar(select(CounterpartyRecord).where(
                CounterpartyRecord.tenant_id == "tenant-demo-hengxin", CounterpartyRecord.counterparty_id == self.item["counterparty_id"],
            ))
            original = deepcopy(row.external_json)
            changed = deepcopy(original)
            changed.pop("dishonesty_count")
            row.external_json = changed
            session.commit()
        try:
            response = self.client.post(f"/api/v1/decision-jobs/{job_id}/run", headers=self.headers)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["status"], "completed", response.text)
            with database.SessionLocal() as session:
                execution = session.scalar(select(DecisionExecutionRecord))
                self.assertEqual(execution.normalized_input_json, captured["snapshot"]["input"])
                self.assertEqual(execution.trace_json["input"]["quality_evidence"], captured["snapshot"]["quality_evidence"])
                self.assertEqual(execution.trace_json["input"]["batch_input_capture"]["snapshot_hash"], captured["snapshot_hash"])
            evidence = self.client.get(f"/api/v1/decision-jobs/{job_id}/results/0/evidence", headers=self.headers)
            self.assertEqual(evidence.status_code, 200, evidence.text)
            self.assertTrue(evidence.json()["binding"]["verified"])
        finally:
            with database.SessionLocal() as session:
                row = session.scalar(select(CounterpartyRecord).where(
                    CounterpartyRecord.tenant_id == "tenant-demo-hengxin", CounterpartyRecord.counterparty_id == self.item["counterparty_id"],
                ))
                row.external_json = original
                session.commit()

    def test_queue_quality_policy_change_blocks_and_original_block_is_preserved(self):
        with database.SessionLocal() as session:
            tenant = session.get(TenantRecord, "tenant-demo-hengxin")
            original = (deepcopy(tenant.decision_input_policy_json), tenant.decision_input_policy_hash, tenant.decision_input_policy_version)
        try:
            for index, (queued_mode, running_mode, expected) in enumerate([
                ("observe", "required", "DECISION_JOB_INPUT_POLICY_CHANGED"),
                ("required", "observe", "DECISION_INPUT_QUALITY_REQUIRED"),
            ]):
                with self.subTest(queued=queued_mode, running=running_mode):
                    with database.SessionLocal() as session:
                        tenant = session.get(TenantRecord, "tenant-demo-hengxin")
                        tenant.decision_input_policy_json = {**DEFAULT_POLICY, "default_mode": queued_mode}
                        tenant.decision_input_policy_hash = decision_input_policy_hash(tenant.decision_input_policy_json)
                        tenant.decision_input_policy_version += 1
                        session.commit()
                    payload = deepcopy(self.payload)
                    payload["job_key"] += f"-POLICY-{index}"
                    payload["requests"][0]["request_id"] += f"-POLICY-{index}"
                    created = self.create(payload)
                    self.assertEqual(created.status_code, 202, created.text)
                    job_id = created.json()["id"]
                    with database.SessionLocal() as session:
                        tenant = session.get(TenantRecord, "tenant-demo-hengxin")
                        tenant.decision_input_policy_json = {**DEFAULT_POLICY, "default_mode": running_mode}
                        tenant.decision_input_policy_hash = decision_input_policy_hash(tenant.decision_input_policy_json)
                        tenant.decision_input_policy_version += 1
                        session.commit()
                    response = self.client.post(f"/api/v1/decision-jobs/{job_id}/run", headers=self.headers)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()["status"], "failed")
                    self.assertEqual(response.json()["failures"][0]["code"], expected)
            with database.SessionLocal() as session:
                self.assertEqual(session.scalars(select(DecisionExecutionRecord)).all(), [])
        finally:
            with database.SessionLocal() as session:
                tenant = session.get(TenantRecord, "tenant-demo-hengxin")
                tenant.decision_input_policy_json, tenant.decision_input_policy_hash, tenant.decision_input_policy_version = original
                session.commit()

    def test_late_execution_with_different_frozen_input_is_not_silently_reused(self):
        job_id = self.create().json()["id"]
        with database.SessionLocal() as session:
            row = session.scalar(select(CounterpartyRecord).where(
                CounterpartyRecord.tenant_id == "tenant-demo-hengxin", CounterpartyRecord.counterparty_id == self.item["counterparty_id"],
            ))
            original = deepcopy(row.external_json)
            row.external_json = {**original, "dishonesty_count": 5}
            session.commit()
        try:
            prior = self.client.post("/api/v1/decisions", json=self.item, headers=self.headers)
            self.assertEqual(prior.status_code, 200, prior.text)
            response = self.client.post(f"/api/v1/decision-jobs/{job_id}/run", headers=self.headers)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["status"], "failed")
            self.assertEqual(response.json()["failures"][0]["code"], "DECISION_JOB_EXECUTION_BINDING_CONFLICT")
            current = self.client.get(f"/api/v1/decisions/{self.item['request_id']}", headers=self.headers)
            self.assertEqual(current.status_code, 200, current.text)
            self.assertEqual(current.json()["evidence"], prior.json()["evidence"])
            with database.SessionLocal() as session:
                self.assertEqual(len(session.scalars(select(DecisionExecutionRecord)).all()), 1)
        finally:
            with database.SessionLocal() as session:
                row = session.scalar(select(CounterpartyRecord).where(
                    CounterpartyRecord.tenant_id == "tenant-demo-hengxin", CounterpartyRecord.counterparty_id == self.item["counterparty_id"],
                ))
                row.external_json = original
                session.commit()

    def test_missing_or_tampered_queue_input_snapshot_does_not_claim_job(self):
        for index, mode in enumerate(("legacy", "tampered")):
            with self.subTest(mode=mode):
                payload = deepcopy(self.payload)
                payload["job_key"] += f"-SNAPSHOT-{index}"
                job_id = self.create(payload).json()["id"]
                with database.SessionLocal() as session:
                    job = session.get(DecisionJobRecord, job_id)
                    assets = deepcopy(job.asset_snapshot_json)
                    if mode == "legacy":
                        assets.pop("input_capture_version")
                        assets["items"][0].pop("input_snapshot")
                    else:
                        assets["items"][0]["input_snapshot"]["snapshot"]["input"]["name"] = "ALTERED"
                    job.asset_snapshot_json = assets
                    job.assets_hash = content_hash(assets)
                    session.commit()
                denied = self.client.post(f"/api/v1/decision-jobs/{job_id}/run", headers=self.headers)
                self.assertEqual(denied.status_code, 409, denied.text)
                expected = "DECISION_JOB_INPUT_SNAPSHOT_MISSING" if mode == "legacy" else "DECISION_JOB_INPUT_SNAPSHOT_INVALID"
                self.assertEqual(denied.json()["error"]["code"], expected)
                current = self.client.get(f"/api/v1/decision-jobs/{job_id}", headers=self.headers).json()
                self.assertEqual(current["status"], "queued")
                self.assertIsNone(current["started_at"])
        with database.SessionLocal() as session:
            self.assertEqual(session.scalars(select(DecisionExecutionRecord)).all(), [])

    def test_verified_queue_quality_evidence_remains_bound_to_captured_profile(self):
        from tests.test_decision_api import DecisionApiTest
        counterparty_id = "cp_decision_quality_495"
        try:
            sample, batch = DecisionApiTest.import_counterparty(self, counterparty_id, "91440300B495000001")
            payload = deepcopy(self.payload)
            payload["requests"][0]["counterparty_id"] = counterparty_id
            payload["requests"][0]["input_evidence"] = {"counterparty_import_batch_id": batch["id"], "require_quality_evidence": True}
            created = self.create(payload)
            self.assertEqual(created.status_code, 202, created.text)
            job_id = created.json()["id"]
            with database.SessionLocal() as session:
                job = session.get(DecisionJobRecord, job_id)
                captured = deepcopy(job.asset_snapshot_json["items"][0]["input_snapshot"])
                self.assertEqual(captured["snapshot"]["quality_evidence"]["status"], "verified")
                row = session.scalar(select(CounterpartyRecord).where(
                    CounterpartyRecord.tenant_id == "tenant-demo-hengxin", CounterpartyRecord.counterparty_id == counterparty_id,
                ))
                row.external_json = {**row.external_json, "dishonesty_count": 5}
                row.profile_hash = "f" * 64
                session.commit()
            response = self.client.post(f"/api/v1/decision-jobs/{job_id}/run", headers=self.headers)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["status"], "completed", response.text)
            with database.SessionLocal() as session:
                execution = session.scalar(select(DecisionExecutionRecord))
                quality = execution.trace_json["input"]["quality_evidence"]
                self.assertEqual(quality, captured["snapshot"]["quality_evidence"])
                self.assertEqual(quality["counterparty_import"]["id"], batch["id"])
                self.assertEqual(execution.normalized_input_json, captured["snapshot"]["input"])
            checked = self.client.get(f"/api/v1/decision-jobs/{job_id}/results/0/evidence", headers=self.headers)
            self.assertEqual(checked.status_code, 200, checked.text)
        finally:
            with database.SessionLocal() as session:
                row = session.scalar(select(CounterpartyRecord).where(
                    CounterpartyRecord.tenant_id == "tenant-demo-hengxin", CounterpartyRecord.counterparty_id == counterparty_id,
                ))
                if row is not None:
                    session.delete(row)
                    session.commit()

    def test_matching_late_execution_reuses_original_evidence_without_recalculation(self):
        job_id = self.create().json()["id"]
        original = self.client.post("/api/v1/decisions", json=self.item, headers=self.headers)
        self.assertEqual(original.status_code, 200, original.text)
        response = self.client.post(f"/api/v1/decision-jobs/{job_id}/run", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "completed", response.text)
        self.assertTrue(response.json()["results"][0]["idempotent"])
        checked = self.client.get(f"/api/v1/decision-jobs/{job_id}/results/0/evidence", headers=self.headers)
        self.assertEqual(checked.status_code, 200, checked.text)
        self.assertEqual(checked.json()["execution"]["evidence"], original.json()["evidence"])
        with database.SessionLocal() as session:
            self.assertEqual(len(session.scalars(select(DecisionExecutionRecord)).all()), 1)

    def _job_with_failed_input(self):
        sample = self.client.get("/api/v1/decisions/sandbox", headers=self.headers).json()["samples"][0]["input"]
        bad = deepcopy(self.item)
        bad["request_id"] = "RECOVERY-FAILED-ITEM"
        bad["counterparty_id"] = None
        bad["input"] = deepcopy(sample)
        bad["input"]["external"].pop("dishonesty_count")
        payload = deepcopy(self.payload)
        payload["callback"]["mode"] = "none"
        payload["requests"].append(bad)
        created = self.create(payload)
        self.assertEqual(created.status_code, 202, created.text)
        completed = self.client.post(f"/api/v1/decision-jobs/{created.json()['id']}/run", headers=self.headers)
        self.assertEqual(completed.status_code, 200, completed.text)
        self.assertEqual(completed.json()["status"], "completed_with_errors")
        return completed.json(), sample

    def test_failure_recovery_is_read_only_and_new_execution_keeps_original_job(self):
        job, sample = self._job_with_failed_input()
        writes = []
        def capture(connection, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)
        event.listen(database.engine, "before_cursor_execute", capture)
        try:
            response = self.client.get(f"/api/v1/decision-jobs/{job['id']}/failures/1/draft", headers=self.headers)
        finally:
            event.remove(database.engine, "before_cursor_execute", capture)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(writes, [])
        report = response.json()
        draft = report["draft"]
        self.assertNotEqual(draft["request_id"], report["original_request_id"])
        self.assertIsNone(draft["assets"]["model_version"])
        self.assertEqual(draft["assets"]["rule_versions"], {})
        self.assertEqual(report["failure"]["code"], "DECISION_INPUT_NOT_READY")
        draft["input"] = sample
        preflight = self.client.post("/api/v1/decisions/input-readiness", headers=self.headers, json=draft)
        self.assertEqual(preflight.status_code, 200, preflight.text)
        self.assertTrue(preflight.json()["recovery_origin"]["verified"])
        self.assertTrue(preflight.json()["ready_for_execution_inputs"])
        execution = self.client.post("/api/v1/decisions", headers=self.headers, json=draft)
        self.assertEqual(execution.status_code, 200, execution.text)
        origin = execution.json()["trace"]["input"]["recovery_origin"]
        self.assertTrue(origin["verified"])
        self.assertTrue(origin["input_source_changed"])
        self.assertEqual(origin["job_evidence_hash"], job["evidence"]["evidence_hash"])
        self.assertEqual(origin, preflight.json()["recovery_origin"])
        self.assertEqual(self.client.get(f"/api/v1/decision-jobs/{job['id']}", headers=self.headers).json(), job)

    def test_successful_item_evidence_is_read_only_and_available_to_auditors(self):
        job, _ = self._job_with_failed_input()
        writes = []
        def capture(connection, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)
        event.listen(database.engine, "before_cursor_execute", capture)
        try:
            response = self.client.get(f"/api/v1/decision-jobs/{job['id']}/results/0/evidence", headers={"Authorization": "Bearer dev-auditor"})
        finally:
            event.remove(database.engine, "before_cursor_execute", capture)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(writes, [])
        evidence = response.json()
        binding = evidence["binding"]
        self.assertTrue(binding["verified"] and binding["read_only"])
        self.assertEqual(binding["execution_origin"], "executed_from_batch_snapshot")
        self.assertEqual(binding["job_evidence_hash"], job["evidence"]["evidence_hash"])
        self.assertEqual(evidence["execution"]["evidence"]["evidence_hash"], job["results"][0]["evidence_hash"])
        self.assertEqual(binding["binding_hash"], content_hash({key: value for key, value in binding.items() if key != "binding_hash"}))
        self.assertEqual(self.client.get(f"/api/v1/decision-jobs/{job['id']}", headers=self.headers).json(), job)

    def test_successful_item_evidence_normalizes_timezones_without_ignoring_tampering(self):
        from backend.decision_job_evidence import successful_item_evidence

        job, _ = self._job_with_failed_input()
        with database.SessionLocal() as session:
            record = session.get(DecisionJobRecord, job["id"])
            completed = record.completed_at.replace(tzinfo=timezone.utc)
            with session.no_autoflush:
                for offset in (8, -5):
                    with self.subTest(offset=offset):
                        record.completed_at = completed.astimezone(timezone(timedelta(hours=offset)))
                        evidence = successful_item_evidence(session, record.tenant_id, record.id, 0)
                        self.assertTrue(evidence["binding"]["verified"])
                record.completed_at += timedelta(seconds=1)
                with self.assertRaises(DecisionApiError) as caught:
                    successful_item_evidence(session, record.tenant_id, record.id, 0)
                self.assertEqual(caught.exception.code, "DECISION_JOB_EVIDENCE_INTEGRITY_FAILED")
            session.rollback()

    def test_batch_preflight_is_read_only_preserves_partial_diagnostics_and_does_not_reserve_key(self):
        contract = self.client.get("/api/v1/decisions/contract", headers=self.headers).json()
        self.assertEqual(contract["batch_input_readiness"]["max_items"], 100)
        self.assertFalse(contract["batch_input_readiness"]["freezes_assets"])
        sample = self.client.get("/api/v1/decisions/sandbox", headers=self.headers).json()["samples"][0]["input"]
        bad = deepcopy(self.item)
        bad.update(request_id="PREFLIGHT-BLOCKED", counterparty_id=None, input=deepcopy(sample))
        bad["input"]["external"].pop("dishonesty_count")
        missing = deepcopy(self.item)
        missing.update(request_id="PREFLIGHT-NOT-FOUND", counterparty_id="missing-private-subject")
        payload = {**deepcopy(self.payload), "requests": [self.item, bad, missing]}
        writes = []
        def capture(connection, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)
        event.listen(database.engine, "before_cursor_execute", capture)
        try:
            response = self.client.post("/api/v1/decision-jobs/input-readiness", headers=self.headers, json=payload)
        finally:
            event.remove(database.engine, "before_cursor_execute", capture)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(writes, [])
        report = response.json()
        self.assertEqual((report["total_count"], report["ready_count"], report["blocked_count"], report["error_count"]), (3, 1, 1, 1))
        self.assertEqual([row["status"] for row in report["items"]], ["ready_with_diagnostics", "blocked", "error"])
        self.assertFalse(report["ready_for_execution_inputs"])
        self.assertEqual(report["items"][1]["report"]["readiness"]["blocking_fields"], ["external.dishonesty_count"])
        self.assertEqual(report["items"][2]["error"]["code"], "DECISION_INPUT_INVALID")
        single = self.client.post("/api/v1/decisions/input-readiness", headers=self.headers, json=self.item)
        self.assertEqual(report["items"][0]["report"], single.json())
        self.assertEqual(report["readiness_hash"], content_hash({key: value for key, value in report.items() if key != "readiness_hash"}))
        self.assertEqual(self.client.get("/api/v1/decision-jobs", headers=self.headers).json(), [])
        self.assertEqual(self.create(payload).status_code, 202)

    def test_batch_preflight_validates_contract_permissions_and_tenant_scoped_inputs(self):
        path = "/api/v1/decision-jobs/input-readiness"
        for token in ("dev-auditor", "dev-client"):
            response = self.client.post(path, headers={"Authorization": f"Bearer {token}"}, json=self.payload)
            self.assertEqual(response.status_code, 403, response.text)
        self.assertEqual(self.client.post(path, json=self.payload).status_code, 401)
        for requests in ([], [self.item, self.item], [{**self.item, "request_id": f"PRE-{index:04d}"} for index in range(101)]):
            response = self.client.post(path, headers=self.headers, json={**self.payload, "requests": requests})
            self.assertEqual(response.status_code, 422, response.text)
        with database.SessionLocal() as session:
            alternate = session.scalar(select(CounterpartyRecord).where(CounterpartyRecord.tenant_id == "tenant-demo-alt", CounterpartyRecord.counterparty_id == self.item["counterparty_id"]))
            original = deepcopy(alternate.external_json)
            data = deepcopy(original)
            data.pop("dishonesty_count")
            alternate.external_json = data
            session.commit()
        try:
            main = self.client.post(path, headers=self.headers, json=self.payload)
            other = self.client.post(path, headers={"Authorization": "Bearer dev-integration-alt"}, json=self.payload)
            self.assertEqual(main.json()["ready_count"], 1, main.text)
            self.assertEqual(other.json()["tenant_id"], "tenant-demo-alt")
            self.assertEqual(other.json()["blocked_count"], 1, other.text)
            self.assertEqual(other.json()["items"][0]["report"]["readiness"]["blocking_fields"], ["external.dishonesty_count"])
        finally:
            with database.SessionLocal() as session:
                alternate = session.scalar(select(CounterpartyRecord).where(CounterpartyRecord.tenant_id == "tenant-demo-alt", CounterpartyRecord.counterparty_id == self.item["counterparty_id"]))
                alternate.external_json = original
                session.commit()

    def test_batch_preflight_enforces_current_quality_gate_without_treating_diagnostics_as_rejection(self):
        path = "/api/v1/decision-jobs/input-readiness"
        initial = self.client.post(path, headers=self.headers, json=self.payload)
        self.assertTrue(initial.json()["ready_for_execution_inputs"], initial.text)
        with database.SessionLocal() as session:
            tenant = session.get(TenantRecord, "tenant-demo-hengxin")
            original = (deepcopy(tenant.decision_input_policy_json), tenant.decision_input_policy_hash)
            tenant.decision_input_policy_json = {**DEFAULT_POLICY, "default_mode": "required"}
            tenant.decision_input_policy_hash = decision_input_policy_hash(tenant.decision_input_policy_json)
            session.commit()
        try:
            response = self.client.post(path, headers=self.headers, json=self.payload)
            self.assertEqual(response.status_code, 200, response.text)
            item = response.json()["items"][0]
            self.assertEqual(item["status"], "blocked")
            self.assertTrue(item["report"]["readiness"]["ready_for_scoring"])
            self.assertEqual(item["report"]["quality_gate"]["error"]["code"], "DECISION_INPUT_QUALITY_REQUIRED")
        finally:
            with database.SessionLocal() as session:
                tenant = session.get(TenantRecord, "tenant-demo-hengxin")
                tenant.decision_input_policy_json, tenant.decision_input_policy_hash = original
                session.commit()

    def test_successful_item_evidence_rejects_cross_tenant_failure_and_unfinished_job(self):
        created = self.create()
        path = f"/api/v1/decision-jobs/{created.json()['id']}/results/0/evidence"
        self.assertEqual(self.client.get(path, headers=self.headers).status_code, 409)
        self.client.post(f"/api/v1/decision-jobs/{created.json()['id']}/run", headers=self.headers)
        self.assertEqual(self.client.get(path, headers={"Authorization": "Bearer dev-integration-alt"}).status_code, 404)
        self.assertEqual(self.client.get(path, headers={"Authorization": "Bearer dev-client"}).status_code, 403)
        self.assertEqual(self.client.get(path).status_code, 401)
        missing = path.replace("/results/0/", "/results/99/")
        self.assertEqual(self.client.get(missing, headers=self.headers).status_code, 404)

    def test_successful_item_evidence_rejects_tampered_batch_and_execution_content(self):
        job, _ = self._job_with_failed_input()
        path = f"/api/v1/decision-jobs/{job['id']}/results/0/evidence"
        self.assertEqual(self.client.get(path.replace("/results/0/", "/results/1/"), headers=self.headers).status_code, 404)
        for model, field in ((DecisionJobRecord, "request_json"), (DecisionJobRecord, "asset_snapshot_json"),
                             (DecisionJobRecord, "results_json"), (DecisionJobRecord, "evidence_hash"),
                             (DecisionExecutionRecord, "normalized_input_json"), (DecisionExecutionRecord, "request_json"),
                             (DecisionExecutionRecord, "asset_snapshot_json"), (DecisionExecutionRecord, "result_json"),
                             (DecisionExecutionRecord, "trace_json"), (DecisionExecutionRecord, "evidence_hash")):
            with self.subTest(model=model.__name__, field=field):
                with database.SessionLocal() as session:
                    record = session.get(model, job["id"]) if model is DecisionJobRecord else session.scalar(select(model).where(model.request_id == self.item["request_id"]))
                    record_id = record.id
                    original = deepcopy(getattr(record, field))
                    altered = deepcopy(original)
                    if isinstance(altered, dict):
                        altered["tampered"] = True
                    elif isinstance(altered, list):
                        altered[0]["rating"] = "CHANGED"
                    else:
                        altered = "0" * 64
                    setattr(record, field, altered)
                    session.commit()
                denied = self.client.get(path, headers=self.headers)
                self.assertEqual(denied.status_code, 409, denied.text)
                self.assertEqual(denied.json()["error"]["code"], "DECISION_JOB_EVIDENCE_INTEGRITY_FAILED")
                with database.SessionLocal() as session:
                    setattr(session.get(model, record_id), field, original)
                    session.commit()

    def test_successful_item_evidence_preserves_first_execution_for_idempotent_items(self):
        original = self.client.post("/api/v1/decisions", headers=self.headers, json=self.item)
        self.assertEqual(original.status_code, 200, original.text)
        job = self.create().json()
        # Queue evidence can legitimately differ from the first execution; an
        # idempotent item must retain that first execution instead of pretending
        # it consumed the new snapshot.
        with database.SessionLocal() as session:
            queued = session.get(DecisionJobRecord, job["id"])
            snapshot = deepcopy(queued.asset_snapshot_json)
            snapshot["items"][0]["assets"]["test_new_snapshot_marker"] = True
            queued.asset_snapshot_json = snapshot
            queued.assets_hash = content_hash(snapshot)
            # Keep the new queue-journal fixture coherent with this deliberately
            # different queue snapshot; the reused execution remains unchanged.
            session.get(DecisionJobItemRecord, (job["id"], 0)).assets_hash = content_hash(snapshot["items"][0]["assets"])
            session.commit()
        completed = self.client.post(f"/api/v1/decision-jobs/{job['id']}/run", headers=self.headers)
        self.assertTrue(completed.json()["results"][0]["idempotent"])
        response = self.client.get(f"/api/v1/decision-jobs/{job['id']}/results/0/evidence", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["binding"]["execution_origin"], "reused_idempotent_execution")
        self.assertEqual(response.json()["execution"]["evidence"], original.json()["evidence"])

    def test_successful_item_evidence_checks_summary_linkage_even_when_batch_resealed(self):
        from datetime import timezone
        job, _ = self._job_with_failed_input()
        with database.SessionLocal() as session:
            record = session.get(DecisionJobRecord, job["id"])
            results = deepcopy(record.results_json)
            results[0]["total_score"] = -999
            record.results_json = results
            record.result_hash = content_hash({"results": results, "failures": record.failures_json})
            completed = record.completed_at.replace(tzinfo=timezone.utc)
            record.evidence_hash = content_hash({"job_id": record.id, "request_hash": record.request_hash,
                                                "assets_hash": record.assets_hash, "result_hash": record.result_hash,
                                                "completed_at": completed.isoformat()})
            session.commit()
        response = self.client.get(f"/api/v1/decision-jobs/{job['id']}/results/0/evidence", headers=self.headers)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["error"]["code"], "DECISION_JOB_EVIDENCE_INTEGRITY_FAILED")

    def test_recovery_rejects_successful_items_cross_tenant_and_forged_origin(self):
        job, _ = self._job_with_failed_input()
        path = f"/api/v1/decision-jobs/{job['id']}/failures"
        self.assertEqual(self.client.get(f"{path}/0/draft", headers=self.headers).status_code, 404)
        self.assertEqual(self.client.get(f"{path}/1/draft", headers={"Authorization": "Bearer dev-integration-alt"}).status_code, 404)
        self.assertEqual(self.client.get(f"{path}/1/draft", headers={"Authorization": "Bearer dev-auditor"}).status_code, 403)
        draft = self.client.get(f"{path}/1/draft", headers=self.headers).json()["draft"]
        for field, value in (("request_id", "OTHER-REQUEST"), ("job_evidence_hash", "0" * 64), ("item_index", True)):
            changed = deepcopy(draft)
            changed["metadata"]["recovery_origin"][field] = value
            blocked = self.client.post("/api/v1/decisions", headers=self.headers, json=changed)
            self.assertEqual(blocked.status_code, 422, blocked.text)
            self.assertEqual(blocked.json()["error"]["code"], "DECISION_RECOVERY_ORIGIN_INVALID")
        changed = deepcopy(draft)
        changed["request_id"] = changed["metadata"]["recovery_origin"]["request_id"]
        self.assertEqual(self.client.post("/api/v1/decisions", headers=self.headers, json=changed).status_code, 422)
        hidden = self.client.post("/api/v1/decisions/input-readiness", headers={"Authorization": "Bearer dev-integration-alt"}, json=draft)
        self.assertEqual(hidden.status_code, 404, hidden.text)

    def test_recovery_draft_rejects_tampered_source_request_or_failure_evidence(self):
        job, _ = self._job_with_failed_input()
        path = f"/api/v1/decision-jobs/{job['id']}/failures/1/draft"
        for field in ("request_json", "failures_json"):
            with database.SessionLocal() as session:
                record = session.get(DecisionJobRecord, job["id"])
                original = deepcopy(getattr(record, field))
                altered = deepcopy(original)
                if field == "request_json":
                    altered["requests"][1]["input"]["name"] = "篡改的原始企业"
                else:
                    altered[0]["code"] = "CHANGED"
                setattr(record, field, altered)
                session.commit()
            response = self.client.get(path, headers=self.headers)
            self.assertEqual(response.status_code, 409, response.text)
            self.assertEqual(response.json()["error"]["code"], "DECISION_RECOVERY_INTEGRITY_FAILED")
            with database.SessionLocal() as session:
                setattr(session.get(DecisionJobRecord, job["id"]), field, original)
                session.commit()

    def test_recovery_does_not_bypass_current_platform_quality_gate(self):
        job, sample = self._job_with_failed_input()
        draft = self.client.get(f"/api/v1/decision-jobs/{job['id']}/failures/1/draft", headers=self.headers).json()["draft"]
        draft["input"] = sample
        draft["input_evidence"]["require_quality_evidence"] = False
        with database.SessionLocal() as session:
            tenant = session.get(TenantRecord, "tenant-demo-hengxin")
            old_policy, old_hash, old_version = deepcopy(tenant.decision_input_policy_json), tenant.decision_input_policy_hash, tenant.decision_input_policy_version
            policy = deepcopy(DEFAULT_POLICY)
            policy["default_mode"] = "required"
            policy["scenario_modes"] = {}
            tenant.decision_input_policy_json = policy
            tenant.decision_input_policy_hash = decision_input_policy_hash(policy)
            tenant.decision_input_policy_version += 1
            session.commit()
        try:
            preflight = self.client.post("/api/v1/decisions/input-readiness", headers=self.headers, json=draft)
            self.assertEqual(preflight.status_code, 200, preflight.text)
            self.assertFalse(preflight.json()["quality_gate"]["ready"])
            denied = self.client.post("/api/v1/decisions", headers=self.headers, json=draft)
            self.assertEqual(denied.status_code, 422, denied.text)
            self.assertEqual(denied.json()["error"]["code"], "DECISION_INPUT_QUALITY_REQUIRED")
        finally:
            with database.SessionLocal() as session:
                tenant = session.get(TenantRecord, "tenant-demo-hengxin")
                tenant.decision_input_policy_json, tenant.decision_input_policy_hash, tenant.decision_input_policy_version = old_policy, old_hash, old_version
                session.commit()

    def test_job_idempotency_and_conflict(self) -> None:
        first = self.create()
        second = self.create()
        self.assertEqual(first.status_code, 202, first.text)
        self.assertFalse(first.json()["idempotent"])
        self.assertTrue(second.json()["idempotent"])
        self.assertEqual(first.json()["id"], second.json()["id"])

        changed = deepcopy(self.payload)
        changed["requests"][0]["metadata"]["scenario"] = "credit_limit"
        conflict = self.create(changed)
        self.assertEqual(conflict.status_code, 409, conflict.text)
        self.assertEqual(conflict.json()["error"]["code"], "IDEMPOTENCY_CONFLICT")

    def test_same_job_key_and_records_are_isolated_between_tenants(self) -> None:
        primary = self.create()
        self.assertEqual(primary.status_code, 202, primary.text)

        alternate_headers = {"Authorization": "Bearer dev-integration-alt"}
        hidden = self.client.get(
            f"/api/v1/decision-jobs/{primary.json()['id']}",
            headers=alternate_headers,
        )
        self.assertEqual(hidden.status_code, 404, hidden.text)

        alternate = self.client.post(
            "/api/v1/decision-jobs",
            json=self.payload,
            headers=alternate_headers,
        )
        self.assertEqual(alternate.status_code, 202, alternate.text)
        self.assertEqual(alternate.json()["tenant_id"], "tenant-demo-alt")
        self.assertNotEqual(primary.json()["id"], alternate.json()["id"])

        listed = self.client.get("/api/v1/decision-jobs", headers=alternate_headers)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual([item["id"] for item in listed.json()], [alternate.json()["id"]])

    def test_rejects_duplicate_request_ids_before_queueing(self) -> None:
        duplicate = deepcopy(self.item)
        payload = deepcopy(self.payload)
        payload["requests"].append(duplicate)
        response = self.create(payload)
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(response.json()["error"]["code"], "DECISION_JOB_REQUEST_INVALID")

    def test_runs_partial_failure_without_losing_success_and_exports_csv(self) -> None:
        payload = deepcopy(self.payload)
        invalid = deepcopy(self.item)
        invalid["request_id"] = "ERP-BATCH-ITEM-002"
        invalid["counterparty_id"] = "not-found"
        payload["requests"].append(invalid)
        created = self.create(payload).json()

        response = self.client.post(f"/api/v1/decision-jobs/{created['id']}/run", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        job = response.json()
        self.assertEqual(job["status"], "completed_with_errors")
        self.assertEqual((job["succeeded_count"], job["failed_count"]), (1, 1))
        self.assertEqual(job["results"][0]["index"], 0)
        self.assertEqual(job["failures"][0]["index"], 1)
        self.assertEqual(len(job["evidence"]["evidence_hash"]), 64)

        downloaded = self.client.get(f"/api/v1/decision-jobs/{created['id']}/results.csv", headers=self.headers)
        self.assertEqual(downloaded.status_code, 200, downloaded.text)
        rows = list(csv.DictReader(io.StringIO(downloaded.content.decode("utf-8-sig"))))
        self.assertEqual([row["outcome"] for row in rows], ["success", "failed"])
        self.assertEqual(rows[1]["error_code"], "DECISION_INPUT_INVALID")

    def test_webhook_signature_can_be_recomputed_and_503_retries(self) -> None:
        job = self.create().json()
        self.client.post(f"/api/v1/decision-jobs/{job['id']}/run", headers=self.headers)
        delivery = self.client.get(f"/api/v1/decision-jobs/{job['id']}/webhooks", headers=self.headers).json()[0]
        self.assertEqual(delivery["status"], "retry_scheduled")
        self.assertEqual(delivery["last_status_code"], 503)
        self.assertIsNotNone(delivery["next_attempt_at"])
        canonical = json.dumps(delivery["payload"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        expected = hmac.new(
            b"sandbox-integration-secret",
            f"{delivery['signature_timestamp']}.{canonical}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        self.assertEqual(delivery["signature"], expected)

        retried = self.client.post(f"/api/v1/decision-webhooks/{delivery['id']}/retry", headers=self.headers)
        self.assertEqual(retried.status_code, 200, retried.text)
        self.assertEqual(retried.json()["status"], "delivered")
        self.assertEqual([row["status_code"] for row in retried.json()["history"]], [503, 200])

    def test_dead_letter_manual_redelivery_preserves_history(self) -> None:
        payload = deepcopy(self.payload)
        payload["callback"]["max_attempts"] = 1
        job = self.create(payload).json()
        self.client.post(f"/api/v1/decision-jobs/{job['id']}/run", headers=self.headers)
        delivery = self.client.get(f"/api/v1/decision-jobs/{job['id']}/webhooks", headers=self.headers).json()[0]
        self.assertEqual(delivery["status"], "dead_letter")

        redelivered = self.client.post(f"/api/v1/decision-webhooks/{delivery['id']}/redeliver", headers=self.headers)
        self.assertEqual(redelivered.status_code, 200, redelivered.text)
        body = redelivered.json()
        self.assertEqual(body["status"], "delivered")
        self.assertEqual(body["manual_redelivery_count"], 1)
        self.assertEqual(len(body["history"]), 2)
        self.assertTrue(body["history"][1]["manual"])

    def test_field_mapping_preview_handles_enum_multiplier_default_and_errors(self) -> None:
        payload = {
            "source": {"vendorNo": "V-100", "vendorName": "示例供应商", "vendorType": "SUP", "amountWan": 82.5},
            "mappings": [
                {"source_field": "vendorNo", "target_path": "id", "required": True},
                {"source_field": "vendorName", "target_path": "name", "required": True},
                {"source_field": "vendorType", "target_path": "counterparty_type", "enum_mapping": {"SUP": "supplier", "CUS": "customer"}, "required": True},
                {"source_field": "amountWan", "target_path": "requested_limit", "multiplier": 10000},
                {"source_field": "missing", "target_path": "internal.cooperation_years", "default_value": 0},
            ],
        }
        response = self.client.post("/api/v1/decisions/field-mapping/preview", json=payload, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["status"], "ready")
        self.assertEqual(body["normalized_input"]["counterparty_type"], "supplier")
        self.assertEqual(body["normalized_input"]["requested_limit"], 825000)
        self.assertEqual(body["coverage"]["coverage_rate"], 1)

        payload["source"]["vendorType"] = "UNKNOWN"
        blocked = self.client.post("/api/v1/decisions/field-mapping/preview", json=payload, headers=self.headers).json()
        self.assertEqual(blocked["status"], "blocked")
        self.assertIn("counterparty_type", blocked["missing_required"])
        self.assertEqual(blocked["errors"][0]["code"], "ENUM_VALUE_UNMAPPED")

    def test_permissions_and_client_profile_do_not_expose_secret(self) -> None:
        profile = self.client.get("/api/v1/decisions/client-profile", headers=self.headers)
        self.assertEqual(profile.status_code, 200, profile.text)
        self.assertEqual(profile.json()["tenant_name"], "恒信演示租户")
        self.assertEqual(profile.json()["deployment_mode"], "saas")
        self.assertEqual(profile.json()["qps_limit"], 20)
        self.assertFalse(profile.json()["production_secret_exposed"])
        self.assertNotIn("secret", profile.json())
        forbidden = self.client.post("/api/v1/decision-jobs", json=self.payload, headers={"Authorization": "Bearer dev-auditor"})
        self.assertEqual(forbidden.status_code, 403, forbidden.text)

        with database.SessionLocal() as session:
            job = session.scalars(select(DecisionJobRecord)).first()
            if job:
                self.assertNotIn("sandbox-integration-secret", json.dumps(job.request_json))
            delivery = session.scalars(select(DecisionWebhookDeliveryRecord)).first()
            if delivery:
                self.assertNotIn("sandbox-integration-secret", json.dumps(delivery.payload_json))

    def test_daily_quota_uses_half_open_utc_day(self) -> None:
        created = self.create()
        self.assertEqual(created.status_code, 202, created.text)
        start = datetime(2026, 11, 4, tzinfo=timezone.utc)
        profile = {"tenant_id": "tenant-demo-hengxin", "concurrent_job_limit": 3, "daily_item_quota": 2}
        with database.SessionLocal() as session:
            job = session.get(DecisionJobRecord, created.json()["id"])
            job.total_count = 2
            job.status = "completed"
            for timestamp, counted in (
                (start - timedelta(microseconds=1), False),
                (start, True),
                (start + timedelta(days=1, microseconds=-1), True),
                (start + timedelta(days=1), False),
            ):
                with self.subTest(timestamp=timestamp):
                    job.created_at = timestamp
                    session.commit()
                    with patch("backend.decision_jobs.datetime") as clock:
                        clock.now.return_value = start + timedelta(hours=12)
                        if counted:
                            with self.assertRaises(DecisionApiError) as caught:
                                DecisionJobRepository(session)._check_capacity(profile, 1)
                            self.assertEqual(caught.exception.details["used"], 2)
                        else:
                            DecisionJobRepository(session)._check_capacity(profile, 1)

    def test_qps_concurrency_and_daily_quotas_return_retry_header(self) -> None:
        with database.SessionLocal() as session:
            profile = session.scalars(
                select(ApiClientRecord).where(
                    ApiClientRecord.tenant_id == "tenant-demo-hengxin",
                    ApiClientRecord.client_id == "erp-integration-sandbox",
                )
            ).one()
            original = (profile.qps_limit, profile.concurrent_job_limit, profile.daily_item_quota)
        try:
            with database.SessionLocal() as session:
                profile = session.get(ApiClientRecord, profile.id)
                profile.qps_limit = 1
                session.commit()
            self.assertEqual(self.create().status_code, 202)
            other = deepcopy(self.payload)
            other["job_key"] = "ERP-BATCH-QUOTA-QPS"
            qps = self.create(other)
            self.assertEqual(qps.status_code, 429, qps.text)
            self.assertEqual(qps.json()["error"]["details"]["limit_type"], "qps")
            self.assertEqual(qps.headers["Retry-After"], "1")

            job_rate_limiter.clear()
            with database.SessionLocal() as session:
                profile = session.get(ApiClientRecord, profile.id)
                profile.qps_limit = 20
                profile.concurrent_job_limit = 1
                queued = session.scalars(select(DecisionJobRecord)).one()
                queued.status = "running"
                session.commit()
            concurrent = self.create(other)
            self.assertEqual(concurrent.status_code, 429, concurrent.text)
            self.assertEqual(concurrent.json()["error"]["details"]["limit_type"], "concurrent_jobs")

            with database.SessionLocal() as session:
                running = session.scalars(select(DecisionJobRecord)).one()
                running.status = "completed"
                session.commit()
            job_rate_limiter.clear()
            with database.SessionLocal() as session:
                profile = session.get(ApiClientRecord, profile.id)
                profile.concurrent_job_limit = 3
                profile.daily_item_quota = 1
                session.commit()
            daily = self.create(other)
            self.assertEqual(daily.status_code, 429, daily.text)
            self.assertEqual(daily.json()["error"]["details"]["limit_type"], "daily_items")
        finally:
            with database.SessionLocal() as session:
                profile = session.get(ApiClientRecord, profile.id)
                profile.qps_limit, profile.concurrent_job_limit, profile.daily_item_quota = original
                session.commit()
            job_rate_limiter.clear()


if __name__ == "__main__":
    unittest.main()
