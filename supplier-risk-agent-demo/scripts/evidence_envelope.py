"""Wrap a JSON evidence payload with provenance and an integrity hash."""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any

from backend.evidence_json import read_evidence_json
from backend.model_validation_signing import Ed25519Signer, public_key_fingerprint, verify_signature


ENVELOPE_VERSION = "evidence-envelope-v1"
_TENANT_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def canonical_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def payload_hash(payload: Any) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _signature_body(envelope: dict[str, Any]) -> dict[str, Any]:
    return {
        "envelope_version": envelope["envelope_version"],
        "provenance": envelope["provenance"],
        "payload_hash": envelope["payload_hash"],
    }


def build_envelope(payload: Any, *, source: str, commit_sha: str, generated_at: str | None = None, workflow_run: str | None = None, tenant_id: str | None = None, release_batch_id: str | None = None, signing_private_key: str | None = None, signing_key_id: str | None = None) -> dict[str, Any]:
    timestamp = generated_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    parsed_timestamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if parsed_timestamp.tzinfo is None:
        raise ValueError("evidence generated_at must include a timezone")
    if not source.strip() or not commit_sha.strip():
        raise ValueError("evidence source and commit SHA are required")
    if tenant_id is not None and not _TENANT_REFERENCE.fullmatch(tenant_id.strip()):
        raise ValueError("evidence tenant_id is invalid")
    if release_batch_id is not None and not _TENANT_REFERENCE.fullmatch(release_batch_id.strip()):
        raise ValueError("evidence release_batch_id is invalid")
    envelope = {
        "envelope_version": ENVELOPE_VERSION,
        "provenance": {
            "source": source.strip(),
            "commit_sha": commit_sha.strip(),
            "generated_at": timestamp,
            "workflow_run": workflow_run.strip() if workflow_run else None,
        },
        "payload_hash": payload_hash(payload),
        "payload": payload,
    }
    if tenant_id is not None:
        envelope["provenance"]["tenant_id"] = tenant_id.strip()
    if release_batch_id is not None:
        envelope["provenance"]["release_batch_id"] = release_batch_id.strip()
    if signing_key_id and not signing_private_key:
        raise ValueError("evidence signing key id is required when a private key is configured")
    if signing_private_key:
        if not signing_key_id or not signing_key_id.strip():
            raise ValueError("evidence signing key id is required when a private key is provided")
        try:
            private_key = base64.b64decode(signing_private_key, validate=True)
        except (ValueError, TypeError) as exc:
            raise ValueError("evidence signing private key must be base64") from exc
        signer = Ed25519Signer(private_key, signing_key_id.strip())
        body = _signature_body(envelope)
        envelope["signature"] = {
            "algorithm": signer.algorithm,
            "key_id": signer.key_id,
            "public_key": signer.public_key,
            "public_key_fingerprint": public_key_fingerprint(signer.public_key),
            "value": signer.sign(body),
            "body": body,
        }
    return envelope


def main() -> int:
    parser = argparse.ArgumentParser(description="为 JSON 验收证据添加来源、时间和完整性封套")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source", default=os.getenv("EVIDENCE_SOURCE", "local"))
    parser.add_argument("--commit-sha", default=os.getenv("GITHUB_SHA", "local"))
    parser.add_argument("--workflow-run", default=os.getenv("GITHUB_RUN_ID"))
    parser.add_argument("--tenant-id", default=os.getenv("EVIDENCE_TENANT_ID") or None)
    parser.add_argument("--release-batch-id", default=os.getenv("RELEASE_BATCH_ID"))
    parser.add_argument("--signing-private-key", default=os.getenv("EVIDENCE_ED25519_PRIVATE_KEY"))
    parser.add_argument("--signing-key-id", default=os.getenv("EVIDENCE_SIGNING_KEY_ID"))
    args = parser.parse_args()
    payload = read_evidence_json(args.input.read_text(encoding="utf-8"))
    envelope = build_envelope(
        payload,
        source=args.source,
        commit_sha=args.commit_sha,
        workflow_run=args.workflow_run,
        tenant_id=args.tenant_id,
        release_batch_id=args.release_batch_id,
        signing_private_key=args.signing_private_key,
        signing_key_id=args.signing_key_id,
    )
    args.output.write_text(json.dumps(envelope, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
