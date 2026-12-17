"""Shared workspace observation checks and fixed public diagnostics."""
from datetime import datetime, timedelta
from typing import Any

TIME_ERRORS = {
    'workspace_observation_time_invalid': 'workspace smoke observed_at 必须是带时区时间',
    'workspace_observation_time_future': 'workspace smoke 实际观察时间来自未来',
    'workspace_observation_expired': 'workspace smoke 实际观察已过期，重新封装不能延长执行有效期',
    'workspace_observation_envelope_time_invalid': 'workspace smoke 封套生成时间缺失或无效',
    'workspace_observation_after_envelope': 'workspace smoke 实际观察时间晚于封套生成时间',
}
REPORT_ERRORS = {**{code: f'workspace_smoke: {message}' for code, message in TIME_ERRORS.items()},
    'workspace_observation_not_run': 'workspace_smoke evidence was not collected',
    'workspace_observation_check_count_invalid': 'workspace_smoke must appear exactly once',
    'workspace_observation_not_accepted': 'workspace_smoke must be required and passed'}


def parse_observation_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None
    return result if result.tzinfo is not None else None


def observation_time_error_code(observed_at: Any, *, now: datetime | None = None,
                                max_age: timedelta = timedelta(hours=168),
                                envelope_at: Any = None) -> str | None:
    observed = parse_observation_time(observed_at)
    if observed is None:
        return 'workspace_observation_time_invalid'
    if now is None:
        return None
    if observed > now + timedelta(minutes=5):
        return 'workspace_observation_time_future'
    if now - observed > max_age:
        return 'workspace_observation_expired'
    envelope = parse_observation_time(envelope_at)
    if envelope is None:
        return 'workspace_observation_envelope_time_invalid'
    if observed > envelope + timedelta(minutes=5):
        return 'workspace_observation_after_envelope'
    return None


def observation_time_error(observed_at: Any, **kwargs) -> str | None:
    code = observation_time_error_code(observed_at, **kwargs)
    return TIME_ERRORS[code] if code else None


def report_observation_errors(checks: Any, *, now: datetime, max_age: timedelta) -> list[str]:
    rows = [row for row in checks if isinstance(row, dict) and row.get('key') == 'workspace_smoke'] if isinstance(checks, list) else []
    if len(rows) != 1:
        return ['workspace_observation_check_count_invalid']
    item = rows[0]
    observed = item.get('observed')
    provenance = item.get('provenance')
    if item.get('status') == 'not_run' and observed is None and provenance is None:
        return ['workspace_observation_not_run']
    code = observation_time_error_code(
        observed.get('observed_at') if isinstance(observed, dict) else None,
        now=now, max_age=max_age,
        envelope_at=provenance.get('generated_at') if isinstance(provenance, dict) else None)
    codes = [code] if code else []
    if item.get('pilot_required') is not True or item.get('status') != 'passed' or item.get('passed') is not True:
        codes.append('workspace_observation_not_accepted')
    return codes
