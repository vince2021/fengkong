"""A fresh readiness report cannot renew an older workspace observation."""
import copy
import json
from datetime import datetime, timedelta, timezone

import pytest

from backend.release_readiness import load_release_readiness
from scripts.evidence_envelope import build_envelope
from scripts.pilot_readiness import build_report
from scripts.pilot_release_gate import evaluate_report, main as gate_main
from tests.test_pilot_readiness import workspace_payload, oidc_payload
from tests.test_postgres_business_evidence import passing_payload

NOW = datetime(2026, 11, 9, 2, tzinfo=timezone.utc)


def build_synthetic_report(tmp_path, *, observed_at=NOW):
    payloads = {
        'postgres-schema-report.json': {'passed': True},
        'postgres-business-regression.json': passing_payload(completed_at=NOW),
        'container-readiness.json': {'status': 'ready', 'checks': {'database': {'state': 'ready'}}},
        'oidc-e2e.json': oidc_payload(),
        'workspace-smoke.json': workspace_payload(observed_at=observed_at.isoformat()),
    }
    for name, payload in payloads.items():
        (tmp_path / name).write_text(json.dumps(build_envelope(
            payload, source='synthetic-local-time-test', commit_sha='a' * 40,
            generated_at=NOW.isoformat())))
    report = build_report(tmp_path, now=NOW)
    assert report['pilot_status'] == 'ready'
    return report


def test_generated_report_expires_when_actual_observation_expires_first(tmp_path, monkeypatch, capsys):
    report = build_synthetic_report(tmp_path, observed_at=NOW-timedelta(hours=167))
    item = next(row for row in report['checks'] if row['key'] == 'workspace_smoke')
    assert item['observed'] == {'observed_at': (NOW-timedelta(hours=167)).isoformat()}
    assert evaluate_report(report, target='pilot', now=NOW) == (True, [])
    path = tmp_path / 'readiness.json'
    path.write_text(json.dumps(report))
    originals = {p: p.read_bytes() for p in tmp_path.iterdir()}
    later = NOW + timedelta(hours=2)
    passed, failures = evaluate_report(report, target='pilot', now=later)
    assert not passed and any('实际观察已过期' in x for x in failures)
    assert 'readiness report is stale' not in failures
    projected = load_release_readiness(str(path), now=later)
    assert projected['status'] == 'blocked'
    assert projected['pilot_status'] == 'ready'
    assert projected['current_gate']['pilot']['passed'] is False
    assert projected['release_authorized'] is False
    monkeypatch.setattr('sys.argv', ['gate', '--report', str(path), '--target', 'pilot'])
    assert gate_main(now=later) == 1
    assert json.loads(capsys.readouterr().out)['release_gate'] == 'blocked'
    assert all(p.read_bytes() == original for p, original in originals.items())


@pytest.mark.parametrize('mutation,expected', [
    ('missing_row', 'exactly once'), ('duplicate', 'exactly once'),
    ('missing_observed', 'observed_at'), ('no_timezone', 'observed_at'),
    ('future', '来自未来'), ('late_envelope', '晚于封套'),
    ('missing_provenance', '封套生成时间'), ('missing_envelope_time', '封套生成时间'),
    ('optional', 'required and passed'), ('failed', 'required and passed'),
    ('false_passed', 'required and passed'),
])
@pytest.mark.parametrize('target', ['pilot', 'production'])
def test_gate_fails_closed_for_old_or_invalid_workspace_projection(tmp_path, mutation, expected, target):
    report = build_synthetic_report(tmp_path)
    report['production_status'] = 'ready'
    item = next(row for row in report['checks'] if row['key'] == 'workspace_smoke')
    if mutation == 'missing_row': report['checks'].remove(item)
    elif mutation == 'duplicate': report['checks'].append(copy.deepcopy(item))
    elif mutation == 'missing_observed': item.pop('observed')
    elif mutation == 'no_timezone': item['observed']['observed_at'] = '2026-11-09T02:00:00'
    elif mutation == 'future': item['observed']['observed_at'] = (NOW+timedelta(minutes=6)).isoformat()
    elif mutation == 'late_envelope': item['provenance']['generated_at'] = (NOW-timedelta(hours=1)).isoformat()
    elif mutation == 'missing_provenance': item.pop('provenance')
    elif mutation == 'missing_envelope_time': item['provenance'].pop('generated_at')
    elif mutation == 'optional': item['pilot_required'] = False
    elif mutation == 'failed': item['status'] = 'failed'
    else: item['passed'] = False
    passed, failures = evaluate_report(report, target=target, now=NOW)
    assert not passed and any('workspace_smoke' in x and expected in x for x in failures)


