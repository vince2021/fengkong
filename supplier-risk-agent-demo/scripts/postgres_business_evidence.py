"""Run the fixed PostgreSQL suite and retain only redacted execution facts.

This module's validator has no pytest dependency. Only the explicit CLI runner
imports pytest or connects to a database; importing it from readiness is inert.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from uuid import uuid4
from collections import Counter
import json
import os
from pathlib import Path
import re


from scripts.postgres_execution_context import CONTEXT_VERSION, context_error, observe_source


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SUITE = "tests/test_postgres_business_regression.py"
SCHEMA_VERSION = "postgres-business-regression-v2"
REQUIRED_SCENARIOS = {
    "test_postgres_rating_analysis_override_and_read_only": 1,
    "test_postgres_rating_analysis_suspended_dependencies_and_safe_errors": 1,
    "test_postgres_rating_analysis_pinned_custom_model_without_baseline": 1,
    "test_postgres_rating_analysis_tenant_isolation_and_permissions": 1,
    "test_postgres_document_gate_preview_scope_and_read_only": 1,
    "test_postgres_document_correction_blocks_old_verified_versions": 1,
    "test_postgres_document_replacement_closes_with_explicit_utc": 1,
    "test_postgres_scorecard_pins_keep_frozen_single_and_batch_explanations": 1,
    "test_postgres_supplier_replay_to_approval_reference": 1,
    "test_postgres_recover_pending_preserves_mixed_evidence": 1,
    "test_postgres_recover_all_settled_only_finalizes": 1,
    "test_postgres_recover_rejects_active_stale_invalid": 1,
    "test_postgres_recover_permission_tenant_readonly": 1,
    "test_postgres_recover_policy_change_blocks_claim": 1,
    "test_postgres_recover_interruption_preserves_new_items": 1,
    "test_postgres_concurrent_public_recovery_has_one_winner": 1,
    "test_postgres_reclaimed_batch_owner_cannot_execute": 1,
    "test_postgres_reclaimed_batch_owner_cannot_save_failure": 1,
    "test_postgres_reclaimed_batch_owner_cannot_complete": 1,
    "test_postgres_batch_expiry_rolls_back_item_transaction": 1,
    "test_postgres_suspended_batch_worker_rejects_new_generation": 1,
    "test_postgres_batch_row_lock_blocks_reclaim_after_real_expiry": 1,
    "test_postgres_stale_batch_run_claim_preserves_winner_evidence": 1,
    "test_postgres_all_failed_batch_replay_preserves_evidence_and_callback": 1,
    "test_postgres_batch_callback_failure_keeps_completion_atomic": 1,
    "test_postgres_batch_item_journal_failure_rolls_back_decision": 1,
    "test_postgres_failed_batch_item_survives_interruption": 1,
    "test_postgres_batch_progress_is_read_only_scoped_and_verified": 1,
    "test_postgres_queue_input_remains_fixed_after_profile_change": 1,
    "test_postgres_queue_policy_change_preserves_quality_gate": 1,
    "test_postgres_late_execution_rejects_different_input": 1,
    "test_postgres_missing_or_tampered_input_does_not_claim_job": 1,
    "test_postgres_queue_verified_quality_is_frozen": 1,
    "test_postgres_matching_late_execution_retains_original_evidence": 1,
    "PostgresCorporateCreditGoldenPathTest::test_restored_probe_against_real_business_api": 1,
    "PostgresCorporateCreditGoldenPathTest::test_pinned_decision_to_approved_facility": 1,
    "PostgresCorporateCreditGoldenPathTest::test_legacy_proposal_cannot_deliver_above_application_limit": 1,
    "PostgresCorporateCreditGoldenPathTest::test_committed_decision_and_application_recover_after_discarded_responses": 1,
    "PostgresCorporateCreditGoldenPathTest::test_renewal_transfers_current_balance_and_keeps_original_transaction_receipt": 1,
    "PostgresCorporateCreditGoldenPathTest::test_renewal_immediately_opens_utilization_alert_and_keeps_risk_tasks": 1,
    "PostgresCorporateCreditGoldenPathTest::test_limit_reductions_immediately_update_utilization_alerts": 1,
    "PostgresCorporateCreditGoldenPathTest::test_nonactive_facility_accepts_repayment_without_reopening": 1,
    "test_postgres_renewal_and_source_transaction_keep_one_balance": 4,
    "test_postgres_risk_event_races_keep_one_receipt": 2,
    "test_postgres_competing_reviews_preserve_winning_rating_and_alert": 1,
    "test_postgres_competing_limit_reductions_are_atomic": 2,
    "test_postgres_concurrent_alert_acknowledgements_are_consistent": 2,
    "test_postgres_acknowledgement_and_disposition_keep_committed_state": 4,
    "test_postgres_control_extension_and_completion_are_atomic": 6,
    "test_postgres_condition_completion_and_alert_acknowledgement_roll_back_together": 2,
    "test_postgres_stale_scan_cannot_reopen_condition_alert": 8,
    "test_postgres_condition_scan_leaves_commit_and_rollback_to_caller": 2,
    "test_postgres_stale_facility_scan_keeps_current_business_state": 8,
    "test_postgres_alert_scan_and_late_facility_command_share_one_version": 2,
    "test_postgres_credit_transaction_races": 9,
    "test_decision_to_approval_is_idempotent_under_postgres_race": 1,
    "test_postgres_competing_final_approvals_deliver_once": 1,
    "test_postgres_concurrent_document_downloads_append_one_linear_audit_chain": 1,
    "test_postgres_validation_download_rechecks_after_storage": 2,
    "test_postgres_validation_scan_rechecks_after_storage": 2,
    "test_postgres_validation_downloads_serialize_audit": 1,
    "test_postgres_validation_download_commit_serializes_commands": 2,
    "test_postgres_validation_audit_commit_failure_rolls_back": 3,
    "test_postgres_validation_signing_rechecks_after_storage": 4,
    "test_postgres_validation_unversioned_attachments_gate": 4,
    "test_postgres_validation_governance_commit_serializes_commands": 10,
    "test_postgres_validation_release_serializes_issuance_revocation": 2,
    "test_postgres_validation_signing_rechecks_changed_model": 2,
    "test_postgres_validation_concurrent_signings_are_idempotent": 1,
    "test_postgres_validation_governance_database_failure_rolls_back": 24,
    "test_postgres_validation_governance_conflicts_roll_back": 12,
    "test_postgres_validation_governance_no_queries_after_commit": 6,
    "test_postgres_validation_governance_commit_acknowledgement_is_uncertain": 6,
    "test_postgres_dump_restore_preserves_decision_and_approval_evidence": 1,
    "test_postgres_historical_migration_boundaries_roundtrip": 1,
}
_NODE = re.compile(re.escape(SUITE) + r"::[A-Za-z0-9_:\[\].-]+\Z")
_PHASES = {"setup", "call", "teardown"}
_OUTCOMES = {"passed", "failed", "skipped"}
_COUNTERS = {"collected", "passed", "failed", "skipped", "not_run", "deselected",
             "collection_errors", "subtests_passed", "subtests_failed", "subtests_skipped"}


def execution_error(payload: object) -> str | None:
    """Independently reject incomplete, inconsistent or unsupported evidence."""
    if not isinstance(payload, dict) or payload.get("schema_version") != SCHEMA_VERSION:
        return "postgres_execution_schema_invalid"
    if payload.get("suite") != SUITE or payload.get("database_dialect") != "postgresql":
        return "postgres_execution_target_invalid"
    if payload.get("runner") != "pytest" or type(payload.get("exit_code")) is not int or payload["exit_code"] != 0:
        return "postgres_execution_unsuccessful"
    summary, cases = payload.get("summary"), payload.get("cases")
    if not isinstance(summary, dict) or set(summary) != _COUNTERS or any(
        type(value) is not int or value < 0 for value in summary.values()
    ):
        return "postgres_execution_summary_invalid"
    if not isinstance(cases, list) or not cases or summary["collected"] != len(cases):
        return "postgres_execution_collection_incomplete"
    seen, coverage, counts = set(), Counter(), Counter()
    for case in cases:
        if not isinstance(case, dict):
            return "postgres_execution_case_invalid"
        node = case.get("nodeid")
        if not isinstance(node, str) or not _NODE.fullmatch(node) or node in seen:
            return "postgres_execution_case_identity_invalid"
        seen.add(node)
        status, phases = case.get("status"), case.get("phases")
        if not isinstance(status, str) or status not in {"passed", "failed", "skipped", "not_run"} or not isinstance(phases, dict):
            return "postgres_execution_case_invalid"
        if not set(phases) <= _PHASES or any(not isinstance(value, str) or value not in _OUTCOMES for value in phases.values()):
            return "postgres_execution_phase_invalid"
        if type(case.get("duplicate_reports")) is not int or case["duplicate_reports"] != 0:
            return "postgres_execution_duplicate_reports"
        expected_status = _case_status(phases)
        if status != expected_status:
            return "postgres_execution_case_status_mismatch"
        counts[status] += 1
        coverage[node[len(SUITE) + 2:].split("[", 1)[0]] += int(status == "passed")
    if any(summary[key] != counts[key] for key in ("passed", "failed", "skipped", "not_run")):
        return "postgres_execution_count_mismatch"
    if any(summary[key] for key in ("failed", "skipped", "not_run", "deselected", "collection_errors",
                                    "subtests_failed", "subtests_skipped")):
        return "postgres_execution_incomplete"
    if any(coverage[name] < count for name, count in REQUIRED_SCENARIOS.items()):
        return "postgres_execution_required_scenario_missing"
    if payload.get("passed") is not True:
        return "postgres_execution_not_passed"
    return context_error(payload.get("execution_context"))


def scenario_coverage(payload: dict) -> dict[str, int]:
    """Retain only known scenario counts from a fully validated execution."""
    if execution_error(payload) is not None:
        raise ValueError("postgres_execution_not_accepted")
    return _known_scenario_coverage(payload)


def _known_scenario_coverage(payload: dict) -> dict[str, int]:
    coverage = Counter(row["nodeid"][len(SUITE) + 2:].split("[", 1)[0] for row in payload["cases"])
    return {name: coverage[name] for name in REQUIRED_SCENARIOS}


def diagnostic_scenario_coverage(payload: dict) -> dict[str, int] | None:
    """Count known cases from a coherent report that only lacks required coverage."""
    if (execution_error(payload) != "postgres_execution_required_scenario_missing"
            or payload.get("passed") is not True or context_error(payload.get("execution_context"))):
        return None
    return _known_scenario_coverage(payload)


def _valid_coverage(coverage: object) -> bool:
    return isinstance(coverage, dict) and all(
        isinstance(name, str) and name in REQUIRED_SCENARIOS and type(count) is int and count >= 0
        for name, count in coverage.items()
    )


def missing_required_scenarios(coverage: object) -> list[dict]:
    """Only show fixed suite identifiers and numeric deficits; never raw node IDs."""
    if not _valid_coverage(coverage):
        return []
    return [{"scenario": name, "observed": coverage.get(name, 0), "required": count}
            for name, count in REQUIRED_SCENARIOS.items() if coverage.get(name, 0) < count]


def observed_scope_error(observed: object) -> str | None:
    """Recheck retained coverage against today's mandatory suite."""
    if not isinstance(observed, dict) or "scenario_coverage" not in observed:
        return "postgres_execution_scope_missing"
    coverage = observed["scenario_coverage"]
    if not _valid_coverage(coverage):
        return "postgres_execution_scope_invalid"
    if missing_required_scenarios(coverage):
        return "postgres_execution_required_scenario_missing"
    return None


