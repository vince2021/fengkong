"""Validate advanced workflow-dispatch options before evaluating release steps."""
from __future__ import annotations

import json
import os
from pathlib import Path, PurePosixPath

from scripts.customer_artifact_request import _REFERENCE, _SHA256


BOOLEAN_OPTIONS = frozenset({
    "require_signed_evidence", "require_independent_review", "require_intake_manifest", "require_customer_acceptance",
    "require_signed_preflight", "require_intake_evidence_binding", "preflight_probe_oidc", "preflight_probe_runtime_identity",
    "capture_runtime_identity_evidence",
    "prepare_customer_review",
})
PATH_OPTIONS = frozenset({
    "release_review_receipt", "customer_evidence_dir", "customer_intake_manifest", "customer_custody_manifest",
    "customer_execution_receipt", "customer_execution_chain", "customer_rehearsal_verification", "customer_acceptance",
    "customer_acceptance_sla_policy", "release_event_log", "release_bundle_verification",
})
STRING_OPTIONS = PATH_OPTIONS | {"trusted_signing_fingerprint", "required_customer_checks", "release_retention_until",
                                 "release_retention_policy_ref", "release_archive_id", "customer_intake_manifest_hash"}


def load_release_options(raw: str) -> dict:
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError
            result[key] = value
        return result

    try:
        options = json.loads(raw, object_pairs_hook=unique)
    except (ValueError, TypeError, RecursionError):
        raise ValueError("release_options_json_invalid") from None
    if not isinstance(options, dict) or set(options) - (BOOLEAN_OPTIONS | STRING_OPTIONS | {"customer_artifact_request", "customer_evidence_source", "release_batch_id"}):
        raise ValueError("release_options_fields_invalid")
    for key, value in options.items():
        if key == "release_batch_id":
            if not isinstance(value, str) or (value and not _REFERENCE.fullmatch(value)):
                raise ValueError("release_options_batch_invalid")
        elif key == "customer_evidence_source":
            if value not in ("auto", "artifact", "files"):
                raise ValueError("release_options_customer_evidence_source_invalid")
        elif key == "customer_artifact_request":
            if value is not None and not isinstance(value, dict):
                raise ValueError("release_options_customer_artifact_request_invalid")
        elif key in BOOLEAN_OPTIONS:
            if type(value) is not bool:
                raise ValueError("release_options_boolean_invalid")
        elif not isinstance(value, str) or len(value) > 1024 or any(ord(char) < 32 for char in value):
            raise ValueError("release_options_string_invalid")
        elif key in PATH_OPTIONS and value and (PurePosixPath(value).is_absolute() or ".." in PurePosixPath(value).parts or "\\" in value or ":" in value):
            raise ValueError("release_options_path_invalid")
    if manifest_hash := options.get("customer_intake_manifest_hash"):
        if not _SHA256.fullmatch(manifest_hash):
            raise ValueError("release_options_intake_manifest_hash_invalid")
        if not options.get("customer_intake_manifest") or not options.get("customer_evidence_dir"):
            raise ValueError("release_options_intake_manifest_paths_missing")
    if options.get("prepare_customer_review") and options.get("release_review_receipt"):
        raise ValueError("release_options_preparation_review_conflict")
    return options


def main() -> int:
    try:
        options = load_release_options(os.environ.get("RELEASE_WORKFLOW_OPTIONS", "{}"))
        if os.environ.get("RELEASE_DISPATCH_TARGET") == "production":
            missing = []
            if os.environ.get("RELEASE_DISPATCH_PROBE_DATABASE") != "true":
                missing.append("preflight_probe_database")
            if options.get("preflight_probe_oidc") is not True:
                missing.append("release_options.preflight_probe_oidc")
            if not options.get("prepare_customer_review") and not options.get("release_review_receipt", "").strip():
                missing.append("release_options.release_review_receipt")
            if missing:
                print(json.dumps({"status": "blocked", "reason_code": "production_dispatch_inputs_missing", "missing": missing}))
                if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
                    try:
                        with Path(summary).open("a", encoding="utf-8") as output:
                            output.write("## 生产发布参数不完整\n\n"
                                         + "".join(f"- 请配置 `{field}`\n" for field in missing)
                                         + "\n尚未启动客户预检。如需先取得复核回执，请运行独立复核准备。\n")
                    except OSError:
                        pass  # stdout preserves the machine-readable diagnosis.
                return 1
        print(json.dumps({"status": "validated", "option_keys": sorted(options)}))
        return 0
    except ValueError as error:
        print(json.dumps({"status": "blocked", "reason_code": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
