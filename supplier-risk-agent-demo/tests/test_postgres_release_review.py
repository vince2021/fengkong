"""Synthetic downstream review contracts; no external acceptance is asserted."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import json

import pytest

from scripts.pilot_release_gate import evaluate_report, main
from scripts.customer_pilot_preflight import _readiness_check
from scripts.verify_release_bundle import build_bundle_verification
from tests.workspace_evidence_helpers import passing_workspace_check
from tests.test_postgres_business_evidence import passing_readiness_check
from tests.test_verify_release_bundle import _bundle_inputs
from tests.test_customer_review_handoff import _inputs, _prepare

NOW = datetime(2026, 10, 5, 12, tzinfo=timezone.utc)
COMMIT = "a" * 40


def ready_report(*, executed_at=NOW):
    return {"report_version": "pilot-readiness-v1", "generated_at": NOW.isoformat(),
            "pilot_status": "ready", "production_status": "ready", "expected_commit_sha": COMMIT,
            "intake": {"status": "passed"},
            "checks": [passing_readiness_check(commit_sha=COMMIT, completed_at=executed_at), passing_workspace_check(observed_at=NOW)]}


@pytest.mark.parametrize("target", ["pilot", "production"])
def test_review_rechecks_actual_execution_at_review_time(target):
    payload = ready_report(executed_at=NOW-timedelta(days=6))
    # Keep the envelope fresh so the test isolates execution age.
    payload["checks"][0]["provenance"]["generated_at"] = NOW.isoformat()
    assert evaluate_report(payload, target=target, now=NOW) == (True, [])
    later = NOW + timedelta(days=2)  # Readiness age is only two days; execution age is eight.
    before = copy.deepcopy(payload)
    passed, failures = evaluate_report(payload, target=target, now=later)
    assert not passed
    assert failures == ["postgres_business: postgres_execution_expired"]
    assert payload == before


@pytest.mark.parametrize("target", ["pilot", "production"])
@pytest.mark.parametrize("mutation,error", [
    ("missing", "must appear exactly once"),
    ("duplicate", "must appear exactly once"),
    ("optional", "postgres_execution_not_required"),
    ("degraded", "postgres_execution_not_accepted"),
    ("missing_observed", "postgres_execution_context_missing"),
    ("missing_context", "postgres_execution_context_missing"),
    ("legacy", "postgres_execution_context_missing"),
    ("dirty", "postgres_execution_source_not_clean"),
    ("unknown", "postgres_execution_source_not_clean"),
    ("mismatch", "postgres_execution_commit_mismatch"),
    ("missing_provenance", "postgres_execution_commit_mismatch"),
    ("expected_commit", "differs from expected_commit_sha"),
    ("future", "postgres_execution_time_future"),
    ("changed", "postgres_execution_source_changed"),
])
def test_report_status_cannot_bypass_execution_context(target, mutation, error):
    payload = ready_report()
    item = payload["checks"][0]
    context = item["observed"]["execution_context"]
    if mutation == "missing": payload["checks"] = []
    elif mutation == "duplicate": payload["checks"].append(copy.deepcopy(item))
    elif mutation == "optional": item["pilot_required"] = False
    elif mutation == "degraded": item["status"] = "passed_with_degradation"
    elif mutation == "missing_observed": item.pop("observed")
    elif mutation == "missing_context": item["observed"].pop("execution_context")
    elif mutation == "legacy": context["schema_version"] = "unknown"
    elif mutation in {"dirty", "unknown"}:
        for key in ("source_before", "source_after"):
            context[key]["tracked_inputs_clean"] = False if mutation == "dirty" else None
    elif mutation == "mismatch": item["provenance"]["commit_sha"] = "b" * 40
    elif mutation == "missing_provenance": item.pop("provenance")
    elif mutation == "expected_commit": payload["expected_commit_sha"] = "b" * 40
    elif mutation == "future": item["observed"] = passing_readiness_check(completed_at=NOW+timedelta(minutes=6))["observed"]
    elif mutation == "changed": context["source_after"]["source_tree_hash"] = "b" * 64
    passed, failures = evaluate_report(payload, target=target, now=NOW)
    assert not passed
    assert any(error in failure for failure in failures), failures


def test_cli_and_preflight_reject_fresh_report_of_expired_execution(tmp_path, capsys):
    path = tmp_path / "ready.json"
    path.write_text(json.dumps(ready_report(executed_at=NOW-timedelta(days=8))))
    assert main(["--report", str(path), "--target", "pilot"], now=NOW) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["release_gate"] == "blocked"
    assert "postgres_execution_expired" in str(result["failures"])
    check, _ = _readiness_check(path, "pilot", NOW, None)
    assert check["status"] == "failed"
    assert "postgres_execution_expired" in check["reason"]


def test_bundle_rechecks_execution_even_when_readiness_status_is_ready(tmp_path):
    evidence, report, ready_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    assert build_bundle_verification(target="pilot", readiness_report_path=ready_path,
        preflight_report_path=preflight_path, evidence_dir=evidence, intake_manifest_path=manifest_path, now=NOW)["status"] == "passed"
    item = next(row for row in report["checks"] if row["key"] == "postgres_business")
    item["observed"]["execution_context"] = passing_readiness_check(completed_at=NOW-timedelta(days=8))["observed"]["execution_context"]
    ready_path.write_text(json.dumps(report))
    result = build_bundle_verification(target="pilot", readiness_report_path=ready_path,
        preflight_report_path=preflight_path, evidence_dir=evidence, intake_manifest_path=manifest_path, now=NOW)
    assert result["status"] == "blocked"
    assert any("postgres_execution_expired" in failure for failure in result["failures"])


def test_review_handoff_refuses_stale_execution_before_creating_snapshot(tmp_path, monkeypatch):
    inputs = _inputs(tmp_path, monkeypatch, "pilot")
    report = json.loads(inputs["readiness"].read_text())
    item = next(row for row in report["checks"] if row["key"] == "postgres_business")
    item["observed"]["execution_context"] = passing_readiness_check(completed_at=NOW-timedelta(days=8))["observed"]["execution_context"]
    inputs["readiness"].write_text(json.dumps(report))
    with pytest.raises(ValueError, match="handoff_readiness_invalid"):
        _prepare(inputs)
    assert not inputs["output"].exists()
