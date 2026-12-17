"""Create and verify a hash-only customer pilot acceptance record.

The record is intentionally an index of the customer-controlled exercise.  It
contains no OIDC tokens, database output, backup payloads, or object-storage
paths; those remain in the customer's restricted evidence system.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from scripts.customer_acceptance_sla_policy import verify_policy
from scripts.evidence_envelope import canonical_json, read_evidence_json
from scripts.deployment_identity import artifact_deployment_identity, bind_deployment_identities


ACCEPTANCE_VERSION = "customer-pilot-acceptance-v1"
ALLOWED_TARGETS = frozenset({"pilot", "production"})
ALLOWED_DECISIONS = frozenset({"accepted", "rejected", "conditional"})
ALLOWED_EVENT_TYPES = frozenset({
    "passed",
    "failed",
    "retry",
    "revoked",
    "rollback_requested",
    "rollback_approved",
    "rollback_executed",
    "rollback_failed",
})
_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_FAILURE_CODE = re.compile(r"^[a-z][a-z0-9_.-]{0,127}$")


def json_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def artifact_hash(path: Path) -> str:
    try:
        payload = read_evidence_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"artifact 无法读取：{type(exc).__name__}") from exc
    if not isinstance(payload, dict):
        raise ValueError("artifact 必须是 JSON 对象")
    return json_hash(payload)


def load_sla_policy_hash(path: Path, *, target: str, tenant_id: str) -> str:
    try:
        payload = read_evidence_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"客户验收 SLA policy 无法读取：{type(exc).__name__}") from exc
    valid, failures = verify_policy(payload, target=target, tenant_id=tenant_id)
    if not valid:
        raise ValueError("客户验收 SLA policy 无效：" + "; ".join(failures))
    return json_hash(payload)


def _parse_time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else None


def _reference(value: str, label: str) -> str:
    value = value.strip()
    if not _REFERENCE.fullmatch(value):
        raise ValueError(f"{label} 格式无效")
    return value


def build_acceptance(
    *,
    target: str,
    release_id: str,
    release_batch_id: str,
    tenant_id: str,
    decision: str,
    operator_id: str,
    approver_id: str,
    rationale: str,
    artifact_hashes: dict[str, str],
    events: list[dict[str, Any]] | None = None,
    acknowledged_failure_codes: list[str] | None = None,
    customer_execution_scope_hash: str | None = None,
    customer_acceptance_sla_policy_hash: str | None = None,
    accepted_at: str | None = None,
    deployment_identity: dict[str, str] | None = None,
) -> dict[str, Any]:
    if target not in ALLOWED_TARGETS:
        raise ValueError("target 必须是 pilot 或 production")
    if decision not in ALLOWED_DECISIONS:
        raise ValueError("decision 必须是 accepted、conditional 或 rejected")
    release_id = _reference(release_id, "release_id")
    release_batch_id = _reference(release_batch_id, "release_batch_id")
    tenant_id = _reference(tenant_id, "tenant_id")
    operator_id = _reference(operator_id, "operator_id")
    approver_id = _reference(approver_id, "approver_id")
    if operator_id == approver_id:
        raise ValueError("operator_id 与 approver_id 必须由不同责任人承担")
    if len(rationale.strip()) < 10:
        raise ValueError("验收理由至少需要 10 个字符")
    timestamp = accepted_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    accepted_timestamp = _parse_time(timestamp)
    if accepted_timestamp is None:
        raise ValueError("accepted_at 必须包含有效时区")
    if not artifact_hashes:
        raise ValueError("至少需要绑定一个 artifact")
    normalized_artifacts = {}
    for kind, value in sorted(artifact_hashes.items()):
        if not isinstance(kind, str) or not _REFERENCE.fullmatch(kind):
            raise ValueError("artifact kind 格式无效")
        if not isinstance(value, str) or not _SHA256.fullmatch(value):
            raise ValueError(f"artifact {kind} 必须是 SHA-256")
        normalized_artifacts[kind] = value
    normalized_events: list[dict[str, Any]] = []
    previous_event_at: datetime | None = None
    for event in events or []:
        if not isinstance(event, dict) or event.get("event_type") not in ALLOWED_EVENT_TYPES:
            raise ValueError("event_type 不受支持")
        event_at = _parse_time(event.get("occurred_at"))
        if event_at is None:
            raise ValueError("事件 occurred_at 必须包含有效时区")
        if event_at > accepted_timestamp:
            raise ValueError("事件 occurred_at 不得晚于 accepted_at")
        if previous_event_at is not None and event_at < previous_event_at:
            raise ValueError("事件 occurred_at 必须按时间顺序排列")
        previous_event_at = event_at
        actor_id = _reference(str(event.get("actor_id") or ""), "event actor_id")
        note = str(event.get("note") or "").strip()
        if len(note) > 240:
            raise ValueError("事件 note 不能超过 240 个字符")
        normalized_events.append({
            "event_type": event["event_type"],
            "occurred_at": event_at.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "actor_id": actor_id,
            "note": note,
        })
    normalized_failure_codes = sorted(set(acknowledged_failure_codes or []))
    if any(not isinstance(code, str) or not _FAILURE_CODE.fullmatch(code) for code in normalized_failure_codes):
        raise ValueError("acknowledged_failure_codes 必须是小写 failure code")
    if customer_execution_scope_hash is not None and not _SHA256.fullmatch(customer_execution_scope_hash):
        raise ValueError("customer_execution_scope_hash 必须是 SHA-256")
    if customer_acceptance_sla_policy_hash is not None and not _SHA256.fullmatch(customer_acceptance_sla_policy_hash):
        raise ValueError("customer_acceptance_sla_policy_hash 必须是 SHA-256")
    record: dict[str, Any] = {
        "acceptance_version": ACCEPTANCE_VERSION,
        "target": target,
        "release_id": release_id,
        "release_batch_id": release_batch_id,
        "tenant_id": tenant_id,
        "decision": decision,
        "operator_id": operator_id,
        "approver_id": approver_id,
        "accepted_at": timestamp,
        "rationale": rationale.strip(),
        "artifact_hashes": normalized_artifacts,
        "events": normalized_events,
        "acknowledged_failure_codes": normalized_failure_codes,
    }
    if customer_execution_scope_hash is not None:
        record["customer_execution_scope_hash"] = customer_execution_scope_hash
    if customer_acceptance_sla_policy_hash is not None:
        record["customer_acceptance_sla_policy_hash"] = customer_acceptance_sla_policy_hash
    identity, failures = bind_deployment_identities([("验收记录", deployment_identity)], required=target == "production")
    if failures:
        raise ValueError("; ".join(failures))
    if identity is not None:
        record["deployment_identity"] = identity
    record["acceptance_hash"] = json_hash(record)
    return record


def verify_acceptance(
    record: Any,
    *,
    target: str,
    release_id: str | None = None,
    release_batch_id: str | None = None,
    tenant_id: str | None = None,
    expected_artifact_hashes: dict[str, str] | None = None,
    expected_customer_execution_scope_hash: str | None = None,
    expected_customer_acceptance_sla_policy_hash: str | None = None,
    expected_deployment_identity: dict[str, str] | None = None,
    now: datetime | None = None,
    max_age_hours: int = 168,
    require_accepted: bool = False,
    reject_unexpected_artifacts: bool = False,
) -> tuple[bool, list[str]]:
    failures: list[str] = []
    if not isinstance(record, dict) or record.get("acceptance_version") != ACCEPTANCE_VERSION:
        return False, ["客户联演验收记录版本不受支持"]
    if record.get("acceptance_hash") != json_hash({key: value for key, value in record.items() if key != "acceptance_hash"}):
        failures.append("客户联演验收记录哈希不匹配")
    if record.get("target") != target:
        failures.append("验收记录 target 与当前目标不一致")
    identity_sources = [("验收记录", record.get("deployment_identity"))]
    if expected_deployment_identity is not None:
        identity_sources.insert(0, ("release", expected_deployment_identity))
    _, identity_failures = bind_deployment_identities(identity_sources, required=target == "production")
    failures.extend(identity_failures)
    for field, expected in (("release_id", release_id), ("release_batch_id", release_batch_id), ("tenant_id", tenant_id)):
        value = record.get(field)
        if not isinstance(value, str) or not _REFERENCE.fullmatch(value):
            failures.append(f"验收记录 {field} 无效")
        elif expected is not None and value != expected:
            failures.append(f"验收记录 {field} 与当前发布不一致")
    if record.get("decision") not in ALLOWED_DECISIONS:
        failures.append("验收记录 decision 不受支持")
    if not isinstance(record.get("operator_id"), str) or not isinstance(record.get("approver_id"), str):
        failures.append("验收记录缺少责任人")
    elif record["operator_id"] == record["approver_id"]:
        failures.append("验收记录 operator 与 approver 不能相同")
    if len(str(record.get("rationale") or "").strip()) < 10:
        failures.append("验收记录理由过短")
    accepted_at = _parse_time(record.get("accepted_at"))
    current = now or datetime.now(timezone.utc)
    if accepted_at is None:
        failures.append("验收记录 accepted_at 无效")
    else:
        if accepted_at > current + timedelta(minutes=5):
            failures.append("验收记录来自未来")
        elif current - accepted_at > timedelta(hours=max_age_hours):
            failures.append("验收记录已过期")
    hashes = record.get("artifact_hashes")
    if not isinstance(hashes, dict) or not hashes:
        failures.append("验收记录缺少 artifact_hashes")
    else:
        for kind, value in hashes.items():
            if not isinstance(kind, str) or not _REFERENCE.fullmatch(kind) or not isinstance(value, str) or not _SHA256.fullmatch(value):
                failures.append(f"验收记录 artifact {kind!r} 无效")
        for kind, expected in (expected_artifact_hashes or {}).items():
            if hashes.get(kind) != expected:
                failures.append(f"验收记录 artifact {kind} 未绑定当前文件")
        if reject_unexpected_artifacts:
            unexpected = sorted(set(hashes) - set(expected_artifact_hashes or {}))
            if unexpected:
                failures.append("验收记录包含未对账 artifact：" + ",".join(unexpected[:10]))
    events = record.get("events")
    if not isinstance(events, list):
        failures.append("验收记录 events 必须是数组")
    else:
        previous_event_at: datetime | None = None
        for event in events:
            if not isinstance(event, dict) or event.get("event_type") not in ALLOWED_EVENT_TYPES:
                failures.append("验收记录包含不受支持的事件")
                continue
            event_at = _parse_time(event.get("occurred_at"))
            if event_at is None:
                failures.append("验收记录事件 occurred_at 无效")
            else:
                if event_at > current + timedelta(minutes=5):
                    failures.append("验收记录事件 occurred_at 来自未来")
                if accepted_at is not None and event_at > accepted_at:
                    failures.append("验收记录事件不得晚于 accepted_at")
                if previous_event_at is not None and event_at < previous_event_at:
                    failures.append("验收记录事件 occurred_at 必须按时间顺序排列")
                previous_event_at = event_at
            actor_id = event.get("actor_id")
            if not isinstance(actor_id, str) or not _REFERENCE.fullmatch(actor_id):
                failures.append("验收记录事件 actor_id 无效")
            note = event.get("note")
            if not isinstance(note, str) or len(note) > 240:
                failures.append("验收记录事件 note 无效")
    acknowledged = record.get("acknowledged_failure_codes", [])
    if not isinstance(acknowledged, list) or len(set(acknowledged)) != len(acknowledged):
        failures.append("验收记录 acknowledged_failure_codes 必须是无重复数组")
    else:
        for code in acknowledged:
            if not isinstance(code, str) or not _FAILURE_CODE.fullmatch(code):
                failures.append(f"验收记录 failure code 无效：{code!r}")
    actual_scope_hash = record.get("customer_execution_scope_hash")
    if actual_scope_hash is not None and (not isinstance(actual_scope_hash, str) or not _SHA256.fullmatch(actual_scope_hash)):
        failures.append("验收记录 customer_execution_scope_hash 无效")
    if expected_customer_execution_scope_hash is not None and actual_scope_hash != expected_customer_execution_scope_hash:
        failures.append("验收记录未绑定当前 customer execution scope")
    actual_sla_policy_hash = record.get("customer_acceptance_sla_policy_hash")
    if actual_sla_policy_hash is not None and (not isinstance(actual_sla_policy_hash, str) or not _SHA256.fullmatch(actual_sla_policy_hash)):
        failures.append("验收记录 customer_acceptance_sla_policy_hash 无效")
    if expected_customer_acceptance_sla_policy_hash is not None and actual_sla_policy_hash != expected_customer_acceptance_sla_policy_hash:
        failures.append("验收记录未绑定当前 customer acceptance SLA policy")
    if require_accepted and record.get("decision") != "accepted":
        failures.append("生产验收记录未达到 accepted")
    return not failures, failures


def main() -> int:
    parser = argparse.ArgumentParser(description="生成或验证 hash-only 客户联演验收记录")
    parser.add_argument("--target", choices=sorted(ALLOWED_TARGETS), default="pilot")
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--release-batch-id", required=True)
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--decision", choices=sorted(ALLOWED_DECISIONS))
    parser.add_argument("--operator-id")
    parser.add_argument("--approver-id")
    parser.add_argument("--rationale")
    parser.add_argument("--artifact", action="append", default=[], metavar="KIND=PATH")
    parser.add_argument("--event", action="append", default=[], metavar="TYPE,AT,ACTOR,NOTE")
    parser.add_argument("--acknowledge-failure-code", action="append", default=[], metavar="CODE")
    parser.add_argument("--customer-execution-scope-hash")
    parser.add_argument("--customer-acceptance-sla-policy", type=Path)
    parser.add_argument("--accepted-at")
    parser.add_argument("--deployment-identity", type=Path, help="非敏感部署版本 JSON；验证时作为独立期望值")
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--expected-artifact", action="append", default=[], metavar="KIND=SHA256")
    parser.add_argument("--expected-customer-execution-scope-hash")
    parser.add_argument("--require-accepted", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        identity = read_evidence_json(args.deployment_identity.read_text(encoding="utf-8")) if args.deployment_identity else None
        if args.verify:
            record = read_evidence_json(args.verify.read_text(encoding="utf-8"))
            expected = {}
            for spec in args.expected_artifact:
                kind, sep, digest = spec.partition("=")
                if not sep:
                    raise ValueError("--expected-artifact 必须使用 KIND=SHA256")
                expected[kind] = digest
            expected_sla_policy_hash = load_sla_policy_hash(
                args.customer_acceptance_sla_policy,
                target=args.target,
                tenant_id=args.tenant_id,
            ) if args.customer_acceptance_sla_policy else None
            passed, failures = verify_acceptance(
                record,
                target=args.target,
                release_id=args.release_id,
                release_batch_id=args.release_batch_id,
                tenant_id=args.tenant_id,
                expected_artifact_hashes=expected,
                expected_customer_execution_scope_hash=args.expected_customer_execution_scope_hash,
                expected_customer_acceptance_sla_policy_hash=expected_sla_policy_hash,
                expected_deployment_identity=identity,
                require_accepted=args.require_accepted,
            )
            print(json.dumps({"acceptance": "passed" if passed else "blocked", "failures": failures}, ensure_ascii=False, indent=2))
            return 0 if passed else 1
        artifacts = {}
        identity_sources = [("--deployment-identity", identity)] if identity is not None else []
        for spec in args.artifact:
            kind, sep, raw_path = spec.partition("=")
            if not sep or kind in artifacts:
                raise ValueError("--artifact 必须使用唯一的 KIND=PATH")
            artifacts[kind] = artifact_hash(Path(raw_path))
            artifact = read_evidence_json(Path(raw_path).read_text(encoding="utf-8"))
            artifact_identity, failures = artifact_deployment_identity(artifact, kind, required=args.target == "production")
            if failures:
                raise ValueError("; ".join(failures))
            if artifact_identity is not None:
                identity_sources.append((kind, artifact_identity))
        identity, failures = bind_deployment_identities(identity_sources, required=args.target == "production")
        if failures:
            raise ValueError("; ".join(failures))
        events = []
        for spec in args.event:
            parts = spec.split(",", 3)
            if len(parts) != 4:
                raise ValueError("--event 必须使用 TYPE,AT,ACTOR,NOTE")
            events.append({"event_type": parts[0], "occurred_at": parts[1], "actor_id": parts[2], "note": parts[3]})
        sla_policy_hash = load_sla_policy_hash(
            args.customer_acceptance_sla_policy,
            target=args.target,
            tenant_id=args.tenant_id,
        ) if args.customer_acceptance_sla_policy else None
        record = build_acceptance(
            target=args.target,
            release_id=args.release_id,
            release_batch_id=args.release_batch_id,
            tenant_id=args.tenant_id,
            decision=args.decision or "",
            operator_id=args.operator_id or "",
            approver_id=args.approver_id or "",
            rationale=args.rationale or "",
            artifact_hashes=artifacts,
            events=events,
            acknowledged_failure_codes=args.acknowledge_failure_code,
            customer_execution_scope_hash=args.customer_execution_scope_hash,
            customer_acceptance_sla_policy_hash=sla_policy_hash,
            accepted_at=args.accepted_at,
            deployment_identity=identity,
        )
        rendered = json.dumps(record, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.write_text(rendered, encoding="utf-8")
        else:
            print(rendered, end="")
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"acceptance": "invalid", "failures": [str(exc)]}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
