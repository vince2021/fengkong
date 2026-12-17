"""Create a safe, hash-only archive index for a verified release bundle."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from scripts.evidence_envelope import canonical_json, read_evidence_json
from scripts.deployment_identity import report_deployment_identity
from scripts.pilot_release_gate import bundle_archive_artifact_kinds, bundle_customer_execution_id, verify_bundle_report


ARCHIVE_VERSION = "release-evidence-archive-v1"
_RELEASE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def json_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _load_json(path: Path, label: str) -> dict[str, Any]:
    try:
        payload = read_evidence_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label} 无法读取：{type(exc).__name__}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"{label} 必须是 JSON 对象")
    return payload


def _artifact_hash(path: Path, kind: str) -> str:
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"归档 artifact 不存在或不能是符号链接：{kind}")
    try:
        payload = read_evidence_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"归档 artifact 不是有效 JSON：{kind} ({type(exc).__name__})") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"归档 artifact 必须是 JSON 对象：{kind}")
    return json_hash(payload)


def build_archive_manifest(
    *,
    release_id: str,
    target: str,
    bundle_path: Path,
    readiness_path: Path,
    artifact_paths: dict[str, Path] | None = None,
    generated_at: str | None = None,
    tenant_id: str | None = None,
    execution_id: str | None = None,
    retention_until: str | None = None,
    retention_policy_ref: str | None = None,
    now: datetime | None = None,
    require_bundle_artifacts: bool | None = None,
    max_age_hours: int = 168,
) -> dict[str, Any]:
    if target not in {"pilot", "production"}:
        raise ValueError("target 必须是 pilot 或 production")
    if not _RELEASE_ID.fullmatch(release_id):
        raise ValueError("release_id 只能包含字母、数字、点、下划线和连字符，长度不超过 80")
    if tenant_id is not None and not _REFERENCE.fullmatch(tenant_id):
        raise ValueError("tenant_id 无效")
    if execution_id is not None and not _REFERENCE.fullmatch(execution_id):
        raise ValueError("execution_id 无效")
    if retention_policy_ref is not None and not _REFERENCE.fullmatch(retention_policy_ref):
        raise ValueError("retention_policy_ref 无效")
    require_bundle_artifacts = target == "production" if require_bundle_artifacts is None else require_bundle_artifacts
    readiness = _load_json(readiness_path, "readiness 报告")
    bundle = _load_json(bundle_path, "release bundle")
    current = now or datetime.now(timezone.utc)
    bundle_passed, bundle_failures = verify_bundle_report(bundle, readiness, target=target, now=current, max_age_hours=max_age_hours)
    if not bundle_passed:
        raise ValueError("release bundle 未通过：" + "; ".join(bundle_failures[:8]))
    timestamp = generated_at or current.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("generated_at 不是有效时间") from exc
    if parsed.tzinfo is None:
        raise ValueError("generated_at 必须包含时区")
    if retention_until is not None:
        try:
            retention_parsed = datetime.fromisoformat(retention_until.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("retention_until 不是有效时间") from exc
        if retention_parsed.tzinfo is None:
            raise ValueError("retention_until 必须包含时区")
        if retention_parsed <= parsed:
            raise ValueError("retention_until 必须晚于 generated_at")

    paths = {"readiness": readiness_path, "bundle-verification": bundle_path}
    for kind, path in (artifact_paths or {}).items():
        if not isinstance(kind, str) or not kind.strip():
            raise ValueError("artifact kind 不能为空")
        if kind in paths:
            raise ValueError(f"artifact kind 重复：{kind}")
        paths[kind] = path
    if require_bundle_artifacts:
        missing_bundle_kinds = sorted(bundle_archive_artifact_kinds(bundle) - set(paths))
        if missing_bundle_kinds:
            raise ValueError("archive 缺少 bundle 声明的 artifact：" + ",".join(missing_bundle_kinds))
    seen_filenames: set[str] = set()
    artifacts: list[dict[str, str]] = []
    for kind, path in sorted(paths.items()):
        filename = path.name
        if not filename or filename in seen_filenames:
            raise ValueError(f"artifact filename 重复或无效：{kind}")
        seen_filenames.add(filename)
        artifacts.append({"kind": kind, "filename": filename, "content_hash": _artifact_hash(path, kind)})
    expected_postgres = bundle["artifacts"]["postgres_business_envelope_hash"]
    postgres_entries = [item for item in artifacts if item["kind"] == "postgres-business"]
    if len(postgres_entries) != 1 or postgres_entries[0]["content_hash"] != expected_postgres:
        raise ValueError("archive postgres-business artifact 与 bundle 不一致或缺失")
    bundle_batch = (bundle.get("artifacts") or {}).get("release_batch_id")
    bundle_execution_id = bundle_customer_execution_id(bundle["artifacts"])
    if execution_id is not None and bundle_execution_id != execution_id:
        raise ValueError("release bundle 与 archive execution_id 不一致")
    effective_execution_id = bundle_execution_id
    readiness_batch = readiness.get("release_batch_id")
    if bundle_batch is not None and (not isinstance(bundle_batch, str) or not _REFERENCE.fullmatch(bundle_batch)):
        raise ValueError("release bundle release_batch_id 无效")
    if readiness_batch is not None and (not isinstance(readiness_batch, str) or not _REFERENCE.fullmatch(readiness_batch)):
        raise ValueError("readiness release_batch_id 无效")
    if bundle_batch != readiness_batch:
        raise ValueError("release bundle 与 readiness release_batch_id 不一致")
    manifest: dict[str, Any] = {
        "archive_version": ARCHIVE_VERSION,
        "generated_at": timestamp,
        "release_id": release_id,
        "target": target,
        "status": "ready",
        "bundle_verification_hash": bundle["verification_hash"],
        "readiness_report_hash": json_hash(readiness),
        "artifacts": artifacts,
        "rollback": {
            "status": "not_executed",
            "previous_release_required": True,
            "note": "归档索引不执行回滚；正式回滚必须由受保护发布流程引用上一通过版本并单独复核。",
        },
    }
    if isinstance(readiness_batch, str):
        manifest["release_batch_id"] = readiness_batch
    if effective_execution_id is not None:
        manifest["execution_id"] = effective_execution_id
    identity, identity_failures = report_deployment_identity(readiness, "readiness", required=target == "production")
    if identity_failures:
        raise ValueError("; ".join(identity_failures))
    identity = identity or bundle["artifacts"].get("deployment_identity")
    if identity is not None:
        manifest["deployment_identity"] = identity
    if tenant_id is not None:
        manifest["tenant_id"] = tenant_id
    if retention_until is not None:
        manifest["retention_until"] = retention_until
    if retention_policy_ref is not None:
        manifest["retention_policy_ref"] = retention_policy_ref
    manifest["archive_hash"] = json_hash(manifest)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="为已通过的 release bundle 生成不含 payload 的归档索引")
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--target", choices=("pilot", "production"), default="pilot")
    parser.add_argument("--bundle-verification", type=Path, required=True)
    parser.add_argument("--readiness-report", type=Path, required=True)
    parser.add_argument("--artifact", action="append", default=[], metavar="KIND=PATH", help="可选安全 JSON artifact；只记录文件名和 canonical hash")
    parser.add_argument("--generated-at")
    parser.add_argument("--tenant-id")
    parser.add_argument("--execution-id")
    parser.add_argument("--retention-until")
    parser.add_argument("--retention-policy-ref")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    try:
        artifact_paths: dict[str, Path] = {}
        for spec in args.artifact:
            kind, separator, raw_path = spec.partition("=")
            if not separator or not kind.strip() or not raw_path.strip():
                raise ValueError("--artifact 必须使用 KIND=PATH 格式")
            normalized_kind = kind.strip()
            if normalized_kind in artifact_paths:
                raise ValueError(f"artifact kind 重复：{normalized_kind}")
            artifact_paths[normalized_kind] = Path(raw_path)
        manifest = build_archive_manifest(
            release_id=args.release_id,
            target=args.target,
            bundle_path=args.bundle_verification,
            readiness_path=args.readiness_report,
            artifact_paths=artifact_paths,
            generated_at=args.generated_at,
            tenant_id=args.tenant_id,
        execution_id=args.execution_id,
            retention_until=args.retention_until,
            retention_policy_ref=args.retention_policy_ref,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"archive": "ready", "archive_hash": manifest["archive_hash"]}, ensure_ascii=False))
        return 0
    except (OSError, ValueError) as exc:
        print(json.dumps({"archive": "blocked", "failures": [str(exc)]}, ensure_ascii=False))
        return 1 if args.strict else 2


if __name__ == "__main__":
    raise SystemExit(main())
