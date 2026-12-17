"""Build a machine-readable pilot release readiness report.

The report is evidence-driven: missing or malformed artifacts remain
``not_run``/``invalid`` and never become a passing gate by inference.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.evidence_envelope import ENVELOPE_VERSION, _signature_body, canonical_json, read_evidence_json
from scripts.release_evidence_age import DEFAULT_DELIVERY_MAX_AGE_HOURS, bounded_evidence_age, parse_evidence_age_hours
from scripts.workspace_observation import observation_time_error
from scripts.postgres_business_evidence import execution_error as postgres_execution_error
from scripts.postgres_business_evidence import diagnostic_scenario_coverage, scenario_coverage
from scripts.postgres_execution_context import release_context_error as postgres_release_context_error
from scripts.smoke_running_workspace import _local_or_ambiguous_host
from backend.evidence_signing_trust import verify_trusted_evidence_key
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM, public_key_fingerprint, verify_signature


PROJECT_ROOT = Path(__file__).resolve().parents[1]
_OPAQUE_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_IMAGE_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")


@dataclass(frozen=True)
class EvidenceSpec:
    key: str
    label: str
    path: str
    scope: str
    pilot_required: bool = True
    production_required: bool = False


EVIDENCE_SPECS = (
    EvidenceSpec("postgres_schema", "PostgreSQL 迁移与结构门禁", "postgres-schema-report.json", "ci"),
    EvidenceSpec("postgres_business", "PostgreSQL 授信、并发、恢复与迁移执行回归", "postgres-business-regression.json", "ci"),
    EvidenceSpec("container_smoke", "Compose 启动与 API readiness", "container-readiness.json", "ci"),
    EvidenceSpec("oidc_e2e", "真实 OIDC 浏览器黄金路径", "oidc-e2e.json", "customer"),
    EvidenceSpec("workspace_smoke", "运行中租户工作区与同源代理只读验收", "workspace-smoke.json", "customer"),
    EvidenceSpec("backup_restore", "备份恢复演练", "backup-restore.json", "customer", pilot_required=False, production_required=True),
    EvidenceSpec("deployment_identity", "部署镜像、代码和迁移版本绑定", "deployment-identity.json", "ci", pilot_required=False, production_required=True),
    EvidenceSpec("runtime_identity_observation", "客户运行时部署身份只读观察", "runtime-identity-observation.json", "customer", pilot_required=False, production_required=False),
)

STRUCTURED_EVIDENCE = {
    "oidc_e2e": {
        "schema_version": "oidc-e2e-evidence-v1",
        "required_fields": ("environment", "test_run_id", "checks"),
        "required_checks": (
            "login",
            "pkce_callback",
            "token_refresh",
            "logout",
            "role_matrix",
            "tenant_isolation",
        ),
    },
    "backup_restore": {
        "schema_version": "backup-restore-evidence-v1",
        "required_fields": ("environment", "backup_reference", "restore_reference", "restore_target", "restore_observation", "checks"),
        "required_checks": (
            "backup_created",
            "checksum_verified",
            "restore_completed",
            "migration_head_verified",
            "decision_smoke",
        ),
    },
    "workspace_smoke": {
        "schema_version": "running-workspace-smoke-v1",
        "required_fields": (
            "target",
            "observed_at",
            "endpoint_host",
            "tenant_id",
            "client_id",
            "transport",
            "runtime",
            "checks",
        ),
        "required_checks": (
            "transport",
            "health",
            "auth",
            "runtime",
            "counterparties",
            "decision_contract",
        ),
    },
    "deployment_identity": {
        "schema_version": "deployment-identity-evidence-v1",
        "required_fields": ("image_digest", "commit_sha", "migration_head", "checks"),
        "required_checks": ("image_built", "commit_bound", "migration_head_bound"),
    },
    "runtime_identity_observation": {
        "schema_version": "deployment-runtime-observation-evidence-v1",
        "required_fields": ("environment", "endpoint_host", "runtime_status", "checks"),
        "required_checks": ("https_endpoint", "runtime_ready", "expected_identity"),
    },
}


def _load_envelope(
    path: Path,
    *,
    now: datetime,
    max_age: timedelta,
    trusted_directory: dict[str, Any] | None = None,
    expected_tenant_id: str | None = None,
    require_payload_tenant: bool = False,
    expected_release_batch_id: str | None = None,
    encoded: bytes | None = None,
    record_envelope_hash: bool = False,
) -> tuple[Any, dict[str, Any], str | None]:
    try:
        envelope = read_evidence_json(encoded if encoded is not None else path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, {}, f"证据无法读取：{type(exc).__name__}"
    if not isinstance(envelope, dict) or envelope.get("envelope_version") != ENVELOPE_VERSION:
        return None, {}, "证据缺少有效 evidence envelope"
    provenance = envelope.get("provenance")
    payload = envelope.get("payload")
    if not isinstance(provenance, dict) or not isinstance(payload, (dict, list)):
        return None, {}, "证据封套缺少 provenance 或 payload"
    if not provenance.get("source") or not provenance.get("commit_sha") or not provenance.get("generated_at"):
        return None, {}, "证据封套缺少 source、commit_sha 或 generated_at"
    if expected_tenant_id is not None and provenance.get("tenant_id") != expected_tenant_id:
        return None, {}, "证据 tenant_id 与当前租户不一致"
    if expected_release_batch_id is not None and provenance.get("release_batch_id") != expected_release_batch_id:
        return None, {}, "证据 release_batch_id 与当前发布批次不一致"
    if require_payload_tenant and expected_tenant_id is not None:
        if not isinstance(payload, dict) or not isinstance(payload.get("tenant_id"), str) or not _OPAQUE_REFERENCE.fullmatch(payload["tenant_id"]) or payload.get("tenant_id") != expected_tenant_id:
            return None, {}, "客户 evidence payload tenant_id 与当前租户不一致"
    try:
        generated_at = datetime.fromisoformat(str(provenance["generated_at"]).replace("Z", "+00:00"))
    except ValueError:
        return None, {}, "证据 generated_at 不是有效时间"
    if generated_at.tzinfo is None or generated_at > now + timedelta(minutes=5):
        return None, {}, "证据 generated_at 无效或来自未来"
    if now - generated_at > max_age:
        return None, {}, "证据已过期"
    expected_hash = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
    if envelope.get("payload_hash") != expected_hash:
        return None, {}, "证据 payload hash 不匹配"
    signature = envelope.get("signature")
    if trusted_directory is not None and signature is None:
        return None, {}, "证据缺少受信签名目录要求的数字签名"
    if signature is not None:
        if not isinstance(signature, dict) or signature.get("algorithm") != ED25519_SIGNATURE_ALGORITHM:
            return None, {}, "证据签名算法不受支持"
        if signature.get("body") != _signature_body(envelope):
            return None, {}, "证据签名正文不匹配"
        public_key = signature.get("public_key")
        if signature.get("public_key_fingerprint") != public_key_fingerprint(public_key):
            return None, {}, "证据签名公钥指纹不匹配"
        if not verify_signature(ED25519_SIGNATURE_ALGORITHM, signature["body"], str(signature.get("value") or ""), public_key):
            return None, {}, "证据数字签名校验失败"
        safe_signature = {
            "algorithm": ED25519_SIGNATURE_ALGORITHM,
            "key_id": signature.get("key_id"),
            "public_key_fingerprint": signature.get("public_key_fingerprint"),
        }
        if trusted_directory is not None:
            trust_result = verify_trusted_evidence_key(trusted_directory, signature, as_of=now)
            if not trust_result.get("verified"):
                return None, {}, f"证据签名未通过受信目录：{trust_result.get('reason', 'unknown')}"
            safe_signature.update({
                "trust_directory_id": trust_result["directory_id"],
                "trust_directory_hash": trust_result["directory_hash"],
                "trust_status": trust_result["status"],
                "trust_validity": trust_result["validity"],
                "trusted": True,
            })
        provenance = {**provenance, "signature": safe_signature}
    if record_envelope_hash:
        provenance = {**provenance, "envelope_hash": hashlib.sha256(canonical_json(envelope).encode("utf-8")).hexdigest()}
    return payload, provenance, None


def _status_for(spec: EvidenceSpec, payload: Any, *, now: datetime | None = None, max_age: timedelta | None = None, provenance: dict | None = None) -> tuple[str, str | None, bool]:
    if not isinstance(payload, dict):
        return "invalid", "证据必须是 JSON 对象", False
    if spec.key == "postgres_business":
        error = postgres_execution_error(payload)
        if error:
            return "failed" if payload.get("passed") is False else "invalid", error, False
        context = payload["execution_context"]
        error = postgres_release_context_error(context, now=now, max_age=max_age,
            commit_sha=provenance.get("commit_sha") if provenance is not None else context["source_after"]["observed_commit_sha"])
        if error:
            return "invalid", error, False
        return "passed", None, True
    structured = STRUCTURED_EVIDENCE.get(spec.key)
    if structured:
        # Customer contracts do not define a scope override. In particular,
        # projecting a relabelled local rehearsal must not erase its scope.
        if spec.key in {"oidc_e2e", "backup_restore", "workspace_smoke"} and "evidence_scope" in payload:
            return "invalid", "customer_evidence_scope_not_supported", False
        if payload.get("schema_version") != structured["schema_version"]:
            return "invalid", f"证据 schema_version 必须为 {structured['schema_version']}", False
        missing_fields = [field for field in structured["required_fields"] if not payload.get(field)]
        if missing_fields:
            return "invalid", f"证据缺少字段：{', '.join(missing_fields)}", False
        reference_fields = {
            "oidc_e2e": ("environment", "test_run_id"),
            "backup_restore": ("environment", "backup_reference", "restore_reference"),
        }.get(spec.key, ())
        if spec.key == "backup_restore" and "execution_id" in payload:
            reference_fields += ("execution_id",)
        for field in reference_fields:
            value = payload.get(field)
            if not isinstance(value, str) or not _OPAQUE_REFERENCE.fullmatch(value):
                label = "OIDC" if spec.key == "oidc_e2e" else "backup"
                return "invalid", f"{label} {field} 必须为安全 opaque 引用", False
        if spec.key == "backup_restore":
            restore_target = payload.get("restore_target")
            if not isinstance(restore_target, dict) or any(
                not isinstance(restore_target.get(field), str) or not _OPAQUE_REFERENCE.fullmatch(restore_target[field].strip())
                for field in ("host", "database", "schema")
            ):
                return "invalid", "restore_target 必须包含非空 host、database、schema", False
            restore_observation = payload.get("restore_observation")
            if not isinstance(restore_observation, dict) or any(
                not isinstance(restore_observation.get(field), str) or not _OPAQUE_REFERENCE.fullmatch(restore_observation[field].strip())
                for field in ("migration_head", "decision_smoke_reference")
            ):
                return "invalid", "restore_observation 必须包含非空 migration_head、decision_smoke_reference", False
        if spec.key == "workspace_smoke":
            if payload.get("read_only") is not True:
                return "invalid", "workspace smoke 必须声明 read_only=true", False
            if payload.get("target") not in {"pilot", "production"}:
                return "invalid", "workspace smoke target 必须为 pilot 或 production", False
            if payload.get("transport") != "https":
                return "invalid", "workspace smoke 必须通过 HTTPS 执行", False
            for field in ("endpoint_host", "tenant_id", "client_id"):
                value = payload.get(field)
                if not isinstance(value, str) or not _OPAQUE_REFERENCE.fullmatch(value.strip()):
                    return "invalid", f"workspace smoke {field} 无效", False
            if _local_or_ambiguous_host(payload["endpoint_host"].strip()):
                return "invalid", "workspace smoke endpoint_host 不能是本机地址", False
            time_error = observation_time_error(
                payload.get("observed_at"), now=now,
                max_age=max_age if max_age is not None else timedelta(hours=168),
                envelope_at=provenance.get("generated_at") if provenance is not None else None,
            )
            if time_error:
                return "invalid", time_error, False
            runtime = payload.get("runtime")
            if not isinstance(runtime, dict):
                return "invalid", "workspace smoke runtime 必须是 JSON 对象", False
            environment = runtime.get("environment")
            allowed_environments = {"production"} if payload["target"] == "production" else {"staging", "production"}
            if environment not in allowed_environments:
                return "invalid", "workspace smoke environment 与目标不一致", False
            if runtime.get("auth_mode") != "oidc":
                return "invalid", "workspace smoke auth_mode 必须为 oidc", False
            if str(runtime.get("database_dialect") or "").lower() != "postgresql":
                return "invalid", "workspace smoke database_dialect 必须为 PostgreSQL", False
            if runtime.get("migration_at_head") is not True:
                return "failed", "workspace smoke migration 尚未到 head", False
        if spec.key == "deployment_identity":
            if not isinstance(payload.get("image_digest"), str) or not _IMAGE_DIGEST.fullmatch(payload["image_digest"].strip()):
                return "invalid", "deployment identity image_digest 必须是 sha256 digest", False
            if not isinstance(payload.get("commit_sha"), str) or not payload["commit_sha"].strip():
                return "invalid", "deployment identity 缺少 commit_sha", False
            if not isinstance(payload.get("migration_head"), str) or not _OPAQUE_REFERENCE.fullmatch(payload["migration_head"].strip()):
                return "invalid", "deployment identity migration_head 无效", False
        if spec.key == "runtime_identity_observation":
            if not isinstance(payload.get("endpoint_host"), str) or not _OPAQUE_REFERENCE.fullmatch(payload["endpoint_host"].strip()):
                return "invalid", "runtime identity observation endpoint_host 无效", False
            if payload.get("passed") is True:
                if not isinstance(payload.get("image_digest"), str) or not _IMAGE_DIGEST.fullmatch(payload["image_digest"].strip()):
                    return "invalid", "runtime identity observation image_digest 无效", False
                if not isinstance(payload.get("commit_sha"), str) or not _OPAQUE_REFERENCE.fullmatch(payload["commit_sha"].strip()):
                    return "invalid", "runtime identity observation commit_sha 无效", False
                if not isinstance(payload.get("migration_head"), str) or not _OPAQUE_REFERENCE.fullmatch(payload["migration_head"].strip()):
                    return "invalid", "runtime identity observation migration_head 无效", False
        checks = payload.get("checks")
        if not isinstance(checks, dict):
            return "invalid", "证据 checks 必须是 JSON 对象", False
        missing_checks = [key for key in structured["required_checks"] if key not in checks]
        if missing_checks:
            return "invalid", f"证据缺少检查项：{', '.join(missing_checks)}", False
        failed_checks = [key for key in structured["required_checks"] if checks.get(key) != "passed"]
        if failed_checks:
            return "failed", f"证据检查未全部通过：{', '.join(failed_checks)}", False
        if payload.get("passed") is not True:
            return "failed", "结构化证据未声明 passed=true", False
        return "passed", None, True
    if spec.key == "container_smoke":
        readiness = payload.get("checks", {})
        database = readiness.get("database", {}) if isinstance(readiness, dict) else {}
        if payload.get("status") not in {"ready", "degraded"} or database.get("state") != "ready":
            return "failed", "容器未达到数据库就绪状态", False
        if payload.get("status") == "degraded":
            return "passed_with_degradation", "密钥 provider 仍为降级状态", True
        return "passed", None, True
    if payload.get("passed") is True:
        return "passed", None, True
    if payload.get("passed") is False:
        return "failed", str(payload.get("error") or "证据明确报告失败"), False
    return "invalid", "证据缺少布尔 passed 字段", False


def build_report(
    evidence_dir: Path,
    *,
    now: datetime | None = None,
    max_age_hours: int = 168,
    trusted_directory: dict[str, Any] | None = None,
    intake_manifest: Path | None = None,
    intake_target: str | None = None,
    expected_intake_manifest_hash: str | None = None,
    expected_commit_sha: str | None = None,
    expected_tenant_id: str | None = None,
    release_batch_id: str | None = None,
) -> dict[str, Any]:
    from scripts.intake_customer_evidence import (
        CUSTOMER_READINESS_CHECKS, INTAKE_MANIFEST_SELECTION_MISMATCH, INTAKE_MANIFEST_SELECTION_MISMATCH_CODE,
        intake_manifest_matches_hash,
        parse_intake_manifest_hash, readiness_intake_binding_error, scope_rejected_kinds, validate_intake_manifest,
    )

    if expected_intake_manifest_hash is not None:
        parse_intake_manifest_hash(expected_intake_manifest_hash)
        if intake_manifest is None:
            raise ValueError("指定摄取清单摘要时必须提供摄取清单")
    now = now or datetime.now(timezone.utc)
    if expected_tenant_id is not None:
        expected_tenant_id = expected_tenant_id.strip()
        if not _OPAQUE_REFERENCE.fullmatch(expected_tenant_id):
            raise ValueError("expected_tenant_id 格式无效")
    if release_batch_id is not None:
        release_batch_id = release_batch_id.strip()
        if not _OPAQUE_REFERENCE.fullmatch(release_batch_id):
            raise ValueError("release_batch_id 格式无效")
    max_age_hours = bounded_evidence_age(max_age_hours)
    max_age = timedelta(hours=max_age_hours)
    checks: list[dict[str, Any]] = []
    for spec in EVIDENCE_SPECS:
        path = evidence_dir / spec.path
        item: dict[str, Any] = {
            "key": spec.key,
            "label": spec.label,
            "scope": spec.scope,
            # Keep the report portable and safe to upload: the staging path
            # is an implementation detail, so expose only the logical name.
            "path": spec.path,
            "pilot_required": spec.pilot_required,
            "production_required": spec.production_required,
        }
        if not path.is_file():
            item.update(status="not_run", passed=False, reason="未找到证据文件")
        else:
            payload, provenance, envelope_error = _load_envelope(
                path,
                now=now,
                max_age=max_age,
                trusted_directory=trusted_directory,
                expected_tenant_id=expected_tenant_id,
                require_payload_tenant=spec.scope == "customer",
                expected_release_batch_id=release_batch_id,
                record_envelope_hash=intake_manifest is not None and spec.key in CUSTOMER_READINESS_CHECKS.values(),
            )
            if envelope_error:
                item.update(status="invalid", passed=False, reason=envelope_error)
            else:
                if intake_manifest is not None and spec.key in CUSTOMER_READINESS_CHECKS.values():
                    item["envelope_hash"] = provenance.pop("envelope_hash")
                item["provenance"] = provenance
                if expected_commit_sha and provenance.get("commit_sha") != expected_commit_sha.strip():
                    item.update(status="invalid", passed=False, reason="证据 commit_sha 与期望测试提交不一致")
                    checks.append(item)
                    continue
                status, reason, passed = _status_for(spec, payload, now=now, max_age=max_age, provenance=provenance)
                item.update(status=status, passed=passed)
                if spec.key == "workspace_smoke" and status == "passed":
                    item["observed"] = {"observed_at": payload["observed_at"]}
                if spec.key == "deployment_identity" and status == "passed":
                    item["observed"] = {
                        "image_digest": payload["image_digest"],
                        "commit_sha": payload["commit_sha"],
                        "migration_head": payload["migration_head"],
                    }
                if spec.key == "postgres_business" and postgres_execution_error(payload) is None:
                    item["observed"] = {"suite": payload["suite"], "runner": payload["runner"],
                                        "database_dialect": payload["database_dialect"], "summary": payload["summary"], "execution_context": payload["execution_context"],
                                        "scenario_coverage": scenario_coverage(payload)}
                if spec.key == "postgres_business" and reason == "postgres_execution_required_scenario_missing":
                    partial = diagnostic_scenario_coverage(payload)
                    if partial is not None:
                        item["diagnostic_scenario_coverage"] = partial
                if reason:
                    item["reason"] = reason
        checks.append(item)

    deployment_head = next(
        (item["observed"]["migration_head"] for item in checks
         if item["key"] == "deployment_identity" and item["passed"]),
        None,
    )
    intake_projection: dict[str, Any] | None = None
    if intake_manifest:
        try:
            manifest_payload = read_evidence_json(intake_manifest.read_text(encoding="utf-8"))
            if expected_intake_manifest_hash is not None and not intake_manifest_matches_hash(
                manifest_payload, expected_intake_manifest_hash,
            ):
                intake_projection = {
                    "status": "invalid", "target": intake_target or "pilot",
                    "release_batch_id": release_batch_id,
                    "diagnostic_codes": [INTAKE_MANIFEST_SELECTION_MISMATCH_CODE],
                    "failures": [INTAKE_MANIFEST_SELECTION_MISMATCH],
                }
            else:
                diagnostic_codes: set[str] = set()
                intake_ok, intake_failures = validate_intake_manifest(
                    manifest_payload,
                    evidence_dir,
                    target=intake_target,
                    now=now,
                    max_age_hours=max_age_hours,
                    expected_commit_sha=expected_commit_sha,
                    expected_tenant_id=expected_tenant_id,
                    expected_release_batch_id=release_batch_id,
                    trusted_directory=trusted_directory,
                    require_trusted_signature=trusted_directory is not None,
                    expected_backup_migration_head=deployment_head,
                    diagnostic_codes=diagnostic_codes,
                )
                if intake_ok:
                    binding_error = readiness_intake_binding_error(
                        {"customer_envelope_binding_version": "v1", "checks": checks}, manifest_payload,
                    )
                    if binding_error:
                        intake_ok = False
                        intake_failures.append(binding_error)
                        diagnostic_codes.add(binding_error)
                manifest_status = manifest_payload.get("status") if isinstance(manifest_payload, dict) else None
                intake_projection = {
                    "status": "passed" if intake_ok and manifest_status == "accepted" else "warning" if intake_ok else "invalid",
                    "manifest_version": manifest_payload.get("manifest_version") if isinstance(manifest_payload, dict) else None,
                    "manifest_hash": manifest_payload.get("manifest_hash") if isinstance(manifest_payload, dict) else None,
                    "target": manifest_payload.get("target") if isinstance(manifest_payload, dict) else None,
                    "release_batch_id": manifest_payload.get("release_batch_id") if isinstance(manifest_payload, dict) else None,
                    **({"manifest_generated_at": manifest_payload["generated_at"]} if intake_ok else {}),
                    "execution_bound": intake_ok and isinstance(manifest_payload.get("execution_id"), str),
                    "accepted": manifest_payload.get("accepted", []) if intake_ok else [],
                    "missing": manifest_payload.get("missing", []) if isinstance(manifest_payload, dict) else [],
                    "invalid": manifest_payload.get("invalid", []) if isinstance(manifest_payload, dict) else [],
                    "scope_rejected": scope_rejected_kinds(manifest_payload),
                    "diagnostic_codes": sorted(diagnostic_codes),
                    "failures": intake_failures,
                }
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            intake_projection = {"status": "invalid", "failures": [f"intake manifest 无法读取：{type(exc).__name__}"]}

    pilot_required = [item for item in checks if item["pilot_required"]]
    production_required = [item for item in checks if item["production_required"]]
    pilot_failures = [item["key"] for item in pilot_required if item["status"] in {"failed", "invalid"}]
    pilot_missing = [item["key"] for item in pilot_required if item["status"] == "not_run"]
    production_failures = [item["key"] for item in production_required if item["status"] in {"failed", "invalid"}]
    production_missing = [item["key"] for item in production_required if item["status"] == "not_run"]
    production_degradations = [item["key"] for item in pilot_required if item["status"] == "passed_with_degradation"]
    pilot_ready = not pilot_failures and not pilot_missing
    production_ready = pilot_ready and not production_failures and not production_missing and not production_degradations
    production_blockers = pilot_failures + production_failures + production_degradations
    report = {
        "report_version": "pilot-readiness-v1",
        "evidence_max_age_hours": max_age_hours,
        "generated_at": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "evidence_dir": "evidence-dir",
        "pilot_status": "ready" if pilot_ready else "blocked" if pilot_failures else "incomplete",
        "production_status": "ready" if production_ready else "blocked" if production_blockers else "incomplete",
        "pilot_missing": pilot_missing,
        "pilot_failures": pilot_failures,
        "production_missing": production_missing,
        "production_failures": production_failures,
        "production_degradations": production_degradations,
        "checks": checks,
    }
    if intake_projection is not None:
        report["customer_envelope_binding_version"] = "v1"
        report["intake"] = intake_projection
    if expected_commit_sha:
        report["expected_commit_sha"] = expected_commit_sha.strip()
    if expected_tenant_id:
        report["tenant_id"] = expected_tenant_id
    if release_batch_id:
        report["release_batch_id"] = release_batch_id
    return report


_INTAKE_SUMMARY_ACTIONS = {
    "intake_not_accepted": "取得本发布目标已通过的客户摄取清单。",
    "intake_target_mismatch": "选用本发布目标的摄取清单。",
    "intake_entries_invalid": "核对摄取清单的接收条目及来源。",
    "intake_entries_missing": "补齐本发布目标的必需证据。",
    "intake_entries_conflict": "核对整批摄取清单的状态和明细。",
    "intake_execution_unverified": "用本次实际执行编号重新摄取。",
    "intake_validation_failed": "在受控环境核对原件、签名和摄取结果。",
    "intake_manifest_selection_mismatch": "摄取清单与选定摘要不一致。请使用本次摄取输出的清单和摘要重新检查。",
    "intake_batch_mismatch": "使用同一有效发布批次重新摄取并生成报告。",
    "intake_timestamp_unverified": "核对受控环境的时钟和时区，用本批次原件重新摄取，再生成就绪报告。",
    "intake_evidence_expired": "从客户受控环境重新取得有效证据，重新摄取并生成就绪报告。",
    "intake_unrecognized_input": "将其他文件和本机演练产物另存，仅用约定证据文件重新摄取。",
    "intake_static_check_input": "将静态预检报告留在实施简报，仅使用本次获批实际执行的证据重新摄取。",
    "readiness_intake_binding_invalid": "使用固定来源摄取清单和对应封套重新生成就绪报告。",
    "readiness_intake_envelope_mismatch": "使用固定来源摄取清单和对应封套重新生成就绪报告。",
    "intake_backup_migration_mismatch": "核对备份恢复库与目标部署的迁移版本。",
}


def _append_readiness_summary(lines: list[str]) -> None:
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if path:
        try:
            with Path(path).open("a", encoding="utf-8") as summary:
                summary.write("\n".join(["## 发布就绪检查", "", *lines, ""]) + "\n")
        except OSError:
            pass  # The machine-readable report and exit status remain available.


def main(*, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成证据驱动的试点发布就绪报告")
    parser.add_argument("--evidence-dir", type=Path, default=PROJECT_ROOT / "docs" / "evidence")
    parser.add_argument("--output", type=Path, help="可选输出 JSON 文件；默认打印到 stdout")
    parser.add_argument("--strict", action="store_true", help="目标就绪状态或摄取检查未通过时返回 1，默认检查试点")
    parser.add_argument("--require-intake-manifest", action="store_true", help="严格检查时要求试点也具备已通过的摄取清单")
    parser.add_argument("--trusted-key-directory", type=Path, help="可选受信 evidence signing 公钥目录 JSON")
    parser.add_argument("--expected-trust-directory-hash", help="可选独立锚定的受信目录 SHA-256")
    parser.add_argument("--intake-manifest", type=Path, help="可选客户证据 intake-manifest.json")
    from scripts.intake_customer_evidence import parse_intake_manifest_hash

    parser.add_argument("--expected-intake-manifest-hash", type=parse_intake_manifest_hash, help="本次摄取输出的 manifest_hash")
    parser.add_argument("--intake-target", choices=("pilot", "production"), help="intake manifest 目标环境")
    parser.add_argument("--expected-commit-sha", help="可选期望测试提交；所有 evidence provenance 必须一致")
    parser.add_argument("--expected-tenant-id", help="可选期望租户；所有 evidence 与 intake provenance 必须一致")
    parser.add_argument("--release-batch-id", default=os.getenv("RELEASE_BATCH_ID"), help="可选发布批次标识；应由同一 workflow run 注入")
    parser.add_argument("--max-age-hours", type=parse_evidence_age_hours, default=DEFAULT_DELIVERY_MAX_AGE_HOURS, help="证据有效期（1–168 小时）")
    args = parser.parse_args()
    if args.expected_intake_manifest_hash and not args.intake_manifest:
        parser.error("--expected-intake-manifest-hash 需要 --intake-manifest")
    target = args.intake_target or "pilot"
    target_label = "生产" if target == "production" else "试点"
    trusted_directory = None
    if args.trusted_key_directory:
        from backend.evidence_signing_trust import load_trust_directory

        try:
            trusted_directory = load_trust_directory(args.trusted_key_directory, args.expected_trust_directory_hash)
        except ValueError as exc:
            print(json.dumps({"report_version": "pilot-readiness-v1", "pilot_status": "invalid", "error": str(exc)}, ensure_ascii=False, indent=2))
            _append_readiness_summary([f"{target_label}检查已阻断。请核对受信签名目录和独立确认的目录摘要。"])
            return 2
    current = now or datetime.now(timezone.utc)
    report = build_report(
        args.evidence_dir.resolve(),
        now=current, max_age_hours=args.max_age_hours,
        trusted_directory=trusted_directory,
        intake_manifest=args.intake_manifest.resolve() if args.intake_manifest else None,
        intake_target=args.intake_target,
        expected_intake_manifest_hash=args.expected_intake_manifest_hash,
        expected_commit_sha=args.expected_commit_sha,
        expected_tenant_id=args.expected_tenant_id,
        release_batch_id=args.release_batch_id,
    )
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    if args.strict:
        from scripts.pilot_release_gate import evaluate_report, intake_gate_issues

        require_intake = args.require_intake_manifest or target == "production"
        intake_issues = intake_gate_issues(
            report, target=target, require_intake_manifest=require_intake,
            now=current, max_age_hours=args.max_age_hours,
        )
        passed, failures = evaluate_report(
            report, target=target, now=current, max_age_hours=args.max_age_hours,
            require_signatures=trusted_directory is not None,
            trusted_directory_id=trusted_directory["directory_id"] if trusted_directory is not None else None,
            require_intake_manifest=require_intake,
        )
        missing_production_anchor = target == "production" and (
            trusted_directory is None or not (args.expected_trust_directory_hash or "").strip()
        )
        passed = passed and not missing_production_anchor
        lines = [f"{target_label}就绪检查{'通过，等待发布流程复核。' if passed else '已阻断，客户环境预检尚未启动。'}"]
        if missing_production_anchor:
            lines.append("- 请提供受信签名目录和独立确认的目录 SHA-256。")
        for field, label in (("missing", "缺少证据"), ("failures", "证据校验失败"), ("degradations", "存在降级")):
            if field == "degradations" and target != "production":
                continue
            keys = report.get(f"{target}_{field}", [])
            if target == "production" and field != "degradations":
                keys = keys + report.get(f"pilot_{field}", [])
            names = [spec.label for spec in EVIDENCE_SPECS if spec.key in keys]
            if names:
                lines.append(f"- {label} · {'、'.join(names)}")
        lines.extend(f"- {_INTAKE_SUMMARY_ACTIONS[code]}" for code, _ in intake_issues if code in _INTAKE_SUMMARY_ACTIONS)
        if not passed and len(lines) == 1 and failures:
            lines.append("- 请核对报告中的证据时效、执行范围及签名验证状态。")
        if args.output and args.output.name == "pilot-readiness.json":
            lines.extend(["", "报告通过工件检查并上传后，可在本次运行下载 `pilot-readiness-report`。"])
        _append_readiness_summary(lines)
        return 0 if passed else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
