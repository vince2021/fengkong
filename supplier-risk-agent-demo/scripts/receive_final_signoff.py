"""Receive a pinned customer signoff artifact; never authorize deployment."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from scripts.evidence_envelope import read_evidence_json
from scripts.intake_customer_evidence import _publish_directory_exclusive
import tempfile
from typing import Any

from backend.evidence_signing_trust import load_trust_directory
from scripts.customer_pilot_acceptance import verify_acceptance
from scripts.customer_artifact_request import load_request
from scripts.final_release_acceptance import _time, verify_final_signature
from scripts.receive_customer_artifact import GitHubArtifactClient, ReceptionError, extract_fixed_files, fetch_pinned_archive_with_origin, validate_request
from scripts.verify_release_artifact_safety import verify_artifacts


VERSION = "customer-final-signoff-reception-v1"
ACCEPTANCE_FILE = "final-customer-acceptance.json"
SIGNATURE_FILE = "final-customer-acceptance-envelope.json"
FILES = {ACCEPTANCE_FILE, SIGNATURE_FILE}


def _require(condition: Any, reason: str) -> None:
    if not condition:
        raise ReceptionError(reason)


def receive_final_signoff(request: Any, output_dir: Path, *, repository: str, workflow_id: int,
                          commit_sha: str, tenant_id: str, target: str, release_batch_id: str,
                          trust_directory_path: Path, expected_trust_directory_hash: str,
                          token: str = "", client: Any = None, now: datetime | None = None) -> dict:
    request = validate_request(request)
    _require(request["artifact_name"] == "customer-final-signoff", "final_signoff_artifact_name_invalid")
    _require(target in {"pilot", "production"}, "final_signoff_target_invalid")
    _require(isinstance(tenant_id, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", tenant_id), "final_signoff_tenant_invalid")
    _require(isinstance(expected_trust_directory_hash, str) and re.fullmatch(r"[a-f0-9]{64}", expected_trust_directory_hash), "final_signoff_trust_anchor_missing")
    _require(not output_dir.exists() and not output_dir.is_symlink(), "final_signoff_output_exists")
    try:
        directory = load_trust_directory(trust_directory_path, expected_trust_directory_hash)
    except (ValueError, UnicodeDecodeError):
        raise ReceptionError("final_signoff_trust_directory_invalid") from None
    current = now or datetime.now(timezone.utc)
    client = client or GitHubArtifactClient(repository, token)
    archive, created_at = fetch_pinned_archive_with_origin(request, repository=repository, workflow_id=workflow_id, commit_sha=commit_sha,
                                                            release_batch_id=release_batch_id, client=client, now=current)
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".final-signoff-", dir=output_dir.parent) as temp:
        stage = Path(temp) / "received"
        stage.mkdir()
        paths = extract_fixed_files(archive, stage, allowed_files=FILES, required_files=FILES)
        _require(verify_artifacts(paths)["status"] == "passed", "final_signoff_safety_failed")
        try:
            acceptance = read_evidence_json(paths[ACCEPTANCE_FILE].read_text(encoding="utf-8"))
            envelope = read_evidence_json(paths[SIGNATURE_FILE].read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            raise ReceptionError("final_signoff_json_invalid") from None
        _require(isinstance(acceptance, dict) and isinstance(envelope, dict), "final_signoff_json_invalid")
        valid, _ = verify_acceptance(acceptance, target=target, tenant_id=tenant_id, release_batch_id=release_batch_id,
                                     now=current, require_accepted=True)
        _require(valid, "final_signoff_acceptance_invalid")
        _require(not verify_final_signature(envelope, acceptance=acceptance, tenant_id=tenant_id, batch_id=release_batch_id,
                                            commit_sha=commit_sha, directory=directory, now=current), "final_signoff_signature_invalid")
        signed_at = _time(envelope["provenance"]["generated_at"])
        accepted_at = _time(acceptance["accepted_at"])
        # The GitHub creation timestamp may only identify a whole second.
        cutoff = created_at.replace(microsecond=0) + timedelta(seconds=1)
        _require(accepted_at is not None and signed_at is not None
                 and accepted_at <= signed_at < cutoff, "final_signoff_after_artifact_creation")
        summary = {"reception_version": VERSION, "status": "received", "repository": repository,
                   "workflow_id": workflow_id, "run_id": request["run_id"], "run_attempt": request["run_attempt"],
                   "artifact_id": request["artifact_id"], "archive_sha256": request["archive_sha256"],
                   "artifact_created_at": created_at.astimezone(timezone.utc).isoformat(),
                   "accepted_at": accepted_at.astimezone(timezone.utc).isoformat(),
                   "signed_at": signed_at.astimezone(timezone.utc).isoformat(),
                   "commit_sha": commit_sha, "target": target, "tenant_id": tenant_id, "release_batch_id": release_batch_id,
                   "trust_directory_hash": directory["directory_hash"],
                   "file_sha256": {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in paths.items()},
                   "final_release_verified": False, "identity_verified": False, "release_authorized": False}
        (stage / "reception-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _publish_directory_exclusive(stage, output_dir)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="接收固定来源的最终签收；不批准发布")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--trust-directory", type=Path, required=True)
    parser.add_argument("--expected-trust-directory-hash", required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--trusted-workflow-id", type=int, required=True)
    parser.add_argument("--expected-commit-sha", required=True)
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--target", choices=("pilot", "production"), required=True)
    parser.add_argument("--release-batch-id", required=True)
    args = parser.parse_args()
    try:
        request = load_request(None, os.environ.get("FINAL_SIGNOFF_REQUEST", ""))
        result = receive_final_signoff(request, args.output_dir, repository=args.repository, workflow_id=args.trusted_workflow_id,
                                       commit_sha=args.expected_commit_sha, tenant_id=args.tenant_id, target=args.target,
                                       release_batch_id=args.release_batch_id, trust_directory_path=args.trust_directory,
                                       expected_trust_directory_hash=args.expected_trust_directory_hash,
                                       token=os.environ.get("GH_TOKEN", ""))
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (ValueError, OSError, UnicodeDecodeError, TypeError, KeyError, RecursionError) as error:
        reason = str(error) if isinstance(error, ReceptionError) else "final_signoff_input_invalid"
        print(json.dumps({"reception_version": VERSION, "status": "blocked", "reason_code": reason, "release_authorized": False}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
