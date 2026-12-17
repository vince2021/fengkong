"""Batch-ingest customer OIDC, backup and workspace evidence.

The intake boundary is intentionally narrow: only the documented payload
file names are accepted, every payload is validated before an envelope is
written, and the manifest contains hashes/statuses but never raw evidence.
"""
from __future__ import annotations

import argparse
import ctypes
from datetime import datetime, timedelta, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from typing import Any

from backend.evidence_signing_trust import verify_trusted_evidence_key
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM, public_key_fingerprint, verify_signature
from scripts.evidence_envelope import ENVELOPE_VERSION, build_envelope, canonical_json, read_evidence_json
from scripts.validate_customer_evidence import (
    backup_restore_observation,
    backup_restore_observation_hash,
    backup_target_identity_hash,
    project_customer_payload,
    validate_customer_payload,
)


INTAKE_MANIFEST_VERSION = "customer-evidence-intake-v1"
INPUT_FILES = {
    "oidc": "oidc-e2e.payload.json",
    "backup": "backup-restore.payload.json",
    "workspace": "workspace-smoke.payload.json",
}
OUTPUT_FILES = {
    "oidc": "oidc-e2e.json",
    "backup": "backup-restore.json",
    "workspace": "workspace-smoke.json",
}
REQUIRED_BY_TARGET = {
    "pilot": frozenset({"oidc", "workspace"}),
    "production": frozenset({"oidc", "backup", "workspace"}),
}
_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_MAX_EVIDENCE_BYTES = 2 * 1024 * 1024


class AtomicPublicationError(OSError):
    """A value-free, fail-closed publication failure."""

    def __init__(self, error: int):
        self.reason_code = ("publication_target_exists" if error in (errno.EEXIST, errno.ENOTEMPTY) else
                            "publication_not_supported" if error in (errno.ENOTSUP, errno.ENOSYS, errno.EINVAL, errno.EXDEV) else
                            "publication_io_failed")
        super().__init__(error, self.reason_code)


def _read_bounded(path: Path) -> bytes:
    with path.open("rb") as source:
        value = source.read(_MAX_EVIDENCE_BYTES + 1)
    if len(value) > _MAX_EVIDENCE_BYTES:
        raise ValueError("evidence_file_too_large")
    return value


def _publish_directory_exclusive(source: Path, destination: Path) -> None:
    """Atomically publish a directory without replacing any existing path."""
    libc = ctypes.CDLL(None, use_errno=True)
    source_bytes, destination_bytes = os.fsencode(source), os.fsencode(destination)
    if sys.platform == "darwin":
        function = getattr(libc, "renamex_np", None)
        arguments = (source_bytes, destination_bytes, 0x00000004)  # RENAME_EXCL
        types = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    elif sys.platform.startswith("linux"):
        function = getattr(libc, "renameat2", None)
        arguments = (-100, source_bytes, -100, destination_bytes, 1)  # AT_FDCWD, RENAME_NOREPLACE
        types = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    else:
        function = None
    if function is None:
        raise AtomicPublicationError(errno.ENOTSUP)
    function.argtypes = types
    function.restype = ctypes.c_int
    if function(*arguments) != 0:
        error = ctypes.get_errno()
        raise AtomicPublicationError(error)


def _hash_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _hash_json(value: Any) -> str:
    return _hash_bytes(canonical_json(value).encode("utf-8"))


def _timestamp(value: str | None = None) -> str:
    timestamp = value or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("generated_at 必须包含时区")
    return timestamp


