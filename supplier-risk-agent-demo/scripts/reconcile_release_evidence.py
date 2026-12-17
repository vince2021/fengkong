"""Reconcile downloaded release artifacts into one hash-only audit report.

This post-assembly check revalidates readiness at the time of reconciliation
and checks that the supplied files describe the same target, tenant and release
batch. It does not execute customer probes or upgrade a blocked bundle.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from backend.evidence_signing_trust import load_trust_directory
from scripts.customer_artifact_custody import RELEASE_CUSTODY_ARTIFACT_KINDS, artifact_hash, verify_custody_manifest
from scripts.customer_evidence_runner import verify_runner_summary
from scripts.customer_execution_chain import execution_scope_hash, verify_execution_chain
from scripts.customer_execution_receipt import normalize_deployment_identity, receipt_hash, verify_customer_execution_receipt
from scripts.customer_pilot_acceptance import verify_acceptance
from scripts.customer_acceptance_sla_policy import verify_policy as verify_acceptance_sla_policy
from scripts.customer_pilot_preflight import (
    final_preflight_check_failures, non_customer_evidence_reason, preflight_intake_binding_failures, preflight_readiness_binding_failures,
    preflight_review_binding_failures, preflight_trust_binding_failures, verify_preflight_report,
)
from scripts.evidence_envelope import canonical_json, read_evidence_json
from scripts.release_evidence_age import DEFAULT_DELIVERY_MAX_AGE_HOURS, bounded_evidence_age, parse_evidence_age_hours
from scripts.intake_customer_evidence import readiness_intake_binding_error, validate_intake_manifest
from scripts.pilot_release_gate import (
    bundle_customer_envelope_failures, bundle_customer_execution_id, bundle_header_failures, canonical_archive_kind, evaluate_report, verify_archive_manifest,
)
from scripts.release_event_log import verify_release_event_log
from scripts.release_review_receipt import verify_receipt
from scripts.runtime_identity_evidence import verify_runtime_observation
from scripts.verify_release_bundle import _intake_evidence_hashes
from scripts.verify_release_bundle import _deployment_identity
from scripts.deployment_identity import bind_deployment_identities
from scripts.verify_customer_rehearsal import verify_customer_rehearsal_report
from scripts.postgres_release_binding import POSTGRES_EVIDENCE_FILE, verify_postgres_binding


RECONCILIATION_VERSION = "release-evidence-reconciliation-v1"
_DEFAULT_CUSTOMER_CHECKS = {
    "pilot": frozenset({"oidc", "workspace_smoke"}),
    "production": frozenset({"oidc", "database", "backup_restore", "workspace_smoke"}),
}


def json_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _load(path: Path, label: str) -> tuple[dict[str, Any] | None, str | None]:
    try:
        payload = read_evidence_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"{label} 无法读取：{type(exc).__name__}"
    if not isinstance(payload, dict):
        return None, f"{label} 必须是 JSON 对象"
    return payload, None


def _parse_time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else None


def reconcile_release_evidence(
    *,
    target: str,
    bundle_path: Path,
    readiness_path: Path,
    preflight_path: Path | None = None,
    runtime_identity_observation_path: Path | None = None,
    intake_manifest_path: Path | None = None,
    trust_directory_path: Path | None = None,
    evidence_dir: Path | None = None,
    postgres_evidence_path: Path | None = None,
    archive_path: Path | None = None,
    custody_path: Path | None = None,
    review_receipt_path: Path | None = None,
    release_event_log_path: Path | None = None,
    customer_execution_receipt_path: Path | None = None,
    customer_execution_chain_path: Path | None = None,
    customer_runner_summary_path: Path | None = None,
    customer_rehearsal_verification_path: Path | None = None,
    customer_acceptance_sla_policy_path: Path | None = None,
    acceptance_path: Path | None = None,
    expected_tenant_id: str | None = None,
    expected_release_batch_id: str | None = None,
    expected_execution_id: str | None = None,
    expected_trust_directory_hash: str | None = None,
    require_signed_preflight: bool = False,
    require_intake_trusted_signature: bool | None = None,
    require_intake_evidence_binding: bool | None = None,
    require_event_lifecycle: bool | None = None,
    now: datetime | None = None,
    max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS,
) -> dict[str, Any]:
    max_age_hours = bounded_evidence_age(max_age_hours)
    current = now or datetime.now(timezone.utc)
    failures: list[str] = []
    bind_intake_evidence = target == "production" if require_intake_evidence_binding is None else require_intake_evidence_binding
    require_intake_signature = target == "production" if require_intake_trusted_signature is None else require_intake_trusted_signature
    require_event_lifecycle_check = target == "production" if require_event_lifecycle is None else require_event_lifecycle
    bundle, error = _load(bundle_path, "release bundle")
    if error:
        failures.append(error)
        bundle = None
    readiness, error = _load(readiness_path, "readiness 报告")
    if error:
        failures.append(error)
        readiness = None

    readiness_identity: dict[str, str] | None = None
    if readiness is not None:
        parsed_identity, identity_failures = _deployment_identity(readiness, "readiness")
        if parsed_identity is not None:
            readiness_identity = parsed_identity
        if target == "production":
            failures.extend([f"readiness: {failure}" for failure in identity_failures[:4]])

    trusted_directory = None
    if trust_directory_path is not None:
        if target == "production" and not (expected_trust_directory_hash or "").strip():
            failures.append("production reconciliation 缺少独立确认的受信目录 SHA-256")
        else:
            try:
                trusted_directory = load_trust_directory(trust_directory_path, expected_trust_directory_hash)
            except (OSError, TypeError, ValueError) as exc:
                failures.append(f"trust directory: {str(exc)}")
    elif expected_trust_directory_hash:
        failures.append("提供了受信目录哈希但未提供受信签名目录")
    elif target == "production":
        failures.append("production reconciliation 缺少受信签名目录")

    preflight = None
    preflight_identity = None
    if preflight_path is not None:
        preflight, preflight_error = _load(preflight_path, "preflight 报告")
        if preflight_error:
            failures.append(preflight_error)
        else:
            preflight_identity, identity_failures = _deployment_identity(preflight, "preflight", required=target == "production")
            failures.extend(identity_failures)

    max_age_hours = bounded_evidence_age(
        max_age_hours,
        readiness.get("evidence_max_age_hours") if readiness is not None else None,
        preflight.get("evidence_max_age_hours") if preflight is not None else None,
        bundle.get("evidence_max_age_hours") if bundle is not None else None,
    )

    artifact_specs: dict[str, Path] = {"bundle-verification": bundle_path, "readiness": readiness_path}
    if evidence_dir is not None or postgres_evidence_path is not None:
        postgres_path = postgres_evidence_path if postgres_evidence_path is not None else evidence_dir / POSTGRES_EVIDENCE_FILE
        artifact_specs["postgres-business"] = postgres_path
        _, postgres_error = verify_postgres_binding(readiness, postgres_path.parent, now=current,
            trusted_directory=trusted_directory, max_age_hours=max_age_hours, postgres_evidence_path=postgres_path)
        if postgres_error:
            failures.append(postgres_error)
    optional_specs = {
        "preflight": preflight_path,
        "runtime-identity": runtime_identity_observation_path,
        "intake-manifest": intake_manifest_path,
        "trust-directory": trust_directory_path,
        "archive": archive_path,
        "custody": custody_path,
        "review-receipt": review_receipt_path,
        "release-event-log": release_event_log_path,
        "customer-execution-receipt": customer_execution_receipt_path,
        "customer-execution-chain": customer_execution_chain_path,
        "customer-runner-summary": customer_runner_summary_path,
        "customer-rehearsal-verification": customer_rehearsal_verification_path,
        "customer-acceptance-sla-policy": customer_acceptance_sla_policy_path,
        "customer-acceptance": acceptance_path,
    }
    artifact_results: dict[str, dict[str, Any]] = {}
    for kind, path in {key: value for key, value in optional_specs.items() if value is not None}.items():
        artifact_specs[kind] = path  # type: ignore[assignment]

    for kind, path in artifact_specs.items():
        try:
            actual = artifact_hash(path, kind)
        except ValueError as exc:
            failures.append(str(exc))
            artifact_results[kind] = {"provided": True, "hash": None, "match": False}
        else:
            artifact_results[kind] = {"provided": True, "hash": actual, "match": True}

    if target == "production" and intake_manifest_path is not None and evidence_dir is None:
        failures.append("production reconciliation 提供 intake manifest 时必须同时提供 evidence_dir 以重新验证 envelope")

    release_batch_id = None
    tenant_id = expected_tenant_id
    release_id = None
    effective_execution_id = expected_execution_id
    bundle_execution_id = None
    manifest_payload: dict[str, Any] | None = None
    deployment_identity = readiness_identity or preflight_identity
    bundle_artifacts: dict[str, Any] = {}
    expected_hash_by_kind: dict[str, Any] = {}
    intake_evidence_hashes: dict[str, str] = {}
    if bundle is not None:
        failures.extend(bundle_header_failures(bundle, target=target, now=current, max_age_hours=max_age_hours))
        bundle_artifacts = bundle.get("artifacts")
        if not isinstance(bundle_artifacts, dict):
            failures.append("release bundle artifacts 不是对象")
            bundle_artifacts = {}
        identity_sources = [("readiness", readiness_identity), ("bundle", bundle_artifacts.get("deployment_identity"))]
        if preflight_path is not None:
            identity_sources.append(("preflight", preflight_identity))
        deployment_identity, identity_failures = bind_deployment_identities(
            identity_sources, required=target == "production",
        )
        failures.extend(identity_failures)
        release_batch_id = bundle_artifacts.get("release_batch_id")
        bundle_tenant = bundle_artifacts.get("tenant_id")
        if tenant_id is None and isinstance(bundle_tenant, str):
            tenant_id = bundle_tenant
        if expected_tenant_id is not None and bundle_tenant != expected_tenant_id:
            failures.append("bundle tenant_id 与期望租户不一致")
        if readiness is not None:
            failures.extend(bundle_customer_envelope_failures(readiness, bundle_artifacts, target=target))
        expected_hash_by_kind = {
            "postgres-business": bundle_artifacts.get("postgres_business_envelope_hash"),
            "readiness": bundle_artifacts.get("readiness_report_hash"),
            "preflight": bundle_artifacts.get("preflight_report_hash"),
            "runtime-identity": bundle_artifacts.get("runtime_identity_observation_hash"),
            "intake-manifest": bundle_artifacts.get("intake_manifest_hash"),
            "trust-directory": bundle_artifacts.get("trust_directory_hash"),
            "review-receipt": bundle_artifacts.get("review_receipt_hash"),
            "release-event-log": bundle_artifacts.get("release_event_log_hash"),
            "customer-execution-receipt": bundle_artifacts.get("customer_execution_receipt_hash"),
            "customer-execution-chain": bundle_artifacts.get("customer_execution_chain_hash"),
            "customer-runner-summary": bundle_artifacts.get("customer_runner_summary_hash"),
            "customer-rehearsal-verification": bundle_artifacts.get("customer_rehearsal_verification_hash"),
            "customer-acceptance-sla-policy": bundle_artifacts.get("customer_acceptance_sla_policy_hash"),
            "custody": bundle_artifacts.get("custody_manifest_hash"),
        }
        try:
            bundle_execution_id = bundle_customer_execution_id(bundle_artifacts)
        except ValueError as exc:
            failures.append(str(exc))
        if expected_execution_id is not None and bundle_execution_id != expected_execution_id:
            failures.append("release bundle execution_id 与期望执行不一致")
        effective_execution_id = expected_execution_id or bundle_execution_id
        declared_scope_hash = bundle_artifacts.get("customer_execution_scope_hash")
        if declared_scope_hash is not None and customer_execution_chain_path is None:
            failures.append("bundle 声明了 customer_execution_scope_hash，但对账输入缺少 customer execution chain")
        for kind, expected in expected_hash_by_kind.items():
            result = artifact_results.get(kind)
            if result is None:
                if expected:
                    failures.append(f"bundle 声明了 {kind}，但对账输入缺失")
                continue
            result["expected_hash"] = expected
            bundle_hash = result.get("hash")
            if kind == "intake-manifest":
                manifest_payload, manifest_error = _load(artifact_specs[kind], "intake manifest")
                if manifest_error:
                    failures.append(manifest_error)
                elif manifest_payload is not None:
                    intake_evidence_hashes = _intake_evidence_hashes(manifest_payload)
                    declared_manifest_hash = manifest_payload.get("manifest_hash")
                    calculated_manifest_hash = json_hash({key: value for key, value in manifest_payload.items() if key != "manifest_hash"})
                    if declared_manifest_hash != calculated_manifest_hash:
                        failures.append("intake manifest manifest_hash 不匹配")
                    if manifest_payload.get("target") != target:
                        failures.append("intake manifest target 与当前发布目标不一致")
                    manifest_tenant_id = manifest_payload.get("tenant_id")
                    if tenant_id is not None and manifest_tenant_id != tenant_id:
                        failures.append("intake manifest tenant_id 与当前租户不一致")
                    manifest_batch_id = manifest_payload.get("release_batch_id")
                    if release_batch_id is not None and manifest_batch_id != release_batch_id:
                        failures.append("intake manifest release_batch_id 与当前发布批次不一致")
                    if manifest_payload.get("execution_id") != bundle_execution_id:
                        failures.append("intake manifest execution_id 与 bundle 不一致")
                    if target == "production" and manifest_payload.get("status") != "accepted":
                        failures.append("production intake manifest 必须为 accepted")
                    if evidence_dir is not None:
                        manifest_valid, manifest_failures = validate_intake_manifest(
                            manifest_payload,
                            evidence_dir,
                            target=target,
                            expected_tenant_id=tenant_id,
                            expected_release_batch_id=release_batch_id,
                            expected_execution_id=effective_execution_id,
                            expected_commit_sha=(deployment_identity or {}).get("commit_sha"),
                            expected_backup_migration_head=(deployment_identity or {}).get("migration_head"),
                            now=current,
                            max_age_hours=max_age_hours,
                            trusted_directory=trusted_directory,
                            require_trusted_signature=require_intake_signature,
                        )
                        if not manifest_valid:
                            failures.extend([f"intake: {failure}" for failure in manifest_failures[:10]])
                    else:
                        if effective_execution_id is not None and manifest_payload.get("execution_id") != effective_execution_id:
                            failures.append("intake manifest execution_id 与当前执行不一致")
                        if deployment_identity and manifest_payload.get("commit_sha") != deployment_identity["commit_sha"]:
                            failures.append("intake manifest commit_sha 与 deployment identity 不一致")
                    if readiness is not None and (binding_error := readiness_intake_binding_error(readiness, manifest_payload)):
                        failures.append(binding_error)
                    bundle_hash = declared_manifest_hash
            elif kind == "trust-directory":
                if trusted_directory is not None:
                    bundle_hash = trusted_directory.get("directory_hash")
            result["bundle_hash"] = bundle_hash
            result["match"] = isinstance(expected, str) and bundle_hash == expected
            if not result["match"]:
                failures.append(f"{kind} hash 与 bundle 不一致")

    if readiness is not None:
        # Hashes prove this is the same report; they cannot prove its evidence
        # is still usable at the time of an independent reconciliation.
        _, readiness_failures = evaluate_report(
            readiness, target=target, now=current, max_age_hours=max_age_hours,
            require_signatures=trusted_directory is not None,
            trusted_directory_id=trusted_directory["directory_id"] if trusted_directory is not None else None,
            require_intake_manifest=True,
        )
        failures.extend(f"readiness: {failure}" for failure in readiness_failures)
        readiness_batch = readiness.get("release_batch_id")
        if release_batch_id is None and isinstance(readiness_batch, str):
            release_batch_id = readiness_batch
        if release_batch_id is not None and readiness_batch != release_batch_id:
            failures.append("readiness release_batch_id 与 bundle 不一致")
        if expected_release_batch_id is not None and readiness_batch != expected_release_batch_id:
            failures.append("readiness release_batch_id 与期望批次不一致")
        if tenant_id is not None and readiness.get("tenant_id") not in {None, tenant_id}:
            failures.append("readiness tenant_id 与 bundle 不一致")

    if preflight is not None:
        if target == "production" and trusted_directory is not None:
            failures.extend(preflight_trust_binding_failures(preflight, directory_hash=trusted_directory["directory_hash"]))
        failures.extend(preflight_readiness_binding_failures(preflight, readiness))
        if manifest_payload is not None:
            failures.extend(preflight_intake_binding_failures(
                preflight, manifest_hash=manifest_payload.get("manifest_hash"),
                execution_id=manifest_payload.get("execution_id"),
            ))
        preflight_valid, preflight_failures = verify_preflight_report(
            preflight,
            target=target,
            expected_release_batch_id=release_batch_id,
            expected_execution_id=(effective_execution_id if preflight.get("execution_id") is not None else None),
            expected_tenant_id=tenant_id,
            trusted_directory=trusted_directory,
            require_trusted_signature=require_signed_preflight or trusted_directory is not None,
            now=current,
            max_age_hours=max_age_hours,
        )
        if not preflight_valid:
            failures.extend([f"preflight: {failure}" for failure in preflight_failures[:10]])
        if non_customer_evidence_reason(preflight):
            failures.append("preflight: 明确标记为非客户 evidence，不能完成发布对账")
        if preflight.get("status") != "ready":
            failures.append(f"preflight status 不是 ready：{preflight.get('status')!r}")
        failures.extend(final_preflight_check_failures(preflight))

    if archive_path is not None and bundle is not None and readiness is not None:
        archive = _load(archive_path, "archive manifest")[0]
        if archive is not None:
            archive_passed, archive_failures = verify_archive_manifest(
                archive,
                bundle,
                readiness,
                target=target,
                expected_tenant_id=tenant_id,
                expected_execution_id=effective_execution_id,
                now=current,
                max_age_hours=max_age_hours,
            )
            if not archive_passed:
                failures.extend([f"archive: {failure}" for failure in archive_failures[:10]])
            archive_time = _parse_time(archive.get("generated_at"))
            if archive_time is not None and archive_time > current:
                failures.append("archive: 发布归档生成时间晚于本次对账")
            release_id = archive.get("release_id") if isinstance(archive.get("release_id"), str) else None
            if release_batch_id is not None and archive.get("release_batch_id") != release_batch_id:
                failures.append("archive release_batch_id 与 bundle 不一致")
            archive_entries = archive.get("artifacts")
            if isinstance(archive_entries, list):
                archive_kind_aliases = {"custody-manifest": "custody"}
                archive_by_kind = {
                    archive_kind_aliases.get(item.get("kind"), item.get("kind")): item
                    for item in archive_entries
                    if isinstance(item, dict) and isinstance(item.get("kind"), str)
                }
                raw_archive_kinds = [
                    item.get("kind") for item in archive_entries
                    if isinstance(item, dict) and isinstance(item.get("kind"), str)
                ]
                if "custody" in raw_archive_kinds and "custody-manifest" in raw_archive_kinds:
                    failures.append("archive custody 与 custody-manifest entry 重复")
                for kind, path in artifact_specs.items():
                    if kind == "archive":
                        continue
                    entry = archive_by_kind.get(kind)
                    if entry is None:
                        if expected_hash_by_kind.get(kind):
                            failures.append(f"archive 缺少 bundle 声明的 {kind} entry")
                        continue
                    if entry.get("filename") != path.name:
                        failures.append(f"archive {kind} filename 与当前 artifact 不一致")
                    if entry.get("content_hash") != artifact_results[kind].get("hash"):
                        failures.append(f"archive {kind} content_hash 与当前 artifact 不一致")
                for kind in archive_by_kind:
                    if kind not in artifact_specs:
                        failures.append(f"archive {kind} entry 未提供对应对账 artifact")

    required_customer_checks = set(_DEFAULT_CUSTOMER_CHECKS[target])
    if isinstance(bundle, dict):
        bundle_artifacts = bundle.get("artifacts")
        declared_checks = bundle_artifacts.get("customer_execution_required_checks") if isinstance(bundle_artifacts, dict) else None
        if isinstance(declared_checks, list):
            required_customer_checks.update(value for value in declared_checks if isinstance(value, str))

    release_event_log_hash = None
    if release_event_log_path is not None:
        event_log, event_error = _load(release_event_log_path, "release event log")
        if event_error:
            failures.append(event_error)
        elif event_log is not None:
            release_event_log_hash = json_hash(event_log)
            event_valid, event_failures = verify_release_event_log(
                event_log,
                target=target,
                expected_release_id=release_id,
                expected_batch_id=release_batch_id,
                expected_tenant_id=tenant_id,
                trusted_directory=trusted_directory,
                require_lifecycle=require_event_lifecycle_check,
                now=current,
                max_age_hours=max_age_hours,
            )
            if not event_valid:
                failures.extend([f"release-event-log: {failure}" for failure in event_failures[:10]])

    customer_execution_receipt_hash = None
    customer_execution_chain_hash = None
    customer_execution_scope_hash = None
    customer_execution_deployment_identity: dict[str, str] | None = None
    customer_chain_latest_hash = None
    customer_runner_summary_hash = None
    if isinstance(bundle_artifacts, dict):
        declared_runner_summary_hash = bundle_artifacts.get("customer_runner_summary_hash")
        if declared_runner_summary_hash is not None:
            if not isinstance(declared_runner_summary_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", declared_runner_summary_hash):
                failures.append("bundle customer_runner_summary_hash 无效")
            else:
                customer_runner_summary_hash = declared_runner_summary_hash
    if customer_runner_summary_path is not None:
        runner_summary, runner_error = _load(customer_runner_summary_path, "customer runner summary")
        if runner_error:
            failures.append(runner_error)
        elif runner_summary is not None:
            manifest = manifest_payload or {}
            manifest_hash = manifest.get("manifest_hash")
            commit_sha = manifest.get("commit_sha")
            manifest_time = manifest.get("generated_at")
            entries = manifest.get("entries")
            binding_fields = (tenant_id, release_batch_id, commit_sha, manifest_hash, manifest_time, effective_execution_id)
            if not all(isinstance(value, str) and value for value in binding_fields) or not isinstance(entries, list):
                failures.append("customer runner summary 缺少可绑定的 intake manifest 或发布执行上下文")
            else:
                accepted_kinds = {
                    entry["kind"] for entry in entries
                    if isinstance(entry, dict) and entry.get("status") == "accepted" and isinstance(entry.get("kind"), str)
                }
                _, runner_failures = verify_runner_summary(
                    runner_summary,
                    expected_target=target,
                    expected_tenant_id=tenant_id,
                    expected_release_batch_id=release_batch_id,
                    expected_commit_sha=commit_sha,
                    expected_manifest_hash=manifest_hash,
                    expected_manifest_generated_at=manifest_time,
                    expected_execution_id=effective_execution_id,
                    expected_adapter_kinds=accepted_kinds,
                )
                failures.extend(f"customer-runner-summary: {failure}" for failure in runner_failures[:10])
            if runner_summary.get("execution_id") != bundle_artifacts.get("customer_runner_execution_id"):
                failures.append("customer runner summary execution_id 与 bundle 不一致")
            if runner_summary.get("config_hash") != bundle_artifacts.get("customer_runner_config_hash"):
                failures.append("customer runner summary config_hash 与 bundle 不一致")
    if customer_execution_chain_path is not None:
        customer_chain, chain_error = _load(customer_execution_chain_path, "customer execution chain")
        if chain_error:
            failures.append(chain_error)
        elif customer_chain is not None:
            customer_execution_chain_hash = json_hash(customer_chain)
            customer_execution_scope_hash = execution_scope_hash(customer_chain)
            chain_identity = customer_chain.get("deployment_identity")
            if isinstance(chain_identity, dict):
                customer_execution_deployment_identity = chain_identity
            if bundle is not None:
                declared_identity = bundle_artifacts.get("customer_execution_deployment_identity")
                if declared_identity != customer_execution_deployment_identity:
                    failures.append("bundle customer_execution_deployment_identity 与当前 execution chain 不一致")
            if bundle is not None:
                declared_scope_hash = bundle_artifacts.get("customer_execution_scope_hash")
                if declared_scope_hash != customer_execution_scope_hash:
                    failures.append("bundle customer_execution_scope_hash 与当前 execution chain 不一致")
            chain_valid, chain_failures = verify_execution_chain(
                customer_chain,
                target=target,
                expected_release_batch_id=release_batch_id,
                expected_tenant_id=tenant_id,
                required_checks=required_customer_checks,
                expected_evidence_hashes=intake_evidence_hashes if bind_intake_evidence else None,
                expected_runner_summary_hash=customer_runner_summary_hash,
                require_declared_scope=target == "production",
                trusted_directory=trusted_directory,
                require_trusted_signature=trusted_directory is not None,
                expected_deployment_identity=(
                    deployment_identity if target == "production" or customer_chain.get("deployment_identity") is not None else None
                ),
                now=current,
                max_age_hours=max_age_hours,
            )
            if not chain_valid:
                failures.extend([f"customer-execution-chain: {failure}" for failure in chain_failures[:10]])
            customer_chain_latest_hash = customer_chain.get("latest_receipt_hash")
            if bind_intake_evidence and not customer_execution_receipt_path:
                failures.append("启用 intake evidence binding 时，customer execution chain 必须同时提供最新 receipt")
    if customer_execution_receipt_path is not None:
        customer_receipt, receipt_error = _load(customer_execution_receipt_path, "customer execution receipt")
        if receipt_error:
            failures.append(receipt_error)
        elif customer_receipt is not None:
            customer_execution_receipt_hash = json_hash(customer_receipt)
            receipt_identity = customer_receipt.get("deployment_identity")
            if isinstance(receipt_identity, dict):
                normalized_receipt_identity, receipt_identity_failures = normalize_deployment_identity(
                    receipt_identity,
                    label="customer execution receipt deployment_identity",
                )
                if receipt_identity_failures:
                    failures.extend([f"customer-execution: {failure}" for failure in receipt_identity_failures[:4]])
                receipt_identity = normalized_receipt_identity
                if customer_execution_deployment_identity is not None and receipt_identity != customer_execution_deployment_identity:
                    failures.append("customer execution receipt deployment identity 与 customer execution chain 不一致")
                customer_execution_deployment_identity = receipt_identity
            if bundle is not None and "customer_execution_deployment_identity" in bundle_artifacts:
                if bundle_artifacts.get("customer_execution_deployment_identity") != receipt_identity:
                    failures.append("bundle customer_execution_deployment_identity 与当前 customer execution receipt 不一致")
            receipt_valid, receipt_failures = verify_customer_execution_receipt(
                customer_receipt,
                target=target,
                expected_release_batch_id=release_batch_id,
                expected_tenant_id=tenant_id,
                required_checks=required_customer_checks,
                expected_evidence_hashes=intake_evidence_hashes if bind_intake_evidence else None,
                expected_runner_summary_hash=customer_runner_summary_hash,
                require_runner_summary_binding=customer_runner_summary_hash is not None,
                require_declared_scope=target == "production",
                trusted_directory=trusted_directory,
                require_trusted_signature=trusted_directory is not None,
                expected_deployment_identity=(
                    deployment_identity if target == "production" or customer_receipt.get("deployment_identity") is not None else None
                ),
                now=current,
                max_age_hours=max_age_hours,
            )
            if not receipt_valid:
                failures.extend([f"customer-execution: {failure}" for failure in receipt_failures[:10]])
            if customer_chain_latest_hash is not None and customer_chain_latest_hash != receipt_hash(customer_receipt):
                failures.append("customer execution chain latest receipt hash 与当前 receipt 不一致")

    customer_rehearsal_verification_hash = None
    if customer_rehearsal_verification_path is not None:
        rehearsal, rehearsal_error = _load(customer_rehearsal_verification_path, "customer rehearsal verification")
        if rehearsal_error:
            failures.append(rehearsal_error)
        elif rehearsal is not None:
            customer_rehearsal_verification_hash = json_hash(rehearsal)
            if target != "production":
                failures.append("customer rehearsal verification 只能用于 production reconciliation")
            rehearsal_valid, rehearsal_failures = verify_customer_rehearsal_report(
                rehearsal,
                expected_release_batch_id=release_batch_id,
                expected_tenant_id=tenant_id,
                expected_trust_directory_hash=trusted_directory.get("directory_hash") if trusted_directory else None,
                now=current,
                max_age_hours=max_age_hours,
            )
            if not rehearsal_valid:
                failures.extend([f"customer-rehearsal: {failure}" for failure in rehearsal_failures[:10]])

    customer_acceptance_sla_policy_hash = None
    if customer_acceptance_sla_policy_path is not None:
        sla_policy, sla_policy_error = _load(customer_acceptance_sla_policy_path, "customer acceptance SLA policy")
        if sla_policy_error:
            failures.append(sla_policy_error)
        elif sla_policy is not None:
            customer_acceptance_sla_policy_hash = json_hash(sla_policy)
            sla_policy_valid, sla_policy_failures = verify_acceptance_sla_policy(
                sla_policy,
                target=target,
                tenant_id=tenant_id,
                now=current,
            )
            if not sla_policy_valid:
                failures.extend([f"customer-acceptance-sla-policy: {failure}" for failure in sla_policy_failures[:10]])

    if custody_path is not None:
        custody = _load(custody_path, "custody manifest")[0]
        if custody is not None:
            if target == "production":
                # Match the inputs available when the bundle was assembled;
                # self-referential custody/bundle/archive and separately
                # verified trust/acceptance material are not custody inputs.
                custody_paths = {
                    kind: path for kind, path in artifact_specs.items() if kind in RELEASE_CUSTODY_ARTIFACT_KINDS
                }
            else:
                custody_paths = {kind: path for kind, path in artifact_specs.items() if kind != "archive"}
            custody_passed, custody_failures = verify_custody_manifest(
                custody,
                artifact_paths=custody_paths,
                require_complete_artifacts=target == "production",
                target=target,
                expected_batch_id=release_batch_id,
                expected_execution_id=effective_execution_id,
                expected_deployment_identity=deployment_identity,
                now=current,
                max_age_hours=max_age_hours,
            )
            if not custody_passed:
                failures.extend([f"custody: {failure}" for failure in custody_failures[:10]])

    customer_acceptance_hash = None
    if acceptance_path is not None:
        acceptance_for_review, acceptance_for_review_error = _load(acceptance_path, "客户联演验收记录")
        if acceptance_for_review_error:
            failures.append(acceptance_for_review_error)
        elif acceptance_for_review is not None:
            customer_acceptance_hash = json_hash(acceptance_for_review)

    runtime_identity_hash = None
    if runtime_identity_observation_path is not None:
        runtime_identity_hash = artifact_results.get("runtime-identity", {}).get("hash")
        runtime_commit = readiness.get("expected_commit_sha") if readiness is not None else None
        if deployment_identity is not None:
            runtime_commit = deployment_identity["commit_sha"]
        runtime_valid, runtime_failures = verify_runtime_observation(
            runtime_identity_observation_path, trusted_directory=trusted_directory,
            expected_tenant_id=tenant_id, expected_release_batch_id=release_batch_id,
            expected_commit_sha=runtime_commit, expected_deployment_identity=deployment_identity,
            now=current, max_age_hours=max_age_hours, expected_artifact_hash=runtime_identity_hash,
        )
        if not runtime_valid:
            failures.extend([f"runtime-identity: {failure}" for failure in runtime_failures])
    review_hash = None
    if review_receipt_path is not None:
        review, review_error = _load(review_receipt_path, "复核回执")
        if review_error:
            failures.append(review_error)
        elif readiness is not None and review is not None:
            review_hash = json_hash(review)
            review_valid, review_failures = verify_receipt(
                review,
                readiness,
                target=target,
                now=current,
                max_age_hours=max_age_hours,
                require_approval=target == "production",
                runtime_identity_observation_hash=runtime_identity_hash,
                reject_unbound_runtime_hash=True,
                customer_execution_receipt_hash=customer_execution_receipt_hash,
                customer_execution_chain_hash=customer_execution_chain_hash,
                customer_execution_scope_hash=customer_execution_scope_hash if target == "production" else None,
                reject_unbound_customer_execution=True,
                customer_runner_summary_hash=customer_runner_summary_hash,
                reject_unbound_customer_runner_summary=customer_runner_summary_hash is not None,
                customer_rehearsal_verification_hash=customer_rehearsal_verification_hash,
                reject_unbound_customer_rehearsal=True,
                customer_acceptance_sla_policy_hash=customer_acceptance_sla_policy_hash,
                reject_unbound_customer_sla_policy=True,
                customer_acceptance_hash=customer_acceptance_hash,
                reject_unbound_customer_acceptance=bool(acceptance_path),
                customer_evidence_hashes=intake_evidence_hashes if bind_intake_evidence else None,
                reject_unbound_customer_evidence=bind_intake_evidence,
                release_event_log_hash=release_event_log_hash,
                reject_unbound_release_event_log=release_event_log_hash is not None,
            )
            if not review_valid:
                failures.extend([f"review: {failure}" for failure in review_failures[:10]])

    if target == "production" and preflight is not None:
        failures.extend(preflight_review_binding_failures(preflight, review_hash=review_hash))

    if acceptance_path is not None:
        acceptance, acceptance_error = _load(acceptance_path, "客户联演验收记录")
        if acceptance_error:
            failures.append(acceptance_error)
        elif acceptance is not None:
            expected_acceptance_artifacts = {
                ("release-archive" if kind == "archive" else canonical_archive_kind(kind)): result["hash"]
                for kind, result in artifact_results.items()
                if kind != "customer-acceptance" and isinstance(result.get("hash"), str)
            }
            expected_acceptance_hashes = {
                kind: digest
                for kind, digest in expected_acceptance_artifacts.items()
                if kind in (acceptance.get("artifact_hashes") or {})
            }
            if target == "production" and customer_rehearsal_verification_hash is not None:
                expected_acceptance_hashes["customer-rehearsal-verification"] = customer_rehearsal_verification_hash
            acceptance_valid, acceptance_failures = verify_acceptance(
                acceptance,
                target=target,
                release_id=release_id,
                release_batch_id=release_batch_id,
                tenant_id=tenant_id,
                expected_artifact_hashes=expected_acceptance_hashes,
                expected_customer_execution_scope_hash=customer_execution_scope_hash if target == "production" else None,
                expected_customer_acceptance_sla_policy_hash=customer_acceptance_sla_policy_hash,
                expected_deployment_identity=deployment_identity,
                now=current,
                require_accepted=target == "production",
                reject_unexpected_artifacts=True,
            )
            if not acceptance_valid:
                failures.extend([f"customer-acceptance: {failure}" for failure in acceptance_failures[:10]])

    report: dict[str, Any] = {
        "reconciliation_version": RECONCILIATION_VERSION,
        "evidence_max_age_hours": max_age_hours,
        "generated_at": current.isoformat().replace("+00:00", "Z"),
        "target": target,
        "status": "passed" if not failures else "blocked",
        "failures": failures,
        "release_id": release_id,
        "release_batch_id": release_batch_id,
        "execution_id": effective_execution_id,
        "tenant_id": tenant_id,
        "artifacts": artifact_results,
        "note": "仅复核已提供 artifact 的时效、hash、批次、租户和绑定关系，不证明客户外部依赖真实执行。",
    }
    report["reconciliation_hash"] = json_hash(report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="对账 release bundle、archive、custody 和客户执行 artifact")
    parser.add_argument("--target", choices=("pilot", "production"), default="pilot")
    parser.add_argument("--bundle-verification", type=Path, required=True)
    parser.add_argument("--readiness-report", type=Path, required=True)
    parser.add_argument("--preflight-report", type=Path)
    parser.add_argument("--runtime-identity-observation", type=Path)
    parser.add_argument("--intake-manifest", type=Path)
    parser.add_argument("--trust-directory", type=Path)
    parser.add_argument("--evidence-dir", type=Path, help="可选客户 evidence envelope 目录，用于完整复核 intake manifest")
    parser.add_argument("--postgres-evidence", type=Path)
    parser.add_argument("--archive-manifest", type=Path)
    parser.add_argument("--custody-manifest", type=Path)
    parser.add_argument("--review-receipt", type=Path)
    parser.add_argument("--release-event-log", type=Path)
    parser.add_argument("--customer-execution-receipt", type=Path)
    parser.add_argument("--customer-execution-chain", type=Path)
    parser.add_argument("--customer-runner-summary", type=Path)
    parser.add_argument("--customer-rehearsal-verification", type=Path)
    parser.add_argument("--customer-acceptance-sla-policy", type=Path)
    parser.add_argument("--customer-acceptance", type=Path, help="可选客户联演验收记录")
    parser.add_argument("--tenant-id")
    parser.add_argument("--release-batch-id")
    parser.add_argument("--execution-id", help="可选客户执行批次标识；与 bundle/manifest/runner summary 绑定")
    parser.add_argument("--expected-trust-directory-hash")
    parser.add_argument("--require-signed-preflight", action="store_true", help="要求 preflight 通过受信 Ed25519 签名校验")
    parser.add_argument("--require-intake-trusted-signature", action="store_true", help="要求 intake envelope 通过受信 Ed25519 签名目录")
    parser.add_argument("--require-intake-evidence-binding", action="store_true", help="要求 customer execution receipt/chain 的 evidence_hash 绑定 intake envelope")
    parser.add_argument("--require-event-lifecycle", action="store_true", help="要求 release event log 遵循 published/rollback/revoke 生命周期")
    parser.add_argument("--max-age-hours", type=parse_evidence_age_hours, default=DEFAULT_DELIVERY_MAX_AGE_HOURS, help="证据有效期（1–168 小时）")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    try:
        report = reconcile_release_evidence(
            target=args.target,
            bundle_path=args.bundle_verification,
            readiness_path=args.readiness_report,
            preflight_path=args.preflight_report,
            runtime_identity_observation_path=args.runtime_identity_observation,
            intake_manifest_path=args.intake_manifest,
            trust_directory_path=args.trust_directory,
            evidence_dir=args.evidence_dir,
            postgres_evidence_path=args.postgres_evidence,
            archive_path=args.archive_manifest,
            custody_path=args.custody_manifest,
            review_receipt_path=args.review_receipt,
            release_event_log_path=args.release_event_log,
            customer_execution_receipt_path=args.customer_execution_receipt,
            customer_execution_chain_path=args.customer_execution_chain,
            customer_runner_summary_path=args.customer_runner_summary,
            customer_rehearsal_verification_path=args.customer_rehearsal_verification,
            customer_acceptance_sla_policy_path=args.customer_acceptance_sla_policy,
            acceptance_path=args.customer_acceptance,
            expected_tenant_id=args.tenant_id,
            expected_release_batch_id=args.release_batch_id,
            expected_execution_id=args.execution_id,
            expected_trust_directory_hash=args.expected_trust_directory_hash,
            require_signed_preflight=args.require_signed_preflight,
            require_intake_trusted_signature=True if args.require_intake_trusted_signature else None,
            require_intake_evidence_binding=True if args.require_intake_evidence_binding else None,
            require_event_lifecycle=True if args.require_event_lifecycle else None,
            max_age_hours=args.max_age_hours,
        )
        rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.write_text(rendered, encoding="utf-8")
        else:
            print(rendered, end="")
        return 0 if not args.strict or report["status"] == "passed" else 1
    except (OSError, ValueError) as exc:
        print(json.dumps({"reconciliation_version": RECONCILIATION_VERSION, "status": "invalid", "failures": [str(exc)]}, ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
