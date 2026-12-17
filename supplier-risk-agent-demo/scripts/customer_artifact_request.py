"""Standard-library contract for a pinned customer evidence request."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
from typing import Any

REQUEST_VERSION = "customer-artifact-request-v1"
_REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_SHA256 = re.compile(r"[a-f0-9]{64}")
_MAX_REQUEST = 4096
ADAPTER_CONFIG_KINDS = ("oidc", "backup")
REQUEST_INPUT_ACTIONS = {
    "request_too_large": "固定工件请求最多 4 KiB。请核对是否误传完整报告。",
    "request_duplicate_fields": "请求包含重复字段，请重新取得原始固定请求，不要合并或手工修改。",
    "request_json_invalid": "请核对固定工件请求是否为有效的 UTF-8 JSON。",
}

OPTIONAL_FILES = {
    "customer_runner_summary": "runner-summary.json",
    "customer_execution_receipt": "customer-execution-receipt.json",
    "customer_execution_chain": "customer-execution-chain.json",
    "customer_custody_manifest": "customer-artifact-custody.json",
    "customer_rehearsal_verification": "customer-rehearsal-verification.json",
    "customer_acceptance": "customer-pilot-acceptance.json",
}
CUSTOMER_EVIDENCE_FILE_OPTIONS = frozenset({
    "customer_evidence_dir", "customer_intake_manifest", "customer_intake_manifest_hash", *OPTIONAL_FILES,
})

class ReceptionError(ValueError):
    """Stable reason code, deliberately excluding remote bodies or signed URLs."""


def _require(condition: Any, reason: str) -> None:
    if not condition:
        raise ReceptionError(reason)


def customer_evidence_artifact_name(run_id: int, run_attempt: int) -> str:
    return f"customer-evidence-gha-{run_id}-{run_attempt}"


def validate_request(value: Any) -> dict[str, Any]:
    fields = {"request_version", "run_id", "run_attempt", "artifact_id", "artifact_name", "archive_sha256", "release_batch_id"}
    _require(isinstance(value, dict) and set(value) == fields, "request_fields_invalid")
    _require(value["request_version"] == REQUEST_VERSION, "request_version_invalid")
    for field in ("run_id", "run_attempt", "artifact_id"):
        _require(type(value[field]) is int and value[field] > 0, "request_id_invalid")
    for field in ("artifact_name", "release_batch_id"):
        _require(isinstance(value[field], str) and _REFERENCE.fullmatch(value[field]), "request_reference_invalid")
    _require(isinstance(value["archive_sha256"], str) and _SHA256.fullmatch(value["archive_sha256"]), "request_digest_invalid")
    return dict(value)


def load_request(path: Path | None, configured_request: str) -> dict[str, Any]:
    if path is None:
        raw = configured_request.encode("utf-8")
    else:
        try:
            # Check the actual descriptor and never block waiting for a FIFO.
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as source:
                info = os.fstat(source.fileno())
                _require(stat.S_ISREG(info.st_mode), "request_file_unavailable")
                _require(info.st_size <= _MAX_REQUEST, "request_too_large")
                raw = source.read(_MAX_REQUEST + 1)
        except OSError:
            raise ReceptionError("request_file_unavailable") from None
    _require(len(raw) <= _MAX_REQUEST, "request_too_large")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            _require(key not in result, "request_duplicate_fields")
            result[key] = value
        return result

    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    except ReceptionError:
        raise
    except (ValueError, RecursionError):
        raise ReceptionError("request_json_invalid") from None
    return validate_request(value)


def valid_adapter_config_expectations(value: Any) -> bool:
    return isinstance(value, dict) and all(
        kind in ADAPTER_CONFIG_KINDS and isinstance(digest, str) and _SHA256.fullmatch(digest)
        for kind, digest in value.items()
    )