def readiness_postgres_checks(report: object) -> list[dict]:
    rows = report.get("checks") if isinstance(report, dict) else None
    return [row for row in rows if isinstance(row, dict) and row.get("key") == "postgres_business"] if isinstance(rows, list) else []


def readiness_scenario_deficits(check: dict) -> list[dict]:
    """Compare coverage from a single readiness check without granting trust."""
    observed = check.get("observed")
    if isinstance(observed, dict) and context_error(observed.get("execution_context")) is None:
        return missing_required_scenarios(observed.get("scenario_coverage"))
    if (observed is None and check.get("status") == "invalid" and check.get("passed") is False
            and check.get("reason") == "postgres_execution_required_scenario_missing"):
        return missing_required_scenarios(check.get("diagnostic_scenario_coverage"))
    return []


def _case_status(phases: dict) -> str:
    if "failed" in phases.values():
        return "failed"
    if "skipped" in phases.values():
        return "skipped"
    return "passed" if set(phases) == _PHASES else "not_run"


class ExecutionCollector:
    """Collect reports, never assertion text, fixture values or credentials."""

    def __init__(self) -> None:
        self.cases: dict[str, dict] = {}
        self.counts = Counter()

    def pytest_itemcollected(self, item):
        if not _NODE.fullmatch(item.nodeid):
            self.counts["collection_errors"] += 1
            return
        if item.nodeid in self.cases:
            self.counts["collection_errors"] += 1
        self.cases[item.nodeid] = {"nodeid": item.nodeid, "phases": {}, "duplicate_reports": 0}

    def pytest_deselected(self, items):
        self.counts["deselected"] += len(items)

    def pytest_collectreport(self, report):
        if report.failed or report.skipped:
            self.counts["collection_errors"] += 1

    def pytest_runtest_logreport(self, report):
        outcome = "skipped" if getattr(report, "wasxfail", None) is not None else report.outcome
        if outcome not in _OUTCOMES:
            outcome = "failed"
        if getattr(report, "context", None) is not None:
            self.counts["subtests_" + outcome] += 1
            return
        case = self.cases.get(report.nodeid)
        if case is None or report.when not in _PHASES:
            self.counts["collection_errors"] += 1
            return
        if report.when in case["phases"]:
            case["duplicate_reports"] += 1
        case["phases"][report.when] = outcome

    def payload(self, exit_code: int, *, dialect: str, execution_context: dict | None = None) -> dict:
        cases = [dict(case, status=_case_status(case["phases"])) for _, case in sorted(self.cases.items())]
        totals = Counter(case["status"] for case in cases)
        summary = {key: self.counts[key] for key in _COUNTERS}
        summary.update({key: totals[key] for key in ("passed", "failed", "skipped", "not_run")}, collected=len(cases))
        payload = {"schema_version": SCHEMA_VERSION, "suite": SUITE, "runner": "pytest", "database_dialect": dialect,
                   "exit_code": int(exit_code), "summary": summary, "cases": cases, "execution_context": execution_context, "passed": True}
        error = execution_error(payload)
        if error:
            payload.update(passed=False, failure_code=error)
        return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="执行完整隔离PostgreSQL回归并生成脱敏逐项执行证据")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    # Do not overwrite an earlier attempt, including when this attempt fails.
    if args.output.exists() or args.output.is_symlink():
        parser.error("output must be a new evidence file")
    started_at = datetime.now(timezone.utc).isoformat()
    source_before = None
    try:
        source_before = observe_source(PROJECT_ROOT)
    except (OSError, ValueError):
        pass
    collector = ExecutionCollector()
    dialect, exit_code, failure = "not_run", 2, None
    if os.getenv("RUN_POSTGRES_TESTS") != "1" or not os.getenv("DATABASE_URL"):
        failure = "postgres_execution_opt_in_required"
    else:
        try:
            from backend.database import engine
            dialect = engine.dialect.name
            if dialect != "postgresql":
                failure = "postgres_execution_target_invalid"
            else:
                # Read the actual configured engine before allowing the suite
                # to clean its explicitly allocated isolated source database.
                from sqlalchemy import text
                with engine.connect() as connection, connection.begin():
                    connection.execute(text("SET TRANSACTION READ ONLY"))
                    connection.execute(text("SELECT 1"))
        except Exception:
            failure = "postgres_execution_connection_failed"
        if not failure:
            try:
                import pytest
                exit_code = int(pytest.main([str(PROJECT_ROOT / SUITE), "--rootdir", str(PROJECT_ROOT), "-q", "--tb=short"],
                                            plugins=[collector]))
            except Exception:
                failure = "postgres_execution_runner_failed"
    source_after = None
    try:
        source_after = observe_source(PROJECT_ROOT)
    except (OSError, ValueError):
        pass
    context = {"schema_version": CONTEXT_VERSION, "run_id": str(uuid4()), "started_at": started_at,
               "completed_at": datetime.now(timezone.utc).isoformat(), "source_before": source_before, "source_after": source_after}
    payload = collector.payload(exit_code, dialect=dialect, execution_context=context)
    if failure:
        payload.update(passed=False, failure_code=failure)
    # Only fixed suite names, statuses, counts and redacted execution context are retained. Pytest
    # tracebacks stay in the local/CI log and never enter the evidence envelope.
    with args.output.open("x", encoding="utf-8") as output:
        output.write(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    return 0 if payload["passed"] else (exit_code or 1)


if __name__ == "__main__":
    raise SystemExit(main())