@pytest.mark.parametrize('age,max_hours,passes', [(168,168,True), (168.001,168,False), (24,24,True), (24.001,24,False)])
def test_actual_observation_age_boundary_and_custom_limit(tmp_path, age, max_hours, passes):
    report = build_synthetic_report(tmp_path, observed_at=NOW-timedelta(hours=min(age,167)))
    item = next(row for row in report['checks'] if row['key'] == 'workspace_smoke')
    item['observed']['observed_at'] = (NOW-timedelta(hours=age)).isoformat()
    result, failures = evaluate_report(report, target='pilot', now=NOW, max_age_hours=max_hours)
    assert result is passes, failures
    if not passes: assert any('实际观察已过期' in x for x in failures)


def test_preflight_rechecks_actual_observation_at_current_time(tmp_path):
    from scripts.customer_pilot_preflight import _readiness_check
    report = build_synthetic_report(tmp_path, observed_at=NOW-timedelta(hours=167))
    report['intake'] = {
        'status': 'passed', 'target': 'pilot',
        'accepted': ['oidc', 'workspace'], 'missing': [], 'invalid': [],
    }
    path = tmp_path / 'readiness.json'
    path.write_text(json.dumps(report))
    original = path.read_bytes()
    check, _ = _readiness_check(path, 'pilot', NOW, None)
    assert check['status'] == 'passed'
    check, _ = _readiness_check(path, 'pilot', NOW+timedelta(hours=2), None)
    assert check['status'] == 'failed' and '实际观察已过期' in check['reason']
    assert path.read_bytes() == original


def test_bundle_refuses_expired_workspace_with_fresh_report(tmp_path):
    from tests.test_verify_release_bundle import _bundle_inputs
    from scripts.verify_release_bundle import build_bundle_verification
    evidence, report, ready_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    now = datetime.fromisoformat(report['generated_at'].replace('Z', '+00:00'))
    args = dict(target='pilot', readiness_report_path=ready_path,
                preflight_report_path=preflight_path, evidence_dir=evidence,
                intake_manifest_path=manifest_path, now=now)
    assert build_bundle_verification(**args)['status'] == 'passed'
    item = next(row for row in report['checks'] if row['key'] == 'workspace_smoke')
    item['observed']['observed_at'] = (now-timedelta(days=8)).isoformat()
    ready_path.write_text(json.dumps(report))
    original = ready_path.read_bytes()
    result = build_bundle_verification(**args)
    assert result['status'] == 'blocked'
    assert any('workspace_smoke' in x and '实际观察已过期' in x for x in result['failures'])
    assert ready_path.read_bytes() == original


def test_review_handoff_refuses_missing_workspace_summary_before_freezing(tmp_path, monkeypatch):
    from tests.test_customer_review_handoff import _inputs, _prepare
    inputs = _inputs(tmp_path, monkeypatch, 'pilot')
    path = inputs['readiness']
    report = json.loads(path.read_text())
    next(row for row in report['checks'] if row['key'] == 'workspace_smoke').pop('observed')
    path.write_text(json.dumps(report))
    original = path.read_bytes()
    with pytest.raises(ValueError, match='handoff_readiness_invalid'):
        _prepare(inputs)
    assert not inputs['output'].exists()
    assert path.read_bytes() == original
