"""PostgreSQL-only credit workflow, concurrency, migration and restore regression.

The module is deliberately opt-in so a developer cannot accidentally mutate a
shared PostgreSQL database by running the default test command.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import re
import subprocess
import sys
import time
import unittest
from uuid import uuid4
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from threading import Barrier, Event

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, inspect, select, text
from sqlalchemy.engine import make_url


if os.getenv("RUN_POSTGRES_TESTS") != "1":
    pytest.skip("PostgreSQL business regression is opt-in", allow_module_level=True)
if make_url(os.getenv("DATABASE_URL", "sqlite:///:memory:")).get_backend_name() != "postgresql":
    pytest.skip("DATABASE_URL must target PostgreSQL", allow_module_level=True)

import backend.database as database
from backend.db_models import ApprovalCaseRecord, AuditEventRecord, CreditFacilityRecord, CreditReportRecord, CreditUsageRecord, DecisionExecutionRecord, DecisionVarianceRecord, DocumentRecord, FacilityAlertRecord, FacilityControlConditionRecord, FacilityControlExtensionRecord, ModelChangeRecord, ModelSnapshotRecord, ModelValidationReportIssuanceRecord, NotificationRecord, RatingRunRecord, RiskEventRecord, SupervisedValidationAttachmentRecord
from backend.main import app
from backend.repository import AuditRepository, ConcurrentUpdateError, CreditFacilityRepository, audit_event_hash, clear_persistent_data
from backend.storage import LocalObjectStorage
from scripts.seed_counterparties import seed_development_counterparties
from scripts.seed_indicators import seed_from_pool_json
from scripts.seed_rule_center import seed_all
from backend.tenant_registry import seed_development_tenant_registry
from tests.test_golden_path import CorporateCreditGoldenPathScenario


@pytest.fixture(autouse=True)
def seeded_database():
    with database.SessionLocal() as session:
        clear_persistent_data(session)
        seed_development_tenant_registry(session)
        seed_development_counterparties(session)
        seed_from_pool_json(session)
        seed_all(session=session)
    yield
    with database.SessionLocal() as session:
        clear_persistent_data(session)


class PostgresCorporateCreditGoldenPathTest(CorporateCreditGoldenPathScenario, unittest.TestCase):
    def setUp(self) -> None:
        self.assertEqual(database.engine.dialect.name, "postgresql")
        super().setUp()


def _run_postgres_document_api_scenario(method):
    from tests.test_api import ApiTest
    expected_engine = database.engine

    class PostgresDocumentScenario(ApiTest):
        def setUp(self):
            super().setUp()
            self.assertIs(database.engine, expected_engine)
            self.assertEqual(database.engine.dialect.name, "postgresql")

    # TestCase.run uses setUp/tearDown without the class-level SQLite fixture.
    scenario = PostgresDocumentScenario(method)
    outcome = unittest.TestResult()
    scenario.run(outcome)
    assert outcome.testsRun == 1 and not outcome.skipped and not outcome.expectedFailures
    if not outcome.wasSuccessful():
        for _, details in outcome.errors + outcome.failures:
            print(details)
    assert outcome.wasSuccessful(), "PostgreSQL document scenario failed; inspect controlled test diagnostics"
    assert database.engine is expected_engine


def test_postgres_document_gate_preview_scope_and_read_only():
    _run_postgres_document_api_scenario("test_approval_document_preview_is_scoped_read_only_and_not_authorization")


def test_postgres_document_correction_blocks_old_verified_versions():
    _run_postgres_document_api_scenario("test_open_correction_blocks_old_verified_documents_in_preview_and_submit")


def test_postgres_document_replacement_closes_with_explicit_utc():
    _run_postgres_document_api_scenario("test_document_correction_replacement_version_chain_and_closure")


def _run_postgres_rating_analysis_scenario(method):
    from tests.test_tenant_runtime_assets import TenantRuntimeAssetIntegrationTest

    expected_engine = database.engine
    assert expected_engine.dialect.name == "postgresql"

    class PostgresRatingAnalysisScenario(TenantRuntimeAssetIntegrationTest):
        def setUp(self):
            self.assertIs(database.engine, expected_engine)
            self.assertEqual(database.engine.dialect.name, "postgresql")
            super().setUp()
            self.assertIs(database.engine, expected_engine)

    # Run the shared API assertions without invoking the class-level SQLite
    # fixture. The outer PostgreSQL fixture owns seeding and cleanup.
    scenario = PostgresRatingAnalysisScenario(method)
    outcome = unittest.TestResult()
    with TestClient(app) as client:
        scenario.client = client
        scenario.run(outcome)
    assert outcome.testsRun == 1 and not outcome.skipped and not outcome.expectedFailures
    if not outcome.wasSuccessful():
        for _, details in outcome.errors + outcome.failures:
            print(details)
    assert outcome.wasSuccessful(), "PostgreSQL rating analysis scenario failed; inspect controlled test diagnostics"
    assert database.engine is expected_engine
    assert database.engine.dialect.name == "postgresql"


def test_postgres_rating_analysis_override_and_read_only():
    _run_postgres_rating_analysis_scenario("test_rating_analysis_catalog_uses_override_and_separates_governance_baseline")


def test_postgres_rating_analysis_suspended_dependencies_and_safe_errors():
    _run_postgres_rating_analysis_scenario("test_rating_analysis_catalog_blocks_suspended_dependencies_and_never_copies_failure_details")


def test_postgres_rating_analysis_pinned_custom_model_without_baseline():
    _run_postgres_rating_analysis_scenario("test_rating_analysis_catalog_includes_fixed_custom_model_without_a_governance_baseline")


def test_postgres_rating_analysis_tenant_isolation_and_permissions():
    _run_postgres_rating_analysis_scenario("test_rating_analysis_catalog_excludes_other_tenant_bindings_and_enforces_permissions")


def test_postgres_scorecard_pins_keep_frozen_single_and_batch_explanations():
    from tests.test_model_scorecard_binding import TestModelScorecardBindingApi

    assert database.engine.dialect.name == "postgresql"
    # Run the same governed API scenario against this module's migrated DB.
    # TestCase.run deliberately does not call the SQLite setUpClass helper.
    expected_engine = database.engine

    class PostgresScorecardScenario(TestModelScorecardBindingApi):
        def setUp(self):
            super().setUp()
            self.assertIs(database.engine, expected_engine)
            self.assertEqual(database.engine.dialect.name, "postgresql")

    scenario = PostgresScorecardScenario("test_declared_custom_input_full_governance_supplement_and_decision_chain")
    outcome = unittest.TestResult()
    with TestClient(app) as client:
        scenario.client = client
        scenario.run(outcome)
    assert outcome.testsRun == 1 and not outcome.skipped and not outcome.expectedFailures
    if not outcome.wasSuccessful():
        for _, details in outcome.errors + outcome.failures:
            print(details)
    assert outcome.wasSuccessful(), "PostgreSQL scorecard scenario failed; inspect controlled test diagnostics"


def test_postgres_supplier_replay_to_approval_reference(tmp_path, monkeypatch):
    from backend.db_models import ModelReleaseRecord, RuleCenterReplayComparisonRun
    from backend.dependencies import get_object_storage
    from scripts.bootstrap_sales_demo import verify_tenant_api

    engine = database.engine
    assert engine.dialect.name == "postgresql"
    storage = LocalObjectStorage(tmp_path / "synthetic-objects")
    monkeypatch.setitem(app.dependency_overrides, get_object_storage, lambda: storage)
    first = verify_tenant_api()
    repeated = verify_tenant_api()
    assert database.engine is engine

    comparison, approval = first["challenger_demo"], first["approval_demo"]
    assert comparison == repeated["challenger_demo"]
    assert approval == repeated["approval_demo"]
    assert (comparison["sample_count"], comparison["evidence_level"], comparison["gate_status"]) == (3, "unlabeled", "blocked")
    assert comparison["candidate_status"] == "draft"
    pair = comparison["examples"][approval["counterparty_id"]]
    assert (pair["champion"]["admission"], pair["challenger"]["admission"]) == ("人工复核", "禁入")
    assert pair["challenger"]["business_score"] == 446.67
    assert (pair["challenger"]["suggested_limit"], pair["challenger"]["suggested_term_days"]) == (0, 0)
    source = first["decisions"]["review"]
    assert approval["uses_replay_sample"] and approval["source_verified_by_approver"]
    assert approval["source_request_id"] == source["request_id"]
    assert approval["source_evidence_hash"] == source["evidence_hash"]
    assert approval["source_model_version"] == comparison["champion_version"]
    assert approval["source_final_admission"] == "manual_review"
    assert approval["current_stage"] == "final_strategy" and approval["pending_signoffs"] > 0
    assert not approval["facility_created"]
    with database.SessionLocal() as session:
        for model, expected in (
            (RuleCenterReplayComparisonRun, 1), (ApprovalCaseRecord, 1), (ModelReleaseRecord, 0), (CreditFacilityRecord, 0),
        ):
            assert session.scalar(select(func.count()).select_from(model)) == expected


def _run_postgres_batch_scenario(method):
    from tests.test_decision_jobs import DecisionJobApiTest

    expected_engine = database.engine
    assert expected_engine.dialect.name == "postgresql"

    class PostgresBatchClaimScenario(DecisionJobApiTest):
        def setUp(self):
            self.assertIs(database.engine, expected_engine)
            super().setUp()
            self.assertIs(database.engine, expected_engine)

    # Use the shared real API/ORM assertions; never invoke SQLite setUpClass.
    scenario = PostgresBatchClaimScenario(method)
    outcome = unittest.TestResult()
    with TestClient(app) as client:
        scenario.client = client
        scenario.run(outcome)
    assert outcome.testsRun == 1 and not outcome.skipped and not outcome.expectedFailures
    if not outcome.wasSuccessful():
        for _, details in outcome.errors + outcome.failures:
            print(details)
    assert outcome.wasSuccessful(), "PostgreSQL batch claim scenario failed; inspect controlled test diagnostics"
    assert database.engine is expected_engine


def test_postgres_recover_pending_preserves_mixed_evidence():
    _run_postgres_batch_scenario("test_recover_only_pending_and_preserve_original_mixed_evidence")


def test_postgres_recover_all_settled_only_finalizes():
    _run_postgres_batch_scenario("test_recover_all_settled_only_finalizes_without_executing_items")


def test_postgres_recover_rejects_active_stale_invalid():
    _run_postgres_batch_scenario("test_recovery_rejects_active_stale_and_invalid_requests_without_writes")


def test_postgres_recover_permission_tenant_readonly():
    _run_postgres_batch_scenario("test_recovery_permission_tenant_and_read_only_auditor")


def test_postgres_recover_policy_change_blocks_claim():
    _run_postgres_batch_scenario("test_recovery_changed_policy_blocks_before_claim_and_keeps_pending")


def test_postgres_recover_interruption_preserves_new_items():
    _run_postgres_batch_scenario("test_interrupted_recovery_keeps_newly_committed_items_for_next_generation")


def test_postgres_concurrent_public_recovery_has_one_winner():
    from tests.test_decision_jobs import DecisionJobApiTest
    from backend.decision_jobs import DecisionJobRepository
    scenario = DecisionJobApiTest()
    scenario.setUp()
    claimed, release = Event(), Event()
    original = DecisionJobRepository._execute_claimed
    def suspend_after_claim(repository, record, lease, *args):
        assert lease.generation == 2
        claimed.set()
        assert release.wait(10), "test did not release recovering worker"
        return original(repository, record, lease, *args)
    with TestClient(app) as client:
        scenario.client = client
        job_id = scenario.interrupted_mixed_job()
        scenario.expire_job_lease(job_id)
        path = f"/api/v1/decision-jobs/{job_id}/recover"
        body = {"expected_generation": 1, "reason": "已核对原任务与逐项证据，继续未结算项"}
        with ThreadPoolExecutor(max_workers=1) as pool:
            with patch.object(DecisionJobRepository, "_execute_claimed", suspend_after_claim):
                future = pool.submit(client.post, path, headers=scenario.headers, json=body)
                try:
                    assert claimed.wait(10), "first recovery did not claim"
                    loser = client.post(path, headers=scenario.headers, json=body)
                    assert loser.status_code == 409, loser.text
                    assert loser.json()["error"]["code"] == "DECISION_JOB_GENERATION_CONFLICT"
                finally:
                    release.set()
                winner = future.result(timeout=10)
        assert winner.status_code == 200, winner.text
        state = scenario.recovery_state(job_id)
        assert len([e for e in state["audit_events"] if e["event_type"] == "decision_job_execution_reclaimed"]) == 1
        assert len(state["decision_webhook_deliveries"]) == 1
        assert len(state["decision_executions"]) == 2


def test_postgres_reclaimed_batch_owner_cannot_execute():
    _run_postgres_batch_scenario("test_reclaimed_owner_cannot_execute_first_item")


def test_postgres_reclaimed_batch_owner_cannot_save_failure():
    _run_postgres_batch_scenario("test_reclaimed_owner_cannot_save_failure_after_execution_rollback")


def test_postgres_reclaimed_batch_owner_cannot_complete():
    _run_postgres_batch_scenario("test_reclaimed_owner_cannot_complete_after_committed_success")


def test_postgres_batch_expiry_rolls_back_item_transaction():
    _run_postgres_batch_scenario("test_expiry_at_item_commit_rolls_back_decision_and_journal")


def test_postgres_suspended_batch_worker_rejects_new_generation():
    from tests.test_decision_jobs import DecisionJobApiTest
    from backend.decision_job_ownership import guard_ownership
    scenario = DecisionJobApiTest()
    scenario.setUp()
    reached, release = Event(), Event()
    with TestClient(app) as client:
        scenario.client = client
        created = scenario.create()
        assert created.status_code == 202, created.text
        job_id = created.json()["id"]
        def suspended_guard(session, lease, **kwargs):
            reached.set()
            assert release.wait(10), "test did not release original worker"
            return guard_ownership(session, lease, **kwargs)
        with ThreadPoolExecutor(max_workers=1) as pool:
            with patch("backend.decision_jobs.guard_ownership", side_effect=suspended_guard):
                future = pool.submit(client.post, f"/api/v1/decision-jobs/{job_id}/run", headers=scenario.headers)
                try:
                    assert reached.wait(10), "worker never reached ownership guard"
                    lease = scenario.reclaim_expired_job(job_id)
                    assert lease.generation == 2
                finally:
                    release.set()
                response = future.result(timeout=10)
        assert response.status_code == 409, response.text
        assert response.json()["error"]["code"] == "DECISION_JOB_OWNERSHIP_LOST"
        scenario.assert_fenced_job(job_id, settled=False)


def test_postgres_batch_row_lock_blocks_reclaim_after_real_expiry():
    from tests.test_decision_jobs import DecisionJobApiTest
    from backend.db_models import DecisionJobRecord
    from backend.decision_job_ownership import ExecutionLease, database_now, guard_ownership, claim_expired_execution
    from backend.decision_api import DecisionApiError
    from backend.security import Principal
    scenario = DecisionJobApiTest()
    scenario.setUp()
    principal = Principal(subject="integration-demo", name="集成管理员", roles=("integration_admin",),
        permissions=frozenset({"decision_api:execute"}), tenant_id="tenant-demo-hengxin", client_id="erp-integration-sandbox")
    locked, release = Event(), Event()
    with TestClient(app) as client:
        scenario.client = client
        created = scenario.create()
        assert created.status_code == 202, created.text
        job_id = created.json()["id"]
        # Interrupt immediately after the committed initial claim.
        with patch("backend.decision_jobs.guard_ownership", side_effect=RuntimeError("controlled interruption")):
            assert client.post(f"/api/v1/decision-jobs/{job_id}/run", headers=scenario.headers).status_code == 500
        with database.SessionLocal() as session:
            job = session.get(DecisionJobRecord, job_id)
            deadline = database_now(session) + timedelta(seconds=2)
            job.execution_lease_expires_at = deadline
            lease = ExecutionLease(job_id, job.tenant_id, job.execution_token, job.execution_generation)
            session.commit()
        def hold_original_transaction():
            with database.SessionLocal() as session:
                try:
                    guard_ownership(session, lease)
                    locked.set()
                    assert release.wait(10), "test did not release row lock"
                finally:
                    session.rollback()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(hold_original_transaction)
            try:
                assert locked.wait(5), "original worker did not acquire row lock"
                with database.SessionLocal() as contender:
                    # Poll the actual database clock until the committed lease
                    # expires while the original transaction still holds its lock.
                    stop = time.monotonic() + 5
                    while database_now(contender) <= deadline:
                        assert time.monotonic() < stop, "database clock did not reach expiry"
                        Event().wait(0.05)
                    with pytest.raises(DecisionApiError) as caught:
                        claim_expired_execution(contender, job_id, principal)
                    assert caught.value.code == "DECISION_JOB_EXECUTION_BUSY"
            finally:
                release.set()
            future.result(timeout=5)
        # Once that transaction releases its lock, actual expired-lease claim works.
        with database.SessionLocal() as session:
            assert claim_expired_execution(session, job_id, principal).generation == 2
        scenario.assert_fenced_job(job_id, settled=False)


def test_postgres_stale_batch_run_claim_preserves_winner_evidence():
    _run_postgres_batch_scenario("test_stale_run_claim_returns_conflict_without_replacing_completed_evidence")


def test_postgres_all_failed_batch_replay_preserves_evidence_and_callback():
    _run_postgres_batch_scenario("test_all_failed_job_replay_keeps_original_failure_evidence_and_callback")


def test_postgres_batch_callback_failure_keeps_completion_atomic():
    _run_postgres_batch_scenario("test_callback_failure_rolls_back_completion_and_callback_but_keeps_committed_items")


def test_postgres_batch_item_journal_failure_rolls_back_decision():
    _run_postgres_batch_scenario("test_item_journal_failure_rolls_back_uncommitted_decision")


def test_postgres_failed_batch_item_survives_interruption():
    _run_postgres_batch_scenario("test_failed_item_journal_survives_interruption_before_next_item")


def test_postgres_batch_progress_is_read_only_scoped_and_verified():
    _run_postgres_batch_scenario("test_item_journal_is_read_only_scoped_and_rejects_tampering")


def test_postgres_queue_input_remains_fixed_after_profile_change():
    _run_postgres_batch_scenario("test_queue_input_stays_fixed_after_platform_profile_changes")


def test_postgres_queue_policy_change_preserves_quality_gate():
    _run_postgres_batch_scenario("test_queue_quality_policy_change_blocks_and_original_block_is_preserved")


def test_postgres_late_execution_rejects_different_input():
    _run_postgres_batch_scenario("test_late_execution_with_different_frozen_input_is_not_silently_reused")


def test_postgres_missing_or_tampered_input_does_not_claim_job():
    _run_postgres_batch_scenario("test_missing_or_tampered_queue_input_snapshot_does_not_claim_job")


def test_postgres_queue_verified_quality_is_frozen():
    _run_postgres_batch_scenario("test_verified_queue_quality_evidence_remains_bound_to_captured_profile")


def test_postgres_matching_late_execution_retains_original_evidence():
    _run_postgres_batch_scenario("test_matching_late_execution_reuses_original_evidence_without_recalculation")


def _complete_credit_workflow(storage_root):
    scenario = PostgresCorporateCreditGoldenPathTest("test_pinned_decision_to_approved_facility")
    scenario.storage_root = storage_root
    outcome = unittest.TestResult()
    scenario.run(outcome)
    assert outcome.testsRun == 1 and outcome.wasSuccessful(), "Source credit golden path failed"
    return scenario.completed_workflow


def _prepare_open_balance_renewal(storage_root, opening_ratio=Decimal("0.40")):
    scenario = PostgresCorporateCreditGoldenPathTest("test_renewal_transfers_current_balance_and_keeps_original_transaction_receipt")
    scenario.storage_root = storage_root
    try:
        scenario.setUp()
        return scenario.prepare_open_balance_renewal(opening_ratio)
    finally:
        scenario.doCleanups()


def _prepare_control_condition(storage_root, *, with_extension=False):
    scenario = PostgresCorporateCreditGoldenPathTest("test_renewal_immediately_opens_utilization_alert_and_keeps_risk_tasks")
    scenario.storage_root = storage_root
    outcome = unittest.TestResult()
    scenario.run(outcome)
    assert outcome.testsRun == 1 and outcome.wasSuccessful(), "Controlled renewal golden path failed"
    risk = {"Authorization": "Bearer dev-risk"}
    with TestClient(app) as client:
        facilities = client.get("/api/v1/credit-facilities", headers=risk).json()
        facility = next(row for row in facilities if row["status"] == "active" and row["pending_control_count"] == 2)
        facility_path = f"/api/v1/credit-facilities/{facility['id']}"
        detail = client.get(facility_path, headers=risk).json()
        condition = detail["control_conditions"][0]
        with database.SessionLocal() as session:
            session.get(FacilityControlConditionRecord, condition["id"]).due_at = datetime.now(timezone.utc) - timedelta(days=1)
            session.commit()
        scanned = client.post("/api/v1/credit-facilities/scan", headers=risk)
        assert scanned.status_code == 200, scanned.text
        path = facility_path + f"/control-conditions/{condition['id']}"
        condition = next(row for row in client.get(facility_path, headers=risk).json()["control_conditions"] if row["id"] == condition["id"])
        assert condition["linked_alert_id"] and condition["status"] == "pending"
        extension = None
        if with_extension:
            response = client.post(path + "/extensions", headers=risk, json={
                "expected_condition_version": condition["row_version"], "extension_days": 7,
                "reason": "合成延期申请，等待第三方核验文件回传"})
            assert response.status_code == 201, response.text
            extension = response.json()
            condition = next(row for row in client.get(facility_path, headers=risk).json()["control_conditions"] if row["id"] == condition["id"])
    return dict(path=path, facility_path=facility_path, facility=facility, condition=condition, extension=extension)


@pytest.mark.parametrize("scan_scope", ["tenant", "scheduler"])
@pytest.mark.parametrize("operation", ["repayment", "review", "renewal", "close"])
def test_postgres_stale_facility_scan_keeps_current_business_state(tmp_path, scan_scope, operation):
    risk = {"Authorization": "Bearer dev-risk"}
    if operation == "renewal":
        context = _prepare_open_balance_renewal(tmp_path / "facility-scan-objects", Decimal("0.90"))
        facility_id = context["source"]["id"]
    else:
        context = _complete_credit_workflow(tmp_path / "facility-scan-objects")
        facility_id = context["facility_id"]
    path = f"/api/v1/credit-facilities/{facility_id}"
    with TestClient(app) as client:
        current = client.get(path, headers=risk).json()
        if operation == "repayment":
            response = client.post(path + "/transactions", headers={"Authorization": "Bearer dev-manager"}, json={
                "transaction_ref": "SCAN-RACE-OPENING", "transaction_type": "drawdown",
                "amount": float((Decimal(str(current["approved_limit"])) * Decimal("0.95")).quantize(Decimal("0.01"))),
                "expected_row_version": current["row_version"], "reason": "合成扫描竞争前高使用率占用"})
            assert response.status_code == 200, response.text
        elif operation in {"review", "close"}:
            with database.SessionLocal() as session:
                facility = session.get(CreditFacilityRecord, facility_id)
                if operation == "review":
                    facility.next_review_at = datetime.now(timezone.utc) - timedelta(days=1)
                else:
                    facility.expires_at = datetime.now(timezone.utc) + timedelta(days=5)
                session.commit()
            if operation == "review":
                assert client.post("/api/v1/credit-facilities/scan", headers=risk).status_code == 200
        current = client.get(path, headers=risk).json()
        alert_type = "review_due" if operation == "review" else "expiring" if operation == "close" else "high_utilization"
        alert = next((row for row in client.get("/api/v1/credit-facilities/alerts", headers=risk).json()
                      if row["facility_id"] == facility_id and row["alert_type"] == alert_type), None)
        assert (alert is None) == (operation == "close")
    if operation == "repayment":
        operation_path, identity = path + "/transactions", {"Authorization": "Bearer dev-manager"}
        command = {"transaction_ref": "SCAN-RACE-REPAYMENT", "transaction_type": "repayment", "amount": current["used_limit"],
                   "expected_row_version": current["row_version"], "reason": "合成回款结清，旧扫描不应重开高使用率预警"}
    elif operation == "review":
        operation_path, identity = path + "/reviews", risk
        command = {"expected_row_version": current["row_version"], "rating": "AA", "next_review_days": 60,
                   "conclusion": "合成复评完成，旧扫描不应重开原复评逾期"}
    elif operation == "close":
        operation_path, identity = path + "/controls", risk
        command = {"expected_row_version": current["row_version"], "action": "close", "reason": "合成零余额关户，旧扫描不应生成授信临期预警"}
    else:
        operation_path, identity = f"/api/v1/approval-cases/{context['case']['case_id']}/advance", {"Authorization": "Bearer dev-approver"}
        command = context["final_command"]
    reached_read, release_read = Event(), Event()
    paused_sessions = []
    scan_time = datetime.now(timezone.utc)

    def pause_after_facility_snapshot(execution):
        if not execution.is_select or execution.session.info.get("facility_scan_paused"):
            return
        values = execution.statement.compile().params.values()
        if any(isinstance(value, str) and value.startswith((f"utilization:{facility_id}:", f"review:{facility_id}:", f"expiring:{facility_id}:")) for value in values):
            execution.session.info["facility_scan_paused"] = True
            paused_sessions.append(id(execution.session))
            reached_read.set()
            assert release_read.wait(timeout=20), "Facility operation did not commit"

    def scan():
        if scan_scope == "tenant":
            with TestClient(app, raise_server_exceptions=False) as client:
                response = client.post("/api/v1/credit-facilities/scan", headers=risk)
                return response.status_code, response.json() if "application/json" in response.headers.get("content-type", "") else {}
        from backend.jobs.sla_scan import run_scheduled_sla_scan
        with database.SessionLocal() as session:
            return 200, run_scheduled_sla_scan(session, now=scan_time, actor="合成台账扫描竞争", run_key=f"phase246-{operation}")

    event.listen(database.SessionLocal, "do_orm_execute", pause_after_facility_snapshot)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            delayed = pool.submit(scan)
            try:
                assert reached_read.wait(timeout=20), "Scan did not read the source facility"
                with TestClient(app) as client:
                    response = client.post(operation_path, headers=identity, json=command)
                    assert response.status_code == 200, response.text
                    winner = response.json()
                committed = _database_snapshot(database.engine)
            finally:
                release_read.set()
            result = delayed.result(timeout=20)
    finally:
        event.remove(database.SessionLocal, "do_orm_execute", pause_after_facility_snapshot)
    assert len(paused_sessions) == 1
    with database.SessionLocal() as session:
        observed_alerts = [(row.alert_type, row.status) for row in session.scalars(select(FacilityAlertRecord).where(FacilityAlertRecord.facility_id == facility_id)).all()]
    assert result[0] == (409 if scan_scope == "tenant" else 200), (result, observed_alerts)
    if scan_scope == "scheduler":
        assert result[1]["status"] == "failed" and result[1]["error_type"] == "ConcurrentUpdateError", (result, observed_alerts)
    after = _database_snapshot(database.engine)
    if scan_scope == "tenant":
        assert after == committed, "Stale scan left partial business or audit writes"
    else:
        for model in (CreditFacilityRecord, CreditUsageRecord, FacilityAlertRecord, FacilityControlConditionRecord, FacilityControlExtensionRecord, RiskEventRecord, DecisionVarianceRecord):
            assert after[3][model.__tablename__] == committed[3][model.__tablename__]
        assert after[1:3] == committed[1:3], "Failed scan changed decision/approval evidence"
        assert [row for row in after[3][AuditEventRecord.__tablename__] if row.event_type in {"post_credit_scan_completed", "sla_scan_completed"}] == [
            row for row in committed[3][AuditEventRecord.__tablename__] if row.event_type in {"post_credit_scan_completed", "sla_scan_completed"}]
    assert (alert_type, "open") not in observed_alerts
    with TestClient(app) as client:
        stable = client.get("/api/v1/credit-facilities", headers=risk).json()
        assert client.post("/api/v1/credit-facilities/scan", headers=risk).status_code == 200
        assert client.get("/api/v1/credit-facilities", headers=risk).json() == stable, "No-op scan changed facility versions/balances"
        if operation == "repayment":
            replay = client.post(operation_path, headers=identity, json=command)
            assert replay.status_code == 200 and replay.json()["idempotent"] is True
            assert replay.json()["transaction"] == winner["transaction"]
        elif operation == "renewal":
            assert sum(Decimal(str(row["used_limit"])) for row in stable) == Decimal(str(current["used_limit"]))
            assert next(row for row in stable if row["id"] == facility_id)["status"] == "closed"
            assert winner["credit_facility"]["supersedes_facility_id"] == facility_id


@pytest.mark.parametrize("operation", ["repayment", "review"])
def test_postgres_alert_scan_and_late_facility_command_share_one_version(tmp_path, operation):
    context = _complete_credit_workflow(tmp_path / "scan-first-objects")
    facility_id = context["facility_id"]
    path = f"/api/v1/credit-facilities/{facility_id}"
    risk = {"Authorization": "Bearer dev-risk"}
    with TestClient(app) as client:
        original = client.get(path, headers=risk).json()
        if operation == "repayment":
            response = client.post(path + "/transactions", headers={"Authorization": "Bearer dev-manager"}, json={
                "transaction_ref": "SCAN-FIRST-OPENING", "transaction_type": "drawdown",
                "amount": float((Decimal(str(original["approved_limit"])) * Decimal("0.95")).quantize(Decimal("0.01"))),
                "expected_row_version": original["row_version"], "reason": "合成扫描先提交前占用"})
            assert response.status_code == 200, response.text
            original = response.json()["facility"]
            alert = next(row for row in client.get("/api/v1/credit-facilities/alerts", headers=risk).json()
                         if row["facility_id"] == facility_id and row["alert_type"] == "high_utilization")
            response = client.post(f"/api/v1/credit-facilities/alerts/{alert['id']}/dispose", headers=risk, json={
                "expected_alert_version": alert["row_version"], "expected_facility_version": original["row_version"],
                "action": "monitor", "conclusion": "合成持续监控，触发条件尚在，下一次扫描可依法重开"})
            assert response.status_code == 200, response.text
        else:
            with database.SessionLocal() as session:
                session.get(CreditFacilityRecord, facility_id).next_review_at = datetime.now(timezone.utc) - timedelta(days=1)
                session.commit()
        original = client.get(path, headers=risk).json()
    command = ({"transaction_ref": "SCAN-FIRST-REPAYMENT", "transaction_type": "repayment", "amount": original["used_limit"],
                "expected_row_version": original["row_version"], "reason": "合成在途回款，扫描先提交后刷新再确认"} if operation == "repayment" else
               {"expected_row_version": original["row_version"], "rating": "AA", "next_review_days": 60, "conclusion": "合成在途复评，扫描先提交后刷新再确认"})
    operation_path = path + ("/transactions" if operation == "repayment" else "/reviews")
    identity = {"Authorization": "Bearer dev-manager"} if operation == "repayment" else risk
    reached_write, release_write = Event(), Event()

    def pause_command_write(session, flush_context, instances):
        if session.info.get("scan_first_paused"):
            return
        matches = any(isinstance(row, CreditFacilityRecord) and row.id == facility_id and
                      (row.used_limit == 0 if operation == "repayment" else row.next_review_at > datetime.now(timezone.utc)) for row in session.dirty)
        if matches:
            session.info["scan_first_paused"] = True
            reached_write.set()
            assert release_write.wait(timeout=20), "Scanning did not finish"

    def submit():
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.post(operation_path, headers=identity, json=command)
            return response.status_code

    event.listen(database.SessionLocal, "before_flush", pause_command_write)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            delayed = pool.submit(submit)
            try:
                assert reached_write.wait(timeout=20)
                with TestClient(app) as client:
                    response = client.post("/api/v1/credit-facilities/scan", headers=risk)
                    assert response.status_code == 200, response.text
                    assert response.json()["alerts_opened"] == 1
                committed = _database_snapshot(database.engine)
            finally:
                release_write.set()
            assert delayed.result(timeout=20) == 409
    finally:
        event.remove(database.SessionLocal, "before_flush", pause_command_write)
    assert _database_snapshot(database.engine) == committed, "Late command partially overwrote scan/ledger evidence"
    with TestClient(app) as client:
        current = client.get(path, headers=risk).json()
        assert current["row_version"] == original["row_version"] + 1
        for field in ("used_limit", "approved_limit", "rating", "next_review_at", "status", "expires_at"):
            assert current[field] == original[field]
        assert client.post("/api/v1/credit-facilities/scan", headers=risk).status_code == 200
        assert client.get(path, headers=risk).json() == current
        command["expected_row_version"] = current["row_version"]
        retried = client.post(operation_path, headers=identity, json=command)
        assert retried.status_code == 200, retried.text
        alert_type = "high_utilization" if operation == "repayment" else "review_due"
        alerts = [row for row in client.get("/api/v1/credit-facilities/alerts", headers=risk).json()
                  if row["facility_id"] == facility_id and row["alert_type"] == alert_type]
        assert len(alerts) == 1 and alerts[0]["status"] == "resolved"
        audit = client.get("/api/v1/audit-events", params={"aggregate_id": facility_id}, headers=risk).json()
        if operation == "repayment":
            assert sum(row["event_type"] == "credit_repayment" and row["payload"].get("transaction_ref") == command["transaction_ref"] for row in audit) == 1
        else:
            assert sum(row["event_type"] == "post_credit_review_completed" for row in audit) == 1
        for previous, row in zip([None, *audit[:-1]], audit):
            assert row["previous_hash"] == (previous["event_hash"] if previous else "")
            assert row["event_hash"] == audit_event_hash(event_id=row["id"], tenant_id=row["tenant_id"],
                scope_type=row["scope_type"], aggregate_type=row["aggregate_type"], aggregate_id=row["aggregate_id"],
                event_type=row["event_type"], actor=row["actor"], payload=row["payload"], previous_hash=row["previous_hash"])


@pytest.mark.parametrize("scan_scope", ["tenant", "manual", "scheduler", "all_transaction"])
@pytest.mark.parametrize("operation", ["complete", "approve"])
def test_postgres_stale_scan_cannot_reopen_condition_alert(tmp_path, scan_scope, operation):
    context = _prepare_control_condition(tmp_path / "stale-scan-objects", with_extension=True)
    condition, extension = context["condition"], context["extension"]
    risk = {"Authorization": "Bearer dev-risk"}
    reached_read, release_read = Event(), Event()
    paused_sessions = []
    scan_time = datetime.now(timezone.utc)
    actor = "合成扫描并发回归"

    def pause_before_alert_read(execution):
        if execution.session.info.get("stale_scan_paused") or not execution.is_select:
            return
        # Pause a real scan after its overdue-condition snapshot, but before it
        # reads the alert closed by the competing command. No SQL is replaced.
        if f"control-condition:{condition['id']}" in execution.statement.compile().params.values():
            execution.session.info["stale_scan_paused"] = True
            paused_sessions.append(id(execution.session))
            reached_read.set()
            assert release_read.wait(timeout=20), "Condition operation did not commit"

    def scan():
        if scan_scope in {"tenant", "manual"}:
            with TestClient(app, raise_server_exceptions=False) as client:
                response = client.post("/api/v1/credit-facilities/scan" if scan_scope == "tenant" else "/api/v1/operations/sla/scan",
                                       headers=risk if scan_scope == "tenant" else {"Authorization": "Bearer dev-operations"})
                return response.status_code, response.json() if "application/json" in response.headers.get("content-type", "") else {}
        if scan_scope == "all_transaction":
            with database.SessionLocal() as session:
                AuditRepository(session).append("post_credit_scan", f"phase245-owner-{operation}", "synthetic_scan_owner_marker", actor,
                                                {"tenant_id": context["facility"]["tenant_id"]})
                try:
                    result = CreditFacilityRepository(session).scan_all_tenants(actor, now=scan_time, commit=False)
                    session.commit()
                    return 200, result
                except ConcurrentUpdateError:
                    # The outer owner rolls back its earlier work as well.
                    session.rollback()
                    return 409, {"conflict": True}
        from backend.jobs.sla_scan import run_scheduled_sla_scan
        with database.SessionLocal() as session:
            result = run_scheduled_sla_scan(session, now=scan_time, actor=actor, run_key=f"phase245-stale-{operation}")
            return 200, result

    event.listen(database.SessionLocal, "do_orm_execute", pause_before_alert_read)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            delayed = pool.submit(scan)
            try:
                assert reached_read.wait(timeout=20), "Scan did not reach condition alert lookup"
                with TestClient(app) as client:
                    response = client.post(context["path"] + ("/complete" if operation == "complete" else f"/extensions/{extension['id']}/review"),
                        headers=risk if operation == "complete" else {"Authorization": "Bearer dev-approver"},
                        json={"expected_row_version": condition["row_version"], "conclusion": "合成控制条件完成，不应被旧扫描重新打开"} if operation == "complete" else
                        {"expected_condition_version": condition["row_version"], "expected_extension_version": extension["row_version"],
                         "decision": "approve", "comment": "合成延期已批准，原逾期预警应保持关闭"})
                    assert response.status_code == 200, response.text
                committed = _database_snapshot(database.engine)
            finally:
                release_read.set()
            result = delayed.result(timeout=20)
    finally:
        event.remove(database.SessionLocal, "do_orm_execute", pause_before_alert_read)
    assert len(paused_sessions) == 1
    with database.SessionLocal() as session:
        current = session.get(FacilityControlConditionRecord, condition["id"])
        alert = session.get(FacilityAlertRecord, condition["linked_alert_id"])
        observed = {"condition": current.status, "alert": alert.status, "due_at": current.due_at.isoformat()}
    assert result[0] == (200 if scan_scope == "scheduler" else 409), (result, observed)
    if scan_scope == "scheduler":
        assert result[1]["status"] == "failed", (result, observed)
        assert result[1]["error_type"] == "ConcurrentUpdateError"
    final = _database_snapshot(database.engine)
    if scan_scope in {"tenant", "all_transaction"}:
        assert final == committed, "Conflicting tenant scan persisted partial work"
    else:
        # Execution/failure records are intentional; business and
        # successful-scan evidence must remain exactly as the command left it.
        for model in (CreditFacilityRecord, CreditUsageRecord, FacilityAlertRecord, FacilityControlConditionRecord, FacilityControlExtensionRecord, RiskEventRecord):
            assert final[3][model.__tablename__] == committed[3][model.__tablename__]
        with database.SessionLocal() as session:
            assert session.scalar(select(func.count(AuditEventRecord.id)).where(
                AuditEventRecord.event_type.in_(["post_credit_scan_completed", "sla_scan_completed"]))) == sum(
                    row.event_type in {"post_credit_scan_completed", "sla_scan_completed"} for row in committed[3][AuditEventRecord.__tablename__])
    assert observed["alert"] == "resolved"
    if scan_scope == "scheduler":
        from backend.jobs.sla_scan import SlaScanRetryConflict, retry_failed_sla_scan
        with database.SessionLocal() as session:
            recovered = retry_failed_sla_scan(session, result[1]["run_key"], actor, "已核对条件完成或延期结果，重新扫描当前状态", now=scan_time)
            assert recovered["status"] == "completed" and recovered["retry"]["status"] == "completed"
            assert recovered["control_conditions_scanned"] == 0
            notices = session.scalars(select(NotificationRecord).where(
                NotificationRecord.dedup_key.in_([f"sla-scan-failed:{result[1]['run_key']}:{role}" for role in ("operations", "admin")]))).all()
            assert len(notices) == 2 and all(row.status == "resolved" and row.read_at for row in notices)
            with pytest.raises(SlaScanRetryConflict):
                retry_failed_sla_scan(session, result[1]["run_key"], actor, "已恢复任务不应重复提交")
    with TestClient(app) as client:
        before_noop = client.get(context["facility_path"], headers=risk).json()
        rescanned = client.post("/api/v1/credit-facilities/scan", headers=risk)
        assert rescanned.status_code == 200, rescanned.text
        after_noop = client.get(context["facility_path"], headers=risk).json()
        assert after_noop == before_noop, "A fresh scan changed a completed/not-yet-due condition"
        assert next(row for row in client.get("/api/v1/credit-facilities/alerts", headers=risk).json()
                    if row["id"] == condition["linked_alert_id"])["status"] == "resolved"


@pytest.mark.parametrize("scope", ["tenant", "all"])
def test_postgres_condition_scan_leaves_commit_and_rollback_to_caller(tmp_path, scope):
    context = _prepare_control_condition(tmp_path / "scan-owner-objects")
    condition = context["condition"]
    with database.SessionLocal() as session:
        session.get(FacilityControlConditionRecord, condition["id"]).due_at = datetime.now(timezone.utc) - timedelta(days=9)
        session.commit()
    before = _database_snapshot(database.engine)
    with database.SessionLocal() as session:
        # Existing caller work must share the scan's transaction. A successful
        # commit=False must neither commit it nor drop it via an inner rollback.
        AuditRepository(session).append("facility_control_condition", condition["id"], "synthetic_scan_owner_marker", "合成事务所有者", {})
        repository = CreditFacilityRepository(session)
        result = repository.scan(context["facility"]["tenant_id"], "合成扫描", commit=False) if scope == "tenant" else repository.scan_all_tenants("合成扫描", commit=False)
        assert result["control_conditions_escalated"] == 1
        assert _database_snapshot(database.engine) == before, "Inner scan committed outer work"
        session.rollback()
    assert _database_snapshot(database.engine) == before
    with TestClient(app) as client:
        response = client.post("/api/v1/credit-facilities/scan", headers={"Authorization": "Bearer dev-risk"})
        assert response.status_code == 200, response.text
        current = next(row for row in client.get(context["facility_path"], headers={"Authorization": "Bearer dev-risk"}).json()["control_conditions"] if row["id"] == condition["id"])
        assert current["escalation_level"] > condition["escalation_level"]
        current_version = current["row_version"]
        assert client.post("/api/v1/credit-facilities/scan", headers={"Authorization": "Bearer dev-risk"}).status_code == 200
        unchanged = next(row for row in client.get(context["facility_path"], headers={"Authorization": "Bearer dev-risk"}).json()["control_conditions"] if row["id"] == condition["id"])
        assert unchanged["row_version"] == current_version, "No-op polling invalidated the operator's condition version"


@pytest.mark.parametrize("operation", ["request", "approve", "reject"])
@pytest.mark.parametrize("first_commit", ["operation", "complete"])
def test_postgres_control_extension_and_completion_are_atomic(tmp_path, operation, first_commit):
    context = _prepare_control_condition(tmp_path / "condition-race-objects", with_extension=operation != "request")
    condition, extension = context["condition"], context["extension"]
    risk = {"Authorization": "Bearer dev-risk"}
    approver = {"Authorization": "Bearer dev-approver"}
    complete = {"expected_row_version": condition["row_version"], "conclusion": "合成条件已核验完成，关闭延期待办"}
    command = ({"expected_condition_version": condition["row_version"], "extension_days": 7, "reason": "合成延期请求与完成交错，需取得外部核验材料"}
               if operation == "request" else {"expected_condition_version": condition["row_version"],
                   "expected_extension_version": extension["row_version"], "decision": operation, "comment": "合成独立延期审批与条件完成竞争"})
    operation_path = context["path"] + ("/extensions" if operation == "request" else f"/extensions/{extension['id']}/review")
    reached_write, release_write = Event(), Event()
    paused_sessions = []
    delayed_kind = "complete" if first_commit == "operation" else "operation"

    def pause_after_read(session, flush_context, instances):
        if session.info.get("condition_race_paused"):
            return
        if delayed_kind == "complete":
            matches = any(isinstance(row, FacilityControlConditionRecord) and row.id == condition["id"] and row.status == "completed" for row in session.dirty)
        elif operation == "request":
            matches = any(isinstance(row, FacilityControlExtensionRecord) and row.condition_id == condition["id"] for row in session.new)
        else:
            matches = any(isinstance(row, FacilityControlExtensionRecord) and row.id == extension["id"] and row.status in {"approved", "rejected"} for row in session.dirty)
        if matches:
            session.info["condition_race_paused"] = True
            paused_sessions.append(id(session))
            reached_write.set()
            assert release_write.wait(timeout=20), "Competing condition request did not finish"

    def submit(kind, *, refreshed=False):
        with TestClient(app, raise_server_exceptions=False) as client:
            payload = dict(complete if kind == "complete" else command)
            if refreshed:
                current = next(row for row in client.get(context["facility_path"], headers=risk).json()["control_conditions"] if row["id"] == condition["id"])
                payload["expected_row_version" if kind == "complete" else "expected_condition_version"] = current["row_version"]
            response = client.post(context["path"] + "/complete" if kind == "complete" else operation_path,
                                   headers=risk if kind == "complete" or operation == "request" else approver, json=payload)
        return response.status_code, response.json() if "application/json" in response.headers.get("content-type", "") else {}

    event.listen(database.SessionLocal, "before_flush", pause_after_read)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            delayed = pool.submit(submit, delayed_kind)
            try:
                assert reached_write.wait(timeout=20), "Delayed condition request did not reach a real write"
                winner = submit(first_commit)
                committed_state = _database_snapshot(database.engine)
            finally:
                release_write.set()
            loser = delayed.result(timeout=20)
    finally:
        event.remove(database.SessionLocal, "before_flush", pause_after_read)
    assert len(paused_sessions) == 1
    assert winner[0] == (201 if first_commit == "operation" and operation == "request" else 200), winner
    with database.SessionLocal() as session:
        persisted_condition = session.get(FacilityControlConditionRecord, condition["id"])
        pending_count = session.scalar(select(func.count(FacilityControlExtensionRecord.id)).where(
            FacilityControlExtensionRecord.condition_id == condition["id"], FacilityControlExtensionRecord.status == "pending"))
        orphan_state = {"condition_status": persisted_condition.status, "pending_extensions": pending_count}
    assert loser[0] == 409, (loser, orphan_state)
    assert _database_snapshot(database.engine) == committed_state, "Losing condition command left side effects"
    with TestClient(app) as client:
        current = next(row for row in client.get(context["facility_path"], headers=risk).json()["control_conditions"] if row["id"] == condition["id"])
        assert current["row_version"] == condition["row_version"] + 1
        assert current["status"] == ("pending" if first_commit == "operation" else "completed")
        if first_commit == "operation":
            # The completion command must refresh before it can consume/cancel
            # a newly committed request or use the review's current deadline.
            retried = submit("complete", refreshed=True)
            assert retried[0] == 200, retried
        detail = client.get(context["facility_path"], headers=risk).json()
        for field in ("approved_limit", "used_limit", "row_version"):
            assert detail[field] == context["facility"][field], "Condition workflow changed the credit ledger"
        assert detail["pending_control_count"] == 1, "Completing one condition must not clear another"
        final = next(row for row in detail["control_conditions"] if row["id"] == condition["id"])
        assert final["status"] == "completed" and final["completion_note"] == complete["conclusion"]
        assert not any(row["status"] == "pending" for row in final["extension_requests"])
        expected_status = "cancelled" if operation == "request" or first_commit == "complete" else ("approved" if operation == "approve" else "rejected")
        assert [row["status"] for row in final["extension_requests"]] == ([] if first_commit == "complete" and operation == "request" else [expected_status])
        alerts = client.get("/api/v1/credit-facilities/alerts", headers=risk).json()
        assert next(row for row in alerts if row["id"] == condition["linked_alert_id"])["status"] == "resolved"
        for identity in (risk, approver):
            tasks = client.get("/api/v1/operations/my-tasks", headers=identity).json()["tasks"]
            assert not any(row.get("condition_id") == condition["id"] and row["task_type"] in {"facility_control", "control_extension"} for row in tasks)
        notices = client.get("/api/v1/notifications", headers=approver).json()
        pending_notices = [row for row in notices if row["title"] == "控制条件延期申请待审批" and row.get("action", {}).get("condition_id") == condition["id"]]
        assert len(pending_notices) == int(operation != "request" or first_commit == "operation")
        assert all(row["status"] == "read" for row in pending_notices)
        requester_notices = client.get("/api/v1/notifications", headers=risk).json()
        review_notices = [row for row in requester_notices if row["title"] in {"控制条件延期已批准", "控制条件延期被驳回"}
                          and row.get("action", {}).get("condition_id") == condition["id"]]
        assert len(review_notices) == int(operation != "request" and first_commit == "operation")
        audit = client.get("/api/v1/audit-events", params={"aggregate_id": condition["id"]}, headers=risk).json()
        assert sum(row["event_type"] == "facility_control_condition_completed" for row in audit) == 1
        assert sum(row["event_type"] == "facility_control_extension_requested" for row in audit) == int(operation != "request" or first_commit == "operation")
        assert sum(row["event_type"] in {"facility_control_extension_approved", "facility_control_extension_rejected"} for row in audit) == int(operation != "request" and first_commit == "operation")
        for previous, row in zip([None, *audit[:-1]], audit):
            assert row["previous_hash"] == (previous["event_hash"] if previous else "")
            assert row["event_hash"] == audit_event_hash(event_id=row["id"], tenant_id=row["tenant_id"],
                scope_type=row["scope_type"], aggregate_type=row["aggregate_type"], aggregate_id=row["aggregate_id"],
                event_type=row["event_type"], actor=row["actor"], payload=row["payload"], previous_hash=row["previous_hash"])


@pytest.mark.parametrize("first_commit", ["complete", "acknowledge"])
def test_postgres_condition_completion_and_alert_acknowledgement_roll_back_together(tmp_path, first_commit):
    context = _prepare_control_condition(tmp_path / "complete-ack-objects", with_extension=True)
    condition = context["condition"]
    risk = {"Authorization": "Bearer dev-risk"}
    reached_write, release_write = Event(), Event()
    delayed_kind = "acknowledge" if first_commit == "complete" else "complete"

    def pause_write(session, flush_context, instances):
        if session.info.get("condition_ack_paused"):
            return
        matches = (any(isinstance(row, AuditEventRecord) and row.aggregate_id == condition["id"]
                       and row.event_type == "facility_control_condition_completed" for row in session.new)
                   if delayed_kind == "complete" else any(isinstance(row, FacilityAlertRecord) and row.id == condition["linked_alert_id"]
                       and row.status == "acknowledged" for row in session.dirty))
        if matches:
            session.info["condition_ack_paused"] = True
            reached_write.set()
            assert release_write.wait(timeout=20), "Competing condition/alert request did not finish"

    def submit(kind):
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.post(context["path"] + "/complete" if kind == "complete" else
                f"/api/v1/credit-facilities/alerts/{condition['linked_alert_id']}/acknowledge", headers=risk,
                json={"expected_row_version": condition["row_version"], "conclusion": "合成闭环与预警确认交错"} if kind == "complete" else None)
        return response.status_code, response.json() if "application/json" in response.headers.get("content-type", "") else {}

    event.listen(database.SessionLocal, "before_flush", pause_write)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            delayed = pool.submit(submit, delayed_kind)
            try:
                assert reached_write.wait(timeout=20)
                winner = submit(first_commit)
                snapshot = _database_snapshot(database.engine)
            finally:
                release_write.set()
            loser = delayed.result(timeout=20)
    finally:
        event.remove(database.SessionLocal, "before_flush", pause_write)
    assert winner[0] == 200, winner
    assert loser[0] == (409 if first_commit == "acknowledge" else 200), loser
    assert _database_snapshot(database.engine) == snapshot
    with TestClient(app) as client:
        current = next(row for row in client.get(context["facility_path"], headers=risk).json()["control_conditions"] if row["id"] == condition["id"])
        assert current["status"] == ("pending" if first_commit == "acknowledge" else "completed")
        assert current["extension_requests"][0]["status"] == ("pending" if first_commit == "acknowledge" else "cancelled")
        if first_commit == "acknowledge":
            retried = submit("complete")
            assert retried[0] == 200, retried
        final = next(row for row in client.get(context["facility_path"], headers=risk).json()["control_conditions"] if row["id"] == condition["id"])
        assert final["status"] == "completed" and final["extension_requests"][0]["status"] == "cancelled"
        notices = client.get("/api/v1/notifications", headers={"Authorization": "Bearer dev-approver"}).json()
        relevant = [row for row in notices if row["action"].get("condition_id") == condition["id"]]
        assert sum(row["title"] == "控制条件延期申请已自动取消" for row in relevant) == 1
        assert all(row["status"] == "read" for row in relevant if row["title"] == "控制条件延期申请待审批")
        audit = client.get("/api/v1/audit-events", params={"aggregate_id": condition["id"]}, headers=risk).json()
        assert sum(row["event_type"] == "facility_control_condition_completed" for row in audit) == 1


@pytest.mark.parametrize("transaction_type", ["drawdown", "repayment"])
@pytest.mark.parametrize("first_commit", ["transaction", "renewal"])
def test_postgres_renewal_and_source_transaction_keep_one_balance(tmp_path, transaction_type, first_commit):
    context = _prepare_open_balance_renewal(tmp_path / "renewal-race-objects")
    source = context["source"]
    source_path = f"/api/v1/credit-facilities/{source['id']}"
    case_path = f"/api/v1/approval-cases/{context['case']['case_id']}"
    transaction = {"transaction_ref": "RENEWAL-RACE-TRANSACTION", "transaction_type": transaction_type,
                   "amount": 100.01, "expected_row_version": source["row_version"], "reason": "合成续授信生效竞争交易"}
    manager = {"Authorization": "Bearer dev-manager"}
    approver = {"Authorization": "Bearer dev-approver"}
    reached_write = Event()
    release_write = Event()
    paused_sessions = []

    def pause_after_source_read(session, flush_context, instances):
        if session.info.get("renewal_race_paused"):
            return
        matches = any(
            isinstance(row, CreditFacilityRecord) and row.supersedes_facility_id == source["id"]
            if first_commit == "transaction" else
            isinstance(row, CreditUsageRecord) and row.transaction_ref == transaction["transaction_ref"]
            for row in session.new
        )
        if matches:
            session.info["renewal_race_paused"] = True
            paused_sessions.append(id(session))
            # Pause a real ORM flush only after its source balance/version has
            # been read. The competing API request then commits independently.
            reached_write.set()
            assert release_write.wait(timeout=20), "Competing request did not finish"

    def submit(kind):
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.post(case_path + "/advance" if kind == "renewal" else source_path + "/transactions",
                headers=approver if kind == "renewal" else manager,
                json=context["final_command"] if kind == "renewal" else transaction)
        body = response.json() if "application/json" in response.headers.get("content-type", "") else {}
        return response.status_code, body

    event.listen(database.SessionLocal, "before_flush", pause_after_source_read)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            delayed = pool.submit(submit, "renewal" if first_commit == "transaction" else "transaction")
            try:
                assert reached_write.wait(timeout=20), "Delayed request did not reach a real pending write"
                winner = submit(first_commit)
                committed_state = _database_snapshot(database.engine)
            finally:
                release_write.set()
            loser = delayed.result(timeout=20)
    finally:
        event.remove(database.SessionLocal, "before_flush", pause_after_source_read)
    assert len(paused_sessions) == 1
    assert winner[0] == 200, winner
    assert loser[0] == 409, loser
    assert _database_snapshot(database.engine) == committed_state, "Losing request left committed side effects"

    with TestClient(app) as client:
        current_source = client.get(source_path, headers=manager).json()
        current_case = client.get(case_path, headers=approver).json()
        facilities = client.get("/api/v1/credit-facilities", headers=manager).json()
        old_balance = Decimal(str(source["used_limit"]))
        if first_commit == "transaction":
            expected_balance = old_balance + (Decimal("100.01") if transaction_type == "drawdown" else -Decimal("100.01"))
            assert current_source["status"] == "active"
            assert Decimal(str(current_source["used_limit"])) == expected_balance
            assert current_source["row_version"] == source["row_version"] + 1
            assert current_case["status"] == "处理中"
            assert current_case["row_version"] == context["case"]["row_version"]
            assert "final_strategy" not in current_case["data"]
            assert len(facilities) == 1, "Losing renewal left a successor facility"
            # Refreshing the approval after the conflict can safely retry and
            # must transfer the winning transaction's current balance.
            retried = client.post(case_path + "/advance", headers=approver, json=context["final_command"])
            assert retried.status_code == 200, retried.text
            successor = retried.json()["credit_facility"]
        else:
            expected_balance = old_balance
            assert current_source["status"] == "closed"
            assert current_source["used_limit"] == 0
            assert current_case["status"] == "已完成"
            successor = winner[1]["credit_facility"]
            assert len(facilities) == 2
        assert Decimal(str(successor["opening_balance"])) == expected_balance
        assert Decimal(str(successor["used_limit"])) == expected_balance
        assert successor["supersedes_facility_id"] == source["id"]
        assert current_case["data"]["_workflow"]["renewal_request"] == context["baseline"]
        summary = client.get("/api/v1/credit-facilities/summary", headers=manager).json()
        assert Decimal(str(summary["used_limit"])) == expected_balance
        assert summary["active_facilities"] == 1
        assert summary["closed_used_limit"] == 0
        assert summary["approved_limit"] == successor["approved_limit"]
        assert Decimal(str(summary["available_limit"])) == Decimal(str(successor["approved_limit"])) - expected_balance
        # A committed source receipt remains valid after transfer; it must not
        # apply that drawdown a second time to either ledger.
        before_retry = _database_snapshot(database.engine)
        repeated = client.post(source_path + "/transactions", headers=manager, json=context["draw_command"])
        assert repeated.status_code == 200 and repeated.json()["idempotent"] is True, repeated.text
        assert repeated.json()["transaction"] == context["draw"]["transaction"]
        assert _database_snapshot(database.engine) == before_retry
        for facility_id in (source["id"], successor["id"]):
            audit = client.get("/api/v1/audit-events", params={"aggregate_id": facility_id},
                               headers={"Authorization": "Bearer dev-auditor"}).json()
            for previous, row in zip([None, *audit[:-1]], audit):
                assert row["previous_hash"] == (previous["event_hash"] if previous else "")
                assert row["event_hash"] == audit_event_hash(event_id=row["id"], tenant_id=row["tenant_id"],
                    scope_type=row["scope_type"], aggregate_type=row["aggregate_type"], aggregate_id=row["aggregate_id"],
                    event_type=row["event_type"], actor=row["actor"], payload=row["payload"], previous_hash=row["previous_hash"])
    with database.SessionLocal() as session:
        rows = session.scalars(select(CreditUsageRecord).where(CreditUsageRecord.transaction_ref == transaction["transaction_ref"])).all()
        assert len(rows) == (1 if first_commit == "transaction" else 0)
        assert session.scalar(select(func.count(CreditFacilityRecord.id))) == 2
        assert session.scalar(select(func.count(DecisionVarianceRecord.id)).where(
            DecisionVarianceRecord.case_id == context["case"]["case_id"])) == 1


def _race_api_writes(path, payloads, matches_pending_row, *, headers=None):
    """Synchronize actual ORM writes; do not replace business or SQL behavior."""
    barrier = Barrier(len(payloads))
    synchronized_sessions = []
    paths = [path] * len(payloads) if isinstance(path, str) else path
    assert len(paths) == len(payloads)

    def synchronize(session, flush_context, instances):
        if session.info.get("credit_race_synchronized"):
            return
        if any(matches_pending_row(row) for row in (*session.new, *session.dirty)):
            session.info["credit_race_synchronized"] = True
            synchronized_sessions.append(id(session))
            barrier.wait(timeout=15)

    def submit(index):
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.post(paths[index],
                headers=headers or {"Authorization": "Bearer dev-manager"}, json=payloads[index])
        body = response.json() if "application/json" in response.headers.get("content-type", "") else {}
        return response.status_code, body

    event.listen(database.SessionLocal, "before_flush", synchronize)
    try:
        with ThreadPoolExecutor(max_workers=len(payloads)) as pool:
            responses = list(pool.map(submit, range(len(payloads))))
    finally:
        event.remove(database.SessionLocal, "before_flush", synchronize)
    assert len(set(synchronized_sessions)) == len(payloads), "Requests did not reach concurrent writes in independent sessions"
    return responses


def test_postgres_competing_final_approvals_deliver_once(tmp_path):
    class RaceVerified(Exception):
        pass

    class CompetingFinalApprovals(PostgresCorporateCreditGoldenPathTest):
        def advance(self, case, headers, payload):
            if case["current_stage"] != "final_strategy":
                return super().advance(case, headers, payload)
            case_id, tenant_id = case["case_id"], case["tenant_id"]
            before = self.credit_state()
            assert not any(row["case_id"] == case_id for table in ("credit_facilities", "decision_variances")
                           for row in before[table])
            # Both payloads are valid but distinguishable. Prove the persisted
            # terms came from the successful request, whichever reaches SQL first.
            original_term = payload["approved_payment_term_days"]
            assert original_term > 1
            alternative = {**payload, "approved_payment_term_days": original_term - 1,
                           "adjustment_reason_category": "审慎下调", "adjustment_reason": "并发验收按审慎原则缩短一天账期"}
            responses = _race_api_writes(f"/api/v1/approval-cases/{case_id}/advance", [
                {"expected_row_version": case["row_version"], "payload": terms}
                for terms in (payload, alternative)
            ], lambda row: isinstance(row, ApprovalCaseRecord) and row.case_id == case_id
               and row.status == "已完成", headers=headers)
            assert sorted(status for status, _ in responses) == [200, 409], responses
            winner_index = next(i for i, (status, _) in enumerate(responses) if status == 200)
            winner = responses[winner_index][1]
            assert "其他用户更新" in responses[1 - winner_index][1]["detail"]
            terms = (payload, alternative)[winner_index]
            assert winner["row_version"] == case["row_version"] + 1
            assert winner["data"]["_workflow"]["credit_authority"] == case["data"]["_workflow"]["credit_authority"]
            after = self.credit_state()
            [saved] = [row for row in after["approval_cases"] if row["case_id"] == case_id]
            [facility] = [row for row in after["credit_facilities"] if row["case_id"] == case_id]
            [variance] = [row for row in after["decision_variances"] if row["case_id"] == case_id]
            assert saved["status"] == "已完成"
            assert saved["row_version"] == winner["row_version"]
            assert saved["data"] == winner["data"]
            assert facility["id"] == winner["credit_facility"]["id"]
            assert facility["payment_term_days"] == terms["approved_payment_term_days"]
            assert facility["approved_limit"] == Decimal(str(terms["approved_limit"]))
            assert variance["id"] == winner["decision_variance_record"]["id"]
            assert variance["decision_json"]["approved_payment_term_days"] == facility["payment_term_days"]
            before_ids = {row["id"] for row in before["audit_events"]}
            new_events = Counter((row["aggregate_type"], row["aggregate_id"], row["event_type"])
                                 for row in after["audit_events"] if row["id"] not in before_ids
                                 and row["tenant_id"] == tenant_id
                                 and row["aggregate_id"] in {case_id, facility["id"]})
            assert new_events == Counter({
                ("approval_case", case_id, "approval_stage_completed"): 1,
                ("approval_case", case_id, "decision_variance_recorded"): 1,
                ("credit_facility", facility["id"], "credit_facility_activated"): 1,
            })
            raise RaceVerified

    scenario = CompetingFinalApprovals("test_pinned_decision_to_approved_facility")
    scenario.storage_root = tmp_path / "final-approval-race-objects"
    try:
        scenario.setUp()
        with pytest.raises(RaceVerified):
            scenario.test_pinned_decision_to_approved_facility()
    finally:
        scenario.doCleanups()


def _prepare_risk_alerts(storage_root, count=1):
    context = _complete_credit_workflow(storage_root)
    path = f"/api/v1/credit-facilities/{context['facility_id']}"
    risk = {"Authorization": "Bearer dev-risk"}
    created = []
    with TestClient(app) as client:
        for index in range(count):
            response = client.post(path + "/risk-events", headers={"Authorization": "Bearer dev-manager"}, json={
                "external_event_id": f"ACKNOWLEDGEMENT-RACE-{index}", "event_type": "litigation", "source": "合成确认竞争",
                "severity": "warning", "occurred_at": datetime.now(timezone.utc).isoformat(),
                "title": "合成待确认风险", "description": "确认和处置保持实际已提交结果", "payload": {}})
            assert response.status_code == 201, response.text
            created.append(response.json())
        facility = client.get(path, headers=risk).json()
        before_audit = client.get("/api/v1/audit-events", params={"aggregate_id": context["facility_id"]}, headers=risk).json()
    return context, created, facility, before_audit


@pytest.mark.parametrize("different_alerts", [False, True], ids=["same-alert", "different-alerts-one-chain"])
def test_postgres_concurrent_alert_acknowledgements_are_consistent(tmp_path, different_alerts):
    context, created, facility, before_audit = _prepare_risk_alerts(tmp_path / "ack-race-objects", 2 if different_alerts else 1)
    risk = {"Authorization": "Bearer dev-risk"}
    alert_ids = [row["alert"]["id"] for row in created]
    paths = [f"/api/v1/credit-facilities/alerts/{alert_ids[index if different_alerts else 0]}/acknowledge" for index in range(2)]
    responses = _race_api_writes(paths, [None, None],
        lambda row: (isinstance(row, AuditEventRecord) and row.aggregate_id == facility["id"] and row.event_type == "facility_alert_acknowledged")
            if different_alerts else (isinstance(row, FacilityAlertRecord) and row.id == alert_ids[0] and row.status == "acknowledged"),
        headers=risk)
    assert sorted(status for status, _ in responses) == ([200, 409] if different_alerts else [200, 200]), responses
    if not different_alerts:
        assert responses[0][1] == responses[1][1], "Duplicate acknowledgement must return the committed receipt"
    with TestClient(app) as client:
        alerts = [row for row in client.get("/api/v1/credit-facilities/alerts", headers=risk).json() if row["id"] in alert_ids]
        assert sum(row["status"] == "acknowledged" for row in alerts) == 1
        audit = client.get("/api/v1/audit-events", params={"aggregate_id": facility["id"]}, headers=risk).json()
        assert audit[:-1] == before_audit and audit[-1]["event_type"] == "facility_alert_acknowledged"
        if different_alerts:
            failed_index = next(index for index, (status, _) in enumerate(responses) if status == 409)
            retried = client.post(paths[failed_index], headers=risk)
            assert retried.status_code == 200 and retried.json()["status"] == "acknowledged", retried.text
            audit = client.get("/api/v1/audit-events", params={"aggregate_id": facility["id"]}, headers=risk).json()
            assert len(audit) == len(before_audit) + 2
        before_retry = _database_snapshot(database.engine)
        for endpoint in paths:
            assert client.post(endpoint, headers=risk).status_code == 200
        assert _database_snapshot(database.engine) == before_retry, "Repeated receipt lookup changed persistent state"
        assert client.get(f"/api/v1/credit-facilities/{facility['id']}", headers=risk).json() == facility
        for row in client.get("/api/v1/credit-facilities/risk-events", headers=risk).json():
            if row["id"] in {item["risk_event"]["id"] for item in created}:
                assert row["status"] == "active", "Acknowledgement must not resolve a risk event"
    for previous, row in zip([None, *audit[:-1]], audit):
        assert row["previous_hash"] == (previous["event_hash"] if previous else "")
        assert row["event_hash"] == audit_event_hash(event_id=row["id"], tenant_id=row["tenant_id"],
            scope_type=row["scope_type"], aggregate_type=row["aggregate_type"], aggregate_id=row["aggregate_id"],
            event_type=row["event_type"], actor=row["actor"], payload=row["payload"], previous_hash=row["previous_hash"])


@pytest.mark.parametrize("action", ["monitor", "freeze"])
@pytest.mark.parametrize("first_commit", ["acknowledge", "dispose"])
def test_postgres_acknowledgement_and_disposition_keep_committed_state(tmp_path, action, first_commit):
    context, created, facility, before_audit = _prepare_risk_alerts(tmp_path / "ack-dispose-race-objects")
    external = created[0]
    alert = external["alert"]
    risk = {"Authorization": "Bearer dev-risk"}
    alert_path = f"/api/v1/credit-facilities/alerts/{alert['id']}"
    facility_path = f"/api/v1/credit-facilities/{facility['id']}"
    command = {"expected_alert_version": alert["row_version"], "expected_facility_version": facility["row_version"],
               "action": action, "conclusion": "合成确认与处置竞争"}
    reached_write, release_write = Event(), Event()
    paused_sessions = []
    delayed_kind = "dispose" if first_commit == "acknowledge" else "acknowledge"

    def pause_before_write(session, flush_context, instances):
        if session.info.get("ack_dispose_paused"):
            return
        if delayed_kind == "dispose" and action == "freeze":
            matches = any(isinstance(row, AuditEventRecord) and row.aggregate_id == facility["id"]
                          and row.event_type == "facility_freeze" for row in session.new)
        else:
            matches = any(isinstance(row, FacilityAlertRecord) and row.id == alert["id"]
                          and row.status == ("resolved" if delayed_kind == "dispose" else "acknowledged") for row in session.dirty)
        if matches:
            session.info["ack_dispose_paused"] = True
            paused_sessions.append(id(session))
            reached_write.set()
            assert release_write.wait(timeout=20), "Competing acknowledgement/disposition did not finish"

    def submit(kind):
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.post(alert_path + "/" + kind, headers=risk, json=command if kind == "dispose" else None)
        return response.status_code, response.json() if "application/json" in response.headers.get("content-type", "") else {}

    event.listen(database.SessionLocal, "before_flush", pause_before_write)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            delayed = pool.submit(submit, delayed_kind)
            try:
                assert reached_write.wait(timeout=20), "Delayed request did not reach its real pending write"
                winner = submit(first_commit)
                committed_state = _database_snapshot(database.engine)
            finally:
                release_write.set()
            loser = delayed.result(timeout=20)
    finally:
        event.remove(database.SessionLocal, "before_flush", pause_before_write)
    assert len(paused_sessions) == 1
    assert winner[0] == 200, winner
    assert loser[0] == (409 if first_commit == "acknowledge" else 200), loser
    assert _database_snapshot(database.engine) == committed_state, "Losing attempt changed committed state"
    if first_commit == "dispose":
        assert loser[1] == winner[1]["alert"]
    with TestClient(app) as client:
        current_alert = next(row for row in client.get("/api/v1/credit-facilities/alerts", headers=risk).json() if row["id"] == alert["id"])
        if first_commit == "acknowledge":
            assert current_alert["status"] == "acknowledged"
            assert client.get(facility_path, headers=risk).json() == facility
            command["expected_alert_version"] = current_alert["row_version"]
            retried = client.post(alert_path + "/dispose", headers=risk, json=command)
            assert retried.status_code == 200, retried.text
            current_alert = retried.json()["alert"]
        else:
            assert all(current_alert[key] == value for key, value in winner[1]["alert"].items())
            current_alert = winner[1]["alert"]
        assert current_alert["status"] == "resolved"
        assert current_alert["disposition_action"] == action
        assert current_alert["disposition_note"] == command["conclusion"]
        assert current_alert["acknowledged_by"] == (winner[1]["acknowledged_by"] if first_commit == "acknowledge" else None)
        assert current_alert["row_version"] == alert["row_version"] + (2 if first_commit == "acknowledge" else 1)
        current_facility = client.get(facility_path, headers=risk).json()
        assert current_facility["status"] == ("frozen" if action == "freeze" else "active")
        assert current_facility["used_limit"] == facility["used_limit"]
        assert current_facility["approved_limit"] == facility["approved_limit"]
        current_event = next(row for row in client.get("/api/v1/credit-facilities/risk-events", headers=risk).json()
                             if row["id"] == external["risk_event"]["id"])
        assert current_event["status"] == "resolved"
        audit = client.get("/api/v1/audit-events", params={"aggregate_id": facility["id"]}, headers=risk).json()
        assert audit[:len(before_audit)] == before_audit
        changes = audit[len(before_audit):]
        assert len(changes) == 1 + int(action == "freeze") + int(first_commit == "acknowledge")
        assert sum(row["event_type"] == "facility_alert_acknowledged" for row in changes) == int(first_commit == "acknowledge")
        assert sum(row["event_type"] == "facility_alert_disposed" for row in changes) == 1
        before_retry = _database_snapshot(database.engine)
        repeated = client.post(alert_path + "/acknowledge", headers=risk)
        assert repeated.status_code == 200 and repeated.json() == current_alert, repeated.text
        assert _database_snapshot(database.engine) == before_retry
    for previous, row in zip([None, *audit[:-1]], audit):
        assert row["previous_hash"] == (previous["event_hash"] if previous else "")
        assert row["event_hash"] == audit_event_hash(event_id=row["id"], tenant_id=row["tenant_id"],
            scope_type=row["scope_type"], aggregate_type=row["aggregate_type"], aggregate_id=row["aggregate_id"],
            event_type=row["event_type"], actor=row["actor"], payload=row["payload"], previous_hash=row["previous_hash"])


@pytest.mark.parametrize("different_content", [False, True], ids=["duplicate-risk-event", "conflicting-risk-event"])
def test_postgres_risk_event_races_keep_one_receipt(tmp_path, different_content):
    context = _complete_credit_workflow(tmp_path / "risk-event-race-objects")
    path = f"/api/v1/credit-facilities/{context['facility_id']}"
    manager = {"Authorization": "Bearer dev-manager"}
    auditor = {"Authorization": "Bearer dev-auditor"}
    payload = {"external_event_id": "CONCURRENT-RISK-001", "event_type": "litigation", "source": "合成风险接入",
               "severity": "warning", "occurred_at": datetime.now(timezone.utc).isoformat(),
               "title": "合成司法风险", "description": "同一上游事件并发重发", "payload": {"synthetic": True}}
    payloads = [payload, {**payload, "description": "同号不同内容"} if different_content else dict(payload)]
    with TestClient(app) as client:
        original = client.get(path, headers=manager).json()
        before_audit_response = client.get("/api/v1/audit-events", params={"aggregate_id": context["facility_id"]}, headers=auditor)
        assert before_audit_response.status_code == 200, before_audit_response.text
        before_audit = before_audit_response.json()
    responses = _race_api_writes(path + "/risk-events", payloads,
        lambda row: isinstance(row, RiskEventRecord) and row.external_event_id == payload["external_event_id"])
    assert sorted(status for status, _ in responses) == ([201, 409] if different_content else [201, 201]), responses
    winner = next(body for status, body in responses if status == 201 and not body["idempotent"])
    if not different_content:
        assert sorted(body["idempotent"] for _, body in responses) == [False, True]
        assert responses[0][1]["risk_event"] == responses[1][1]["risk_event"]
        assert responses[0][1]["alert"] == responses[1][1]["alert"]
    with TestClient(app) as client:
        current = client.get(path, headers=manager).json()
        assert current == original, "Event intake must not change the credit ledger"
        events = [row for row in client.get("/api/v1/credit-facilities/risk-events", headers=manager).json()
                  if row["facility_id"] == context["facility_id"]]
        alerts = [row for row in client.get("/api/v1/credit-facilities/alerts", headers=manager).json()
                  if row["facility_id"] == context["facility_id"] and row["alert_type"].startswith("risk_event:")]
        assert len(events) == len(alerts) == 1
        assert events[0]["id"] == winner["risk_event"]["id"]
        assert events[0]["linked_alert_id"] == alerts[0]["id"] == winner["alert"]["id"]
        assert alerts[0]["status"] == "open" and events[0]["status"] == "active"
        audit_response = client.get("/api/v1/audit-events", params={"aggregate_id": context["facility_id"]}, headers=auditor)
        assert audit_response.status_code == 200, audit_response.text
        audit = audit_response.json()
        assert audit[:-1] == before_audit and audit[-1]["event_type"] == "risk_event_ingested"
        assert audit[-1]["payload"]["risk_event_id"] == events[0]["id"]
        assert audit[-1]["previous_hash"] == before_audit[-1]["event_hash"]
        # Retrying the actual winner remains a read, even after the concurrent
        # attempt has rolled back its event, alert and audit writes.
        accepted_payload = next(row for row in payloads if row["description"] == winner["risk_event"]["description"])
        before_retry = _database_snapshot(database.engine)
        retried = client.post(path + "/risk-events", headers=manager, json=accepted_payload)
        assert retried.status_code == 201 and retried.json()["idempotent"] is True, retried.text
        assert retried.json()["risk_event"] == winner["risk_event"]
        assert _database_snapshot(database.engine) == before_retry
    for previous, row in zip([None, *audit[:-1]], audit):
        assert row["previous_hash"] == (previous["event_hash"] if previous else "")
        assert row["event_hash"] == audit_event_hash(event_id=row["id"], tenant_id=row["tenant_id"],
            scope_type=row["scope_type"], aggregate_type=row["aggregate_type"], aggregate_id=row["aggregate_id"],
            event_type=row["event_type"], actor=row["actor"], payload=row["payload"], previous_hash=row["previous_hash"])


def test_postgres_competing_reviews_preserve_winning_rating_and_alert(tmp_path):
    context = _complete_credit_workflow(tmp_path / "review-race-objects")
    path = f"/api/v1/credit-facilities/{context['facility_id']}"
    risk = {"Authorization": "Bearer dev-risk"}
    with database.SessionLocal() as session:
        facility = session.get(CreditFacilityRecord, context["facility_id"])
        facility.next_review_at = datetime.now(timezone.utc) - timedelta(days=1)
        session.commit()
    with TestClient(app) as client:
        scanned = client.post("/api/v1/credit-facilities/scan", headers=risk)
        assert scanned.status_code == 200, scanned.text
        original = client.get(path, headers=risk).json()
        before_audit = client.get("/api/v1/audit-events", params={"aggregate_id": context["facility_id"]}, headers=risk).json()
        alerts = [row for row in client.get("/api/v1/credit-facilities/alerts", headers=risk).json()
                  if row["facility_id"] == context["facility_id"] and row["alert_type"] == "review_due"]
        assert len(alerts) == 1 and alerts[0]["status"] == "open"
    payloads = [{"expected_row_version": original["row_version"], "rating": rating,
                 "next_review_days": days, "conclusion": f"合成复评{rating}"} for rating, days in (("AA", 30), ("BBB", 60))]
    responses = _race_api_writes(path + "/reviews", payloads,
        lambda row: isinstance(row, CreditFacilityRecord) and row.id == context["facility_id"], headers=risk)
    assert sorted(status for status, _ in responses) == [200, 409], responses
    winner = next(body for status, body in responses if status == 200)
    with TestClient(app) as client:
        current = client.get(path, headers=risk).json()
        assert current["rating"] == winner["rating"]
        assert current["next_review_at"] == winner["next_review_at"]
        assert current["row_version"] == original["row_version"] + 1
        for field in ("used_limit", "approved_limit", "payment_term_days", "status"):
            assert current[field] == original[field]
        current_alert = next(row for row in client.get("/api/v1/credit-facilities/alerts", headers=risk).json()
                             if row["id"] == alerts[0]["id"])
        assert current_alert["status"] == "resolved"
        assert current_alert["row_version"] == alerts[0]["row_version"] + 1
        audit = client.get("/api/v1/audit-events", params={"aggregate_id": context["facility_id"]}, headers=risk).json()
        assert audit[:-1] == before_audit and audit[-1]["event_type"] == "post_credit_review_completed"
        assert audit[-1]["payload"]["rating"] == current["rating"]
        assert datetime.fromisoformat(audit[-1]["payload"]["next_review_at"]) == datetime.fromisoformat(current["next_review_at"])
        assert audit[-1]["previous_hash"] == before_audit[-1]["event_hash"]
    for previous, row in zip([None, *audit[:-1]], audit):
        assert row["previous_hash"] == (previous["event_hash"] if previous else "")
        assert row["event_hash"] == audit_event_hash(event_id=row["id"], tenant_id=row["tenant_id"],
            scope_type=row["scope_type"], aggregate_type=row["aggregate_type"], aggregate_id=row["aggregate_id"],
            event_type=row["event_type"], actor=row["actor"], payload=row["payload"], previous_hash=row["previous_hash"])


@pytest.mark.parametrize("via_disposition", [False, True], ids=["direct-control", "alert-disposition"])
def test_postgres_competing_limit_reductions_are_atomic(tmp_path, via_disposition):
    context = _complete_credit_workflow(tmp_path / "limit-reduction-race-objects")
    path = f"/api/v1/credit-facilities/{context['facility_id']}"
    manager = {"Authorization": "Bearer dev-manager"}
    risk = {"Authorization": "Bearer dev-risk"}
    original_limit = Decimal(str(context["approved_limit"]))
    with TestClient(app) as client:
        facility = client.get(path, headers=risk).json()
        draw = client.post(path + "/transactions", headers=manager, json={
            "transaction_ref": "REDUCE-RACE-DRAW", "transaction_type": "drawdown", "amount": float(original_limit * Decimal("0.45")),
            "expected_row_version": facility["row_version"], "reason": "合成并发压降前占用"})
        assert draw.status_code == 200, draw.text
        facility = draw.json()["facility"]
        payloads = [{"expected_row_version": facility["row_version"], "action": "reduce_limit",
                     "target_limit": float(original_limit * ratio), "reason": "合成并发额度压降"}
                    for ratio in (Decimal("0.50"), Decimal("0.45"))]
        endpoint = path + "/controls"
        if via_disposition:
            event_response = client.post(path + "/risk-events", headers=manager, json={
                "external_event_id": "REDUCE-RACE-RISK", "event_type": "litigation", "source": "合成风险监控",
                "severity": "warning", "occurred_at": datetime.now(timezone.utc).isoformat(),
                "title": "合成并发风险处置", "description": "并发压降与风险闭环必须原子一致", "payload": {}})
            assert event_response.status_code == 201, event_response.text
            external = event_response.json()
            endpoint = f"/api/v1/credit-facilities/alerts/{external['alert']['id']}/dispose"
            payloads = [{"expected_alert_version": external["alert"]["row_version"], "expected_facility_version": facility["row_version"],
                         "action": "reduce_limit", "target_limit": row["target_limit"], "conclusion": row["reason"]} for row in payloads]
        before_audit = client.get("/api/v1/audit-events", params={"aggregate_id": facility["id"]}, headers=risk).json()
    responses = _race_api_writes(endpoint, payloads,
        lambda row: isinstance(row, AuditEventRecord) and row.aggregate_id == facility["id"] and row.event_type == "facility_reduce_limit",
        headers=risk)
    assert sorted(status for status, _ in responses) == [200, 409], responses
    winner = next(body for status, body in responses if status == 200)
    winning_facility = winner["facility"] if via_disposition else winner
    with TestClient(app) as client:
        current = client.get(path, headers=risk).json()
        assert current["approved_limit"] == winning_facility["approved_limit"]
        assert current["used_limit"] == facility["used_limit"]
        assert current["row_version"] == facility["row_version"] + 1
        assert current["status"] == facility["status"]
        alerts = client.get("/api/v1/credit-facilities/alerts", headers=risk).json()
        high = [row for row in alerts if row["facility_id"] == facility["id"] and row["alert_type"] == "high_utilization"]
        assert len(high) == 1 and high[0]["status"] == "open" and high[0]["severity"] == "critical"
        if via_disposition:
            assert next(row for row in alerts if row["id"] == external["alert"]["id"])["status"] == "resolved"
        audit = client.get("/api/v1/audit-events", params={"aggregate_id": facility["id"]}, headers=risk).json()
    assert audit[:len(before_audit)] == before_audit
    assert len(audit) == len(before_audit) + (2 if via_disposition else 1)
    for previous, row in zip([None, *audit[:-1]], audit):
        assert row["previous_hash"] == (previous["event_hash"] if previous else "")
        assert row["event_hash"] == audit_event_hash(event_id=row["id"], tenant_id=row["tenant_id"],
            scope_type=row["scope_type"], aggregate_type=row["aggregate_type"], aggregate_id=row["aggregate_id"],
            event_type=row["event_type"], actor=row["actor"], payload=row["payload"], previous_hash=row["previous_hash"])


@pytest.mark.parametrize("transaction_type,same_reference,different_amount,facility_status", [
    ("drawdown", False, False, "active"), ("drawdown", True, False, "active"), ("drawdown", True, True, "active"),
    ("repayment", False, False, "active"), ("repayment", True, False, "active"),
    ("repayment", False, False, "frozen"), ("repayment", True, False, "frozen"),
    ("repayment", False, False, "expired"), ("repayment", True, False, "expired"),
], ids=["competing-drawdowns", "duplicate-drawdown", "conflicting-reference", "competing-repayments", "duplicate-repayment",
        "frozen-competing-repayments", "frozen-duplicate-repayment", "expired-competing-repayments", "expired-duplicate-repayment"])
def test_postgres_credit_transaction_races(tmp_path, transaction_type, same_reference, different_amount, facility_status):
    context = _complete_credit_workflow(tmp_path / "credit-race-objects")
    path = f"/api/v1/credit-facilities/{context['facility_id']}"
    manager = {"Authorization": "Bearer dev-manager"}
    amount = (Decimal(str(context["approved_limit"])) * Decimal("0.95")).quantize(Decimal("0.01"))
    with TestClient(app) as client:
        facility = client.get(path, headers=manager).json()
        if transaction_type == "repayment":
            draw = client.post(path + "/transactions", headers=manager, json={
                "transaction_ref": "RACE-SETUP-DRAW", "transaction_type": "drawdown", "amount": float(amount),
                "expected_row_version": facility["row_version"], "reason": "合成并发回款前占用额度"})
            assert draw.status_code == 200
            facility = draw.json()["facility"]
        if facility_status == "frozen":
            frozen = client.post(path + "/controls", headers={"Authorization": "Bearer dev-risk"}, json={
                "expected_row_version": facility["row_version"], "action": "freeze", "reason": "合成冻结回款并发验证"})
            assert frozen.status_code == 200, frozen.text
            facility = frozen.json()
        elif facility_status == "expired":
            with database.SessionLocal() as session:
                record = session.get(CreditFacilityRecord, facility["id"])
                record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
                session.commit()
            scanned = client.post("/api/v1/credit-facilities/scan", headers={"Authorization": "Bearer dev-risk"})
            assert scanned.status_code == 200, scanned.text
            facility = client.get(path, headers=manager).json()
        assert facility["status"] == facility_status
        before_audit = client.get("/api/v1/audit-events", params={"aggregate_id": context["facility_id"]},
            headers={"Authorization": "Bearer dev-auditor"}).json()
    payloads = [{"transaction_ref": f"RACE-TRANSACTION-{0 if same_reference else index}",
        "transaction_type": transaction_type, "amount": float(amount / 2 if different_amount and index else amount),
        "expected_row_version": facility["row_version"], "reason": "合成并发额度交易"} for index in range(2)]
    references = {payload["transaction_ref"] for payload in payloads}
    responses = _race_api_writes(path + "/transactions", payloads,
        lambda row: isinstance(row, CreditUsageRecord) and row.transaction_ref in references)
    if same_reference and not different_amount:
        assert [status for status, _ in responses] == [200, 200], responses
        assert sorted(body["idempotent"] for _, body in responses) == [False, True]
        assert len({body["transaction"]["id"] for _, body in responses}) == 1
    else:
        assert sorted(status for status, _ in responses) == [200, 409], responses
    winner = next(body for status, body in responses if status == 200 and not body["idempotent"])
    applied = Decimal(str(winner["transaction"]["amount"]))
    expected_used = Decimal(str(facility["used_limit"])) + (applied if transaction_type == "drawdown" else -applied)
    with TestClient(app) as client:
        current = client.get(path, headers=manager).json()
        assert Decimal(str(current["used_limit"])) == expected_used
        assert 0 <= expected_used <= Decimal(str(context["approved_limit"]))
        assert Decimal(str(current["available_limit"])) == Decimal(str(context["approved_limit"])) - expected_used
        assert current["row_version"] == facility["row_version"] + 1
        assert current["status"] == facility_status
        assert current["expires_at"] == facility["expires_at"]
        assert current["payment_term_days"] == context["payment_term_days"]
        assert len(current["transactions"]) == (4 if transaction_type == "repayment" else 3)
        audit = client.get("/api/v1/audit-events", params={"aggregate_id": context["facility_id"]},
            headers={"Authorization": "Bearer dev-auditor"}).json()
        alerts = [row for row in client.get("/api/v1/credit-facilities/alerts", headers=manager).json()
                  if row["facility_id"] == context["facility_id"] and row["alert_type"] == "high_utilization"]
    had_high_utilization = transaction_type == "repayment" or expected_used == amount
    assert len(alerts) == (1 if had_high_utilization else 0)
    if alerts:
        assert alerts[0]["status"] == ("resolved" if transaction_type == "repayment" else "open")
    assert len(audit) == len(before_audit) + 1
    assert audit[:-1] == before_audit
    assert audit[-1]["payload"]["transaction_id"] == winner["transaction"]["id"]
    for previous, row in zip([None, *audit[:-1]], audit):
        assert row["previous_hash"] == (previous["event_hash"] if previous else "")
        assert row["event_hash"] == audit_event_hash(event_id=row["id"], tenant_id=row["tenant_id"],
            scope_type=row["scope_type"], aggregate_type=row["aggregate_type"], aggregate_id=row["aggregate_id"],
            event_type=row["event_type"], actor=row["actor"], payload=row["payload"], previous_hash=row["previous_hash"])
    with database.SessionLocal() as session:
        record = session.get(CreditFacilityRecord, context["facility_id"])
        assert record.used_limit == expected_used
        rows = session.scalars(select(CreditUsageRecord).where(CreditUsageRecord.transaction_ref.in_(
            [payload["transaction_ref"] for payload in payloads]))).all()
        assert len(rows) == 1 and rows[0].balance_after == expected_used


def _decision_payload(request_id):
    return {
        "request_id": request_id,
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
        "metadata": {"source_system": "postgres-ci", "scenario": "approval_race"},
    }


def test_decision_to_approval_is_idempotent_under_postgres_race() -> None:
    counterparty_id = "cp_supplier_low_001"
    request_id = "POSTGRES-DECISION-APPROVAL-RACE-001"
    decision_payload = _decision_payload(request_id)
    with TestClient(app) as client:
        decision = client.post(
            "/api/v1/decisions",
            headers={"Authorization": "Bearer dev-integration"},
            json=decision_payload,
        )
    assert decision.status_code == 200, decision.text
    assert decision.json()["decision"]["ok"] is True
    assert decision.json()["decision"]["final_admission"] in {"approve", "manual_review"}

    approval_payload = {
        "counterparty_id": counterparty_id,
        "decision_request_id": request_id,
    }

    with database.SessionLocal() as session:
        decision_id = session.scalar(select(DecisionExecutionRecord.id).where(DecisionExecutionRecord.request_id == request_id))
    responses = _race_api_writes("/api/v1/approval-cases", [approval_payload, approval_payload],
        lambda row: isinstance(row, ApprovalCaseRecord) and row.decision_execution_id == decision_id)

    assert [status for status, _ in responses] == [201, 201]
    case_ids = {body["case_id"] for _, body in responses}
    assert len(case_ids) == 1
    assert sorted(body["idempotent"] for _, body in responses) == [False, True]

    with database.SessionLocal() as session:
        assert session.scalar(select(func.count(DecisionExecutionRecord.id))) == 1
        assert session.scalar(select(func.count(ApprovalCaseRecord.case_id))) == 1
        case = session.scalar(select(ApprovalCaseRecord).where(ApprovalCaseRecord.case_id == next(iter(case_ids))))
        assert case is not None
        assert case.decision_execution_id is not None


def _require_empty_restore_target(engine):
    with engine.connect() as connection, connection.begin():
        connection.execute(text("SET TRANSACTION READ ONLY"))
        inspector = inspect(connection)
        assert set(inspector.get_schema_names()) <= {"public", "information_schema", "pg_catalog"}, "Restore target has user schemas"
        assert not inspector.get_table_names(schema="public"), "Restore target is not empty"
        assert not inspector.get_view_names(schema="public"), "Restore target has views"
        assert not inspector.get_sequence_names(schema="public"), "Restore target has sequences"


def _database_snapshot(engine):
    with engine.connect() as connection, connection.begin():
        connection.execute(text("SET TRANSACTION READ ONLY"))
        counts = {name: connection.scalar(select(func.count()).select_from(table))
                  for name, table in database.Base.metadata.tables.items()}
        decisions = connection.execute(select(
            DecisionExecutionRecord.id, DecisionExecutionRecord.tenant_id, DecisionExecutionRecord.request_hash,
            DecisionExecutionRecord.input_hash, DecisionExecutionRecord.assets_hash, DecisionExecutionRecord.result_hash,
            DecisionExecutionRecord.trace_hash, DecisionExecutionRecord.evidence_hash,
            DecisionExecutionRecord.normalized_input_json, DecisionExecutionRecord.asset_snapshot_json,
            DecisionExecutionRecord.result_json, DecisionExecutionRecord.trace_json,
        ).order_by(DecisionExecutionRecord.id)).all()
        approvals = connection.execute(select(
            ApprovalCaseRecord.case_id, ApprovalCaseRecord.tenant_id, ApprovalCaseRecord.decision_execution_id,
            ApprovalCaseRecord.status, ApprovalCaseRecord.case_data,
        ).order_by(ApprovalCaseRecord.case_id)).all()
        credit_assets = {}
        for model in (RatingRunRecord, ModelSnapshotRecord, CreditFacilityRecord, CreditUsageRecord, DocumentRecord,
                      CreditReportRecord, SupervisedValidationAttachmentRecord, ModelValidationReportIssuanceRecord, ModelChangeRecord,
                      DecisionVarianceRecord, AuditEventRecord, FacilityAlertRecord, FacilityControlConditionRecord,
                      FacilityControlExtensionRecord, NotificationRecord, RiskEventRecord):
            table = model.__table__
            credit_assets[table.name] = connection.execute(select(table).order_by(*table.primary_key.columns)).all()
        return counts, decisions, approvals, credit_assets


def _assert_only_download_audits(before, after, document_ids, *, subject="risk-demo", client_id="platform-console", attachment_ids=()):
    """Exact snapshot comparison permitting only the expected immutable appends."""
    expected = Counter(("document", value) for value in document_ids)
    expected.update(("model_validation_attachment", value) for value in attachment_ids)
    audit_table = AuditEventRecord.__tablename__
    counts = dict(before[0])
    counts[audit_table] += sum(expected.values())
    assert after[0] == counts
    assert after[1:3] == before[1:3]
    assert {k: v for k, v in after[3].items() if k != audit_table} == {
        k: v for k, v in before[3].items() if k != audit_table}
    prior = {row.id: row for row in before[3][audit_table]}
    current = {row.id: row for row in after[3][audit_table]}
    assert {key: current[key] for key in prior} == prior
    appended = [row for key, row in current.items() if key not in prior]
    assert Counter((row.aggregate_type, row.aggregate_id) for row in appended) == expected
    documents = {row.id: row for row in before[3][DocumentRecord.__tablename__]}
    attachments = {row.id: row for row in before[3][SupervisedValidationAttachmentRecord.__tablename__]}
    for row in appended:
        assert row.actor == subject
        if row.aggregate_type == "document":
            document = documents[row.aggregate_id]
            assert row.event_type == "document_download_prepared" and row.tenant_id == document.tenant_id
            assert row.payload == {
                "tenant_id": document.tenant_id, "client_id": client_id, "subject": subject,
                "document_id": document.id, "counterparty_id": document.counterparty_id,
                "case_id": document.case_id, "document_row_version": document.row_version,
                "sha256": document.sha256, "size_bytes": document.size_bytes,
                "object_version_id": document.object_version_id,
            }
        else:
            attachment = attachments[row.aggregate_id]
            assert row.event_type == "model_validation_attachment_downloaded" and row.tenant_id == attachment.tenant_id
            assert row.payload == {"tenant_id": attachment.tenant_id, "sha256": attachment.sha256,
                                   "object_version_id": attachment.object_version_id}
        assert row.event_hash == audit_event_hash(event_id=row.id, **{
            key: getattr(row, key) for key in ("tenant_id", "scope_type", "aggregate_type", "aggregate_id", "event_type", "actor", "payload", "previous_hash")})
    for aggregate_type, aggregate_id in expected:
        chain = [row for row in current.values() if row.aggregate_type == aggregate_type and row.aggregate_id == aggregate_id]
        by_parent = {row.previous_hash: row for row in chain}
        assert len(by_parent) == len(chain), "Download audit chain forked"
        parent, visited = "", set()
        while parent in by_parent:
            row = by_parent[parent]
            assert row.id not in visited, "Download audit chain cycle"
            visited.add(row.id)
            parent = row.event_hash
        assert len(visited) == len(chain), "Download audit chain is disconnected"


def test_postgres_concurrent_document_downloads_append_one_linear_audit_chain(tmp_path):
    from backend.dependencies import get_object_storage
    objects = LocalObjectStorage(tmp_path / "concurrent-downloads")
    app.dependency_overrides[get_object_storage] = lambda: objects
    try:
        with TestClient(app) as client:
            content = b"%PDF-1.7\nsynthetic-concurrent-download"
            uploaded = client.post("/api/v1/documents", headers={"Authorization": "Bearer dev-manager"},
                data={"counterparty_id": "cp_supplier_low_001", "document_type": "营业执照"},
                files={"file": ("concurrent.pdf", content, "application/pdf")})
            assert uploaded.status_code == 201, uploaded.text
            document = uploaded.json()
            before = _database_snapshot(database.engine)
            # Align every body read so appends contend on the same real PG row.
            rendezvous = Barrier(6)
            original_get = objects.get
            def synchronized_read(key):
                result = original_get(key)
                rendezvous.wait(timeout=15)
                return result
            objects.get = synchronized_read
            def download(_):
                return client.get(f"/api/v1/documents/{document['id']}/download", headers={"Authorization": "Bearer dev-risk"})
            with ThreadPoolExecutor(max_workers=6) as pool:
                responses = list(pool.map(download, range(6)))
            assert all(response.status_code == 200 and response.content == content for response in responses)
            assert len({response.headers["x-download-audit-id"] for response in responses}) == 6
            after = _database_snapshot(database.engine)
            _assert_only_download_audits(before, after, [document["id"]] * 6)
            rows = {row.id: row for row in after[3][AuditEventRecord.__tablename__]}
            for response in responses:
                assert response.headers["x-download-audit-hash"] == rows[response.headers["x-download-audit-id"]].event_hash
    finally:
        app.dependency_overrides.pop(get_object_storage, None)


@pytest.fixture
def validation_attachment(tmp_path, seeded_database):
    """Own only this synthetic fixture's evidence; never reuse customer rows."""
    from backend.dependencies import get_object_storage
    from backend.supervised_validation_attachment_repository import SupervisedValidationAttachmentRepository
    objects = LocalObjectStorage(tmp_path / "validation-objects")
    content = b"%PDF-1.7\nsynthetic-validation-concurrency-259"
    with database.SessionLocal() as session:
        change = ModelChangeRecord(id=str(uuid4()), template_key="general", base_version="v1", candidate_version="v2",
            status="draft", config_json={}, validation_json={}, impact_json={}, comparison_evidence_json={},
            change_reason="隔离验证附件并发检查", created_by="maker", created_by_name="合成制作者", entity_type="model")
        session.add(change)
        session.commit()
        change_id = change.id
        item = SupervisedValidationAttachmentRepository(session, objects).upload(
            "tenant-demo-hengxin", change_id, "合成验证报告.pdf", "application/pdf", content, "maker", "合成制作者")
    previous = app.dependency_overrides.get(get_object_storage)
    app.dependency_overrides[get_object_storage] = lambda: objects
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            yield objects, content, item, client
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_object_storage, None)
        else:
            app.dependency_overrides[get_object_storage] = previous
        # This fixture's exact generated records only; files remain in the new
        # pytest evidence directory. The existing suite clears its own audits.
        with database.SessionLocal() as session:
            session.execute(ModelValidationReportIssuanceRecord.__table__.delete().where(ModelValidationReportIssuanceRecord.model_change_id == change_id))
            session.execute(SupervisedValidationAttachmentRecord.__table__.delete().where(SupervisedValidationAttachmentRecord.id == item["id"]))
            session.execute(ModelChangeRecord.__table__.delete().where(ModelChangeRecord.id == change_id))
            session.commit()


