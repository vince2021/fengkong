"""Create and verify a hash-only customer artifact custody manifest.

The manifest records what a customer or delivery operator received without
copying evidence payloads or filesystem paths. Verification can additionally
re-hash the current artifacts to detect replacement between capture and
release assembly.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Mapping

from scripts.evidence_envelope import canonical_json
from scripts.deployment_identity import artifact_deployment_identity, bind_deployment_identities


CUSTODY_VERSION = "customer-artifact-custody-v1"
_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_BATCH_REQUIRED_KINDS = frozenset({"readiness", "preflight", "runtime-identity", "customer-execution-receipt", "customer-execution-chain"})
# These are the release inputs that the bundle verifier can pass to custody.
# Keep bundle and reconciliation on the same vocabulary.  The bundle/archive
# itself, the custody manifest, and the external trust directory are checked
# through their own contracts and are deliberately not part of this set.
RELEASE_CUSTODY_ARTIFACT_KINDS = frozenset(
    {
        "readiness",
        "postgres-business",
        "preflight",
        "intake-manifest",
        "runtime-identity",
        "review-receipt",
        "release-event-log",
        "customer-execution-receipt",
        "customer-execution-chain",
        "customer-runner-summary",
        "customer-rehearsal-verification",
        "customer-acceptance-sla-policy",
    }
)


def json_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def artifact_hash(path: Path, kind: str = "artifact") -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{kind} artifact 不存在或不能是符号链接")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{kind} artifact 无法读取：{type(exc).__name__}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"{kind} artifact 必须是 JSON 对象")
    return json_hash(payload)


def _payload(value: dict[str, Any]) -> dict[str, Any]:
    if value.get("envelope_version") == "evidence-envelope-v1" and isinstance(value.get("payload"), dict):
        return value["payload"]
    return value


def artifact_batch(path: Path) -> str | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(value, dict):
        return None
    batch = _payload(value).get("release_batch_id")
    return batch.strip() if isinstance(batch, str) and batch.strip() else None


def artifact_execution_id(path: Path) -> str | None:
    """Read an execution id when the artifact contract exposes one."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(value, dict):
        return None
    execution_id = _payload(value).get("execution_id")
    return execution_id.strip() if isinstance(execution_id, str) and execution_id.strip() else None


def artifact_identity(path: Path, kind: str, *, required: bool) -> tuple[dict[str, str] | None, list[str]]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None, [f"{kind} artifact 无法读取 deployment_identity"]
    if not isinstance(value, dict):
        return None, [f"{kind} artifact 必须是 JSON 对象"]
    return artifact_deployment_identity(value, kind, required=required)


