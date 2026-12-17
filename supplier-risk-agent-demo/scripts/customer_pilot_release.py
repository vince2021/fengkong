"""Assemble a customer pilot release bundle and optional archive atomically.

This command only composes already-produced evidence. It never runs database,
OIDC, backup, migration, or business operations and refuses to overwrite an
existing output artifact.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any

from scripts.release_bundle_archive import build_archive_manifest
from scripts.release_evidence_age import DEFAULT_DELIVERY_MAX_AGE_HOURS, parse_evidence_age_hours, valid_delivery_max_age
from scripts.verify_release_bundle import build_bundle_verification


ASSEMBLY_VERSION = "customer-pilot-release-assembly-v1"


def _write_immutable(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise ValueError(f"拒绝覆盖已有 release artifact：{path.name}")
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    if temporary.exists():
        raise ValueError(f"临时输出已存在：{path.name}")
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def assemble_release(
    *,
    target: str,
    readiness_report_path: Path,
    preflight_report_path: Path,
    evidence_dir: Path,
    intake_manifest_path: Path,
    bundle_output_path: Path,
    archive_output_path: Path | None = None,
    release_id: str | None = None,
    archive_artifacts: dict[str, Path] | None = None,
    trust_directory_path: Path | None = None,
    expected_trust_directory_hash: str | None = None,
    review_receipt_path: Path | None = None,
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
    require_intake_evidence_binding: bool | None = None,
    require_event_lifecycle: bool | None = None,
    expected_tenant_id: str | None = None,
    retention_until: str | None = None,
    retention_policy_ref: str | None = None,
    require_independent_review: bool | None = None,
    require_archive: bool = False,
    now: datetime | None = None,
    postgres_evidence_path: Path | None = None,
    max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS,
) -> dict[str, Any]:
    if not valid_delivery_max_age(max_age_hours):
        raise ValueError("证据有效期须为 1 至 168 小时的整数")
    current = now or datetime.now(timezone.utc)
    resolved_archive_artifacts = dict(archive_artifacts or {})
    from scripts.postgres_release_binding import POSTGRES_ARCHIVE_KIND, POSTGRES_EVIDENCE_FILE
    postgres_path = postgres_evidence_path if postgres_evidence_path is not None else evidence_dir / POSTGRES_EVIDENCE_FILE
    if resolved_archive_artifacts.get(POSTGRES_ARCHIVE_KIND, postgres_path) != postgres_path:
        raise ValueError("postgres-business archive artifact 已指定为不同文件")
    resolved_archive_artifacts[POSTGRES_ARCHIVE_KIND] = postgres_path
    if release_event_log_path:
        existing_event_log = resolved_archive_artifacts.get("release-event-log")
        if existing_event_log is not None and existing_event_log != release_event_log_path:
            raise ValueError("release-event-log archive artifact 已指定为不同文件")
        resolved_archive_artifacts["release-event-log"] = release_event_log_path
    if customer_execution_receipt_path:
        existing_receipt = resolved_archive_artifacts.get("customer-execution-receipt")
        if existing_receipt is not None and existing_receipt != customer_execution_receipt_path:
            raise ValueError("customer-execution-receipt archive artifact 已指定为不同文件")
        resolved_archive_artifacts["customer-execution-receipt"] = customer_execution_receipt_path
    if customer_execution_chain_path:
        existing_chain = resolved_archive_artifacts.get("customer-execution-chain")
        if existing_chain is not None and existing_chain != customer_execution_chain_path:
            raise ValueError("customer-execution-chain archive artifact 已指定为不同文件")
        resolved_archive_artifacts["customer-execution-chain"] = customer_execution_chain_path
    if customer_runner_summary_path:
        existing_runner_summary = resolved_archive_artifacts.get("customer-runner-summary")
        if existing_runner_summary is not None and existing_runner_summary != customer_runner_summary_path:
            raise ValueError("customer-runner-summary archive artifact 已指定为不同文件")
        resolved_archive_artifacts["customer-runner-summary"] = customer_runner_summary_path
    if customer_rehearsal_verification_path:
        existing_rehearsal = resolved_archive_artifacts.get("customer-rehearsal-verification")
        if existing_rehearsal is not None and existing_rehearsal != customer_rehearsal_verification_path:
            raise ValueError("customer-rehearsal-verification archive artifact 已指定为不同文件")
        resolved_archive_artifacts["customer-rehearsal-verification"] = customer_rehearsal_verification_path
    if customer_acceptance_sla_policy_path:
        existing_sla_policy = resolved_archive_artifacts.get("customer-acceptance-sla-policy")
        if existing_sla_policy is not None and existing_sla_policy != customer_acceptance_sla_policy_path:
            raise ValueError("customer-acceptance-sla-policy archive artifact 已指定为不同文件")
        resolved_archive_artifacts["customer-acceptance-sla-policy"] = customer_acceptance_sla_policy_path
    if target == "production":
        # Production archive closure is derived from the same file-backed
        # inputs used by the bundle.  Keep the explicit archive-artifact CLI
        # for pilot/diagnostic flexibility, but do not let production callers
        # accidentally omit a supplied input from the archive index.
        if "custody" in resolved_archive_artifacts:
            existing_custody = resolved_archive_artifacts.get("custody-manifest")
            custody_path = resolved_archive_artifacts.pop("custody")
            if existing_custody is not None and existing_custody != custody_path:
                raise ValueError("custody-manifest archive artifact 已指定为不同文件")
            resolved_archive_artifacts["custody-manifest"] = custody_path
        production_archive_inputs = {
            "preflight": preflight_report_path,
            "intake-manifest": intake_manifest_path,
            "trust-directory": trust_directory_path,
            "review-receipt": review_receipt_path,
            "runtime-identity": runtime_identity_observation_path,
            "custody-manifest": custody_manifest_path,
        }
        for kind, path in production_archive_inputs.items():
            if path is None:
                continue
            existing = resolved_archive_artifacts.get(kind)
            if existing is not None and existing != path:
                raise ValueError(f"{kind} archive artifact 已指定为不同文件")
            resolved_archive_artifacts[kind] = path
    bundle = build_bundle_verification(
        target=target,
        expected_release_id=release_id,
        readiness_report_path=readiness_report_path,
        preflight_report_path=preflight_report_path,
        evidence_dir=evidence_dir,
        postgres_evidence_path=postgres_evidence_path,
        intake_manifest_path=intake_manifest_path,
        trust_directory_path=trust_directory_path,
        expected_trust_directory_hash=expected_trust_directory_hash,
        review_receipt_path=review_receipt_path,
        runtime_identity_observation_path=runtime_identity_observation_path,
        custody_manifest_path=custody_manifest_path,
        release_event_log_path=release_event_log_path,
        customer_execution_receipt_path=customer_execution_receipt_path,
        customer_execution_chain_path=customer_execution_chain_path,
        customer_runner_summary_path=customer_runner_summary_path,
        customer_rehearsal_verification_path=customer_rehearsal_verification_path,
        customer_acceptance_sla_policy_path=customer_acceptance_sla_policy_path,
        required_customer_checks=required_customer_checks,
        require_signed_preflight=require_signed_preflight,
        require_intake_evidence_binding=require_intake_evidence_binding,
        require_event_lifecycle=require_event_lifecycle,
        expected_tenant_id=expected_tenant_id,
        require_independent_review=require_independent_review,
        now=current, max_age_hours=max_age_hours,
    )
    max_age_hours = bundle["evidence_max_age_hours"]
    _write_immutable(bundle_output_path, bundle)
    archive: dict[str, Any] | None = None
    archive_status = "not_requested"
    failures = list(bundle.get("failures", []))
    archive_requested = require_archive or archive_output_path is not None
    if archive_requested:
        if bundle.get("status") != "passed":
            archive_status = "blocked"
        elif not archive_output_path or not release_id:
            archive_status = "blocked"
            failures.append("archive 需要 release_id 和 archive output")
        else:
            try:
                archive = build_archive_manifest(
                    release_id=release_id,
                    target=target,
                    bundle_path=bundle_output_path,
                    readiness_path=readiness_report_path,
                    artifact_paths=resolved_archive_artifacts,
                    tenant_id=expected_tenant_id,
                    retention_until=retention_until,
                    retention_policy_ref=retention_policy_ref,
                    require_bundle_artifacts=target == "production",
                    now=current, max_age_hours=max_age_hours,
                    generated_at=current.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                )
                _write_immutable(archive_output_path, archive)
                archive_status = "ready"
            except (OSError, ValueError) as exc:
                archive_status = "blocked"
                failures.append(f"archive: {str(exc)}")
    status = "passed" if bundle.get("status") == "passed" and (not archive_requested or archive_status == "ready") else "blocked"
    result: dict[str, Any] = {
        "assembly_version": ASSEMBLY_VERSION,
        "evidence_max_age_hours": max_age_hours,
        "generated_at": current.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "target": target,
        "status": status,
        "bundle_status": bundle.get("status"),
        "bundle_verification_hash": bundle.get("verification_hash"),
        "archive_status": archive_status,
        "archive_hash": archive.get("archive_hash") if archive else None,
        "failures": failures,
        "note": "只组装已有 evidence artifact；不执行数据库、OIDC、备份、迁移或业务操作。",
    }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="组装客户 pilot release bundle 和可选 archive，不执行外部操作")
    parser.add_argument("--target", choices=("pilot", "production"), default="pilot")
    parser.add_argument("--readiness-report", type=Path, required=True)
    parser.add_argument("--preflight-report", type=Path, required=True)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--postgres-evidence", type=Path)
    parser.add_argument("--intake-manifest", type=Path, required=True)
    parser.add_argument("--bundle-output", type=Path, required=True)
    parser.add_argument("--archive-output", type=Path)
    parser.add_argument("--release-id")
    parser.add_argument("--archive-artifact", action="append", default=[], metavar="KIND=PATH")
    parser.add_argument("--trust-directory", type=Path)
    parser.add_argument("--expected-trust-directory-hash")
    parser.add_argument("--review-receipt", type=Path)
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
    parser.add_argument("--require-intake-evidence-binding", action="store_true", help="要求 customer execution receipt/chain 的 evidence_hash 绑定 intake envelope")
    parser.add_argument("--require-event-lifecycle", action="store_true", help="要求 release event log 遵循 published/rollback/revoke 生命周期")
    parser.add_argument("--tenant-id")
    parser.add_argument("--retention-until")
    parser.add_argument("--retention-policy-ref")
    parser.add_argument("--require-independent-review", action="store_true")
    parser.add_argument("--require-archive", action="store_true")
    parser.add_argument("--max-age-hours", type=parse_evidence_age_hours, default=DEFAULT_DELIVERY_MAX_AGE_HOURS, help="证据有效期（1–168 小时）")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    try:
        archive_artifacts: dict[str, Path] = {}
        for spec in args.archive_artifact:
            kind, separator, raw_path = spec.partition("=")
            if not separator or not kind.strip() or not raw_path.strip() or kind.strip() in archive_artifacts:
                raise ValueError("--archive-artifact 必须使用唯一 KIND=PATH 格式")
            archive_artifacts[kind.strip()] = Path(raw_path)
        result = assemble_release(
            target=args.target,
            readiness_report_path=args.readiness_report,
            preflight_report_path=args.preflight_report,
            evidence_dir=args.evidence_dir,
            postgres_evidence_path=args.postgres_evidence,
            intake_manifest_path=args.intake_manifest,
            bundle_output_path=args.bundle_output,
            archive_output_path=args.archive_output,
            release_id=args.release_id,
            archive_artifacts=archive_artifacts,
            trust_directory_path=args.trust_directory,
            expected_trust_directory_hash=args.expected_trust_directory_hash,
            review_receipt_path=args.review_receipt,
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
            require_intake_evidence_binding=True if args.require_intake_evidence_binding else None,
            require_event_lifecycle=True if args.require_event_lifecycle else None,
            expected_tenant_id=args.tenant_id,
            retention_until=args.retention_until,
            retention_policy_ref=args.retention_policy_ref,
            require_independent_review=True if args.require_independent_review else None,
            require_archive=args.require_archive, max_age_hours=args.max_age_hours,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if not args.strict or result["status"] == "passed" else 1
    except (OSError, ValueError) as exc:
        print(json.dumps({"assembly_version": ASSEMBLY_VERSION, "status": "invalid", "failures": [str(exc)]}, ensure_ascii=False, indent=2))
        return 1 if args.strict else 2


if __name__ == "__main__":
    raise SystemExit(main())
