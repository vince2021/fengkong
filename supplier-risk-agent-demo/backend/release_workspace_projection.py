"""Current workspace diagnostics without raw payloads or release authority."""
from datetime import datetime, timedelta

from scripts.workspace_observation import parse_observation_time, report_observation_errors


def workspace_observation_projection(report: dict, *, now: datetime, max_age: timedelta) -> dict:
    checks = report.get('checks')
    codes = report_observation_errors(checks, now=now, max_age=max_age)
    result = {'status': 'blocked' if codes else 'passed', 'release_authorized': False,
              'evaluated_at': now.isoformat(), 'reason_codes': codes}
    rows = [row for row in checks if isinstance(row, dict) and row.get('key') == 'workspace_smoke'] if isinstance(checks, list) else []
    if len(rows) == 1:
        observed = rows[0].get('observed')
        value = parse_observation_time(observed.get('observed_at')) if isinstance(observed, dict) else None
        if value is not None:
            result['observed_at'] = value.isoformat()
    return result
