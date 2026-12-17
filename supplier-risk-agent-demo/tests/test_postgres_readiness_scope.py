"""Historical ready reports must satisfy the current required scenario scope."""
import copy
import json
from datetime import datetime, timezone

import pytest

from backend.release_readiness import load_release_readiness
from scripts.pilot_release_gate import evaluate_report
from scripts.postgres_business_evidence import REQUIRED_SCENARIOS, scenario_coverage
from tests.test_pilot_release_gate import report
from tests.test_postgres_business_evidence import passing_payload


@pytest.mark.parametrize("mutation,code", [
    ("current", None), ("legacy", "postgres_execution_scope_missing"),
    ("missing_new_scenario", "postgres_execution_required_scenario_missing"),
    ("count_short", "postgres_execution_required_scenario_missing"),
    ("boolean", "postgres_execution_scope_invalid"),
    ("private_extra", "postgres_execution_scope_invalid"),
    ("optional_business_check", "postgres_execution_not_required"),
    ("inconsistent_pass", "postgres_execution_not_accepted"),
])
def test_historical_ready_scope_is_rechecked_by_gate_and_operations(tmp_path, mutation, code):
    payload = report(production_status="ready")
    item = payload["checks"][1]
    coverage = item["observed"]["scenario_coverage"]
    if mutation == "legacy":
        item["observed"].pop("scenario_coverage")
    elif mutation == "missing_new_scenario":
        coverage.pop("PostgresCorporateCreditGoldenPathTest::test_legacy_proposal_cannot_deliver_above_application_limit")
    elif mutation == "count_short":
        name = next(name for name, count in REQUIRED_SCENARIOS.items() if count > 1)
        coverage[name] = REQUIRED_SCENARIOS[name] - 1
    elif mutation == "boolean":
        coverage[next(iter(coverage))] = True
    elif mutation == "private_extra":
        coverage["private-sentinel-token"] = 1
    elif mutation == "optional_business_check":
        item["pilot_required"] = False
    elif mutation == "inconsistent_pass":
        item["passed"] = False
    # The historical status, counts and context stay ready/current: neither
    # a green status nor the same total proves that today's scope was covered.
    path = tmp_path / "readiness.json"
    path.write_text(json.dumps(payload))
    original = path.read_bytes()
    now = datetime.now(timezone.utc)
    projected = load_release_readiness(str(path), now=now)
    for target in ("pilot", "production"):
        strict_intake = target == "production"
        passed, failures = evaluate_report(payload, target=target, now=now, require_intake_manifest=strict_intake)
        assert passed is (code is None and not strict_intake)
        assert projected["current_gate"][target]["passed"] is passed
        if code:
            assert any(code in failure for failure in failures)
    execution = projected["postgres_execution"]
    assert execution["status"] == ("passed" if code is None else "blocked")
    if code:
        assert code in execution["reason_codes"]
    assert execution["release_authorized"] is False
    assert "private-sentinel-token" not in json.dumps(projected)
    assert path.read_bytes() == original


def test_coverage_is_extracted_from_actual_validated_cases_and_rejects_failed_input():
    payload = passing_payload()
    original = copy.deepcopy(payload)
    assert scenario_coverage(payload) == REQUIRED_SCENARIOS
    assert payload == original
    payload["cases"].pop()
    with pytest.raises(ValueError, match="postgres_execution_not_accepted"):
        scenario_coverage(payload)


@pytest.mark.parametrize("target", ["pilot", "production"])
@pytest.mark.parametrize("mode", ["retained", "ingestion", "invalid", "duplicate", "complete"])
def test_release_gate_cli_exports_only_verified_shape_deficits(tmp_path, capsys, target, mode):
    from scripts.pilot_release_gate import main

    name = "test_postgres_competing_final_approvals_deliver_once"
    payload = report(production_status="ready")
    check = payload["checks"][1]
    observed = check["observed"]["scenario_coverage"]
    if mode in {"retained", "ingestion", "invalid", "duplicate"}:
        observed.pop(name)
    if mode in {"ingestion", "invalid", "duplicate"}:
        check.update(status="invalid", passed=False, reason="postgres_execution_required_scenario_missing",
                     diagnostic_scenario_coverage=observed)
        check.pop("observed")
    if mode == "invalid":
        observed["private-key-or-path"] = 1
    if mode == "duplicate":
        payload["checks"].append(copy.deepcopy(check))
    path = tmp_path / "readiness.json"
    path.write_text(json.dumps(payload))
    exit_code = main(["--report", str(path), "--target", target])
    output = json.loads(capsys.readouterr().out)
    assert output["release_authorized"] is False
    assert exit_code == (0 if mode == "complete" and target == "pilot" else 1)
    if mode in {"retained", "ingestion"}:
        assert output["release_gate"] == "blocked"
        assert output["postgres_missing_scenarios"] == [{"scenario": name, "observed": 0, "required": 1}]
        assert "rerun the full current PostgreSQL suite" in output["postgres_remediation"]
    else:
        assert "postgres_missing_scenarios" not in output
        assert "postgres_remediation" not in output
    assert "private-key-or-path" not in json.dumps(output)
