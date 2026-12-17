"""Validate and envelope customer OIDC/backup/workspace evidence before upload."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from typing import Any

from scripts.evidence_envelope import build_envelope
from scripts.evidence_envelope import canonical_json, read_evidence_json
from scripts.pilot_readiness import EVIDENCE_SPECS, STRUCTURED_EVIDENCE, _status_for


KIND_TO_KEY = {
    "oidc": "oidc_e2e",
    "backup": "backup_restore",
    "workspace": "workspace_smoke",
}
EXECUTION_FIELDS = {"oidc": "test_run_id", "backup": "execution_id"}
SENSITIVE_KEY_FRAGMENTS = (
    "token",
    "secret",
    "password",
    "cookie",
    "authorization",
    "private_key",
    "connection_string",
    "database_url",
)
_OPAQUE_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_MAX_EVIDENCE_BYTES = 2 * 1024 * 1024


def _read_payload(path: Path) -> Any:
    # Nonblocking open prevents a supplied FIFO from hanging implementation
    # handoff. Check the opened descriptor, rather than trusting a prior stat.
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(descriptor, "rb") as source:
        metadata = os.fstat(source.fileno())
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError("evidence_file_not_regular")
        if metadata.st_size > _MAX_EVIDENCE_BYTES:
            raise ValueError("evidence_file_too_large")
        raw = source.read(_MAX_EVIDENCE_BYTES + 1)
        if len(raw) > _MAX_EVIDENCE_BYTES:
            raise ValueError("evidence_file_too_large")
    payload = read_evidence_json(raw.decode("utf-8"))
    pending = [(payload, 0)]
    while pending:
        value, depth = pending.pop()
        if isinstance(value, (dict, list)):
            if depth >= 64:
                raise ValueError("evidence_structure_too_deep")
            children = value.values() if isinstance(value, dict) else value
            pending.extend((child, depth + 1) for child in children)
    return payload


def _safe_opaque_reference(value: Any) -> bool:
    return isinstance(value, str) and bool(_OPAQUE_REFERENCE.fullmatch(value.strip()))


def backup_target_identity_hash(payload: Any) -> str | None:
    """Return a stable hash for the redacted restore target identity."""
    if not isinstance(payload, dict):
        return None
    target = payload.get("restore_target")
    if not isinstance(target, dict):
        return None
    values = {field: target.get(field) for field in ("host", "database", "schema")}
    if any(not _safe_opaque_reference(value) for value in values.values()):
        return None
    return hashlib.sha256(canonical_json(values).encode("utf-8")).hexdigest()


def valid_restore_verification_elapsed_ms(value: Any) -> bool:
    return type(value) is int and 1 <= value <= 2**53 - 1


def backup_restore_observation(payload: Any) -> dict[str, str | int] | None:
    """Return the signed backup observation without private execution details."""
    if not isinstance(payload, dict) or not isinstance(payload.get("restore_observation"), dict):
        return None
    observation = payload["restore_observation"]
    values = {
        "migration_head": observation.get("migration_head"),
        "decision_smoke_reference": observation.get("decision_smoke_reference"),
    }
    if any(not _safe_opaque_reference(value) for value in values.values()):
        return None
    projected: dict[str, str | int] = {key: value.strip() for key, value in values.items()}
    timing_key = "restore_verification_elapsed_ms"
    if timing_key in observation:
        duration = observation[timing_key]
        if not valid_restore_verification_elapsed_ms(duration):
            return None
        projected[timing_key] = duration
    return projected


def backup_restore_observation_hash(payload: Any) -> str | None:
    observation = backup_restore_observation(payload)
    if observation is None:
        return None
    return hashlib.sha256(canonical_json(observation).encode("utf-8")).hexdigest()


def _contains_sensitive_keys(value: Any, *, in_checks: bool = False, root: bool = True) -> bool:
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key)
            # Check labels such as token_refresh are part of the required schema,
            # not credentials; inspect their values without flagging the label.
            if not in_checks:
                normalized = key_text.lower().replace("-", "_")
                if any(fragment in normalized for fragment in SENSITIVE_KEY_FRAGMENTS):
                    return True
            if _contains_sensitive_keys(child, in_checks=in_checks or (root and key_text == "checks"), root=False):
                return True
    if isinstance(value, list):
        return any(_contains_sensitive_keys(child, in_checks=in_checks, root=False) for child in value)
    return False


def validate_customer_payload(
    kind: str,
    payload: Any,
    *,
    expected_tenant_id: str | None = None,
    expected_target: str | None = None,
    expected_execution_id: str | None = None,
) -> list[str]:
    if kind not in KIND_TO_KEY:
        return [f"unsupported evidence kind: {kind}"]
    if not isinstance(payload, dict):
        return ["customer evidence payload must be a JSON object"]
    spec = next(item for item in EVIDENCE_SPECS if item.key == KIND_TO_KEY[kind])
    status, reason, _ = _status_for(spec, payload)
    errors = [] if status == "passed" else [reason or f"evidence status={status}"]
    if "tenant_id" in payload and payload.get("tenant_id") is not None and not _safe_opaque_reference(payload.get("tenant_id")):
        errors.append("客户 evidence payload tenant_id 必须是安全 opaque 引用")
    if expected_tenant_id is not None and payload.get("tenant_id") != expected_tenant_id:
        errors.append("客户 evidence payload tenant_id 与当前租户不一致")
    if kind == "workspace" and expected_target is not None and payload.get("target") != expected_target:
        errors.append("workspace smoke target 与摄取目标不一致")
    if kind == "backup" and backup_target_identity_hash(payload) is None:
        errors.append("备份证据 restore_target 必须是安全 opaque host、database、schema 引用")
    if kind == "backup" and backup_restore_observation_hash(payload) is None:
        errors.append("备份证据 restore_observation 须有安全 migration_head、decision_smoke_reference 引用及有效的可选恢复耗时")
    execution_field = EXECUTION_FIELDS.get(kind)
    if execution_field and expected_execution_id is not None and payload.get(execution_field) != expected_execution_id:
        errors.append(f"{'OIDC' if kind == 'oidc' else 'backup'} {execution_field} 与执行编号不一致")
    if _contains_sensitive_keys(payload):
        errors.append("证据包含敏感字段，请在受控环境检查")
    return errors


def project_customer_payload(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Project a validated payload onto the fixed evidence contract."""
    contract = STRUCTURED_EVIDENCE[KIND_TO_KEY[kind]]
    fields = set(contract["required_fields"]) | {"schema_version", "passed", "tenant_id"}
    if kind == "workspace":
        fields.add("read_only")
    if kind == "backup":
        fields.add(EXECUTION_FIELDS[kind])
    minimal = {key: value for key, value in payload.items() if key in fields}
    minimal["checks"] = {key: payload["checks"][key] for key in contract["required_checks"]}
    for field, keys in (("restore_target", ("host", "database", "schema")),
                        ("runtime", ("environment", "auth_mode", "database_dialect", "migration_at_head"))):
        if field in minimal:
            minimal[field] = {key: minimal[field][key] for key in keys}
    if kind == "backup":
        minimal["restore_observation"] = backup_restore_observation(payload)
    return minimal


