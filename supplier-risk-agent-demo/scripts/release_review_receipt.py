"""Create and verify an independent release review receipt.

The receipt is a small, portable governance artifact.  It binds a human
review decision to the exact readiness report hash without storing evidence
payloads or credentials.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from scripts.evidence_envelope import canonical_json, read_evidence_json
from scripts.deployment_identity import bind_deployment_identities, report_deployment_identity


RECEIPT_VERSION = "release-review-receipt-v1"
ALLOWED_ROLES = frozenset({"auditor", "release_manager", "risk_governance"})
ALLOWED_TARGETS = frozenset({"pilot", "production"})
_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def report_hash(report: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(report).encode("utf-8")).hexdigest()


def receipt_hash(receipt: dict[str, Any]) -> str:
    content = {key: value for key, value in receipt.items() if key != "receipt_hash"}
    return hashlib.sha256(canonical_json(content).encode("utf-8")).hexdigest()


def json_artifact_hash(path: Path) -> str:
    try:
        payload = read_evidence_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"runtime identity artifact 无法读取：{type(exc).__name__}") from exc
    if not isinstance(payload, dict):
        raise ValueError("runtime identity artifact 必须是 JSON 对象")
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def intake_evidence_hashes(path: Path) -> dict[str, str]:
    try:
        manifest = read_evidence_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"intake manifest 无法读取：{type(exc).__name__}") from exc
    if not isinstance(manifest, dict) or not isinstance(manifest.get("entries"), list):
        raise ValueError("intake manifest entries 必须是数组")
    result: dict[str, str] = {}
    for entry in manifest["entries"]:
        if not isinstance(entry, dict) or entry.get("status") != "accepted":
            continue
        kind = (
            "backup_restore" if entry.get("kind") == "backup"
            else "oidc" if entry.get("kind") == "oidc"
            else "workspace_smoke" if entry.get("kind") == "workspace"
            else None
        )
        digest = entry.get("envelope_hash")
        if kind and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest):
            result[kind] = digest
    return result


def build_receipt(
    report: dict[str, Any],
    *,
    target: str,
    reviewer_id: str,
    reviewer_role: str,
    decision: str,
    rationale: str,
    independent: bool,
    reviewed_at: str | None = None,
    runtime_identity_observation_hash: str | None = None,
    customer_execution_receipt_hash: str | None = None,
    customer_execution_chain_hash: str | None = None,
    customer_execution_scope_hash: str | None = None,
    customer_rehearsal_verification_hash: str | None = None,
    customer_acceptance_sla_policy_hash: str | None = None,
    customer_acceptance_hash: str | None = None,
    customer_runner_summary_hash: str | None = None,
    customer_evidence_hashes: dict[str, str] | None = None,
    release_event_log_hash: str | None = None,
    release_batch_id: str | None = None,
    handoff_hash: str | None = None,
) -> dict[str, Any]:
    if target not in ALLOWED_TARGETS:
        raise ValueError("复核目标必须是 pilot 或 production")
    if not reviewer_id.strip():
        raise ValueError("复核人标识不能为空")
    if reviewer_role not in ALLOWED_ROLES:
        raise ValueError("复核人角色不受支持")
    if decision not in {"approved", "rejected"}:
        raise ValueError("复核结论必须是 approved 或 rejected")
    if decision == "approved" and not independent:
        raise ValueError("通过发布必须由独立复核人确认")
    if len(rationale.strip()) < 10:
        raise ValueError("复核理由至少需要 10 个字符")
    timestamp = reviewed_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    parsed = _parse_time(timestamp)
    if parsed is None:
        raise ValueError("reviewed_at 必须包含有效时区")
    report_batch_id = report.get("release_batch_id")
    if report_batch_id is not None and (not isinstance(report_batch_id, str) or not _REFERENCE.fullmatch(report_batch_id)):
        raise ValueError("readiness release_batch_id 格式无效")
    if release_batch_id is None and isinstance(report_batch_id, str):
        release_batch_id = report_batch_id
    elif release_batch_id is not None:
        release_batch_id = release_batch_id.strip()
        if not _REFERENCE.fullmatch(release_batch_id):
            raise ValueError("release_batch_id 格式无效")
        if report_batch_id is not None and release_batch_id != report_batch_id:
            raise ValueError("release_batch_id 与 readiness 报告不一致")
    receipt = {
        "receipt_version": RECEIPT_VERSION,
        "report_version": report.get("report_version"),
        "report_hash": report_hash(report),
        "target": target,
        "reviewer_id": reviewer_id.strip(),
        "reviewer_role": reviewer_role,
        "reviewed_at": timestamp,
        "decision": decision,
        "independent": bool(independent),
        "rationale": rationale.strip(),
    }
    if runtime_identity_observation_hash is not None:
        if not isinstance(runtime_identity_observation_hash, str) or len(runtime_identity_observation_hash) != 64:
            raise ValueError("runtime identity observation hash 必须是 SHA-256")
        receipt["runtime_identity_observation_hash"] = runtime_identity_observation_hash
    for field, value in (
        ("customer_execution_receipt_hash", customer_execution_receipt_hash),
        ("customer_execution_chain_hash", customer_execution_chain_hash),
        ("customer_execution_scope_hash", customer_execution_scope_hash),
        ("customer_rehearsal_verification_hash", customer_rehearsal_verification_hash),
        ("customer_acceptance_sla_policy_hash", customer_acceptance_sla_policy_hash),
        ("customer_acceptance_hash", customer_acceptance_hash),
        ("customer_runner_summary_hash", customer_runner_summary_hash),
    ):
        if value is not None:
            if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                raise ValueError(f"{field} 必须是 SHA-256")
            receipt[field] = value
    if release_event_log_hash is not None:
        if not isinstance(release_event_log_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", release_event_log_hash):
            raise ValueError("release_event_log_hash 必须是 SHA-256")
        receipt["release_event_log_hash"] = release_event_log_hash
    if customer_evidence_hashes is not None:
        if not isinstance(customer_evidence_hashes, dict) or any(
            not isinstance(kind, str) or not _REFERENCE.fullmatch(kind) or not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
            for kind, value in customer_evidence_hashes.items()
        ):
            raise ValueError("customer_evidence_hashes 必须是 kind 到 SHA-256 的映射")
        receipt["customer_evidence_hashes"] = dict(sorted(customer_evidence_hashes.items()))
    if release_batch_id is not None:
        receipt["release_batch_id"] = release_batch_id
    identity, failures = report_deployment_identity(report, "readiness", required=target == "production")
    if failures:
        raise ValueError("; ".join(failures))
    if identity is not None:
        receipt["deployment_identity"] = identity
    if handoff_hash is not None:
        if not isinstance(handoff_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", handoff_hash):
            raise ValueError("handoff_hash 必须是 SHA-256")
        receipt["handoff_hash"] = handoff_hash
    receipt["receipt_hash"] = receipt_hash(receipt)
    return receipt


def verify_receipt(
    receipt: Any,
    report: dict[str, Any],
    *,
    target: str,
    now: datetime | None = None,
    max_age_hours: int = 168,
    require_approval: bool = True,
    runtime_identity_observation_hash: str | None = None,
    reject_unbound_runtime_hash: bool = False,
    customer_execution_receipt_hash: str | None = None,
    customer_execution_chain_hash: str | None = None,
    customer_execution_scope_hash: str | None = None,
    customer_rehearsal_verification_hash: str | None = None,
    customer_acceptance_sla_policy_hash: str | None = None,
    reject_unbound_customer_execution: bool = False,
    reject_unbound_customer_rehearsal: bool = False,
    reject_unbound_customer_sla_policy: bool = False,
    customer_acceptance_hash: str | None = None,
    reject_unbound_customer_acceptance: bool = False,
    customer_runner_summary_hash: str | None = None,
    reject_unbound_customer_runner_summary: bool = False,
    customer_evidence_hashes: dict[str, str] | None = None,
    reject_unbound_customer_evidence: bool = False,
    release_event_log_hash: str | None = None,
    reject_unbound_release_event_log: bool = False,
    expected_handoff_hash: str | None = None,
) -> tuple[bool, list[str]]:
    failures: list[str] = []
    if not isinstance(receipt, dict) or receipt.get("receipt_version") != RECEIPT_VERSION:
        return False, ["复核回执版本不受支持"]
    if receipt.get("receipt_hash") != receipt_hash(receipt):
        failures.append("复核回执哈希不匹配")
    handoff_hash = receipt.get("handoff_hash")
    if handoff_hash is not None and (not isinstance(handoff_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", handoff_hash)):
        failures.append("复核回执 handoff_hash 无效")
    if expected_handoff_hash is not None and handoff_hash != expected_handoff_hash:
        failures.append("复核回执未绑定当前 handoff")
    if receipt.get("report_hash") != report_hash(report):
        failures.append("复核回执未绑定当前 readiness 报告")
    if receipt.get("report_version") != report.get("report_version"):
        failures.append("复核回执与报告版本不匹配")
    if receipt.get("target") != target:
        failures.append("复核回执目标与发布目标不匹配")
    identity, identity_failures = report_deployment_identity(report, "readiness", required=target == "production")
    failures.extend(identity_failures)
    _, identity_failures = bind_deployment_identities(
        [("readiness", identity), ("复核回执", receipt.get("deployment_identity"))],
        required=target == "production",
    )
    failures.extend(identity_failures)
    report_batch_id = report.get("release_batch_id")
    receipt_batch_id = receipt.get("release_batch_id")
    if report_batch_id is not None and (not isinstance(report_batch_id, str) or not _REFERENCE.fullmatch(report_batch_id)):
        failures.append("readiness release_batch_id 格式无效")
    if receipt_batch_id is not None and (not isinstance(receipt_batch_id, str) or not _REFERENCE.fullmatch(receipt_batch_id)):
        failures.append("复核回执 release_batch_id 格式无效")
    if report_batch_id is not None and receipt_batch_id != report_batch_id:
        failures.append("复核回执 release_batch_id 与 readiness 不一致")
    if report_batch_id is None and receipt_batch_id is not None:
        failures.append("复核回执声明了 release_batch_id，但 readiness 未声明")
    if not isinstance(receipt.get("reviewer_id"), str) or not receipt["reviewer_id"].strip():
        failures.append("复核回执缺少 reviewer_id")
    if receipt.get("reviewer_role") not in ALLOWED_ROLES:
        failures.append("复核回执 reviewer_role 不受支持")
    if len(str(receipt.get("rationale") or "").strip()) < 10:
        failures.append("复核回执理由过短")
    if require_approval and receipt.get("decision") != "approved":
        failures.append("复核回执未批准发布")
    if require_approval and receipt.get("independent") is not True:
        failures.append("复核回执未声明独立复核")
    reviewed_at = _parse_time(receipt.get("reviewed_at"))
    current = now or datetime.now(timezone.utc)
    if reviewed_at is None:
        failures.append("复核回执 reviewed_at 无效")
    else:
        if reviewed_at > current + timedelta(minutes=5):
            failures.append("复核回执来自未来")
        elif current - reviewed_at > timedelta(hours=max_age_hours):
            failures.append("复核回执已过期")
    if receipt.get("decision") == "approved":
        signing_key_ids = {
            ((item.get("provenance") or {}).get("signature") or {}).get("key_id")
            for item in report.get("checks", [])
            if isinstance(item, dict) and isinstance(item.get("provenance"), dict)
        }
        if receipt.get("reviewer_id") in signing_key_ids:
            failures.append("复核人不能与证据签发 key id 相同")
    receipt_runtime_hash = receipt.get("runtime_identity_observation_hash")
    if runtime_identity_observation_hash is not None:
        if receipt_runtime_hash != runtime_identity_observation_hash:
            failures.append("复核回执未绑定当前 runtime identity observation")
    elif reject_unbound_runtime_hash and receipt_runtime_hash is not None:
        failures.append("复核回执声明了 runtime identity observation，但 bundle 未提供该 artifact")
    for field, expected in (
        ("customer_execution_receipt_hash", customer_execution_receipt_hash),
        ("customer_execution_chain_hash", customer_execution_chain_hash),
        ("customer_execution_scope_hash", customer_execution_scope_hash),
    ):
        actual = receipt.get(field)
        if expected is not None:
            if actual != expected:
                failures.append(f"复核回执未绑定当前 {field}")
        elif reject_unbound_customer_execution and actual is not None:
            failures.append(f"复核回执声明了 {field}，但 bundle 未提供该 artifact")
    actual_rehearsal_hash = receipt.get("customer_rehearsal_verification_hash")
    if customer_rehearsal_verification_hash is not None:
        if actual_rehearsal_hash != customer_rehearsal_verification_hash:
            failures.append("复核回执未绑定当前 customer_rehearsal_verification_hash")
    elif reject_unbound_customer_rehearsal and actual_rehearsal_hash is not None:
        failures.append("复核回执声明了 customer_rehearsal_verification_hash，但 bundle 未提供该 artifact")
    actual_sla_policy_hash = receipt.get("customer_acceptance_sla_policy_hash")
    if customer_acceptance_sla_policy_hash is not None:
        if actual_sla_policy_hash != customer_acceptance_sla_policy_hash:
            failures.append("复核回执未绑定当前 customer_acceptance_sla_policy_hash")
    elif reject_unbound_customer_sla_policy and actual_sla_policy_hash is not None:
        failures.append("复核回执声明了 customer_acceptance_sla_policy_hash，但 bundle 未提供该 artifact")
    actual_acceptance_hash = receipt.get("customer_acceptance_hash")
    if customer_acceptance_hash is not None:
        if actual_acceptance_hash != customer_acceptance_hash:
            failures.append("复核回执未绑定当前 customer_acceptance_hash")
    elif reject_unbound_customer_acceptance and actual_acceptance_hash is not None:
        failures.append("复核回执声明了 customer_acceptance_hash，但 bundle 未提供该 artifact")
    actual_runner_summary_hash = receipt.get("customer_runner_summary_hash")
    if customer_runner_summary_hash is not None:
        if actual_runner_summary_hash != customer_runner_summary_hash:
            failures.append("复核回执未绑定当前 customer_runner_summary_hash")
    elif reject_unbound_customer_runner_summary and actual_runner_summary_hash is not None:
        failures.append("复核回执声明了 customer_runner_summary_hash，但 bundle 未提供该 artifact")
    actual_evidence_hashes = receipt.get("customer_evidence_hashes")
    if customer_evidence_hashes is not None:
        if actual_evidence_hashes != customer_evidence_hashes:
            failures.append("复核回执未绑定当前 customer evidence envelope hashes")
    elif reject_unbound_customer_evidence and actual_evidence_hashes is not None:
        failures.append("复核回执声明了 customer_evidence_hashes，但 bundle 未提供该证据映射")
    actual_event_log_hash = receipt.get("release_event_log_hash")
    if release_event_log_hash is not None:
        if actual_event_log_hash != release_event_log_hash:
            failures.append("复核回执未绑定当前 release_event_log_hash")
    elif reject_unbound_release_event_log and actual_event_log_hash is not None:
        failures.append("复核回执声明了 release_event_log_hash，但 bundle 未提供该事件日志")
    return not failures, failures


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def main() -> int:
    parser = argparse.ArgumentParser(description="生成或验证 readiness 发布独立复核回执")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify", type=Path, help="验证指定回执 JSON")
    parser.add_argument("--target", choices=sorted(ALLOWED_TARGETS), default="pilot")
    parser.add_argument("--reviewer-id")
    parser.add_argument("--reviewer-role", choices=sorted(ALLOWED_ROLES))
    parser.add_argument("--decision", choices=["approved", "rejected"])
    parser.add_argument("--rationale")
    parser.add_argument("--independent", action="store_true")
    parser.add_argument("--reviewed-at")
    parser.add_argument("--handoff-hash", help="复核过的固定交接包 SHA-256；CI 续办时必需")
    parser.add_argument("--runtime-identity-observation", type=Path)
    parser.add_argument("--customer-execution-receipt", type=Path)
    parser.add_argument("--customer-execution-chain", type=Path)
    parser.add_argument("--customer-execution-scope-hash")
    parser.add_argument("--customer-rehearsal-verification", type=Path)
    parser.add_argument("--customer-acceptance-sla-policy", type=Path)
    parser.add_argument("--customer-acceptance", type=Path)
    parser.add_argument("--customer-runner-summary", type=Path, help="将独立复核回执绑定到 runner-summary.json")
    parser.add_argument("--release-event-log", type=Path, help="将独立复核回执绑定到 release event log（含治理提交核对事件）")
    parser.add_argument("--intake-manifest", type=Path, help="将独立复核回执绑定到 accepted intake envelope hashes")
    args = parser.parse_args()
    try:
        report = read_evidence_json(args.report.read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            raise ValueError("readiness 报告必须是 JSON 对象")
        if args.verify:
            receipt = read_evidence_json(args.verify.read_text(encoding="utf-8"))
            passed, failures = verify_receipt(
                receipt,
                report,
                expected_handoff_hash=args.handoff_hash,
                target=args.target,
                customer_rehearsal_verification_hash=json_artifact_hash(args.customer_rehearsal_verification) if args.customer_rehearsal_verification else None,
                customer_acceptance_sla_policy_hash=json_artifact_hash(args.customer_acceptance_sla_policy) if args.customer_acceptance_sla_policy else None,
                customer_evidence_hashes=intake_evidence_hashes(args.intake_manifest) if args.intake_manifest else None,
                reject_unbound_customer_evidence=bool(args.intake_manifest),
                customer_runner_summary_hash=json_artifact_hash(args.customer_runner_summary) if args.customer_runner_summary else None,
                reject_unbound_customer_runner_summary=bool(args.customer_runner_summary),
                release_event_log_hash=json_artifact_hash(args.release_event_log) if args.release_event_log else None,
            )
            print(json.dumps({"review": "passed" if passed else "blocked", "failures": failures}, ensure_ascii=False, indent=2))
            return 0 if passed else 1
        receipt = build_receipt(
            report,
            handoff_hash=args.handoff_hash,
            target=args.target,
            reviewer_id=args.reviewer_id or "",
            reviewer_role=args.reviewer_role or "",
            decision=args.decision or "",
            rationale=args.rationale or "",
            independent=args.independent,
            reviewed_at=args.reviewed_at,
            runtime_identity_observation_hash=json_artifact_hash(args.runtime_identity_observation) if args.runtime_identity_observation else None,
            customer_execution_receipt_hash=json_artifact_hash(args.customer_execution_receipt) if args.customer_execution_receipt else None,
            customer_execution_chain_hash=json_artifact_hash(args.customer_execution_chain) if args.customer_execution_chain else None,
            customer_execution_scope_hash=args.customer_execution_scope_hash,
            customer_rehearsal_verification_hash=json_artifact_hash(args.customer_rehearsal_verification) if args.customer_rehearsal_verification else None,
            customer_acceptance_sla_policy_hash=json_artifact_hash(args.customer_acceptance_sla_policy) if args.customer_acceptance_sla_policy else None,
            customer_acceptance_hash=json_artifact_hash(args.customer_acceptance) if args.customer_acceptance else None,
            customer_runner_summary_hash=json_artifact_hash(args.customer_runner_summary) if args.customer_runner_summary else None,
            customer_evidence_hashes=intake_evidence_hashes(args.intake_manifest) if args.intake_manifest else None,
            release_event_log_hash=json_artifact_hash(args.release_event_log) if args.release_event_log else None,
        )
        rendered = json.dumps(receipt, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.write_text(rendered, encoding="utf-8")
        else:
            print(rendered, end="")
        return 0
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"review": "invalid", "failures": [str(exc)]}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