def _validation_command(client, item, operation):
    path = "/api/v1/model-governance/supervised-validation/attachments/" + item["id"]
    headers = {"Authorization": "Bearer dev-model-admin"}
    if operation == "revoke":
        return client.post(path + "/revoke", headers=headers, params={"reason": "仅合成并发撤销验收"})
    return client.post(path + "/scan", headers=headers, json={"expected_row_version": item["row_version"],
        "scan_status": "rejected" if operation == "scan" else "passed", "scan_engine": "synthetic-scanner",
        "result_reason": "本机合成并发回写，不是真实扫描服务"})


def _pause_first_validation_read(objects):
    reached, release = Event(), Event()
    original = objects.get
    def read(key):
        content = original(key)
        if not reached.is_set():
            reached.set()
            assert release.wait(timeout=20), "Competing validation command did not finish"
        return content
    objects.get = read
    return reached, release


@pytest.fixture
def supervised_model(validation_attachment):
    """Real comparison execution plus synthetic independent review, never customer evidence."""
    from copy import deepcopy
    from backend.repository import DemoRepository, ModelGovernanceRepository, content_hash
    from tests.test_api import ApiTest
    objects, content, item, client = validation_attachment
    item = _validation_command(client, item, "passed").json()
    with database.SessionLocal() as session:
        change = session.get(ModelChangeRecord, item["model_change_id"])
        change.created_by = "model-demo"
        config = deepcopy(DemoRepository().get_template("general"))
        change.base_version = config["version"]
        config["version"] = change.candidate_version
        change.config_json = config
        change.validation_json = {"valid": True, "config_hash": content_hash(config),
            "model_risk": {"release_gate": {"passed": True, "summary": "合成并发场景"}}}
        evidence = {"tenant_id": "tenant-demo-hengxin", "evaluation_id": "synthetic-concurrency-260",
            "report_hash": "a" * 64, "report_template_version": "supervised-model-validation-v2", "evidence_level": "supervised",
            "independent_validation": {"status": "approved", "risk_level": "medium",
                "attachments": [{"attachment_id": item["id"], "sha256": item["sha256"]}]},
            "release_approval": {"status": "pending"}}
        change.supervised_validation_evidence_json = evidence
        change.supervised_validation_binding_hash = content_hash(evidence)
        session.commit()
        view = ModelGovernanceRepository(session).get_change(change.id)
    helper = ApiTest()
    helper.client, helper.counterparty = client, DemoRepository().list_counterparties()[0]
    try:
        view = helper._bind_model_comparison(view, {"Authorization": "Bearer dev-model-admin"})
        yield objects, content, item, client, view
    finally:
        from backend.db_models import ModelReleaseRecord, RuleCenterReplayComparisonRun
        with database.SessionLocal() as session:
            session.execute(ModelReleaseRecord.__table__.delete().where(ModelReleaseRecord.source_change_id == view["id"]))
            session.execute(RuleCenterReplayComparisonRun.__table__.delete().where(RuleCenterReplayComparisonRun.challenger_change_id == view["id"]))
            session.commit()