def build_custody_manifest(
    *,
    target: str,
    custody_id: str,
    received_by: str,
    artifacts: Mapping[str, Path],
    release_batch_id: str | None = None,
    execution_id: str | None = None,
    generated_at: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    if target not in {"pilot", "production"}:
        raise ValueError("target 必须是 pilot 或 production")
    for label, value in (("custody_id", custody_id), ("received_by", received_by)):
        if not isinstance(value, str) or not _REFERENCE.fullmatch(value.strip()):
            raise ValueError(f"{label} 格式无效")
    if release_batch_id is not None and not _REFERENCE.fullmatch(release_batch_id.strip()):
        raise ValueError("release_batch_id 格式无效")
    if execution_id is not None and not _REFERENCE.fullmatch(execution_id.strip()):
        raise ValueError("execution_id 格式无效")
    if not artifacts:
        raise ValueError("至少需要一个 custody artifact")
    current = now or datetime.now(timezone.utc)
    timestamp = generated_at or current.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("generated_at 不是有效时间") from exc
    if parsed.tzinfo is None:
        raise ValueError("generated_at 必须包含时区")

    entries: list[dict[str, Any]] = []
    identities: list[tuple[str, Any]] = []
    seen_filenames: set[str] = set()
    for kind, path in sorted(artifacts.items()):
        if not isinstance(kind, str) or not _REFERENCE.fullmatch(kind.strip()):
            raise ValueError("artifact kind 格式无效")
        filename = path.name
        if not filename or filename in seen_filenames or filename in {".", ".."}:
            raise ValueError("custody artifact filename 重复或无效")
        seen_filenames.add(filename)
        identity, failures = artifact_identity(path, kind, required=target == "production")
        if failures:
            raise ValueError("; ".join(failures))
        if identity is not None:
            identities.append((kind, identity))
        entries.append(
            {
                "kind": kind.strip(),
                "filename": filename,
                "content_hash": artifact_hash(path, kind),
                "batch_id": artifact_batch(path),
            }
        )
    manifest: dict[str, Any] = {
        "custody_version": CUSTODY_VERSION,
        "custody_id": custody_id.strip(),
        "target": target,
        "received_by": received_by.strip(),
        "generated_at": timestamp,
        "status": "accepted",
        "release_batch_id": release_batch_id.strip() if release_batch_id else None,
        "execution_id": execution_id.strip() if execution_id else None,
        "artifacts": entries,
        "note": "仅记录文件名、canonical hash 和非敏感接收元数据，不包含证据 payload 或本地路径。",
    }
    identity, failures = bind_deployment_identities(identities or [("custody manifest", None)], required=target == "production")
    if failures:
        raise ValueError("; ".join(failures))
    if identity is not None:
        manifest["deployment_identity"] = identity
    manifest["custody_hash"] = json_hash(manifest)
    return manifest


def verify_custody_manifest(
    manifest: Any,
    *,
    artifact_paths: Mapping[str, Path] | None = None,
    require_complete_artifacts: bool = False,
    target: str | None = None,
    expected_batch_id: str | None = None,
    expected_execution_id: str | None = None,
    expected_deployment_identity: dict[str, str] | None = None,
    now: datetime | None = None,
    max_age_hours: int = 168,
) -> tuple[bool, list[str]]:
    failures: list[str] = []
    if not isinstance(manifest, dict) or manifest.get("custody_version") != CUSTODY_VERSION:
        return False, ["custody manifest 版本不受支持"]
    if manifest.get("custody_hash") != json_hash({key: value for key, value in manifest.items() if key != "custody_hash"}):
        failures.append("custody manifest 哈希不匹配")
    if target and manifest.get("target") != target:
        failures.append("custody manifest target 与发布目标不匹配")
    identity_sources = [("custody manifest", manifest.get("deployment_identity"))]
    if expected_deployment_identity is not None:
        identity_sources.insert(0, ("release", expected_deployment_identity))
    _, identity_failures = bind_deployment_identities(identity_sources, required=(target or manifest.get("target")) == "production")
    failures.extend(identity_failures)
    if manifest.get("status") != "accepted":
        failures.append("custody manifest 未被接受")
    for field in ("custody_id", "received_by"):
        if not isinstance(manifest.get(field), str) or not _REFERENCE.fullmatch(manifest[field]):
            failures.append(f"custody manifest {field} 无效")
    generated = manifest.get("generated_at")
    try:
        generated_at = datetime.fromisoformat(str(generated).replace("Z", "+00:00"))
    except ValueError:
        generated_at = None
    current = now or datetime.now(timezone.utc)
    if generated_at is None or generated_at.tzinfo is None:
        failures.append("custody manifest generated_at 无效")
    elif generated_at > current + timedelta(minutes=5):
        failures.append("custody manifest 来自未来")
    elif current - generated_at > timedelta(hours=max_age_hours):
        failures.append("custody manifest 已过期")

    declared_batch = manifest.get("release_batch_id")
    if declared_batch is not None and (not isinstance(declared_batch, str) or not _REFERENCE.fullmatch(declared_batch)):
        failures.append("custody manifest release_batch_id 无效")
    if expected_batch_id and declared_batch != expected_batch_id:
        failures.append("custody manifest release_batch_id 与发布批次不一致")
    declared_execution_id = manifest.get("execution_id")
    if declared_execution_id is not None and (not isinstance(declared_execution_id, str) or not _REFERENCE.fullmatch(declared_execution_id)):
        failures.append("custody manifest execution_id 无效")
    if expected_execution_id is not None and declared_execution_id != expected_execution_id:
        failures.append("custody manifest execution_id 与发布执行不一致")

    entries = manifest.get("artifacts")
    if not isinstance(entries, list) or not entries:
        failures.append("custody manifest artifacts 必须是非空数组")
        entries = []
    seen_kinds: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            failures.append("custody manifest artifact entry 必须是对象")
            continue
        kind = entry.get("kind")
        filename = entry.get("filename")
        declared_hash = entry.get("content_hash")
        if not isinstance(kind, str) or not _REFERENCE.fullmatch(kind) or kind in seen_kinds:
            failures.append("custody manifest artifact kind 重复或无效")
            continue
        seen_kinds.add(kind)
        if not isinstance(filename, str) or Path(filename).name != filename:
            failures.append(f"custody manifest filename 不安全：{kind}")
        if not isinstance(declared_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", declared_hash):
            failures.append(f"custody manifest content_hash 无效：{kind}")
        path = artifact_paths.get(kind) if artifact_paths else None
        if artifact_paths is not None and path is None:
            failures.append(f"custody manifest 缺少当前 artifact：{kind}")
        if path is not None:
            if isinstance(filename, str) and filename != path.name:
                failures.append(f"custody manifest filename 与当前 artifact 不一致：{kind}")
            actual_identity, identity_failures = artifact_identity(path, kind, required=(target or manifest.get("target")) == "production")
            failures.extend(identity_failures)
            if actual_identity is not None:
                identity_sources.append((kind, actual_identity))
            try:
                actual_hash = artifact_hash(path, kind)
            except ValueError as exc:
                failures.append(str(exc))
            else:
                if actual_hash != declared_hash:
                    failures.append(f"custody manifest artifact hash 不匹配：{kind}")
            actual_batch = artifact_batch(path)
            declared_entry_batch = entry.get("batch_id")
            if declared_entry_batch is not None and actual_batch != declared_entry_batch:
                failures.append(f"custody artifact batch 与 manifest 不一致：{kind}")
            if expected_batch_id and kind in _BATCH_REQUIRED_KINDS and actual_batch != expected_batch_id:
                failures.append(f"custody artifact release_batch_id 不匹配：{kind}")
            actual_execution_id = artifact_execution_id(path)
            if expected_execution_id is not None and actual_execution_id is not None and actual_execution_id != expected_execution_id:
                failures.append(f"custody artifact execution_id 不匹配：{kind}")
    if require_complete_artifacts:
        # Partial custody remains useful for diagnostics and legacy pilot
        # records, but a production release must prove that the manifest is
        # exactly the set of release inputs being verified.  Do not infer the
        # set from the manifest itself: the caller must provide the current
        # artifact mapping from its release inputs.
        if artifact_paths is None:
            failures.append("完整 custody 校验必须提供当前 artifact 集合")
        else:
            current_kinds = set(artifact_paths)
            missing_kinds = sorted(current_kinds - seen_kinds)
            extra_kinds = sorted(seen_kinds - current_kinds)
            for kind in missing_kinds:
                failures.append(f"custody manifest 未声明当前 artifact：{kind}")
            for kind in extra_kinds:
                failures.append(f"custody manifest 声明了当前流程之外的 artifact：{kind}")
    _, identity_failures = bind_deployment_identities(identity_sources, required=(target or manifest.get("target")) == "production")
    failures.extend(value for value in identity_failures if value not in failures)
    return not failures, failures


def main() -> int:
    parser = argparse.ArgumentParser(description="生成或校验客户试点 artifact custody manifest")
    parser.add_argument("--target", choices=("pilot", "production"), default="pilot")
    parser.add_argument("--custody-id", required=True)
    parser.add_argument("--received-by", required=True)
    parser.add_argument("--release-batch-id")
    parser.add_argument("--execution-id")
    parser.add_argument("--artifact", action="append", default=[], metavar="KIND=PATH")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    try:
        artifacts: dict[str, Path] = {}
        for spec in args.artifact:
            kind, separator, raw_path = spec.partition("=")
            if not separator or not kind.strip() or not raw_path.strip() or kind.strip() in artifacts:
                raise ValueError("--artifact 必须使用唯一 KIND=PATH 格式")
            artifacts[kind.strip()] = Path(raw_path)
        manifest = build_custody_manifest(
            target=args.target,
            custody_id=args.custody_id,
            received_by=args.received_by,
            artifacts=artifacts,
            release_batch_id=args.release_batch_id,
            execution_id=args.execution_id,
        )
        if args.output.exists():
            raise ValueError("拒绝覆盖已有 custody manifest")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": "accepted", "custody_hash": manifest["custody_hash"]}, ensure_ascii=False))
        return 0
    except (OSError, ValueError) as exc:
        print(json.dumps({"custody_version": CUSTODY_VERSION, "status": "blocked", "failures": [str(exc)]}, ensure_ascii=False))
        return 1 if args.strict else 2


if __name__ == "__main__":
    raise SystemExit(main())
