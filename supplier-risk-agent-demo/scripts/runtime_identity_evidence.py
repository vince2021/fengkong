"""Capture a deployed API runtime identity as a signed, non-secret evidence envelope.

The command performs one HTTPS GET and records only release metadata and safe
status fields. It never logs the URL, response body, credentials, or database
connection details. A failed observation is still written as blocked evidence
when an output path is supplied, while strict callers receive a non-zero exit.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import json
import os
import re
import ssl
from pathlib import Path
from urllib.parse import urlparse

from scripts.evidence_envelope import build_envelope, canonical_json
from scripts.http_probe import read_probe_response


EVIDENCE_VERSION = "deployment-runtime-observation-evidence-v1"
_IMAGE_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def verify_runtime_observation(path: Path, *, trusted_directory: dict | None, expected_tenant_id: str | None,
                               expected_release_batch_id: str | None, expected_commit_sha: str | None,
                               expected_deployment_identity: dict | None, now: datetime,
                               max_age_hours: int = 168, expected_artifact_hash: str | None = None) -> tuple[bool, list[str]]:
    """Recheck a frozen observation, including its trusted envelope and scope."""
    from scripts.pilot_readiness import EVIDENCE_SPECS, _load_envelope, _status_for

    if path.is_symlink() or not path.is_file():
        return False, ["runtime_observation_file_unsafe"]
    if trusted_directory is None:
        return False, ["runtime_observation_trust_directory_missing"]
    try:
        encoded = path.read_bytes()
        payload, provenance, error = _load_envelope(
            path, now=now, max_age=timedelta(hours=max_age_hours), trusted_directory=trusted_directory,
            expected_tenant_id=expected_tenant_id, expected_release_batch_id=expected_release_batch_id,
            require_payload_tenant=True, encoded=encoded)
    except (OSError, ValueError, TypeError, KeyError):
        return False, ["runtime_observation_envelope_invalid"]
    if error is not None or (expected_commit_sha is not None and provenance.get("commit_sha") != expected_commit_sha):
        return False, ["runtime_observation_envelope_invalid"]
    if expected_artifact_hash is not None:
        actual_hash = hashlib.sha256(canonical_json(json.loads(encoded)).encode("utf-8")).hexdigest()
        if actual_hash != expected_artifact_hash:
            return False, ["runtime_observation_artifact_hash_mismatch"]
    spec = next(item for item in EVIDENCE_SPECS if item.key == "runtime_identity_observation")
    if _status_for(spec, payload)[0] != "passed":
        return False, ["runtime_observation_failed"]
    if (expected_release_batch_id is not None and payload.get("release_batch_id") != expected_release_batch_id) or (
        expected_deployment_identity is not None and any(payload.get(key) != value for key, value in expected_deployment_identity.items())
    ):
        return False, ["runtime_observation_identity_mismatch"]
    return True, []


def _safe_url(value: str) -> tuple[str | None, str | None, str | None]:
    try:
        parsed = urlparse(value)
        port = parsed.port or 443
    except ValueError:
        return None, None, None
    if parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        return None, None, None
    return parsed.hostname, parsed.path or "/", str(port)


def observe_runtime_identity(
    url: str,
    *,
    expected: dict[str, str] | None = None,
    release_batch_id: str | None = None,
    expected_tenant_id: str | None = None,
) -> dict[str, object]:
    host, path, port = _safe_url(url)
    if not host or not path or not port:
        return {
            "schema_version": EVIDENCE_VERSION,
            "passed": False,
            "environment": "customer-runtime",
            "endpoint_host": None,
            "runtime_status": "blocked",
            "checks": {"https_endpoint": "failed", "runtime_ready": "failed", "expected_identity": "failed"},
            "reason": "运行时身份 URL 必须是无凭据、无 query/fragment 的 HTTPS URL",
        }
    connection = None
    try:
        connection = http.client.HTTPSConnection(host, int(port), timeout=8, context=ssl.create_default_context())
        connection.request("GET", path, headers={"Accept": "application/json"})
        response = connection.getresponse()
        raw = read_probe_response(response)
        if response.status != 200:
            return {
                "schema_version": EVIDENCE_VERSION,
                "passed": False,
                "environment": "customer-runtime",
                "endpoint_host": host,
                "runtime_status": "blocked",
                "checks": {"https_endpoint": "passed", "runtime_ready": "failed", "expected_identity": "failed"},
                "http_status": response.status,
                "reason": "运行时身份端点返回非 200 状态",
            }
        payload = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, http.client.HTTPException, RecursionError):
        return {
            "schema_version": EVIDENCE_VERSION,
            "passed": False,
            "environment": "customer-runtime",
            "endpoint_host": host,
            "runtime_status": "blocked",
            "checks": {"https_endpoint": "passed", "runtime_ready": "failed", "expected_identity": "failed"},
            "reason": "运行时身份 HTTPS 观察失败",
        }
    finally:
        if connection is not None:
            connection.close()

    if not isinstance(payload, dict) or payload.get("schema_version") != "deployment-runtime-identity-v1":
        return {
            "schema_version": EVIDENCE_VERSION,
            "passed": False,
            "environment": "customer-runtime",
            "endpoint_host": host,
            "runtime_status": "blocked",
            "checks": {"https_endpoint": "passed", "runtime_ready": "failed", "expected_identity": "failed"},
            "reason": "运行时身份 schema 无效",
        }
    image_digest = payload.get("image_digest")
    commit_sha = payload.get("commit_sha")
    migration_head = payload.get("migration_head")
    valid_identity = (
        isinstance(image_digest, str)
        and bool(_IMAGE_DIGEST.fullmatch(image_digest))
        and isinstance(commit_sha, str)
        and bool(_REFERENCE.fullmatch(commit_sha))
        and isinstance(migration_head, str)
        and bool(_REFERENCE.fullmatch(migration_head))
    )
    expected = expected or {}
    expected_complete = all(expected.get(key, "") for key in ("image_digest", "commit_sha", "migration_head"))
    expected_match = expected_complete and valid_identity and all(
        payload.get(key) == expected[key] for key in ("image_digest", "commit_sha", "migration_head")
    )
    tenant_match = expected_tenant_id is None or payload.get("tenant_id") == expected_tenant_id
    expected_match = bool(expected_match and tenant_match)
    checks = payload.get("checks")
    runtime_ready = payload.get("status") == "ready" and isinstance(checks, dict) and all(
        isinstance(checks.get(key), dict) and checks[key].get("status") == "ready"
        for key in ("image_digest", "commit_sha", "migration_head")
    )
    passed = bool(runtime_ready and valid_identity and expected_match)
    result = {
        "schema_version": EVIDENCE_VERSION,
        "passed": passed,
        "environment": "customer-runtime",
        "endpoint_host": host,
        "runtime_status": payload.get("status") if isinstance(payload.get("status"), str) else "blocked",
        "image_digest": image_digest if valid_identity else None,
        "commit_sha": commit_sha if valid_identity else None,
        "migration_head": migration_head if valid_identity else None,
        "tenant_id": payload.get("tenant_id") if isinstance(payload.get("tenant_id"), str) and _REFERENCE.fullmatch(payload["tenant_id"]) else None,
        "checks": {
            "https_endpoint": "passed",
            "runtime_ready": "passed" if runtime_ready else "failed",
            "expected_identity": "passed" if expected_match else "failed",
        },
        "observed_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    }
    if release_batch_id:
        if not _REFERENCE.fullmatch(release_batch_id.strip()):
            result["passed"] = False
            result["checks"]["expected_identity"] = "failed"
            result["reason"] = "release_batch_id 格式无效"
        else:
            result["release_batch_id"] = release_batch_id.strip()
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="捕获客户 API 运行时部署身份 evidence envelope")
    parser.add_argument("--url", default=os.getenv("RUNTIME_IDENTITY_URL", ""))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source", default=os.getenv("EVIDENCE_SOURCE", "customer-runtime-observation"))
    parser.add_argument("--commit-sha", default=os.getenv("GITHUB_SHA", "local"))
    parser.add_argument("--workflow-run", default=os.getenv("GITHUB_RUN_ID"))
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--release-batch-id", default=os.getenv("RELEASE_BATCH_ID"))
    parser.add_argument("--tenant-id", default=os.getenv("EVIDENCE_TENANT_ID"))
    args = parser.parse_args()
    expected = {
        "image_digest": os.getenv("DEPLOYMENT_EXPECTED_IMAGE_DIGEST", "").strip(),
        "commit_sha": os.getenv("DEPLOYMENT_EXPECTED_COMMIT_SHA", "").strip(),
        "migration_head": os.getenv("DEPLOYMENT_EXPECTED_MIGRATION_HEAD", "").strip(),
    }
    payload = observe_runtime_identity(args.url, expected=expected, release_batch_id=args.release_batch_id, expected_tenant_id=args.tenant_id)
    envelope = build_envelope(
        payload,
        source=args.source,
        commit_sha=args.commit_sha,
        workflow_run=args.workflow_run,
        tenant_id=args.tenant_id,
        release_batch_id=args.release_batch_id,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(envelope, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": "passed" if payload["passed"] else "blocked", "output": args.output.name}, ensure_ascii=False))
    return 0 if not args.strict or payload["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
