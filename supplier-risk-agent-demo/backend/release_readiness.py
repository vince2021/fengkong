"""Read-only projection of an externally generated pilot readiness report."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path
import re
from typing import Any

from scripts.customer_artifact_custody import verify_custody_manifest
from scripts.customer_execution_chain import verify_execution_chain
from scripts.customer_execution_receipt import normalize_deployment_identity
from scripts.deployment_identity import bind_deployment_identities
from scripts.customer_pilot_acceptance import verify_acceptance
from scripts.customer_acceptance_sla_policy import verify_policy as verify_acceptance_sla_policy
from scripts.customer_pilot_preflight import (
    final_preflight_check_failures, non_customer_evidence_reason, preflight_readiness_binding_failures,
    preflight_trust_binding_failures,
    verify_preflight_report,
)
from scripts.evidence_envelope import canonical_json
from scripts.release_event_log import verify_release_event_log
from scripts.final_release_acceptance import final_acceptance_evidence_age, verify_final_acceptance
from scripts.release_evidence_age import DEFAULT_DELIVERY_MAX_AGE_HOURS, bounded_evidence_age, valid_delivery_max_age
from backend.evidence_json import read_evidence_json
from backend.evidence_signing_trust import load_trust_directory
from backend.release_postgres_projection import postgres_execution_projection
from backend.release_workspace_projection import workspace_observation_projection
from scripts.intake_customer_evidence import (
    BACKUP_MIGRATION_MISMATCH, INTAKE_EVIDENCE_EXPIRED, INTAKE_MANIFEST_SELECTION_MISMATCH_CODE, INTAKE_MANIFEST_VERSION,
    INTAKE_TIMESTAMP_UNVERIFIED, OUTPUT_FILES, READINESS_INTAKE_BINDING_INVALID, READINESS_INTAKE_ENVELOPE_MISMATCH,
    STATIC_CHECK_INPUT, UNRECOGNIZED_INPUT,
)
from scripts.pilot_release_gate import evaluate_report, evidence_timestamp_issue, intake_gate_issues
from scripts.pilot_readiness import EVIDENCE_SPECS
from scripts.validate_customer_evidence import valid_restore_verification_elapsed_ms


REPORT_VERSION = "pilot-readiness-v1"
RELEASE_CHAIN_SCHEMA_VERSION = "release-chain-projection-v1"
_BATCH_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_ARCHIVE_VERSION = "release-evidence-archive-v1"
_RELEASE_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
_EVENT_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def _parse_utc_time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else None


def _configured_evidence_max_age(value: str | None) -> int | None:
    if value is None or value == "":
        return DEFAULT_DELIVERY_MAX_AGE_HOURS
    if not re.fullmatch(r"[0-9]{1,3}", value):
        return None
    hours = int(value)
    return hours if valid_delivery_max_age(hours) else None


def _configured_sla_hours(value: int | str | None) -> tuple[int | None, bool]:
    if value is None or value == "":
        return None, False
    if isinstance(value, bool):
        return None, True
    try:
        hours = int(value)
    except (TypeError, ValueError):
        return None, True
    if str(hours) != str(value).strip() or not 1 <= hours <= 8760:
        return None, True
    return hours, False


def _acceptance_sla_policy_projection(
    path_value: str | None,
    *,
    target: str,
    expected_tenant_id: str | None,
    now: datetime,
) -> tuple[dict[str, Any], dict[str, Any] | None, str | None]:
    """Load an approved policy and expose only fields needed by release operations."""
    if not path_value or not path_value.strip():
        return {"status": "not_configured"}, None, None
    try:
        payload = read_evidence_json(Path(path_value).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {"status": "invalid"}, None, None
    valid, failures = verify_acceptance_sla_policy(
        payload,
        target=target,
        tenant_id=expected_tenant_id,
        now=now,
    )
    if not isinstance(payload, dict):
        return {"status": "invalid"}, None, None
    projection: dict[str, Any] = {
        "status": "approved" if valid else "invalid",
        "failures": [str(value)[:240] for value in failures[:10]],
    }
    for key in ("policy_ref", "policy_hash", "effective_from", "expires_at"):
        value = payload.get(key)
        if isinstance(value, str):
            projection[key] = value
    for key in ("submission_hours", "remediation_hours"):
        value = payload.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            projection[key] = value
    artifact_digest = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest() if valid else None
    return projection, payload if valid else None, artifact_digest


def _acceptance_sla_projection(
    acceptance: dict[str, Any],
    *,
    started_at: datetime | None,
    started_from: str | None,
    submission_hours: int | None,
    submission_invalid: bool,
    remediation_hours: int | None,
    remediation_invalid: bool,
    now: datetime,
) -> dict[str, Any]:
    projection: dict[str, Any] = {
        "status": "not_configured",
        "submission_status": "not_configured",
        "remediation_status": "not_applicable",
    }
    if submission_invalid or remediation_invalid:
        projection["status"] = "invalid"
        projection["submission_status"] = "invalid" if submission_invalid else "not_configured"
        projection["remediation_status"] = "invalid" if remediation_invalid else "not_applicable"
        return projection

    accepted_at = _parse_utc_time(acceptance.get("accepted_at"))
    decision = acceptance.get("decision")
    if submission_hours is not None:
        projection["submission_hours"] = submission_hours
        if started_at is None:
            projection["submission_status"] = "unavailable"
        else:
            due_at = started_at + timedelta(hours=submission_hours)
            projection.update({
                "started_at": started_at.isoformat().replace("+00:00", "Z"),
                "started_from": started_from,
                "due_at": due_at.isoformat().replace("+00:00", "Z"),
                "submission_status": (
                    "met" if accepted_at is not None and accepted_at <= due_at
                    else "overdue" if (accepted_at is not None or now > due_at)
                    else "pending"
                ),
            })

    if decision in {"conditional", "rejected"}:
        projection["remediation_status"] = "not_configured"
        if remediation_hours is not None:
            projection["remediation_hours"] = remediation_hours
            if accepted_at is None:
                projection["remediation_status"] = "unavailable"
            else:
                remediation_due_at = accepted_at + timedelta(hours=remediation_hours)
                projection["remediation_due_at"] = remediation_due_at.isoformat().replace("+00:00", "Z")
                projection["remediation_status"] = "overdue" if now > remediation_due_at else "pending"

    statuses = {projection["submission_status"], projection["remediation_status"]}
    if "overdue" in statuses:
        projection["status"] = "overdue"
    elif "unavailable" in statuses:
        projection["status"] = "unavailable"
    elif "pending" in statuses:
        projection["status"] = "pending"
    elif projection["submission_status"] == "met":
        projection["status"] = "met"
    return projection


def _safe_check(item: Any) -> dict[str, Any]:
    if not isinstance(item, dict):
        return {"key": "unknown", "status": "invalid", "passed": False, "reason": "检查项格式无效"}
    provenance = item.get("provenance") if isinstance(item.get("provenance"), dict) else {}
    safe_provenance = {
        key: str(provenance[key])
        for key in ("source", "commit_sha", "generated_at", "workflow_run")
        if provenance.get(key) is not None
    }
    signature = provenance.get("signature")
    if isinstance(signature, dict):
        safe_provenance["signature"] = {
            key: str(signature[key])
            for key in ("algorithm", "key_id", "public_key_fingerprint", "trust_directory_id", "trust_status")
            if signature.get(key) is not None
        }
    safe_check = {
        "key": str(item.get("key") or "unknown"),
        "label": str(item.get("label") or ""),
        "scope": str(item.get("scope") or ""),
        "status": str(item.get("status") or "invalid"),
        "passed": bool(item.get("passed")),
        "pilot_required": bool(item.get("pilot_required")),
        "production_required": bool(item.get("production_required")),
        "reason": str(item.get("reason") or ""),
        "provenance": safe_provenance,
    }
    if item.get("key") == "deployment_identity":
        identity, identity_failures = normalize_deployment_identity(
            item.get("observed"),
            label="readiness deployment_identity",
        )
        if identity is not None:
            safe_check["deployment_identity"] = identity
        elif identity_failures:
            safe_check["deployment_identity_status"] = "invalid"
    return safe_check


def _safe_intake(intake: Any) -> dict[str, Any] | None:
    if intake is None:
        return None
    malformed = not isinstance(intake, dict)
    intake = intake if isinstance(intake, dict) else {}
    status = intake.get("status")
    if status not in ("passed", "warning", "invalid"):
        malformed = True
    target = intake.get("target")
    if target not in ("pilot", "production", None, ""):
        malformed = True
        target = None
    version = intake.get("manifest_version")
    if version not in (INTAKE_MANIFEST_VERSION, None, ""):
        malformed = True
        version = None
    digest = intake.get("manifest_hash")
    if digest not in (None, "") and (not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None):
        malformed = True
        digest = None
    batch = intake.get("release_batch_id")
    if batch is not None and (not isinstance(batch, str) or not _BATCH_REFERENCE.fullmatch(batch)):
        malformed = True
        batch = None
    groups: dict[str, list[str]] = {}
    seen: set[str] = set()
    for field in ("accepted", "missing", "invalid"):
        raw = intake.get(field, [])
        values: list[str] = []
        if not isinstance(raw, list):
            malformed = True
        else:
            for value in raw:
                if not isinstance(value, str) or value not in OUTPUT_FILES or value in seen:
                    malformed = True
                else:
                    seen.add(value)
                    values.append(value)
        groups[field] = values
    safe_failures = []
    raw_failures = intake.get("failures", [])
    if not isinstance(raw_failures, list):
        malformed = True
    else:
        for value in raw_failures[:10]:
            if not isinstance(value, str):
                malformed = True
                continue
            safe_failures.append("摄取校验失败（路径已隐藏）" if "/" in value or chr(92) in value else value[:240])
    if malformed:
        safe_failures.insert(0, "摄取清单摘要格式异常，请核对原始清单及目标。")
    raw_scope_rejected = intake.get("scope_rejected")
    scope_rejected = [
        kind for kind in groups["invalid"]
        if not malformed and isinstance(raw_scope_rejected, list) and kind in raw_scope_rejected
    ]
    diagnostics = intake.get("diagnostic_codes")
    safe_diagnostics = [
        code for code in (BACKUP_MIGRATION_MISMATCH, INTAKE_EVIDENCE_EXPIRED, INTAKE_TIMESTAMP_UNVERIFIED, INTAKE_MANIFEST_SELECTION_MISMATCH_CODE,
                          UNRECOGNIZED_INPUT, STATIC_CHECK_INPUT, READINESS_INTAKE_BINDING_INVALID,
                          READINESS_INTAKE_ENVELOPE_MISMATCH)
        if not malformed and status == "invalid" and isinstance(diagnostics, list) and code in diagnostics
    ]
    if malformed or status == "invalid":
        # Older reports may contain item-level passes from an invalid batch.
        groups["accepted"] = []
    timestamp = intake.get("manifest_generated_at")
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00")) if isinstance(timestamp, str) else None
    except ValueError:
        parsed = None
    projected_timestamp = parsed.isoformat() if parsed is not None and parsed.tzinfo is not None else None
    return {
        "status": "invalid" if malformed else status,
        "target": target or "",
        "manifest_version": version or "",
        "manifest_hash": digest or "",
        **({"release_batch_id": batch} if batch else {}),
        **({"manifest_generated_at": projected_timestamp}
           if "manifest_generated_at" in intake else {}),
        "execution_bound": not malformed and status == "passed" and intake.get("execution_bound") is True,
        **groups,
        "scope_rejected": scope_rejected,
        "diagnostic_codes": safe_diagnostics,
        "failures": safe_failures[:10],
    }


def _readiness_snapshot(
    path_value: str | None, *, now: datetime | None = None,
    max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Return the public projection and the exact report it was built from."""
    if not path_value or not path_value.strip():
        return {"status": "unavailable", "reason": "release_readiness_not_configured", "checks": []}, None
    path = Path(path_value).expanduser()
    try:
        report = read_evidence_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {"status": "invalid", "reason": "release_readiness_unreadable", "checks": []}, None
    if not isinstance(report, dict) or report.get("report_version") != REPORT_VERSION:
        return {"status": "invalid", "reason": "release_readiness_schema_invalid", "checks": []}, None
    status = report.get("pilot_status")
    if status not in {"ready", "incomplete", "blocked"}:
        status = "invalid"
    generated_at_text = str(report.get("generated_at") or "")
    try:
        generated_at = datetime.fromisoformat(generated_at_text.replace("Z", "+00:00"))
    except ValueError:
        generated_at = None
    if generated_at is None or generated_at.tzinfo is None:
        return {"status": "invalid", "reason": "release_readiness_timestamp_invalid", "checks": []}, None
    now = now or datetime.now(timezone.utc)
    if generated_at > now + timedelta(minutes=5):
        return {"status": "invalid", "reason": "release_readiness_timestamp_future", "checks": []}, None
    max_age_hours = bounded_evidence_age(max_age_hours, report.get("evidence_max_age_hours"))
    max_age = timedelta(hours=max_age_hours)
    if now - generated_at > max_age:
        status = "stale"
    intake = _safe_intake(report.get("intake"))
    gate_report = {**report, "intake": intake} if intake is not None else report
    gates = {}
    for target in ("pilot", "production"):
        strict_intake = target == "production"
        passed, failures = evaluate_report(gate_report, target=target, now=now, require_intake_manifest=strict_intake, max_age_hours=max_age_hours)
        intake_issues = intake_gate_issues(
            gate_report, target=target, require_intake_manifest=strict_intake, now=now, max_age_hours=max_age_hours,
        )
        gates[target] = {"passed": passed, "failure_count": len(failures),
                         "intake_reason_codes": [code for code, _ in intake_issues]}
    if status == "ready" and not gates["pilot"]["passed"]:
        status = "blocked"
    checks = [_safe_check(item) for item in (report.get("checks") or [])]
    known_keys = {spec.key for spec in EVIDENCE_SPECS}
    for item in checks:
        if item["key"] in known_keys:
            issue = evidence_timestamp_issue(
                item, now=now, max_age_hours=max_age_hours,
                require_timestamp=item["status"] in {"passed", "passed_with_degradation"},
            )
            if issue:
                item["freshness_issue"] = issue
    projection = {
        "status": status,
        "release_authorized": False,
        "current_gate": gates,
        "postgres_execution": postgres_execution_projection(report, now=now, max_age=max_age),
        "workspace_observation": workspace_observation_projection(report, now=now, max_age=max_age),
        "generated_at": generated_at_text,
        "pilot_status": report.get("pilot_status"),
        "production_status": report.get("production_status"),
        "pilot_missing": list(report.get("pilot_missing") or []),
        "pilot_failures": list(report.get("pilot_failures") or []),
        "production_missing": list(report.get("production_missing") or []),
        "production_failures": list(report.get("production_failures") or []),
        "production_degradations": list(report.get("production_degradations") or []),
        "checks": checks,
    }
    if intake is not None:
        projection["intake"] = intake
    if isinstance(report.get("release_batch_id"), str) and _BATCH_REFERENCE.fullmatch(report["release_batch_id"]):
        projection["release_batch_id"] = report["release_batch_id"]
    if isinstance(report.get("tenant_id"), str) and _BATCH_REFERENCE.fullmatch(report["tenant_id"]):
        projection["tenant_id"] = report["tenant_id"]
    return projection, report if status not in ("invalid", "stale") else None


