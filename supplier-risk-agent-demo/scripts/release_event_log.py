"""Build and verify a hash-only release event log.

The log is an observation/record artifact. It does not execute deployment,
revocation, rollback, or restore actions and never stores free-form payloads.
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any

from scripts.evidence_envelope import canonical_json
from backend.evidence_signing_trust import verify_trusted_evidence_key
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM, Ed25519Signer, public_key_fingerprint, verify_signature


EVENT_LOG_VERSION = "release-event-log-v1"
_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_RELEASE_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
_EVENT_TYPES = frozenset({
    "published",
    "revoked",
    "rollback_review_requested",
    "rollback_approved",
    "rollback_executed",
    "rollback_failed",
    "restored",
    # A governance write may return 503 after its commit acknowledgement was
    # lost.  Keep this operational fact in the existing hash-chain instead of
    # inventing a parallel approval/evidence schema.
    "model_governance_uncertain",
    "model_governance_reconciled",
})
_GOVERNANCE_RECONCILIATION_REASONS = frozenset({
    "governance_committed_confirmed",
    "governance_not_committed_confirmed",
})
MAX_EVENT_COUNT = 100
MAX_EVENT_LOG_AGE = timedelta(hours=168)


def _hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def _event_body(event: dict[str, Any]) -> dict[str, Any]:
    return {key: event.get(key) for key in (
        "event_id", "event_type", "occurred_at", "actor_ref", "actor_role",
        "change_ticket_ref", "reason_code", "resolution_ref", "previous_hash",
    ) if event.get(key) is not None}


def _signature_body(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_log_version": payload["event_log_version"],
        "release_id": payload["release_id"],
        "target": payload["target"],
        "release_batch_id": payload.get("release_batch_id"),
        "tenant_id": payload.get("tenant_id"),
        "log_hash": payload["log_hash"],
    }


def _lifecycle_failures(events: list[dict[str, Any]], *, require_start: bool) -> list[str]:
    """Check that rollback/revocation events follow an auditable lifecycle."""
    failures: list[str] = []
    state = "unpublished"
    transitions = {
        "published": {"unpublished"},
        "revoked": {"active"},
        "rollback_review_requested": {"active"},
        "rollback_approved": {"rollback_review_requested"},
        "rollback_executed": {"rollback_approved"},
        "rollback_failed": {"rollback_approved"},
        "restored": {"rollback_executed"},
    }
    for index, event in enumerate(events):
        event_type = event.get("event_type")
        allowed_states = transitions.get(event_type)
        if allowed_states is None:
            continue
        if state not in allowed_states:
            failures.append(f"事件 {index + 1} lifecycle 无效：{event_type} 不能从 {state} 状态发生")
            continue
        if event_type == "published":
            state = "active"
        elif event_type == "revoked":
            state = "revoked"
        elif event_type == "rollback_review_requested":
            state = "rollback_review_requested"
        elif event_type == "rollback_approved":
            state = "rollback_approved"
        elif event_type == "rollback_executed":
            state = "rollback_executed"
        elif event_type == "rollback_failed":
            state = "active"
        elif event_type == "restored":
            state = "active"
    if require_start and events and events[0].get("event_type") != "published":
        failures.append("production 事件日志必须以 published 事件开始")
    return failures


def _normalise_event(event: Any, *, previous_hash: str, index: int) -> dict[str, Any]:
    if not isinstance(event, dict):
        raise ValueError(f"第 {index + 1} 个事件必须是 JSON 对象")
    event_id = event.get("event_id")
    event_type = event.get("event_type")
    occurred_at = event.get("occurred_at")
    if not isinstance(event_id, str) or not _REFERENCE.fullmatch(event_id):
        raise ValueError(f"第 {index + 1} 个事件 event_id 无效")
    if event_type not in _EVENT_TYPES:
        raise ValueError(f"第 {index + 1} 个事件 event_type 不受支持")
    if _parse_timestamp(occurred_at) is None:
        raise ValueError(f"第 {index + 1} 个事件 occurred_at 必须包含时区")
    result: dict[str, Any] = {
        "event_id": event_id,
        "event_type": event_type,
        "occurred_at": occurred_at,
        "previous_hash": previous_hash,
    }
    for key in ("actor_ref", "actor_role", "change_ticket_ref", "reason_code"):
        value = event.get(key)
        if value is not None:
            if not isinstance(value, str) or not _REFERENCE.fullmatch(value):
                raise ValueError(f"第 {index + 1} 个事件 {key} 无效")
            result[key] = value
    resolution_ref = event.get("resolution_ref")
    if resolution_ref is not None:
        if not isinstance(resolution_ref, str) or not _REFERENCE.fullmatch(resolution_ref):
            raise ValueError(f"第 {index + 1} 个事件 resolution_ref 无效")
        result["resolution_ref"] = resolution_ref
    if event_type == "model_governance_uncertain":
        if result.get("reason_code") != "model_governance_unavailable":
            raise ValueError(f"第 {index + 1} 个治理不确定事件必须使用 model_governance_unavailable")
        if not result.get("change_ticket_ref"):
            raise ValueError(f"第 {index + 1} 个治理不确定事件缺少 change_ticket_ref")
        if result.get("resolution_ref") is not None:
            raise ValueError(f"第 {index + 1} 个治理不确定事件不能声明 resolution_ref")
    elif event_type == "model_governance_reconciled":
        if result.get("reason_code") not in _GOVERNANCE_RECONCILIATION_REASONS:
            raise ValueError(f"第 {index + 1} 个治理核对事件 reason_code 无效")
        if not result.get("change_ticket_ref"):
            raise ValueError(f"第 {index + 1} 个治理核对事件缺少 change_ticket_ref")
        if not result.get("resolution_ref"):
            raise ValueError(f"第 {index + 1} 个治理核对事件缺少 resolution_ref")
    result["event_hash"] = _hash(_event_body(result))
    return result


def _governance_reconciliation_failures(events: list[dict[str, Any]]) -> list[str]:
    """Require every uncertain governance write to be explicitly reconciled.

    The event log cannot prove the database state itself; it proves that the
    operator recorded the status/audit check before the release evidence was
    accepted.  ``resolution_ref`` points to the customer-controlled status or
    audit reference without copying sensitive payloads.
    """
    failures: list[str] = []
    pending: dict[str, int] = {}
    for index, event in enumerate(events):
        event_type = event.get("event_type")
        ticket = event.get("change_ticket_ref")
        if event_type == "model_governance_uncertain":
            if isinstance(ticket, str):
                pending[ticket] = pending.get(ticket, 0) + 1
        elif event_type == "model_governance_reconciled":
            if not isinstance(ticket, str):
                continue
            count = pending.get(ticket, 0)
            if count <= 0:
                failures.append(f"事件 {index + 1} 治理核对没有对应的不确定提交")
            elif count == 1:
                pending.pop(ticket, None)
            else:
                pending[ticket] = count - 1
    for ticket, count in sorted(pending.items()):
        failures.append(f"治理提交 {ticket} 仍有 {count} 个不确定结果未核对")
    return failures


def build_release_event_log(
    *,
    release_id: str,
    target: str,
    events: list[dict[str, Any]],
    release_batch_id: str | None = None,
    tenant_id: str | None = None,
    generated_at: str | None = None,
    signing_private_key: str | None = None,
    signing_key_id: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    if not _RELEASE_REFERENCE.fullmatch(release_id):
        raise ValueError("release_id 无效")
    if target not in {"pilot", "production"}:
        raise ValueError("target 必须是 pilot 或 production")
    if release_batch_id is not None and not _REFERENCE.fullmatch(release_batch_id):
        raise ValueError("release_batch_id 无效")
    if tenant_id is not None and not _REFERENCE.fullmatch(tenant_id):
        raise ValueError("tenant_id 无效")
    if not events or len(events) > MAX_EVENT_COUNT:
        raise ValueError(f"events 数量必须在 1 到 {MAX_EVENT_COUNT} 之间")
    current = now or datetime.now(timezone.utc)
    timestamp = generated_at or current.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    if _parse_timestamp(timestamp) is None:
        raise ValueError("generated_at 必须包含时区")
    normalised: list[dict[str, Any]] = []
    previous_hash = ""
    seen_ids: set[str] = set()
    previous_occurred_at: datetime | None = None
    for index, raw_event in enumerate(events):
        event = _normalise_event(raw_event, previous_hash=previous_hash, index=index)
        if event["event_id"] in seen_ids:
            raise ValueError("event_id 不能重复")
        seen_ids.add(event["event_id"])
        occurred_at = _parse_timestamp(event["occurred_at"])
        if previous_occurred_at is not None and occurred_at is not None and occurred_at < previous_occurred_at:
            raise ValueError("事件 occurred_at 必须按时间顺序排列")
        normalised.append(event)
        previous_hash = event["event_hash"]
        previous_occurred_at = occurred_at
    payload: dict[str, Any] = {
        "event_log_version": EVENT_LOG_VERSION,
        "generated_at": timestamp,
        "release_id": release_id,
        "target": target,
        "events": normalised,
    }
    if release_batch_id is not None:
        payload["release_batch_id"] = release_batch_id
    if tenant_id is not None:
        payload["tenant_id"] = tenant_id
    payload["log_hash"] = _hash(payload)
    if signing_key_id and not signing_private_key:
        raise ValueError("已配置 signing_key_id 但缺少事件日志签名私钥")
    if signing_private_key:
        if not signing_key_id or not signing_key_id.strip():
            raise ValueError("事件日志签名需要 signing_key_id")
        try:
            private_key = base64.b64decode(signing_private_key, validate=True)
        except (ValueError, TypeError) as exc:
            raise ValueError("事件日志签名私钥必须是 Base64") from exc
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


def verify_release_event_log(
    payload: Any,
    *,
    target: str | None = None,
    expected_release_id: str | None = None,
    expected_batch_id: str | None = None,
    expected_tenant_id: str | None = None,
    trusted_directory: dict[str, Any] | None = None,
    require_lifecycle: bool = False,
    now: datetime | None = None,
    max_age_hours: int = 168,
) -> tuple[bool, list[str]]:
    failures: list[str] = []
    if not isinstance(payload, dict) or payload.get("event_log_version") != EVENT_LOG_VERSION:
        return False, ["事件日志版本不受支持"]
    release_id = payload.get("release_id")
    if not isinstance(release_id, str) or not _RELEASE_REFERENCE.fullmatch(release_id):
        failures.append("release_id 无效")
    if target is not None and payload.get("target") != target:
        failures.append("事件日志 target 与发布目标不一致")
    if expected_release_id is not None and release_id != expected_release_id:
        failures.append("事件日志 release_id 与 archive 不一致")
    release_batch_id = payload.get("release_batch_id")
    if release_batch_id is not None and (not isinstance(release_batch_id, str) or not _REFERENCE.fullmatch(release_batch_id)):
        failures.append("事件日志 release_batch_id 无效")
    if expected_batch_id is not None and release_batch_id != expected_batch_id:
        failures.append("事件日志 release_batch_id 与 readiness/preflight 不一致")
    tenant_id = payload.get("tenant_id")
    if tenant_id is not None and (not isinstance(tenant_id, str) or not _REFERENCE.fullmatch(tenant_id)):
        failures.append("事件日志 tenant_id 无效")
    if expected_tenant_id is not None and tenant_id != expected_tenant_id:
        failures.append("事件日志 tenant_id 与当前租户不一致")
    generated_at = _parse_timestamp(payload.get("generated_at"))
    current = now or datetime.now(timezone.utc)
    if generated_at is None:
        failures.append("事件日志 generated_at 无效")
    elif generated_at > current + timedelta(minutes=5):
        failures.append("事件日志 generated_at 来自未来")
    elif current - generated_at > timedelta(hours=max_age_hours):
        failures.append("事件日志已过期")
    events = payload.get("events")
    if not isinstance(events, list) or not events or len(events) > MAX_EVENT_COUNT:
        failures.append("事件日志 events 数量无效")
        events = []
    previous_hash = ""
    seen_ids: set[str] = set()
    previous_occurred_at: datetime | None = None
    for index, event in enumerate(events):
        if not isinstance(event, dict):
            failures.append(f"事件 {index + 1} 格式无效")
            continue
        event_id = event.get("event_id")
        if event_id in seen_ids:
            failures.append(f"事件 {index + 1} event_id 重复")
        if isinstance(event_id, str):
            seen_ids.add(event_id)
        if event.get("event_type") not in _EVENT_TYPES:
            failures.append(f"事件 {index + 1} event_type 无效")
        elif event.get("event_type") == "model_governance_uncertain":
            if event.get("reason_code") != "model_governance_unavailable":
                failures.append(f"事件 {index + 1} 治理不确定事件 reason_code 无效")
            if not isinstance(event.get("change_ticket_ref"), str) or not _REFERENCE.fullmatch(event["change_ticket_ref"]):
                failures.append(f"事件 {index + 1} 治理不确定事件缺少有效 change_ticket_ref")
            if event.get("resolution_ref") is not None:
                failures.append(f"事件 {index + 1} 治理不确定事件不能声明 resolution_ref")
        elif event.get("event_type") == "model_governance_reconciled":
            if event.get("reason_code") not in _GOVERNANCE_RECONCILIATION_REASONS:
                failures.append(f"事件 {index + 1} 治理核对事件 reason_code 无效")
            if not isinstance(event.get("change_ticket_ref"), str) or not _REFERENCE.fullmatch(event["change_ticket_ref"]):
                failures.append(f"事件 {index + 1} 治理核对事件缺少有效 change_ticket_ref")
            if not isinstance(event.get("resolution_ref"), str) or not _REFERENCE.fullmatch(event["resolution_ref"]):
                failures.append(f"事件 {index + 1} 治理核对事件缺少有效 resolution_ref")
        occurred_at = event.get("occurred_at")
        occurred_at_value = _parse_timestamp(occurred_at)
        if occurred_at_value is None:
            failures.append(f"事件 {index + 1} occurred_at 无效")
        elif occurred_at_value > current + timedelta(minutes=5):
            failures.append(f"事件 {index + 1} occurred_at 来自未来")
        elif previous_occurred_at and occurred_at_value < previous_occurred_at:
            failures.append(f"事件 {index + 1} 时间顺序无效")
        if event.get("previous_hash") != previous_hash:
            failures.append(f"事件 {index + 1} previous_hash 不连续")
        if event.get("event_hash") != _hash(_event_body(event)):
            failures.append(f"事件 {index + 1} event_hash 不匹配")
        previous_hash = str(event.get("event_hash") or "")
        previous_occurred_at = occurred_at_value or previous_occurred_at
    if require_lifecycle:
        failures.extend(_lifecycle_failures(events, require_start=True))
    failures.extend(_governance_reconciliation_failures(events))
    expected_log_hash = _hash({key: value for key, value in payload.items() if key not in {"log_hash", "signature"}})
    if payload.get("log_hash") != expected_log_hash:
        failures.append("事件日志 log_hash 不匹配")
    signature = payload.get("signature")
    if trusted_directory is not None and signature is None:
        failures.append("事件日志缺少受信签名目录要求的数字签名")
    if signature is not None:
        if not isinstance(signature, dict) or signature.get("algorithm") != ED25519_SIGNATURE_ALGORITHM:
            failures.append("事件日志签名算法不受支持")
        else:
            body = _signature_body(payload)
            if signature.get("body") != body:
                failures.append("事件日志签名正文不匹配")
            public_key = signature.get("public_key")
            if signature.get("public_key_fingerprint") != public_key_fingerprint(public_key):
                failures.append("事件日志签名公钥指纹不匹配")
            if not verify_signature(ED25519_SIGNATURE_ALGORITHM, body, str(signature.get("value") or ""), public_key):
                failures.append("事件日志数字签名校验失败")
            if trusted_directory is not None:
                try:
                    trust_result = verify_trusted_evidence_key(trusted_directory, signature, as_of=current)
                except (TypeError, ValueError):
                    failures.append("事件日志受信签名目录无效")
                else:
                    if not trust_result.get("verified"):
                        failures.append(f"事件日志签名未通过受信目录：{trust_result.get('reason', 'unknown')}")
    return not failures, failures[:20]


def main() -> int:
    parser = argparse.ArgumentParser(description="生成或验证 hash-only release event log")
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--target", choices=("pilot", "production"), default="pilot")
    parser.add_argument("--events-json", type=Path, required=True, help="事件数组或包含 events 数组的 JSON 文件")
    parser.add_argument("--release-batch-id")
    parser.add_argument("--tenant-id")
    parser.add_argument("--signing-private-key", default=os.getenv("EVIDENCE_ED25519_PRIVATE_KEY"))
    parser.add_argument("--signing-key-id", default=os.getenv("EVIDENCE_SIGNING_KEY_ID"))
    parser.add_argument("--generated-at")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--require-lifecycle", action="store_true", help="要求事件按 published -> rollback/revoke 生命周期排列")
    args = parser.parse_args()
    try:
        source = json.loads(args.events_json.read_text(encoding="utf-8"))
        events = source.get("events") if isinstance(source, dict) else source
        if not isinstance(events, list):
            raise ValueError("events-json 必须是事件数组或包含 events 数组的对象")
        payload = build_release_event_log(
            release_id=args.release_id,
            target=args.target,
            events=events,
            release_batch_id=args.release_batch_id,
            tenant_id=args.tenant_id,
            generated_at=args.generated_at,
            signing_private_key=args.signing_private_key,
            signing_key_id=args.signing_key_id,
        )
        valid, failures = verify_release_event_log(
            payload,
            target=args.target,
            require_lifecycle=args.require_lifecycle or args.target == "production",
        )
        if not valid:
            raise ValueError("事件日志校验失败：" + "; ".join(failures))
        if args.output.exists():
            raise ValueError("拒绝覆盖已有事件日志")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": "ready", "log_hash": payload["log_hash"], "event_count": len(payload["events"])}, ensure_ascii=False))
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "blocked", "failures": [str(exc)]}, ensure_ascii=False))
        return 1 if args.strict else 2


if __name__ == "__main__":
    raise SystemExit(main())
