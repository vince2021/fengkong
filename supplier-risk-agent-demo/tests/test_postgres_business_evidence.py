"""Synthetic execution records; live database evidence is verified separately."""
from __future__ import annotations

import copy
import ast
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from scripts.postgres_business_evidence import ExecutionCollector, REQUIRED_SCENARIOS, SUITE, execution_error, scenario_coverage
from scripts.pilot_readiness import build_report
from scripts.evidence_envelope import build_envelope


def test_all_shared_credit_golden_paths_are_mandatory_postgres_evidence():
    # Parse without importing the app or connecting to any database. New credit
    # acceptance scenarios must not silently remain optional at release time.
    source = Path(__file__).with_name("test_golden_path.py").read_text()
    tree = ast.parse(source)
    scenario = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                    and node.name == "CorporateCreditGoldenPathScenario")
    names = {node.name for node in scenario.body if isinstance(node, ast.FunctionDef)
             and node.name.startswith("test_")}
    assert names
    for name in names:
        assert REQUIRED_SCENARIOS.get("PostgresCorporateCreditGoldenPathTest::" + name) == 1


@pytest.mark.parametrize("family", [name for name in REQUIRED_SCENARIOS
                                  if name.startswith("PostgresCorporateCreditGoldenPathTest::")])
def test_gate_rejects_missing_credit_delivery_scenario(family):
    payload = passing_payload()
    payload["cases"] = [row for row in payload["cases"]
                        if row["nodeid"] != SUITE + "::" + family]
    payload["summary"]["passed"] -= 1
    payload["summary"]["collected"] -= 1
    assert execution_error(payload) == "postgres_execution_required_scenario_missing"


@pytest.mark.parametrize("scenario", [
    "test_postgres_scorecard_pins_keep_frozen_single_and_batch_explanations",
    "test_postgres_supplier_replay_to_approval_reference",
    "test_postgres_competing_final_approvals_deliver_once",
])
def test_gate_requires_scorecard_supplier_replay_and_final_approval_race(scenario):
    payload = passing_payload()
    node = SUITE + "::" + scenario
    payload["cases"] = [row for row in payload["cases"] if row["nodeid"] != node]
    payload["summary"]["passed"] -= 1
    payload["summary"]["collected"] -= 1
    assert execution_error(payload) == "postgres_execution_required_scenario_missing"


@pytest.mark.parametrize("family", [
    "test_postgres_document_gate_preview_scope_and_read_only",
    "test_postgres_document_correction_blocks_old_verified_versions",
    "test_postgres_document_replacement_closes_with_explicit_utc",
])
def test_gate_requires_each_document_acceptance_scenario(family):
    assert REQUIRED_SCENARIOS.get(family) == 1
    payload = passing_payload()
    payload["cases"] = [row for row in payload["cases"] if row["nodeid"] != SUITE + "::" + family]
    payload["summary"]["passed"] -= 1
    payload["summary"]["collected"] -= 1
    assert execution_error(payload) == "postgres_execution_required_scenario_missing"


@pytest.mark.parametrize("family", [
    "test_postgres_rating_analysis_override_and_read_only",
    "test_postgres_rating_analysis_suspended_dependencies_and_safe_errors",
    "test_postgres_rating_analysis_pinned_custom_model_without_baseline",
    "test_postgres_rating_analysis_tenant_isolation_and_permissions",
])
def test_gate_requires_each_rating_analysis_scenario(family):
    assert REQUIRED_SCENARIOS.get(family) == 1
    payload = passing_payload()
    payload["cases"] = [row for row in payload["cases"] if row["nodeid"] != SUITE + "::" + family]
    payload["summary"]["passed"] -= 1
    payload["summary"]["collected"] -= 1
    assert execution_error(payload) == "postgres_execution_required_scenario_missing"