def parse_intake_manifest_hash(value: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("摄取清单摘要必须是 64 位小写 SHA-256")
    return value


def _manifest_hash(manifest: dict[str, Any]) -> str:
    return _hash_json({key: value for key, value in manifest.items() if key != "manifest_hash"})


def intake_manifest_matches_hash(manifest: Any, expected_hash: str) -> bool:
    return (isinstance(manifest, dict) and manifest.get("manifest_hash") == expected_hash
            and _manifest_hash(manifest) == expected_hash)


BACKUP_MIGRATION_MISMATCH = "intake_backup_migration_mismatch"
INTAKE_AFTER_ARTIFACT_CREATION = "intake_after_artifact_creation"
INTAKE_MANIFEST_SELECTION_MISMATCH_CODE = "intake_manifest_selection_mismatch"
INTAKE_MANIFEST_SELECTION_MISMATCH = "摄取清单与本次选定的摘要不一致，请核对本次摄取输出"
INTAKE_TIMESTAMP_UNVERIFIED = "intake_timestamp_unverified"
INTAKE_TIMESTAMP_UNVERIFIED_ACTION = "无法核验摄取清单的生成时间。请核对受控环境的时钟和时区，用本批次原件重新摄取，再生成就绪报告。"
INTAKE_EVIDENCE_EXPIRED = "intake_evidence_expired"
INTAKE_EVIDENCE_EXPIRED_ACTION = "客户证据摄取清单或封套已过期。请在客户受控环境重新取得有效证据，重新摄取并生成就绪报告。"
UNRECOGNIZED_INPUT = "intake_unrecognized_input"
UNRECOGNIZED_INPUT_ACTION = "摄取目录含非约定条目，本批未发布证据封套。请将其他文件另存，只用约定证据文件重新摄取。"
_UNRECOGNIZED_MARKER = ["unrecognized_input"]
_STATIC_CHECK_MARKER = "static_check_report"
STATIC_CHECK_INPUT = "intake_static_check_input"
STATIC_CHECK_INPUT_ACTION = "静态预检报告只用于实施简报。请将其移出输入目录，改用本次获批实际执行生成的客户证据材料。"


def known_unexpected_inputs(value: Any) -> bool:
    return value in ([], _UNRECOGNIZED_MARKER, [_STATIC_CHECK_MARKER], [_STATIC_CHECK_MARKER, *_UNRECOGNIZED_MARKER])


CUSTOMER_READINESS_CHECKS = {"oidc": "oidc_e2e", "workspace": "workspace_smoke", "backup": "backup_restore"}
READINESS_INTAKE_BINDING_INVALID = "readiness_intake_binding_invalid"
READINESS_INTAKE_ENVELOPE_MISMATCH = "readiness_intake_envelope_mismatch"


def readiness_intake_binding_error(report: dict, manifest: dict) -> str | None:
    """Compare readiness checks with the accepted envelopes in a verified intake."""
    if "customer_envelope_binding_version" not in report:
        return None  # Historical reports did not record envelope digests.
    if report["customer_envelope_binding_version"] != "v1" or not isinstance(report.get("checks"), list):
        return READINESS_INTAKE_BINDING_INVALID
    entries = manifest.get("entries")
    target = manifest.get("target")
    if not isinstance(entries, list) or not isinstance(target, str) or target not in REQUIRED_BY_TARGET:
        return READINESS_INTAKE_BINDING_INVALID
    for kind, key in CUSTOMER_READINESS_CHECKS.items():
        rows = [row for row in report["checks"] if isinstance(row, dict) and row.get("key") == key]
        accepted = [entry for entry in entries if isinstance(entry, dict)
                    and entry.get("kind") == kind and entry.get("status") == "accepted"]
        if len(rows) != 1 or len(accepted) > 1:
            return READINESS_INTAKE_BINDING_INVALID
        row = rows[0]
        if accepted:
            digest = accepted[0].get("envelope_hash")
            if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest) or row.get("envelope_hash") != digest:
                return READINESS_INTAKE_ENVELOPE_MISMATCH
        elif kind in REQUIRED_BY_TARGET[target] or row.get("status") == "passed":
            return READINESS_INTAKE_ENVELOPE_MISMATCH
    return None


