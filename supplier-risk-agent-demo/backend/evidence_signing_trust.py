"""Trusted public-key directory for release evidence signatures.

The directory is deliberately file-based and read-only.  It contains public
keys and lifecycle metadata only; private keys remain in a KMS or CI secret
store.  A directory hash can be pinned by the release process to prevent a
different directory from silently becoming the trust root.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any

from backend.evidence_json import read_evidence_json
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM, public_key_fingerprint


TRUST_DIRECTORY_SCHEMA_VERSION = "evidence-signing-key-directory-v1"
TRUSTED_KEY_STATUSES = frozenset({"active", "retiring", "revoked"})


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def directory_hash(directory: dict[str, Any]) -> str:
    content = {key: value for key, value in directory.items() if key != "directory_hash"}
    return hashlib.sha256(canonical_json(content).encode("utf-8")).hexdigest()


def load_trust_directory(path: str | Path, expected_hash: str | None = None) -> dict[str, Any]:
    try:
        directory = read_evidence_json(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError(f"受信签名目录无法读取：{type(exc).__name__}") from exc
    validate_trust_directory(directory, expected_hash=expected_hash)
    return directory


def validate_trust_directory(directory: Any, *, expected_hash: str | None = None) -> None:
    if not isinstance(directory, dict) or directory.get("schema_version") != TRUST_DIRECTORY_SCHEMA_VERSION:
        raise ValueError("受信签名目录 schema_version 不受支持")
    if not isinstance(directory.get("directory_id"), str) or not directory["directory_id"].strip():
        raise ValueError("受信签名目录缺少 directory_id")
    if not isinstance(directory.get("issuer"), str) or not directory["issuer"].strip():
        raise ValueError("受信签名目录缺少 issuer")
    _parse_time(directory.get("published_at"), field="published_at", required=True)
    keys = directory.get("keys")
    if not isinstance(keys, list) or not keys:
        raise ValueError("受信签名目录必须包含至少一个 key")
    seen: set[tuple[str, str]] = set()
    revoked_by_fingerprint: dict[str, bool] = {}
    for entry in keys:
        _validate_key_entry(entry, seen)
        fingerprint = entry["public_key_fingerprint"]
        revoked = entry["status"] == "revoked"
        if revoked_by_fingerprint.setdefault(fingerprint, revoked) != revoked:
            raise ValueError("受信签名目录同一公钥存在撤销状态冲突")
    actual_hash = directory_hash(directory)
    if directory.get("directory_hash") != actual_hash:
        raise ValueError("受信签名目录哈希不匹配")
    if expected_hash and directory.get("directory_hash") != expected_hash.strip().lower():
        raise ValueError("受信签名目录与独立哈希锚点不匹配")


def _validate_key_entry(entry: Any, seen: set[tuple[str, str]]) -> None:
    if not isinstance(entry, dict):
        raise ValueError("受信签名目录 key 必须是对象")
    key_id = entry.get("key_id")
    algorithm = entry.get("algorithm")
    if not isinstance(key_id, str) or not key_id.strip():
        raise ValueError("受信签名目录 key 缺少 key_id")
    if algorithm != ED25519_SIGNATURE_ALGORITHM:
        raise ValueError("受信签名目录包含不支持的签名算法")
    identity = (key_id, algorithm)
    if identity in seen:
        raise ValueError(f"受信签名目录存在重复 key：{key_id}")
    seen.add(identity)
    public_key = entry.get("public_key")
    fingerprint = public_key_fingerprint(public_key)
    if not fingerprint or entry.get("public_key_fingerprint") != fingerprint:
        raise ValueError(f"受信签名目录 key {key_id} 公钥指纹不匹配")
    status = entry.get("status")
    if not isinstance(status, str) or status not in TRUSTED_KEY_STATUSES:
        raise ValueError(f"受信签名目录 key {key_id} 状态不受支持")
    not_before = _parse_time(entry.get("not_before"), field=f"{key_id}.not_before")
    not_after = _parse_time(entry.get("not_after"), field=f"{key_id}.not_after")
    if not_before and not_after and not_after < not_before:
        raise ValueError(f"受信签名目录 key {key_id} 有效期倒置")
    if status == "revoked" and not entry.get("revocation_reference"):
        raise ValueError(f"受信签名目录已撤销 key {key_id} 缺少撤销回执")


def verify_trusted_evidence_key(
    directory: dict[str, Any],
    signature: dict[str, Any],
    *,
    as_of: datetime | None = None,
) -> dict[str, Any]:
    """Return a safe verification result; never return the public key material."""
    validate_trust_directory(directory)
    key_id = signature.get("key_id")
    algorithm = signature.get("algorithm")
    entry = next(
        (item for item in directory["keys"] if item.get("key_id") == key_id and item.get("algorithm") == algorithm),
        None,
    )
    result: dict[str, Any] = {
        "directory_id": directory["directory_id"],
        "directory_hash": directory["directory_hash"],
        "key_id": key_id,
        "algorithm": algorithm,
        "status": (entry or {}).get("status", "unknown"),
        "validity": "unknown",
        "verified": False,
    }
    if entry is None:
        result["reason"] = "unknown_key"
        return result
    if signature.get("public_key") != entry.get("public_key") or signature.get("public_key_fingerprint") != entry.get("public_key_fingerprint"):
        result["reason"] = "public_key_mismatch"
        return result
    current = as_of or datetime.now(timezone.utc)
    try:
        not_before = _parse_time(entry.get("not_before"), field="not_before")
        not_after = _parse_time(entry.get("not_after"), field="not_after")
    except ValueError:
        result["validity"] = "invalid"
        result["reason"] = "invalid_validity_window"
        return result
    if not_before and current < not_before:
        result["validity"] = "not_yet_valid"
        result["reason"] = "not_yet_valid"
        return result
    if not_after and current > not_after:
        result["validity"] = "expired"
        result["reason"] = "expired"
        return result
    result["validity"] = "valid"
    if entry.get("status") not in {"active", "retiring"}:
        result["reason"] = "revoked"
        return result
    result["verified"] = True
    result["reason"] = "trusted"
    return result


def _parse_time(value: Any, *, field: str, required: bool = False) -> datetime | None:
    if not value:
        if required:
            raise ValueError(f"受信签名目录缺少 {field}")
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"受信签名目录 {field} 不是有效时间") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"受信签名目录 {field} 必须包含时区")
    return parsed.astimezone(timezone.utc)
