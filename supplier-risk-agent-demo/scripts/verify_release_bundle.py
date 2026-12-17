"""Build an offline cross-artifact release evidence verification report."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from backend.evidence_signing_trust import load_trust_directory
from scripts.evidence_envelope import canonical_json, read_evidence_json
from scripts.intake_customer_evidence import readiness_intake_binding_error, validate_intake_manifest
from scripts.pilot_release_gate import evaluate_report
from scripts.release_evidence_age import DEFAULT_DELIVERY_MAX_AGE_HOURS, bounded_evidence_age, parse_evidence_age_hours
from scripts.release_review_receipt import json_artifact_hash, verify_receipt
from scripts.runtime_identity_evidence import verify_runtime_observation
from scripts.customer_artifact_custody import RELEASE_CUSTODY_ARTIFACT_KINDS, verify_custody_manifest
from scripts.release_event_log import verify_release_event_log
from scripts.customer_execution_receipt import normalize_deployment_identity, receipt_hash, verify_customer_execution_receipt
from scripts.deployment_identity import report_deployment_identity as _deployment_identity
from scripts.customer_execution_chain import execution_scope_hash, verify_execution_chain
from scripts.customer_evidence_runner import verify_runner_summary
from scripts.customer_pilot_preflight import (
    final_preflight_check_failures, non_customer_evidence_reason, preflight_intake_binding_failures, preflight_readiness_binding_failures,
    preflight_review_binding_failures, preflight_trust_binding_failures, verify_preflight_report,
)
from scripts.customer_acceptance_sla_policy import verify_policy as verify_acceptance_sla_policy
from scripts.verify_customer_rehearsal import verify_customer_rehearsal_report
from scripts.postgres_release_binding import POSTGRES_EVIDENCE_FILE, verify_postgres_binding


BUNDLE_VERSION = "release-evidence-bundle-verification-v1"
_BATCH_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_IDENTITY_KEYS = ("image_digest", "commit_sha", "migration_head")


def json_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _intake_evidence_hashes(manifest: dict[str, Any] | None) -> dict[str, str]:
    """Map execution check keys to accepted intake envelope hashes."""
    if not isinstance(manifest, dict) or not isinstance(manifest.get("entries"), list):
        return {}
    mapping: dict[str, str] = {}
    for entry in manifest["entries"]:
        if not isinstance(entry, dict) or entry.get("status") != "accepted":
            continue
        kind = entry.get("kind")
        envelope_hash = entry.get("envelope_hash")
        check_key = (
            "backup_restore" if kind == "backup"
            else "oidc" if kind == "oidc"
            else "workspace_smoke" if kind == "workspace"
            else None
        )
        if check_key and isinstance(envelope_hash, str) and re.fullmatch(r"[0-9a-f]{64}", envelope_hash):
            mapping[check_key] = envelope_hash
    return mapping


def _load_json(path: Path, label: str) -> tuple[dict[str, Any] | None, str | None]:
    try:
        payload = read_evidence_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"{label} 无法读取：{type(exc).__name__}"
    if not isinstance(payload, dict):
        return None, f"{label} 必须是 JSON 对象"
    return payload, None


def _intake_payload(evidence_dir: Path, filename: str) -> dict[str, Any] | None:
    """Read a structured payload only for an internal cross-artifact comparison."""
    try:
        envelope = read_evidence_json((evidence_dir / filename).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    payload = envelope.get("payload") if isinstance(envelope, dict) else None
    return payload if isinstance(payload, dict) else None


def _verify_preflight(
    preflight: dict[str, Any],
    target: str,
    *,
    now: datetime,
    max_age_hours: int,
    trusted_directory: dict[str, Any] | None = None,
    require_signed: bool = False,
    expected_tenant_id: str | None = None,
) -> list[str]:
    failures: list[str] = []
    valid, integrity_failures = verify_preflight_report(
        preflight,
        target=target,
        expected_tenant_id=expected_tenant_id,
        trusted_directory=trusted_directory,
        require_trusted_signature=require_signed,
        now=now,
        max_age_hours=max_age_hours,
    )
    if not valid:
        failures.extend(integrity_failures)
    if preflight.get("target") != target:
        failures.append("preflight target 与发布目标不一致")
    # Local diagnostics deliberately carry this marker so they cannot be
    # promoted into a release bundle by merely changing their status/hash.
    if non_customer_evidence_reason(preflight):
        failures.append("preflight 明确标记为非客户 evidence，不能进入 release bundle")
    if preflight.get("status") != "ready":
        failures.append(f"preflight status={preflight.get('status')!r}; expected 'ready'")
    failures.extend(final_preflight_check_failures(preflight))
    return failures


def build_bundle_verification(
    *,
    target: str,
    expected_release_id: str | None = None,
    readiness_report_path: Path,
    preflight_report_path: Path,
    evidence_dir: Path,
    intake_manifest_path: Path,
    trust_directory_path: Path | None = None,
    expected_trust_directory_hash: str | None = None,
    review_receipt_path: Path | None = None,
    require_independent_review: bool | None = None,
    runtime_identity_observation_path: Path | None = None,
    custody_manifest_path: Path | None = None,
    release_event_log_path: Path | None = None,
    customer_execution_receipt_path: Path | None = None,
    customer_execution_chain_path: Path | None = None,
    customer_runner_summary_path: Path | None = None,
    customer_rehearsal_verification_path: Path | None = None,
    customer_acceptance_sla_policy_path: Path | None = None,
    required_customer_checks: set[str] | frozenset[str] | None = None,
    require_signed_preflight: bool = False,
    require_intake_trusted_signature: bool | None = None,
    require_intake_evidence_binding: bool | None = None,
    require_event_lifecycle: bool | None = None,
    expected_tenant_id: str | None = None,
    now: datetime | None = None,
    max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS,
    postgres_evidence_path: Path | None = None,
) -> dict[str, Any]:
    max_age_hours = bounded_evidence_age(max_age_hours)
    current = now or datetime.now(timezone.utc)
    failures: list[str] = []
    bind_intake_evidence = target == "production" if require_intake_evidence_binding is None else require_intake_evidence_binding
    require_intake_signature = target == "production" if require_intake_trusted_signature is None else require_intake_trusted_signature
    require_event_lifecycle_check = target == "production" if require_event_lifecycle is None else require_event_lifecycle
    required_customer_check_set = (set(required_customer_checks or ()))
    if target == "pilot":
        required_customer_check_set.update({"oidc", "workspace_smoke"})
    else:
        required_customer_check_set.update({"oidc", "database", "backup_restore", "workspace_smoke"})
    unknown_customer_checks = required_customer_check_set - {"oidc", "database", "backup_restore", "workspace_smoke", "runtime_identity", "object_storage"}
    if unknown_customer_checks:
        failures.append("required customer check 未知：" + ",".join(sorted(unknown_customer_checks)))
    # Production evidence is not complete until the customer runner has
    # attested the required checks. Previously this guard only ran when the
    # caller supplied an additional check, allowing a production bundle to
    # proceed with intake envelopes but no execution receipt/chain at all.
    if (target == "production" or required_customer_checks) and not customer_execution_receipt_path and not customer_execution_chain_path:
        failures.append(
            "production bundle 必须提供 customer execution receipt 或 chain"
            if target == "production"
            else "显式追加 customer check 时必须提供 customer execution receipt 或 chain"
        )
    if expected_tenant_id is not None:
        expected_tenant_id = expected_tenant_id.strip()
        if not _BATCH_REFERENCE.fullmatch(expected_tenant_id):
            failures.append("expected tenant_id 格式无效")
    readiness, error = _load_json(readiness_report_path, "readiness 报告")
    if error:
        failures.append(error)
    if readiness is not None:
        max_age_hours = bounded_evidence_age(max_age_hours, readiness.get("evidence_max_age_hours"))
    preflight, error = _load_json(preflight_report_path, "preflight 报告")
    if error:
        failures.append(error)
    if preflight is not None:
        max_age_hours = bounded_evidence_age(max_age_hours, preflight.get("evidence_max_age_hours"))
    manifest, error = _load_json(intake_manifest_path, "intake manifest")
    if error:
        failures.append(error)

    # Even when a caller does not pass an external tenant anchor (for example
    # an offline CI invocation), the three release-bound artifacts must not
    # silently describe different tenants. An authenticated API caller still
    # supplies expected_tenant_id and receives the stricter per-artifact
    # checks below.
    declared_tenants = {
        label: value
        for label, value in (
            ("readiness", readiness.get("tenant_id") if isinstance(readiness, dict) else None),
            ("preflight", preflight.get("tenant_id") if isinstance(preflight, dict) else None),
            ("intake", manifest.get("tenant_id") if isinstance(manifest, dict) else None),
        )
        if isinstance(value, str) and value.strip()
    }
    if len(set(declared_tenants.values())) > 1:
        failures.append("readiness、preflight 与 intake manifest tenant_id 不一致")
    readiness_batch = readiness.get("release_batch_id") if isinstance(readiness, dict) else None
    preflight_batch = preflight.get("release_batch_id") if isinstance(preflight, dict) else None
    expected_intake_batch = readiness_batch if isinstance(readiness_batch, str) else preflight_batch if isinstance(preflight_batch, str) else None
    directory = None
    if target == "production" and not (expected_trust_directory_hash or "").strip():
        failures.append("production bundle 缺少独立确认的受信目录 SHA-256")
    elif trust_directory_path:
        try:
            directory = load_trust_directory(trust_directory_path, expected_trust_directory_hash)
        except ValueError:
            failures.append("受信签名目录校验失败")
    elif expected_trust_directory_hash:
        failures.append("提供了受信目录哈希但未提供受信签名目录")
    elif target == "production":
        failures.append("production bundle 缺少受信签名目录")

    manifest_hash = None
    intake_evidence_hashes: dict[str, str] = {}
    intake_execution_id = None
    if manifest is not None:
        valid_manifest, manifest_failures = validate_intake_manifest(
            manifest,
            evidence_dir,
            target=target,
            now=current,
            max_age_hours=max_age_hours,
            expected_tenant_id=expected_tenant_id,
            expected_release_batch_id=expected_intake_batch,
            trusted_directory=directory,
            require_trusted_signature=require_intake_signature,
        )
        if not valid_manifest:
            failures.extend([f"intake: {failure}" for failure in manifest_failures[:8]])
        else:
            intake_execution_id = manifest.get("execution_id")
            if readiness is not None and (binding_error := readiness_intake_binding_error(readiness, manifest)):
                failures.append(binding_error)
        manifest_hash = manifest.get("manifest_hash")
        intake_evidence_hashes = _intake_evidence_hashes(manifest)
        if target == "production" and manifest.get("execution_id") is None:
            failures.append("production bundle 的 intake manifest 缺少 execution_id")
        if manifest.get("status") != "accepted" and target == "production":
            failures.append("production bundle 的 intake manifest 必须为 accepted")

    readiness_hash = None
    postgres_envelope_hash = None
    if readiness is not None:
        postgres_envelope_hash, postgres_error = verify_postgres_binding(
            readiness, evidence_dir, now=current, trusted_directory=directory, max_age_hours=max_age_hours,
            postgres_evidence_path=postgres_evidence_path)
        if postgres_error:
            failures.append(postgres_error)
        readiness_hash = json_hash(readiness)
        if expected_tenant_id is not None and readiness.get("tenant_id") != expected_tenant_id:
            failures.append("readiness tenant_id 与当前租户不一致")
        directory_id = directory.get("directory_id") if directory else None
        passed, readiness_failures = evaluate_report(
            readiness,
            target=target,
            now=current,
            max_age_hours=max_age_hours,
            require_signatures=directory is not None,
            trusted_directory_id=directory_id,
            require_intake_manifest=True,
        )
        if not passed:
            failures.extend([f"readiness: {failure}" for failure in readiness_failures[:10]])
        if manifest_hash and (readiness.get("intake") or {}).get("manifest_hash") != manifest_hash:
            failures.append("readiness intake manifest hash 与实际 manifest 不一致")

    preflight_hash = None
    if preflight is not None:
        if target == "production" and directory is not None:
            failures.extend(preflight_trust_binding_failures(preflight, directory_hash=directory["directory_hash"]))
        failures.extend(preflight_readiness_binding_failures(preflight, readiness))
        preflight_hash = json_hash(preflight)
        failures.extend(preflight_intake_binding_failures(
            preflight, manifest_hash=manifest_hash,
            execution_id=manifest.get("execution_id") if manifest is not None else None,
        ))
        failures.extend(
            [
                f"preflight: {failure}"
                for failure in _verify_preflight(
                    preflight,
                    target,
                    now=current,
                    max_age_hours=max_age_hours,
                    trusted_directory=directory,
                    require_signed=target == "production" or require_signed_preflight,
                    expected_tenant_id=expected_tenant_id,
                )
            ]
        )

    readiness_identity, readiness_identity_failures = _deployment_identity(readiness, "readiness", required=target == "production")
    preflight_identity, preflight_identity_failures = _deployment_identity(preflight, "preflight", required=target == "production")
    failures.extend(readiness_identity_failures)
    failures.extend(preflight_identity_failures)
    deployment_identity = readiness_identity or preflight_identity
    if readiness_identity is not None and preflight_identity is not None:
        for key in _IDENTITY_KEYS:
            if readiness_identity[key] != preflight_identity[key]:
                failures.append(f"readiness 与 preflight deployment identity {key} 不一致")
    if deployment_identity is not None:
        expected_commit = readiness.get("expected_commit_sha") if isinstance(readiness, dict) else None
        if isinstance(expected_commit, str) and expected_commit and deployment_identity["commit_sha"] != expected_commit:
            failures.append("readiness expected_commit_sha 与 deployment identity commit_sha 不一致")
        manifest_commit = manifest.get("commit_sha") if isinstance(manifest, dict) else None
        if isinstance(manifest_commit, str) and manifest_commit and deployment_identity["commit_sha"] != manifest_commit:
            failures.append("intake manifest commit_sha 与 deployment identity commit_sha 不一致")
        backup_payload = _intake_payload(evidence_dir, "backup-restore.json")
        restore_observation = backup_payload.get("restore_observation") if isinstance(backup_payload, dict) else None
        backup_migration_head = restore_observation.get("migration_head") if isinstance(restore_observation, dict) else None
        if isinstance(backup_migration_head, str) and backup_migration_head != deployment_identity["migration_head"]:
            failures.append("backup restore migration_head 与 deployment identity migration_head 不一致")

    release_batch_id = None
    if target == "production" or readiness_batch is not None or preflight_batch is not None:
        if not isinstance(readiness_batch, str) or not _BATCH_REFERENCE.fullmatch(readiness_batch):
            failures.append("readiness release_batch_id 缺失或格式无效")
        if not isinstance(preflight_batch, str) or not _BATCH_REFERENCE.fullmatch(preflight_batch):
            failures.append("preflight release_batch_id 缺失或格式无效")
        if isinstance(readiness_batch, str) and isinstance(preflight_batch, str) and readiness_batch != preflight_batch:
            failures.append("readiness 与 preflight release_batch_id 不一致")
        if isinstance(readiness_batch, str) and isinstance(preflight_batch, str) and readiness_batch == preflight_batch:
            release_batch_id = readiness_batch

    require_review = target == "production" or require_independent_review is True
    review_hash = None
    runtime_identity_observation_hash = None
    if runtime_identity_observation_path:
        runtime_commit = readiness.get("expected_commit_sha") if readiness is not None else None
        if deployment_identity is not None:
            runtime_commit = deployment_identity["commit_sha"]
        try:
            runtime_hash = json_artifact_hash(runtime_identity_observation_path)
        except ValueError as exc:
            failures.append(str(exc))
        else:
            runtime_valid, runtime_failures = verify_runtime_observation(
                runtime_identity_observation_path, trusted_directory=directory,
                expected_tenant_id=expected_tenant_id, expected_release_batch_id=release_batch_id,
                expected_commit_sha=runtime_commit, expected_deployment_identity=deployment_identity,
                now=current, max_age_hours=max_age_hours, expected_artifact_hash=runtime_hash,
            )
            if runtime_valid:
                runtime_identity_observation_hash = runtime_hash
            else:
                failures.extend(f"runtime-identity: {failure}" for failure in runtime_failures)

    release_event_log_hash = None
    if release_event_log_path:
        try:
            event_log, event_error = _load_json(release_event_log_path, "release event log")
            if event_error:
                failures.append(event_error)
            elif event_log is not None:
                release_event_log_hash = json_hash(event_log)
                event_valid, event_failures = verify_release_event_log(
                    event_log,
                    target=target,
                    expected_release_id=expected_release_id,
                    expected_batch_id=release_batch_id,
                    expected_tenant_id=expected_tenant_id,
                    trusted_directory=directory,
                    require_lifecycle=require_event_lifecycle_check,
                    now=current,
                    max_age_hours=max_age_hours,
                )
                if not event_valid:
                    failures.extend([f"event-log: {failure}" for failure in event_failures[:10]])
        except ValueError as exc:
            failures.append(str(exc))

    customer_execution_receipt_hash = None
    customer_execution_chain_hash = None
    customer_execution_scope_hash = None
    customer_execution_deployment_identity: dict[str, str] | None = None
    customer_runner_summary_hash = None
    customer_runner_execution_id = None
    customer_runner_config_hash = None
    customer_rehearsal_verification_hash = None
    customer_acceptance_sla_policy_hash = None
    customer_chain_latest_hash = None
    if customer_runner_summary_path:
        runner_summary, runner_error = _load_json(customer_runner_summary_path, "customer runner summary")
        if runner_error:
            failures.append(runner_error)
        elif runner_summary is not None:
            summary_tenant = expected_tenant_id or (manifest.get("tenant_id") if isinstance(manifest, dict) else None)
            summary_commit = (manifest.get("commit_sha") if isinstance(manifest, dict) else None) or (
                readiness_identity.get("commit_sha") if readiness_identity is not None else None
            )
            if not isinstance(summary_tenant, str) or not isinstance(summary_commit, str) or not isinstance(release_batch_id, str):
                failures.append("customer runner summary 缺少可绑定的 tenant_id、commit_sha 或 release_batch_id")
            else:
                summary_valid, summary_failures = verify_runner_summary(
                    runner_summary,
                    expected_target=target,
                    expected_tenant_id=summary_tenant,
                    expected_release_batch_id=release_batch_id,
                    expected_commit_sha=summary_commit,
                    expected_manifest_hash=manifest_hash,
                    expected_manifest_generated_at=manifest.get("generated_at") if isinstance(manifest, dict) else None,
                    expected_execution_id=manifest.get("execution_id") if isinstance(manifest, dict) else None,
                    expected_adapter_kinds={
                        entry["kind"] for entry in manifest.get("entries", [])
                        if isinstance(entry, dict) and entry.get("status") == "accepted"
                    },
                )
                if not summary_valid:
                    failures.extend([f"customer-runner-summary: {failure}" for failure in summary_failures[:10]])
            customer_runner_summary_hash = json_hash(runner_summary)
            customer_runner_execution_id = runner_summary.get("execution_id")
            customer_runner_config_hash = runner_summary.get("config_hash")
            preflight_execution_id = preflight.get("execution_id") if isinstance(preflight, dict) else None
            if preflight_execution_id is not None and preflight_execution_id != customer_runner_execution_id:
                failures.append("preflight execution_id 与 customer runner summary 不一致")
    if customer_execution_chain_path:
        customer_chain, chain_error = _load_json(customer_execution_chain_path, "customer execution chain")
        if chain_error:
            failures.append(chain_error)
        elif customer_chain is not None:
            customer_execution_chain_hash = json_hash(customer_chain)
            customer_execution_scope_hash = execution_scope_hash(customer_chain)
            chain_identity = customer_chain.get("deployment_identity")
            if chain_identity is not None:
                customer_execution_deployment_identity, chain_identity_failures = normalize_deployment_identity(
                    chain_identity,
                    label="customer execution chain deployment_identity",
                )
                failures.extend([f"customer-execution-chain: {failure}" for failure in chain_identity_failures[:4]])
            chain_passed, chain_failures = verify_execution_chain(
                customer_chain,
                target=target,
                expected_release_batch_id=release_batch_id,
                expected_tenant_id=expected_tenant_id,
                required_checks=required_customer_check_set,
                expected_evidence_hashes=intake_evidence_hashes if bind_intake_evidence else None,
                expected_runner_summary_hash=customer_runner_summary_hash,
                require_declared_scope=target == "production",
                trusted_directory=directory,
                require_trusted_signature=directory is not None,
                expected_deployment_identity=(
                    deployment_identity if target == "production" or customer_chain.get("deployment_identity") is not None else None
                ),
                now=current,
                max_age_hours=max_age_hours,
            )
            if not chain_passed:
                failures.extend([f"customer-execution-chain: {failure}" for failure in chain_failures[:10]])
            customer_chain_latest_hash = customer_chain.get("latest_receipt_hash")
            if directory is not None and not customer_execution_receipt_path:
                failures.append("受信签名目录启用时，customer execution chain 必须同时提供最新 receipt 以复核签名")
            if bind_intake_evidence and not customer_execution_receipt_path:
                failures.append("启用 intake evidence binding 时，customer execution chain 必须同时提供最新 receipt")
    if customer_execution_receipt_path:
        customer_receipt, customer_error = _load_json(customer_execution_receipt_path, "customer execution receipt")
        if customer_error:
            failures.append(customer_error)
        elif customer_receipt is not None:
            customer_execution_receipt_hash = json_hash(customer_receipt)
            receipt_identity = customer_receipt.get("deployment_identity")
            normalized_receipt_identity: dict[str, str] | None = None
            if receipt_identity is not None:
                normalized_receipt_identity, receipt_identity_failures = normalize_deployment_identity(
                    receipt_identity,
                    label="customer execution receipt deployment_identity",
                )
                failures.extend([f"customer-execution: {failure}" for failure in receipt_identity_failures[:4]])
            if normalized_receipt_identity is not None:
                if customer_execution_deployment_identity is not None and normalized_receipt_identity != customer_execution_deployment_identity:
                    failures.append("customer execution receipt deployment identity 与 customer execution chain 不一致")
                customer_execution_deployment_identity = normalized_receipt_identity
            if release_batch_id is None and customer_receipt.get("release_batch_id") is not None:
                failures.append("customer execution receipt 声明了 release_batch_id，但 readiness/preflight 未声明")
            if expected_tenant_id is None and customer_receipt.get("tenant_id") is not None:
                failures.append("customer execution receipt 声明了 tenant_id，但 bundle 未启用租户校验")
            receipt_passed, receipt_failures = verify_customer_execution_receipt(
                customer_receipt,
                target=target,
                expected_release_batch_id=release_batch_id,
                expected_tenant_id=expected_tenant_id,
                required_checks=required_customer_check_set,
                expected_evidence_hashes=intake_evidence_hashes if bind_intake_evidence else None,
                expected_runner_summary_hash=customer_runner_summary_hash,
                require_runner_summary_binding=customer_runner_summary_hash is not None,
                require_declared_scope=target == "production",
                now=current,
                max_age_hours=max_age_hours,
                trusted_directory=directory,
                require_trusted_signature=directory is not None,
                expected_deployment_identity=(
                    deployment_identity if target == "production" or customer_receipt.get("deployment_identity") is not None else None
                ),
            )
            if not receipt_passed:
                failures.extend([f"customer-execution: {failure}" for failure in receipt_failures[:10]])
            if customer_chain_latest_hash is not None and customer_chain_latest_hash != receipt_hash(customer_receipt):
                failures.append("customer execution chain latest receipt hash 与当前 receipt 不一致")

    if customer_rehearsal_verification_path:
        rehearsal, rehearsal_error = _load_json(customer_rehearsal_verification_path, "customer rehearsal verification")
        if rehearsal_error:
            failures.append(rehearsal_error)
        elif rehearsal is not None:
            customer_rehearsal_verification_hash = json_hash(rehearsal)
            if target != "production":
                failures.append("customer rehearsal verification 只能用于 production bundle")
            rehearsal_valid, rehearsal_failures = verify_customer_rehearsal_report(
                rehearsal,
                expected_release_batch_id=release_batch_id,
                expected_tenant_id=expected_tenant_id,
                expected_trust_directory_hash=directory.get("directory_hash") if directory else None,
                now=current,
                max_age_hours=max_age_hours,
            )
            if not rehearsal_valid:
                failures.extend([f"customer-rehearsal: {failure}" for failure in rehearsal_failures[:10]])

    if customer_acceptance_sla_policy_path:
        sla_policy, sla_policy_error = _load_json(customer_acceptance_sla_policy_path, "customer acceptance SLA policy")
        if sla_policy_error:
            failures.append(sla_policy_error)
        elif sla_policy is not None:
            customer_acceptance_sla_policy_hash = json_hash(sla_policy)
            if expected_tenant_id is None:
                failures.append("customer acceptance SLA policy 要求 bundle 显式校验 tenant_id")
            sla_policy_valid, sla_policy_failures = verify_acceptance_sla_policy(
                sla_policy,
                target=target,
                tenant_id=expected_tenant_id,
                now=current,
            )
            if not sla_policy_valid:
                failures.extend([f"customer-acceptance-sla-policy: {failure}" for failure in sla_policy_failures[:10]])

    custody_hash = None
    if custody_manifest_path:
        custody, custody_error = _load_json(custody_manifest_path, "custody manifest")
        if custody_error:
            failures.append(custody_error)
        elif custody is not None:
            custody_hash = json_hash(custody)
            custody_paths: dict[str, Path] = {
                "postgres-business": postgres_evidence_path if postgres_evidence_path is not None else evidence_dir / POSTGRES_EVIDENCE_FILE,
                "readiness": readiness_report_path,
                "preflight": preflight_report_path,
                "intake-manifest": intake_manifest_path,
            }
            if runtime_identity_observation_path:
                custody_paths["runtime-identity"] = runtime_identity_observation_path
            if review_receipt_path:
                custody_paths["review-receipt"] = review_receipt_path
            if release_event_log_path:
                custody_paths["release-event-log"] = release_event_log_path
            if customer_execution_receipt_path:
                custody_paths["customer-execution-receipt"] = customer_execution_receipt_path
            if customer_execution_chain_path:
                custody_paths["customer-execution-chain"] = customer_execution_chain_path
            if customer_runner_summary_path:
                custody_paths["customer-runner-summary"] = customer_runner_summary_path
            if customer_rehearsal_verification_path:
                custody_paths["customer-rehearsal-verification"] = customer_rehearsal_verification_path
            if customer_acceptance_sla_policy_path:
                custody_paths["customer-acceptance-sla-policy"] = customer_acceptance_sla_policy_path
            if target == "production":
                unknown_custody_kinds = sorted(set(custody_paths) - RELEASE_CUSTODY_ARTIFACT_KINDS)
                if unknown_custody_kinds:
                    failures.append(
                        "production custody artifact kind 未纳入完整集合合同：" + ",".join(unknown_custody_kinds)
                    )
            custody_passed, custody_failures = verify_custody_manifest(
                custody,
                artifact_paths=custody_paths,
                require_complete_artifacts=target == "production",
                target=target,
                expected_batch_id=release_batch_id,
                expected_execution_id=intake_execution_id or customer_runner_execution_id,
                expected_deployment_identity=deployment_identity,
                now=current,
                max_age_hours=max_age_hours,
            )
            if not custody_passed:
                failures.extend([f"custody: {failure}" for failure in custody_failures[:10]])
    if review_receipt_path:
        receipt, error = _load_json(review_receipt_path, "复核回执")
        if error:
            failures.append(error)
        elif readiness is not None:
            review_hash = json_hash(receipt)
            review_passed, review_failures = verify_receipt(
                receipt,
                readiness,
                target=target,
                now=current,
                max_age_hours=max_age_hours,
                require_approval=require_review,
                runtime_identity_observation_hash=runtime_identity_observation_hash,
                reject_unbound_runtime_hash=True,
                customer_execution_receipt_hash=customer_execution_receipt_hash,
                customer_execution_chain_hash=customer_execution_chain_hash,
                customer_execution_scope_hash=customer_execution_scope_hash if target == "production" else None,
                reject_unbound_customer_execution=True,
                customer_rehearsal_verification_hash=customer_rehearsal_verification_hash,
                reject_unbound_customer_rehearsal=True,
                customer_acceptance_sla_policy_hash=customer_acceptance_sla_policy_hash,
                reject_unbound_customer_sla_policy=True,
                customer_evidence_hashes=intake_evidence_hashes if bind_intake_evidence else None,
                reject_unbound_customer_evidence=bind_intake_evidence,
                customer_runner_summary_hash=customer_runner_summary_hash,
                reject_unbound_customer_runner_summary=customer_runner_summary_hash is not None,
                release_event_log_hash=release_event_log_hash,
                reject_unbound_release_event_log=release_event_log_hash is not None,
            )
            if not review_passed:
                failures.extend([f"review: {failure}" for failure in review_failures[:8]])
    elif require_review:
        failures.append("发布 bundle 缺少独立复核回执")
    elif runtime_identity_observation_hash:
        failures.append("runtime identity observation 已提供但缺少独立复核回执")

    if target == "production" and preflight is not None:
        failures.extend(preflight_review_binding_failures(preflight, review_hash=review_hash))
    directory_hash = directory.get("directory_hash") if directory else None
    report: dict[str, Any] = {
        "bundle_version": BUNDLE_VERSION,
        "evidence_max_age_hours": max_age_hours,
        "generated_at": current.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "target": target,
        "status": "passed" if not failures else "blocked",
        "failures": failures,
        "artifacts": {
            "deployment_identity": deployment_identity,
            "readiness_report_hash": readiness_hash,
            "postgres_business_envelope_hash": postgres_envelope_hash,
            "preflight_report_hash": preflight_hash,
            "intake_manifest_hash": manifest_hash,
            "trust_directory_hash": directory_hash,
            "review_receipt_hash": review_hash,
            "runtime_identity_observation_hash": runtime_identity_observation_hash,
            "release_event_log_hash": release_event_log_hash,
            "customer_execution_receipt_hash": customer_execution_receipt_hash,
            "customer_execution_chain_hash": customer_execution_chain_hash,
            "customer_execution_scope_hash": customer_execution_scope_hash,
            "customer_execution_deployment_identity": customer_execution_deployment_identity,
            "customer_rehearsal_verification_hash": customer_rehearsal_verification_hash,
            "customer_acceptance_sla_policy_hash": customer_acceptance_sla_policy_hash,
            "customer_evidence_hashes": intake_evidence_hashes,
            "customer_execution_required_checks": sorted(required_customer_check_set),
            "customer_runner_summary_hash": customer_runner_summary_hash,
            "customer_runner_execution_id": customer_runner_execution_id,
            "customer_runner_config_hash": customer_runner_config_hash,
            "release_batch_id": release_batch_id,
            "tenant_id": expected_tenant_id,
            "custody_manifest_hash": custody_hash,
        },
        "note": "仅绑定和复核发布 artifact，不包含原始客户 payload、凭据或文件系统路径。",
    }
    if intake_execution_id is not None:
        report["artifacts"]["customer_intake_execution_id"] = intake_execution_id
    report["verification_hash"] = json_hash(report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="离线复核 readiness/preflight/intake/信任目录/复核回执是否属于同一发布 bundle")
    parser.add_argument("--target", choices=("pilot", "production"), default="pilot")
    parser.add_argument("--release-id")
    parser.add_argument("--readiness-report", type=Path, required=True)
    parser.add_argument("--preflight-report", type=Path, required=True)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--postgres-evidence", type=Path)
    parser.add_argument("--intake-manifest", type=Path, required=True)
    parser.add_argument("--trust-directory", type=Path)
    parser.add_argument("--expected-trust-directory-hash")
    parser.add_argument("--review-receipt", type=Path)
    parser.add_argument("--require-independent-review", action="store_true")
    parser.add_argument("--runtime-identity-observation", type=Path)
    parser.add_argument("--custody-manifest", type=Path)
    parser.add_argument("--release-event-log", type=Path)
    parser.add_argument("--customer-execution-receipt", type=Path)
    parser.add_argument("--customer-execution-chain", type=Path)
    parser.add_argument("--customer-runner-summary", type=Path)
    parser.add_argument("--customer-rehearsal-verification", type=Path)
    parser.add_argument("--customer-acceptance-sla-policy", type=Path)
    parser.add_argument("--require-customer-check", action="append", default=[])
    parser.add_argument("--require-signed-preflight", action="store_true", help="要求 preflight 报告带受信 Ed25519 签名")
    parser.add_argument("--require-intake-trusted-signature", action="store_true", help="要求 intake envelope 通过受信 Ed25519 签名目录")
    parser.add_argument("--require-intake-evidence-binding", action="store_true", help="要求 customer execution receipt/chain 的 evidence_hash 绑定 intake envelope")
    parser.add_argument("--require-event-lifecycle", action="store_true", help="要求 release event log 遵循 published/rollback/revoke 生命周期")
    parser.add_argument("--tenant-id")
    parser.add_argument("--max-age-hours", type=parse_evidence_age_hours, default=DEFAULT_DELIVERY_MAX_AGE_HOURS)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    try:
        report = build_bundle_verification(
            target=args.target,
            expected_release_id=args.release_id,
            readiness_report_path=args.readiness_report,
            preflight_report_path=args.preflight_report,
            evidence_dir=args.evidence_dir,
            postgres_evidence_path=args.postgres_evidence,
            intake_manifest_path=args.intake_manifest,
            trust_directory_path=args.trust_directory,
            expected_trust_directory_hash=args.expected_trust_directory_hash,
            review_receipt_path=args.review_receipt,
            require_independent_review=True if args.require_independent_review else None,
            runtime_identity_observation_path=args.runtime_identity_observation,
            custody_manifest_path=args.custody_manifest,
            release_event_log_path=args.release_event_log,
            customer_execution_receipt_path=args.customer_execution_receipt,
            customer_execution_chain_path=args.customer_execution_chain,
            customer_runner_summary_path=args.customer_runner_summary,
            customer_rehearsal_verification_path=args.customer_rehearsal_verification,
            customer_acceptance_sla_policy_path=args.customer_acceptance_sla_policy,
            required_customer_checks=set(args.require_customer_check),
            require_signed_preflight=args.require_signed_preflight,
            require_intake_trusted_signature=True if args.require_intake_trusted_signature else None,
            require_intake_evidence_binding=True if args.require_intake_evidence_binding else None,
            require_event_lifecycle=True if args.require_event_lifecycle else None,
            expected_tenant_id=args.tenant_id,
            max_age_hours=args.max_age_hours,
        )
        rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.write_text(rendered, encoding="utf-8")
        else:
            print(rendered, end="")
        return 0 if not args.strict or report["status"] == "passed" else 1
    except (OSError, ValueError) as exc:
        print(json.dumps({"bundle_version": BUNDLE_VERSION, "status": "invalid", "failures": [str(exc)]}, ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
