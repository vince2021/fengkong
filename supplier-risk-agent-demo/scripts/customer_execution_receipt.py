"""Validate a customer-run dependency execution receipt.

The receipt is an intentionally small, hash-only contract produced by a
customer runner or change system.  This module never probes external systems
and never creates a passing receipt; it only validates a supplied artifact.
"""
from __future__ import annotations

import argparse
import base64
import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from backend.evidence_signing_trust import verify_trusted_evidence_key
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM, Ed25519Signer, public_key_fingerprint, verify_signature
from scripts.evidence_envelope import canonical_json


RECEIPT_VERSION = "customer-execution-receipt-v1"
_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_HASH = re.compile(r"^[0-9a-f]{64}$")
_IMAGE_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
DEPLOYMENT_IDENTITY_KEYS = ("image_digest", "commit_sha", "migration_head")
_ALLOWED_TARGETS = frozenset({"pilot", "production"})
_ALLOWED_CHECKS = frozenset({"oidc", "database", "backup_restore", "workspace_smoke", "runtime_identity", "object_storage"})
_ALLOWED_STATUSES = frozenset({"passed", "failed", "not_run", "degraded"})
_ALLOWED_LIFECYCLE_STATUSES = frozenset({"active", "superseded", "revoked"})
_ALLOWED_RETENTION_MODES = frozenset({"governance", "compliance"})
_SENSITIVE_FRAGMENTS = frozenset({"token", "secret", "password", "cookie", "authorization", "private_key", "connection_string", "database_url"})


def normalize_deployment_identity(value: Any, *, label: str = "customer execution receipt deployment_identity") -> tuple[dict[str, str] | None, list[str]]:
    """Validate and return the non-secret deployment identity projection.

    The same compact contract is used by readiness, preflight, customer
    execution evidence and release-bundle verification.  Returning only the
    three allow-listed fields prevents an execution receipt from smuggling
    runtime payloads into the release evidence graph.
    """
    if not isinstance(value, dict):
        return None, [f"{label} 必须是 JSON 对象"]
    failures: list[str] = []
    unknown = sorted((str(key) for key in set(value) - set(DEPLOYMENT_IDENTITY_KEYS)), key=str)
    if unknown:
        failures.append(f"{label} 包含未知字段：{','.join(unknown)}")
    identity: dict[str, str] = {}
    image_digest = value.get("image_digest")
    if not isinstance(image_digest, str) or not _IMAGE_DIGEST.fullmatch(image_digest):
        failures.append(f"{label} image_digest 无效")
    else:
        identity["image_digest"] = image_digest
    for key in ("commit_sha", "migration_head"):
        item = value.get(key)
        if not isinstance(item, str) or not _REFERENCE.fullmatch(item):
            failures.append(f"{label} {key} 无效")
        else:
            identity[key] = item
    return (identity if len(identity) == len(DEPLOYMENT_IDENTITY_KEYS) else None), failures


def receipt_hash(receipt: dict[str, Any]) -> str:
    return hashlib.sha256(
        canonical_json({key: value for key, value in receipt.items() if key not in {"receipt_hash", "signature"}}).encode("utf-8")
    ).hexdigest()


def _signature_body(receipt: dict[str, Any]) -> dict[str, Any]:
    return {
        "receipt_version": receipt.get("receipt_version"),
        "target": receipt.get("target"),
        "execution_id": receipt.get("execution_id"),
        "release_batch_id": receipt.get("release_batch_id"),
        "tenant_id": receipt.get("tenant_id"),
        "generated_at": receipt.get("generated_at"),
        "receipt_hash": receipt.get("receipt_hash"),
    }