def _signed_model(context, *, reissue=False):
    objects, _, _, _, view = context
    from backend.model_validation_issuance_repository import ModelValidationIssuanceRepository
    with database.SessionLocal() as session:
        repo = ModelValidationIssuanceRepository(session, objects)
        issued = repo.issue("tenant-demo-hengxin", view["id"], "validator", "合成验证人")
        if reissue:
            issued = repo.revoke("tenant-demo-hengxin", issued["id"], issued["row_version"], "合成换发准备", "revoker", "合成撤销人")
        return issued


@pytest.mark.parametrize("action", ["issue", "reissue"])
@pytest.mark.parametrize("operation", ["revoke", "scan"])
def test_postgres_validation_signing_rechecks_after_storage(supervised_model, action, operation):
    objects, _, item, client, view = supervised_model
    source = _signed_model(supervised_model, reissue=True) if action == "reissue" else None
    reached, release = _pause_first_validation_read(objects)
    def sign():
        from backend.model_validation_issuance_repository import ModelValidationIssuanceRepository
        with database.SessionLocal() as session:
            repo = ModelValidationIssuanceRepository(session, objects)
            try:
                if source:
                    return repo.reissue("tenant-demo-hengxin", source["id"], source["row_version"], "合成换发", "third", "换发人")
                return repo.issue("tenant-demo-hengxin", view["id"], "validator", "合成验证人")
            except (ValueError, ConcurrentUpdateError) as exc:
                session.rollback()
                return exc
    with ThreadPoolExecutor(max_workers=1) as pool:
        delayed = pool.submit(sign)
        try:
            assert reached.wait(timeout=20)
            assert _validation_command(client, item, operation).status_code == 200
            committed = _database_snapshot(database.engine)
        finally:
            release.set()
        result = delayed.result(timeout=20)
    assert isinstance(result, (ValueError, ConcurrentUpdateError)), "Signed an attachment after its invalidation committed"
    assert _database_snapshot(database.engine) == committed, "Stale signing changed evidence, registry or audit"


