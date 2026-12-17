"""Validate a customer-approved acceptance SLA policy without inventing approval facts."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from scripts.evidence_envelope import canonical_json


POLICY_VERSION = "customer-acceptance-sla-policy-v1"
ALLOWED_TARGETS = frozenset({"pilot", "production"})
ALLOWED_STATUSES = frozenset({"draft", "approved", "retired"})
_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def policy_hash(policy: Any) -> str:
    if not isinstance(policy, dict):
        raise ValueError("SLA policy 必须是 JSON 对象")
    body = {key: value for key, value in policy.items() if key != "policy_hash"}
    return hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()


def _parse_time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else None


def _valid_hours(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 8760


def seal_policy(policy: Any) -> dict[str, Any]:
    """Attach a canonical hash to an existing declaration without changing its status."""
    if not isinstance(policy, dict):
        raise ValueError("SLA policy 必须是 JSON 对象")
    sealed = {key: value for key, value in policy.items() if key != "policy_hash"}
    sealed["policy_hash"] = policy_hash(sealed)
    return sealed


def verify_policy(
    policy: Any,
    *,
    target: str | None = None,
    tenant_id: str | None = None,
    require_approved: bool = True,
    now: datetime | None = None,
) -> tuple[bool, list[str]]:
    failures: list[str] = []
    if not isinstance(policy, dict) or policy.get("policy_version") != POLICY_VERSION:
        return False, ["客户验收 SLA policy 版本不受支持"]
    if policy.get("policy_hash") != policy_hash(policy):
        failures.append("客户验收 SLA policy_hash 不匹配")
    if policy.get("target") not in ALLOWED_TARGETS:
        failures.append("客户验收 SLA target 无效")
    elif target is not None and policy.get("target") != target:
        failures.append("客户验收 SLA target 与当前发布目标不一致")
    actual_tenant = policy.get("tenant_id")
    if not isinstance(actual_tenant, str) or not _REFERENCE.fullmatch(actual_tenant):
        failures.append("客户验收 SLA tenant_id 无效")
    elif tenant_id is not None and actual_tenant != tenant_id:
        failures.append("客户验收 SLA tenant_id 与当前租户不一致")
    for field in ("policy_ref", "approval_reference"):
        value = policy.get(field)
        if not isinstance(value, str) or not _REFERENCE.fullmatch(value):
            failures.append(f"客户验收 SLA {field} 无效")
    for field in ("submission_hours", "remediation_hours"):
        if not _valid_hours(policy.get(field)):
            failures.append(f"客户验收 SLA {field} 必须是 1-8760 的整数")
    status = policy.get("status")
    if status not in ALLOWED_STATUSES:
        failures.append("客户验收 SLA status 无效")
    if require_approved and status != "approved":
        failures.append("客户验收 SLA policy 未获批准")

    current = now or datetime.now(timezone.utc)
    effective_from = _parse_time(policy.get("effective_from"))
    expires_at = _parse_time(policy.get("expires_at"))
    approved_at = _parse_time(policy.get("approved_at"))
    if effective_from is None:
        failures.append("客户验收 SLA effective_from 无效")
    elif effective_from > current + timedelta(minutes=5):
        failures.append("客户验收 SLA policy 尚未生效")
    if expires_at is None:
        failures.append("客户验收 SLA expires_at 无效")
    elif expires_at <= current:
        failures.append("客户验收 SLA policy 已过期")
    if effective_from is not None and expires_at is not None and expires_at <= effective_from:
        failures.append("客户验收 SLA 生效区间无效")
    if status == "approved":
        approved_by = policy.get("approved_by")
        if not isinstance(approved_by, str) or not _REFERENCE.fullmatch(approved_by):
            failures.append("客户验收 SLA approved_by 无效")
        if approved_at is None:
            failures.append("客户验收 SLA approved_at 无效")
        elif approved_at > current + timedelta(minutes=5):
            failures.append("客户验收 SLA approved_at 来自未来")
        elif effective_from is not None and approved_at > effective_from:
            failures.append("客户验收 SLA 批准时间晚于生效时间")
    return not failures, failures


def main() -> int:
    parser = argparse.ArgumentParser(description="封存或验证客户批准的验收 SLA policy")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="写出 canonical hash 已更新的 policy；不改变 status")
    parser.add_argument("--target", choices=sorted(ALLOWED_TARGETS))
    parser.add_argument("--tenant-id")
    parser.add_argument("--allow-draft", action="store_true")
    args = parser.parse_args()
    try:
        policy = json.loads(args.input.read_text(encoding="utf-8"))
        if args.output:
            policy = seal_policy(policy)
        valid, failures = verify_policy(
            policy,
            target=args.target,
            tenant_id=args.tenant_id,
            require_approved=not args.allow_draft,
        )
        if args.output:
            args.output.write_text(json.dumps(policy, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({
            "policy": "accepted" if valid else "blocked",
            "policy_ref": policy.get("policy_ref") if isinstance(policy, dict) else None,
            "policy_hash": policy.get("policy_hash") if isinstance(policy, dict) else None,
            "failures": failures,
        }, ensure_ascii=False, indent=2))
        return 0 if valid else 1
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"policy": "invalid", "failures": [str(exc)]}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