def validate_intake_manifest(
    manifest: Any,
    evidence_dir: Path,
    *,
    target: str | None = None,
    now: datetime | None = None,
    max_age_hours: int = 168,
    expected_backup_target_identity_hash: str | None = None,
    expected_backup_migration_head: str | None = None,
    expected_commit_sha: str | None = None,
    expected_tenant_id: str | None = None,
    expected_release_batch_id: str | None = None,
    expected_execution_id: str | None = None,
    trusted_directory: dict[str, Any] | None = None,
    require_trusted_signature: bool = False,
    diagnostic_codes: set[str] | None = None,
    generated_before: datetime | None = None,
) -> tuple[bool, list[str]]:
    """Validate a manifest without reading any raw customer payload."""
    failures: list[str] = []
    if not isinstance(manifest, dict) or manifest.get("manifest_version") != INTAKE_MANIFEST_VERSION:
        return False, ["intake manifest 版本不受支持"]
    digest_matches = manifest.get("manifest_hash") == _manifest_hash(manifest)
    if not digest_matches:
        failures.append("intake manifest 哈希不匹配")
    manifest_target = manifest.get("target")
    if not isinstance(manifest_target, str) or manifest_target not in REQUIRED_BY_TARGET:
        failures.append("intake manifest target 无效")
        manifest_target = None
    if target and manifest.get("target") != target:
        failures.append("intake manifest target 与 readiness 目标不匹配")
    if not isinstance(manifest.get("source"), str) or not manifest["source"].strip():
        failures.append("intake manifest 缺少 source")
    if not isinstance(manifest.get("commit_sha"), str) or not manifest["commit_sha"].strip():
        failures.append("intake manifest 缺少 commit_sha")
    elif expected_commit_sha and manifest["commit_sha"].strip() != expected_commit_sha.strip():
        failures.append("intake manifest commit_sha 与期望测试提交不一致")
    manifest_tenant_id = manifest.get("tenant_id")
    if manifest_tenant_id is not None and (not isinstance(manifest_tenant_id, str) or not re.fullmatch(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$", manifest_tenant_id)):
        failures.append("intake manifest tenant_id 无效")
    if expected_tenant_id is not None and manifest_tenant_id != expected_tenant_id:
        failures.append("intake manifest tenant_id 与当前租户不一致")
    manifest_batch_id = manifest.get("release_batch_id")
    if manifest_batch_id is not None and (not isinstance(manifest_batch_id, str) or not _REFERENCE.fullmatch(manifest_batch_id)):
        failures.append("intake manifest release_batch_id 无效")
    if expected_release_batch_id is not None and manifest_batch_id != expected_release_batch_id:
        failures.append("intake manifest release_batch_id 与当前发布批次不一致")
    manifest_execution_id = manifest.get("execution_id")
    if manifest_execution_id is not None and (not isinstance(manifest_execution_id, str) or not _REFERENCE.fullmatch(manifest_execution_id)):
        failures.append("intake manifest execution_id 无效")
    if expected_execution_id is not None and manifest_execution_id != expected_execution_id:
        failures.append("intake manifest execution_id 与当前执行不一致")
    manifest_scope_matches = not failures
    generated = manifest.get("generated_at")
    try:
        generated_at = datetime.fromisoformat(str(generated).replace("Z", "+00:00"))
    except ValueError:
        generated_at = None
    current = now or datetime.now(timezone.utc)
    time_failure = None
    if generated_at is None or generated_at.tzinfo is None:
        time_failure = "intake manifest generated_at 无效"
    elif generated_at > current + timedelta(minutes=5):
        time_failure = "intake manifest generated_at 来自未来"
    if time_failure:
        failures.append(time_failure)
        if manifest_scope_matches and diagnostic_codes is not None:
            diagnostic_codes.add(INTAKE_TIMESTAMP_UNVERIFIED)
    elif current - generated_at > timedelta(hours=max_age_hours):
        failures.append("intake manifest 已过期")
        if manifest_scope_matches and diagnostic_codes is not None:
            diagnostic_codes.add(INTAKE_EVIDENCE_EXPIRED)
    backup_migration_only_message = "intake manifest backup migration head 与期望环境不一致"
    observed_backup_migration_mismatch = False
    after_cutoff = (generated_before is not None and generated_at is not None
                    and generated_at.tzinfo is not None and generated_at >= generated_before)
    identity_matches = not failures
    entries = manifest.get("entries")
    if not isinstance(entries, list):
        failures.append("intake manifest entries 必须是数组")
        entries = []
    by_status: dict[str, list[str]] = {"accepted": [], "missing": [], "invalid": []}
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        kind, status = entry.get("kind"), entry.get("status")
        if not isinstance(kind, str) or kind not in OUTPUT_FILES:
            continue
        if kind in seen:
            failures.append("intake manifest evidence kind 重复")
        seen.add(kind)
        if not isinstance(status, str) or status not in by_status:
            failures.append(f"intake manifest evidence status 无效：{kind}")
        else:
            by_status[status].append(kind)
    if seen != set(INPUT_FILES):
        failures.append("intake manifest 未完整记录固定 evidence entries")
    required_kinds = REQUIRED_BY_TARGET.get(manifest_target, frozenset())
    required_missing = sorted(required_kinds.intersection(by_status["missing"]))
    required_invalid = sorted(required_kinds.intersection(by_status["invalid"]))
    if required_kinds - set(by_status["accepted"]):
        failures.append("intake manifest 必需 evidence 未接受：" + ",".join(sorted(required_kinds - set(by_status["accepted"]))))
    for field, names in {**by_status, "required_missing": required_missing, "required_invalid": required_invalid}.items():
        actual = manifest.get(field)
        if (not isinstance(actual, list) or not all(isinstance(item, str) for item in actual)
                or sorted(actual) != sorted(names)):
            failures.append(f"intake manifest {field} 与 entries 不一致")
    strict = manifest.get("strict")
    if type(strict) is not bool:
        failures.append("intake manifest strict 无效")
    if manifest.get("unexpected_files") != []:
        if (identity_matches and known_unexpected_inputs(manifest.get("unexpected_files"))
                and manifest.get("status") == "invalid" and diagnostic_codes is not None):
            diagnostic_codes.add(STATIC_CHECK_INPUT if _STATIC_CHECK_MARKER in manifest["unexpected_files"] else UNRECOGNIZED_INPUT)
        failures.append("intake manifest 含未知输入")
    has_warnings = bool(by_status["missing"] or by_status["invalid"])
    expected_status = "accepted_with_warnings" if has_warnings else "accepted"
    if manifest.get("status") != expected_status or (strict is True and has_warnings):
        failures.append("intake manifest status 与可接收范围不一致")
    for entry in entries:
        if not isinstance(entry, dict):
            failures.append("intake manifest entry 必须是对象")
            continue
        status = entry.get("status")
        kind = entry.get("kind")
        output_name = entry.get("output_file")
        if not isinstance(kind, str) or kind not in OUTPUT_FILES:
            failures.append("intake manifest evidence kind 无效")
            continue
        if entry.get("input_file") != INPUT_FILES[kind]:
            failures.append(f"intake manifest input_file 与 kind 不一致：{kind}")
        if output_name != OUTPUT_FILES[kind]:
            failures.append(f"intake manifest output_file 与 kind 不一致：{kind}")
            continue
        if status != "accepted":
            continue
        if not isinstance(output_name, str) or Path(output_name).name != output_name:
            failures.append("intake manifest output_file 路径不安全")
            continue
        output_path = evidence_dir / output_name
        if not output_path.is_file() or output_path.is_symlink():
            failures.append(f"intake manifest 缺少 envelope：{output_name}")
            continue
        try:
            envelope = read_evidence_json(_read_bounded(output_path).decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError, RecursionError):
            failures.append(f"intake manifest envelope 无法读取：{output_name}")
            continue
        if not isinstance(envelope, dict) or envelope.get("envelope_version") != ENVELOPE_VERSION:
            failures.append(f"intake manifest envelope 版本无效：{output_name}")
            continue
        envelope_start = len(failures)
        envelope_expired = False
        payload = envelope.get("payload")
        actual_payload_hash = _hash_json(payload)
        if envelope.get("payload_hash") != actual_payload_hash or entry.get("payload_hash") != actual_payload_hash:
            failures.append(f"intake manifest envelope payload hash 不匹配：{output_name}")
        payload_errors = validate_customer_payload(
            kind,
            payload,
            expected_tenant_id=manifest_tenant_id,
            expected_target=manifest_target,
            # Bind the signed payload, not just the outer manifest.
            expected_execution_id=expected_execution_id if expected_execution_id is not None else manifest_execution_id,
        )
        failures.extend(f"intake manifest envelope payload 无效：{output_name} ({error})" for error in payload_errors)
        signature = envelope.get("signature") if isinstance(envelope, dict) else None
        if require_trusted_signature and trusted_directory is None:
            failures.append(f"production intake envelope 缺少受信签名目录：{output_name}")
        if trusted_directory is not None and signature is None:
            failures.append(f"intake manifest envelope 缺少受信数字签名：{output_name}")
        if signature is not None:
            if not isinstance(signature, dict) or signature.get("algorithm") != ED25519_SIGNATURE_ALGORITHM:
                failures.append(f"intake manifest envelope 签名算法不受支持：{output_name}")
            else:
                body = {
                    "envelope_version": envelope.get("envelope_version"),
                    "provenance": envelope.get("provenance"),
                    "payload_hash": envelope.get("payload_hash"),
                }
                if signature.get("body") != body:
                    failures.append(f"intake manifest envelope 签名正文不匹配：{output_name}")
                elif signature.get("public_key_fingerprint") != public_key_fingerprint(signature.get("public_key")):
                    failures.append(f"intake manifest envelope 公钥指纹不匹配：{output_name}")
                elif not verify_signature(
                    ED25519_SIGNATURE_ALGORITHM,
                    body,
                    str(signature.get("value") or ""),
                    signature.get("public_key"),
                ):
                    failures.append(f"intake manifest envelope 数字签名校验失败：{output_name}")
                elif trusted_directory is not None:
                    trust_result = verify_trusted_evidence_key(trusted_directory, signature, as_of=current)
                    if not trust_result.get("verified"):
                        failures.append(
                            f"intake manifest envelope 未通过受信目录：{output_name} ({trust_result.get('reason', 'unknown')})"
                        )
        provenance = envelope.get("provenance") if isinstance(envelope, dict) else None
        if not isinstance(provenance, dict):
            failures.append(f"intake manifest envelope provenance 缺失：{output_name}")
        else:
            try:
                envelope_at = datetime.fromisoformat(str(provenance.get("generated_at")).replace("Z", "+00:00"))
            except ValueError:
                envelope_at = None
            if envelope_at is None or envelope_at.tzinfo is None or envelope_at > current + timedelta(minutes=5):
                failures.append(f"intake manifest envelope generated_at 无效或来自未来：{output_name}")
            elif current - envelope_at > timedelta(hours=max_age_hours):
                envelope_expired = True
            if (generated_before is not None and envelope_at is not None
                    and envelope_at.tzinfo is not None and envelope_at >= generated_before):
                after_cutoff = True
            if provenance.get("source") != manifest.get("source"):
                failures.append(f"intake manifest source 与 envelope provenance 不一致：{output_name}")
            if provenance.get("commit_sha") != manifest.get("commit_sha"):
                failures.append(f"intake manifest commit_sha 与 envelope provenance 不一致：{output_name}")
            if expected_commit_sha and provenance.get("commit_sha") != expected_commit_sha.strip():
                failures.append(f"envelope commit_sha 与期望测试提交不一致：{output_name}")
            if expected_tenant_id is not None and provenance.get("tenant_id") != expected_tenant_id:
                failures.append(f"envelope tenant_id 与当前租户不一致：{output_name}")
            if expected_release_batch_id is not None and provenance.get("release_batch_id") != expected_release_batch_id:
                failures.append(f"envelope release_batch_id 与当前发布批次不一致：{output_name}")
            # The manifest is the local source of truth for the intake batch.
            # Do not only compare against an optional external expectation:
            # otherwise a caller could rewrite the manifest batch id and its
            # hash while leaving envelopes from another release batch bound to
            # the same output directory.
            if manifest_batch_id is not None and provenance.get("release_batch_id") != manifest_batch_id:
                failures.append(f"envelope release_batch_id 与 intake manifest 不一致：{output_name}")
            if manifest_tenant_id is not None and provenance.get("tenant_id") != manifest_tenant_id:
                failures.append(f"envelope tenant_id 与 intake manifest 不一致：{output_name}")
            if expected_tenant_id is not None:
                if not isinstance(payload, dict) or payload.get("tenant_id") != expected_tenant_id:
                    failures.append(f"evidence payload tenant_id 与当前租户不一致：{output_name}")
        if _hash_json(envelope) != entry.get("envelope_hash"):
            failures.append(f"intake manifest envelope hash 不匹配：{output_name}")
        if kind == "backup":
            target_hash = entry.get("target_identity_hash")
            actual_target_hash = backup_target_identity_hash(envelope.get("payload"))
            if not isinstance(target_hash, str) or len(target_hash) != 64:
                failures.append("intake manifest backup target identity hash 缺失")
            elif actual_target_hash != target_hash:
                failures.append("intake manifest backup target identity hash 与 envelope payload 不一致")
            elif expected_backup_target_identity_hash and actual_target_hash != expected_backup_target_identity_hash:
                failures.append("intake manifest backup target identity 与期望环境不一致")
            observation_hash = entry.get("restore_observation_hash")
            actual_observation_hash = backup_restore_observation_hash(envelope.get("payload"))
            if not isinstance(observation_hash, str) or len(observation_hash) != 64:
                failures.append("intake manifest backup restore observation hash 缺失")
            elif actual_observation_hash != observation_hash:
                failures.append("intake manifest backup restore observation hash 与 envelope payload 不一致")
            if expected_backup_migration_head:
                observation = backup_restore_observation(envelope.get("payload"))
                if observation is None or observation["migration_head"] != expected_backup_migration_head:
                    failures.append(backup_migration_only_message)
                    observed_backup_migration_mismatch = observation is not None
        if envelope_expired:
            if manifest_scope_matches and len(failures) == envelope_start and diagnostic_codes is not None:
                diagnostic_codes.add(INTAKE_EVIDENCE_EXPIRED)
            failures.append(f"intake manifest envelope 已过期：{output_name}")
    if after_cutoff:
        if not failures and diagnostic_codes is not None:
            diagnostic_codes.add(INTAKE_AFTER_ARTIFACT_CREATION)
        failures.append("摄取清单或签名封套生成时间晚于工件创建")
    if (observed_backup_migration_mismatch and failures == [backup_migration_only_message]
            and diagnostic_codes is not None):
        diagnostic_codes.add(BACKUP_MIGRATION_MISMATCH)
    return not failures, failures


def intake_customer_evidence(
    input_dir: Path,
    output_dir: Path,
    *,
    target: str,
    source: str,
    commit_sha: str,
    workflow_run: str | None = None,
    signing_private_key: str | None = None,
    signing_key_id: str | None = None,
    tenant_id: str | None = None,
    release_batch_id: str | None = None,
    execution_id: str | None = None,
    strict: bool = False,
    generated_at: str | None = None,
) -> dict[str, Any]:
    if target not in REQUIRED_BY_TARGET:
        raise ValueError("target 必须是 pilot 或 production")
    strict = strict or target == "production"
    if tenant_id is not None:
        tenant_id = tenant_id.strip()
        if not re.fullmatch(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$", tenant_id):
            raise ValueError("tenant_id 无效")
    if release_batch_id is not None:
        release_batch_id = release_batch_id.strip()
        if not _REFERENCE.fullmatch(release_batch_id):
            raise ValueError("release_batch_id 无效")
    if execution_id is not None:
        execution_id = execution_id.strip()
        if not _REFERENCE.fullmatch(execution_id):
            raise ValueError("execution_id 无效")
    if not source.strip() or not commit_sha.strip():
        raise ValueError("source 和 commit_sha 不能为空")
    if not input_dir.is_dir():
        raise ValueError("input_dir 必须是目录")
    if output_dir.exists() or output_dir.is_symlink():
        raise ValueError("output_dir 已存在，拒绝覆盖已有证据")
    at = _timestamp(generated_at)
    # Match only the fixed workflow filename. Do not open unexpected files,
    # copy their names, or infer validity from the name.
    static_report = other_file = False
    for path in input_dir.iterdir():
        if path.name == "runner-static-check.json":
            static_report = True
        elif path.name not in INPUT_FILES.values():
            other_file = True
        if static_report and other_file:
            break
    unexpected_files = ([_STATIC_CHECK_MARKER] if static_report else []) + (
        list(_UNRECOGNIZED_MARKER) if other_file else []
    )
    entries: list[dict[str, Any]] = []
    envelopes: dict[str, dict[str, Any]] = {}
    for kind in INPUT_FILES:
        input_path = input_dir / INPUT_FILES[kind]
        entry: dict[str, Any] = {
            "kind": kind,
            "input_file": INPUT_FILES[kind],
            "output_file": OUTPUT_FILES[kind],
        }
        if input_path.is_symlink():
            entry.update(status="invalid", errors=["证据输入不能是符号链接"])
            entries.append(entry)
            continue
        if not input_path.is_file():
            entry.update(status="missing", errors=["未找到固定文件名的客户证据"])
            entries.append(entry)
            continue
        try:
            raw = _read_bounded(input_path)
            payload = read_evidence_json(raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
            entry.update(status="invalid", errors=[f"输入无法读取：{type(exc).__name__}"])
            entries.append(entry)
            continue
        errors = validate_customer_payload(
            kind,
            payload,
            expected_tenant_id=tenant_id,
            expected_target=target,
            expected_execution_id=execution_id,
        )
        entry["input_hash"] = _hash_bytes(raw)
        if errors:
            entry.update(status="invalid", errors=errors)
            entries.append(entry)
            continue
        try:
            envelope = build_envelope(
                project_customer_payload(kind, payload),
                source=source,
                commit_sha=commit_sha,
                generated_at=at,
                workflow_run=workflow_run,
                tenant_id=tenant_id,
                release_batch_id=release_batch_id,
                signing_private_key=signing_private_key,
                signing_key_id=signing_key_id,
            )
        except (TypeError, ValueError, RuntimeError) as exc:
            entry.update(status="invalid", errors=[f"封套生成失败：{type(exc).__name__}"])
            entries.append(entry)
            continue
        envelopes[kind] = envelope
        entry.update(
            status="accepted",
            schema_version=payload.get("schema_version"),
            payload_hash=envelope["payload_hash"],
            envelope_hash=_hash_json(envelope),
        )
        if kind == "backup":
            entry["target_identity_hash"] = backup_target_identity_hash(payload)
            entry["restore_observation_hash"] = backup_restore_observation_hash(payload)
        entries.append(entry)

    required = REQUIRED_BY_TARGET[target]
    invalid = [entry["kind"] for entry in entries if entry["status"] == "invalid"]
    missing = [entry["kind"] for entry in entries if entry["status"] == "missing"]
    required_missing = sorted(required.intersection(missing))
    required_invalid = sorted(required.intersection(invalid))
    accepted = [entry["kind"] for entry in entries if entry["status"] == "accepted"]
    target_passed = not required_missing and not required_invalid
    strict_failed = strict and bool(missing or invalid or unexpected_files)
    passed = target_passed and not strict_failed
    if required_invalid or unexpected_files or (strict and invalid):
        manifest_status = "invalid"
    elif required_missing or (strict and missing):
        manifest_status = "incomplete"
    elif missing or invalid:
        manifest_status = "accepted_with_warnings"
    else:
        manifest_status = "accepted"
    manifest: dict[str, Any] = {
        "manifest_version": INTAKE_MANIFEST_VERSION,
        "generated_at": at,
        "source": source.strip(),
        "commit_sha": commit_sha.strip(),
        "workflow_run": workflow_run.strip() if workflow_run else None,
        "tenant_id": tenant_id.strip() if tenant_id else None,
        "release_batch_id": release_batch_id,
        "execution_id": execution_id,
        "target": target,
        "strict": strict,
        "status": manifest_status,
        "accepted": accepted,
        "missing": missing,
        "invalid": invalid,
        "required_missing": required_missing,
        "required_invalid": required_invalid,
        "unexpected_files": unexpected_files,
        "entries": entries,
    }
    manifest["manifest_hash"] = _manifest_hash(manifest)

    parent = output_dir.parent
    parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}.", dir=str(parent)))
    try:
        # Unknown directory entries invalidate the submission in either mode.
        # Keep the diagnostic manifest, but publish no envelopes from that batch.
        if not unexpected_files and (passed or not strict):
            for kind, envelope in envelopes.items():
                (staging / OUTPUT_FILES[kind]).write_text(
                    json.dumps(envelope, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
        (staging / "intake-manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        if output_dir.exists() or output_dir.is_symlink():
            raise ValueError("output_dir 已存在，拒绝覆盖已有证据")
        _publish_directory_exclusive(staging, output_dir)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return manifest


def scope_rejected_kinds(manifest: Any) -> list[str]:
    """Return fixed diagnostic kinds from a digest-consistent intake manifest."""
    if not isinstance(manifest, dict) or manifest.get("manifest_hash") != _manifest_hash(manifest):
        return []
    entries, invalid = manifest.get("entries"), manifest.get("invalid")
    if not isinstance(entries, list) or not isinstance(invalid, list):
        return []
    result = []
    for kind in INPUT_FILES:
        matches = [entry for entry in entries if isinstance(entry, dict) and entry.get("kind") == kind]
        if len(matches) != 1 or kind not in invalid:
            continue
        entry = matches[0]
        errors = entry.get("errors")
        if entry.get("status") == "invalid" and isinstance(errors, list) and "customer_evidence_scope_not_supported" in errors:
            result.append(kind)
    return result


def intake_diagnostics(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """Project only known evidence kinds and fixed recovery instructions."""
    diagnostics: list[dict[str, Any]] = []
    rules = (
        ("missing", "intake_inputs_missing", "核对当前目标须提供的材料；必需项应来自本次真实执行。"),
        ("invalid", "intake_inputs_invalid", "在受控环境核对对应原件、实际执行范围和签名配置。"),
    )
    for field, code, action in rules:
        values = manifest.get(field)
        if isinstance(values, list):
            kinds = [kind for kind in INPUT_FILES if kind in values]
            if kinds:
                diagnostics.append({"reason_code": code, "kinds": kinds, "action": action})
    if manifest.get("unexpected_files"):
        markers = manifest.get("unexpected_files")
        diagnostics.append({
            "reason_code": STATIC_CHECK_INPUT if isinstance(markers, list) and _STATIC_CHECK_MARKER in markers else UNRECOGNIZED_INPUT,
            "action": STATIC_CHECK_INPUT_ACTION if isinstance(markers, list) and _STATIC_CHECK_MARKER in markers
            else "使用只含约定证据文件的输入目录；保留原始文件供排查。",
        })
    return diagnostics


def main() -> int:
    parser = argparse.ArgumentParser(description="批量校验并摄取客户 OIDC/备份/workspace smoke 证据")
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--target", choices=sorted(REQUIRED_BY_TARGET), default="pilot")
    parser.add_argument("--source", default="customer-environment")
    parser.add_argument("--commit-sha", default="customer-manual")
    parser.add_argument("--workflow-run")
    parser.add_argument("--tenant-id", default=os.getenv("EVIDENCE_TENANT_ID"))
    parser.add_argument("--release-batch-id", default=os.getenv("RELEASE_BATCH_ID"), help="生产必填发布批次；应与 readiness/preflight 使用同一值")
    parser.add_argument("--execution-id", default=os.getenv("CUSTOMER_EXECUTION_ID"), help="生产必填执行编号；应与 OIDC test_run_id 和备份 execution_id 一致")
    parser.add_argument("--strict", action="store_true", help="失败或缺失时不落地任何 envelope，并返回非零（生产始终启用）")
    parser.add_argument("--generated-at")
    parser.add_argument("--signing-private-key", default=os.getenv("EVIDENCE_ED25519_PRIVATE_KEY"))
    parser.add_argument("--signing-key-id", default=os.getenv("EVIDENCE_SIGNING_KEY_ID"))
    args = parser.parse_args()
    if args.target == "production":
        missing = [
            field for field in ("release_batch_id", "execution_id")
            if not (getattr(args, field) or "").strip()
        ]
        if missing:
            print(json.dumps({
                "intake": "invalid",
                "reason_code": "production_intake_scope_missing",
                "missing_fields": missing,
                "action": "提供本次真实执行的发布批次和执行编号后重新摄取。",
            }, ensure_ascii=False))
            return 2
    try:
        manifest = intake_customer_evidence(
            args.input_dir,
            args.output_dir,
            target=args.target,
            source=args.source,
            commit_sha=args.commit_sha,
            workflow_run=args.workflow_run,
            signing_private_key=args.signing_private_key,
            signing_key_id=args.signing_key_id,
            tenant_id=args.tenant_id,
            release_batch_id=args.release_batch_id,
            execution_id=args.execution_id,
            strict=args.strict,
            generated_at=args.generated_at,
        )
    except AtomicPublicationError as exc:
        print(json.dumps({"intake": "invalid", "reason_code": exc.reason_code,
                          "action": "检查输出路径是否已存在，并确认运行平台和目标文件系统支持原子排他发布。"}, ensure_ascii=False))
        return 2
    except (OSError, ValueError) as exc:
        print(json.dumps({"intake": "invalid", "errors": [str(exc)]}, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps({
        "intake": manifest["status"],
        "manifest_hash": manifest["manifest_hash"],
        "target": manifest["target"],
        "tenant_id": manifest["tenant_id"],
        "release_batch_id": manifest["release_batch_id"],
        "execution_id": manifest["execution_id"],
        "manifest": str(args.output_dir / "intake-manifest.json"),
        "required_missing": manifest["required_missing"],
        "required_invalid": manifest["required_invalid"],
        "diagnostics": intake_diagnostics(manifest),
    }, ensure_ascii=False, indent=2))
    accepted = manifest["status"] == "accepted" or (
        manifest["status"] == "accepted_with_warnings" and not manifest["strict"]
    )
    return 0 if accepted else 1


if __name__ == "__main__":
    raise SystemExit(main())
