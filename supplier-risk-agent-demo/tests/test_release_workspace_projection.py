"""Workspace diagnostics agree with the gate and do not export raw evidence."""
import copy
import json
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.release_readiness import load_release_readiness
from backend.release_workspace_projection import workspace_observation_projection
from backend.security import Principal, get_current_principal
from scripts.pilot_release_gate import evaluate_report
from tests.test_pilot_release_gate import report as ready_report

NOW = datetime(2026, 11, 9, 2, tzinfo=timezone.utc)


def payload():
    return ready_report(generated_at=NOW)


@pytest.mark.parametrize('mutation,code', [
    ('fresh', None), ('expired', 'workspace_observation_expired'),
    ('future', 'workspace_observation_time_future'), ('no_time', 'workspace_observation_time_invalid'),
    ('no_zone', 'workspace_observation_time_invalid'), ('late', 'workspace_observation_after_envelope'),
    ('no_envelope', 'workspace_observation_envelope_time_invalid'),
    ('duplicate', 'workspace_observation_check_count_invalid'), ('missing', 'workspace_observation_check_count_invalid'),
    ('not_run', 'workspace_observation_not_run'),
    ('failed', 'workspace_observation_not_accepted'), ('optional', 'workspace_observation_not_accepted'),
])
def test_fixed_workspace_diagnostics_match_current_gate(tmp_path, mutation, code):
    report = payload()
    item = report['checks'][-1]
    if mutation == 'expired': item['observed']['observed_at'] = (NOW-timedelta(days=8)).isoformat()
    elif mutation == 'future': item['observed']['observed_at'] = (NOW+timedelta(minutes=6)).isoformat()
    elif mutation == 'no_time': item.pop('observed')
    elif mutation == 'no_zone': item['observed']['observed_at'] = '2026-11-09T02:00:00'
    elif mutation == 'late': item['provenance']['generated_at'] = (NOW-timedelta(hours=1)).isoformat()
    elif mutation == 'no_envelope': item.pop('provenance')
    elif mutation == 'duplicate': report['checks'].append(copy.deepcopy(item))
    elif mutation == 'missing': report['checks'].pop()
    elif mutation == 'not_run':
        item.update(status='not_run', passed=False)
        item.pop('observed')
        item.pop('provenance')
    elif mutation == 'failed': item['status'] = 'failed'
    elif mutation == 'optional': item['pilot_required'] = False
    path = tmp_path / 'readiness.json'; path.write_text(json.dumps(report)); original = path.read_bytes()
    result = load_release_readiness(str(path), now=NOW)
    observation = result['workspace_observation']
    passed, _ = evaluate_report(report, target='pilot', now=NOW)
    assert passed is (code is None)
    assert result['current_gate']['pilot']['passed'] is passed
    assert observation['status'] == ('passed' if passed else 'blocked')
    assert observation['release_authorized'] is False
    if mutation == 'not_run': assert observation['reason_codes'] == [code]
    elif code: assert code in observation['reason_codes']
    else: assert observation['reason_codes'] == []
    assert path.read_bytes() == original


@pytest.mark.parametrize('value', ['private-sentinel-token', {'secret': 'private-sentinel-token'}, None])
def test_projection_never_exposes_invalid_times_extra_fields_or_arbitrary_reasons(value):
    report = payload(); item = report['checks'][-1]
    item['observed'] = {'observed_at': value, 'access_token': 'private-sentinel-token'}
    item['reason'] = 'private-sentinel-token'; item['provenance']['secret'] = 'private-sentinel-token'
    result = workspace_observation_projection(report, now=NOW, max_age=timedelta(hours=168))
    assert result['reason_codes'] == ['workspace_observation_time_invalid']
    assert 'observed_at' not in result
    assert 'private-sentinel-token' not in json.dumps(result)


def test_valid_time_is_normalized_without_copying_extra_observation_fields():
    report = payload(); item = report['checks'][-1]
    item['observed'] = {'observed_at': '2026-11-09T10:00:00+08:00', 'raw': 'private-sentinel-token'}
    result = workspace_observation_projection(report, now=NOW, max_age=timedelta(hours=168))
    assert result['status'] == 'passed'
    assert result['observed_at'] == '2026-11-09T10:00:00+08:00'
    assert 'private-sentinel-token' not in json.dumps(result)


def test_api_exposes_current_block_reason_only_to_audit_capable_roles(tmp_path):
    report = ready_report(); item = report['checks'][-1]
    item['observed']['observed_at'] = (datetime.now(timezone.utc)-timedelta(days=8)).isoformat()
    item['observed']['access_token'] = 'private-sentinel-token'
    report['tenant_id'] = 'tenant-test'
    path = tmp_path / 'readiness.json'; path.write_text(json.dumps(report)); original = path.read_bytes()
    try:
        with patch.dict(os.environ, {'PILOT_READINESS_REPORT_PATH': str(path)}):
            app.dependency_overrides[get_current_principal] = lambda: Principal(
                subject='auditor', name='审计人员', roles=('auditor',), permissions=frozenset({'audit:view'}),
                tenant_id='tenant-test', client_id='platform-console')
            response = TestClient(app).get('/api/v1/operations/release-readiness')
            assert response.status_code == 200
            result = response.json()
            assert result['status'] == 'blocked' and result['pilot_status'] == 'ready'
            assert result['workspace_observation']['reason_codes'] == ['workspace_observation_expired']
            assert result['release_authorized'] is False
            assert 'private-sentinel-token' not in response.text
            app.dependency_overrides[get_current_principal] = lambda: Principal(
                subject='manager', name='客户经理', roles=('relationship_manager',), permissions=frozenset(),
                tenant_id='tenant-test', client_id='platform-console')
            denied = TestClient(app).get('/api/v1/operations/release-readiness')
            assert denied.status_code == 403
            assert 'workspace_observation' not in denied.text
    finally:
        app.dependency_overrides.clear()
    assert path.read_bytes() == original
