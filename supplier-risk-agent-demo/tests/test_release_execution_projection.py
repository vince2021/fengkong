"""Current diagnostics must not present an old ready report as release authority."""
from datetime import datetime, timedelta, timezone
import copy
import json

import pytest

from backend.release_readiness import load_release_readiness
from scripts.evidence_envelope import build_envelope
from scripts.pilot_readiness import build_report
from tests.workspace_evidence_helpers import passing_workspace_check
from tests.test_postgres_business_evidence import passing_payload, passing_readiness_check
from scripts.postgres_business_evidence import REQUIRED_SCENARIOS

NOW = datetime(2026, 11, 6, 2, tzinfo=timezone.utc)


def report(executed_at=NOW):
    return {"report_version":"pilot-readiness-v1", "generated_at":NOW.isoformat(),
        "pilot_status":"ready", "production_status":"ready", "checks":[passing_readiness_check(completed_at=executed_at), passing_workspace_check(observed_at=NOW)]}


def project(tmp_path, payload):
    path=tmp_path/'readiness.json';path.write_text(json.dumps(payload))
    result=load_release_readiness(str(path),now=NOW)
    assert json.loads(path.read_text())==payload
    assert result['release_authorized'] is False
    return result


def test_fresh_report_of_expired_execution_is_blocked_in_api_projection(tmp_path):
    result=project(tmp_path,report(NOW-timedelta(days=8)))
    assert result['status']=='blocked' and result['pilot_status']=='ready'
    assert result['current_gate']['pilot']['passed'] is False
    assert result['postgres_execution']['reason_codes']==['postgres_execution_expired']
    assert result['postgres_execution']['execution']['completed_at']==(NOW-timedelta(days=8)).isoformat()


def test_valid_context_is_diagnostic_only_and_unknown_git_stays_unknown(tmp_path):
    payload=report();result=project(tmp_path,payload)
    assert result['status']=='ready' and result['current_gate']['pilot']['passed'] is True
    assert result['postgres_execution']['status']=='passed' and result['postgres_execution']['release_authorized'] is False
    for key in ('source_before','source_after'):
        payload['checks'][0]['observed']['execution_context'][key]['tracked_inputs_clean']=None
    result=project(tmp_path,payload)
    assert result['status']=='blocked'
    assert result['postgres_execution']['execution']['tracked_inputs_clean'] is None


@pytest.mark.parametrize('mutation', ['unknown_extra','secret_reason','missing_context','duplicate','changed_commit'])
def test_only_validated_execution_fields_and_fixed_diagnostics_are_exposed(tmp_path,mutation):
    payload=report()
    item=payload['checks'][0]
    if mutation=='unknown_extra':item['observed']['execution_context']['access_token']='must-not-leak'
    elif mutation=='secret_reason':
        item['status']='invalid';item['reason']='postgres_execution_private_secret'
    elif mutation=='missing_context':item['observed'].pop('execution_context')
    elif mutation=='duplicate':payload['checks'].append(copy.deepcopy(item))
    else:item['provenance']['commit_sha']='b'*40
    result=project(tmp_path,payload)
    evidence=result['postgres_execution']
    assert evidence['status']=='blocked'
    if mutation in {'unknown_extra','missing_context','duplicate'}:assert 'execution' not in evidence
    assert 'must-not-leak' not in json.dumps(evidence) and 'private_secret' not in json.dumps(evidence)


def test_ingestion_retains_valid_execution_observation_without_passing_release(tmp_path):
    payload=passing_payload(completed_at=NOW)
    for key in ('source_before','source_after'):
        payload['execution_context'][key]['tracked_inputs_clean']=False
    path=tmp_path/'postgres-business-regression.json'
    path.write_text(json.dumps(build_envelope(payload,source='synthetic-test',commit_sha='a'*40,generated_at=NOW.isoformat())))
    built=build_report(tmp_path,now=NOW)
    item=next(row for row in built['checks'] if row['key']=='postgres_business')
    assert item['status']=='invalid' and item['reason']=='postgres_execution_source_not_clean'
    assert item['observed']['execution_context']==payload['execution_context']
    projected=project(tmp_path,built)
    assert projected['postgres_execution']['execution']['tracked_inputs_clean'] is False
    assert projected['postgres_execution']['reason_codes']==['postgres_execution_source_not_clean']


@pytest.mark.parametrize("family", [
    "test_postgres_document_gate_preview_scope_and_read_only",
    "test_postgres_rating_analysis_override_and_read_only",
    "test_postgres_rating_analysis_suspended_dependencies_and_safe_errors",
    "test_postgres_rating_analysis_pinned_custom_model_without_baseline",
    "test_postgres_rating_analysis_tenant_isolation_and_permissions",
    "test_postgres_competing_final_approvals_deliver_once",
])
def test_old_execution_missing_current_scenario_remains_explicit_and_immutable(tmp_path, family):
    payload=passing_payload(completed_at=NOW)
    payload["cases"]=[row for row in payload["cases"] if not row["nodeid"].endswith("::"+family)]
    payload["summary"]["collected"]-=1
    payload["summary"]["passed"]-=1
    path=tmp_path/"postgres-business-regression.json"
    path.write_text(json.dumps(build_envelope(payload,source="synthetic-old-suite",commit_sha="a"*40,generated_at=NOW.isoformat())))
    original=path.read_bytes()
    built=build_report(tmp_path,now=NOW)
    item=next(row for row in built["checks"] if row["key"]=="postgres_business")
    assert item["status"]=="invalid" and item["reason"]=="postgres_execution_required_scenario_missing"
    assert "observed" not in item
    projected=project(tmp_path,built)
    evidence=projected["postgres_execution"]
    assert evidence["reason_codes"]==["postgres_execution_required_scenario_missing"]
    assert evidence["status"]=="blocked" and evidence["release_authorized"] is False
    assert "execution" not in evidence
    assert evidence["missing_scenarios"] == [{"scenario": family, "observed": 0, "required": 1}]
    assert path.read_bytes()==original



def test_retained_partial_coverage_shows_only_fixed_scenario_deficit(tmp_path):
    payload = report()
    family = "test_postgres_credit_transaction_races"
    required = REQUIRED_SCENARIOS[family]
    coverage = payload["checks"][0]["observed"]["scenario_coverage"]
    coverage[family] = required - 1
    result = project(tmp_path, payload)
    assert not result["current_gate"]["pilot"]["passed"]
    assert result["postgres_execution"]["missing_scenarios"] == [
        {"scenario": family, "observed": required - 1, "required": required}]
    coverage["unrecognized_private_scenario"] = 0
    evidence = project(tmp_path, payload)["postgres_execution"]
    assert evidence["reason_codes"] == ["postgres_execution_scope_invalid"]
    assert "missing_scenarios" not in evidence
    assert "unrecognized_private_scenario" not in json.dumps(evidence)


def test_diagnostic_coverage_cannot_supply_missing_required_observation(tmp_path):
    payload = report()
    item = payload["checks"][0]
    item["diagnostic_scenario_coverage"] = item["observed"].pop("scenario_coverage")
    result = project(tmp_path, payload)
    assert not result["current_gate"]["pilot"]["passed"]
    assert result["postgres_execution"]["reason_codes"] == ["postgres_execution_scope_missing"]
    assert "missing_scenarios" not in result["postgres_execution"]
