"""Enforce a release decision from a previously generated pilot readiness report."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from backend.evidence_signing_trust import load_trust_directory
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM
from scripts.evidence_envelope import canonical_json, read_evidence_json
from scripts.release_evidence_age import DEFAULT_DELIVERY_MAX_AGE_HOURS, bounded_evidence_age, parse_evidence_age_hours, valid_delivery_max_age
from scripts.intake_customer_evidence import (
    BACKUP_MIGRATION_MISMATCH, CUSTOMER_READINESS_CHECKS, INTAKE_EVIDENCE_EXPIRED, INTAKE_MANIFEST_SELECTION_MISMATCH_CODE,
    INTAKE_TIMESTAMP_UNVERIFIED, OUTPUT_FILES, READINESS_INTAKE_BINDING_INVALID, READINESS_INTAKE_ENVELOPE_MISMATCH,
    REQUIRED_BY_TARGET, STATIC_CHECK_INPUT, UNRECOGNIZED_INPUT,
)
from scripts.deployment_identity import bind_deployment_identities, delivery_deployment_identity, report_deployment_identity
from scripts.customer_pilot_acceptance import json_hash as acceptance_json_hash, verify_acceptance
from scripts.customer_acceptance_sla_policy import verify_policy as verify_acceptance_sla_policy
from scripts.release_review_receipt import verify_receipt
from scripts.postgres_execution_context import release_context_error
from scripts.postgres_business_evidence import observed_scope_error, readiness_postgres_checks, readiness_scenario_deficits
from scripts.workspace_observation import REPORT_ERRORS, report_observation_errors


TARGET_STATUS = {
    "pilot": "pilot_status",
    "production": "production_status",
}
_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")

# Canonical archive kinds for bundle-level artifact hash projections.  A
# bundle may contain additional scalar metadata and envelope hash maps; only
# these file-backed projections can be required in a release archive.
BUNDLE_ARCHIVE_ARTIFACT_FIELDS = {
    "postgres_business_envelope_hash": "postgres-business",
    "readiness_report_hash": "readiness",
    "preflight_report_hash": "preflight",
    "intake_manifest_hash": "intake-manifest",
    "trust_directory_hash": "trust-directory",
    "review_receipt_hash": "review-receipt",
    "runtime_identity_observation_hash": "runtime-identity",
    "release_event_log_hash": "release-event-log",
    "customer_execution_receipt_hash": "customer-execution-receipt",
    "customer_execution_chain_hash": "customer-execution-chain",
    "customer_runner_summary_hash": "customer-runner-summary",
    "customer_rehearsal_verification_hash": "customer-rehearsal-verification",
    "customer_acceptance_sla_policy_hash": "customer-acceptance-sla-policy",
    "custody_manifest_hash": "custody-manifest",
}


def canonical_archive_kind(kind: str) -> str:
    """Return the public archive/acceptance kind for an internal alias."""
    return "custody-manifest" if kind == "custody" else kind


def bundle_archive_artifact_kinds(bundle: Any) -> set[str]:
    artifacts = bundle.get("artifacts") if isinstance(bundle, dict) else None
    if not isinstance(artifacts, dict):
        return set()
    return {
        kind
        for field, kind in BUNDLE_ARCHIVE_ARTIFACT_FIELDS.items()
        if isinstance(artifacts.get(field), str)
    }


def _artifact_time_failures(value: Any, label: str, *, now: datetime, max_age_hours: int) -> list[str]:
    failures: list[str] = []
    try:
        generated_at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        generated_at = None
    if generated_at is None or generated_at.tzinfo is None:
        failures.append(f"{label} generated_at 无效")
    elif generated_at > now + timedelta(minutes=5):
        failures.append(f"{label} generated_at 来自未来")
    elif now - generated_at > timedelta(hours=max_age_hours):
        failures.append(f"{label} 已过期")
    return failures


def evidence_timestamp_issue(
    item: dict, *, now: datetime, max_age_hours: int, require_timestamp: bool = False,
) -> str | None:
    """Check the original envelope time recorded by readiness, not the report time."""
    if item.get("status") == "invalid" and item.get("reason") == "证据已过期":
        return "expired"
    provenance = item.get("provenance")
    if not isinstance(provenance, dict) or "generated_at" not in provenance:
        return "missing_timestamp" if require_timestamp else None
    value = provenance["generated_at"]
    try:
        generated_at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError, TypeError):
        return "invalid_timestamp"
    if generated_at.tzinfo is None or generated_at > now + timedelta(minutes=5):
        return "invalid_timestamp"
    return "expired" if now - generated_at > timedelta(hours=max_age_hours) else None


def evaluate_customer_acceptance_sla(
    policy: dict[str, Any] | None,
    acceptance: dict[str, Any] | None,
    archive: dict[str, Any] | None,
    *,
    now: datetime,
) -> list[str]:
    """Evaluate the approved SLA against immutable release and acceptance timestamps."""
    if policy is None:
        return []
    if archive is None:
        return ["customer-acceptance-sla-policy: 缺少 release archive，无法确定 SLA 起点"]
    try:
        archive_generated_at = datetime.fromisoformat(str(archive.get("generated_at", "")).replace("Z", "+00:00"))
    except ValueError:
        archive_generated_at = None
    if archive_generated_at is None or archive_generated_at.tzinfo is None:
        return ["customer-acceptance-sla-policy: release archive generated_at 无效"]
    accepted_at = None
    if acceptance is not None:
        try:
            accepted_at = datetime.fromisoformat(str(acceptance.get("accepted_at", "")).replace("Z", "+00:00"))
        except ValueError:
            accepted_at = None
    failures: list[str] = []
    submission_due = archive_generated_at + timedelta(hours=policy["submission_hours"])
    if accepted_at is not None and accepted_at > submission_due:
        failures.append("customer-acceptance: 验收提交晚于批准的 SLA 时限")
    elif accepted_at is None and now > submission_due:
        failures.append("customer-acceptance: 验收提交已超过批准的 SLA 时限")
    if (
        acceptance is not None
        and acceptance.get("decision") in {"conditional", "rejected"}
        and accepted_at is not None
        and now > accepted_at + timedelta(hours=policy["remediation_hours"])
    ):
        failures.append("customer-acceptance: 条件验收整改已超过批准的 SLA 时限")
    return failures


def bundle_customer_execution_id(artifacts: dict[str, Any]) -> str | None:
    intake_id = artifacts.get("customer_intake_execution_id")
    runner_id = artifacts.get("customer_runner_execution_id")
    for value in (intake_id, runner_id):
        if value is not None and (not isinstance(value, str) or not _REFERENCE.fullmatch(value)):
            raise ValueError("release bundle 客户执行编号格式无效")
    if intake_id is not None and runner_id is not None and intake_id != runner_id:
        raise ValueError("release bundle intake 与 runner 执行编号不一致")
    return intake_id or runner_id


def bundle_header_failures(bundle: Any, *, target: str, now: datetime, max_age_hours: int) -> list[str]:
    """Check the bundle summary itself, before comparing its linked files."""
    failures: list[str] = []
    if not isinstance(bundle, dict) or bundle.get("bundle_version") != "release-evidence-bundle-verification-v1":
        return ["release bundle verification version is unsupported"]
    declared_hash = bundle.get("verification_hash")
    actual_hash = hashlib.sha256(
        canonical_json({key: value for key, value in bundle.items() if key != "verification_hash"}).encode("utf-8")
    ).hexdigest()
    if declared_hash != actual_hash:
        failures.append("release bundle verification_hash 不匹配")
    if bundle.get("target") != target:
        failures.append("release bundle target 与发布目标不一致")
    declared_hours = bundle.get("evidence_max_age_hours")
    if "evidence_max_age_hours" in bundle and not valid_delivery_max_age(declared_hours):
        failures.append("release bundle 证据有效期无效")
    max_age_hours = bounded_evidence_age(max_age_hours, declared_hours)
    failures.extend(_artifact_time_failures(bundle.get("generated_at"), "release bundle", now=now, max_age_hours=max_age_hours))
    if bundle.get("status") != "passed":
        failures.append(f"release bundle status={bundle.get('status')!r}; expected 'passed'")
    bundle_failures = bundle.get("failures")
    if not isinstance(bundle_failures, list):
        failures.append("release bundle failures 必须是数组")
    elif bundle.get("status") == "passed" and bundle_failures:
        failures.append("release bundle 标记 passed 但仍包含 failures")
    return failures


def bundle_customer_envelope_failures(
    readiness: dict[str, Any], artifacts: dict[str, Any], *, target: str,
) -> list[str]:
    """Recheck the evidence bindings available to a consumer of the bundle."""
    if "customer_envelope_binding_version" not in readiness:
        return []
    intake, checks = readiness.get("intake"), readiness.get("checks")
    if (readiness["customer_envelope_binding_version"] != "v1" or not isinstance(intake, dict)
            or not isinstance(checks, list) or target not in REQUIRED_BY_TARGET):
        return ["release bundle 无法核对 readiness 客户证据绑定"]
    manifest_hash = intake.get("manifest_hash")
    if (not isinstance(manifest_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", manifest_hash)
            or artifacts.get("intake_manifest_hash") != manifest_hash or intake.get("target") != target):
        return ["release bundle 摄取清单与 readiness 不一致"]

    accepted = intake.get("accepted")
    if (not isinstance(accepted, list)
            or any(not isinstance(kind, str) or kind not in CUSTOMER_READINESS_CHECKS for kind in accepted)
            or len(set(accepted)) != len(accepted) or not REQUIRED_BY_TARGET[target].issubset(accepted)):
        return ["release bundle 无法核对 readiness 已接受的证据类别"]
    expected: dict[str, str] = {}
    for kind, key in CUSTOMER_READINESS_CHECKS.items():
        rows = [row for row in checks if isinstance(row, dict) and row.get("key") == key]
        if len(rows) != 1:
            return ["release bundle 无法核对 readiness 客户证据绑定"]
        if kind not in accepted:
            if rows[0].get("status") == "passed":
                return ["release bundle 客户证据封套与 readiness 不一致"]
            continue
        digest = rows[0].get("envelope_hash")
        if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            return ["release bundle 无法核对 readiness 客户证据绑定"]
        expected["oidc" if kind == "oidc" else key] = digest
    if artifacts.get("customer_evidence_hashes") != expected:
        return ["release bundle 客户证据封套与 readiness 不一致"]
    return []


def verify_bundle_report(
    bundle: Any,
    readiness: dict[str, Any],
    *,
    target: str,
    expected_tenant_id: str | None = None,
    expected_execution_id: str | None = None,
    expected_trust_directory_hash: str | None = None,
    now: datetime | None = None,
    max_age_hours: int = 168,
    diagnostic_codes: set[str] | None = None,
) -> tuple[bool, list[str]]:
    """Validate the safe, cross-artifact result emitted by verify_release_bundle."""
    failures = bundle_header_failures(
        bundle, target=target, now=now or datetime.now(timezone.utc), max_age_hours=max_age_hours,
    )
    if not isinstance(bundle, dict) or bundle.get("bundle_version") != "release-evidence-bundle-verification-v1":
        return False, failures
    artifacts = bundle.get("artifacts")
    readiness_identity, identity_failures = report_deployment_identity(readiness, "readiness", required=target == "production")
    failures.extend(identity_failures)
    if not isinstance(artifacts, dict):
        failures.append("release bundle artifacts 缺失")
    else:
        if expected_trust_directory_hash is not None and artifacts.get("trust_directory_hash") != expected_trust_directory_hash:
            failures.append("release bundle 的受信目录摘要与独立确认的目录不一致")
        try:
            execution_id = bundle_customer_execution_id(artifacts)
            if expected_execution_id is not None and execution_id != expected_execution_id:
                failures.append("release bundle execution_id 与期望执行不一致")
        except ValueError as exc:
            failures.append(str(exc))
        if target == "production" and "customer_envelope_binding_version" in readiness:
            intake_execution = artifacts.get("customer_intake_execution_id")
            if not isinstance(intake_execution, str) or not _REFERENCE.fullmatch(intake_execution):
                failures.append("production release bundle 未绑定客户摄取执行编号")
                if diagnostic_codes is not None:
                    diagnostic_codes.add("signoff_intake_execution_unverified")
        postgres_hash = artifacts.get("postgres_business_envelope_hash")
        if not isinstance(postgres_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", postgres_hash):
            failures.append("release bundle postgres_business_envelope_hash 缺失或无效")
        _, identity_failures = bind_deployment_identities(
            [("readiness", readiness_identity), ("release bundle", artifacts.get("deployment_identity"))],
            required=target == "production",
        )
        failures.extend(identity_failures)
        readiness_hash = hashlib.sha256(canonical_json(readiness).encode("utf-8")).hexdigest()
        if artifacts.get("readiness_report_hash") != readiness_hash:
            failures.append("release bundle 未绑定当前 readiness 报告")
        envelope_failures = bundle_customer_envelope_failures(readiness, artifacts, target=target)
        if envelope_failures and diagnostic_codes is not None:
            diagnostic_codes.add("signoff_customer_evidence_mismatch")
        failures.extend(envelope_failures)
        readiness_batch = readiness.get("release_batch_id")
        bundle_batch = artifacts.get("release_batch_id")
        if expected_tenant_id is not None:
            if readiness.get("tenant_id") != expected_tenant_id:
                failures.append("readiness tenant_id 与当前租户不一致")
            if artifacts.get("tenant_id") != expected_tenant_id:
                failures.append("release bundle tenant_id 与当前租户不一致")
        if readiness_batch is not None and (not isinstance(readiness_batch, str) or not _REFERENCE.fullmatch(readiness_batch)):
            failures.append("readiness release_batch_id 格式无效")
        if bundle_batch is not None and (not isinstance(bundle_batch, str) or not _REFERENCE.fullmatch(bundle_batch)):
            failures.append("release bundle release_batch_id 格式无效")
        if readiness_batch is not None and bundle_batch != readiness_batch:
            failures.append("release bundle release_batch_id 与 readiness 不一致")
        if readiness_batch is None and bundle_batch is not None:
            failures.append("release bundle 声明了 release_batch_id，但 readiness 未声明")
    return not failures, failures


def verify_archive_manifest(
    archive: Any,
    bundle: dict[str, Any] | None,
    readiness: dict[str, Any],
    *,
    target: str,
    expected_tenant_id: str | None = None,
    expected_execution_id: str | None = None,
    now: datetime | None = None,
    max_age_hours: int = 168,
    require_bundle_artifacts: bool | None = None,
) -> tuple[bool, list[str]]:
    """Validate a hash-only archive index against the current release artifacts."""
    failures: list[str] = []
    require_bundle_artifacts = target == "production" if require_bundle_artifacts is None else require_bundle_artifacts
    if not isinstance(archive, dict) or archive.get("archive_version") != "release-evidence-archive-v1":
        return False, ["release archive manifest version is unsupported"]
    declared_hash = archive.get("archive_hash")
    actual_hash = hashlib.sha256(
        canonical_json({key: value for key, value in archive.items() if key != "archive_hash"}).encode("utf-8")
    ).hexdigest()
    if declared_hash != actual_hash:
        failures.append("release archive archive_hash 不匹配")
    if archive.get("target") != target:
        failures.append("release archive target 与发布目标不一致")
    _, identity_failures = delivery_deployment_identity(readiness, bundle, archive, required=target == "production")
    failures.extend(identity_failures)
    bundle_artifacts = bundle.get("artifacts") if isinstance(bundle, dict) else None
    readiness_batch = readiness.get("release_batch_id")
    bundle_batch = (bundle.get("artifacts") or {}).get("release_batch_id") if isinstance(bundle, dict) else None
    bundle_execution_id = None
    if isinstance(bundle_artifacts, dict):
        try:
            bundle_execution_id = bundle_customer_execution_id(bundle_artifacts)
        except ValueError as exc:
            failures.append(str(exc))
    if expected_execution_id is not None and bundle_execution_id != expected_execution_id:
        failures.append("release bundle execution_id 与期望执行不一致")
    archive_batch = archive.get("release_batch_id")
    archive_execution_id = archive.get("execution_id")
    if archive_execution_id is not None and (not isinstance(archive_execution_id, str) or not _REFERENCE.fullmatch(archive_execution_id)):
        failures.append("release archive execution_id 无效")
    effective_execution_id = expected_execution_id or (bundle_execution_id if isinstance(bundle_execution_id, str) else None)
    if archive_execution_id != effective_execution_id:
        failures.append("release archive execution_id 与 bundle/期望执行不一致")
    for label, value in (("readiness", readiness_batch), ("release bundle", bundle_batch), ("release archive", archive_batch)):
        if value is not None and (not isinstance(value, str) or not _REFERENCE.fullmatch(value)):
            failures.append(f"{label} release_batch_id 格式无效")
    expected_batch = readiness_batch if isinstance(readiness_batch, str) else bundle_batch if isinstance(bundle_batch, str) else None
    if expected_batch is not None and archive_batch != expected_batch:
        failures.append("release archive release_batch_id 与 bundle/readiness 不一致")
    if expected_batch is None and archive_batch is not None:
        failures.append("release archive 声明了 release_batch_id，但 bundle/readiness 未声明")
    tenant_id = archive.get("tenant_id")
    if tenant_id is not None and (not isinstance(tenant_id, str) or not re.fullmatch(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$", tenant_id)):
        failures.append("release archive tenant_id 无效")
    if expected_tenant_id is not None and tenant_id != expected_tenant_id:
        failures.append("release archive tenant_id 与当前租户不一致")
    retention_until = archive.get("retention_until")
    if retention_until is not None:
        try:
            retention_time = datetime.fromisoformat(str(retention_until).replace("Z", "+00:00"))
        except ValueError:
            retention_time = None
        if retention_time is None or retention_time.tzinfo is None:
            failures.append("release archive retention_until 无效")
        elif retention_time <= (now or datetime.now(timezone.utc)):
            failures.append("release archive retention 已过期")
    policy_ref = archive.get("retention_policy_ref")
    if policy_ref is not None and (not isinstance(policy_ref, str) or not re.fullmatch(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$", policy_ref)):
        failures.append("release archive retention_policy_ref 无效")
    failures.extend(_artifact_time_failures(archive.get("generated_at"), "release archive", now=now or datetime.now(timezone.utc), max_age_hours=max_age_hours))
    if archive.get("status") != "ready":
        failures.append(f"release archive status={archive.get('status')!r}; expected 'ready'")
    rollback = archive.get("rollback")
    if not isinstance(rollback, dict) or rollback.get("status") != "not_executed" or rollback.get("previous_release_required") is not True:
        failures.append("release archive rollback 边界声明无效")
    if archive.get("readiness_report_hash") != hashlib.sha256(canonical_json(readiness).encode("utf-8")).hexdigest():
        failures.append("release archive 未绑定当前 readiness 报告")
    if bundle is None:
        failures.append("release archive 缺少可绑定的 release bundle")
    elif archive.get("bundle_verification_hash") != bundle.get("verification_hash"):
        failures.append("release archive 未绑定当前 release bundle")
    artifacts = archive.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        failures.append("release archive artifacts 缺失")
    else:
        kinds = set()
        filenames = set()
        for item in artifacts:
            if not isinstance(item, dict):
                failures.append("release archive artifact 必须是对象")
                continue
            kind = item.get("kind")
            filename = item.get("filename")
            content_hash = item.get("content_hash")
            if not isinstance(kind, str) or not kind.strip() or kind in kinds:
                failures.append("release archive artifact kind 缺失或重复")
            elif kind in kinds:
                failures.append("release archive artifact kind 缺失或重复")
            else:
                kinds.add(kind)
            if not isinstance(filename, str) or not filename or Path(filename).name != filename:
                failures.append("release archive artifact filename 不安全")
            elif filename in filenames:
                failures.append(f"release archive artifact filename 重复：{filename}")
            else:
                filenames.add(filename)
            if not isinstance(content_hash, str) or len(content_hash) != 64:
                failures.append(f"release archive artifact hash 无效：{kind}")
        if "readiness" not in kinds or "bundle-verification" not in kinds:
            failures.append("release archive 必须包含 readiness 和 bundle artifact")
        expected_postgres = (bundle_artifacts or {}).get("postgres_business_envelope_hash") if isinstance(bundle_artifacts, dict) else None
        if expected_postgres is not None:
            postgres_entries = [item for item in artifacts if isinstance(item, dict) and item.get("kind") == "postgres-business"]
            if len(postgres_entries) != 1 or postgres_entries[0].get("content_hash") != expected_postgres:
                failures.append("release archive postgres-business entry 与 bundle 不一致或缺失")
        if require_bundle_artifacts:
            if not isinstance(bundle, dict) or not isinstance(bundle.get("artifacts"), dict):
                failures.append("production release archive 缺少有效 bundle artifact 声明")
            else:
                missing_bundle_kinds = sorted(bundle_archive_artifact_kinds(bundle) - kinds)
                for missing_kind in missing_bundle_kinds:
                    failures.append(f"release archive 缺少 bundle 声明的 {missing_kind} entry")
    return not failures, failures


def intake_gate_issues(
    report: dict[str, Any], *, target: str, require_intake_manifest: bool,
    now: datetime | None = None, max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS,
) -> list[tuple[str, str]]:
    """Return stable issue codes alongside the command-line explanations."""
    failures: list[tuple[str, str]] = []
    intake = report.get("intake")
    intake_details = intake if isinstance(intake, dict) else {}
    intake_target = intake_details.get("target")
    scoped_elsewhere = intake_target in ("pilot", "production") and intake_target != target
    report_batch = report.get("release_batch_id")
    intake_batch = intake_details.get("release_batch_id")
    strict_production = require_intake_manifest and target == "production"
    if require_intake_manifest:
        if intake_details.get("status") != "passed":
            failures.append(("intake_not_accepted", "intake manifest is missing or not fully accepted"))
        elif intake_target != target:
            failures.append(("intake_target_mismatch", "intake manifest target does not match the release target"))
        else:
            accepted = intake_details.get("accepted")
            if not isinstance(accepted, list) or any(
                not isinstance(kind, str) or kind not in OUTPUT_FILES for kind in accepted
            ) or len(accepted) != len(set(accepted)):
                failures.append(("intake_entries_invalid", "intake manifest accepted entries are missing or invalid"))
            else:
                missing_required = REQUIRED_BY_TARGET[target] - set(accepted)
                if missing_required:
                    failures.append(("intake_entries_missing", "intake manifest did not accept required evidence: " + ", ".join(sorted(missing_required))))
            if intake_details.get("missing") != [] or intake_details.get("invalid") != []:
                failures.append(("intake_entries_conflict", "intake manifest status contradicts missing or invalid entries"))
            if strict_production and intake_details.get("execution_bound") is not True:
                failures.append(("intake_execution_unverified", "production intake manifest execution binding is missing or unverified"))
    elif intake is not None and not scoped_elsewhere and intake_details.get("status") not in ("passed", "warning"):
        # An explicitly failed attempt is different from a report that
        # predates the intake summary. An unknown scope cannot clear either gate.
        failures.append(("intake_validation_failed", "intake manifest validation failed for the release target"))

    diagnostics = intake_details.get("diagnostic_codes")
    if (intake_details.get("status") == "invalid" and intake_target == target
            and intake_batch == report_batch and isinstance(diagnostics, list)
            and INTAKE_MANIFEST_SELECTION_MISMATCH_CODE in diagnostics):
        failures.append((INTAKE_MANIFEST_SELECTION_MISMATCH_CODE, "intake manifest does not match the selected digest"))
    if (intake_details.get("status") == "invalid" and intake_target == target
            and isinstance(report_batch, str) and _REFERENCE.fullmatch(report_batch) and intake_batch == report_batch
            and isinstance(diagnostics, list)):
        if BACKUP_MIGRATION_MISMATCH in diagnostics:
            failures.append((BACKUP_MIGRATION_MISMATCH, "backup restore migration head does not match the deployment identity"))
        if INTAKE_EVIDENCE_EXPIRED in diagnostics:
            failures.append((INTAKE_EVIDENCE_EXPIRED, "intake manifest or evidence envelope has expired; reacquire evidence in the controlled environment and rerun intake"))
        if INTAKE_TIMESTAMP_UNVERIFIED in diagnostics:
            failures.append((INTAKE_TIMESTAMP_UNVERIFIED, "intake manifest timestamp cannot be verified; check the controlled environment clock and rerun intake"))
        if UNRECOGNIZED_INPUT in diagnostics:
            failures.append((UNRECOGNIZED_INPUT, "intake directory contains unrecognized entries; retry with only designated evidence files"))
        if STATIC_CHECK_INPUT in diagnostics:
            failures.append((STATIC_CHECK_INPUT, "static check report belongs in the implementation brief; retry with only designated evidence files"))
        if READINESS_INTAKE_BINDING_INVALID in diagnostics or READINESS_INTAKE_ENVELOPE_MISMATCH in diagnostics:
            failures.append((READINESS_INTAKE_ENVELOPE_MISMATCH, "regenerate readiness from the verified intake manifest and its exact evidence envelopes"))

    if (intake_details.get("status") in ("passed", "warning") and intake_target == target
            and ("manifest_generated_at" in intake_details or "evidence_max_age_hours" in report)):
        current = now or datetime.now(timezone.utc)
        manifest_time = {"provenance": {"generated_at": intake_details.get("manifest_generated_at")}}
        issue = evidence_timestamp_issue(
            manifest_time, now=current,
            max_age_hours=bounded_evidence_age(max_age_hours, report.get("evidence_max_age_hours")),
            require_timestamp=True,
        )
        if issue == "expired":
            failures.append((INTAKE_EVIDENCE_EXPIRED, "intake manifest has expired; reacquire evidence in the controlled environment and rerun intake"))
        elif issue:
            failures.append((INTAKE_TIMESTAMP_UNVERIFIED, "intake manifest timestamp is missing or invalid"))

    if intake_details.get("status") in ("passed", "warning") and not scoped_elsewhere:
        if (strict_production or report_batch is not None or intake_batch is not None) and (
            not isinstance(report_batch, str) or not _REFERENCE.fullmatch(report_batch)
            or intake_batch != report_batch
        ):
            failures.append(("intake_batch_mismatch", "intake manifest batch does not match the readiness report batch"))
    return failures


def evaluate_report(report: Any, *, target: str, now: datetime | None = None, max_age_hours: int = 168, require_signatures: bool = False, trusted_signing_fingerprints: set[str] | None = None, trusted_directory_id: str | None = None, require_intake_manifest: bool = False) -> tuple[bool, list[str]]:
    """Return whether the report authorizes ``target`` and explain every failure."""
    failures: list[str] = []
    if target not in TARGET_STATUS:
        return False, [f"unsupported release target: {target}"]
    if not isinstance(report, dict):
        return False, ["readiness report must be a JSON object"]
    if report.get("report_version") != "pilot-readiness-v1":
        failures.append("unsupported or missing readiness report version")
    declared_hours = report.get("evidence_max_age_hours")
    if "evidence_max_age_hours" in report and not valid_delivery_max_age(declared_hours):
        failures.append("readiness evidence_max_age_hours is invalid")
    max_age_hours = bounded_evidence_age(max_age_hours, declared_hours)
    now = now or datetime.now(timezone.utc)
    try:
        generated_at = datetime.fromisoformat(str(report.get("generated_at", "")).replace("Z", "+00:00"))
    except ValueError:
        generated_at = None
    if generated_at is None or generated_at.tzinfo is None:
        failures.append("readiness report generated_at is missing or invalid")
    elif generated_at > now + timedelta(minutes=5):
        failures.append("readiness report generated_at is in the future")
    elif now - generated_at > timedelta(hours=max_age_hours):
        failures.append("readiness report is stale")

    status_key = TARGET_STATUS[target]
    if report.get(status_key) != "ready":
        failures.append(f"{status_key}={report.get(status_key)!r}; expected 'ready'")
    failures.extend(message for _, message in intake_gate_issues(
        report, target=target, require_intake_manifest=require_intake_manifest, now=now, max_age_hours=max_age_hours,
    ))

    checks = report.get("checks")
    if not isinstance(checks, list):
        failures.append("readiness report checks must be a JSON array")
    else:
        failures.extend(REPORT_ERRORS[code] for code in report_observation_errors(
            checks, now=now, max_age=timedelta(hours=max_age_hours)))
        postgres = readiness_postgres_checks(report)
        if len(postgres) != 1:
            failures.append("postgres_business must appear exactly once")
        else:
            item = postgres[0]
            observed = item.get("observed")
            provenance = item.get("provenance")
            error = release_context_error(
                observed.get("execution_context") if isinstance(observed, dict) else None,
                commit_sha=provenance.get("commit_sha") if isinstance(provenance, dict) else None,
                now=now, max_age=timedelta(hours=max_age_hours))
            if error:
                failures.append(f"postgres_business: {error}")
            scope_error = observed_scope_error(observed)
            if scope_error:
                failures.append(f"postgres_business: {scope_error}")
            if item.get("pilot_required") is not True:
                failures.append("postgres_business: postgres_execution_not_required")
            if item.get("status") != "passed" or item.get("passed") is not True:
                failures.append("postgres_business: postgres_execution_not_accepted")
            if isinstance(provenance, dict) and report.get("expected_commit_sha") is not None and provenance.get("commit_sha") != report["expected_commit_sha"]:
                failures.append("postgres_business commit_sha differs from expected_commit_sha")
        required = [
            item
            for item in checks
            if isinstance(item, dict)
            and (
                item.get("pilot_required") is True
                or (target == "production" and item.get("production_required") is True)
            )
        ]
        if not required:
            failures.append(f"no {target}-required checks found")
        for item in required:
            allowed = {"passed", "passed_with_degradation"} if target == "pilot" else {"passed"}
            if item.get("status") not in allowed:
                failures.append(f"{item.get('key', '<unknown>')} status={item.get('status')!r}")
            if item.get("status") in allowed:
                time_issue = evidence_timestamp_issue(
                    item, now=now, max_age_hours=max_age_hours,
                    require_timestamp=(target == "production" or require_signatures
                                       or bool(trusted_signing_fingerprints) or bool(trusted_directory_id)),
                )
                if time_issue:
                    failures.append(f"{item.get('key', '<unknown>')}: evidence_{time_issue}")
            signature = (item.get("provenance") or {}).get("signature") if isinstance(item.get("provenance"), dict) else None
            if require_signatures and (not isinstance(signature, dict) or signature.get("algorithm") != ED25519_SIGNATURE_ALGORITHM):
                failures.append(f"{item.get('key', '<unknown>')} is not signed with Ed25519")
            if trusted_signing_fingerprints:
                fingerprint = signature.get("public_key_fingerprint") if isinstance(signature, dict) else None
                if fingerprint not in trusted_signing_fingerprints:
                    failures.append(f"{item.get('key', '<unknown>')} signing key is not trusted")
            if trusted_directory_id:
                if not isinstance(signature, dict) or signature.get("trust_directory_id") != trusted_directory_id or signature.get("trusted") is not True:
                    failures.append(f"{item.get('key', '<unknown>')} is not verified by trusted directory {trusted_directory_id}")
    return not failures, failures


def main(argv: list[str] | None = None, *, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description="根据 pilot-readiness.json 执行试点/生产发布门禁")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--target", choices=sorted(TARGET_STATUS), default="pilot")
    parser.add_argument("--max-age-hours", type=parse_evidence_age_hours, default=DEFAULT_DELIVERY_MAX_AGE_HOURS, help="证据有效期（1–168 小时）")
    parser.add_argument("--require-signatures", action="store_true")
    parser.add_argument("--trusted-signing-fingerprint", action="append", default=[])
    parser.add_argument("--trusted-key-directory", type=Path, help="可选受信 evidence signing 公钥目录 JSON")
    parser.add_argument("--expected-trust-directory-hash", help="可选独立锚定的受信目录 SHA-256")
    parser.add_argument("--review-receipt", type=Path, help="可选独立发布复核回执 JSON")
    parser.add_argument("--require-independent-review", action="store_true", help="要求复核回执批准且声明独立复核")
    parser.add_argument("--require-intake-manifest", action="store_true", help="要求 readiness 已验证客户证据 intake manifest（生产默认要求）")
    parser.add_argument("--bundle-verification", type=Path, help="可选跨 artifact release bundle 复核报告 JSON")
    parser.add_argument("--require-bundle-verification", action="store_true", help="要求跨 artifact release bundle 复核通过")
    parser.add_argument("--archive-manifest", type=Path, help="可选发布 bundle 归档索引 JSON")
    parser.add_argument("--require-archive-manifest", action="store_true", help="要求发布 bundle 归档索引通过")
    parser.add_argument("--tenant-id", help="可选发布租户 ID，用于校验 archive 归属")
    parser.add_argument("--execution-id", help="独立核验的客户执行编号，要求同时提供发布包")
    parser.add_argument("--customer-acceptance", type=Path, help="可选客户联演验收记录 JSON")
    parser.add_argument("--require-customer-acceptance", action="store_true", help="要求客户联演验收记录为 accepted")
    parser.add_argument("--customer-acceptance-sla-policy", type=Path, help="可选客户批准的验收 SLA policy JSON")
    parser.add_argument("--final-acceptance", type=Path, help="可选独立后置签收记录；须同时提供对账报告及 bundle/archive")
    parser.add_argument("--reconciliation-report", type=Path, help="最终交付对账报告，供后置签收校验")
    parser.add_argument("--require-final-acceptance", action="store_true", help="要求独立后置签收完整性校验通过")
    parser.add_argument("--final-acceptance-signature", type=Path, help="后置签收的受信签名封套")
    parser.add_argument("--final-acceptance-trust-directory", type=Path)
    parser.add_argument("--final-acceptance-trust-hash", help="独立确认的后置签收公钥目录哈希")
    parser.add_argument("--require-final-acceptance-signature", action="store_true", help="要求独立后置签收和受信签名；无需再传 --require-final-acceptance")
    args = parser.parse_args(argv)
    production = args.target == "production"
    require_review = production or args.require_independent_review
    try:
        report = read_evidence_json(args.report.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"release_gate": "invalid", "target": args.target, "failures": [f"cannot read report: {type(exc).__name__}"]}, ensure_ascii=False))
        return 2

    trusted_directory_id = None
    pinned_trust_hash = None
    if args.trusted_key_directory:
        try:
            directory = load_trust_directory(args.trusted_key_directory, args.expected_trust_directory_hash)
            trusted_directory_id = directory["directory_id"]
            if (args.expected_trust_directory_hash or "").strip():
                pinned_trust_hash = directory["directory_hash"]
        except ValueError as exc:
            print(json.dumps({"release_gate": "invalid", "target": args.target, "failures": [str(exc)]}, ensure_ascii=False))
            return 2
    elif args.expected_trust_directory_hash:
        print(json.dumps({"release_gate": "invalid", "target": args.target,
                          "failures": ["提供了独立目录摘要但未提供受信签名目录"]}, ensure_ascii=False))
        return 2
    current = now or datetime.now(timezone.utc)
    customer_acceptance_payload: dict[str, Any] | None = None
    customer_acceptance_hash: str | None = None
    customer_acceptance_sla_policy: dict[str, Any] | None = None
    customer_acceptance_sla_policy_hash: str | None = None
    bundle_declared_event_log_hash: str | None = None
    bundle_was_supplied = bool(args.bundle_verification)
    bundle_payload = None
    bundle_load_failure = None
    max_age_hours = bounded_evidence_age(
        args.max_age_hours, report.get("evidence_max_age_hours") if isinstance(report, dict) else None,
    )
    if args.bundle_verification:
        try:
            bundle_payload = read_evidence_json(args.bundle_verification.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            bundle_load_failure = f"bundle: cannot read verification report: {type(exc).__name__}"
        if isinstance(bundle_payload, dict):
            max_age_hours = bounded_evidence_age(max_age_hours, bundle_payload.get("evidence_max_age_hours"))
            artifacts = bundle_payload.get("artifacts")
            value = artifacts.get("release_event_log_hash") if isinstance(artifacts, dict) else None
            if isinstance(value, str):
                bundle_declared_event_log_hash = value
    precheck_failures: list[str] = []
    if args.customer_acceptance_sla_policy:
        try:
            loaded_policy = read_evidence_json(args.customer_acceptance_sla_policy.read_text(encoding="utf-8"))
            policy_passed, policy_failures = verify_acceptance_sla_policy(
                loaded_policy,
                target=args.target,
                tenant_id=args.tenant_id,
                now=current,
            )
            if not policy_passed:
                precheck_failures.extend([f"customer-acceptance-sla-policy: {failure}" for failure in policy_failures])
            elif isinstance(loaded_policy, dict):
                customer_acceptance_sla_policy = loaded_policy
                customer_acceptance_sla_policy_hash = acceptance_json_hash(loaded_policy)
        except (OSError, json.JSONDecodeError):
            precheck_failures.append("customer-acceptance-sla-policy: policy 无法读取")
    if args.customer_acceptance:
        try:
            loaded_acceptance = read_evidence_json(args.customer_acceptance.read_text(encoding="utf-8"))
            if not isinstance(loaded_acceptance, dict):
                precheck_failures.append("customer-acceptance: 验收记录必须是 JSON 对象")
            else:
                customer_acceptance_payload = loaded_acceptance
                customer_acceptance_hash = acceptance_json_hash(loaded_acceptance)
        except (OSError, json.JSONDecodeError):
            precheck_failures.append("customer-acceptance: 验收记录无法读取")
    passed, failures = evaluate_report(
        report,
        target=args.target,
        now=current,
        max_age_hours=max_age_hours,
        require_signatures=production or args.require_signatures or bool(args.trusted_signing_fingerprint),
        trusted_signing_fingerprints=set(args.trusted_signing_fingerprint),
        trusted_directory_id=trusted_directory_id,
        require_intake_manifest=args.require_intake_manifest or args.target == "production",
    )
    failures = [*precheck_failures, *failures]
    if production and pinned_trust_hash is None:
        failures.append("生产门禁缺少受信签名目录或独立确认的目录 SHA-256")
    review_hash = None
    if require_review and not args.review_receipt:
        failures.append("未提供独立发布复核回执")
    elif args.review_receipt:
        try:
            receipt = read_evidence_json(args.review_receipt.read_text(encoding="utf-8"))
            review_hash = acceptance_json_hash(receipt)
            review_passed, review_failures = verify_receipt(
                receipt,
                report,
                target=args.target,
                now=current,
                max_age_hours=max_age_hours,
                require_approval=require_review,
                customer_acceptance_sla_policy_hash=customer_acceptance_sla_policy_hash,
                customer_acceptance_hash=customer_acceptance_hash,
                reject_unbound_customer_sla_policy=bool(args.customer_acceptance_sla_policy),
                reject_unbound_customer_acceptance=bool(args.customer_acceptance),
                release_event_log_hash=bundle_declared_event_log_hash,
                reject_unbound_release_event_log=bundle_was_supplied,
            )
            if not review_passed:
                failures.extend([f"review: {failure}" for failure in review_failures])
        except (OSError, json.JSONDecodeError) as exc:
            failures.append(f"review: cannot read receipt: {type(exc).__name__}")
    archive_payload_for_acceptance: dict[str, Any] | None = None
    if (production or args.require_bundle_verification or args.execution_id is not None) and not args.bundle_verification:
        failures.append("未提供 release bundle 复核报告")
    elif bundle_load_failure:
        failures.append(bundle_load_failure)
    elif args.bundle_verification:
        bundle_passed, bundle_failures = verify_bundle_report(
            bundle_payload,
            report,
            target=args.target,
            expected_tenant_id=args.tenant_id,
            expected_execution_id=args.execution_id,
            expected_trust_directory_hash=pinned_trust_hash,
            now=current,
            max_age_hours=max_age_hours,
        )
        if not bundle_passed:
            failures.extend([f"bundle: {failure}" for failure in bundle_failures])
        artifacts = bundle_payload.get("artifacts") if isinstance(bundle_payload, dict) else None
        if production and (review_hash is None or not isinstance(artifacts, dict) or artifacts.get("review_receipt_hash") != review_hash):
            failures.append("生产门禁的独立复核回执与发布包记录不一致")
        bundle_sla_hash = artifacts.get("customer_acceptance_sla_policy_hash") if isinstance(artifacts, dict) else None
        if customer_acceptance_sla_policy_hash is not None and bundle_sla_hash != customer_acceptance_sla_policy_hash:
            failures.append("bundle: release bundle 未绑定当前客户验收 SLA policy")
        elif customer_acceptance_sla_policy_hash is None and bundle_sla_hash is not None:
            failures.append("bundle: release bundle 声明了客户验收 SLA policy，但门禁未提供该 artifact")
    if (production or args.require_archive_manifest) and not args.archive_manifest:
        failures.append("未提供 release archive 归档索引")
    elif args.archive_manifest:
        try:
            archive = read_evidence_json(args.archive_manifest.read_text(encoding="utf-8"))
            if isinstance(archive, dict):
                archive_payload_for_acceptance = archive
            archive_passed, archive_failures = verify_archive_manifest(
                archive,
                bundle_payload if isinstance(bundle_payload, dict) else None,
                report,
                target=args.target,
                expected_tenant_id=args.tenant_id,
                expected_execution_id=args.execution_id,
                now=current,
                max_age_hours=max_age_hours,
            )
            if not archive_passed:
                failures.extend([f"archive: {failure}" for failure in archive_failures])
        except (OSError, json.JSONDecodeError) as exc:
            failures.append(f"archive: cannot read manifest: {type(exc).__name__}")
    if (production or args.require_customer_acceptance) and not args.customer_acceptance:
        failures.append("未提供客户联演验收记录")
    elif args.customer_acceptance:
        try:
            acceptance = customer_acceptance_payload
            if acceptance is None:
                raise ValueError("客户联演验收记录不可用")
            expected_artifacts: dict[str, str] = {
                "readiness": hashlib.sha256(canonical_json(report).encode("utf-8")).hexdigest(),
            }
            if isinstance(bundle_payload, dict):
                expected_artifacts["bundle-verification"] = acceptance_json_hash(bundle_payload)
            if isinstance(archive_payload_for_acceptance, dict):
                expected_artifacts["release-archive"] = acceptance_json_hash(archive_payload_for_acceptance)
                archive_entries = archive_payload_for_acceptance.get("artifacts")
                if isinstance(archive_entries, list):
                    for archive_entry in archive_entries:
                        if not isinstance(archive_entry, dict):
                            continue
                        archive_kind = archive_entry.get("kind")
                        archive_hash = archive_entry.get("content_hash")
                        if isinstance(archive_kind, str) and isinstance(archive_hash, str):
                            expected_artifacts[canonical_archive_kind(archive_kind)] = archive_hash
            archive_release_id = archive_payload_for_acceptance.get("release_id") if isinstance(archive_payload_for_acceptance, dict) else None
            identity, _ = delivery_deployment_identity(report, bundle_payload, archive_payload_for_acceptance,
                                                      required=args.target == "production")
            acceptance_passed, acceptance_failures = verify_acceptance(
                acceptance,
                target=args.target,
                release_id=archive_release_id if isinstance(archive_release_id, str) else None,
                release_batch_id=report.get("release_batch_id") if isinstance(report.get("release_batch_id"), str) else None,
                tenant_id=args.tenant_id or (report.get("tenant_id") if isinstance(report.get("tenant_id"), str) else None),
                expected_artifact_hashes={
                    kind: digest
                    for kind, digest in expected_artifacts.items()
                    if kind in (acceptance.get("artifact_hashes") or {})
                },
                expected_customer_acceptance_sla_policy_hash=customer_acceptance_sla_policy_hash,
                expected_deployment_identity=identity,
                now=current,
                max_age_hours=max_age_hours,
                require_accepted=args.require_customer_acceptance or args.target == "production",
                reject_unexpected_artifacts=True,
            )
            if not acceptance_passed:
                failures.extend([f"customer-acceptance: {failure}" for failure in acceptance_failures])
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            failures.append(f"customer-acceptance: cannot read or verify record: {type(exc).__name__}")
    signing_inputs = (args.final_acceptance_signature, args.final_acceptance_trust_directory, args.final_acceptance_trust_hash)
    final_acceptance_max_age_hours = None
    require_final_signature = args.require_final_acceptance_signature or any(value is not None for value in signing_inputs)
    check_final_acceptance = (
        args.require_final_acceptance or require_final_signature
        or args.final_acceptance is not None or args.reconciliation_report is not None
    )
    final_acceptance_check = "blocked" if check_final_acceptance else "not_requested"
    if check_final_acceptance:
        missing_final_inputs = []
        if not args.final_acceptance:
            missing_final_inputs.append("未提供独立后置签收记录")
        if not args.reconciliation_report:
            missing_final_inputs.append("缺少后置签收对账报告")
        if not isinstance(bundle_payload, dict):
            missing_final_inputs.append("缺少可读取的后置签收发布包")
        if not isinstance(archive_payload_for_acceptance, dict):
            missing_final_inputs.append("缺少可读取的后置签收归档")
        if not (args.tenant_id or "").strip():
            missing_final_inputs.append("缺少后置签收租户")
        if require_final_signature:
            if not args.final_acceptance_signature:
                missing_final_inputs.append("缺少后置签收签名封套")
            if not args.final_acceptance_trust_directory:
                missing_final_inputs.append("缺少后置签收受信目录")
            if not (args.final_acceptance_trust_hash or "").strip():
                missing_final_inputs.append("缺少独立确认的后置签收目录 SHA-256")
        failures.extend(missing_final_inputs)
        if not missing_final_inputs:
            try:
                final_directory = load_trust_directory(
                    args.final_acceptance_trust_directory, args.final_acceptance_trust_hash,
                ) if require_final_signature else None
            except (OSError, ValueError, TypeError):
                failures.append("后置签收受信目录或独立确认的 SHA-256 无法通过校验")
            else:
                try:
                    from scripts.final_release_acceptance import final_acceptance_evidence_age, verify_final_acceptance
                    final_record = read_evidence_json(args.final_acceptance.read_text(encoding="utf-8"))
                    reconciliation = read_evidence_json(args.reconciliation_report.read_text(encoding="utf-8"))
                    signature_envelope = read_evidence_json(
                        args.final_acceptance_signature.read_text(encoding="utf-8"),
                    ) if require_final_signature else None
                    if not isinstance(final_record, dict) or not isinstance(reconciliation, dict):
                        raise ValueError("invalid final acceptance")
                    final_acceptance_max_age_hours = final_acceptance_evidence_age(
                        max_age_hours, readiness=report, bundle=bundle_payload, reconciliation=reconciliation,
                    )
                    final_passed, final_failures = verify_final_acceptance(
                        readiness=report, bundle=bundle_payload, archive=archive_payload_for_acceptance,
                        reconciliation=reconciliation, acceptance=final_record, tenant_id=args.tenant_id,
                        target=args.target, now=current, expected_execution_id=args.execution_id,
                        signature_envelope=signature_envelope,
                        trusted_directory=final_directory, require_trusted_signature=require_final_signature,
                        max_age_hours=final_acceptance_max_age_hours,
                    )
                    if not final_passed:
                        failures.extend(f"final-acceptance: {item}" for item in final_failures)
                    else:
                        final_acceptance_check = "signed_verified" if require_final_signature else "binding_verified"
                except (OSError, ValueError, TypeError, RecursionError):
                    failures.append("后置签收记录、签名封套或对账报告无法读取或格式无效")
    failures.extend(evaluate_customer_acceptance_sla(
        customer_acceptance_sla_policy,
        customer_acceptance_payload,
        archive_payload_for_acceptance,
        now=current,
    ))
    passed = passed and not failures
    result = {
        "release_gate": "passed" if passed else "blocked",
        "evidence_max_age_hours": max_age_hours,
        "target": args.target,
        "failures": failures,
        "final_acceptance_check": final_acceptance_check,
        "release_authorized": False,
    }
    postgres = readiness_postgres_checks(report)
    if not passed and len(postgres) == 1:
        deficits = readiness_scenario_deficits(postgres[0])
        if deficits:
            result["postgres_missing_scenarios"] = deficits
            result["postgres_remediation"] = "Preserve the original evidence, rerun the full current PostgreSQL suite on the approved commit, and regenerate readiness."
    if final_acceptance_max_age_hours is not None:
        result["final_acceptance_evidence_max_age_hours"] = final_acceptance_max_age_hours
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
