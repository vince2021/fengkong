"""Read-only preflight for a customer pilot environment.

This command checks configuration and supplied evidence before a pilot gate is
run.  Optional probes are deliberately explicit: database probing only runs a
``SELECT 1`` and OIDC probing only reads discovery metadata.  No migration,
login, backup restore, or business write is performed here.
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
from typing import Any
from urllib.parse import ParseResult, urlparse

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

from backend.evidence_json import read_evidence_json
from backend.evidence_signing_trust import load_trust_directory
from backend.evidence_signing_trust import verify_trusted_evidence_key
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM, Ed25519Signer, public_key_fingerprint, verify_signature
from scripts.intake_customer_evidence import (
    INTAKE_EVIDENCE_EXPIRED, INTAKE_EVIDENCE_EXPIRED_ACTION, INTAKE_MANIFEST_SELECTION_MISMATCH,
    INTAKE_MANIFEST_SELECTION_MISMATCH_CODE, INTAKE_TIMESTAMP_UNVERIFIED,
    INTAKE_TIMESTAMP_UNVERIFIED_ACTION, STATIC_CHECK_INPUT, STATIC_CHECK_INPUT_ACTION, UNRECOGNIZED_INPUT,
    UNRECOGNIZED_INPUT_ACTION, intake_manifest_matches_hash, parse_intake_manifest_hash, readiness_intake_binding_error, validate_intake_manifest,
)
from scripts.http_probe import read_probe_response
from scripts.validate_customer_evidence import backup_target_identity_hash
from scripts.evidence_envelope import canonical_json
from scripts.release_evidence_age import DEFAULT_DELIVERY_MAX_AGE_HOURS, bounded_evidence_age, valid_delivery_max_age
from scripts.pilot_release_gate import evaluate_report
from scripts.release_review_receipt import verify_receipt


PREFLIGHT_VERSION = "customer-pilot-preflight-v1"
TARGETS = frozenset({"pilot", "production"})


def non_customer_evidence_reason(report: Any) -> str | None:
    """Return the shared guard reason for local/non-customer diagnostics."""
    if isinstance(report, dict) and report.get("customer_evidence") is False:
        return "preflight 明确标记为非客户 evidence"
    return None


_IMAGE_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_OPAQUE_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def _signature_body(report: dict[str, Any]) -> dict[str, Any]:
    return {
        "report_version": report.get("report_version"),
        "target": report.get("target"),
        "generated_at": report.get("generated_at"),
        "release_batch_id": report.get("release_batch_id"),
        "tenant_id": report.get("tenant_id"),
        "report_hash": report.get("report_hash"),
    }


def _load_signer(signing_private_key: str | None, signing_key_id: str | None) -> Ed25519Signer | None:
    if signing_key_id and not signing_private_key:
        raise ValueError("已配置 signing_key_id 但缺少 preflight 签名私钥")
    if not signing_private_key:
        return None
    if not signing_key_id or not signing_key_id.strip():
        raise ValueError("preflight 签名需要 signing_key_id")
    try:
        private_key = base64.b64decode(signing_private_key, validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("preflight 签名私钥必须是 Base64") from exc
    return Ed25519Signer(private_key, signing_key_id.strip())


def _signer_identity(signer: Ed25519Signer) -> dict[str, str]:
    return {"algorithm": signer.algorithm, "key_id": signer.key_id, "public_key": signer.public_key,
            "public_key_fingerprint": public_key_fingerprint(signer.public_key)}


def _sign_report(report: dict[str, Any], signing_private_key: str | None, signing_key_id: str | None) -> None:
    signer = _load_signer(signing_private_key, signing_key_id)
    if signer is not None:
        _seal_report(report, signer)


def _seal_report(report: dict[str, Any], signer: Ed25519Signer) -> None:
    body = _signature_body(report)
    report["signature"] = {
        **_signer_identity(signer),
        "value": signer.sign(body),
        "body": body,
    }


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def preflight_intake_binding_failures(
    preflight: dict[str, Any], *, manifest_hash: str | None, execution_id: str | None,
) -> list[str]:
    """Check what the preflight actually observed against the delivery inputs."""
    failures = []
    if preflight.get("execution_id") != execution_id:
        failures.append("preflight execution_id 与 intake manifest 不一致")
    checks = preflight.get("checks")
    intake_checks = [
        check for check in checks if isinstance(check, dict) and check.get("key") == "evidence_intake"
    ] if isinstance(checks, list) else []
    if execution_id is not None or intake_checks:
        check = intake_checks[0] if len(intake_checks) == 1 else {}
        observed = check.get("observed")
        if (check.get("status") != "passed" or not isinstance(observed, dict)
                or not manifest_hash or observed.get("manifest_hash") != manifest_hash):
            failures.append("preflight evidence_intake 与实际 intake manifest hash 不一致")
        elif observed.get("execution_id") != execution_id:
            failures.append("preflight evidence_intake 观测执行编号与实际 intake manifest 不一致")
    return failures


def _unique_check(preflight: dict[str, Any], key: str) -> dict[str, Any]:
    checks = preflight.get("checks")
    matches = [
        check for check in checks
        if isinstance(check, dict) and check.get("key") == key
    ] if isinstance(checks, list) else []
    return matches[0] if len(matches) == 1 else {}


def preflight_review_binding_failures(preflight: dict[str, Any], *, review_hash: str | None) -> list[str]:
    check = _unique_check(preflight, "independent_review")
    observed = check.get("observed")
    if (check.get("status") != "passed" or not isinstance(observed, dict)
            or review_hash is None or observed.get("review_receipt_hash") != review_hash):
        return ["生产预检未绑定本次独立复核回执；请使用该回执重新运行最终预检"]
    return []


def preflight_trust_binding_failures(preflight: dict[str, Any], *, directory_hash: str) -> list[str]:
    trust_check = _unique_check(preflight, "trust_directory")
    observed = trust_check.get("observed")
    if (trust_check.get("status") != "passed" or not isinstance(observed, dict)
            or observed.get("directory_hash") != directory_hash):
        return ["production preflight 的受信目录摘要与本次独立确认的目录不一致"]
    return []


def preflight_readiness_binding_failures(
    preflight: dict[str, Any], readiness: dict[str, Any] | None,
) -> list[str]:
    """Do not reuse a readiness check after the underlying report changes."""
    checks = preflight.get("checks")
    observed_checks = [
        check for check in checks if isinstance(check, dict) and check.get("key") == "release_readiness"
    ] if isinstance(checks, list) else []
    if not observed_checks and preflight.get("execution_id") is None:
        return []  # Historical, unbound preflight summary.
    check = observed_checks[0] if len(observed_checks) == 1 else {}
    observed = check.get("observed")
    expected_hash = hashlib.sha256(canonical_json(readiness).encode("utf-8")).hexdigest() if readiness is not None else None
    if (check.get("status") != "passed" or not isinstance(observed, dict)
            or expected_hash is None or observed.get("readiness_report_hash") != expected_hash):
        return ["preflight release_readiness 与实际 readiness 报告摘要不一致"]
    return []


def verify_preflight_report(
    report: Any,
    *,
    target: str | None = None,
    expected_release_batch_id: str | None = None,
    expected_execution_id: str | None = None,
    expected_tenant_id: str | None = None,
    trusted_directory: dict[str, Any] | None = None,
    require_trusted_signature: bool = False,
    now: datetime | None = None,
    max_age_hours: int = 168,
) -> tuple[bool, list[str]]:
    """Verify preflight integrity and, when configured, its trusted signature."""
    failures: list[str] = []
    if not isinstance(report, dict) or report.get("report_version") != PREFLIGHT_VERSION:
        return False, ["preflight 版本不受支持"]
    declared_hash = report.get("report_hash")
    actual_hash = hashlib.sha256(
        canonical_json({key: value for key, value in report.items() if key not in {"report_hash", "signature"}}).encode("utf-8")
    ).hexdigest()
    if declared_hash != actual_hash:
        failures.append("preflight report_hash 不匹配")
    declared_hours = report.get("evidence_max_age_hours")
    if "evidence_max_age_hours" in report and not valid_delivery_max_age(declared_hours):
        failures.append("preflight 证据有效期无效")
    effective_hours = bounded_evidence_age(max_age_hours, declared_hours)
    if target is not None and report.get("target") != target:
        failures.append("preflight target 与发布目标不一致")
    release_batch_id = report.get("release_batch_id")
    if expected_release_batch_id is not None and release_batch_id != expected_release_batch_id:
        failures.append("preflight release_batch_id 与期望批次不一致")
    execution_id = report.get("execution_id")
    if expected_execution_id is not None and execution_id != expected_execution_id:
        failures.append("preflight execution_id 与期望执行不一致")
    tenant_id = report.get("tenant_id")
    if expected_tenant_id is not None and tenant_id != expected_tenant_id:
        failures.append("preflight tenant_id 与期望租户不一致")
    generated_at = _parse_timestamp(report.get("generated_at"))
    current = now or datetime.now(timezone.utc)
    if generated_at is None:
        failures.append("preflight generated_at 无效")
    elif generated_at > current + timedelta(minutes=5):
        failures.append("preflight generated_at 来自未来")
    elif current - generated_at > timedelta(hours=effective_hours):
        failures.append("preflight 报告已过期，请重新执行客户预检")
    signature = report.get("signature")
    if require_trusted_signature and trusted_directory is None:
        failures.append("preflight 受信签名验证缺少受信目录")
    if require_trusted_signature and signature is None:
        failures.append("preflight 缺少受信目录要求的数字签名")
    if signature is not None:
        if not isinstance(signature, dict) or signature.get("algorithm") != ED25519_SIGNATURE_ALGORITHM:
            failures.append("preflight 签名算法不受支持")
        else:
            body = _signature_body(report)
            if signature.get("body") != body:
                failures.append("preflight 签名正文不匹配")
            public_key = signature.get("public_key")
            try:
                fingerprint = public_key_fingerprint(public_key)
            except (TypeError, ValueError):
                fingerprint = None
            if signature.get("public_key_fingerprint") != fingerprint:
                failures.append("preflight 签名公钥指纹不匹配")
            try:
                signature_valid = verify_signature(ED25519_SIGNATURE_ALGORITHM, body, str(signature.get("value") or ""), public_key)
            except (TypeError, ValueError):
                signature_valid = False
            if not signature_valid:
                failures.append("preflight 数字签名校验失败")
            if trusted_directory is not None:
                try:
                    trust_result = verify_trusted_evidence_key(trusted_directory, signature, as_of=current)
                except (TypeError, ValueError):
                    trust_result = {"verified": False, "reason": "受信目录无效"}
                if not trust_result.get("verified"):
                    failures.append(f"preflight 签名未通过受信目录：{trust_result.get('reason', 'unknown')}")
    return not failures, failures


def _check(key: str, *, required: bool, status: str, reason: str, observed: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "key": key,
        "required": required,
        "status": status,
        "reason": reason,
        "observed": observed or {},
    }


def _safe_url_parts(value: str) -> tuple[str | None, str | None]:
    try:
        parsed = urlparse(value)
    except ValueError:
        return None, None
    return parsed.scheme.lower() or None, parsed.hostname


def _oidc_endpoint(value: str, *, issuer: bool) -> ParseResult | None:
    try:
        parsed = urlparse(value)
        port = parsed.port
    except ValueError:
        return None
    if (parsed.scheme != "https" or not parsed.hostname or port == 0 or "@" in parsed.netloc or "#" in value
            or (issuer and "?" in value) or any(char.isspace() for char in value)):
        return None
    return parsed


def _runtime_config(env: dict[str, str], target: str) -> dict[str, Any]:
    app_env = env.get("APP_ENV", "production").strip().lower()
    auth_mode = env.get("AUTH_MODE", "oidc").strip().lower()
    auto_create = env.get("AUTO_CREATE_SCHEMA", "false").strip().lower()
    frontend_auth_mode = env.get("VITE_AUTH_MODE", "").strip().lower()
    issuer = env.get("OIDC_ISSUER", "")
    jwks = env.get("OIDC_JWKS_URL", "")
    audience = env.get("OIDC_AUDIENCE", "").strip()
    errors: list[str] = []
    if app_env not in {"staging", "production"}:
        errors.append("APP_ENV 必须是 staging 或 production")
    if auth_mode != "oidc":
        errors.append("AUTH_MODE 必须为 oidc")
    if frontend_auth_mode != "oidc":
        errors.append("VITE_AUTH_MODE 必须为 oidc")
    if auto_create != "false":
        errors.append("AUTO_CREATE_SCHEMA 必须为 false")
    if not audience:
        errors.append("OIDC_AUDIENCE 未配置")
    hosts: dict[str, str] = {}
    for label, value in (("OIDC_ISSUER", issuer), ("OIDC_JWKS_URL", jwks)):
        endpoint = _oidc_endpoint(value, issuer=label == "OIDC_ISSUER")
        if endpoint is None:
            message = f"{label} 必须是有效的 HTTPS URL，不得包含凭据或片段"
            if label == "OIDC_ISSUER":
                message += "，issuer 不得包含查询参数"
            errors.append(message)
        else:
            hosts[label] = endpoint.hostname
    return _check(
        "runtime_config",
        required=True,
        status="failed" if errors else "passed",
        reason="; ".join(errors) if errors else "运行环境、认证和迁移保护配置符合客户试点要求",
        observed={"target": target, "app_env": app_env, "auth_mode": auth_mode, "frontend_auth_mode": frontend_auth_mode, "oidc_hosts": hosts},
    )


def _database_target_errors(parsed: URL, env: dict[str, str]) -> list[str]:
    if parsed.get_backend_name() != "postgresql":
        raise ValueError("database backend unsupported")
    if any(key in parsed.query for key in ("hostaddr", "service", "dbname", "database")):
        raise ValueError("database routing override")
    if any(env.get(key) or os.environ.get(key) for key in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE")):
        raise ValueError("database routing environment")
    host = parsed.query.get("host") if "host" in parsed.query else parsed.host
    if host is None:
        if env.get("PGHOST") or os.environ.get("PGHOST"):
            raise ValueError("database host environment")
    elif not isinstance(host, str) or not host or any(char in host for char in (",", "\x00", "\r", "\n")):
        raise ValueError("database host invalid")
    expected_host = env.get("DATABASE_EXPECTED_HOST", "").strip()
    expected_name = env.get("DATABASE_EXPECTED_NAME", "").strip()
    errors = []
    if expected_host and host != expected_host:
        errors.append("数据库 host 与期望值不一致")
    if expected_name and parsed.database != expected_name:
        errors.append("DATABASE_URL 必须显式指定与 DATABASE_EXPECTED_NAME 一致的数据库名称")
    return errors


def _database_config(env: dict[str, str], target: str) -> dict[str, Any]:
    value = env.get("DATABASE_URL", "").strip()
    if not value:
        return _check("database_config", required=True, status="failed", reason="DATABASE_URL 未配置")
    try:
        parsed = make_url(value)
        backend = parsed.get_backend_name()
        driver = parsed.get_driver_name()
    except Exception:
        return _check("database_config", required=True, status="failed", reason="DATABASE_URL 格式无效")
    if backend != "postgresql":
        return _check("database_config", required=True, status="failed", reason="客户试点必须使用 PostgreSQL", observed={"backend": backend, "driver": driver})
    try:
        identity_errors = _database_target_errors(parsed, env)
    except (ArgumentError, TypeError, ValueError):
        return _check("database_config", required=True, status="failed", reason="数据库连接目标包含不受支持的路由配置")
    expected_host = env.get("DATABASE_EXPECTED_HOST", "").strip()
    expected_name = env.get("DATABASE_EXPECTED_NAME", "").strip()
    expected_migration_head = env.get("DATABASE_EXPECTED_MIGRATION_HEAD", "").strip()
    deployment_head = env.get("DEPLOYMENT_EXPECTED_MIGRATION_HEAD", "").strip()
    if expected_migration_head and deployment_head and expected_migration_head != deployment_head:
        identity_errors.append("DATABASE_EXPECTED_MIGRATION_HEAD 与 DEPLOYMENT_EXPECTED_MIGRATION_HEAD 不一致")
    if target == "production" and not expected_host:
        identity_errors.append("DATABASE_EXPECTED_HOST 未配置")
    if target == "production" and not expected_name:
        identity_errors.append("DATABASE_EXPECTED_NAME 未配置")
    if target == "production" and not expected_migration_head:
        identity_errors.append("DATABASE_EXPECTED_MIGRATION_HEAD 未配置")
    return _check(
        "database_config",
        required=True,
        status="failed" if identity_errors else "passed",
        reason="; ".join(identity_errors) if identity_errors else "PostgreSQL 连接配置和数据库身份锚点已提供",
        observed={"backend": backend, "driver": driver, "identity_pinned": bool(expected_host or expected_name or env.get("DATABASE_EXPECTED_SCHEMA", "").strip())},
    )


def _database_probe(env: dict[str, str], *, enabled: bool) -> dict[str, Any]:
    if not enabled:
        return _check("database_probe", required=True, status="not_run", reason="未执行数据库只读探针；使用 --probe-database 执行 SELECT 1")
    value = env.get("DATABASE_URL", "").strip()
    if not value:
        return _check("database_probe", required=True, status="failed", reason="DATABASE_URL 未配置，无法执行只读探针")
    try:
        target_errors = _database_target_errors(make_url(value), env)
    except (ArgumentError, TypeError, ValueError):
        return _check("database_probe", required=True, status="failed", reason="数据库连接目标包含不受支持的路由配置")
    if target_errors:
        return _check("database_probe", required=True, status="failed", reason="; ".join(target_errors))
    try:
        from sqlalchemy import create_engine, text

        engine = create_engine(value, pool_pre_ping=True)
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
                expected_role = env.get("DATABASE_EXPECTED_ROLE", "").strip()
                expected_tenant_setting = env.get("DATABASE_EXPECTED_TENANT_SETTING", "").strip()
                identity_query = "SELECT current_database(), current_schema(), current_user, current_setting('app.tenant_id', true)" if expected_role or expected_tenant_setting else "SELECT current_database(), current_schema()"
                identity_row = connection.execute(text(identity_query)).one()
                expected_migration_head = env.get("DATABASE_EXPECTED_MIGRATION_HEAD", "").strip()
                migration_heads = None
                if expected_migration_head:
                    migration_heads = sorted(
                        str(value)
                        for value in connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
                    )
        finally:
            engine.dispose()
    except Exception:
        return _check("database_probe", required=True, status="failed", reason="数据库只读探针失败")
    try:
        actual_name = str(identity_row[0] or "")
        actual_schema = str(identity_row[1] or "")
        actual_role = str(identity_row[2] or "") if len(identity_row) > 2 else ""
        actual_tenant_setting = str(identity_row[3] or "") if len(identity_row) > 3 else ""
    except (IndexError, TypeError, ValueError):
        return _check("database_probe", required=True, status="failed", reason="数据库身份结果无效")
    expected_host = env.get("DATABASE_EXPECTED_HOST", "").strip()
    expected_name = env.get("DATABASE_EXPECTED_NAME", "").strip()
    expected_schema = env.get("DATABASE_EXPECTED_SCHEMA", "").strip()
    expected_migration_head = env.get("DATABASE_EXPECTED_MIGRATION_HEAD", "").strip()
    expected_role = env.get("DATABASE_EXPECTED_ROLE", "").strip()
    expected_tenant_setting = env.get("DATABASE_EXPECTED_TENANT_SETTING", "").strip()
    mismatches: list[str] = []
    if expected_name and actual_name != expected_name:
        mismatches.append("数据库名称与期望值不一致")
    if expected_schema and actual_schema != expected_schema:
        mismatches.append("数据库 schema 与期望值不一致")
    if expected_role and actual_role != expected_role:
        mismatches.append("数据库当前角色与期望值不一致")
    if expected_tenant_setting and actual_tenant_setting != expected_tenant_setting:
        mismatches.append("数据库 tenant session setting 与期望值不一致")
    actual_heads: list[str] = []
    if expected_migration_head:
        actual_heads = migration_heads or []
        if actual_heads != [expected_migration_head]:
            mismatches.append("数据库 migration head 与期望值不一致")
    if mismatches:
        return _check(
            "database_probe",
            required=True,
            status="failed",
            reason="；".join(mismatches),
            observed={"operation": "SELECT 1 + identity + migration head", "identity_pinned": True, "migration_head_pinned": bool(expected_migration_head), "role_pinned": bool(expected_role), "tenant_setting_pinned": bool(expected_tenant_setting)},
        )
    return _check(
        "database_probe",
        required=True,
        status="passed",
        reason="SELECT 1、PostgreSQL 身份和 migration head 只读探针通过" if expected_migration_head else "SELECT 1 和 PostgreSQL 身份只读探针通过",
        observed={"operation": "SELECT 1 + current_database/current_schema" + (" + current_user/current_setting" if expected_role or expected_tenant_setting else "") + (" + alembic_version" if expected_migration_head else ""), "identity_pinned": bool(expected_host or expected_name or expected_schema), "migration_head_pinned": bool(expected_migration_head), "role_pinned": bool(expected_role), "tenant_setting_pinned": bool(expected_tenant_setting)},
    )


def _oidc_probe(env: dict[str, str], *, enabled: bool) -> dict[str, Any]:
    if not enabled:
        return _check("oidc_metadata_probe", required=True, status="not_run", reason="未执行 OIDC discovery 探针；使用 --probe-oidc 执行")
    issuer = env.get("OIDC_ISSUER", "")
    configured_jwks = env.get("OIDC_JWKS_URL", "")
    parsed = _oidc_endpoint(issuer, issuer=True)
    if parsed is None or _oidc_endpoint(configured_jwks, issuer=False) is None:
        return _check("oidc_metadata_probe", required=True, status="failed", reason="OIDC issuer 或 JWKS URL 配置无效")
    host = parsed.hostname
    path = f"{parsed.path.rstrip('/')}/.well-known/openid-configuration"
    connection = None
    try:
        context = ssl.create_default_context()
        connection = http.client.HTTPSConnection(host, parsed.port or 443, timeout=8, context=context)
        connection.request("GET", path or "/.well-known/openid-configuration", headers={"Accept": "application/json"})
        response = connection.getresponse()
        body = read_probe_response(response)
        if response.status != 200:
            return _check("oidc_metadata_probe", required=True, status="failed", reason="OIDC discovery 返回非 200 状态", observed={"host": host, "http_status": response.status})
        payload = read_evidence_json(body.decode("utf-8"))
        if not isinstance(payload, dict) or not payload.get("issuer") or not payload.get("jwks_uri"):
            return _check("oidc_metadata_probe", required=True, status="failed", reason="OIDC discovery 缺少 issuer 或 jwks_uri", observed={"host": host, "http_status": response.status})
        if payload["issuer"] != issuer or payload["jwks_uri"] != configured_jwks:
            return _check("oidc_metadata_probe", required=True, status="failed", reason="OIDC discovery issuer/jwks_uri 与安全约束不匹配", observed={"host": host, "http_status": response.status})
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, http.client.HTTPException, RecursionError):
        return _check("oidc_metadata_probe", required=True, status="failed", reason="OIDC discovery 探针失败", observed={"host": host})
    finally:
        if connection is not None:
            connection.close()
    return _check("oidc_metadata_probe", required=True, status="passed", reason="OIDC discovery 元数据可达且包含 issuer/jwks_uri", observed={"host": host, "http_status": 200})


def _runtime_identity_probe(env: dict[str, str], *, enabled: bool) -> dict[str, Any]:
    """Read and verify the deployed API's non-secret runtime identity.

    This probe is opt-in because a local or pilot environment may not expose a
    customer runtime endpoint yet. It only performs an HTTPS GET and never
    returns the endpoint URL or response body in the generated report.
    """
    if not enabled:
        return _check("runtime_identity_probe", required=False, status="not_run", reason="未执行运行时部署身份探针；使用 --probe-runtime-identity 执行")
    endpoint = env.get("RUNTIME_IDENTITY_URL", "").strip()
    scheme, host = _safe_url_parts(endpoint)
    try:
        parsed = urlparse(endpoint)
        parsed_port = parsed.port or 443
    except ValueError:
        return _check("runtime_identity_probe", required=True, status="failed", reason="运行时部署身份 URL 格式无效")
    if scheme != "https" or not host or parsed.username or parsed.password or parsed.query or parsed.fragment:
        return _check("runtime_identity_probe", required=True, status="failed", reason="运行时部署身份 URL 必须是无凭据、无 query/fragment 的 HTTPS URL")

    expected = {
        "image_digest": env.get("DEPLOYMENT_EXPECTED_IMAGE_DIGEST", "").strip(),
        "commit_sha": env.get("DEPLOYMENT_EXPECTED_COMMIT_SHA", "").strip(),
        "migration_head": env.get("DEPLOYMENT_EXPECTED_MIGRATION_HEAD", "").strip(),
    }
    if not all(expected.values()):
        return _check("runtime_identity_probe", required=True, status="failed", reason="运行时部署身份探针要求同时配置 image digest、commit 和 migration head 期望值")
    if not _IMAGE_DIGEST.fullmatch(expected["image_digest"]) or not _OPAQUE_REFERENCE.fullmatch(expected["commit_sha"]) or not _OPAQUE_REFERENCE.fullmatch(expected["migration_head"]):
        return _check("runtime_identity_probe", required=True, status="failed", reason="运行时部署身份期望值格式无效")

    connection = None
    try:
        context = ssl.create_default_context()
        connection = http.client.HTTPSConnection(host, parsed_port, timeout=8, context=context)
        connection.request("GET", parsed.path or "/", headers={"Accept": "application/json"})
        response = connection.getresponse()
        body = read_probe_response(response)
        if response.status != 200:
            return _check("runtime_identity_probe", required=True, status="failed", reason="运行时部署身份端点返回非 200 状态", observed={"host": host, "http_status": response.status})
        payload = read_evidence_json(body.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, http.client.HTTPException, RecursionError):
        return _check("runtime_identity_probe", required=True, status="failed", reason="运行时部署身份 HTTPS 探针失败", observed={"host": host})
    finally:
        if connection is not None:
            connection.close()

    if not isinstance(payload, dict) or payload.get("schema_version") != "deployment-runtime-identity-v1":
        return _check("runtime_identity_probe", required=True, status="failed", reason="运行时部署身份 schema 无效", observed={"host": host})
    observed = {key: payload.get(key) for key in expected}
    if payload.get("status") != "ready" or any(not isinstance(value, str) for value in observed.values()):
        return _check("runtime_identity_probe", required=True, status="failed", reason="运行时部署身份未达到 ready 状态", observed={"host": host, "runtime_status": payload.get("status")})
    if not _IMAGE_DIGEST.fullmatch(observed["image_digest"]) or not _OPAQUE_REFERENCE.fullmatch(observed["commit_sha"]) or not _OPAQUE_REFERENCE.fullmatch(observed["migration_head"]):
        return _check("runtime_identity_probe", required=True, status="failed", reason="运行时部署身份字段格式无效", observed={"host": host})
    mismatches = [key for key in expected if observed[key] != expected[key]]
    if mismatches:
        return _check("runtime_identity_probe", required=True, status="failed", reason="运行时部署身份与客户期望不一致：" + ",".join(mismatches), observed={"host": host, "mismatches": mismatches})
    checks = payload.get("checks")
    required_check_keys = {"image_digest", "commit_sha", "migration_head"}
    if (
        not isinstance(checks, dict)
        or not required_check_keys.issubset(checks)
        or any(not isinstance(checks[key], dict) or checks[key].get("status") != "ready" for key in required_check_keys)
    ):
        return _check("runtime_identity_probe", required=True, status="failed", reason="运行时部署身份 checks 未全部 ready", observed={"host": host})
    return _check(
        "runtime_identity_probe",
        required=True,
        status="passed",
        reason="运行时部署镜像、commit 和 migration head 与客户期望一致",
        observed={"host": host, "image_digest_pinned": True, "commit_pinned": True, "migration_head_pinned": True},
    )


def _intake_check(
    manifest_path: Path | None,
    evidence_dir: Path | None,
    target: str,
    now: datetime,
    env: dict[str, str],
    expected_tenant_id: str | None = None,
    expected_release_batch_id: str | None = None,
    expected_execution_id: str | None = None,
    trusted_directory: dict[str, Any] | None = None,
    *, max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS,
    readiness: dict[str, Any] | None = None,
    expected_intake_manifest_hash: str | None = None,
) -> dict[str, Any]:
    if not manifest_path:
        return _check("evidence_intake", required=True, status="not_run", reason="未提供 customer evidence intake manifest")
    if not evidence_dir:
        return _check("evidence_intake", required=True, status="failed", reason="提供 manifest 时必须同时提供 evidence 目录")
    try:
        manifest = read_evidence_json(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return _check("evidence_intake", required=True, status="failed", reason="intake manifest 无法读取")
    if expected_intake_manifest_hash is not None and not intake_manifest_matches_hash(
        manifest, expected_intake_manifest_hash,
    ):
        return _check("evidence_intake", required=True, status="failed",
                      reason=INTAKE_MANIFEST_SELECTION_MISMATCH,
                      observed={"reason_code": INTAKE_MANIFEST_SELECTION_MISMATCH_CODE})
    expected_values = {
        "host": env.get("BACKUP_EXPECTED_TARGET_HOST", "").strip(),
        "database": env.get("BACKUP_EXPECTED_TARGET_NAME", "").strip(),
        "schema": env.get("BACKUP_EXPECTED_TARGET_SCHEMA", "").strip(),
    }
    expected_hash = None
    if any(expected_values.values()) and not all(expected_values.values()):
        return _check("evidence_intake", required=True, status="failed", reason="备份恢复目标身份锚点必须同时配置 host、database、schema")
    if target == "production" and not all(expected_values.values()):
        return _check("evidence_intake", required=True, status="failed", reason="生产目标必须配置备份恢复目标身份锚点")
    if all(expected_values.values()):
        expected_hash = backup_target_identity_hash({"restore_target": expected_values})
    expected_migration_head = env.get("BACKUP_EXPECTED_MIGRATION_HEAD", "").strip() or None
    if target == "production" and not expected_migration_head:
        return _check("evidence_intake", required=True, status="failed", reason="生产目标必须配置备份恢复 migration head 身份锚点")
    deployment_head = env.get("DEPLOYMENT_EXPECTED_MIGRATION_HEAD", "").strip() or None
    if expected_migration_head and deployment_head and expected_migration_head != deployment_head:
        return _check("evidence_intake", required=True, status="failed",
                      reason="BACKUP_EXPECTED_MIGRATION_HEAD 与 DEPLOYMENT_EXPECTED_MIGRATION_HEAD 不一致")
    diagnostic_codes: set[str] = set()
    valid, failures = validate_intake_manifest(
        manifest,
        evidence_dir,
        target=target,
        now=now, max_age_hours=max_age_hours,
        expected_backup_target_identity_hash=expected_hash,
        expected_backup_migration_head=expected_migration_head or deployment_head,
        expected_commit_sha=env.get("DEPLOYMENT_EXPECTED_COMMIT_SHA", "").strip() or None,
        expected_tenant_id=expected_tenant_id,
        expected_release_batch_id=expected_release_batch_id,
        expected_execution_id=expected_execution_id,
        trusted_directory=trusted_directory,
        # When a trust directory is configured, preflight must prove that each
        # accepted customer envelope is signed by that directory. Production
        # still cannot become ready without a directory because _trust_check
        # is independently required for that target.
        require_trusted_signature=trusted_directory is not None,
        diagnostic_codes=diagnostic_codes,
    )
    manifest_status = manifest.get("status") if isinstance(manifest, dict) else None
    if not valid:
        observed = {"manifest_status": manifest_status} if manifest_status in (
            "accepted", "accepted_with_warnings", "invalid", "incomplete",
        ) else {}
        if expected_release_batch_id and STATIC_CHECK_INPUT in diagnostic_codes:
            observed["reason_code"] = STATIC_CHECK_INPUT
            return _check("evidence_intake", required=True, status="failed", reason=STATIC_CHECK_INPUT_ACTION, observed=observed)
        if expected_release_batch_id and UNRECOGNIZED_INPUT in diagnostic_codes:
            # This is a diagnosis of a rejected submission, never evidence of a successful intake.
            observed["reason_code"] = UNRECOGNIZED_INPUT
            return _check("evidence_intake", required=True, status="failed", reason=UNRECOGNIZED_INPUT_ACTION, observed=observed)
        if expected_release_batch_id and INTAKE_EVIDENCE_EXPIRED in diagnostic_codes:
            observed["reason_code"] = INTAKE_EVIDENCE_EXPIRED
            return _check("evidence_intake", required=True, status="failed", reason=INTAKE_EVIDENCE_EXPIRED_ACTION, observed=observed)
        if expected_release_batch_id and INTAKE_TIMESTAMP_UNVERIFIED in diagnostic_codes:
            observed["reason_code"] = INTAKE_TIMESTAMP_UNVERIFIED
            return _check("evidence_intake", required=True, status="failed", reason=INTAKE_TIMESTAMP_UNVERIFIED_ACTION, observed=observed)
        return _check("evidence_intake", required=True, status="failed", reason="；".join(failures[:5]), observed=observed)
    if target == "production" and manifest_status != "accepted":
        return _check("evidence_intake", required=True, status="failed", reason="生产目标要求 intake manifest 为 accepted", observed={"manifest_status": manifest_status})
    if target == "production" and manifest.get("execution_id") is None:
        return _check("evidence_intake", required=True, status="failed",
                      reason="生产目标要求 intake manifest 声明 execution_id", observed={"manifest_status": manifest_status})
    # Keep manifest-scope failures attributed to the existing readiness check below.
    if (readiness is not None and readiness["intake"].get("manifest_hash") == manifest["manifest_hash"]
            and (binding_error := readiness_intake_binding_error(readiness, manifest))):
        return _check(
            "evidence_intake", required=True, status="failed",
            reason="请使用同一份摄取清单和对应封套重新生成就绪报告",
            observed={"manifest_status": manifest_status, "reason_code": binding_error},
        )
    observed = {"manifest_status": manifest_status, "manifest_hash": manifest.get("manifest_hash")}
    if manifest.get("execution_id") is not None:
        observed["execution_id"] = manifest["execution_id"]
    return _check("evidence_intake", required=True, status="passed", reason="客户证据 intake manifest 已验证", observed=observed)


def _trust_check(directory_path: Path | None, expected_hash: str | None, target: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
    required = target == "production" or directory_path is not None or expected_hash is not None
    if not directory_path:
        return _check("trust_directory", required=required, status="failed" if required else "not_run", reason="未提供 evidence signing 受信目录"), None
    if target == "production" and not (expected_hash or "").strip():
        return _check("trust_directory", required=True, status="failed", reason="生产预检必须提供独立确认的受信目录 SHA-256"), None
    try:
        directory = load_trust_directory(directory_path, expected_hash)
    except ValueError:
        return _check("trust_directory", required=required, status="failed", reason="请核对受信目录格式、独立摘要及同一公钥各编号的撤销状态"), None
    active = sum(1 for entry in directory.get("keys", []) if entry.get("status") == "active")
    retiring = sum(1 for entry in directory.get("keys", []) if entry.get("status") == "retiring")
    return _check("trust_directory", required=required, status="passed", reason="受信签名目录已加载并通过哈希校验", observed={"directory_id": directory.get("directory_id"), "directory_hash": directory.get("directory_hash"), "active_keys": active, "retiring_keys": retiring}), directory


def _readiness_check(
    report_path: Path | None, target: str, now: datetime, directory: dict[str, Any] | None,
    expected_tenant_id: str | None = None, expected_release_batch_id: str | None = None,
    *, max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    if not report_path:
        return _check("release_readiness", required=True, status="not_run", reason="未提供 pilot-readiness.json"), None
    try:
        report = read_evidence_json(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return _check("release_readiness", required=True, status="failed", reason="readiness 报告无法读取"), None
    if not isinstance(report, dict):
        return _check("release_readiness", required=True, status="failed", reason="readiness 报告必须为 JSON 对象"), None
    directory_id = directory.get("directory_id") if directory else None
    if expected_tenant_id is not None and report.get("tenant_id") != expected_tenant_id:
        return _check("release_readiness", required=True, status="failed", reason="readiness tenant_id 与当前租户不一致"), report
    if expected_release_batch_id is not None and report.get("release_batch_id") != expected_release_batch_id:
        return _check("release_readiness", required=True, status="failed", reason="readiness release_batch_id 与当前批次不一致"), report
    passed, failures = evaluate_report(
        report,
        target=target,
        now=now, max_age_hours=max_age_hours,
        require_signatures=directory is not None,
        trusted_directory_id=directory_id,
        require_intake_manifest=True,
    )
    if not passed:
        return _check("release_readiness", required=True, status="failed", reason="；".join(failures[:8])), report
    observed = {
        "target": target, "report_version": report.get("report_version"),
        "readiness_report_hash": hashlib.sha256(canonical_json(report).encode("utf-8")).hexdigest(),
    }
    return _check("release_readiness", required=True, status="passed", reason="readiness 报告已通过目标环境门禁", observed=observed), report


def _deployment_identity_check(report: dict[str, Any] | None, target: str, env: dict[str, str]) -> dict[str, Any]:
    required = target == "production"
    expected = {
        "image_digest": env.get("DEPLOYMENT_EXPECTED_IMAGE_DIGEST", "").strip(),
        "commit_sha": env.get("DEPLOYMENT_EXPECTED_COMMIT_SHA", "").strip(),
        "migration_head": env.get("DEPLOYMENT_EXPECTED_MIGRATION_HEAD", "").strip(),
    }
    if not any(expected.values()):
        return _check("deployment_identity", required=required, status="failed" if required else "not_run", reason="未配置部署镜像、commit 和 migration head 期望值")
    if not all(expected.values()):
        return _check("deployment_identity", required=True, status="failed", reason="部署身份期望值必须同时配置 image digest、commit 和 migration head")
    if not _IMAGE_DIGEST.fullmatch(expected["image_digest"]) or not _OPAQUE_REFERENCE.fullmatch(expected["commit_sha"]) or not _OPAQUE_REFERENCE.fullmatch(expected["migration_head"]):
        return _check("deployment_identity", required=True, status="failed", reason="部署身份期望值格式无效")
    if not isinstance(report, dict):
        return _check("deployment_identity", required=True, status="failed", reason="缺少 readiness 报告，无法核对部署身份")
    checks = report.get("checks")
    identities = [
        value for value in checks
        if isinstance(value, dict) and value.get("key") == "deployment_identity"
    ] if isinstance(checks, list) else []
    item = identities[0] if len(identities) == 1 else None
    observed = item.get("observed") if isinstance(item, dict) else None
    if not isinstance(item, dict) or item.get("status") != "passed" or not isinstance(observed, dict):
        return _check("deployment_identity", required=True, status="failed", reason="readiness 缺少通过的 deployment identity evidence")
    mismatches = [key for key in expected if observed.get(key) != expected[key]]
    if mismatches:
        return _check("deployment_identity", required=True, status="failed", reason="部署身份与客户期望不一致：" + ",".join(mismatches))
    return _check(
        "deployment_identity",
        required=True,
        status="passed",
        reason="部署镜像、commit 和 migration head 与客户期望一致",
        # Keep the non-secret identity values in the preflight projection so
        # the offline bundle verifier can compare them with readiness and a
        # runtime observation. This is still metadata, not a probe response.
        observed={
            "image_digest": expected["image_digest"],
            "commit_sha": expected["commit_sha"],
            "migration_head": expected["migration_head"],
            "image_digest_pinned": True,
            "commit_pinned": True,
            "migration_head_pinned": True,
        },
    )


def _review_check(
    receipt_path: Path | None, report: dict[str, Any] | None, target: str, now: datetime,
    *, max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS,
) -> dict[str, Any]:
    required = target == "production"
    if not receipt_path:
        return _check("independent_review", required=required, status="failed" if required else "not_run", reason="未提供独立发布复核回执")
    if report is None:
        return _check("independent_review", required=required, status="failed", reason="缺少 readiness 报告，无法校验复核回执")
    try:
        receipt = read_evidence_json(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return _check("independent_review", required=required, status="failed", reason="独立复核回执无法读取")
    passed, failures = verify_receipt(receipt, report, target=target, now=now, require_approval=True, max_age_hours=max_age_hours)
    observed = {
        "reviewer_role": receipt.get("reviewer_role"),
        "review_receipt_hash": hashlib.sha256(canonical_json(receipt).encode("utf-8")).hexdigest(),
    } if passed else {}
    return _check("independent_review", required=required, status="passed" if passed else "failed",
                  reason="独立复核回执已验证" if passed else "；".join(failures[:5]), observed=observed)


def _docker_check(required: bool) -> dict[str, Any]:
    if not required:
        return _check("docker_toolchain", required=False, status="not_run", reason="未要求 Docker 工具链检查")
    docker = shutil.which("docker")
    if not docker:
        return _check("docker_toolchain", required=True, status="failed", reason="未找到 docker 可执行文件")
    try:
        result = subprocess.run([docker, "compose", "version"], capture_output=True, text=True, timeout=8, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return _check("docker_toolchain", required=True, status="failed", reason="docker compose version 执行失败")
    if result.returncode != 0:
        return _check("docker_toolchain", required=True, status="failed", reason="docker compose 不可用")
    return _check("docker_toolchain", required=True, status="passed", reason="Docker Compose 工具链可用")


def ready_for_independent_review(report: Any) -> bool:
    """Preparation succeeds only when review is the sole pending requirement.

    This is not a release-ready status. Final bundle verification still requires
    a new, normally generated preflight after the independent receipt exists.
    """
    if non_customer_evidence_reason(report) or not isinstance(report, dict) or report.get("purpose") != "review_preparation" or report.get("status") != "incomplete" or report.get("release_authorized") is not False:
        return False
    return _preflight_checks_pass(report, preparing=True)


def final_preflight_check_failures(report: dict[str, Any]) -> list[str]:
    """Require the recorded checks for a final ready report, independently of its hash."""
    if report.get("status") != "ready":
        return []  # The caller already reports the non-ready status.
    if report.get("purpose") == "review_preparation" or report.get("release_authorized") is False:
        return ["preflight 仍是复核准备报告，必须重新执行最终预检"]
    if not _preflight_checks_pass(report, preparing=False):
        return ["preflight 明细未满足最终预检要求；请重新执行并提交完整报告"]
    return []


def _preflight_checks_pass(report: dict[str, Any], *, preparing: bool) -> bool:
    target = report.get("target")
    if target not in ("pilot", "production"):
        return False
    checks = report.get("checks")
    # A signed report cannot change gate policy by marking a row optional.
    required = {"runtime_config", "database_config", "database_probe", "oidc_metadata_probe",
                "evidence_intake", "release_readiness"}
    expected = required | {"independent_review", "runtime_identity_probe", "trust_directory",
                           "deployment_identity", "docker_toolchain"}
    if preparing:
        required.add("independent_review")
    if target == "production":
        required.update({"trust_directory", "deployment_identity", "independent_review"})
        # Older complete reports predate this row; callers still validate
        # production signatures against the independently pinned directory.
        if isinstance(checks, list) and any(
            isinstance(item, dict) and item.get("key") == "preflight_signing" for item in checks
        ):
            expected.add("preflight_signing")
            required.add("preflight_signing")
    if not isinstance(checks, list) or len(checks) != len(expected) or any(not isinstance(item, dict) for item in checks):
        return False
    if any(not isinstance(item.get("key"), str) or type(item.get("required")) is not bool for item in checks):
        return False
    pending = ["independent_review"] if preparing else []
    if {item["key"] for item in checks} != expected or report.get("failed") != [] or report.get("not_run") != pending:
        return False
    for item in checks:
        key, marked_required, status = item["key"], item["required"], item.get("status")
        if key in required and not marked_required:
            return False
        if preparing and key == "independent_review":
            if status != "not_run":
                return False
        elif status != "passed" and (marked_required or status != "not_run"):
            return False
    return True


def build_preflight_report(
    *,
    target: str,
    evidence_dir: Path | None = None,
    intake_manifest: Path | None = None,
    expected_intake_manifest_hash: str | None = None,
    trust_directory: Path | None = None,
    expected_trust_directory_hash: str | None = None,
    readiness_report: Path | None = None,
    review_receipt: Path | None = None,
    prepare_review: bool = False,
    env: dict[str, str] | None = None,
    probe_database: bool = False,
    probe_oidc: bool = False,
    probe_runtime_identity: bool = False,
    require_docker: bool = False,
    release_batch_id: str | None = None,
    execution_id: str | None = None,
    expected_tenant_id: str | None = None,
    signing_private_key: str | None = None,
    signing_key_id: str | None = None,
    now: datetime | None = None,
    max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS,
) -> dict[str, Any]:
    if expected_intake_manifest_hash is not None:
        parse_intake_manifest_hash(expected_intake_manifest_hash)
        if intake_manifest is None:
            raise ValueError("指定摄取清单摘要时必须提供摄取清单")
    if not valid_delivery_max_age(max_age_hours):
        raise ValueError("证据有效期须为 1 至 168 小时的整数")
    if target not in TARGETS:
        raise ValueError("target 必须是 pilot 或 production")
    if prepare_review and review_receipt is not None:
        raise ValueError("准备复核阶段不能同时传入复核回执；复核后请使用正常 preflight")
    current = now or datetime.now(timezone.utc)
    if expected_tenant_id is not None:
        expected_tenant_id = expected_tenant_id.strip()
        if not _OPAQUE_REFERENCE.fullmatch(expected_tenant_id):
            raise ValueError("expected_tenant_id 格式无效")
    if release_batch_id is not None:
        release_batch_id = release_batch_id.strip()
        if not _OPAQUE_REFERENCE.fullmatch(release_batch_id):
            raise ValueError("release_batch_id 格式无效")
    if execution_id is not None:
        execution_id = execution_id.strip()
        if not _OPAQUE_REFERENCE.fullmatch(execution_id):
            raise ValueError("execution_id 格式无效")
    environment = dict(os.environ if env is None else env)
    trust_result, directory = _trust_check(trust_directory, expected_trust_directory_hash, target)
    readiness_result, report = _readiness_check(
        readiness_report, target, current, directory, expected_tenant_id, release_batch_id,
        max_age_hours=max_age_hours,
    )
    if report is not None:
        max_age_hours = bounded_evidence_age(max_age_hours, report.get("evidence_max_age_hours"))
    intake_result = _intake_check(
        intake_manifest, evidence_dir, target, current, environment, expected_tenant_id,
        release_batch_id, execution_id, directory, max_age_hours=max_age_hours,
        readiness=report if readiness_result["status"] == "passed" else None,
        expected_intake_manifest_hash=expected_intake_manifest_hash,
    )
    if readiness_result["status"] == "passed" and intake_result["status"] == "passed":
        observed_hash = intake_result["observed"]["manifest_hash"]
        if not observed_hash or report["intake"].get("manifest_hash") != observed_hash:
            readiness_result = _check(
                "release_readiness", required=True, status="failed",
                reason="readiness 报告未绑定本次实际验证的 intake manifest；请重新生成 readiness",
            )
    if execution_id is None and intake_result["status"] == "passed":
        execution_id = intake_result["observed"].get("execution_id")
    runtime_result = _runtime_config(environment, target)
    database_result = _database_config(environment, target)
    deployment_result = _deployment_identity_check(report, target, environment)
    review_result = (
        _check("independent_review", required=True, status="not_run", reason="准备复核材料；须由独立复核人确认后重新执行最终 preflight")
        if prepare_review else _review_check(review_receipt, report, target, current, max_age_hours=max_age_hours)
    )
    offline_checks = [
        runtime_result,
        database_result,
        intake_result,
        trust_result,
        readiness_result,
        deployment_result,
    ]
    signing_checks = []
    if target == "production":
        try:
            signer = _load_signer(signing_private_key, signing_key_id)
            if signer is None:
                reason = "生产预检需要签名私钥及 signing_key_id"
            elif directory is None:
                reason = "请先通过受信目录检查，再核对生产预检签名密钥"
            elif not verify_trusted_evidence_key(directory, _signer_identity(signer), as_of=current)["verified"]:
                reason = "生产预检签名密钥与独立确认的受信目录不匹配或已失效"
            else:
                reason = None
        except (TypeError, ValueError):
            reason = "生产预检签名配置格式无效"
        if reason is not None:
            signer = None
        signing_checks.append(_check(
            "preflight_signing", required=True, status="failed" if reason else "passed",
            reason=reason or "生产预检签名密钥已通过受信目录校验",
        ))
        offline_checks.extend(signing_checks)
    else:
        signer = _load_signer(signing_private_key, signing_key_id)
    if not prepare_review:
        offline_checks.append(review_result)
    unverified = [
        check["key"] for check in offline_checks
        if check["status"] == "failed" or (check["required"] and check["status"] != "passed")
    ]
    probe_checks = []
    for key, probe, enabled in (
        ("database_probe", _database_probe, probe_database),
        ("oidc_metadata_probe", _oidc_probe, probe_oidc),
        ("runtime_identity_probe", _runtime_identity_probe, probe_runtime_identity),
    ):
        if enabled and unverified:
            probe_checks.append(_check(
                key, required=True, status="not_run",
                reason="未启动在线探针，先处理离线检查：" + "、".join(unverified),
            ))
        else:
            probe_checks.append(probe(environment, enabled=enabled))
    checks = [
        runtime_result, database_result, *probe_checks, intake_result, trust_result,
        readiness_result, deployment_result, *signing_checks, review_result, _docker_check(require_docker),
    ]
    required_checks = [check for check in checks if check["required"]]
    failed = [check["key"] for check in required_checks if check["status"] == "failed"]
    not_run = [check["key"] for check in required_checks if check["status"] == "not_run"]
    overall = "blocked" if failed else "incomplete" if not_run else "ready"
    report = {
        "report_version": PREFLIGHT_VERSION,
        "generated_at": current.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "target": target,
        "status": overall,
        "failed": failed,
        "not_run": not_run,
        "checks": checks,
        "evidence_max_age_hours": max_age_hours,
        "external_execution_note": "本报告只验证配置、只读探针和已提供证据；不替代真实 OIDC 浏览器、备份恢复或业务回归。",
    }
    if release_batch_id:
        report["release_batch_id"] = release_batch_id
    if execution_id:
        report["execution_id"] = execution_id
    if expected_tenant_id:
        report["tenant_id"] = expected_tenant_id
    if prepare_review:
        report["purpose"] = "review_preparation"
        report["release_authorized"] = False
    report["report_hash"] = hashlib.sha256(canonical_json(report).encode("utf-8")).hexdigest()
    if signer is not None:
        _seal_report(report, signer)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="生成客户试点真实依赖前置验收报告")
    parser.add_argument("--target", choices=sorted(TARGETS), default="pilot")
    parser.add_argument("--evidence-dir", type=Path)
    parser.add_argument("--intake-manifest", type=Path)
    parser.add_argument("--expected-intake-manifest-hash", type=parse_intake_manifest_hash, help="本次摄取输出的 manifest_hash")
    parser.add_argument("--trust-directory", type=Path)
    parser.add_argument("--expected-trust-directory-hash")
    parser.add_argument("--readiness-report", type=Path)
    parser.add_argument("--review-receipt", type=Path)
    parser.add_argument("--prepare-review", action="store_true", help="只准备独立复核材料；其他必需检查全通过时可成功退出，报告仍 incomplete、不批准发布")
    parser.add_argument("--probe-database", action="store_true")
    parser.add_argument("--probe-oidc", action="store_true")
    parser.add_argument("--probe-runtime-identity", action="store_true")
    parser.add_argument("--require-docker", action="store_true")
    parser.add_argument("--release-batch-id", default=os.getenv("RELEASE_BATCH_ID"), help="可选发布批次标识；应与 readiness 使用同一值")
    parser.add_argument("--execution-id", default=os.getenv("CUSTOMER_EXECUTION_ID"), help="可选客户执行批次标识；校验 intake manifest 与 OIDC test_run_id")
    parser.add_argument("--expected-tenant-id", default=os.getenv("EVIDENCE_TENANT_ID"), help="可选期望租户；校验 readiness/intake 的证据归属")
    parser.add_argument("--signing-private-key", default=os.getenv("EVIDENCE_ED25519_PRIVATE_KEY"), help="可选 Base64 Ed25519 私钥；只用于封印 preflight 报告")
    parser.add_argument("--signing-key-id", default=os.getenv("EVIDENCE_SIGNING_KEY_ID"), help="可选 preflight 签名 key id")
    parser.add_argument("--max-age-hours", default=os.getenv("PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS") or str(DEFAULT_DELIVERY_MAX_AGE_HOURS),
                        help="证据有效期（1–168 小时）")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--strict", action="store_true", help="preflight 未 ready 时返回非零")
    args = parser.parse_args()
    try:
        if not re.fullmatch(r"[0-9]{1,3}", args.max_age_hours):
            raise ValueError("证据有效期须为 1 至 168 小时的整数")
        report = build_preflight_report(
            target=args.target,
            evidence_dir=args.evidence_dir,
            intake_manifest=args.intake_manifest,
            expected_intake_manifest_hash=args.expected_intake_manifest_hash,
            trust_directory=args.trust_directory,
            expected_trust_directory_hash=args.expected_trust_directory_hash,
            readiness_report=args.readiness_report,
            review_receipt=args.review_receipt,
            prepare_review=args.prepare_review,
            probe_database=args.probe_database,
            probe_oidc=args.probe_oidc,
            probe_runtime_identity=args.probe_runtime_identity,
            require_docker=args.require_docker,
            release_batch_id=args.release_batch_id,
            execution_id=args.execution_id,
            expected_tenant_id=args.expected_tenant_id,
            signing_private_key=args.signing_private_key,
            signing_key_id=args.signing_key_id,
            max_age_hours=int(args.max_age_hours),
        )
        rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.write_text(rendered, encoding="utf-8")
        else:
            print(rendered, end="")
        if any(
            row["key"] == "evidence_intake" and row["status"] == "failed"
            and row.get("observed", {}).get("reason_code") == INTAKE_MANIFEST_SELECTION_MISMATCH_CODE
            for row in report["checks"]
        ) and (summary := os.getenv("GITHUB_STEP_SUMMARY")):
            try:
                with Path(summary).open("a", encoding="utf-8") as output:
                    output.write("## 客户预检摄取阻断\n\n"
                                 "摄取清单与选定摘要不一致。请使用本次摄取输出的清单和摘要重新执行预检。\n")
            except OSError:
                pass
        return 0 if not args.strict or report["status"] == "ready" or (args.prepare_review and ready_for_independent_review(report)) else 1
    except (OSError, ValueError) as exc:
        print(json.dumps({"report_version": PREFLIGHT_VERSION, "status": "invalid", "failures": [str(exc)]}, ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
