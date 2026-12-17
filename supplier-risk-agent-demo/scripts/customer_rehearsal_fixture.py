"""Create a non-evidence plan for a two-tenant production rehearsal.

The output is deliberately blocked and contains no customer result.  It is a
checklist/shape contract for a controlled runner, never a release artifact.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Iterable

from scripts.customer_execution_chain import CHAIN_VERSION, json_hash


FIXTURE_VERSION = "customer-production-rehearsal-fixture-v1"
REQUIRED_CHECKS = ("backup_restore", "database", "oidc", "workspace_smoke")


def build_rehearsal_fixture(*, tenant_ids: Iterable[str], release_batch_id: str, generated_at: str | None = None) -> dict[str, Any]:
    tenants = sorted({str(value).strip() for value in tenant_ids if str(value).strip()})
    if len(tenants) != 2:
        raise ValueError("production rehearsal fixture 必须恰好包含两个不同租户")
    if not release_batch_id.strip():
        raise ValueError("release_batch_id 不能为空")
    timestamp = generated_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("generated_at 必须是 ISO-8601 时间") from exc
    if parsed.tzinfo is None:
        raise ValueError("generated_at 必须包含时区")
    entries = []
    for tenant_id in tenants:
        chain = {
            "chain_version": CHAIN_VERSION,
            "target": "production",
            "release_batch_id": release_batch_id,
            "tenant_id": tenant_id,
            "required_checks": list(REQUIRED_CHECKS),
            "signature_policy": "trusted_directory",
            "signatures_verified": False,
            "generated_at": timestamp,
            "status": "blocked",
            "attempt_count": 0,
            "latest_execution_id": None,
            "latest_receipt_hash": None,
            "executions": [],
            "failures": ["fixture_only_no_customer_receipt"],
            "note": "仅供双租户 production rehearsal 准备；没有客户执行结果，禁止作为发布证据。",
        }
        chain["chain_hash"] = json_hash(chain)
        entries.append({
            "tenant_id": tenant_id,
            "required_checks": list(REQUIRED_CHECKS),
            "execution_chain_template": chain,
            "operator_actions": [
                "由客户 runner 生成每次真实执行的 signed receipt",
                "将 receipt scope 与本模板的 required_checks 精确比对",
                "分别验证跨租户读取拒绝并保留 hash-only 结果",
                "完成独立复核和客户验收后再组装 production bundle",
            ],
        })
    return {
        "fixture_version": FIXTURE_VERSION,
        "fixture_only": True,
        "prohibited_for_release": True,
        "target": "production",
        "release_batch_id": release_batch_id,
        "generated_at": timestamp,
        "tenant_count": 2,
        "tenants": entries,
        "note": "该文件是 rehearsal 计划和结构模板，不是 OIDC、数据库、备份恢复、KMS 或 RLS 的执行证明。",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="生成双租户 production rehearsal 非证据 fixture")
    parser.add_argument("--tenant-id", action="append", required=True, help="恰好传入两次")
    parser.add_argument("--release-batch-id", required=True)
    parser.add_argument("--generated-at")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        fixture = build_rehearsal_fixture(
            tenant_ids=args.tenant_id,
            release_batch_id=args.release_batch_id,
            generated_at=args.generated_at,
        )
        if args.output.exists():
            raise ValueError("拒绝覆盖已有 rehearsal fixture")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": "fixture_only", "tenant_count": fixture["tenant_count"]}, ensure_ascii=False))
        return 0
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "invalid", "failures": [str(exc)]}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
