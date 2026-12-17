"""Safe execution diagnostics; these never authorize a release."""
from datetime import datetime, timedelta

from scripts.postgres_execution_context import context_error, release_context_error
from scripts.postgres_business_evidence import observed_scope_error, readiness_postgres_checks, readiness_scenario_deficits

_RETAINED_CODES = {"postgres_execution_scope_missing", "postgres_execution_scope_invalid", "postgres_execution_required_scenario_missing","postgres_execution_source_not_clean", "postgres_execution_commit_mismatch",
    "postgres_execution_context_missing", "postgres_execution_run_id_invalid", "postgres_execution_time_invalid",
    "postgres_execution_source_invalid", "postgres_execution_source_changed", "postgres_execution_time_future", "postgres_execution_expired"}


def postgres_execution_projection(report: dict, *, now: datetime, max_age: timedelta) -> dict:
    matches = readiness_postgres_checks(report)
    result = {"status": "blocked", "release_authorized": False, "evaluated_at": now.isoformat(), "reason_codes": []}
    if len(matches) != 1:
        result["reason_codes"] = ["postgres_execution_check_count_invalid"]
        return result
    item = matches[0]
    observed = item.get("observed")
    context = observed.get("execution_context") if isinstance(observed, dict) else None
    provenance = item.get("provenance")
    commit = provenance.get("commit_sha") if isinstance(provenance, dict) else None
    reason = item.get("reason")
    error = release_context_error(context, commit_sha=commit, now=now, max_age=max_age)
    if not error and report.get("expected_commit_sha") is not None and commit != report["expected_commit_sha"]:
        error = "postgres_execution_commit_mismatch"
    # Ingestion deliberately withholds observations when mandatory scenarios
    # are absent. That does not establish that the original lacked context.
    context_withheld = (context is None and item.get("status") != "passed"
                        and reason == "postgres_execution_required_scenario_missing")
    if error and not (context_withheld and error == "postgres_execution_context_missing"):
        result["reason_codes"].append(error)
    # A retained ingestion diagnosis may explain an old report without context.
    # Only fixed code-shaped values are projected, never arbitrary diagnostics.
    if item.get("status") != "passed" and isinstance(reason, str) and reason in _RETAINED_CODES and reason not in result["reason_codes"]:
        result["reason_codes"].append(reason)
    if (item.get("status") != "passed" or item.get("passed") is not True) and not result["reason_codes"]:
        result["reason_codes"].append("postgres_execution_not_accepted")
    if item.get("pilot_required") is not True:
        result["reason_codes"].append("postgres_execution_not_required")
    if context_error(context) is None:
        scope_error = observed_scope_error(observed)
        if scope_error and scope_error not in result["reason_codes"]:
            result["reason_codes"].append(scope_error)
        source = context["source_after"]
        result["execution"] = {key: context[key] for key in ("run_id", "started_at", "completed_at")}
        result["execution"].update({key: source[key] for key in ("file_count", "source_tree_hash", "observed_commit_sha", "tracked_inputs_clean")})
    if "postgres_execution_required_scenario_missing" in result["reason_codes"]:
        missing = readiness_scenario_deficits(item)
        if missing:
            result["missing_scenarios"] = missing
    result["status"] = "passed" if not result["reason_codes"] else "blocked"
    return result