def _with_evidence_requirements(result: dict[str, Any]) -> dict[str, Any]:
    # The canonical gate catalog is available even without a usable report.
    # A missing row must remain actionable instead of disappearing from a plan.
    result["evidence_requirements"] = [
        {"key": spec.key, "label": spec.label, "scope": spec.scope, "artifact": spec.path,
         "pilot_required": spec.pilot_required, "production_required": spec.production_required}
        for spec in EVIDENCE_SPECS
    ]
    return result


def load_release_readiness(path_value: str | None, *, now: datetime | None = None) -> dict[str, Any]:
    projection, _ = _readiness_snapshot(path_value, now=now)
    return _with_evidence_requirements(projection)


def _load_json_projection(path_value: str | None, *, version: str, label: str) -> tuple[dict[str, Any] | None, str]:
    if not path_value or not path_value.strip():
        return None, "not_configured"
    try:
        payload = read_evidence_json(Path(path_value).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None, "invalid"
    if not isinstance(payload, dict) or payload.get("report_version") != version:
        return None, "invalid"
    return payload, "loaded"


_PREFLIGHT_TASKS = frozenset({
    "runtime_config", "database_config", "database_probe", "oidc_metadata_probe",
    "runtime_identity_probe", "evidence_intake", "trust_directory", "release_readiness",
    "deployment_identity", "preflight_signing", "independent_review", "docker_toolchain",
})


def _preflight_tasks(payload: dict[str, Any], status: str) -> list[str]:
    summary, checks = payload.get(status), payload.get("checks")
    if not isinstance(summary, list) or not isinstance(checks, list):
        return []
    result = []
    for key in summary:
        if not isinstance(key, str) or key not in _PREFLIGHT_TASKS or key in result:
            continue
        rows = [row for row in checks if isinstance(row, dict) and row.get("key") == key]
        if len(rows) == 1 and rows[0].get("required") is True and rows[0].get("status") == status:
            result.append(key)
    return result


def _preflight_projection(
    path_value: str | None,
    *,
    target: str | None = None,
    expected_release_batch_id: str | None = None,
    expected_tenant_id: str | None = None,
    trusted_directory: dict[str, Any] | None = None,
    trust_directory_error: str | None = None,
    now: datetime | None = None,
    readiness_snapshot: dict[str, Any] | None = None,
    max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS,
) -> dict[str, Any]:
    payload, load_status = _load_json_projection(path_value, version="customer-pilot-preflight-v1", label="preflight")
    if load_status == "not_configured":
        return {"status": "not_configured", "failed": [], "not_run": []}
    if payload is None:
        return {"status": "invalid", "failed": [], "not_run": []}
    status = payload.get("status") if payload.get("status") in ("ready", "incomplete", "blocked") else "invalid"
    valid, verification_failures = verify_preflight_report(
        payload,
        target=target,
        expected_release_batch_id=expected_release_batch_id,
        expected_tenant_id=expected_tenant_id,
        trusted_directory=trusted_directory,
        require_trusted_signature=trusted_directory is not None or bool(trust_directory_error),
        now=now, max_age_hours=max_age_hours,
    )
    if trust_directory_error:
        valid = False
        verification_failures = [trust_directory_error, *verification_failures]
    if non_customer_evidence_reason(payload):
        valid = False
        verification_failures = [
            "preflight 明确标记为非客户 evidence，不能作为发布准备依据",
            *verification_failures,
        ]
    final_check_failures = final_preflight_check_failures(payload) if valid else []
    if valid and status == "ready" and not final_check_failures:
        if preflight_readiness_binding_failures(payload, readiness_snapshot):
            final_check_failures.append("当前就绪报告与最终预检核对的报告不一致或不可用；请用当前报告重新执行最终预检。")
        if target == "production" and trusted_directory is not None and preflight_trust_binding_failures(
            payload, directory_hash=trusted_directory["directory_hash"],
        ):
            final_check_failures.append("最终预检未绑定本次独立确认的受信目录；请使用当前目录重新执行最终预检。")
    if not valid:
        status = "invalid"
    elif final_check_failures:
        status = "blocked"
    show_tasks = (valid and status in ("blocked", "incomplete") and target is not None
                  and expected_release_batch_id is not None and payload.get("release_batch_id") == expected_release_batch_id)
    projection: dict[str, Any] = {
        "status": status,
        "target": str(payload.get("target") or ""),
        "generated_at": str(payload.get("generated_at") or ""),
        "failed": _preflight_tasks(payload, "failed") if show_tasks else [],
        "not_run": _preflight_tasks(payload, "not_run") if show_tasks else [],
        "verification_failures": [str(value)[:240] for value in verification_failures[:10]],
    }
    if final_check_failures:
        projection["final_check_failures"] = final_check_failures
    if (valid and payload.get("status") == "blocked" and target is not None and expected_release_batch_id is not None):
        checks = payload.get("checks")
        matches = [row for row in checks if isinstance(row, dict) and row.get("key") == "evidence_intake"] if isinstance(checks, list) else []
        if len(matches) == 1:
            row = matches[0]
            observed = row.get("observed")
            if row.get("required") is True and row.get("status") == "failed" and isinstance(observed, dict):
                reason = observed.get("reason_code")
                manifest_status = observed.get("manifest_status")
                if (reason == INTAKE_MANIFEST_SELECTION_MISMATCH_CODE
                        or (reason in (UNRECOGNIZED_INPUT, STATIC_CHECK_INPUT) and manifest_status == "invalid")
                        or (reason in (INTAKE_EVIDENCE_EXPIRED, INTAKE_TIMESTAMP_UNVERIFIED)
                            and manifest_status in ("accepted", "accepted_with_warnings", "invalid", "incomplete"))):
                    projection["intake_reason_code"] = reason
    if "execution_scope" in payload:
        projection["execution_scope"] = str(payload.get("execution_scope") or "")[:128]
    if "customer_evidence" in payload:
        projection["customer_evidence"] = payload.get("customer_evidence") is True
    batch_id = payload.get("release_batch_id")
    if isinstance(batch_id, str) and _BATCH_REFERENCE.fullmatch(batch_id):
        projection["release_batch_id"] = batch_id
    tenant_id = payload.get("tenant_id")
    if isinstance(tenant_id, str) and _BATCH_REFERENCE.fullmatch(tenant_id):
        projection["tenant_id"] = tenant_id
    signature = payload.get("signature")
    if isinstance(signature, dict):
        projection["signature"] = {
            key: str(signature[key])
            for key in ("algorithm", "key_id", "public_key_fingerprint")
            if signature.get(key) is not None
        }
        projection["signature"]["status"] = "present" if valid else "invalid"
        if trusted_directory is not None:
            projection["signature"].update({
                "trust_status": "verified" if valid and not trust_directory_error else "blocked",
                "trust_directory_id": str(trusted_directory.get("directory_id") or ""),
                "trust_directory_hash": str(trusted_directory.get("directory_hash") or ""),
            })
    else:
        projection["signature"] = {"status": "absent"}
    identity_item = next(
        (
            value
            for value in (payload.get("checks") or [])
            if isinstance(value, dict) and value.get("key") == "deployment_identity"
        ),
        None,
    )
    if isinstance(identity_item, dict):
        identity, identity_failures = normalize_deployment_identity(
            identity_item.get("observed"),
            label="preflight deployment_identity",
        )
        projection["deployment_identity"] = identity if identity is not None else None
        if identity_failures:
            projection["deployment_identity_failures"] = [str(value)[:240] for value in identity_failures[:4]]
    if trusted_directory is not None:
        projection["trust_directory"] = {
            "status": "verified" if valid and not trust_directory_error else "blocked",
            "directory_id": str(trusted_directory.get("directory_id") or ""),
            "directory_hash": str(trusted_directory.get("directory_hash") or ""),
        }
    elif trust_directory_error:
        projection["trust_directory"] = {"status": "invalid"}
    return projection


def _custody_projection(
    path_value: str | None, *, target: str, expected_batch_id: str | None,
    expected_deployment_identity: dict[str, str] | None = None,
    now: datetime | None = None, max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS,
) -> dict[str, Any]:
    if not path_value or not path_value.strip():
        return {"status": "not_configured", "artifact_count": 0, "artifact_kinds": []}
    try:
        manifest = read_evidence_json(Path(path_value).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {"status": "invalid", "artifact_count": 0, "artifact_kinds": []}
    valid, failures = verify_custody_manifest(
        manifest,
        target=target,
        expected_batch_id=expected_batch_id,
        expected_deployment_identity=expected_deployment_identity,
        now=now, max_age_hours=max_age_hours,
    )
    entries = manifest.get("artifacts") if isinstance(manifest, dict) else []
    entries = entries if isinstance(entries, list) else []
    kinds = [str(item.get("kind")) for item in entries if isinstance(item, dict) and item.get("kind")]
    status = "accepted" if valid else "blocked"
    projection: dict[str, Any] = {
        "status": status,
        "artifact_count": len(entries),
        "artifact_kinds": kinds[:20],
        "failures": [str(value)[:240] for value in failures[:10]],
    }
    for key in ("custody_id", "received_by", "generated_at", "release_batch_id"):
        value = manifest.get(key) if isinstance(manifest, dict) else None
        if isinstance(value, str) and (key != "release_batch_id" or _BATCH_REFERENCE.fullmatch(value)):
            projection[key] = value
    return projection


def _execution_chain_projection(
    path_value: str | None,
    *,
    target: str,
    expected_batch_id: str | None,
    expected_tenant_id: str | None,
    trusted_directory: dict[str, Any] | None = None,
    trust_directory_error: str | None = None,
    expected_deployment_identity: dict[str, str] | None = None,
    now: datetime | None = None,
    max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS,
) -> dict[str, Any]:
    """Project execution-chain status and scope without exposing customer payloads."""
    if not path_value or not path_value.strip():
        return {"status": "not_configured", "required_checks": [], "attempt_count": 0, "executions": []}
    try:
        chain = read_evidence_json(Path(path_value).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {"status": "invalid", "required_checks": [], "attempt_count": 0, "executions": []}
    if not isinstance(chain, dict):
        return {"status": "invalid", "required_checks": [], "attempt_count": 0, "executions": []}
    valid, failures = verify_execution_chain(
        chain,
        target=target,
        expected_release_batch_id=expected_batch_id,
        expected_tenant_id=expected_tenant_id,
        trusted_directory=trusted_directory,
        require_trusted_signature=trusted_directory is not None or bool(trust_directory_error),
        require_declared_scope=target == "production",
        now=now, max_age_hours=max_age_hours,
        expected_deployment_identity=expected_deployment_identity if target == "production" else None,
    )
    if trust_directory_error:
        valid = False
        failures = [trust_directory_error, *failures]
    raw_scope = chain.get("required_checks")
    required_checks = [str(value) for value in raw_scope[:20] if isinstance(value, str)] if isinstance(raw_scope, list) else []
    safe_executions: list[dict[str, Any]] = []
    raw_executions = chain.get("executions") if isinstance(chain.get("executions"), list) else []
    for item in raw_executions[:20]:
        if not isinstance(item, dict):
            continue
        scope = item.get("required_checks")
        safe_executions.append({
            "execution_id": str(item.get("execution_id") or ""),
            "attempt": item.get("attempt") if isinstance(item.get("attempt"), int) else None,
            "status": str(item.get("status") or ""),
            "lifecycle_status": str(item.get("lifecycle_status") or ""),
            "generated_at": str(item.get("generated_at") or ""),
            "required_checks": [str(value) for value in scope[:20] if isinstance(value, str)] if isinstance(scope, list) else [],
            "signature_present": bool(item.get("signature_present")),
        })
    projection: dict[str, Any] = {
        "status": "passed" if valid and chain.get("status") == "passed" else "blocked",
        "target": str(chain.get("target") or ""),
        "required_checks": required_checks,
        "attempt_count": chain.get("attempt_count") if isinstance(chain.get("attempt_count"), int) else len(safe_executions),
        "latest_execution_id": str(chain.get("latest_execution_id") or ""),
        "latest_receipt_hash": str(chain.get("latest_receipt_hash") or ""),
        "signature_policy": str(chain.get("signature_policy") or "hash_only"),
        "signatures_verified": bool(chain.get("signatures_verified")),
        "executions": safe_executions,
        "failures": [str(value)[:240] for value in failures[:10]],
    }
    chain_identity, chain_identity_failures = normalize_deployment_identity(
        chain.get("deployment_identity"),
        label="customer execution chain deployment_identity",
    ) if chain.get("deployment_identity") is not None else (None, [])
    projection["deployment_identity"] = chain_identity
    if chain_identity_failures:
        projection["deployment_identity_failures"] = [str(value)[:240] for value in chain_identity_failures[:4]]
    chain_hash = chain.get("chain_hash")
    if isinstance(chain_hash, str) and re.fullmatch(r"[0-9a-f]{64}", chain_hash):
        projection["chain_hash"] = chain_hash
    return projection


def _archive_snapshot(
    path_value: str | None, *, target: str, expected_tenant_id: str | None = None,
    expected_deployment_identity: dict[str, str] | None = None,
    current_readiness_hash: str | None = None, current_batch: str | None = None,
    require_current_binding: bool = False, now: datetime | None = None,
    max_age_hours: int | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Return safe archive metadata and, when valid, the same archive used to build it."""
    if not path_value or not path_value.strip():
        return {"status": "not_configured", "artifact_count": 0}, None
    try:
        archive = read_evidence_json(Path(path_value).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {"status": "invalid", "artifact_count": 0}, None
    if not isinstance(archive, dict) or archive.get("archive_version") != _ARCHIVE_VERSION:
        return {"status": "invalid", "artifact_count": 0}, None
    declared_hash = archive.get("archive_hash")
    actual_hash = hashlib.sha256(
        canonical_json({key: value for key, value in archive.items() if key != "archive_hash"}).encode("utf-8")
    ).hexdigest()
    release_id = archive.get("release_id")
    status = archive.get("status") if archive.get("status") == "ready" else "invalid"
    tenant_id = archive.get("tenant_id")
    tenant_valid = tenant_id is None or (isinstance(tenant_id, str) and _BATCH_REFERENCE.fullmatch(tenant_id))
    if expected_tenant_id is not None and tenant_id != expected_tenant_id:
        tenant_valid = False
    retention_until = archive.get("retention_until")
    retention_status = "not_declared"
    if retention_until is not None:
        try:
            retention_time = datetime.fromisoformat(str(retention_until).replace("Z", "+00:00"))
            retention_status = "active" if retention_time.tzinfo and retention_time > (now or datetime.now(timezone.utc)) else "expired"
        except ValueError:
            retention_status = "invalid"
    if declared_hash != actual_hash or archive.get("target") != target or not isinstance(release_id, str) or not _RELEASE_REFERENCE.fullmatch(release_id) or not tenant_valid or retention_status in {"expired", "invalid"}:
        status = "blocked"
    identity_sources = [("release archive", archive.get("deployment_identity"))]
    if expected_deployment_identity is not None:
        identity_sources.insert(0, ("readiness", expected_deployment_identity))
    _, identity_failures = bind_deployment_identities(identity_sources, required=target == "production")
    if identity_failures:
        status = "blocked"
    if require_current_binding and (
        current_readiness_hash is None or archive.get("readiness_report_hash") != current_readiness_hash
        or current_batch is None or archive.get("release_batch_id") != current_batch
    ):
        status = "blocked"
        identity_failures.append("归档未绑定当前批次及就绪报告。")
    if max_age_hours is not None:
        current = now or datetime.now(timezone.utc)
        generated_at = _parse_utc_time(archive.get("generated_at"))
        if generated_at is None or generated_at > current + timedelta(minutes=5):
            status = "blocked"
            identity_failures.append("交付归档生成时间无效。")
        elif current - generated_at > timedelta(hours=max_age_hours):
            status = "blocked"
            identity_failures.append("交付归档已超过证据有效期。")
    artifacts = archive.get("artifacts") if isinstance(archive.get("artifacts"), list) else []
    projection: dict[str, Any] = {
        "status": status,
        "release_id": release_id if isinstance(release_id, str) and _RELEASE_REFERENCE.fullmatch(release_id) else "",
        "target": str(archive.get("target") or ""),
        "generated_at": str(archive.get("generated_at") or ""),
        "artifact_count": len(artifacts),
        "artifact_kinds": [
            str(item.get("kind"))
            for item in artifacts[:20]
            if isinstance(item, dict) and item.get("kind")
        ],
        "retention_status": retention_status,
        "failures": identity_failures,
    }
    if isinstance(tenant_id, str) and _BATCH_REFERENCE.fullmatch(tenant_id):
        projection["tenant_id"] = tenant_id
    if isinstance(retention_until, str):
        projection["retention_until"] = retention_until
    if isinstance(archive.get("retention_policy_ref"), str) and _EVENT_REFERENCE.fullmatch(archive["retention_policy_ref"]):
        projection["retention_policy_ref"] = archive["retention_policy_ref"]
    if isinstance(declared_hash, str) and re.fullmatch(r"[0-9a-f]{64}", declared_hash):
        projection["archive_hash"] = declared_hash
    return projection, archive if status == "ready" else None


def _archive_history_projection(path_value: str | None, *, target: str, expected_tenant_id: str | None = None) -> dict[str, Any]:
    """Project a directory of hash-only archive indexes without exposing paths."""
    if not path_value or not path_value.strip():
        return {"status": "not_configured", "entries": [], "invalid_count": 0}
    directory = Path(path_value).expanduser()
    try:
        candidates = sorted(
            (item for item in directory.iterdir() if item.is_file() and not item.is_symlink() and item.suffix.lower() == ".json"),
            key=lambda item: item.name,
            reverse=True,
        )[:50]
    except OSError:
        return {"status": "invalid", "entries": [], "invalid_count": 0}
    entries: list[dict[str, Any]] = []
    invalid_count = 0
    for item in candidates:
        projection, _ = _archive_snapshot(str(item), target=target, expected_tenant_id=expected_tenant_id)
        if projection.get("status") != "ready":
            invalid_count += 1
            continue
        entries.append({
            key: projection[key]
            for key in ("status", "release_id", "target", "generated_at", "archive_hash", "artifact_count", "artifact_kinds", "tenant_id", "retention_until", "retention_status", "retention_policy_ref")
            if key in projection
        })
    entries.sort(key=lambda item: str(item.get("generated_at") or ""), reverse=True)
    comparison: dict[str, Any] = {"status": "unavailable"}
    if len(entries) >= 2:
        current, previous = entries[0], entries[1]
        comparison = {
            "status": "available",
            "current_release_id": current.get("release_id"),
            "previous_release_id": previous.get("release_id"),
            "artifact_count_delta": int(current.get("artifact_count", 0)) - int(previous.get("artifact_count", 0)),
            "artifact_kinds_added": sorted(set(current.get("artifact_kinds", [])) - set(previous.get("artifact_kinds", [])))[:20],
            "artifact_kinds_removed": sorted(set(previous.get("artifact_kinds", [])) - set(current.get("artifact_kinds", [])))[:20],
        }
    return {
        "status": "loaded" if entries else "empty",
        "entries": entries[:12],
        "invalid_count": invalid_count,
        "comparison": comparison,
    }


def _event_log_projection(
    path_value: str | None,
    *,
    target: str,
    expected_release_id: str | None,
    expected_batch_id: str | None,
    expected_tenant_id: str | None = None,
    trusted_directory: dict[str, Any] | None = None,
    trust_directory_error: str | None = None,
    now: datetime | None = None,
    max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS,
) -> dict[str, Any]:
    """Project a verified release event log without returning free-form payloads."""
    if not path_value or not path_value.strip():
        return {"status": "not_configured", "event_count": 0, "timeline": [], "failures": []}
    try:
        payload = read_evidence_json(Path(path_value).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {"status": "invalid", "event_count": 0, "timeline": [], "failures": []}
    valid, failures = verify_release_event_log(
        payload,
        target=target,
        expected_release_id=expected_release_id,
        expected_batch_id=expected_batch_id,
        expected_tenant_id=expected_tenant_id,
        trusted_directory=trusted_directory,
        require_lifecycle=target == "production",
        now=now, max_age_hours=max_age_hours,
    )
    if trust_directory_error:
        valid = False
        failures = [trust_directory_error, *failures]
    events = payload.get("events") if isinstance(payload, dict) and isinstance(payload.get("events"), list) else []
    safe_events: list[dict[str, Any]] = []
    for event in events[-12:]:
        if not isinstance(event, dict) or not isinstance(event.get("event_type"), str):
            continue
        projected: dict[str, Any] = {
            "event_type": event["event_type"],
            "occurred_at": str(event.get("occurred_at") or ""),
        }
        for key in ("actor_ref", "actor_role", "change_ticket_ref", "reason_code"):
            value = event.get(key)
            if isinstance(value, str) and _EVENT_REFERENCE.fullmatch(value):
                projected[key] = value
        event_hash = event.get("event_hash")
        if isinstance(event_hash, str) and re.fullmatch(r"[0-9a-f]{64}", event_hash):
            projected["event_hash"] = event_hash
        safe_events.append(projected)
    state_by_event = {
        "published": "active",
        "revoked": "revoked",
        "rollback_review_requested": "review",
        "rollback_approved": "review",
        "rollback_executed": "rollback_executed",
        "rollback_failed": "rollback_failed",
        "restored": "restored",
    }
    lifecycle_state = next((
        state_by_event[event["event_type"]]
        for event in reversed(events)
        if isinstance(event, dict) and isinstance(event.get("event_type"), str)
        and event["event_type"] in state_by_event
    ), "unknown")
    log_hash = payload.get("log_hash") if isinstance(payload, dict) else None
    projection: dict[str, Any] = {
        "status": "accepted" if valid else "blocked",
        "event_count": len(events),
        "timeline": safe_events,
        "rollback_state": lifecycle_state,
        "failures": [str(value)[:240] for value in failures[:10]],
    }
    if isinstance(payload, dict):
        for key in ("release_id", "target", "generated_at", "tenant_id"):
            value = payload.get(key)
            if isinstance(value, str) and (key != "release_id" or _RELEASE_REFERENCE.fullmatch(value)):
                projection[key] = value
        batch_id = payload.get("release_batch_id")
        if isinstance(batch_id, str) and _BATCH_REFERENCE.fullmatch(batch_id):
            projection["release_batch_id"] = batch_id
    if isinstance(log_hash, str) and re.fullmatch(r"[0-9a-f]{64}", log_hash):
        projection["log_hash"] = log_hash
    signature = payload.get("signature") if isinstance(payload, dict) else None
    if isinstance(signature, dict):
        safe_signature = {
            key: str(signature[key])
            for key in ("algorithm", "key_id", "public_key_fingerprint")
            if signature.get(key) is not None
        }
        if trusted_directory is not None:
            safe_signature["trust_status"] = "verified" if valid and not trust_directory_error else "blocked"
            safe_signature["trust_directory_id"] = str(trusted_directory.get("directory_id") or "")
            safe_signature["trust_directory_hash"] = str(trusted_directory.get("directory_hash") or "")
        projection["signature"] = safe_signature
    elif trusted_directory is not None:
        projection["signature"] = {"trust_status": "missing"}
    if trusted_directory is not None:
        projection["trust_directory"] = {
            "status": "verified" if valid and not trust_directory_error else "blocked",
            "directory_id": str(trusted_directory.get("directory_id") or ""),
            "directory_hash": str(trusted_directory.get("directory_hash") or ""),
        }
    elif trust_directory_error:
        projection["trust_directory"] = {"status": "invalid"}
    return projection


def _acceptance_projection(
    path_value: str | None,
    *,
    target: str,
    expected_release_id: str | None,
    expected_batch_id: str | None,
    expected_tenant_id: str | None,
    expected_sla_policy_hash: str | None = None,
    expected_deployment_identity: dict[str, str] | None = None,
    readiness_hash: str | None = None,
    archive_digest: str | None = None,
    now: datetime | None = None,
    max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS,
) -> dict[str, Any]:
    """Project only safe customer acceptance metadata."""
    if not path_value or not path_value.strip():
        return {"status": "not_configured", "event_count": 0, "event_types": []}
    try:
        payload = read_evidence_json(Path(path_value).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {"status": "invalid", "event_count": 0, "event_types": []}
    if not isinstance(payload, dict):
        return {"status": "invalid", "event_count": 0, "event_types": []}
    declared_hashes = payload.get("artifact_hashes")
    artifact_bindings = {
        kind: digest
        for kind, digest in (("readiness", readiness_hash), ("release-archive", archive_digest))
        if digest is not None and isinstance(declared_hashes, dict) and kind in declared_hashes
    }
    valid, failures = verify_acceptance(
        payload,
        target=target,
        release_id=expected_release_id,
        release_batch_id=expected_batch_id,
        tenant_id=expected_tenant_id,
        expected_customer_acceptance_sla_policy_hash=expected_sla_policy_hash,
        expected_deployment_identity=expected_deployment_identity,
        require_accepted=target == "production",
        expected_artifact_hashes=artifact_bindings,
        now=now, max_age_hours=max_age_hours,
    )
    events = payload.get("events") if isinstance(payload, dict) and isinstance(payload.get("events"), list) else []
    event_types = [
        str(event.get("event_type"))
        for event in events[-20:]
        if isinstance(event, dict) and isinstance(event.get("event_type"), str)
    ]
    projection: dict[str, Any] = {
        "status": "accepted" if valid and payload.get("decision") == "accepted" else "blocked" if not valid else "conditional",
        "decision": str(payload.get("decision") or ""),
        "operator_id": str(payload.get("operator_id") or ""),
        "approver_id": str(payload.get("approver_id") or ""),
        "accepted_at": str(payload.get("accepted_at") or ""),
        "event_count": len(events),
        "event_types": event_types,
        "failures": [str(value)[:240] for value in failures[:10]],
        "acknowledged_failure_codes": [
            str(value) for value in (payload.get("acknowledged_failure_codes") or [])[:20]
            if isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_.-]{0,127}", value)
        ],
    }
    for key in ("release_id", "release_batch_id", "tenant_id"):
        value = payload.get(key) if isinstance(payload, dict) else None
        if isinstance(value, str) and _BATCH_REFERENCE.fullmatch(value):
            projection[key] = value
    acceptance_hash = payload.get("acceptance_hash") if isinstance(payload, dict) else None
    if isinstance(acceptance_hash, str) and re.fullmatch(r"[0-9a-f]{64}", acceptance_hash):
        projection["acceptance_hash"] = acceptance_hash
    scope_hash = payload.get("customer_execution_scope_hash") if isinstance(payload, dict) else None
    if isinstance(scope_hash, str) and re.fullmatch(r"[0-9a-f]{64}", scope_hash):
        projection["customer_execution_scope_hash"] = scope_hash
    sla_policy_hash = payload.get("customer_acceptance_sla_policy_hash") if isinstance(payload, dict) else None
    if isinstance(sla_policy_hash, str) and re.fullmatch(r"[0-9a-f]{64}", sla_policy_hash):
        projection["customer_acceptance_sla_policy_hash"] = sla_policy_hash
    return projection


def _rollback_projection(
    *,
    chain_status: str,
    failure_codes: list[str],
    archive: dict[str, Any],
) -> dict[str, Any]:
    """Produce a non-mutating operator recommendation; never executes rollback."""
    if chain_status == "ready" and not failure_codes:
        decision = "clear"
        action = "continue_release"
        reason = "发布链路一致，当前没有需要撤销或回滚的阻断信号。"
    elif "production_release_revoked" in failure_codes:
        decision = "blocked"
        action = "stop_release_before_activation"
        reason = "已核验的事件日志确认本次生产发布已撤销；停止继续发布并交由发布负责人处理。"
    elif any(code in {"release_batch_mismatch", "custody_blocked"} for code in failure_codes):
        decision = "blocked"
        action = "stop_release_before_activation"
        reason = "发布批次或 custody 完整性不一致，必须停止当前发布并重新生成同一批次证据。"
    elif any(code in {"final_signoff_required_missing", "final_signoff_required_blocked", "final_signoff_policy_invalid"}
             for code in failure_codes):
        decision = "blocked"
        action = "stop_release_before_activation"
        reason = "后置签收要求尚未满足；先补齐并核验本批材料，再决定是否继续发布。"
    else:
        decision = "review_required"
        action = "prepare_manual_rollback_review"
        reason = "发布链路存在失败或过期证据；只能由受保护流程和独立复核人决定是否回滚。"
    return {
        "decision": decision,
        "recommended_action": action,
        "can_auto_execute": False,
        "reason": reason,
        "reason_codes": failure_codes[:20],
        "archive_status": archive.get("status"),
        "rollback_reference_available": archive.get("status") == "ready" and bool(archive.get("release_id")),
        "release_id": archive.get("release_id"),
        "evidence_refs": [
            {"kind": "release-chain", "status": chain_status},
            {"kind": "release-archive", "status": archive.get("status")},
        ],
    }


def _final_acceptance_projection(
    paths: dict[str, str | None], *, readiness: dict[str, Any] | None,
    archive: dict[str, Any] | None, target: str, tenant_id: str | None, now: datetime,
    policy: str | None = None,
    max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS,
) -> dict[str, Any]:
    """Report detached signoff separately from technical release readiness."""
    policy = (policy or "").strip() or "optional"
    if policy not in ("optional", "required", "signed", "dual_source"):
        return {"status": "blocked", "reason_code": "invalid_signoff_policy"}
    if policy == "optional" and not any(paths.values()):
        return {"status": "not_configured"}
    policy_fields = {"policy": policy} if policy != "optional" else {}
    signing_keys = ("signature", "trust_directory", "trust_hash")
    signed = policy in {"signed", "dual_source"} or any(paths.get(key) for key in signing_keys)
    missing = [key for key, value in (("readiness", readiness), ("archive", archive), ("tenant", tenant_id)) if not value]
    missing.extend(key for key in ("record", "bundle", "reconciliation") if not paths.get(key))
    if signed:
        missing.extend(key for key in signing_keys if not paths.get(key))
    if policy == "dual_source":
        missing.extend(key for key in ("delivery_summary", "delivery_summary_hash") if not paths.get(key))
    if missing:
        return {"status": "incomplete", "reason_code": "missing_signoff_inputs", "missing": missing, **policy_fields}

    def load(key: str) -> dict[str, Any]:
        path = paths.get(key)
        if not path:
            raise ValueError("missing input")
        payload = read_evidence_json(Path(path).expanduser().read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("invalid input")
        return payload

    try:
        directory = load_trust_directory(paths["trust_directory"], paths["trust_hash"]) if signed else None
        bundle, reconciliation = load("bundle"), load("reconciliation")
        applied_hours = final_acceptance_evidence_age(
            max_age_hours, readiness=readiness, bundle=bundle, reconciliation=reconciliation,
        )
        diagnostics: set[str] = set()
        record = load("record")
        signature = load("signature") if signed else None
        valid, _ = verify_final_acceptance(
            readiness=readiness, archive=archive, bundle=bundle,
            reconciliation=reconciliation, acceptance=record,
            target=target, tenant_id=tenant_id, now=now,
            signature_envelope=signature,
            trusted_directory=directory, require_trusted_signature=signed, max_age_hours=applied_hours,
            diagnostic_codes=diagnostics,
        )
    except (OSError, ValueError, TypeError, RecursionError):
        return {"status": "blocked", "reason_code": "unreadable_signoff_inputs", **policy_fields}
    details = {**policy_fields, "evidence_max_age_hours": applied_hours}
    if not valid:
        reason = next((code for code in ("signoff_customer_evidence_mismatch", "signoff_intake_execution_unverified", "signoff_intake_not_reconciled")
                       if code in diagnostics), "signoff_verification_failed")
        return {"status": "blocked", "reason_code": reason, **details}
    if policy == "dual_source":
        def blocked(reason: str) -> dict[str, Any]:
            return {"status": "blocked", "reason_code": reason, **details}

        try:
            with Path(paths["delivery_summary"]).expanduser().open("rb") as summary_file:
                raw = summary_file.read(65537)
            if len(raw) > 65536:
                return blocked("signoff_delivery_summary_unverified")
            if hashlib.sha256(raw).hexdigest() != paths["delivery_summary_hash"]:
                return blocked("signoff_delivery_summary_digest_mismatch")
            summary = read_evidence_json(raw)
        except (OSError, ValueError, TypeError, RecursionError):
            return blocked("signoff_delivery_summary_unverified")
        if (not isinstance(summary, dict)
                or summary.get("verification_version") != "customer-final-delivery-verification-v1"
                or summary.get("status") != "passed" or summary.get("final_acceptance_check") != "signed_verified"
                or any(summary.get(flag) is not False for flag in ("release_authorized", "deployment_performed", "identity_verified"))):
            return blocked("signoff_delivery_summary_unverified")
        if any(summary.get(key) != expected for key, expected in (
            ("target", target), ("tenant_id", tenant_id), ("release_id", reconciliation.get("release_id")),
            ("release_batch_id", reconciliation.get("release_batch_id")),
            ("execution_id", reconciliation.get("execution_id")), ("commit_sha", signature["provenance"]["commit_sha"]),
        )):
            return blocked("signoff_delivery_summary_scope_mismatch")
        signoff_hashes = {key: hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()
                          for key, value in (("record", record), ("signature", signature))}
        if any(summary.get(field) != expected for field, expected in (
            ("verified_artifact_hashes", record.get("artifact_hashes")), ("verified_signoff_hashes", signoff_hashes),
            ("signoff_trust_hash", directory.get("directory_hash")),
        )):
            return blocked("signoff_delivery_summary_artifact_mismatch")
        verified_at = _parse_utc_time(summary.get("verified_at"))
        if verified_at is None or verified_at > now:
            return blocked("signoff_delivery_summary_time_invalid")
        if verified_at < now - timedelta(hours=applied_hours):
            return blocked("signoff_delivery_summary_expired")
        if "intake_manifest_hash" in summary:
            summary_intake_hash = summary["intake_manifest_hash"]
            bundle_artifacts = bundle.get("artifacts")
            if (not isinstance(summary_intake_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", summary_intake_hash)
                    or not isinstance(bundle_artifacts, dict)
                    or summary_intake_hash != bundle_artifacts.get("intake_manifest_hash")):
                return {"status": "blocked", "reason_code": "signoff_summary_intake_mismatch", **details}
        elapsed = summary.get("restore_verification_elapsed_ms")
        if valid_restore_verification_elapsed_ms(elapsed):
            details["restore_verification_elapsed_ms"] = elapsed
        return {"status": "verified", "verification": "pinned_dual_source_summary", **details}
    return {"status": "verified", "verification": "trusted_signature" if signed else "artifact_binding", **details}


def load_release_operations(
    readiness_path: str | None,
    *,
    preflight_path: str | None = None,
    custody_path: str | None = None,
    customer_execution_chain_path: str | None = None,
    archive_path: str | None = None,
    archive_history_path: str | None = None,
    event_log_path: str | None = None,
    acceptance_path: str | None = None,
    final_acceptance_paths: dict[str, str | None] | None = None,
    final_acceptance_policy: str | None = None,
    evidence_max_age: str | None = None,
    acceptance_sla_policy_path: str | None = None,
    expected_tenant_id: str | None = None,
    trust_directory_path: str | None = None,
    expected_trust_directory_hash: str | None = None,
    acceptance_submission_sla_hours: int | str | None = None,
    acceptance_remediation_sla_hours: int | str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return a sanitized release chain projection for audit/operations users."""
    current = now or datetime.now(timezone.utc)
    configured_hours = _configured_evidence_max_age(evidence_max_age)
    max_age_hours = configured_hours or DEFAULT_DELIVERY_MAX_AGE_HOURS
    readiness, readiness_snapshot = _readiness_snapshot(readiness_path, now=current, max_age_hours=max_age_hours)
    if readiness_snapshot is not None:
        max_age_hours = bounded_evidence_age(max_age_hours, readiness_snapshot.get("evidence_max_age_hours"))
    if configured_hours is None:
        if readiness.get("status") == "ready":
            readiness["status"] = "blocked"
        for gate in readiness.get("current_gate", {}).values():
            gate["passed"] = False
            gate["failure_count"] += 1
    readiness = _with_evidence_requirements(readiness)
    target = "production" if readiness.get("production_status") in {"ready", "blocked"} and readiness.get("pilot_status") == "ready" else "pilot"
    trusted_directory = None
    trust_directory_error = None
    if target == "production" and not (expected_trust_directory_hash or "").strip():
        trust_directory_error = "生产发布链路缺少独立确认的受信目录 SHA-256。"
    elif trust_directory_path and trust_directory_path.strip():
        try:
            trusted_directory = load_trust_directory(trust_directory_path, expected_trust_directory_hash)
        except (OSError, ValueError, TypeError):
            trust_directory_error = "受信签名目录校验失败"
    elif expected_trust_directory_hash:
        trust_directory_error = "提供了受信目录哈希但未提供受信签名目录"
    preflight = _preflight_projection(
        preflight_path,
        target=target,
        expected_release_batch_id=readiness.get("release_batch_id"),
        expected_tenant_id=expected_tenant_id,
        trusted_directory=trusted_directory,
        trust_directory_error=trust_directory_error,
        now=current, max_age_hours=max_age_hours,
        readiness_snapshot=readiness_snapshot,
    )
    readiness_batch = readiness.get("release_batch_id")
    preflight_batch = preflight.get("release_batch_id")
    batch_id = readiness_batch or preflight_batch
    if readiness_batch and preflight_batch and readiness_batch == preflight_batch:
        batch_status = "aligned"
    elif readiness_batch or preflight_batch:
        batch_status = "mismatch"
    else:
        batch_status = "not_declared"
    readiness_identity = None
    for check in readiness.get("checks") if isinstance(readiness.get("checks"), list) else []:
        if isinstance(check, dict) and check.get("key") == "deployment_identity" and isinstance(check.get("deployment_identity"), dict):
            readiness_identity = check["deployment_identity"]
            break
    custody = _custody_projection(
        custody_path, target=target, expected_batch_id=batch_id if batch_status == "aligned" else None,
        expected_deployment_identity=readiness_identity, now=current, max_age_hours=max_age_hours,
    )
    execution_chain = _execution_chain_projection(
        customer_execution_chain_path,
        target=target,
        expected_batch_id=batch_id if batch_status == "aligned" else readiness_batch or preflight_batch,
        expected_tenant_id=expected_tenant_id,
        trusted_directory=trusted_directory,
        trust_directory_error=trust_directory_error,
        expected_deployment_identity=readiness_identity,
        now=current, max_age_hours=max_age_hours,
    )
    failure_codes: list[str] = []
    if configured_hours is None:
        failure_codes.append("invalid_evidence_max_age")
    if trust_directory_error:
        failure_codes.append("trust_directory_invalid")
    if readiness.get("status") in {"blocked", "invalid", "stale"}:
        failure_codes.append(f"readiness_{readiness['status']}")
    # The top-level readiness status is a pilot projection. Production must
    # also pass its own current gate regardless of the mounted preflight status.
    if target == "production" and readiness.get("current_gate", {}).get("production", {}).get("passed") is not True:
        failure_codes.append("production_readiness_gate_blocked")
    if preflight["status"] in {"blocked", "invalid"}:
        failure_codes.append(f"preflight_{preflight['status']}")
    if expected_tenant_id is not None and readiness.get("tenant_id") != expected_tenant_id:
        failure_codes.append("readiness_tenant_mismatch")
    if expected_tenant_id is not None and preflight.get("tenant_id") != expected_tenant_id:
        failure_codes.append("preflight_tenant_mismatch")
    if batch_status == "mismatch":
        failure_codes.append("release_batch_mismatch")
    if custody["status"] == "blocked":
        failure_codes.append("custody_blocked")
    if execution_chain["status"] == "blocked":
        failure_codes.append("customer_execution_chain_blocked")
    elif execution_chain["status"] == "invalid":
        failure_codes.append("customer_execution_chain_invalid")
    elif target == "production" and execution_chain["status"] == "not_configured":
        # A production release cannot be represented as ready from static
        # readiness alone; the customer runner must attest the real dependency
        # checks through a receipt/chain.
        failure_codes.append("customer_execution_chain_not_configured")
    if any(
        "deployment identity" in str(value) or "deployment_identity" in str(value)
        for value in execution_chain.get("failures", [])
    ):
        failure_codes.append("deployment_identity_mismatch" if readiness_identity else "deployment_identity_missing")
    readiness_hash = (
        hashlib.sha256(canonical_json(readiness_snapshot).encode("utf-8")).hexdigest()
        if readiness_snapshot is not None and target == "production" else None
    )
    archive, archive_snapshot = _archive_snapshot(
        archive_path, target=target, expected_tenant_id=expected_tenant_id,
        expected_deployment_identity=readiness_identity, current_readiness_hash=readiness_hash,
        current_batch=readiness_batch, require_current_binding=target == "production",
        now=current, max_age_hours=max_age_hours,
    )
    archive_history = _archive_history_projection(archive_history_path, target=target, expected_tenant_id=expected_tenant_id)
    event_log = _event_log_projection(
        event_log_path,
        target=target,
        expected_release_id=archive.get("release_id") if archive.get("status") == "ready" else None,
        expected_batch_id=batch_id if batch_status == "aligned" else None,
        expected_tenant_id=expected_tenant_id,
        trusted_directory=trusted_directory,
        trust_directory_error=trust_directory_error,
        now=current, max_age_hours=max_age_hours,
    )
    sla_policy_projection, sla_policy, sla_policy_artifact_hash = _acceptance_sla_policy_projection(
        acceptance_sla_policy_path,
        target=target,
        expected_tenant_id=expected_tenant_id,
        now=current,
    )
    acceptance = _acceptance_projection(
        acceptance_path,
        target=target,
        expected_release_id=archive.get("release_id") if archive.get("status") == "ready" else None,
        expected_batch_id=batch_id if batch_status == "aligned" else None,
        expected_tenant_id=expected_tenant_id,
        expected_sla_policy_hash=sla_policy_artifact_hash,
        expected_deployment_identity=readiness_identity,
        readiness_hash=readiness_hash,
        archive_digest=hashlib.sha256(canonical_json(archive_snapshot).encode("utf-8")).hexdigest()
        if archive_snapshot is not None and target == "production" else None,
        now=current, max_age_hours=max_age_hours,
    )
    submission_hours, submission_invalid = _configured_sla_hours(acceptance_submission_sla_hours)
    remediation_hours, remediation_invalid = _configured_sla_hours(acceptance_remediation_sla_hours)
    if sla_policy is not None:
        if submission_hours is not None and submission_hours != sla_policy["submission_hours"]:
            submission_invalid = True
        if remediation_hours is not None and remediation_hours != sla_policy["remediation_hours"]:
            remediation_invalid = True
        submission_hours = sla_policy["submission_hours"]
        remediation_hours = sla_policy["remediation_hours"]
    elif sla_policy_projection["status"] == "invalid":
        submission_invalid = True
        remediation_invalid = True
    sla_started_at = None
    sla_started_from = None
    for source, value in (
        ("release_archive", archive.get("generated_at")),
        ("preflight", preflight.get("generated_at")),
        ("readiness", readiness.get("generated_at")),
    ):
        parsed = _parse_utc_time(value)
        if parsed is not None:
            sla_started_at = parsed
            sla_started_from = source
            break
    acceptance["sla"] = _acceptance_sla_projection(
        acceptance,
        started_at=sla_started_at,
        started_from=sla_started_from,
        submission_hours=submission_hours,
        submission_invalid=submission_invalid,
        remediation_hours=remediation_hours,
        remediation_invalid=remediation_invalid,
        now=current,
    )
    acceptance["sla"]["policy"] = sla_policy_projection
    if target == "production" and archive["status"] == "not_configured":
        failure_codes.append("production_release_archive_missing")
    elif archive["status"] == "blocked":
        failure_codes.append("archive_blocked")
    elif archive["status"] == "invalid":
        failure_codes.append("archive_invalid")
    for artifact in (custody, archive, acceptance):
        if any("deployment_identity" in str(value) or "deployment identity" in str(value) for value in artifact.get("failures", [])):
            code = "deployment_identity_mismatch" if readiness_identity else "deployment_identity_missing"
            if code not in failure_codes:
                failure_codes.append(code)
    if event_log["status"] == "blocked":
        failure_codes.append("event_log_blocked")
        if any("event_id 重复" in str(value) for value in event_log.get("failures", [])):
            failure_codes.append("event_duplicate")
        if any("lifecycle" in str(value) for value in event_log.get("failures", [])):
            failure_codes.append("event_lifecycle_invalid")
    elif event_log["status"] == "invalid":
        failure_codes.append("event_log_invalid")
    if event_log.get("status") == "accepted" and archive.get("status") == "ready" and event_log.get("release_id") != archive.get("release_id"):
        failure_codes.append("event_log_archive_mismatch")
    if target == "production" and event_log["status"] == "accepted":
        state = event_log.get("rollback_state")
        if state == "revoked":
            failure_codes.append("production_release_revoked")
        elif state in {"review", "rollback_executed", "rollback_failed"}:
            failure_codes.append("production_rollback_requires_review")
    if target == "production" and acceptance["status"] == "not_configured":
        failure_codes.append("production_customer_acceptance_missing")
    elif acceptance["status"] == "blocked" or (target == "production" and acceptance["status"] != "accepted"):
        failure_codes.append("customer_acceptance_blocked")
    elif acceptance["status"] in {"accepted", "conditional", "blocked"}:
        acknowledged = set(acceptance.get("acknowledged_failure_codes") or [])
        unresolved = set(failure_codes) - acknowledged
        if acceptance["status"] == "accepted" and failure_codes:
            failure_codes.append("customer_acceptance_unexplained_failure")
        elif acceptance["status"] == "conditional" and unresolved:
            failure_codes.append("customer_acceptance_missing_failure_ack")
    acceptance_sla = acceptance["sla"]
    if acceptance_sla["status"] in {"invalid", "unavailable"}:
        failure_codes.append("customer_acceptance_sla_invalid")
    if acceptance_sla["submission_status"] == "overdue":
        failure_codes.append("customer_acceptance_submission_overdue")
    if acceptance_sla["remediation_status"] == "overdue":
        failure_codes.append("customer_acceptance_remediation_overdue")
    final_acceptance = _final_acceptance_projection(
        final_acceptance_paths or {}, readiness=readiness_snapshot, archive=archive_snapshot,
        target=target, tenant_id=expected_tenant_id, now=current, policy=final_acceptance_policy,
        max_age_hours=max_age_hours,
    ) if configured_hours is not None else {"status": "blocked", "reason_code": "invalid_evidence_max_age"}
    # Post-assembly signoff is a separate requirement; it does not change the
    # technical gate or the failure acknowledgements in the earlier acceptance.
    if final_acceptance.get("reason_code") == "invalid_signoff_policy":
        failure_codes.append("final_signoff_policy_invalid")
    elif final_acceptance.get("policy") in {"required", "signed", "dual_source"}:
        if final_acceptance["status"] == "incomplete":
            failure_codes.append("final_signoff_required_missing")
        elif final_acceptance["status"] != "verified":
            failure_codes.append("final_signoff_required_blocked")
    chain_status = "blocked" if failure_codes else "ready" if preflight["status"] == "ready" else "incomplete"
    return {
        **readiness,
        "release_chain": {
            "schema_version": RELEASE_CHAIN_SCHEMA_VERSION,
            "status": chain_status,
            "target": target,
            "batch_id": batch_id,
            "batch_status": batch_status,
            "preflight": preflight,
            "custody": custody,
            "customer_execution_chain": execution_chain,
            "failure_codes": failure_codes,
            "evidence_max_age_hours": configured_hours,
            "customer_acceptance": acceptance,
            "final_acceptance": final_acceptance,
        },
        "release_archive": archive,
        "release_archive_history": archive_history,
        "release_event_log": event_log,
        "rollback_decision": _rollback_projection(
            chain_status=chain_status,
            failure_codes=failure_codes,
            archive=archive,
        ),
    }