def sign_customer_execution_receipt(
    receipt: dict[str, Any],
    *,
    signing_private_key: str,
    signing_key_id: str,
) -> dict[str, Any]:
    """Sign an already-produced receipt without executing any customer check."""
    if not isinstance(receipt, dict):
        raise ValueError("customer execution receipt 必须是 JSON 对象")
    if not signing_key_id or not signing_key_id.strip():
        raise ValueError("customer execution receipt signing_key_id 不能为空")
    try:
        private_key = base64.b64decode(signing_private_key, validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("customer execution receipt signing private key 必须是 Base64") from exc
    payload = copy.deepcopy(receipt)
    payload.pop("signature", None)
    payload.pop("receipt_hash", None)
    payload["receipt_hash"] = receipt_hash(payload)
    signer = Ed25519Signer(private_key, signing_key_id.strip())
    body = _signature_body(payload)
    payload["signature"] = {
        "algorithm": signer.algorithm,
        "key_id": signer.key_id,
        "public_key": signer.public_key,
        "public_key_fingerprint": public_key_fingerprint(signer.public_key),
        "value": signer.sign(body),
        "body": body,
    }
    return payload


def _parse_time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else None


def _find_sensitive_keys(value: Any, *, path: tuple[str, ...] = ()) -> list[str]:
    if isinstance(value, dict):
        findings: list[str] = []
        for key, child in value.items():
            normalized = str(key).lower().replace("-", "_")
            if any(fragment in normalized for fragment in _SENSITIVE_FRAGMENTS):
                findings.append(".".join((*path, str(key))))
            findings.extend(_find_sensitive_keys(child, path=(*path, str(key))))
        return findings
    if isinstance(value, list):
        findings: list[str] = []
        for index, child in enumerate(value):
            findings.extend(_find_sensitive_keys(child, path=(*path, str(index))))
        return findings
    return []


def verify_customer_execution_receipt(
    receipt: Any,
    *,
    target: str,
    expected_release_batch_id: str | None = None,
    expected_tenant_id: str | None = None,
    required_checks: set[str] | frozenset[str] | None = None,
    now: datetime | None = None,
    max_age_hours: int = 168,
    allow_non_active_lifecycle: bool = False,
    trusted_directory: dict[str, Any] | None = None,
    require_trusted_signature: bool = False,
    expected_evidence_hashes: dict[str, str] | None = None,
    expected_runner_summary_hash: str | None = None,
    require_runner_summary_binding: bool = False,
    require_declared_scope: bool = False,
    expected_deployment_identity: dict[str, str] | None = None,
) -> tuple[bool, list[str]]:
    failures: list[str] = []
    if not isinstance(receipt, dict) or receipt.get("receipt_version") != RECEIPT_VERSION:
        return False, ["customer execution receipt 版本不受支持"]
    if target not in _ALLOWED_TARGETS:
        return False, ["customer execution receipt target 不受支持"]
    if receipt.get("target") != target:
        failures.append("customer execution receipt target 与发布目标不一致")
    declared_hash = receipt.get("receipt_hash")
    if not isinstance(declared_hash, str) or not _HASH.fullmatch(declared_hash) or declared_hash != receipt_hash(receipt):
        failures.append("customer execution receipt hash 不匹配")

    for field in ("execution_id", "release_batch_id", "source"):
        if not isinstance(receipt.get(field), str) or not _REFERENCE.fullmatch(receipt[field]):
            failures.append(f"customer execution receipt {field} 无效")
    batch_id = receipt.get("release_batch_id")
    if expected_release_batch_id is not None and batch_id != expected_release_batch_id:
        failures.append("customer execution receipt release_batch_id 与当前发布批次不一致")
    tenant_id = receipt.get("tenant_id")
    if target == "production" and tenant_id is None:
        failures.append("production customer execution receipt 必须声明 tenant_id")
    if tenant_id is not None and (not isinstance(tenant_id, str) or not _REFERENCE.fullmatch(tenant_id)):
        failures.append("customer execution receipt tenant_id 无效")
    if expected_tenant_id is not None and tenant_id != expected_tenant_id:
        failures.append("customer execution receipt tenant_id 与当前租户不一致")

    declared_identity = receipt.get("deployment_identity")
    normalized_identity: dict[str, str] | None = None
    if declared_identity is None:
        if target == "production":
            failures.append("production customer execution receipt 必须声明 deployment_identity")
    else:
        normalized_identity, identity_failures = normalize_deployment_identity(declared_identity)
        failures.extend(identity_failures)
    if expected_deployment_identity is not None:
        expected_identity, expected_identity_failures = normalize_deployment_identity(
            expected_deployment_identity,
            label="expected customer execution deployment_identity",
        )
        failures.extend(expected_identity_failures)
        if expected_identity is not None:
            if normalized_identity is None:
                failures.append("customer execution receipt deployment identity 缺失，无法绑定 release identity")
            elif normalized_identity != expected_identity:
                failures.append("customer execution receipt deployment identity 与 release identity 不一致")

    runner_summary_hash = receipt.get("customer_runner_summary_hash")
    if runner_summary_hash is not None and (not isinstance(runner_summary_hash, str) or not _HASH.fullmatch(runner_summary_hash)):
        failures.append("customer execution receipt customer_runner_summary_hash 无效")
    if expected_runner_summary_hash is not None:
        if runner_summary_hash != expected_runner_summary_hash:
            failures.append("customer execution receipt 未绑定当前 runner summary")
    elif require_runner_summary_binding and runner_summary_hash is not None:
        failures.append("customer execution receipt 声明了 runner summary，但未提供当前摘要")

    attempt = receipt.get("attempt", 1)
    if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1 or attempt > 10000:
        failures.append("customer execution receipt attempt 无效")
    lifecycle_status = receipt.get("lifecycle_status", "active")
    if lifecycle_status not in _ALLOWED_LIFECYCLE_STATUSES:
        failures.append("customer execution receipt lifecycle_status 无效")
    elif lifecycle_status != "active" and not allow_non_active_lifecycle:
        failures.append(f"customer execution receipt lifecycle_status={lifecycle_status!r} 不可作为当前回执")
    supersedes = receipt.get("supersedes_execution_id")
    if supersedes is not None and (not isinstance(supersedes, str) or not _REFERENCE.fullmatch(supersedes)):
        failures.append("customer execution receipt supersedes_execution_id 无效")
    revoked_at = receipt.get("revoked_at")
    if revoked_at is not None:
        parsed_revoked_at = _parse_time(revoked_at)
        if parsed_revoked_at is None:
            failures.append("customer execution receipt revoked_at 无效")
        elif lifecycle_status != "revoked":
            failures.append("customer execution receipt revoked_at 只能用于 revoked 回执")
    if lifecycle_status == "revoked" and revoked_at is None:
        failures.append("customer execution receipt revoked 回执缺少 revoked_at")

    generated_at = _parse_time(receipt.get("generated_at"))
    current = now or datetime.now(timezone.utc)
    if generated_at is None:
        failures.append("customer execution receipt generated_at 无效")
    elif generated_at > current + timedelta(minutes=5):
        failures.append("customer execution receipt 来自未来")
    elif current - generated_at > timedelta(hours=max_age_hours):
        failures.append("customer execution receipt 已过期")

    signature = receipt.get("signature")
    if trusted_directory is not None and signature is None:
        failures.append("customer execution receipt 缺少受信目录要求的数字签名")
    if require_trusted_signature and trusted_directory is None:
        failures.append("customer execution receipt 要求受信签名目录但未提供目录")
    if signature is not None:
        if not isinstance(signature, dict) or signature.get("algorithm") != ED25519_SIGNATURE_ALGORITHM:
            failures.append("customer execution receipt 签名算法不受支持")
        else:
            body = _signature_body(receipt)
            if signature.get("body") != body:
                failures.append("customer execution receipt 签名正文不匹配")
            public_key = signature.get("public_key")
            if signature.get("public_key_fingerprint") != public_key_fingerprint(public_key):
                failures.append("customer execution receipt 签名公钥指纹不匹配")
            if not verify_signature(ED25519_SIGNATURE_ALGORITHM, body, str(signature.get("value") or ""), public_key):
                failures.append("customer execution receipt 数字签名校验失败")
            if trusted_directory is not None:
                try:
                    trust_result = verify_trusted_evidence_key(trusted_directory, signature, as_of=generated_at or current)
                except (TypeError, ValueError):
                    failures.append("customer execution receipt 受信签名目录无效")
                else:
                    if not trust_result.get("verified"):
                        failures.append(f"customer execution receipt 签名未通过受信目录：{trust_result.get('reason', 'unknown')}")

    checks = receipt.get("checks")
    if not isinstance(checks, list) or not checks:
        failures.append("customer execution receipt checks 必须是非空数组")
        checks = []
    seen: set[str] = set()
    check_statuses: list[str] = []
    for item in checks:
        if not isinstance(item, dict):
            failures.append("customer execution receipt check 必须是对象")
            continue
        key = item.get("key")
        status = item.get("status")
        if not isinstance(key, str) or key not in _ALLOWED_CHECKS or key in seen:
            failures.append("customer execution receipt check key 缺失、未知或重复")
            continue
        seen.add(key)
        if status not in _ALLOWED_STATUSES:
            failures.append(f"customer execution receipt check status 无效：{key}")
        else:
            check_statuses.append(status)
        reference = item.get("reference")
        if not isinstance(reference, str) or not _REFERENCE.fullmatch(reference):
            failures.append(f"customer execution receipt check reference 无效：{key}")
        evidence_hash = item.get("evidence_hash")
        if status == "passed" and (not isinstance(evidence_hash, str) or not _HASH.fullmatch(evidence_hash)):
            failures.append(f"customer execution receipt passed check 缺少 evidence_hash：{key}")
        elif evidence_hash is not None and (not isinstance(evidence_hash, str) or not _HASH.fullmatch(evidence_hash)):
            failures.append(f"customer execution receipt evidence_hash 无效：{key}")
        if status == "passed" and expected_evidence_hashes and key in expected_evidence_hashes and evidence_hash != expected_evidence_hashes[key]:
            failures.append(f"customer execution receipt evidence_hash 未绑定已摄取 {key} envelope")
        failure_code = item.get("failure_code")
        if failure_code is not None and (not isinstance(failure_code, str) or not _REFERENCE.fullmatch(failure_code)):
            failures.append(f"customer execution receipt failure_code 无效：{key}")
        if key == "object_storage" and status == "passed":
            retention_mode = item.get("retention_mode")
            if retention_mode not in _ALLOWED_RETENTION_MODES:
                failures.append("customer execution receipt object_storage retention_mode 无效")
            retention_until = _parse_time(item.get("retention_until"))
            if retention_until is None:
                failures.append("customer execution receipt object_storage retention_until 无效")
            elif retention_until <= current:
                failures.append("customer execution receipt object_storage retention_until 已过期")
            elif generated_at is not None and retention_until <= generated_at:
                failures.append("customer execution receipt object_storage retention_until 必须晚于 generated_at")
            for field in (
                "retention_lock_reference",
                "download_audit_reference",
                "cross_tenant_denial_reference",
            ):
                if not isinstance(item.get(field), str) or not _REFERENCE.fullmatch(item[field]):
                    failures.append(f"customer execution receipt object_storage {field} 无效")
            for field in (
                "retention_lock_evidence_hash",
                "download_audit_evidence_hash",
                "cross_tenant_denial_evidence_hash",
            ):
                if not isinstance(item.get(field), str) or not _HASH.fullmatch(item[field]):
                    failures.append(f"customer execution receipt object_storage {field} 无效")

    required = set(required_checks or ())
    declared_scope = receipt.get("required_checks")
    if declared_scope is None:
        if require_declared_scope:
            failures.append("customer execution receipt 缺少 required_checks scope 声明")
    elif (
        not isinstance(declared_scope, list)
        or any(not isinstance(value, str) or value not in _ALLOWED_CHECKS for value in declared_scope)
        or len(set(declared_scope)) != len(declared_scope)
    ):
        failures.append("customer execution receipt required_checks scope 无效")
    elif set(declared_scope) != required:
        failures.append("customer execution receipt required_checks scope 与发布门禁不一致")
    unknown_required = required - _ALLOWED_CHECKS
    if unknown_required:
        failures.append("customer execution receipt required check 未知")
    missing = sorted(required - seen)
    if missing:
        failures.append("customer execution receipt 缺少检查项：" + ",".join(missing))
    declared_status = receipt.get("status")
    if declared_status not in _ALLOWED_STATUSES:
        failures.append("customer execution receipt status 无效")
    elif declared_status == "passed" and any(status != "passed" for status in check_statuses):
        failures.append("customer execution receipt 标记 passed 但检查未全部 passed")
    elif declared_status == "failed" and not any(status == "failed" for status in check_statuses):
        failures.append("customer execution receipt 标记 failed 但没有 failed 检查")

    sensitive = _find_sensitive_keys(receipt)
    if sensitive:
        failures.append("customer execution receipt 包含敏感字段")
    return not failures, failures


def main() -> int:
    parser = argparse.ArgumentParser(description="校验客户真实依赖执行回执；不执行外部探针")
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--target", choices=sorted(_ALLOWED_TARGETS), default="pilot")
    parser.add_argument("--expected-release-batch-id")
    parser.add_argument("--expected-tenant-id")
    parser.add_argument("--require-check", action="append", default=[])
    parser.add_argument("--expected-runner-summary-hash", help="要求回执绑定 runner-summary.json 的 canonical SHA-256")
    parser.add_argument("--max-age-hours", type=int, default=168)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    try:
        receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
        passed, failures = verify_customer_execution_receipt(
            receipt,
            target=args.target,
            expected_release_batch_id=args.expected_release_batch_id,
            expected_tenant_id=args.expected_tenant_id,
            required_checks=set(args.require_check),
            expected_runner_summary_hash=args.expected_runner_summary_hash,
            require_runner_summary_binding=args.expected_runner_summary_hash is not None,
            max_age_hours=args.max_age_hours,
        )
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        passed, failures = False, ["customer execution receipt 无法读取"]
    output = {"receipt": "passed" if passed else "blocked", "failures": failures}
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0 if passed or not args.strict else 1


if __name__ == "__main__":
    raise SystemExit(main())
