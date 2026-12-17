"""Validate a hash-only chain of customer execution receipts.

The chain is an index over receipts produced by a customer runner.  It makes
retry, supersession and revocation explicit without copying customer payloads
or allowing the platform to execute external probes.  A chain is useful when
the first attempt failed and a later attempt was accepted: the bundle can bind
the complete history instead of silently replacing the failed receipt.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Iterable

from backend.evidence_signing_trust import load_trust_directory
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM
from scripts.customer_execution_receipt import (
    normalize_deployment_identity,
    receipt_hash,
    verify_customer_execution_receipt,
)
from scripts.evidence_envelope import canonical_json


CHAIN_VERSION = "customer-execution-chain-v1"
_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_HASH = re.compile(r"^[0-9a-f]{64}$")
_REQUIRED_CHECKS = {
    "pilot": frozenset({"oidc", "workspace_smoke"}),
    "production": frozenset({"oidc", "database", "backup_restore", "workspace_smoke"}),
}
_KNOWN_CHECKS = frozenset({"oidc", "database", "backup_restore", "workspace_smoke", "runtime_identity", "object_storage"})


def json_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def execution_scope_summary(chain: dict[str, Any]) -> dict[str, Any]:
    """Return the non-sensitive scope projection bound into review artifacts."""
    executions = chain.get("executions") if isinstance(chain.get("executions"), list) else []
    summary: dict[str, Any] = {
        "chain_version": chain.get("chain_version"),
        "target": chain.get("target"),
        "required_checks": sorted(value for value in (chain.get("required_checks") or []) if isinstance(value, str)),
        "attempt_count": chain.get("attempt_count"),
        "executions": [
            {
                "attempt": item.get("attempt"),
                "execution_id": item.get("execution_id"),
                "required_checks": sorted(value for value in (item.get("required_checks") or []) if isinstance(value, str)),
                **({"deployment_identity": item.get("deployment_identity")} if "deployment_identity" in item else {}),
            }
            for item in executions
            if isinstance(item, dict)
        ],
    }
    # Do not rewrite the scope hash of legacy pilot chains that predate the
    # optional deployment identity field. New chains bind the identity when
    # the key is present (including an explicit null for a newly built pilot
    # chain), while old artifacts remain verifiable.
    if "deployment_identity" in chain:
        summary["deployment_identity"] = chain.get("deployment_identity")
    if "customer_runner_summary_hash" in chain:
        summary["customer_runner_summary_hash"] = chain.get("customer_runner_summary_hash")
    return summary


def execution_scope_hash(chain: dict[str, Any]) -> str:
    return json_hash(execution_scope_summary(chain))


def _parse_time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else None


def _load(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"receipt {path.name} 无法读取：{type(exc).__name__}"
    if not isinstance(value, dict):
        return None, f"receipt {path.name} 必须是 JSON 对象"
    return value, None


def _summary(path: Path, receipt: dict[str, Any]) -> dict[str, Any]:
    lifecycle = receipt.get("lifecycle_status", "active")
    signature = receipt.get("signature") if isinstance(receipt.get("signature"), dict) else {}
    identity = receipt.get("deployment_identity")
    normalized_identity, _ = normalize_deployment_identity(identity, label="receipt deployment_identity") if identity is not None else (None, [])
    summary = {
        "filename": path.name,
        "execution_id": receipt.get("execution_id"),
        "receipt_hash": receipt_hash(receipt),
        "attempt": receipt.get("attempt", 1),
        "generated_at": receipt.get("generated_at"),
        "status": receipt.get("status"),
        "lifecycle_status": lifecycle,
        "supersedes_execution_id": receipt.get("supersedes_execution_id"),
        "revoked_at": receipt.get("revoked_at"),
        "signature_present": bool(signature),
        "signature_key_id": signature.get("key_id"),
        "signature_algorithm": signature.get("algorithm"),
        "required_checks": sorted(
            value for value in (receipt.get("required_checks") if isinstance(receipt.get("required_checks"), list) else [])
            if isinstance(value, str) and value in _KNOWN_CHECKS
        ),
        "deployment_identity": normalized_identity,
    }
    if "customer_runner_summary_hash" in receipt:
        summary["customer_runner_summary_hash"] = receipt.get("customer_runner_summary_hash")
    return summary


def _evaluate(
    *,
    target: str,
    receipt_paths: Iterable[Path],
    expected_release_batch_id: str | None,
    expected_tenant_id: str | None,
    required_checks: frozenset[str],
    trusted_directory: dict[str, Any] | None,
    require_trusted_signature: bool,
    expected_evidence_hashes: dict[str, str] | None,
    expected_runner_summary_hash: str | None,
    require_runner_summary_binding: bool,
    require_declared_scope: bool,
    expected_deployment_identity: dict[str, str] | None,
    now: datetime,
    max_age_hours: int,
) -> tuple[list[dict[str, Any]], list[str]]:
    failures: list[str] = []
    entries: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_filenames: set[str] = set()
    for path in receipt_paths:
        receipt, error = _load(path)
        if error:
            failures.append(error)
            continue
        assert receipt is not None
        if path.name in seen_filenames:
            failures.append(f"customer execution chain filename 重复：{path.name}")
            continue
        seen_filenames.add(path.name)
        valid, receipt_failures = verify_customer_execution_receipt(
            receipt,
            target=target,
            expected_release_batch_id=expected_release_batch_id,
            expected_tenant_id=expected_tenant_id,
            required_checks=required_checks,
            now=now,
            max_age_hours=max_age_hours,
            allow_non_active_lifecycle=True,
            trusted_directory=trusted_directory,
            require_trusted_signature=require_trusted_signature,
            expected_evidence_hashes=expected_evidence_hashes,
            expected_runner_summary_hash=expected_runner_summary_hash,
            require_runner_summary_binding=require_runner_summary_binding,
            require_declared_scope=require_declared_scope,
            expected_deployment_identity=expected_deployment_identity,
        )
        if not valid:
            failures.extend([f"{path.name}: {failure}" for failure in receipt_failures[:12]])
        execution_id = receipt.get("execution_id")
        if isinstance(execution_id, str) and execution_id in seen_ids:
            failures.append(f"customer execution chain execution_id 重复：{execution_id}")
        elif isinstance(execution_id, str):
            seen_ids.add(execution_id)
        entries.append(_summary(path, receipt))

    if not entries:
        failures.append("customer execution chain 至少需要一份 receipt")
        return entries, failures

    def sort_key(entry: dict[str, Any]) -> tuple[int, str, str]:
        attempt = entry.get("attempt")
        return (attempt if isinstance(attempt, int) else 10_001, str(entry.get("generated_at", "")), str(entry.get("filename", "")))

    entries.sort(key=sort_key)
    attempts = [entry.get("attempt") for entry in entries]
    if attempts != list(range(1, len(entries) + 1)):
        failures.append("customer execution chain attempt 必须从 1 连续递增")
    for index, entry in enumerate(entries):
        lifecycle = entry.get("lifecycle_status")
        if index == 0:
            if entry.get("supersedes_execution_id") is not None:
                failures.append("customer execution chain 第一次 attempt 不能 supersede 其他 execution")
            continue
        previous = entries[index - 1]
        if previous.get("lifecycle_status") != "superseded":
            failures.append("customer execution chain 非最新 attempt 必须标记为 superseded")
        if entry.get("supersedes_execution_id") != previous.get("execution_id"):
            failures.append("customer execution chain supersedes_execution_id 未指向上一 attempt")
        previous_time = _parse_time(previous.get("generated_at"))
        current_time = _parse_time(entry.get("generated_at"))
        if previous_time is None or current_time is None or current_time < previous_time:
            failures.append("customer execution chain generated_at 必须按 attempt 递增")
        if lifecycle == "superseded":
            failures.append("customer execution chain 最新 attempt 不能是 superseded")
    latest = entries[-1]
    identities = [entry.get("deployment_identity") for entry in entries]
    present_identities = [identity for identity in identities if identity is not None]
    if present_identities and len(present_identities) != len(entries):
        failures.append("customer execution chain deployment identity 不能在不同 attempt 间部分缺失")
    if present_identities and any(identity != present_identities[0] for identity in present_identities[1:]):
        failures.append("customer execution chain deployment identity 在不同 attempt 间不一致")
    if target == "production" and not present_identities:
        failures.append("production customer execution chain 必须声明 deployment_identity")
    if latest.get("lifecycle_status") == "revoked":
        failures.append("customer execution chain 最新 attempt 已撤销")
    if latest.get("status") != "passed":
        failures.append("customer execution chain 最新 attempt 必须为 passed")
    return entries, failures


def build_execution_chain(
    *,
    target: str,
    receipt_paths: Iterable[Path],
    release_batch_id: str | None = None,
    tenant_id: str | None = None,
    required_checks: Iterable[str] | None = None,
    trusted_directory: dict[str, Any] | None = None,
    require_trusted_signature: bool = False,
    expected_evidence_hashes: dict[str, str] | None = None,
    expected_runner_summary_hash: str | None = None,
    expected_deployment_identity: dict[str, str] | None = None,
    require_declared_scope: bool | None = None,
    now: datetime | None = None,
    max_age_hours: int = 168,
) -> dict[str, Any]:
    if target not in _REQUIRED_CHECKS:
        raise ValueError("target 必须是 pilot 或 production")
    if release_batch_id is not None and not _REFERENCE.fullmatch(release_batch_id):
        raise ValueError("release_batch_id 格式无效")
    if tenant_id is not None and not _REFERENCE.fullmatch(tenant_id):
        raise ValueError("tenant_id 格式无效")
    required = set(_REQUIRED_CHECKS[target]) | set(required_checks or ())
    if required - _KNOWN_CHECKS:
        raise ValueError("required_checks 包含未知检查项")
    current = now or datetime.now(timezone.utc)
    entries, failures = _evaluate(
        target=target,
        receipt_paths=receipt_paths,
        expected_release_batch_id=release_batch_id,
        expected_tenant_id=tenant_id,
        required_checks=frozenset(required),
        trusted_directory=trusted_directory,
        require_trusted_signature=require_trusted_signature,
        expected_evidence_hashes=expected_evidence_hashes,
        expected_runner_summary_hash=expected_runner_summary_hash,
        require_runner_summary_binding=expected_runner_summary_hash is not None,
        require_declared_scope=target == "production" if require_declared_scope is None else require_declared_scope,
        expected_deployment_identity=expected_deployment_identity,
        now=current,
        max_age_hours=max_age_hours,
    )
    latest = entries[-1] if entries else None
    identity_values = [entry.get("deployment_identity") for entry in entries if isinstance(entry, dict) and entry.get("deployment_identity") is not None]
    deployment_identity = identity_values[0] if identity_values else None
    report: dict[str, Any] = {
        "chain_version": CHAIN_VERSION,
        "target": target,
        "release_batch_id": release_batch_id,
        "tenant_id": tenant_id,
        "required_checks": sorted(required),
        "deployment_identity": deployment_identity,
        "customer_runner_summary_hash": expected_runner_summary_hash,
        "signature_policy": "trusted_directory" if trusted_directory is not None else "hash_only",
        "trusted_directory_id": trusted_directory.get("directory_id") if trusted_directory else None,
        "trusted_directory_hash": trusted_directory.get("directory_hash") if trusted_directory else None,
        "signatures_verified": bool(trusted_directory) and bool(entries) and not failures,
        "generated_at": current.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "status": "passed" if not failures else "blocked",
        "attempt_count": len(entries),
        "latest_execution_id": latest.get("execution_id") if latest else None,
        "latest_receipt_hash": latest.get("receipt_hash") if latest else None,
        "executions": entries,
        "failures": failures,
        "note": "仅索引客户 runner 已提供的 receipt hash 和生命周期摘要，不执行外部探针，不包含客户原始 payload。",
    }
    report["chain_hash"] = json_hash(report)
    return report


def verify_execution_chain(
    chain: Any,
    *,
    target: str,
    expected_release_batch_id: str | None = None,
    expected_tenant_id: str | None = None,
    required_checks: Iterable[str] | None = None,
    trusted_directory: dict[str, Any] | None = None,
    require_trusted_signature: bool = False,
    expected_evidence_hashes: dict[str, str] | None = None,
    expected_runner_summary_hash: str | None = None,
    expected_deployment_identity: dict[str, str] | None = None,
    require_declared_scope: bool = False,
    now: datetime | None = None,
    max_age_hours: int = 168,
) -> tuple[bool, list[str]]:
    failures: list[str] = []
    if not isinstance(chain, dict) or chain.get("chain_version") != CHAIN_VERSION:
        return False, ["customer execution chain 版本不受支持"]
    if target not in _REQUIRED_CHECKS:
        return False, ["customer execution chain target 不受支持"]
    declared_hash = chain.get("chain_hash")
    if not isinstance(declared_hash, str) or not _HASH.fullmatch(declared_hash):
        failures.append("customer execution chain chain_hash 无效")
    elif declared_hash != json_hash({key: value for key, value in chain.items() if key != "chain_hash"}):
        failures.append("customer execution chain chain_hash 不匹配")
    if chain.get("target") != target:
        failures.append("customer execution chain target 与发布目标不一致")
    if target == "production" and chain.get("tenant_id") is None:
        failures.append("production customer execution chain 必须声明 tenant_id")
    expected_checks = set(_REQUIRED_CHECKS[target]) | set(required_checks or ())
    if expected_checks - _KNOWN_CHECKS:
        failures.append("customer execution chain required_checks 包含未知检查项")
    declared_checks = chain.get("required_checks")
    if (not isinstance(declared_checks, list) or any(not isinstance(value, str) for value in declared_checks)
            or set(declared_checks) != expected_checks or len(declared_checks) != len(expected_checks)):
        failures.append("customer execution chain required_checks 与发布策略不一致")
    expected_signature_policy = "trusted_directory" if trusted_directory is not None or require_trusted_signature else "hash_only"
    declared_signature_policy = chain.get("signature_policy", "hash_only")
    if declared_signature_policy != expected_signature_policy:
        failures.append("customer execution chain signature_policy 与发布策略不一致")
    if expected_signature_policy == "trusted_directory":
        if trusted_directory is None:
            failures.append("customer execution chain 要求受信目录但未提供目录")
        else:
            if chain.get("trusted_directory_id") != trusted_directory.get("directory_id"):
                failures.append("customer execution chain trusted_directory_id 不一致")
            if chain.get("trusted_directory_hash") != trusted_directory.get("directory_hash"):
                failures.append("customer execution chain trusted_directory_hash 不一致")
            if chain.get("signatures_verified") is not True:
                failures.append("customer execution chain 未声明所有回执签名已验证")
    declared_identity = chain.get("deployment_identity")
    declared_runner_summary_hash = chain.get("customer_runner_summary_hash")
    if declared_runner_summary_hash is not None and (not isinstance(declared_runner_summary_hash, str) or not _HASH.fullmatch(declared_runner_summary_hash)):
        failures.append("customer execution chain customer_runner_summary_hash 无效")
    if expected_runner_summary_hash is not None:
        if declared_runner_summary_hash != expected_runner_summary_hash:
            failures.append("customer execution chain 未绑定当前 runner summary")
    elif declared_runner_summary_hash is not None:
        failures.append("customer execution chain 声明了 runner summary，但发布未提供该摘要")
    normalized_chain_identity: dict[str, str] | None = None
    if declared_identity is None:
        if target == "production":
            failures.append("production customer execution chain 必须声明 deployment_identity")
    else:
        normalized_chain_identity, identity_failures = normalize_deployment_identity(
            declared_identity,
            label="customer execution chain deployment_identity",
        )
        failures.extend(identity_failures)
    if expected_deployment_identity is not None:
        expected_identity, expected_identity_failures = normalize_deployment_identity(
            expected_deployment_identity,
            label="expected customer execution deployment_identity",
        )
        failures.extend(expected_identity_failures)
        if expected_identity is not None:
            if normalized_chain_identity is None:
                failures.append("customer execution chain deployment identity 缺失，无法绑定 release identity")
            elif normalized_chain_identity != expected_identity:
                failures.append("customer execution chain deployment identity 与 release identity 不一致")
    for field, expected in (("release_batch_id", expected_release_batch_id), ("tenant_id", expected_tenant_id)):
        declared = chain.get(field)
        if declared is not None and (not isinstance(declared, str) or not _REFERENCE.fullmatch(declared)):
            failures.append(f"customer execution chain {field} 无效")
        if expected is not None and declared != expected:
            failures.append(f"customer execution chain {field} 与发布上下文不一致")
        if expected is None and declared is not None:
            failures.append(f"customer execution chain 声明了 {field}，但 bundle 未启用该约束")
    entries = chain.get("executions")
    if not isinstance(entries, list) or not entries:
        failures.append("customer execution chain executions 必须是非空数组")
    else:
        seen: set[str] = set()
        attempts: list[int] = []
        for entry in entries:
            if not isinstance(entry, dict):
                failures.append("customer execution chain execution entry 必须是对象")
                continue
            execution_id = entry.get("execution_id")
            if not isinstance(execution_id, str) or not _REFERENCE.fullmatch(execution_id) or execution_id in seen:
                failures.append("customer execution chain execution_id 缺失、无效或重复")
            else:
                seen.add(execution_id)
            receipt_digest = entry.get("receipt_hash")
            if not isinstance(receipt_digest, str) or not _HASH.fullmatch(receipt_digest):
                failures.append("customer execution chain receipt_hash 无效")
            filename = entry.get("filename")
            if not isinstance(filename, str) or Path(filename).name != filename:
                failures.append("customer execution chain filename 不安全")
            attempt = entry.get("attempt")
            if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1:
                failures.append("customer execution chain attempt 无效")
            else:
                attempts.append(attempt)
            if require_declared_scope:
                scope = entry.get("required_checks")
                if (not isinstance(scope, list) or any(not isinstance(value, str) for value in scope)
                        or set(scope) != expected_checks or len(scope) != len(expected_checks)):
                    failures.append("customer execution chain execution scope 与发布策略不一致")
            entry_runner_summary_hash = entry.get("customer_runner_summary_hash")
            if expected_runner_summary_hash is not None:
                if entry_runner_summary_hash != expected_runner_summary_hash:
                    failures.append("customer execution chain execution 未绑定当前 runner summary")
            elif entry_runner_summary_hash is not None:
                failures.append("customer execution chain execution 声明了 runner summary，但发布未提供该摘要")
            if expected_signature_policy == "trusted_directory":
                if entry.get("signature_present") is not True:
                    failures.append("customer execution chain execution 未声明签名已验证")
                if entry.get("signature_algorithm") != ED25519_SIGNATURE_ALGORITHM:
                    failures.append("customer execution chain execution 签名算法无效")
                if not isinstance(entry.get("signature_key_id"), str) or not _REFERENCE.fullmatch(entry["signature_key_id"]):
                    failures.append("customer execution chain execution signature_key_id 无效")
            entry_identity = entry.get("deployment_identity")
            normalized_entry_identity: dict[str, str] | None = None
            if entry_identity is None:
                if normalized_chain_identity is not None:
                    failures.append("customer execution chain execution deployment identity 缺失")
            else:
                normalized_entry_identity, entry_identity_failures = normalize_deployment_identity(
                    entry_identity,
                    label="customer execution chain execution deployment_identity",
                )
                failures.extend(entry_identity_failures)
            if normalized_chain_identity is None and normalized_entry_identity is not None:
                failures.append("customer execution chain execution 声明 deployment identity 但 chain 顶层缺失")
            elif normalized_chain_identity is not None and normalized_entry_identity is not None and normalized_entry_identity != normalized_chain_identity:
                failures.append("customer execution chain execution deployment identity 与 chain 顶层不一致")
        if attempts != list(range(1, len(entries) + 1)):
            failures.append("customer execution chain attempt 必须从 1 连续递增")
        if chain.get("attempt_count") != len(entries):
            failures.append("customer execution chain attempt_count 与 executions 不一致")
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                continue
            if index == 0:
                if entry.get("supersedes_execution_id") is not None:
                    failures.append("customer execution chain 第一次 attempt 不能 supersede 其他 execution")
                continue
            previous = entries[index - 1]
            if isinstance(previous, dict) and previous.get("lifecycle_status") != "superseded":
                failures.append("customer execution chain 非最新 attempt 必须标记为 superseded")
            if isinstance(previous, dict) and entry.get("supersedes_execution_id") != previous.get("execution_id"):
                failures.append("customer execution chain supersedes_execution_id 未指向上一 attempt")
            previous_time = _parse_time(previous.get("generated_at")) if isinstance(previous, dict) else None
            current_time = _parse_time(entry.get("generated_at"))
            if previous_time is None or current_time is None or current_time < previous_time:
                failures.append("customer execution chain generated_at 必须按 attempt 递增")
        if entries and isinstance(entries[-1], dict):
            if entries[-1].get("lifecycle_status") == "revoked":
                failures.append("customer execution chain 最新 attempt 已撤销")
            if entries[-1].get("status") != "passed":
                failures.append("customer execution chain 最新 attempt 必须为 passed")
            if normalized_chain_identity is not None and entries[-1].get("deployment_identity") != normalized_chain_identity:
                failures.append("customer execution chain 最新 receipt deployment identity 与 chain 顶层不一致")
    if chain.get("status") != "passed":
        failures.append("customer execution chain status 不是 passed")
    declared_failures = chain.get("failures")
    if chain.get("status") == "passed" and (not isinstance(declared_failures, list) or declared_failures):
        failures.append("customer execution chain 标记 passed 但包含 failures")
    if chain.get("latest_execution_id") != (entries[-1].get("execution_id") if isinstance(entries, list) and entries else None):
        failures.append("customer execution chain latest_execution_id 与 executions 不一致")
    if chain.get("latest_receipt_hash") != (entries[-1].get("receipt_hash") if isinstance(entries, list) and entries else None):
        failures.append("customer execution chain latest_receipt_hash 与 executions 不一致")
    generated = _parse_time(chain.get("generated_at"))
    current = now or datetime.now(timezone.utc)
    if generated is None or generated > current:
        failures.append("customer execution chain generated_at 无效")
    elif current - generated > timedelta(hours=max_age_hours):
        failures.append("customer execution chain 已过期")
    return not failures, failures


def main() -> int:
    parser = argparse.ArgumentParser(description="校验客户 execution receipt 生命周期链；不执行外部探针")
    parser.add_argument("--target", choices=("pilot", "production"), default="pilot")
    parser.add_argument("--receipt", action="append", type=Path, default=[])
    parser.add_argument("--receipt-dir", type=Path)
    parser.add_argument("--release-batch-id")
    parser.add_argument("--tenant-id")
    parser.add_argument("--require-check", action="append", default=[])
    parser.add_argument("--runner-summary-hash", help="将每份 execution receipt 绑定到 runner-summary.json 的 canonical SHA-256")
    parser.add_argument("--trusted-key-directory", type=Path)
    parser.add_argument("--expected-trust-directory-hash")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-age-hours", type=int, default=168)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    paths = list(args.receipt)
    if args.receipt_dir:
        paths.extend(sorted(args.receipt_dir.glob("*.json")))
    try:
        trusted_directory = None
        if args.trusted_key_directory:
            trusted_directory = load_trust_directory(args.trusted_key_directory, args.expected_trust_directory_hash)
        report = build_execution_chain(
            target=args.target,
            receipt_paths=paths,
            release_batch_id=args.release_batch_id,
            tenant_id=args.tenant_id,
            required_checks=args.require_check,
            expected_runner_summary_hash=args.runner_summary_hash,
            trusted_directory=trusted_directory,
            require_trusted_signature=trusted_directory is not None,
            max_age_hours=args.max_age_hours,
        )
        if args.output.exists():
            raise ValueError("拒绝覆盖已有 customer execution chain")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": report["status"], "chain_hash": report["chain_hash"], "failures": report["failures"]}, ensure_ascii=False, indent=2))
        return 0 if not args.strict or report["status"] == "passed" else 1
    except (OSError, ValueError) as exc:
        print(json.dumps({"chain_version": CHAIN_VERSION, "status": "invalid", "failures": [str(exc)]}, ensure_ascii=False, indent=2))
        return 1 if args.strict else 2


if __name__ == "__main__":
    raise SystemExit(main())