@pytest.mark.parametrize("action", ["submit", "publish"])
@pytest.mark.parametrize("operation", ["revoke", "scan"])
def test_postgres_validation_unversioned_attachments_gate(supervised_model, action, operation):
    from backend.repository import DemoRepository, ModelGovernanceRepository
    _, _, item, client, view = supervised_model
    issued = _signed_model(supervised_model)
    assert "object_version_id" not in issued["package"]["attachments"][0]
    with database.SessionLocal() as session:
        repo = ModelGovernanceRepository(session)
        if action == "publish":
            view = repo.submit_change(view["id"], view["row_version"], "model-demo", "合成制作者")
    assert _validation_command(client, item, operation).status_code == 200
    before = _database_snapshot(database.engine)
    with database.SessionLocal() as session:
        repo = ModelGovernanceRepository(session)
        with pytest.raises(ValueError, match="附件"):
            if action == "submit":
                repo.submit_change(view["id"], view["row_version"], "model-demo", "合成制作者")
            else:
                repo.review_change(view["id"], view["row_version"], "approve", "合成发布", "reviewer", "合成复核人", DemoRepository())
        session.rollback()
    assert _database_snapshot(database.engine) == before


def _prepare_validation_action(context, action):
    from copy import deepcopy
    from backend.model_validation_issuance_repository import ModelValidationIssuanceRepository
    from backend.repository import DemoRepository, ModelGovernanceRepository, content_hash
    objects, _, _, _, view = context
    source = _signed_model(context, reissue=action == "reissue") if action in {"revoke", "reissue", "submit", "publish"} else None
    with database.SessionLocal() as session:
        repo = ModelGovernanceRepository(session)
        if action == "publish":
            view = repo.submit_change(view["id"], view["row_version"], "model-demo", "合成制作者")
        if action == "approval":
            record = session.get(ModelChangeRecord, view["id"])
            evidence = deepcopy(record.supervised_validation_evidence_json)
            evidence["independent_validation"]["status"] = "pending"
            record.supervised_validation_evidence_json = evidence
            record.supervised_validation_binding_hash = content_hash(evidence)
            session.commit()
            view = repo.get_change(record.id)
    def execute(session):
        issuance = ModelValidationIssuanceRepository(session, objects)
        governance = ModelGovernanceRepository(session)
        if action == "issue":
            return issuance.issue("tenant-demo-hengxin", view["id"], "validator", "合成验证人")
        if action == "revoke":
            return issuance.revoke("tenant-demo-hengxin", source["id"], source["row_version"], "合成签发撤销", "revoker", "合成撤销人")
        if action == "reissue":
            return issuance.reissue("tenant-demo-hengxin", source["id"], source["row_version"], "合成换发", "third", "合成换发人")
        if action == "approval":
            return governance.review_supervised_validation(view["id"], {
                "expected_row_version": view["row_version"], "expected_binding_hash": view["supervised_validation_evidence"]["binding_hash"],
                "decision": "approve", "risk_level": "medium", "opinion": "合成独立验证批准",
                "report_template_version": "supervised-model-validation-v2",
                "attachments": view["supervised_validation_evidence"]["independent_validation"]["attachments"],
            }, "validator", "合成验证人", "tenant-demo-hengxin")
        if action == "submit":
            return governance.submit_change(view["id"], view["row_version"], "model-demo", "合成制作者")
        return governance.review_change(view["id"], view["row_version"], "approve", "合成发布", "reviewer", "合成复核人", DemoRepository())
    event_type = {"issue": "model_validation_report_issued", "revoke": "model_validation_report_revoked", "reissue": "model_validation_report_reissued",
        "approval": "supervised_validation_approved", "submit": "model_change_submitted", "publish": "model_change_published"}[action]
    return execute, event_type, source