def main() -> int:
    parser = argparse.ArgumentParser(description="校验客户 OIDC/备份/workspace smoke 证据并生成 evidence envelope")
    parser.add_argument("--kind", choices=sorted(KIND_TO_KEY), required=True)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="校验通过后输出封套 JSON；失败时不会写出")
    parser.add_argument("--source", default="customer-environment")
    parser.add_argument("--commit-sha", default="customer-manual")
    parser.add_argument("--workflow-run")
    parser.add_argument("--execution-id", default=os.getenv("CUSTOMER_EXECUTION_ID"))
    parser.add_argument("--tenant-id", default=os.getenv("EVIDENCE_TENANT_ID"))
    parser.add_argument("--release-batch-id", default=os.getenv("RELEASE_BATCH_ID"))
    parser.add_argument("--target", choices=("pilot", "production"), help="workspace smoke 必须与该摄取目标一致")
    parser.add_argument("--signing-private-key", default=os.getenv("EVIDENCE_ED25519_PRIVATE_KEY"), help="可选 Base64 Ed25519 私钥；也可由受控包装器注入")
    parser.add_argument("--signing-key-id", default=os.getenv("EVIDENCE_SIGNING_KEY_ID"))
    args = parser.parse_args()
    try:
        payload = _read_payload(args.input)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        print(json.dumps({"valid": False, "errors": ["输入必须为不超过2MiB、嵌套不超过64层的UTF-8 JSON普通文件，不能使用符号链接；请修复后重试，原件保持不变。"]}, ensure_ascii=False))
        return 2

    errors = validate_customer_payload(
        args.kind,
        payload,
        expected_tenant_id=args.tenant_id,
        expected_target=args.target,
        expected_execution_id=args.execution_id,
    )
    if errors:
        print(json.dumps({"valid": False, "errors": errors}, ensure_ascii=False, indent=2))
        return 1
    envelope = build_envelope(
        project_customer_payload(args.kind, payload),
        source=args.source,
        commit_sha=args.commit_sha,
        workflow_run=args.workflow_run,
        tenant_id=args.tenant_id,
        release_batch_id=args.release_batch_id,
        signing_private_key=args.signing_private_key,
        signing_key_id=args.signing_key_id,
    )
    if args.output:
        try:
            with args.output.open("x", encoding="utf-8") as output:
                output.write(json.dumps(envelope, ensure_ascii=False, indent=2) + "\n")
        except OSError:
            print(json.dumps({"valid": False, "errors": ["输出不可创建或已存在"]}, ensure_ascii=False))
            return 2
    print(json.dumps({"valid": True, "kind": args.kind, "output": str(args.output) if args.output else None}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