def passing_payload(*, commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", completed_at=None):
    """Build explicitly synthetic records for readiness/receipt unit tests."""
    collector = ExecutionCollector()
    for family, count in REQUIRED_SCENARIOS.items():
        for index in range(count):
            node = SUITE + "::" + family + (f"[synthetic-{index}]" if count > 1 else "")
            collector.pytest_itemcollected(SimpleNamespace(nodeid=node))
            for phase in ("setup", "call", "teardown"):
                collector.pytest_runtest_logreport(SimpleNamespace(nodeid=node, when=phase, outcome="passed"))
    end = completed_at or datetime.now(timezone.utc)
    source = {"policy":"postgres-release-inputs-v1", "file_count":100, "source_tree_hash":"a"*64,
              "observed_commit_sha":commit_sha, "tracked_inputs_clean":True}
    context = {"schema_version":"postgres-execution-context-v1", "run_id":str(uuid4()),
               "started_at":(end-timedelta(seconds=1)).isoformat(), "completed_at":end.isoformat(),
               "source_before":source, "source_after":copy.deepcopy(source)}
    return collector.payload(0, dialect="postgresql", execution_context=context)



def passing_readiness_check(*, commit_sha="a" * 40, completed_at=None):
    """Synthetic gate projection only; never use as real dependency evidence."""
    payload = passing_payload(commit_sha=commit_sha, completed_at=completed_at)
    return {"key": "postgres_business", "status": "passed", "passed": True,
            "pilot_required": True, "production_required": False,
            "provenance": {"source": "synthetic-test", "commit_sha": commit_sha,
                           "generated_at": payload["execution_context"]["completed_at"]},
            "observed": {**{key: payload[key] for key in ("suite", "runner", "database_dialect", "summary", "execution_context")},
                         "scenario_coverage": scenario_coverage(payload)}}


def test_complete_execution_passes_and_readiness_records_it(tmp_path):
    payload = passing_payload()
    assert payload["passed"] and execution_error(payload) is None
    assert payload["summary"]["passed"] == sum(REQUIRED_SCENARIOS.values())
    (tmp_path / "postgres-business-regression.json").write_text(json.dumps(build_envelope(
        payload, source="synthetic-test", commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")))
    report = build_report(tmp_path)
    check = next(row for row in report["checks"] if row["key"] == "postgres_business")
    assert check["status"] == "passed"
    assert check["observed"]["summary"] == payload["summary"]
    assert check["observed"]["scenario_coverage"] == REQUIRED_SCENARIOS


@pytest.mark.parametrize("family", [
    "test_postgres_validation_download_rechecks_after_storage",
    "test_postgres_validation_scan_rechecks_after_storage",
    "test_postgres_validation_downloads_serialize_audit",
    "test_postgres_validation_download_commit_serializes_commands",
    "test_postgres_validation_audit_commit_failure_rolls_back",
    "test_postgres_validation_signing_rechecks_after_storage",
    "test_postgres_validation_unversioned_attachments_gate",
    "test_postgres_validation_governance_commit_serializes_commands",
    "test_postgres_validation_release_serializes_issuance_revocation",
    "test_postgres_validation_signing_rechecks_changed_model",
    "test_postgres_validation_concurrent_signings_are_idempotent",
    "test_postgres_validation_governance_database_failure_rolls_back",
    "test_postgres_validation_governance_conflicts_roll_back",
    "test_postgres_validation_governance_no_queries_after_commit",
    "test_postgres_validation_governance_commit_acknowledgement_is_uncertain",
    "all_validation_scenarios",
])
def test_gate_requires_real_validation_attachment_concurrency_scenarios(family):
    payload = passing_payload()
    before = len(payload["cases"])
    token = "test_postgres_validation_" if family == "all_validation_scenarios" else family
    payload["cases"] = [row for row in payload["cases"] if token not in row["nodeid"]]
    removed = before - len(payload["cases"])
    assert removed > 0
    payload["summary"]["passed"] -= removed
    payload["summary"]["collected"] -= removed
    assert execution_error(payload) == "postgres_execution_required_scenario_missing"


@pytest.mark.parametrize("mutation", ["legacy", "exit", "bool_exit", "dialect", "empty", "missing_restore", "missing_migration", "missing_download_audit",
    "missing_acknowledgement", "missing_disposition_race",
    "missing_control_extension", "missing_condition_alert",
    "missing_stale_scan", "missing_scan_transaction",
    "missing_facility_scan", "missing_scan_first",
    "duplicate", "missing_call", "skipped", "teardown_failed", "wrong_count", "bool_count", "deselected", "collection_error",
    "subtest_failure", "subtest_skip", "duplicate_report", "untrusted_node", "bad_status", "bad_phase", "not_passed"])
def test_gate_rechecks_execution_instead_of_trusting_passed(mutation):
    payload = copy.deepcopy(passing_payload())
    if mutation == "legacy":
        payload = {"passed": True}
    elif mutation == "exit":
        payload["exit_code"] = 1
    elif mutation == "bool_exit":
        payload["exit_code"] = False
    elif mutation == "dialect":
        payload["database_dialect"] = "sqlite"
    elif mutation == "empty":
        payload["cases"] = []
        payload["summary"]["collected"] = 0
    elif mutation in {"missing_restore", "missing_migration", "missing_download_audit", "missing_acknowledgement", "missing_disposition_race", "missing_control_extension", "missing_condition_alert", "missing_stale_scan", "missing_scan_transaction", "missing_facility_scan", "missing_scan_first"}:
        token = {"missing_restore": "dump_restore", "missing_migration": "historical_migration",
                 "missing_download_audit": "concurrent_document_downloads",
                 "missing_acknowledgement": "concurrent_alert_acknowledgements", "missing_disposition_race": "acknowledgement_and_disposition",
                 "missing_control_extension": "control_extension_and_completion", "missing_condition_alert": "condition_completion_and_alert_acknowledgement",
                 "missing_stale_scan": "stale_scan_cannot_reopen", "missing_scan_transaction": "condition_scan_leaves_commit",
                 "missing_facility_scan": "stale_facility_scan_keeps", "missing_scan_first": "alert_scan_and_late_facility_command"}[mutation]
        before = len(payload["cases"])
        payload["cases"] = [row for row in payload["cases"] if token not in row["nodeid"]]
        removed = before - len(payload["cases"])
        payload["summary"]["collected"] -= removed
        payload["summary"]["passed"] -= removed
    elif mutation == "duplicate":
        payload["cases"][-1] = copy.deepcopy(payload["cases"][0])
    elif mutation == "missing_call":
        payload["cases"][0]["phases"].pop("call")
    elif mutation == "skipped":
        payload["cases"][0]["status"] = "skipped"
        payload["cases"][0]["phases"]["call"] = "skipped"
        payload["summary"]["passed"] -= 1
        payload["summary"]["skipped"] += 1
    elif mutation == "teardown_failed":
        payload["cases"][0]["phases"]["teardown"] = "failed"
    elif mutation == "wrong_count":
        payload["summary"]["passed"] -= 1
    elif mutation == "bool_count":
        payload["summary"]["skipped"] = False
    elif mutation in {"deselected", "collection_error", "subtest_failure", "subtest_skip"}:
        key = {"collection_error": "collection_errors", "subtest_failure": "subtests_failed", "subtest_skip": "subtests_skipped"}.get(mutation, mutation)
        payload["summary"][key] = 1
    elif mutation == "duplicate_report":
        payload["cases"][0]["duplicate_reports"] = 1
    elif mutation == "untrusted_node":
        payload["cases"][0]["nodeid"] = "/private/customer/path?token=secret"
    elif mutation == "bad_status":
        payload["cases"][0]["status"] = []
    elif mutation == "bad_phase":
        payload["cases"][0]["phases"]["call"] = {}
    elif mutation == "not_passed":
        payload["passed"] = False
    assert execution_error(payload) is not None


@pytest.mark.parametrize("mode", ["pass", "skip", "fail", "teardown", "subtest", "deselect", "xfail", "xpass", "collect_only"])
def test_collector_observes_real_pytest_reports_without_assertion_details(tmp_path, mode):
    root = tmp_path / "synthetic-suite"
    (root / "tests").mkdir(parents=True)
    test_file = root / SUITE
    test_file.write_text('''import pytest
@pytest.fixture
def cleanup():
    yield
    if MODE == "teardown":
        pytest.fail("private-assertion-value")
def test_actual_execution(cleanup, subtests):
    if MODE == "skip":
        pytest.skip("private-skip-reason")
    if MODE == "fail":
        pytest.fail("private-assertion-value")
    if MODE == "xfail":
        pytest.xfail("private-expected-failure")
    if MODE == "subtest":
        with subtests.test(private="private-context-value"):
            assert False, "private-assertion-value"
    with subtests.test():
        assert True
if MODE == "xpass":
    test_actual_execution = pytest.mark.xfail(reason="private-expected-failure", strict=False)(test_actual_execution)
'''.replace('MODE', repr(mode)))
    output = tmp_path / "execution.json"
    script = '''import json, sys, pytest
from pathlib import Path
from scripts.postgres_business_evidence import ExecutionCollector
collector = ExecutionCollector()
args = [sys.argv[1], "--rootdir", sys.argv[2], "-q", "--tb=no"]
if sys.argv[4] == "deselect": args += ["-k", "does_not_exist"]
if sys.argv[4] == "collect_only": args += ["--collect-only"]
code = pytest.main(args, plugins=[collector])
Path(sys.argv[3]).write_text(json.dumps(collector.payload(code, dialect="postgresql")))
'''
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    env.pop("PYTEST_ADDOPTS", None)
    result = subprocess.run([sys.executable, "-c", script, str(test_file), str(root), str(output), mode],
                            cwd=root, env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    payload = json.loads(output.read_text())
    summary = payload["summary"]
    assert summary["collected"] == 1
    assert payload["passed"] is False  # This synthetic suite lacks the required business scenarios.
    assert execution_error(payload) is not None
    if mode == "pass":
        assert summary["passed"] == summary["subtests_passed"] == 1
    elif mode in {"skip", "xfail", "xpass"}:
        assert summary["skipped"] == 1
    elif mode in {"fail", "teardown", "subtest"}:
        assert summary["failed"] == 1
    elif mode in {"deselect", "collect_only"}:
        assert summary["not_run"] == 1
        assert summary["deselected"] == int(mode == "deselect")
    if mode == "subtest":
        assert summary["subtests_failed"] == 1
    assert "private-" not in output.read_text()


def test_cli_without_opt_in_fails_and_retains_redacted_failure(tmp_path):
    output = tmp_path / "not-run.json"
    env = {**os.environ}
    env.pop("RUN_POSTGRES_TESTS", None)
    env.pop("DATABASE_URL", None)
    result = subprocess.run([sys.executable, "-m", "scripts.postgres_business_evidence", "--output", str(output)],
                            cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 2
    payload = json.loads(output.read_text())
    assert payload["passed"] is False and payload["failure_code"] == "postgres_execution_opt_in_required"
    before = output.read_bytes()
    repeated = subprocess.run([sys.executable, "-m", "scripts.postgres_business_evidence", "--output", str(output)],
                              cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, text=True, timeout=30)
    assert repeated.returncode == 2 and output.read_bytes() == before