def _validation_http_command(context, action, source):
    _, _, item, client, view = context
    with database.SessionLocal() as session:
        change = session.get(ModelChangeRecord, view["id"])
        version, binding = change.row_version, change.supervised_validation_binding_hash
    path = "/api/v1/model-governance/changes/" + view["id"]
    identity = "dev-model-admin" if action == "submit" else "dev-risk"
    if action == "issue":
        path, body = path + "/validation-issuances", None
    elif action in {"revoke", "reissue"}:
        path = "/api/v1/model-governance/validation-issuances/" + source["id"] + "/" + action
        body = {"expected_row_version": source["row_version"], "reason": "仅合成数据库事务故障注入验证"}
    elif action == "approval":
        path += "/supervised-validation/review"
        body = {"expected_row_version": version, "expected_binding_hash": binding, "decision": "approve",
            "risk_level": "medium", "opinion": "仅本机合成独立验证，不代表客户机构批准",
            "attachments": [{"attachment_id": item["id"], "sha256": item["sha256"], "name": item["name"], "reference": item["reference"]}]}
    elif action == "submit":
        path, body = path + "/submit", {"expected_row_version": version}
    else:
        path, body = path + "/review", {"expected_row_version": version, "decision": "publish", "comment": "仅合成数据库事务验证"}
    return lambda: client.post(path, headers={"Authorization": "Bearer " + identity}, json=body)


