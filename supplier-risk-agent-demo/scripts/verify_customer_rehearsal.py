"""Verify two production execution chains as one hash-only rehearsal report.

This command validates customer-supplied chains only.  It never probes either
tenant and emits summaries without paths or receipt payloads.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
from typing import Any

from backend.evidence_signing_trust import load_trust_directory
from scripts.customer_execution_chain import execution_scope_hash, json_hash, verify_execution_chain
from scripts.customer_execution_receipt import normalize_deployment_identity


REPORT_VERSION = "customer-production-rehearsal-verification-v1"
REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
REQUIRED_CHECKS = frozenset({"oidc", "database", "backup_restore", "workspace_smoke"})


def _load(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"chain 无法读取：{type(exc).__name__}"
    if not isinstance(value, dict):
        return None, "chain 必须是 JSON 对象"
    return value, None


def verify_customer_rehearsal(
    chains: dict[str, Path],
    *,
    release_batch_id: str,
    trusted_directory: dict[str, Any] | None = None,
    require_trusted_signature: bool = True,
    now: datetime | None = None,
    max_age_hours: int = 168,
) -> dict[str, Any]:
    failures: list[str] = []
    summaries: list[dict[str, Any]] = []
    execution_ids: set[str] = set()
    scope_policy_hashes: set[str] = set()
    deployment_identity_hashes: set[str] = set()
    if not REFERENCE.fullmatch(release_batch_id):
        failures.append("release_batch_id 格式无效")
    normalized_chains = {str(tenant).strip(): path for tenant, path in chains.items() if str(tenant).strip()}
    if len(normalized_chains) != 2:
        failures.append("production rehearsal 必须提供两个不同租户 chain")
    current = now or datetime.now(timezone.utc)
    for tenant_id, path in sorted(normalized_chains.items()):
        if not REFERENCE.fullmatch(tenant_id):
            failures.append(f"tenant_id 格式无效：{tenant_id!r}")
            continue
        chain, error = _load(path)
        if error:
            failures.append(f"{tenant_id}: {error}")
            continue
        assert chain is not None
        valid, chain_failures = verify_execution_chain(
            chain,
            target="production",
            expected_release_batch_id=release_batch_id,
            expected_tenant_id=tenant_id,
            required_checks=REQUIRED_CHECKS,
            trusted_directory=trusted_directory,
            require_trusted_signature=require_trusted_signature,
            require_declared_scope=True,
            now=current,
            max_age_hours=max_age_hours,
        )
        if not valid:
            failures.extend([f"{tenant_id}: {failure}" for failure in chain_failures[:12]])
        _, identity_failures = normalize_deployment_identity(
            chain.get("deployment_identity"),
            label=f"{tenant_id} deployment_identity",
        ) if chain.get("deployment_identity") is not None else (None, ["production chain 缺少 deployment_identity"])
        if identity_failures:
            failures.extend([f"{tenant_id}: {failure}" for failure in identity_failures[:4]])
        declared_tenant = chain.get("tenant_id")
        if declared_tenant != tenant_id:
            failures.append(f"{tenant_id}: chain tenant_id 与输入租户不一致")
        for entry in chain.get("executions") if isinstance(chain.get("executions"), list) else []:
            if isinstance(entry, dict) and isinstance(entry.get("execution_id"), str):
                execution_id = entry["execution_id"]
                if execution_id in execution_ids:
                    failures.append(f"execution_id 跨租户重复：{execution_id}")
                execution_ids.add(execution_id)
        scope_policy_hashes.add(json_hash({
            "target": chain.get("target"),
            "required_checks": sorted(value for value in (chain.get("required_checks") or []) if isinstance(value, str)),
            "deployment_identity": chain.get("deployment_identity"),
            "execution_scopes": sorted({
                tuple(sorted(value for value in (entry.get("required_checks") or []) if isinstance(value, str)))
                for entry in (chain.get("executions") or [])
                if isinstance(entry, dict)
            }),
        }))
        deployment_identity_hashes.add(json_hash(chain.get("deployment_identity")))
        chain_digest = chain.get("chain_hash")
        summaries.append({
            "tenant_id": tenant_id,
            "status": "passed" if valid and chain.get("status") == "passed" else "blocked",
            "required_checks": sorted(value for value in (chain.get("required_checks") or []) if isinstance(value, str)),
            "attempt_count": chain.get("attempt_count") if isinstance(chain.get("attempt_count"), int) else 0,
            "latest_execution_id": str(chain.get("latest_execution_id") or ""),
            "chain_hash": chain_digest if isinstance(chain_digest, str) and re.fullmatch(r"[0-9a-f]{64}", chain_digest) else None,
            "scope_hash": execution_scope_hash(chain),
            "deployment_identity": chain.get("deployment_identity"),
            "signatures_verified": bool(chain.get("signatures_verified")),
        })
    if len(scope_policy_hashes) > 1:
        failures.append("双租户 execution scope summary 不一致")
    if len(deployment_identity_hashes) > 1:
        failures.append("双租户 deployment identity 不一致")
    if len(summaries) != 2:
        failures.append("双租户 rehearsal chain 数量不足")
    report: dict[str, Any] = {
        "report_version": REPORT_VERSION,
        "target": "production",
        "release_batch_id": release_batch_id,
        "trusted_signature_required": bool(require_trusted_signature),
        "trusted_directory_id": trusted_directory.get("directory_id") if trusted_directory else None,
        "trusted_directory_hash": trusted_directory.get("directory_hash") if trusted_directory else None,
        "generated_at": current.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "status": "passed" if not failures and all(item["status"] == "passed" for item in summaries) else "blocked",
        "tenant_count": len(summaries),
        "tenants": summaries,
        "failures": failures,
        "note": "仅校验两个客户 execution chain 的 hash、批次、租户、检查范围和签名摘要，不执行外部探针。",
    }
    report["report_hash"] = json_hash({key: value for key, value in report.items() if key != "report_hash"})
    return report


def verify_customer_rehearsal_report(
    report: Any,
    *,
    expected_release_batch_id: str | None = None,
    expected_tenant_id: str | None = None,
    expected_trust_directory_hash: str | None = None,
    require_passed: bool = True,
    now: datetime | None = None,
    max_age_hours: int = 168,
) -> tuple[bool, list[str]]:
    failures: list[str] = []
    if not isinstance(report, dict) or report.get("report_version") != REPORT_VERSION:
        return False, ["customer rehearsal verification 版本不受支持"]
    declared_hash = report.get("report_hash")
    if declared_hash != json_hash({key: value for key, value in report.items() if key != "report_hash"}):
        failures.append("customer rehearsal verification report_hash 不匹配")
    if report.get("target") != "production":
        failures.append("customer rehearsal verification target 必须是 production")
    identities = []
    for tenant in report.get("tenants") if isinstance(report.get("tenants"), list) else []:
        if not isinstance(tenant, dict):
            continue
        identity = tenant.get("deployment_identity")
        if identity is None:
            failures.append("customer rehearsal verification tenant 缺少 deployment_identity")
        else:
            normalized_identity, identity_failures = normalize_deployment_identity(
                identity,
                label="customer rehearsal verification deployment_identity",
            )
            if identity_failures:
                failures.extend(identity_failures[:4])
            elif normalized_identity is not None:
                identities.append(json_hash(normalized_identity))
    if identities and len(set(identities)) > 1:
        failures.append("customer rehearsal verification deployment identity 不一致")
    batch_id = report.get("release_batch_id")
    if not isinstance(batch_id, str) or not REFERENCE.fullmatch(batch_id):
        failures.append("customer rehearsal verification release_batch_id 无效")
    elif expected_release_batch_id is not None and batch_id != expected_release_batch_id:
        failures.append("customer rehearsal verification release_batch_id 与当前发布批次不一致")
    generated_at = report.get("generated_at")
    try:
        generated = datetime.fromisoformat(str(generated_at).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        generated = None
    current = now or datetime.now(timezone.utc)
    if generated is None or generated.tzinfo is None:
        failures.append("customer rehearsal verification generated_at 无效")
    elif generated > current + timedelta(minutes=5):
        failures.append("customer rehearsal verification 来自未来")
    elif current - generated > timedelta(hours=max_age_hours):
        failures.append("customer rehearsal verification 已过期")
    tenants = report.get("tenants")
    tenant_ids: list[str] = []
    if not isinstance(tenants, list) or len(tenants) != 2 or report.get("tenant_count") != 2:
        failures.append("customer rehearsal verification 必须包含两个租户摘要")
    else:
        for item in tenants:
            if not isinstance(item, dict):
                failures.append("customer rehearsal verification 租户摘要无效")
                continue
            tenant_id = item.get("tenant_id")
            if not isinstance(tenant_id, str) or not REFERENCE.fullmatch(tenant_id) or tenant_id in tenant_ids:
                failures.append("customer rehearsal verification tenant_id 缺失、无效或重复")
            else:
                tenant_ids.append(tenant_id)
            if item.get("status") != "passed":
                failures.append(f"customer rehearsal verification 租户未通过：{tenant_id}")
            scope = item.get("required_checks")
            if not isinstance(scope, list) or any(not isinstance(value, str) for value in scope) or len(scope) != len(REQUIRED_CHECKS) or set(scope) != REQUIRED_CHECKS:
                failures.append(f"customer rehearsal verification required_checks 不一致：{tenant_id}")
            for field in ("chain_hash", "scope_hash"):
                if not isinstance(item.get(field), str) or not re.fullmatch(r"[0-9a-f]{64}", item[field]):
                    failures.append(f"customer rehearsal verification {field} 无效：{tenant_id}")
            if report.get("trusted_signature_required") is True and item.get("signatures_verified") is not True:
                failures.append(f"customer rehearsal verification 签名未验证：{tenant_id}")
    if expected_tenant_id is not None and expected_tenant_id not in tenant_ids:
        failures.append("customer rehearsal verification 未包含当前发布租户")
    if report.get("trusted_signature_required") is not True:
        failures.append("customer rehearsal verification 未要求受信签名")
    directory_id = report.get("trusted_directory_id")
    if not isinstance(directory_id, str) or not REFERENCE.fullmatch(directory_id):
        failures.append("customer rehearsal verification trusted_directory_id 无效")
    directory_hash = report.get("trusted_directory_hash")
    if not isinstance(directory_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", directory_hash):
        failures.append("customer rehearsal verification trusted_directory_hash 无效")
    elif expected_trust_directory_hash is not None and directory_hash != expected_trust_directory_hash:
        failures.append("customer rehearsal verification trusted_directory_hash 与当前目录不一致")
    if require_passed and report.get("status") != "passed":
        failures.append("customer rehearsal verification status 不是 passed")
    declared_failures = report.get("failures")
    if report.get("status") == "passed" and (not isinstance(declared_failures, list) or declared_failures):
        failures.append("customer rehearsal verification 标记 passed 但包含 failures")
    return not failures, failures


def main() -> int:
    parser = argparse.ArgumentParser(description="校验双租户 production execution chain rehearsal")
    parser.add_argument("--tenant-chain", action="append", required=True, metavar="TENANT=PATH")
    parser.add_argument("--release-batch-id", required=True)
    parser.add_argument("--trusted-key-directory", type=Path)
    parser.add_argument("--expected-trust-directory-hash")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    try:
        chains: dict[str, Path] = {}
        for spec in args.tenant_chain:
            tenant_id, separator, raw_path = spec.partition("=")
            if not separator or tenant_id in chains:
                raise ValueError("--tenant-chain 必须使用唯一的 TENANT=PATH")
            chains[tenant_id] = Path(raw_path)
        trusted_directory = None
        if args.trusted_key_directory:
            trusted_directory = load_trust_directory(args.trusted_key_directory, args.expected_trust_directory_hash)
        report = verify_customer_rehearsal(
            chains,
            release_batch_id=args.release_batch_id,
            trusted_directory=trusted_directory,
            require_trusted_signature=True,
        )
        if args.output.exists():
            raise ValueError("拒绝覆盖已有 rehearsal verification")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": report["status"], "tenant_count": report["tenant_count"], "failures": report["failures"]}, ensure_ascii=False, indent=2))
        return 0 if not args.strict or report["status"] == "passed" else 1
    except (OSError, ValueError) as exc:
        print(json.dumps({"report_version": REPORT_VERSION, "status": "invalid", "failures": [str(exc)]}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
