"""Freeze existing review inputs; verify downloads against an independent hash.

This is a transport snapshot, never a review decision or release approval.
After review, run the normal live preflight against these exact readiness and
intake files, writing final reports outside this immutable directory.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any

from backend.evidence_signing_trust import load_trust_directory
from scripts.customer_pilot_preflight import non_customer_evidence_reason, preflight_intake_binding_failures, preflight_readiness_binding_failures, ready_for_independent_review, verify_preflight_report
from scripts.deployment_identity import bind_deployment_identities, report_deployment_identity
from scripts.evidence_envelope import canonical_json, read_evidence_json
from scripts.final_release_acceptance import DEFAULT_DELIVERY_MAX_AGE_HOURS, valid_delivery_max_age
from scripts.intake_customer_evidence import (
    OUTPUT_FILES, _publish_directory_exclusive, intake_manifest_matches_hash,
    readiness_intake_binding_error, validate_intake_manifest,
)
from scripts.release_evidence_age import bounded_evidence_age
from scripts.pilot_release_gate import evaluate_report
from scripts.receive_customer_artifact import ADAPTER_CONFIG_KINDS, OPTIONAL_FILES, valid_adapter_config_expectations
from scripts.customer_evidence_runner import verify_runner_summary
from scripts.postgres_release_binding import POSTGRES_EVIDENCE_FILE, verify_postgres_binding
from scripts.validate_customer_evidence import backup_restore_observation
from scripts.verify_release_artifact_safety import verify_artifacts


VERSION = "customer-review-handoff-v1"
INDEX = "handoff-manifest.json"
ARTIFACT_FILES = {**OPTIONAL_FILES,
                  "runtime_identity": "runtime-identity-observation.json",
                  "acceptance_sla_policy": "customer-acceptance-sla-policy.json"}
# Public archive/custody vocabulary for optional handoff files.  The
# customer-acceptance record is not a bundle field, but resume may add it to
# the final archive after the independent review returns it.
ARTIFACT_ARCHIVE_KINDS = {
    "customer_execution_receipt": "customer-execution-receipt",
    "customer_execution_chain": "customer-execution-chain",
    "customer_custody_manifest": "custody-manifest",
    "customer_rehearsal_verification": "customer-rehearsal-verification",
    "customer_acceptance": "customer-acceptance",
    "customer_runner_summary": "customer-runner-summary",
    "runtime_identity": "runtime-identity",
    "acceptance_sla_policy": "customer-acceptance-sla-policy",
}
_FIXED = {"pilot-readiness.json", "preflight-for-review.json", "trusted-signing-directory.json", "evidence/intake-manifest.json",
          "evidence/" + POSTGRES_EVIDENCE_FILE}
_ALLOWED = _FIXED | set(ARTIFACT_FILES.values()) | {f"evidence/{name}" for name in OUTPUT_FILES.values()}
_MAX_FILE = 2 * 1024 * 1024


def _require(condition: Any, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def _validate_artifact_file_contract() -> None:
    """Reject ambiguous optional kind -> basename mappings before I/O.

    The transport and later archive/custody stages identify optional files by
    their fixed basename.  A future addition that reuses a basename would be
    silently overwritten by a dict merge, so fail closed at both handoff
    preparation and verification instead of allowing kind drift.
    """
    values = list(ARTIFACT_FILES.values())
    _require(len(values) == len(set(values)), "handoff_artifact_file_contract_invalid")
    _require(set(ARTIFACT_ARCHIVE_KINDS) == set(ARTIFACT_FILES), "handoff_artifact_file_contract_invalid")
    _require(all(isinstance(kind, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", kind)
                 for kind in ARTIFACT_ARCHIVE_KINDS.values()), "handoff_artifact_file_contract_invalid")
    _require(len(set(ARTIFACT_ARCHIVE_KINDS.values())) == len(ARTIFACT_ARCHIVE_KINDS),
             "handoff_artifact_file_contract_invalid")
    _require(not set(values) & _FIXED, "handoff_artifact_file_contract_invalid")
    _require(all(isinstance(name, str) and Path(name).name == name and name not in {"", ".", ".."}
               for name in values), "handoff_artifact_file_contract_invalid")


def _read(path: Path) -> tuple[bytes, dict]:
    _require(path.is_file() and not path.is_symlink() and path.stat().st_size <= _MAX_FILE, "handoff_file_unsafe")
    raw = path.read_bytes()
    _require(len(raw) <= _MAX_FILE, "handoff_file_too_large")
    value = read_evidence_json(raw)
    _require(isinstance(value, dict), "handoff_json_invalid")
    return raw, value


def _index_hash(index: dict) -> str:
    return hashlib.sha256(canonical_json({key: value for key, value in index.items() if key != "handoff_hash"}).encode()).hexdigest()


def _config_review(reported: dict[str, str], expected: dict[str, str]) -> dict:
    _require(expected.keys() <= reported.keys(), "handoff_adapter_config_digest_missing")
    _require(all(reported[kind] == digest for kind, digest in expected.items()), "handoff_adapter_config_digest_mismatch")
    return {
        kind: {
            "status": ("matched_independent_expectation" if kind in expected else
                       "source_reported_only" if kind in reported else "not_provided"),
            **({"sha256": reported[kind]} if kind in reported else {}),
        }
        for kind in ADAPTER_CONFIG_KINDS
    }


def _validate_inputs(root: Path, *, target: str, tenant_id: str, release_batch_id: str, commit_sha: str,
                     trust_directory: Path, expected_trust_directory_hash: str, now: datetime,
                     max_age_hours: int, expected_configs: dict[str, str],
                     frozen_max_age_hours: int | None = None,
                     expected_intake_manifest_hash: str | None = None) -> tuple[str | None, int, dict, int | None]:
    _require(target in {"pilot", "production"}, "handoff_target_invalid")
    for value in (tenant_id, release_batch_id):
        _require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", value), "handoff_scope_invalid")
    _require(isinstance(commit_sha, str) and re.fullmatch(r"[a-f0-9]{40}", commit_sha), "handoff_commit_invalid")
    _require(isinstance(expected_trust_directory_hash, str) and re.fullmatch(r"[a-f0-9]{64}", expected_trust_directory_hash), "handoff_trust_anchor_missing")
    directory = load_trust_directory(trust_directory, expected_hash=expected_trust_directory_hash)
    # The distributed public directory is a convenience copy, not a trust root.
    load_trust_directory(root / "trusted-signing-directory.json", expected_hash=expected_trust_directory_hash)
    _, readiness = _read(root / "pilot-readiness.json")
    _, preflight = _read(root / "preflight-for-review.json")
    prepared_hours = preflight.get("evidence_max_age_hours", DEFAULT_DELIVERY_MAX_AGE_HOURS)
    _require(valid_delivery_max_age(prepared_hours), "handoff_preflight_max_age_invalid")
    if frozen_max_age_hours is not None:
        _require(frozen_max_age_hours <= prepared_hours, "handoff_index_max_age_invalid")
    max_age_hours = bounded_evidence_age(
        min(max_age_hours, prepared_hours, frozen_max_age_hours or DEFAULT_DELIVERY_MAX_AGE_HOURS),
        readiness.get("evidence_max_age_hours"),
    )
    _, manifest = _read(root / "evidence/intake-manifest.json")
    if expected_intake_manifest_hash is not None:
        _require(isinstance(expected_intake_manifest_hash, str) and re.fullmatch(r"[a-f0-9]{64}", expected_intake_manifest_hash),
                 "handoff_intake_selection_invalid")
        _require(intake_manifest_matches_hash(manifest, expected_intake_manifest_hash), "handoff_intake_selection_mismatch")
    _require(target != "production" or manifest.get("execution_id") is not None,
             "handoff_production_intake_execution_missing")
    valid, _ = evaluate_report(readiness, target=target, now=now, require_signatures=True,
                               trusted_directory_id=directory["directory_id"], require_intake_manifest=True,
                               max_age_hours=max_age_hours)
    _require(valid, "handoff_readiness_invalid")
    _, error = verify_postgres_binding(readiness, root / "evidence", now=now, trusted_directory=directory,
                                       max_age_hours=max_age_hours)
    _require(error is None, error or "handoff_postgres_binding_invalid")
    _require(readiness.get("expected_commit_sha") == commit_sha, "handoff_readiness_commit_mismatch")
    _require(readiness.get("tenant_id") == tenant_id and readiness.get("release_batch_id") == release_batch_id, "handoff_readiness_scope_mismatch")
    _require(readiness.get("intake", {}).get("manifest_hash") == manifest.get("manifest_hash"), "handoff_readiness_intake_mismatch")
    valid, _ = verify_preflight_report(preflight, target=target, expected_tenant_id=tenant_id, expected_release_batch_id=release_batch_id,
                                      trusted_directory=directory, require_trusted_signature=True, now=now, max_age_hours=max_age_hours)
    _require(not non_customer_evidence_reason(preflight), "handoff_preflight_not_customer_evidence")
    _require(valid and ready_for_independent_review(preflight), "handoff_preflight_not_prepared")
    _require(preflight.get("execution_id") == manifest.get("execution_id"), "handoff_preflight_execution_mismatch")
    _require(not preflight_intake_binding_failures(
        preflight, manifest_hash=manifest.get("manifest_hash"), execution_id=manifest.get("execution_id"),
    ), "handoff_preflight_intake_mismatch")
    _require(not preflight_readiness_binding_failures(preflight, readiness), "handoff_preflight_readiness_mismatch")
    checks = {item["key"]: item for item in preflight["checks"]}
    _require(checks["trust_directory"].get("observed", {}).get("directory_hash") == expected_trust_directory_hash, "handoff_preflight_trust_mismatch")
    readiness_identity, errors = report_deployment_identity(readiness, "readiness", required=target == "production")
    preflight_identity, other_errors = report_deployment_identity(preflight, "preflight", required=target == "production")
    deployment_identity, binding_errors = bind_deployment_identities(
        [("readiness", readiness_identity), ("preflight", preflight_identity)], required=target == "production",
    )
    _require(not errors and not other_errors and not binding_errors, "handoff_deployment_identity_mismatch")
    _require(deployment_identity is None or deployment_identity["commit_sha"] == commit_sha, "handoff_deployment_commit_mismatch")
    valid, _ = validate_intake_manifest(manifest, root / "evidence", target=target, now=now, expected_commit_sha=commit_sha,
                                       expected_tenant_id=tenant_id, expected_release_batch_id=release_batch_id,
                                       expected_backup_migration_head=(deployment_identity or {}).get("migration_head"),
                                       trusted_directory=directory, require_trusted_signature=True, max_age_hours=max_age_hours)
    _require(valid, "handoff_intake_invalid")
    _require(readiness_intake_binding_error(readiness, manifest) is None, "handoff_readiness_envelope_mismatch")
    restore_elapsed_ms = None
    if "backup" in manifest["accepted"]:
        _, envelope = _read(root / "evidence" / OUTPUT_FILES["backup"])
        backup_entry = next(entry for entry in manifest["entries"] if entry["kind"] == "backup")
        _require(hashlib.sha256(canonical_json(envelope).encode("utf-8")).hexdigest() == backup_entry["envelope_hash"],
                 "handoff_intake_invalid")
        observation = backup_restore_observation(envelope.get("payload"))
        if observation is not None:
            restore_elapsed_ms = observation.get("restore_verification_elapsed_ms")
    runner_summary_path = root / ARTIFACT_FILES["customer_runner_summary"]
    reported_configs = {}
    if runner_summary_path.exists() or runner_summary_path.is_symlink():
        _, runner_summary = _read(runner_summary_path)
        expected_adapters = {
            entry["kind"] for entry in manifest.get("entries", [])
            if isinstance(entry, dict) and entry.get("status") == "accepted"
        }
        summary_valid, _ = verify_runner_summary(
            runner_summary,
            expected_target=target,
            expected_tenant_id=tenant_id,
            expected_release_batch_id=release_batch_id,
            expected_commit_sha=commit_sha,
            expected_manifest_hash=manifest.get("manifest_hash"),
            expected_manifest_generated_at=manifest.get("generated_at"),
            expected_execution_id=manifest.get("execution_id"),
            expected_adapter_kinds=expected_adapters,
        )
        _require(summary_valid, "handoff_runner_summary_invalid")
        reported_configs = runner_summary.get("adapter_config_hashes", {})
    return manifest.get("execution_id"), max_age_hours, _config_review(reported_configs, expected_configs), restore_elapsed_ms


def prepare_handoff(*, output_dir: Path, readiness_report: Path, preflight_report: Path, evidence_dir: Path,
                    artifacts: dict[str, Path] | None = None, now: datetime | None = None,
                    postgres_evidence_path: Path | None = None,
                    expected_adapter_config_hashes: dict[str, str] | None = None,
                    max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS, **scope) -> dict:
    _require(valid_delivery_max_age(max_age_hours), "handoff_max_age_invalid")
    expected_configs = {} if expected_adapter_config_hashes is None else expected_adapter_config_hashes
    _require(valid_adapter_config_expectations(expected_configs), "handoff_adapter_config_expectations_invalid")
    _validate_artifact_file_contract()
    _require(not output_dir.exists() and not output_dir.is_symlink(), "handoff_output_already_exists")
    artifacts = dict(artifacts or {})
    _require(not set(artifacts) - set(ARTIFACT_FILES), "handoff_artifact_kind_invalid")
    _, manifest = _read(evidence_dir / "intake-manifest.json")
    sources = {"pilot-readiness.json": readiness_report, "preflight-for-review.json": preflight_report,
               "trusted-signing-directory.json": scope["trust_directory"], "evidence/intake-manifest.json": evidence_dir / "intake-manifest.json",
               "evidence/" + POSTGRES_EVIDENCE_FILE: postgres_evidence_path if postgres_evidence_path is not None else evidence_dir / POSTGRES_EVIDENCE_FILE}
    entries = manifest.get("entries")
    _require(isinstance(entries, list), "handoff_intake_invalid")
    for entry in entries:
        _require(isinstance(entry, dict), "handoff_intake_invalid")
        if entry.get("status") == "accepted":
            name = OUTPUT_FILES.get(entry.get("kind"))
            _require(name is not None and name == entry.get("output_file"), "handoff_intake_invalid")
            sources["evidence/" + name] = evidence_dir / name
    sources.update({ARTIFACT_FILES[kind]: path for kind, path in artifacts.items()})
    current = now or datetime.now(timezone.utc)
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".customer-review-", dir=output_dir.parent) as temp:
        stage = Path(temp) / "snapshot"
        (stage / "evidence").mkdir(parents=True)
        for name, path in sources.items():
            raw, _ = _read(path)
            (stage / name).write_bytes(raw)
        _require(verify_artifacts({name: stage / name for name in sources})["status"] == "passed", "handoff_safety_failed")
        execution_id, applied_hours, config_review, restore_elapsed_ms = _validate_inputs(
            stage, now=current, max_age_hours=max_age_hours, expected_configs=expected_configs, **scope
        )
        index = {"handoff_version": VERSION, "status": "awaiting_review", "release_authorized": False,
                 "delivery_contracts_verified": False, "max_age_hours": applied_hours, "target": scope["target"], "tenant_id": scope["tenant_id"],
                 "release_batch_id": scope["release_batch_id"], "commit_sha": scope["commit_sha"],
                 "trust_directory_hash": scope["expected_trust_directory_hash"],
                 "adapter_config_expectations": expected_configs,
                 "adapter_config_review": config_review,
                 "files": {name: hashlib.sha256((stage / name).read_bytes()).hexdigest() for name in sorted(sources)}}
        if execution_id is not None:
            index["execution_id"] = execution_id
        if restore_elapsed_ms is not None:
            index["restore_verification_elapsed_ms"] = restore_elapsed_ms
        index["handoff_hash"] = _index_hash(index)
        (stage / INDEX).write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _publish_directory_exclusive(stage, output_dir)
    return index


def verify_handoff(root: Path, *, expected_handoff_hash: str, now: datetime | None = None,
                   max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS, **scope) -> dict:
    _require(valid_delivery_max_age(max_age_hours), "handoff_max_age_invalid")
    _validate_artifact_file_contract()
    _require(not root.is_symlink() and not (root / "evidence").is_symlink(), "handoff_file_unsafe")
    _, index = _read(root / INDEX)
    _require(isinstance(expected_handoff_hash, str) and re.fullmatch(r"[a-f0-9]{64}", expected_handoff_hash), "handoff_independent_hash_missing")
    _require(index.get("handoff_version") == VERSION and index.get("handoff_hash") == _index_hash(index) == expected_handoff_hash, "handoff_hash_mismatch")
    for key in ("target", "tenant_id", "release_batch_id", "commit_sha"):
        _require(index.get(key) == scope[key], "handoff_scope_mismatch")
    _require(index.get("release_authorized") is False and index.get("delivery_contracts_verified") is False and index.get("status") == "awaiting_review", "handoff_status_invalid")
    files = index.get("files")
    _require(isinstance(files, dict) and _FIXED <= set(files) <= _ALLOWED, "handoff_files_invalid")
    actual = set()
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        _require(not path.is_symlink(), "handoff_file_unsafe")
        if path.is_dir():
            _require(name == "evidence", "handoff_files_changed")
        else:
            actual.add(name)
    _require(actual == set(files) | {INDEX}, "handoff_files_changed")
    for name, digest in files.items():
        raw, _ = _read(root / name)
        _require(hashlib.sha256(raw).hexdigest() == digest, "handoff_file_hash_mismatch")
    _require(verify_artifacts({name: root / name for name in files})["status"] == "passed", "handoff_safety_failed")
    _require(index.get("trust_directory_hash") == scope["expected_trust_directory_hash"], "handoff_scope_mismatch")
    frozen_hours = index.get("max_age_hours")
    if "max_age_hours" in index:
        _require(valid_delivery_max_age(frozen_hours), "handoff_index_max_age_invalid")
    has_config_review = "adapter_config_review" in index
    _require(has_config_review == ("adapter_config_expectations" in index), "handoff_adapter_config_review_invalid")
    expected_configs = index.get("adapter_config_expectations", {})
    _require(valid_adapter_config_expectations(expected_configs), "handoff_adapter_config_expectations_invalid")
    execution_id, _, config_review, restore_elapsed_ms = _validate_inputs(
        root, now=now or datetime.now(timezone.utc), max_age_hours=max_age_hours,
        frozen_max_age_hours=frozen_hours, expected_configs=expected_configs, **scope,
    )
    if has_config_review:
        _require(index["adapter_config_review"] == config_review, "handoff_adapter_config_review_invalid")
    if "restore_verification_elapsed_ms" in index:
        recorded = index["restore_verification_elapsed_ms"]
        _require(type(recorded) is int and recorded == restore_elapsed_ms, "handoff_restore_observation_mismatch")
    _require(index.get("execution_id") == execution_id, "handoff_index_execution_mismatch")
    return index


_HANDOFF_ACTIONS = {
    "handoff_hash_mismatch": "向交付负责人核对独立取得的交接摘要，并重新下载对应交接包。",
    "handoff_file_hash_mismatch": "重新下载该摘要对应的完整交接包，核对文件完整性。",
    "handoff_files_changed": "重新下载完整交接包，按原目录结构解包后复验。",
    "handoff_scope_mismatch": "核对交接包的目标、租户、批次、提交和独立确认的受信目录摘要。",
    "handoff_readiness_invalid": "在受控环境复核就绪报告和原证据时效，生成有效报告后重新冻结交接材料。",
    "handoff_readiness_envelope_mismatch": "用同一份摄取清单及其封套重新生成就绪报告和预检。",
    "handoff_readiness_intake_mismatch": "使用与就绪报告绑定的固定来源摄取清单和对应封套。",
    "handoff_preflight_not_prepared": "核对签名预检、时效和必需检查，再重新执行准备独立复核的预检。",
    "handoff_preflight_readiness_mismatch": "用当前就绪报告重新执行准备独立复核的预检。",
    "handoff_preflight_intake_mismatch": "用本批次摄取清单及其执行编号重新执行预检。",
    "handoff_preflight_execution_mismatch": "核对预检与摄取清单的实际执行编号，重新生成同一执行的交接材料。",
    "handoff_intake_selection_invalid": "核对所选摄取清单摘要的格式。摘要应为 64 位小写十六进制。",
    "handoff_intake_selection_mismatch": "请使用本次摄取输出的清单和摘要，重新核对就绪报告、预检和交接包。",
    "handoff_intake_invalid": "在受控环境复核摄取清单、封套时效和签名，再从固定来源取得有效材料。",
    "handoff_runner_summary_invalid": "核对执行摘要与已接收清单的适配器范围和执行编号，从原运行取得对应材料。",
    "handoff_adapter_config_expectations_invalid": "从受控接收记录取得本次固定的配置期望摘要。",
    "handoff_adapter_config_digest_missing": "从本次来源运行取得包含所需配置摘要的执行记录。",
    "handoff_adapter_config_digest_mismatch": "核对本次执行记录与独立批准的配置版本。",
    "handoff_adapter_config_review_invalid": "重新下载交接包，核对执行摘要与清单中的配置复核状态。",
    "handoff_restore_observation_mismatch": "核对交接清单中的恢复核验耗时与本批签名备份封套是否一致。",
}


def _append_step_summary(message: str) -> None:
    summary_path = os.getenv("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    try:
        with Path(summary_path).open("a", encoding="utf-8") as summary:
            summary.write(f"## 客户发布复核交接\n\n{message}\n")
    except OSError:
        pass


def adapter_config_review_markdown(review: dict | None) -> str:
    if review is None:
        return "此历史交接包未记录配置核对状态。"
    labels = {"oidc": "OIDC", "backup": "备份恢复"}
    states = {"matched_independent_expectation": "与独立批准值一致",
              "source_reported_only": "仅来源报告", "not_provided": "未提供摘要"}
    return "\n".join(f"- {labels[kind]}配置：{states[review[kind]['status']]}。" for kind in ADAPTER_CONFIG_KINDS)


def restore_observation_markdown(elapsed_ms: int | None) -> str:
    if elapsed_ms is None:
        return "本交接清单未记录恢复核验耗时。"
    return (
        f"备份恢复核验耗时：**{elapsed_ms} 毫秒**。"
        "范围为恢复前最后一次空库及归档校验，至数据库和附件恢复、迁移核对与冻结决策回放完成。"
        "此值不衡量服务恢复时间或数据损失，不用于判定 RTO、RPO 或发布资格。"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="冻结或下载后复核客户人工复核材料；不批准发布")
    parser.add_argument("--handoff-dir", type=Path, required=True)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--expected-handoff-hash")
    parser.add_argument("--expected-intake-manifest-hash", help="本次摄取输出的 manifest_hash")
    parser.add_argument("--readiness-report", type=Path)
    parser.add_argument("--preflight-report", type=Path)
    parser.add_argument("--evidence-dir", type=Path)
    parser.add_argument("--postgres-evidence", type=Path, help="原始CI封套；默认使用evidence-dir内的固定文件")
    parser.add_argument("--artifact", action="append", default=[], metavar="KIND=PATH")
    parser.add_argument("--frozen-adapter-config-expectations", metavar="JSON")
    parser.add_argument("--trust-directory", type=Path, required=True)
    parser.add_argument("--expected-trust-directory-hash", required=True)
    parser.add_argument("--target", choices=("pilot", "production"), required=True)
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--release-batch-id", required=True)
    parser.add_argument("--expected-commit-sha", required=True)
    parser.add_argument("--max-age-hours", default=os.getenv("PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS") or str(DEFAULT_DELIVERY_MAX_AGE_HOURS))
    args = parser.parse_args()
    try:
        _require(re.fullmatch(r"[0-9]{1,3}", args.max_age_hours), "handoff_max_age_invalid")
        scope = dict(max_age_hours=int(args.max_age_hours), target=args.target, tenant_id=args.tenant_id, release_batch_id=args.release_batch_id, commit_sha=args.expected_commit_sha,
                     trust_directory=args.trust_directory, expected_trust_directory_hash=args.expected_trust_directory_hash,
                     expected_intake_manifest_hash=args.expected_intake_manifest_hash)
        if args.verify:
            _require(args.frozen_adapter_config_expectations is None, "handoff_adapter_config_expectations_invalid")
            index = verify_handoff(args.handoff_dir, expected_handoff_hash=args.expected_handoff_hash, **scope)
        else:
            _require(all(path is not None for path in (args.readiness_report, args.preflight_report, args.evidence_dir)), "handoff_source_arguments_missing")
            artifacts = {}
            for spec in args.artifact:
                kind, separator, path = spec.partition("=")
                _require(separator and path and kind not in artifacts and kind in ARTIFACT_FILES, "handoff_artifact_argument_invalid")
                artifacts[kind] = Path(path)
            expected_configs = {}
            if args.frozen_adapter_config_expectations is not None:
                try:
                    expected_configs = json.loads(args.frozen_adapter_config_expectations)
                except (ValueError, RecursionError):
                    raise ValueError("handoff_adapter_config_expectations_invalid") from None
                _require(valid_adapter_config_expectations(expected_configs), "handoff_adapter_config_expectations_invalid")
            index = prepare_handoff(output_dir=args.handoff_dir, readiness_report=args.readiness_report, preflight_report=args.preflight_report,
                                    evidence_dir=args.evidence_dir, postgres_evidence_path=args.postgres_evidence, artifacts=artifacts,
                                    expected_adapter_config_hashes=expected_configs, **scope)
        review = index.get("adapter_config_review")
        restore_elapsed_ms = index.get("restore_verification_elapsed_ms")
        print(json.dumps({"handoff_version": VERSION, "status": "verified_for_review" if args.verify else "awaiting_review",
                          "handoff_hash": index["handoff_hash"], "release_authorized": False,
                          **({"restore_verification_elapsed_ms": restore_elapsed_ms} if restore_elapsed_ms is not None else {}),
                          **({"adapter_config_review": review} if review is not None else {})}, ensure_ascii=False))
        message = "交接包已复验，等待独立复核决定。" if args.verify else "材料已冻结，等待独立复核。"
        _append_step_summary(message + "\n\n" + adapter_config_review_markdown(review) +
                             "\n\n" + restore_observation_markdown(restore_elapsed_ms))
        return 0
    except (ValueError, OSError, TypeError, KeyError, RecursionError) as error:
        # Do not echo a parser exception, evidence content or machine path.
        reason = str(error) if type(error) is ValueError and str(error).startswith("handoff_") else "handoff_input_invalid"
        action = _HANDOFF_ACTIONS.get(reason, "从受控日志核对失败步骤和交接材料。")
        print(json.dumps({"handoff_version": VERSION, "status": "blocked", "release_authorized": False,
                          "reason_code": reason, "action": action}, ensure_ascii=False))
        _append_step_summary(f"交接复核已阻断。{action}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