@pytest.mark.parametrize("action", ["issue", "revoke", "reissue", "approval", "submit", "publish"])
@pytest.mark.parametrize("phase", ["read", "audit", "commit", "response"])
def test_postgres_validation_governance_database_failure_rolls_back(supervised_model, monkeypatch, action, phase):
    from sqlalchemy.exc import OperationalError
    _assert_validation_database_failure(supervised_model, monkeypatch, action, phase, OperationalError, 503)


@pytest.mark.parametrize("action", ["issue", "revoke", "reissue", "approval", "submit", "publish"])
@pytest.mark.parametrize("phase", ["audit", "commit"])
def test_postgres_validation_governance_conflicts_roll_back(supervised_model, monkeypatch, action, phase):
    from sqlalchemy.exc import IntegrityError
    _assert_validation_database_failure(supervised_model, monkeypatch, action, phase, IntegrityError, 409)


def _assert_validation_database_failure(supervised_model, monkeypatch, action, phase, error_type, expected_status):
    from backend.model_validation_issuance_repository import ModelValidationIssuanceRepository
    from backend.repository import ModelGovernanceRepository
    _, target, source = _prepare_validation_action(supervised_model, action)
    command = _validation_http_command(supervised_model, action, source)
    before = _database_snapshot(database.engine)
    original = AuditRepository.append
    touched = []
    def failure():
        touched.append(phase)
        return error_type("private-synthetic-sql", {}, RuntimeError("private-database-endpoint"))
    def audit(repo, aggregate_type, aggregate_id, event_type, actor, payload):
        result = original(repo, aggregate_type, aggregate_id, event_type, actor, payload)
        if event_type == target:
            repo.session.info["governance_fault_261"] = True
            if phase == "audit": raise failure()
        return result
    def read(execution):
        if phase == "read" and execution.is_select and any(item.get("entity") in {ModelChangeRecord, ModelValidationReportIssuanceRecord}
                for item in execution.statement.column_descriptions):
            raise failure()
    def commit(session):
        if phase == "commit" and session.info.get("governance_fault_261"): raise failure()
    original_issuance_view = ModelValidationIssuanceRepository._view
    original_change_view = ModelGovernanceRepository._change_to_dict
    def issuance_view(repo, *args, **kwargs):
        if phase == "response" and repo.session.info.get("governance_fault_261"): raise failure()
        return original_issuance_view(repo, *args, **kwargs)
    def change_view(repo, *args, **kwargs):
        if phase == "response" and repo.session.info.get("governance_fault_261"): raise failure()
        return original_change_view(repo, *args, **kwargs)
    monkeypatch.setattr(AuditRepository, "append", audit)
    monkeypatch.setattr(ModelValidationIssuanceRepository, "_view", issuance_view)
    monkeypatch.setattr(ModelGovernanceRepository, "_change_to_dict", change_view)
    event.listen(database.SessionLocal, "do_orm_execute", read)
    event.listen(database.SessionLocal, "before_commit", commit)
    try:
        response = command()
    finally:
        event.remove(database.SessionLocal, "do_orm_execute", read)
        event.remove(database.SessionLocal, "before_commit", commit)
    assert touched == [phase], "Fault did not reach the selected operation boundary"
    assert response.status_code == expected_status, response.text
    if expected_status == 503:
        assert response.json()["reason_code"] == "model_governance_unavailable"
        assert "核对" in response.json()["detail"]
    assert "private-" not in response.text
    assert _database_snapshot(database.engine) == before, "Failed governance command left metadata, release or audit changes"


@pytest.mark.parametrize("action", ["issue", "revoke", "reissue", "approval", "submit", "publish"])
def test_postgres_validation_governance_no_queries_after_commit(supervised_model, monkeypatch, action):
    from sqlalchemy.exc import OperationalError
    _, target, source = _prepare_validation_action(supervised_model, action)
    command = _validation_http_command(supervised_model, action, source)
    original, commits, reads = AuditRepository.append, [], []
    def audit(repo, aggregate_type, aggregate_id, event_type, actor, payload):
        result = original(repo, aggregate_type, aggregate_id, event_type, actor, payload)
        if event_type == target: repo.session.info["governance_response_261"] = True
        return result
    def committed(session):
        if session.info.get("governance_response_261"):
            commits.append(True)
            session.info["governance_committed_261"] = True
    def read(execution):
        if execution.session.info.get("governance_committed_261"):
            reads.append(True)
            raise OperationalError("synthetic-postcommit", {}, RuntimeError("private-postcommit-db"))
    monkeypatch.setattr(AuditRepository, "append", audit)
    event.listen(database.SessionLocal, "after_commit", committed)
    event.listen(database.SessionLocal, "do_orm_execute", read)
    try:
        response = command()
    finally:
        event.remove(database.SessionLocal, "after_commit", committed)
        event.remove(database.SessionLocal, "do_orm_execute", read)
    assert response.status_code == (201 if action in {"issue", "reissue"} else 200), response.text
    assert commits == [True] and reads == [], "Successful governance command queried after commit"
    with database.SessionLocal() as session:
        rows = session.scalars(select(AuditEventRecord).where(AuditEventRecord.event_type == target)).all()
        assert len(rows) == 1


@pytest.mark.parametrize("action", ["issue", "revoke", "reissue", "approval", "submit", "publish"])
def test_postgres_validation_governance_commit_acknowledgement_is_uncertain(supervised_model, monkeypatch, action):
    from sqlalchemy.exc import OperationalError
    _, target, source = _prepare_validation_action(supervised_model, action)
    command = _validation_http_command(supervised_model, action, source)
    original_audit, original_commit = AuditRepository.append, database.SessionLocal.class_.commit
    committed = []
    def audit(repo, aggregate_type, aggregate_id, event_type, actor, payload):
        result = original_audit(repo, aggregate_type, aggregate_id, event_type, actor, payload)
        if event_type == target: repo.session.info["governance_ack_261"] = True
        return result
    def commit(session):
        original_commit(session)
        if session.info.pop("governance_ack_261", False):
            committed.append(_database_snapshot(database.engine))
            raise OperationalError("synthetic-lost-acknowledgement", {}, RuntimeError("private-commit-ack"))
    monkeypatch.setattr(AuditRepository, "append", audit)
    monkeypatch.setattr(database.SessionLocal.class_, "commit", commit)
    response = command()
    assert response.status_code == 503, response.text
    assert response.json()["reason_code"] == "model_governance_unavailable"
    assert "核对" in response.json()["detail"] and "private-" not in response.text
    assert len(committed) == 1 and _database_snapshot(database.engine) == committed[0], "Lost acknowledgement altered or replayed a committed command"
    with database.SessionLocal() as session:
        assert len(session.scalars(select(AuditEventRecord).where(AuditEventRecord.event_type == target)).all()) == 1


def _assert_validation_commit_serializes(context, monkeypatch, action, operation):
    from backend.model_validation_issuance_repository import ModelValidationIssuanceRepository
    from backend.supervised_validation_attachment_repository import SupervisedValidationAttachmentRepository
    objects, _, item, _, view = context
    execute, target_event, source = _prepare_validation_action(context, action)
    reached, release, started = Event(), Event(), Event()
    owner_pid, worker_pid, locked_statements = [], [], []
    original = AuditRepository.append
    def pause(audit, aggregate_type, aggregate_id, event_type, actor, payload):
        value = original(audit, aggregate_type, aggregate_id, event_type, actor, payload)
        if event_type == target_event and (aggregate_id == view["id"] or payload.get("model_change_id") == view["id"]):
            reached.set()
            assert release.wait(timeout=20), "Governance commit was not released"
        return value
    monkeypatch.setattr(AuditRepository, "append", pause)
    def observe(connection, cursor, statement, parameters, context, executemany):
        if worker_pid and connection.connection.driver_connection.info.backend_pid == worker_pid[0] and "FOR UPDATE" in statement:
            locked_statements.append(statement)
    def command():
        with database.SessionLocal() as session:
            owner_pid.append(session.scalar(text("SELECT pg_backend_pid()")))
            return execute(session)
    def invalidate():
        with database.SessionLocal() as session:
            worker_pid.append(session.scalar(text("SELECT pg_backend_pid()")))
            started.set()
            if operation == "issuance":
                return ModelValidationIssuanceRepository(session, objects).revoke("tenant-demo-hengxin", source["id"],
                    source["row_version"], "合成签发撤销竞争", "revoker", "合成撤销人")
            repo = SupervisedValidationAttachmentRepository(session, objects)
            if operation == "revoke":
                return repo.revoke("tenant-demo-hengxin", item["id"], "合成附件撤销竞争", "commander")
            return repo.update_scan("tenant-demo-hengxin", item["id"], item["row_version"],
                "rejected", "synthetic", "合成扫描回退", "commander", "合成扫描器")
    event.listen(database.engine, "before_cursor_execute", observe)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            committing = pool.submit(command)
            try:
                assert reached.wait(timeout=20)
                invalidating = pool.submit(invalidate)
                assert started.wait(timeout=20)
                deadline, waiting = time.monotonic() + 10, None
                while time.monotonic() < deadline and not invalidating.done():
                    with database.engine.connect() as connection:
                        row = connection.execute(text("SELECT wait_event_type,query,pg_blocking_pids(pid) AS blockers FROM pg_stat_activity WHERE pid=:pid"), {"pid": worker_pid[0]}).first()
                    if row and row.wait_event_type == "Lock" and owner_pid[0] in row.blockers:
                        waiting = row.query
                        break
                    Event().wait(0.01)
                table = "model_changes" if operation == "issuance" else "supervised_validation_attachments"
                assert waiting and waiting.lstrip().startswith("SELECT " + table + "."), "Invalidation did not wait on the evidence row"
                assert any(table in statement and "FOR UPDATE" in statement for statement in locked_statements)
            finally:
                release.set()
            result = committing.result(timeout=20)
            invalidated = invalidating.result(timeout=20)
    finally:
        event.remove(database.engine, "before_cursor_execute", observe)
    if action in {"issue", "reissue"}:
        assert result["signature_valid"] and result["package_hash_valid"]
    else:
        assert result["status"] == {"approval": "draft", "submit": "pending_review", "publish": "published"}[action]
    assert invalidated["status"] == ("revoked" if operation in {"revoke", "issuance"} else "active")
    if operation == "scan":
        assert invalidated["scan_status"] == "rejected"
    with database.SessionLocal() as session:
        events = session.scalars(select(AuditEventRecord).order_by(AuditEventRecord.created_at, AuditEventRecord.id)).all()
        first = next(row for row in events if row.event_type == target_event)
        last = next(row for row in reversed(events) if row.event_type == {
            "revoke": "model_validation_attachment_revoked", "scan": "model_validation_attachment_scanned",
            "issuance": "model_validation_report_revoked"}[operation])
        assert last.created_at >= first.created_at
        if source:
            frozen = session.get(ModelValidationReportIssuanceRecord, source["id"])
            assert frozen.package_json == source["package"] and frozen.package_hash == source["package_hash"] and frozen.signature == source["signature"]
        for row in events:
            assert row.event_hash == audit_event_hash(event_id=row.id, **{key: getattr(row, key) for key in (
                "tenant_id", "scope_type", "aggregate_type", "aggregate_id", "event_type", "actor", "payload", "previous_hash")})


@pytest.mark.parametrize("action", ["issue", "reissue", "approval", "submit", "publish"])
@pytest.mark.parametrize("operation", ["revoke", "scan"])
def test_postgres_validation_governance_commit_serializes_commands(supervised_model, monkeypatch, action, operation):
    _assert_validation_commit_serializes(supervised_model, monkeypatch, action, operation)


@pytest.mark.parametrize("action", ["submit", "publish"])
def test_postgres_validation_release_serializes_issuance_revocation(supervised_model, monkeypatch, action):
    _assert_validation_commit_serializes(supervised_model, monkeypatch, action, "issuance")


@pytest.mark.parametrize("action", ["issue", "reissue"])
def test_postgres_validation_signing_rechecks_changed_model(supervised_model, action):
    from copy import deepcopy
    from backend.repository import content_hash
    objects, _, _, _, view = supervised_model
    execute, _, _ = _prepare_validation_action(supervised_model, action)
    reached, release = _pause_first_validation_read(objects)
    def sign():
        with database.SessionLocal() as session:
            try:
                return execute(session)
            except (ValueError, ConcurrentUpdateError) as exc:
                session.rollback()
                return exc
    with ThreadPoolExecutor(max_workers=1) as pool:
        delayed = pool.submit(sign)
        try:
            assert reached.wait(timeout=20)
            with database.SessionLocal() as session:
                change = session.get(ModelChangeRecord, view["id"])
                evidence = deepcopy(change.supervised_validation_evidence_json)
                evidence["independent_validation"]["status"] = "rejected"
                change.supervised_validation_evidence_json = evidence
                change.supervised_validation_binding_hash = content_hash(evidence)
                session.commit()
            committed = _database_snapshot(database.engine)
        finally:
            release.set()
        assert isinstance(delayed.result(timeout=20), (ValueError, ConcurrentUpdateError))
    assert _database_snapshot(database.engine) == committed


def test_postgres_validation_concurrent_signings_are_idempotent(supervised_model):
    from backend.model_validation_issuance_repository import ModelValidationIssuanceRepository
    objects, _, _, _, view = supervised_model
    barrier, original = Barrier(6), objects.get
    def read(key):
        content = original(key)
        barrier.wait(timeout=20)
        return content
    objects.get = read
    def sign(_):
        with database.SessionLocal() as session:
            return ModelValidationIssuanceRepository(session, objects).issue("tenant-demo-hengxin", view["id"], "validator", "合成验证人")
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(sign, range(6)))
    assert len({result["id"] for result in results}) == 1 and sum(result["idempotent"] for result in results) == 5
    assert all(result["signature_valid"] and result["package_hash_valid"] for result in results)
    with database.SessionLocal() as session:
        assert len(session.scalars(select(ModelValidationReportIssuanceRecord).where(ModelValidationReportIssuanceRecord.model_change_id == view["id"])).all()) == 1
        assert len(session.scalars(select(AuditEventRecord).where(AuditEventRecord.event_type == "model_validation_report_issued")).all()) == 1


@pytest.mark.parametrize("operation", ["revoke", "scan"])
def test_postgres_validation_download_rechecks_after_storage(validation_attachment, operation):
    objects, _, item, client = validation_attachment
    reached, release = _pause_first_validation_read(objects)
    with ThreadPoolExecutor(max_workers=1) as pool:
        delayed = pool.submit(client.get, "/api/v1/model-governance/supervised-validation/attachments/" + item["id"] + "/download",
                              headers={"Authorization": "Bearer dev-risk"})
        try:
            assert reached.wait(timeout=20)
            assert _validation_command(client, item, operation).status_code == 200
            committed = _database_snapshot(database.engine)
        finally:
            release.set()
        response = delayed.result(timeout=20)
    assert response.status_code == (410 if operation == "revoke" else 409), response.text
    assert "x-content-sha256" not in response.headers and not response.content.startswith(b"%PDF")
    assert _database_snapshot(database.engine) == committed, "Stale download appended an audit or changed evidence"


@pytest.mark.parametrize("operation", ["revoke", "scan"])
def test_postgres_validation_scan_rechecks_after_storage(validation_attachment, operation):
    objects, _, item, client = validation_attachment
    reached, release = _pause_first_validation_read(objects)
    with ThreadPoolExecutor(max_workers=1) as pool:
        delayed = pool.submit(_validation_command, client, item, "passed")
        try:
            assert reached.wait(timeout=20)
            assert _validation_command(client, item, operation).status_code == 200
            committed = _database_snapshot(database.engine)
        finally:
            release.set()
        response = delayed.result(timeout=20)
    assert response.status_code == (410 if operation == "revoke" else 409), response.text
    assert _database_snapshot(database.engine) == committed, "Losing scan left partial evidence or audit writes"


def test_postgres_validation_downloads_serialize_audit(validation_attachment):
    objects, content, item, client = validation_attachment
    before = _database_snapshot(database.engine)
    rendezvous = Barrier(6)
    original = objects.get
    def read(key):
        value = original(key)
        rendezvous.wait(timeout=20)
        return value
    objects.get = read
    def download(_):
        return client.get("/api/v1/model-governance/supervised-validation/attachments/" + item["id"] + "/download",
                          headers={"Authorization": "Bearer dev-risk"})
    with ThreadPoolExecutor(max_workers=6) as pool:
        responses = list(pool.map(download, range(6)))
    assert all(response.status_code == 200 and response.content == content for response in responses), [r.status_code for r in responses]
    _assert_only_download_audits(before, _database_snapshot(database.engine), [], attachment_ids=[item["id"]] * 6)


@pytest.mark.parametrize("operation", ["revoke", "scan"])
def test_postgres_validation_download_commit_serializes_commands(validation_attachment, monkeypatch, operation):
    from backend.supervised_validation_attachment_repository import SupervisedValidationAttachmentRepository
    objects, content, item, _ = validation_attachment
    reached, release, started = Event(), Event(), Event()
    original = AuditRepository.append
    def pause(audit, aggregate_type, aggregate_id, event_type, actor, payload):
        result = original(audit, aggregate_type, aggregate_id, event_type, actor, payload)
        if aggregate_id == item["id"] and event_type == "model_validation_attachment_downloaded":
            reached.set()
            assert release.wait(timeout=20), "Download commit was not released"
        return result
    monkeypatch.setattr(AuditRepository, "append", pause)
    reader_pid, worker_pid, locked_statements = [], [], []
    def observe_lock(connection, cursor, statement, parameters, context, executemany):
        if worker_pid and connection.connection.driver_connection.info.backend_pid == worker_pid[0] and "FOR UPDATE" in statement:
            locked_statements.append(statement)
    def download():
        with database.SessionLocal() as session:
            reader_pid.append(session.scalar(text("SELECT pg_backend_pid()")))
            return SupervisedValidationAttachmentRepository(session, objects).download("tenant-demo-hengxin", item["id"], "reader")
    def command():
        with database.SessionLocal() as session:
            worker_pid.append(session.scalar(text("SELECT pg_backend_pid()")))
            started.set()
            repository = SupervisedValidationAttachmentRepository(session, objects)
            if operation == "revoke":
                return repository.revoke("tenant-demo-hengxin", item["id"], "合成竞争撤销", "commander")
            return repository.update_scan("tenant-demo-hengxin", item["id"], item["row_version"],
                "rejected", "synthetic", "合成竞争扫描回写", "commander", "合成扫描器")
    event.listen(database.engine, "before_cursor_execute", observe_lock)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            reading = pool.submit(download)
            try:
                assert reached.wait(timeout=20)
                writing = pool.submit(command)
                assert started.wait(timeout=20)
                deadline, waiting_query = time.monotonic() + 10, None
                while time.monotonic() < deadline and not writing.done():
                    with database.engine.connect() as connection:
                        row = connection.execute(text("SELECT wait_event_type,query,pg_blocking_pids(pid) AS blockers FROM pg_stat_activity WHERE pid=:pid"), {"pid": worker_pid[0]}).first()
                    if row and row.wait_event_type == "Lock" and reader_pid[0] in row.blockers:
                        waiting_query = row.query
                        break
                    Event().wait(0.01)
                # pg_stat_activity.query is truncated by the server's default
                # track_activity_query_size. Match the actual waiting SELECT
                # and blocker, then the full SQL sent on that same backend.
                assert waiting_query and waiting_query.lstrip().startswith("SELECT supervised_validation_attachments."), "Command did not wait on attachment selection"
                assert any("supervised_validation_attachments" in statement and "FOR UPDATE" in statement for statement in locked_statements), "Waiting backend did not execute SELECT FOR UPDATE"
            finally:
                release.set()
            metadata, returned = reading.result(timeout=20)
            updated = writing.result(timeout=20)
    finally:
        event.remove(database.engine, "before_cursor_execute", observe_lock)
    assert returned == content and metadata["status"] == "active" and metadata["row_version"] == item["row_version"]
    assert updated["row_version"] == item["row_version"] + 1
    assert updated["status"] == ("revoked" if operation == "revoke" else "active")
    if operation == "scan": assert updated["scan_status"] == "rejected"
    with database.SessionLocal() as session:
        chain = AuditRepository(session).list("tenant-demo-hengxin", item["id"])
        assert [row["event_type"] for row in chain][-2:] == ["model_validation_attachment_downloaded",
            "model_validation_attachment_revoked" if operation == "revoke" else "model_validation_attachment_scanned"]
        assert len(chain) == 3
        for row in chain:
            assert row["event_hash"] == audit_event_hash(event_id=row["id"], **{key: row[key] for key in
                ("tenant_id", "scope_type", "aggregate_type", "aggregate_id", "event_type", "actor", "payload", "previous_hash")})


@pytest.mark.parametrize("operation", ["download", "revoke", "scan"])
def test_postgres_validation_audit_commit_failure_rolls_back(validation_attachment, monkeypatch, operation):
    from sqlalchemy.exc import OperationalError
    _, _, item, client = validation_attachment
    before = _database_snapshot(database.engine)
    original = AuditRepository.append
    target_event = {"download": "model_validation_attachment_downloaded", "revoke": "model_validation_attachment_revoked",
                    "scan": "model_validation_attachment_scanned"}[operation]
    def mark(audit, aggregate_type, aggregate_id, event_type, actor, payload):
        value = original(audit, aggregate_type, aggregate_id, event_type, actor, payload)
        if aggregate_id == item["id"] and event_type == target_event:
            audit.session.info["synthetic_validation_commit_failure"] = True
        return value
    def fail_commit(session):
        if session.info.pop("synthetic_validation_commit_failure", False):
            raise OperationalError("synthetic", {}, RuntimeError("private-synthetic-storage-and-db-detail"))
    monkeypatch.setattr(AuditRepository, "append", mark)
    event.listen(database.SessionLocal, "before_commit", fail_commit)
    try:
        response = (client.get("/api/v1/model-governance/supervised-validation/attachments/" + item["id"] + "/download",
                               headers={"Authorization": "Bearer dev-risk"}) if operation == "download" else _validation_command(client, item, operation))
    finally:
        event.remove(database.SessionLocal, "before_commit", fail_commit)
    assert response.status_code == 503, response.text
    assert not response.content.startswith(b"%PDF") and "private-synthetic" not in response.text
    assert _database_snapshot(database.engine) == before, "Commit failure left evidence metadata or download audit"


def _postgres_tools():
    container = os.getenv("POSTGRES_TEST_CONTAINER", "")
    if container:
        assert re.fullmatch(r"[a-f0-9]{12,64}", container), "Invalid test container ID"
        # Values come from the subprocess environment, never credential argv.
        return ["docker", "exec", "-i", "-e", "PGHOST", "-e", "PGPORT", "-e", "PGUSER", "-e", "PGPASSWORD", container], None
    directory = Path(os.environ["POSTGRES_TEST_BIN"])
    assert directory.is_absolute()
    for name in ("pg_dump", "pg_restore"):
        assert (directory / name).is_file() and os.access(directory / name, os.X_OK)
    return [], directory


def _client_environment(url):
    allowed = {"PATH", "HOME", "SYSTEMROOT", "WINDIR", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL",
               "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"}
    environment = {key: value for key, value in os.environ.items() if key in allowed}
    environment.update(PGHOST=url.query.get("host") or url.host or "127.0.0.1",
        PGPORT=str(url.query.get("port") or url.port or 5432), PGUSER=url.username or "",
        PGPASSWORD=url.password or "")
    return environment


def _restored_decision_smoke():
    """Executed in a new interpreter connected only to the restored database."""
    request_id = "POSTGRES-RESTORED-DECISION-SMOKE-001"
    with TestClient(app) as client:
        response = client.post("/api/v1/decisions", headers={"Authorization": "Bearer dev-integration"},
            json=_decision_payload(request_id))
        assert response.status_code == 200 and response.json()["decision"]["ok"] is True
        for _ in range(2):
            approval = client.post("/api/v1/approval-cases", headers={"Authorization": "Bearer dev-manager"},
                json={"counterparty_id": "cp_supplier_low_001", "decision_request_id": request_id})
            assert approval.status_code == 201
        assert approval.json()["idempotent"] is True
    with database.SessionLocal() as session:
        decision = session.scalar(select(DecisionExecutionRecord).where(DecisionExecutionRecord.request_id == request_id))
        case = session.scalar(select(ApprovalCaseRecord).where(ApprovalCaseRecord.decision_execution_id == decision.id))
        assert decision.evidence_hash and case is not None


def _business_probe_via_application(client, context, *, expectation=None):
    """Real routes/DB/storage, in-process transport only; no runtime fixtures."""
    from scripts import restored_business_probe as probe

    def fetch(endpoint, path, token, timeout, *, binary=False):
        response = client.get("/api/v1" + path,
                              headers={"Authorization": "Bearer " + token} if token else {})
        value = None
        if response.status_code == 200:
            value = ((len(response.content), hashlib.sha256(response.content).hexdigest())
                     if binary else response.json())
        return response.status_code, dict(response.headers), value

    options = ({"expectation": expectation, "expected_hash": context["probe_expectation_hash"]}
               if expectation is not None else
               {"selection": {key: context[key] for key in probe.SELECTION}})
    with patch.object(probe, "_fetch", side_effect=fetch):
        return probe.probe("http://127.0.0.1:5811/api/v1", token="dev-risk", **options)


def _restored_credit_smoke():
    """New process, restored database and independent local object directory."""
    context = json.load(sys.stdin)
    headers = {"Authorization": "Bearer dev-risk"}
    with TestClient(app) as client:
        case = client.get(f"/api/v1/approval-cases/{context['case_id']}", headers=headers)
        assert case.status_code == 200 and case.json()["status"] == "已完成"
        assert case.json()["data"]["_workflow"]["decision_origin"]["evidence_hash"] == context["evidence_hash"]
        rating = client.get(f"/api/v1/ratings/runs/{context['rating_run_id']}", headers=headers)
        assert rating.status_code == 200 and rating.json()["case_id"] == context["case_id"]
        path = f"/api/v1/credit-facilities/{context['facility_id']}"
        response = client.get(path, headers=headers)
        assert response.status_code == 200
        facility = response.json()
        assert facility["approved_limit"] == context["approved_limit"]
        assert facility["payment_term_days"] == context["payment_term_days"]
        assert facility["used_limit"] == 0 and len(facility["transactions"]) == 2
        for index, document in enumerate(context["documents"]):
            downloaded = client.get(f"/api/v1/documents/{document['id']}/download", headers=headers)
            expected_status = 404 if context["object_state"] == "missing" else (
                409 if context["object_state"] == "corrupt" and index == 0 else 200)
            assert downloaded.status_code == expected_status
            if expected_status == 200:
                assert len(downloaded.content) == document["size_bytes"]
                assert hashlib.sha256(downloaded.content).hexdigest() == document["sha256"]
                assert downloaded.headers["x-content-sha256"] == document["sha256"]
            else:
                assert "x-content-sha256" not in downloaded.headers
        if context["object_state"] != "restored":
            return
        compared, observed = _business_probe_via_application(client, context, expectation=context["probe_expectation"])
        assert compared["passed"] and compared["comparison_passed"], compared
        assert observed == context["probe_expectation"]
        assert compared["checks"]["document_downloads"] == "passed"
        assert compared["database_identity_verified"] is False and compared["release_authorized"] is False
        manager = {"Authorization": "Bearer dev-manager"}
        draw_payload = {"transaction_ref": "RESTORED-DRAW-001", "transaction_type": "drawdown",
            "amount": 1.25, "expected_row_version": facility["row_version"], "reason": "恢复后合成用信"}
        draw = client.post(path + "/transactions", headers=manager, json=draw_payload)
        assert draw.status_code == 200 and not draw.json()["idempotent"]
        repeated = client.post(path + "/transactions", headers=manager, json=draw_payload)
        assert repeated.status_code == 200 and repeated.json()["idempotent"]
        assert repeated.json()["transaction"]["id"] == draw.json()["transaction"]["id"]
        repayment = client.post(path + "/transactions", headers=manager, json={
            "transaction_ref": "RESTORED-REPAY-001", "transaction_type": "repayment", "amount": 0.25,
            "expected_row_version": draw.json()["facility"]["row_version"], "reason": "恢复后合成回款"})
        assert repayment.status_code == 200 and not repayment.json()["idempotent"]
        current = client.get(path, headers=headers).json()
        assert current["used_limit"] == 1 and len(current["transactions"]) == 4
        assert current["available_limit"] == context["approved_limit"] - 1
        assert current["payment_term_days"] == context["payment_term_days"]
    with database.SessionLocal() as session:
        facility_record = session.get(CreditFacilityRecord, context["facility_id"])
        assert facility_record.used_limit == Decimal("1.00")
        assert facility_record.case_id == context["case_id"]
    _restored_decision_smoke()


def test_postgres_dump_restore_preserves_decision_and_approval_evidence(tmp_path):
    """Only disposable databases; a restored dump is not customer acceptance."""
    restore_value = os.getenv("POSTGRES_RESTORE_DATABASE_URL")
    if not restore_value:
        pytest.skip("Provide an explicitly allocated empty restore database")
    source = make_url(os.environ["DATABASE_URL"])
    restore = make_url(restore_value)
    assert restore.get_backend_name() == "postgresql"
    assert source.database and restore.database and source.database != restore.database, "Restore must use a distinct database"
    assert (source.host, source.port, source.query, source.username) == (restore.host, restore.port, restore.query, restore.username), "Use the same disposable test server"
    prefix, binary_directory = _postgres_tools()
    restore_engine = create_engine(restore)
    try:
        _require_empty_restore_target(restore_engine)
        source_objects = LocalObjectStorage(tmp_path / "source-objects")
        backup_objects = LocalObjectStorage(tmp_path / "backup-objects")
        restored_objects = LocalObjectStorage(tmp_path / "restored-objects")
        context = _complete_credit_workflow(source_objects.root)
        from backend.dependencies import get_object_storage
        app.dependency_overrides[get_object_storage] = lambda: source_objects
        try:
            with TestClient(app) as client:
                principal = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer dev-risk"}).json()
                context.update(tenant_id=principal["tenant_id"], client_id=principal["client_id"])
                captured, expectation = _business_probe_via_application(client, context)
                assert captured["passed"] and not captured["comparison_passed"], captured
                context["probe_expectation"] = expectation
                context["probe_expectation_hash"] = captured["expectation_hash"]
        finally:
            app.dependency_overrides.pop(get_object_storage, None)
        with database.SessionLocal() as session:
            documents = session.scalars(select(DocumentRecord).order_by(DocumentRecord.id)).all()
            assert len(documents) == 3 and all(row.review_status == "verified" for row in documents)
            context["documents"] = [{"id": row.id, "size_bytes": row.size_bytes, "sha256": row.sha256} for row in documents]
            object_entries = [(row.object_key, row.content_type, row.sha256, row.size_bytes) for row in documents]
        for key, content_type, digest, size in object_entries:
            content = source_objects.get(key)
            assert len(content) == size and hashlib.sha256(content).hexdigest() == digest
            backup_objects.put(key, content, content_type)
        before = _database_snapshot(database.engine)
        assert before[1] and before[2], "Rehearsal requires real synthetic decision and approval rows"
        archive = tmp_path / "postgres-rehearsal.dump"
        dump = str(binary_directory / "pg_dump") if binary_directory else "pg_dump"
        restore_command = str(binary_directory / "pg_restore") if binary_directory else "pg_restore"
        with archive.open("wb") as output:
            result = subprocess.run([*prefix, dump, "--format=custom", "--dbname", source.database],
                env=_client_environment(source), stdout=output, stderr=subprocess.PIPE, timeout=120, check=False)
        assert result.returncode == 0, "pg_dump failed; inspect controlled runner diagnostics"
        assert archive.stat().st_size > 0
        archive_hash = hashlib.sha256(archive.read_bytes()).hexdigest()
        with archive.open("rb") as backup:
            result = subprocess.run([*prefix, restore_command, "--exit-on-error", "--single-transaction", "--no-owner", "--no-privileges", "--dbname", restore.database],
                env=_client_environment(restore), stdin=backup, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=120, check=False)
        assert result.returncode == 0, "pg_restore failed; inspect controlled runner diagnostics"
        assert hashlib.sha256(archive.read_bytes()).hexdigest() == archive_hash
        from scripts.check_schema import check_database
        assert check_database(restore_value)["passed"]
        assert _database_snapshot(restore_engine) == before
        # Repeating a restore into the now populated target must be refused.
        with pytest.raises(AssertionError, match="not empty"):
            _require_empty_restore_target(restore_engine)
        assert _database_snapshot(restore_engine) == before
        child_env = {key: value for key, value in os.environ.items()
                     if key in {"PATH", "HOME", "SYSTEMROOT", "WINDIR", "TMPDIR", "TEMP", "TMP"}}
        child_env.update(DATABASE_URL=restore_value, APP_ENV="development", AUTH_MODE="dev", AUTO_CREATE_SCHEMA="false",
            RUN_POSTGRES_TESTS="1", STORAGE_BACKEND="local", LOCAL_STORAGE_PATH=str(restored_objects.root))

        def run_restored_smoke(state):
            context["object_state"] = state
            smoke = subprocess.run([sys.executable, "-c", "import runpy, sys; runpy.run_path(sys.argv[1])['_restored_credit_smoke']()", str(Path(__file__).resolve())],
                input=json.dumps(context).encode(), cwd=Path(__file__).resolve().parents[1], env=child_env,
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=120, check=False)
            assert smoke.returncode == 0, f"Restored credit smoke failed for {state} objects"

        run_restored_smoke("missing")
        assert _database_snapshot(restore_engine) == before
        for key, content_type, digest, size in object_entries:
            content = backup_objects.get(key)
            assert len(content) == size and hashlib.sha256(content).hexdigest() == digest
            restored_objects.put(key, content, content_type)
        first_key, first_type, _, first_size = object_entries[0]
        restored_objects.put(first_key, b"x" * first_size, first_type)
        run_restored_smoke("corrupt")
        _assert_only_download_audits(before, _database_snapshot(restore_engine), [item["id"] for item in context["documents"][1:]])
        restored_objects.put(first_key, backup_objects.get(first_key), first_type)
        run_restored_smoke("restored")
        with restore_engine.connect() as connection:
            assert connection.scalar(select(func.count()).select_from(DecisionExecutionRecord)) == len(before[1]) + 1
            assert connection.scalar(select(func.count()).select_from(ApprovalCaseRecord)) == len(before[2]) + 1
            assert connection.scalar(select(func.count()).select_from(CreditFacilityRecord)) == 1
            assert connection.scalar(select(func.count()).select_from(RatingRunRecord)) == 1
            assert connection.scalar(select(func.count()).select_from(CreditUsageRecord)) == 4
        assert _database_snapshot(database.engine) == before
        for key, _, digest, size in object_entries:
            for storage in (source_objects, backup_objects, restored_objects):
                content = storage.get(key)
                assert len(content) == size and hashlib.sha256(content).hexdigest() == digest
    finally:
        restore_engine.dispose()


def test_postgres_historical_migration_boundaries_roundtrip():
    migration_value = os.getenv("POSTGRES_MIGRATION_DATABASE_URL")
    if not migration_value:
        pytest.skip("Provide a separate empty historical-migration test database")
    source = make_url(os.environ["DATABASE_URL"])
    target = make_url(migration_value)
    assert target.get_backend_name() == "postgresql" and target.database != source.database
    restore = os.getenv("POSTGRES_RESTORE_DATABASE_URL")
    assert not restore or target.database != make_url(restore).database
    assert (target.host, target.port, target.query, target.username) == (source.host, source.port, source.query, source.username)
    engine = create_engine(target)
    try:
        _require_empty_restore_target(engine)
        environment = {key: value for key, value in os.environ.items()
                       if key in {"PATH", "HOME", "SYSTEMROOT", "WINDIR", "TMPDIR", "TEMP", "TMP"}}
        environment.update(DATABASE_URL=migration_value, APP_ENV="development", AUTH_MODE="dev", AUTO_CREATE_SCHEMA="false")
        for direction, revision in (("upgrade", "20260828_0060"), ("downgrade", "20260826_0059"),
                ("upgrade", "20260902_0071"), ("downgrade", "20260902_0070"),
                ("upgrade", "20260915_0090"), ("downgrade", "20260915_0089"),
                ("upgrade", "20260924_0109"), ("downgrade", "20260923_0108"), ("upgrade", "head"),
                ("downgrade", "20261027_0124"), ("upgrade", "head"),
                ("downgrade", "20261011_0123"), ("upgrade", "head")):
            result = subprocess.run([sys.executable, "-m", "alembic", direction, revision],
                cwd=Path(__file__).resolve().parents[1], env=environment, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, timeout=120, check=False)
            assert result.returncode == 0, f"PostgreSQL migration {direction} {revision} failed"
        from scripts.check_schema import check_database
        assert check_database(migration_value)["passed"]
        # Only this freshly allocated migration target receives a synthetic
        # binding. Both direct and multi-step rollback must fail before DDL.
        with database.SessionLocal(bind=engine) as session:
            seed_development_tenant_registry(session)
            seed_development_counterparties(session)
            session.execute(text("""INSERT INTO documents
                (id,tenant_id,counterparty_id,document_type,original_name,object_key,content_type,size_bytes,sha256,
                 uploaded_by,status,checklist_json,review_status,row_version,object_version_id)
                VALUES ('migration-version-bound','tenant-demo-hengxin','cp_supplier_low_001','营业执照','synthetic.pdf',
                 'synthetic/migration.pdf','application/pdf',1,:hash,'synthetic-actor','待检查','[]','pending_review',1,
                 'synthetic-original-version')"""), {"hash": "a" * 64})
            session.commit()

        def schema_snapshot():
            with engine.connect() as connection:
                return [connection.execute(text(query)).all() for query in (
                    "SELECT * FROM information_schema.columns WHERE table_schema='public' ORDER BY table_name,ordinal_position",
                    "SELECT * FROM pg_indexes WHERE schemaname='public' ORDER BY tablename,indexname",
                    "SELECT c.oid,c.relname,c.relkind,c.relfilenode FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' ORDER BY c.oid",
                    "SELECT c.oid,c.conname,pg_get_constraintdef(c.oid) FROM pg_constraint c JOIN pg_namespace n ON n.oid=c.connamespace WHERE n.nspname='public' ORDER BY c.oid")]

        before_schema = schema_snapshot()
        before_data = _database_snapshot(engine)
        for revision in ("20261011_0123", "20260927_0114"):
            result = subprocess.run([sys.executable, "-m", "alembic", "downgrade", revision],
                cwd=Path(__file__).resolve().parents[1], env=environment, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, timeout=120, check=False)
            assert result.returncode != 0 and b"document object version bindings" in result.stderr
            assert schema_snapshot() == before_schema and _database_snapshot(engine) == before_data
            with engine.connect() as connection:
                assert connection.scalar(text("SELECT object_version_id FROM documents WHERE id='migration-version-bound'")) == "synthetic-original-version"
            assert check_database(migration_value)["passed"]
        from backend.db_models import ModelChangeRecord, SupervisedValidationAttachmentRecord
        with database.SessionLocal(bind=engine) as session:
            session.add(ApprovalCaseRecord(case_id="migration-evidence-case", tenant_id="tenant-demo-hengxin", counterparty_id="cp_supplier_low_001",
                counterparty_name="合成迁移企业", status="已完成", current_stage="final_strategy", case_data={}, completed_stages=[], timeline=[]))
            session.add(ModelChangeRecord(id="migration-evidence-change", template_key="general", base_version="v1", candidate_version="v2",
                status="draft", config_json={}, validation_json={}, impact_json={}, comparison_evidence_json={},
                change_reason="证据版本降级保护", created_by="maker", created_by_name="合成制作者", entity_type="model"))
            session.flush()
            from backend.db_models import CreditReportRecord
            session.add(CreditReportRecord(id="migration-report", tenant_id="tenant-demo-hengxin", report_no="migration-report-no",
                case_id="migration-evidence-case", counterparty_id="cp_supplier_low_001", report_version=1,
                snapshot_json={}, snapshot_hash="a" * 64, object_key="synthetic/migration-report.pdf", pdf_sha256="b" * 64,
                size_bytes=1, created_by="maker"))
            session.add(SupervisedValidationAttachmentRecord(id="migration-attachment", tenant_id="tenant-demo-hengxin", model_change_id="migration-evidence-change",
                original_name="synthetic.pdf", content_type="application/pdf", size_bytes=1, sha256="c" * 64,
                storage_key="synthetic/migration-attachment.pdf", uploaded_by="maker", uploaded_by_name="合成制作者"))
            session.commit()
        for table in ("credit_reports", "supervised_validation_attachments"):
            with engine.begin() as connection:
                connection.execute(text(f"UPDATE {table} SET object_version_id='synthetic-evidence-version'"))
            before_schema, before_data = schema_snapshot(), _database_snapshot(engine)
            for revision in ("20261027_0124", "20260927_0114"):
                result = subprocess.run([sys.executable, "-m", "alembic", "downgrade", revision],
                    cwd=Path(__file__).resolve().parents[1], env=environment, stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE, timeout=120, check=False)
                assert result.returncode != 0 and b"evidence object version bindings" in result.stderr
                assert schema_snapshot() == before_schema and _database_snapshot(engine) == before_data
                with engine.connect() as connection:
                    assert connection.scalar(text(f"SELECT object_version_id FROM {table}")) == "synthetic-evidence-version"
                assert check_database(migration_value)["passed"]
            with engine.begin() as connection:
                connection.execute(text(f"UPDATE {table} SET object_version_id=NULL"))
        from backend.db_models import DecisionJobRecord, DecisionJobItemRecord
        with database.SessionLocal(bind=engine) as session:
            session.add(DecisionJobRecord(
                id="migration-batch", job_key="MIGRATION-BATCH", tenant_id="tenant-demo-hengxin", client_id="synthetic",
                request_hash="a" * 64, assets_hash="b" * 64, status="running", total_count=1,
                request_json={}, asset_snapshot_json={}, results_json=[], failures_json=[], callback_json={},
                created_by="maker", created_by_name="Synthetic",
            ))
            session.flush()
            session.add(DecisionJobItemRecord(
                job_id="migration-batch", item_index=0, tenant_id="tenant-demo-hengxin", request_id="MIGRATION-ITEM",
                request_hash="a" * 64, assets_hash="b" * 64, status="pending", result_json={}, failure_json={},
            ))
            session.commit()
        before_schema, before_data = schema_snapshot(), _database_snapshot(engine)
        for revision in ("20261027_0125", "20260927_0114"):
            result = subprocess.run([sys.executable, "-m", "alembic", "downgrade", revision],
                cwd=Path(__file__).resolve().parents[1], env=environment, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, timeout=120, check=False)
            assert result.returncode != 0 and b"batch item evidence" in result.stderr
            assert schema_snapshot() == before_schema and _database_snapshot(engine) == before_data
            assert check_database(migration_value)["passed"]
        for job_owned in (False, True):
            with engine.begin() as connection:
                connection.execute(text("UPDATE decision_job_items SET execution_generation=1 WHERE job_id='migration-batch'"))
                if job_owned:
                    connection.execute(text("UPDATE decision_jobs SET execution_generation=1, execution_token='synthetic-token', execution_owner='maker', execution_lease_expires_at=clock_timestamp() WHERE id='migration-batch'"))
            before_schema, before_data = schema_snapshot(), _database_snapshot(engine)
            for revision in ("20261110_0126", "20260927_0114"):
                result = subprocess.run([sys.executable, "-m", "alembic", "downgrade", revision],
                    cwd=Path(__file__).resolve().parents[1], env=environment, stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE, timeout=120, check=False)
                assert result.returncode != 0 and b"execution ownership evidence" in result.stderr
                assert schema_snapshot() == before_schema and _database_snapshot(engine) == before_data
                assert check_database(migration_value)["passed"]
    finally:
        engine.dispose()
