"""Verify two pinned workflow artifacts without executing downloaded code."""
from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager, redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any

from backend.evidence_signing_trust import load_trust_directory
from scripts import pilot_release_gate
from scripts.evidence_envelope import read_evidence_json
from scripts.customer_artifact_request import REQUEST_INPUT_ACTIONS, load_request
from scripts.customer_evidence_ci import CIError, _committed_input, _file, _verify_checkout
from scripts.customer_review_handoff import (
    ARTIFACT_FILES, INDEX, _ALLOWED, adapter_config_review_markdown, restore_observation_markdown, verify_handoff,
)
from scripts.final_release_acceptance import DEFAULT_DELIVERY_MAX_AGE_HOURS, _time, valid_delivery_max_age
from scripts.receive_customer_artifact import (
    GitHubArtifactClient, ReceptionError, RunNotSuccessful, extract_fixed_files, fetch_pinned_archive_with_origin,
    source_run_state_action, validate_request,
)
from scripts.receive_final_signoff import ACCEPTANCE_FILE, SIGNATURE_FILE, receive_final_signoff
from scripts.reconcile_release_evidence import reconcile_release_evidence
from scripts.resume_customer_release import REVIEW_FILES, REVIEW_FILE, verify_review_timeline
from scripts.verify_release_artifact_safety import verify_artifacts


VERSION = "customer-final-delivery-verification-v1"
from scripts.release_review_receipt import json_artifact_hash

ROOT_FILES = {"reception.json", "customer-pilot-preflight.json", "assembly.json", "release-bundle-verification.json",
              "release-archive-manifest.json", "release-evidence-reconciliation.json", "release-gate.json", "resume-summary.json"}
RESUME_ALLOWED = ROOT_FILES | {"handoff/" + name for name in _ALLOWED | {INDEX}} | {"review/" + name for name in REVIEW_FILES}
RESUME_REQUIRED = ROOT_FILES | {"handoff/pilot-readiness.json", "handoff/preflight-for-review.json", "handoff/trusted-signing-directory.json",
                                "handoff/evidence/intake-manifest.json", "handoff/" + INDEX, "review/" + REVIEW_FILE}

DIAGNOSTICS = {
    "final_delivery_resume_intake_mismatch": "核对续办接收记录及汇总中的摘要是否对应原冻结摄取清单。",
    "final_delivery_handoff_max_age_mismatch": "最终复验不得放宽交接包固定的证据时限。",
    "final_delivery_resume_max_age_mismatch": "核对续办所用证据时限；最终复验不得放宽该时限。",
    "final_delivery_max_age_invalid": "证据有效期须为 1 至 168 小时的整数。",
    "final_delivery_resume_name_invalid": "检查续办工件请求及固定工件名称。",
    "final_delivery_evidence_trust_invalid": "核对发布证据受信目录与独立批准的 SHA-256。",
    "final_delivery_scope_invalid": "核对发布目标、租户、批次、提交及交接摘要格式。",
    "final_delivery_independent_sources_required": "检查续办与签收是否来自不同工作流及运行。",
    "final_delivery_artifact_safety_failed": "检查续办工件是否符合安全上传要求。",
    "final_delivery_resume_not_ready": "检查续办工件的发布门禁与安全状态。",
    "final_delivery_review_reception_mismatch": "核对续办接收记录、冻结交接和独立复核回执。",
    "final_delivery_resume_scope_mismatch": "核对租户、批次、提交和交接包绑定。",
    "final_delivery_signoff_before_resume_artifact": "检查签名封套时间与续办工件创建时间。",
    "final_delivery_acceptance_before_resume_artifact": "确认续办工件已创建后，再填写并签署验收记录。",
    "final_delivery_reconciliation_failed": "检查证据对账及各工件绑定。",
    "final_delivery_reconciliation_mismatch": "核对签收绑定的原始对账报告与本次复验结果。",
    "final_delivery_gate_failed": "检查最终门禁、签收及证据配置。",
    "final_delivery_trust_path_invalid": "检查受信目录是否位于指定仓库内。",
    "final_delivery_trust_commit_invalid": "检查检出提交和受信目录是否与已提交文件一致。",
    "final_delivery_output_exists": "选择不存在的摘要输出文件。",
    "final_delivery_json_invalid": "检查输入工件的 JSON 格式。",
}
VERIFICATION_DIAGNOSTICS = {
    "handoff": {
        "handoff_hash_mismatch": "核对独立批准的交接摘要及实际续办工件。",
        "handoff_file_hash_mismatch": "按交接清单核对冻结文件的原始字节。",
        "handoff_files_changed": "核对续办工件是否完整保留原交接目录。",
        "handoff_scope_mismatch": "核对冻结交接的目标、租户、批次、提交与信任锚。",
        "handoff_readiness_invalid": "按当前验收范围复核冻结的发布就绪报告及其证据有效期。",
        "handoff_preflight_not_prepared": "复核冻结的预检报告、独立复核准备状态及证据有效期。",
        "handoff_intake_invalid": "复核冻结摄取清单、原件及受信签名。",
        "handoff_index_execution_mismatch": "核对交接索引与原始摄取清单的执行编号。",
        "handoff_adapter_config_expectations_invalid": "核对冻结交接的配置期望摘要。",
        "handoff_adapter_config_digest_missing": "核对冻结执行摘要是否包含要求的配置摘要。",
        "handoff_adapter_config_digest_mismatch": "核对冻结执行摘要与独立批准的配置版本。",
        "handoff_adapter_config_review_invalid": "核对冻结交接中的执行摘要和配置核对状态。",
        "handoff_restore_observation_mismatch": "核对冻结交接清单中的恢复核验耗时与本批签名备份封套。",
        "final_delivery_resume_adapter_config_review_mismatch": "续办摘要或接收记录的配置核对状态与冻结交接不一致，请使用同一交接包重新续办。",
        "final_delivery_resume_execution_mismatch": "核对续办摘要、接收记录与冻结交接的执行编号。",
        "final_delivery_review_reception_mismatch": DIAGNOSTICS["final_delivery_review_reception_mismatch"],
        "final_delivery_review_timeline_invalid": "核对续办记录的工件创建时间、冻结预检、复核回执与验收记录。",
    },
    "reconciliation": {
        "final_delivery_reconciliation_failed": DIAGNOSTICS["final_delivery_reconciliation_failed"],
        "final_delivery_reconciliation_mismatch": DIAGNOSTICS["final_delivery_reconciliation_mismatch"],
        "final_delivery_reconciliation_time_invalid": "核对原对账报告时间是否介于发布归档生成与续办工件创建之间。",
    },
    "release_gate": {"final_delivery_gate_failed": DIAGNOSTICS["final_delivery_gate_failed"]},
}
VERIFICATION_STAGES = {code: (stage, action) for stage, codes in VERIFICATION_DIAGNOSTICS.items()
                       for code, action in codes.items()}
FALLBACK_REASON = "final_delivery_input_or_runtime_invalid"
SOURCE_DIAGNOSTICS = {
    **REQUEST_INPUT_ACTIONS,
    "release_batch_mismatch": "核对两个工件请求与本次发布批次。",
    "final_signoff_artifact_name_invalid": "检查签收工件请求及固定工件名称。",
    "request_fields_invalid": "检查固定工件请求字段。",
    "request_version_invalid": "检查固定工件请求版本。",
    "request_id_invalid": "检查工件运行、尝试次数和工件 ID。",
    "request_reference_invalid": "检查工件名称及批次标识。",
    "request_digest_invalid": "检查 ZIP SHA-256 摘要格式。",
    "repository_invalid": "检查批准的来源仓库标识。",
    "github_metadata_invalid": "检查 GitHub API 是否返回有效的运行及工件元数据。",
    "github_metadata_redirect_invalid": "检查 GitHub API 端点及代理配置；元数据请求不跟随重定向。",
    "github_archive_missing": "确认工件仍在保留期且可以下载。",
    "download_host_invalid": "检查工件下载是否来自允许的 GitHub 工件存储。",
    "download_redirect_invalid": "检查 GitHub 工件下载重定向及代理配置。",
    "download_url_invalid": "检查 GitHub 工件下载地址是否满足 HTTPS 与来源要求。",
    "github_credential_missing": "检查工作流的 GitHub 读取凭据配置。",
    "github_http_error": "检查工件是否可访问以及工作流读取权限。",
    "github_transport_error": "检查 GitHub 和工件存储的网络连接。",
    "github_response_length_invalid": "检查来源服务返回的响应长度格式。",
    "github_response_incomplete": "响应内容不完整，请检查来源服务和网络后重新验证。",
    "workflow_not_trusted": "核对独立批准的工作流 ID。",
    "run_identity_mismatch": "核对运行 ID 和尝试次数。",
    "run_not_successful": "确认固定来源工作流已成功完成。",
    "run_event_not_trusted": "确认工件来自手工触发的受控工作流运行。",
    "run_repository_mismatch": "核对来源仓库。",
    "run_commit_mismatch": "核对来源运行与当前提交。",
    "artifact_identity_mismatch": "核对固定工件 ID 和名称。",
    "artifact_run_mismatch": "核对工件元数据中的所属运行及提交。",
    "artifact_size_invalid": "核对工件大小；只上传本流程要求的文件。",
    "artifact_time_invalid": "检查 GitHub 元数据中的时间格式及时区。",
    "artifact_expired": "工件已过期，请按受控流程重新生成并固定来源。",
    "artifact_digest_mismatch": "核对工件元数据与独立固定的 ZIP 摘要。",
    "archive_digest_mismatch": "下载内容与固定 ZIP 摘要不一致，停止使用并核查来源。",
    "artifact_attempt_or_time_mismatch": "核对工件创建时间、运行时间和允许时效。",
    "archive_size_invalid": "检查 ZIP 总大小是否在允许范围内。",
    "archive_entries_invalid": "检查 ZIP 文件数量和重复条目。",
    "archive_entry_size_invalid": "核对单个文件和解压数据是否超过大小限制。",
    "archive_entry_unsafe": "检查上传工件的固定路径和文件类型。",
    "archive_required_files_missing": "检查上传工件是否包含全部必需文件。",
    "archive_invalid": "检查上传工件 ZIP 是否完整且可读取。",
    "final_signoff_trust_directory_invalid": "核对签收受信目录及独立批准的锚点。",
    "final_signoff_safety_failed": "检查签收文件是否适合交付且不含敏感内容。",
    "final_signoff_json_invalid": "检查两份固定签收文件是否为可读取的 JSON 对象。",
    "final_signoff_acceptance_invalid": "核对签收记录范围及内容。",
    "final_signoff_signature_invalid": "核对签收签名、范围和受信密钥。",
    "final_signoff_after_artifact_creation": "核对签收时间和工件创建时间。",
}
SOURCE_STAGES = {"resume_source", "signoff_source", "source_configuration"}
RUN_SOURCE_LABELS = {"resume_source": "续办工件", "signoff_source": "最终签收工件"}


class DeliverySourceError(ValueError):
    def __init__(self, stage: str, reason: str, *, run_state: str | None = None):
        super().__init__(reason)
        self.stage = stage
        self.run_state = run_state


@contextmanager
def _source_stage(stage: str):
    try:
        yield
    except ReceptionError as error:
        state = error.state if isinstance(error, RunNotSuccessful) else None
        raise DeliverySourceError(stage, str(error), run_state=state) from None


def _blocked(error: Exception) -> dict:
    source = type(error) is DeliverySourceError and error.stage in SOURCE_STAGES
    known_source = source and str(error) in SOURCE_DIAGNOSTICS
    verification = VERIFICATION_STAGES.get(str(error)) if type(error) is ValueError else None
    known_value = type(error) is ValueError and str(error) in DIAGNOSTICS
    reason = str(error) if known_value or known_source or verification else FALLBACK_REASON
    action = verification[1] if verification else SOURCE_DIAGNOSTICS.get(
        reason, DIAGNOSTICS.get(reason, "检查工件来源、输入配置及运行环境。"))
    result = {"verification_version": VERSION, "status": "blocked", "reason_code": reason, "action": action,
              "identity_verified": False, "release_authorized": False, "deployment_performed": False}
    if source:
        result["stage"] = error.stage
        if reason == "run_not_successful" and error.stage in RUN_SOURCE_LABELS:
            run_action = source_run_state_action(error.run_state)
            if run_action is not None:
                result.update(source_run_state=error.run_state, action=run_action)
    elif verification:
        result["stage"] = verification[0]
    return result


def _append_run_block_summary(result: dict) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    label = RUN_SOURCE_LABELS.get(result.get("stage"))
    if not path or label is None or "source_run_state" not in result:
        return
    try:
        with Path(path).open("a", encoding="utf-8") as dest:
            dest.write(f"## 最终交付复验已阻断\n\n来源：**{label}**。{result['action']}\n")
    except OSError:
        pass  # The JSON verification result remains authoritative.


def _snapshot_committed_trust(root: Path, paths: tuple[Path, Path], commit_sha: str, destination: Path) -> tuple[Path, Path]:
    """Bind trust inputs to the checked-out tree and use private byte snapshots."""
    _require(bool(re.fullmatch(r"[a-f0-9]{40}", commit_sha)), "final_delivery_trust_commit_invalid")
    try:
        root = root.resolve(strict=True)
        _verify_checkout(root, commit_sha)
        snapshots = []
        for index, path in enumerate(paths):
            absolute = Path(os.path.abspath(path))
            relative = absolute.relative_to(root).as_posix()
            controlled = _file(root, relative)
            content = _committed_input(root, controlled, commit_sha)
            snapshot = destination / f"trust-{index}.json"
            snapshot.write_bytes(content)
            snapshots.append(snapshot)
        return snapshots[0], snapshots[1]
    except (CIError, ValueError, OSError):
        raise ValueError("final_delivery_trust_commit_invalid") from None


def _require(condition: Any, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def _read(path: Path) -> dict:
    value = read_evidence_json(path.read_text(encoding="utf-8"))
    _require(isinstance(value, dict), "final_delivery_json_invalid")
    return value


def _check_trust(path: Path, digest: str, reason: str) -> None:
    try:
        _require(isinstance(digest, str) and re.fullmatch(r"[a-f0-9]{64}", digest), reason)
        load_trust_directory(path, digest)
    except (OSError, ValueError, TypeError):
        raise ValueError(reason) from None


def verify_final_delivery(*, resume_request: dict, signoff_request: dict, repository: str, commit_sha: str,
                          resume_workflow_id: int, signoff_workflow_id: int, target: str, tenant_id: str,
                          release_batch_id: str, expected_handoff_hash: str, evidence_trust: Path,
                          evidence_trust_hash: str, signoff_trust: Path, signoff_trust_hash: str,
                          client: Any, now: datetime | None = None,
                          max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS) -> dict:
    _require(valid_delivery_max_age(max_age_hours), "final_delivery_max_age_invalid")
    current = now or datetime.now(timezone.utc)
    _require(target in {"pilot", "production"}
             and bool(re.fullmatch(r"[a-f0-9]{40}", commit_sha))
             and bool(re.fullmatch(r"[a-f0-9]{64}", expected_handoff_hash))
             and all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", value)
                     for value in (tenant_id, release_batch_id)), "final_delivery_scope_invalid")
    with _source_stage("resume_source"):
        resume_request = validate_request(resume_request)
        if resume_request["release_batch_id"] != release_batch_id:
            raise ReceptionError("release_batch_mismatch")
    with _source_stage("signoff_source"):
        signoff_request = validate_request(signoff_request)
        if signoff_request["release_batch_id"] != release_batch_id:
            raise ReceptionError("release_batch_mismatch")
        if signoff_request["artifact_name"] != "customer-final-signoff":
            raise ReceptionError("final_signoff_artifact_name_invalid")
    _require(resume_request["artifact_name"] == "customer-release-resume", "final_delivery_resume_name_invalid")
    _require(type(resume_workflow_id) is int and type(signoff_workflow_id) is int and resume_workflow_id > 0
             and signoff_workflow_id > 0 and resume_workflow_id != signoff_workflow_id
             and resume_request["run_id"] != signoff_request["run_id"], "final_delivery_independent_sources_required")
    _check_trust(evidence_trust, evidence_trust_hash, "final_delivery_evidence_trust_invalid")
    with _source_stage("signoff_source"):
        try:
            _check_trust(signoff_trust, signoff_trust_hash, "final_signoff_trust_directory_invalid")
        except ValueError as error:
            raise ReceptionError(str(error)) from None
    with _source_stage("resume_source"):
        archive, resume_created_at = fetch_pinned_archive_with_origin(resume_request, repository=repository, workflow_id=resume_workflow_id,
                                                                       commit_sha=commit_sha, release_batch_id=release_batch_id,
                                                                       client=client, now=current)
    with tempfile.TemporaryDirectory(prefix="final-delivery-") as temp:
        base = Path(temp)
        root = base / "resume"
        root.mkdir()
        with _source_stage("resume_source"):
            paths = extract_fixed_files(archive, root, allowed_files=RESUME_ALLOWED, required_files=RESUME_REQUIRED)
        _require(verify_artifacts(paths)["status"] == "passed", "final_delivery_artifact_safety_failed")
        summary = _read(root / "resume-summary.json")
        _require(summary.get("status") == "passed" and summary.get("stage") == "release_gate"
                 and summary.get("release_ready") is True and summary.get("safe_for_upload") is True
                 and summary.get("release_authorized") is False and summary.get("deployment_performed") is False,
                 "final_delivery_resume_not_ready")
        resumed_preflight = _read(root / "customer-pilot-preflight.json")
        if "max_age_hours" in summary or "evidence_max_age_hours" in resumed_preflight:
            resume_max_age_hours = summary.get("max_age_hours")
            _require(valid_delivery_max_age(resume_max_age_hours)
                     and resumed_preflight.get("evidence_max_age_hours") == resume_max_age_hours
                     and max_age_hours <= resume_max_age_hours, "final_delivery_resume_max_age_mismatch")
        for field, expected in (("target", target), ("tenant_id", tenant_id), ("release_batch_id", release_batch_id),
                                ("commit_sha", commit_sha), ("handoff_hash", expected_handoff_hash)):
            _require(summary.get(field) == expected, "final_delivery_resume_scope_mismatch")
        handoff = root / "handoff"
        handoff_index = verify_handoff(handoff, expected_handoff_hash=expected_handoff_hash, target=target, tenant_id=tenant_id,
                       release_batch_id=release_batch_id, commit_sha=commit_sha, trust_directory=evidence_trust,
                       expected_trust_directory_hash=evidence_trust_hash, now=current, max_age_hours=max_age_hours)
        if "max_age_hours" in handoff_index:
            _require(max_age_hours <= handoff_index["max_age_hours"]
                     and summary.get("max_age_hours", DEFAULT_DELIVERY_MAX_AGE_HOURS) <= handoff_index["max_age_hours"],
                     "final_delivery_handoff_max_age_mismatch")
        intake_manifest = handoff / "evidence/intake-manifest.json"
        execution_id = handoff_index.get("execution_id")
        reception = _read(root / "reception.json")
        intake_manifest_hash = _read(intake_manifest)["manifest_hash"]
        if any("intake_manifest_hash" in record for record in (summary, reception)):
            _require(all(record.get("intake_manifest_hash") == intake_manifest_hash for record in (summary, reception)),
                     "final_delivery_resume_intake_mismatch")
        _require(all(record.get("execution_id") == execution_id for record in (summary, reception)),
                 "final_delivery_resume_execution_mismatch")
        config_field = "adapter_config_review"
        config_review = handoff_index.get(config_field)
        _require(all((config_field in record) == (config_field in handoff_index)
                     and record.get(config_field) == config_review for record in (summary, reception)),
                 "final_delivery_resume_adapter_config_review_mismatch")
        review = root / "review" / REVIEW_FILE
        _require(reception.get("repository") == repository
                 and reception.get("handoff_hash") == expected_handoff_hash
                 and reception.get("release_authorized") is False
                 and _read(review).get("handoff_hash") == expected_handoff_hash,
                 "final_delivery_review_reception_mismatch")
        received_receipt = reception.get("review_receipt_hash")
        if execution_id is not None or received_receipt is not None:
            _require(received_receipt == json_artifact_hash(review),
                     "final_delivery_review_reception_mismatch")
        timeline = {"status": "not_recorded"}
        if "review_timeline_recorded" in summary or "review_source_creation" in reception:
            _require(summary.get("review_timeline_recorded") is True and "review_source_creation" in reception,
                     "final_delivery_review_timeline_invalid")
            recorded = reception["review_source_creation"]
            _require(isinstance(recorded, dict) and set(recorded) == {"handoff", "review"},
                     "final_delivery_review_timeline_invalid")
            handoff_at, review_at = (_time(recorded[key]) for key in ("handoff", "review"))
            resume_cutoff = resume_created_at.replace(microsecond=0) + timedelta(seconds=1)
            _require(handoff_at is not None and review_at is not None
                     and handoff_at.replace(microsecond=0) <= review_at < resume_cutoff,
                     "final_delivery_review_timeline_invalid")
            acceptance_path = root / "review/customer-pilot-acceptance.json"
            try:
                verify_review_timeline(
                    prepared=_read(handoff / "preflight-for-review.json"), receipt=_read(review),
                    acceptance=_read(acceptance_path) if acceptance_path.exists() else None,
                    handoff_created_at=handoff_at, review_created_at=review_at,
                )
            except ValueError:
                raise ValueError("final_delivery_review_timeline_invalid") from None
            timeline = {"status": "consistent_with_resume_record", "handoff_artifact_created_at": handoff_at.isoformat(),
                        "review_artifact_created_at": review_at.isoformat()}
        signoff = base / "signoff"
        with _source_stage("signoff_source"):
            signoff_reception = receive_final_signoff(
                signoff_request, signoff, repository=repository, workflow_id=signoff_workflow_id,
                commit_sha=commit_sha, tenant_id=tenant_id, target=target, release_batch_id=release_batch_id,
                trust_directory_path=signoff_trust, expected_trust_directory_hash=signoff_trust_hash,
                client=client, now=current,
            )
        resume_second = resume_created_at.replace(microsecond=0)
        resume_cutoff = resume_second + timedelta(seconds=1)
        signed_at = _time(signoff_reception["signed_at"])
        _require(signed_at is not None and signed_at >= resume_second, "final_delivery_signoff_before_resume_artifact")
        acceptance = _read(signoff / ACCEPTANCE_FILE)
        accepted_at = _time(signoff_reception["accepted_at"])
        _require(accepted_at is not None and accepted_at >= resume_second,
                 "final_delivery_acceptance_before_resume_artifact")
        readiness = handoff / "pilot-readiness.json"
        bundle, archive_path = root / "release-bundle-verification.json", root / "release-archive-manifest.json"
        preparation = root / "review" / "customer-pilot-acceptance.json"
        if not preparation.exists():
            preparation = handoff / ARTIFACT_FILES["customer_acceptance"]
        event_log = root / "review" / "release-event-log.json"
        optional = {key: handoff / name for key, name in ARTIFACT_FILES.items()}
        reconciliation = reconcile_release_evidence(
            target=target, bundle_path=bundle, readiness_path=readiness, preflight_path=root / "customer-pilot-preflight.json",
            intake_manifest_path=intake_manifest, evidence_dir=handoff / "evidence",
            trust_directory_path=evidence_trust, expected_trust_directory_hash=evidence_trust_hash,
            archive_path=archive_path, review_receipt_path=review,
            runtime_identity_observation_path=optional["runtime_identity"] if optional["runtime_identity"].is_file() else None,
            custody_path=optional["customer_custody_manifest"] if optional["customer_custody_manifest"].is_file() else None,
            customer_execution_receipt_path=optional["customer_execution_receipt"] if optional["customer_execution_receipt"].is_file() else None,
            customer_execution_chain_path=optional["customer_execution_chain"] if optional["customer_execution_chain"].is_file() else None,
            customer_runner_summary_path=optional["customer_runner_summary"] if optional["customer_runner_summary"].is_file() else None,
            customer_rehearsal_verification_path=optional["customer_rehearsal_verification"] if optional["customer_rehearsal_verification"].is_file() else None,
            customer_acceptance_sla_policy_path=optional["acceptance_sla_policy"] if optional["acceptance_sla_policy"].is_file() else None,
            release_event_log_path=event_log if event_log.is_file() else None, acceptance_path=preparation if preparation.is_file() else None,
            expected_tenant_id=tenant_id, expected_release_batch_id=release_batch_id,
            expected_execution_id=execution_id, require_signed_preflight=True, now=current, max_age_hours=max_age_hours)
        _require(reconciliation["status"] == "passed", "final_delivery_reconciliation_failed")
        reconciliation_path = root / "release-evidence-reconciliation.json"
        original_reconciliation = _read(reconciliation_path)
        archive_time = _time(_read(archive_path).get("generated_at"))
        reconciliation_time = _time(original_reconciliation.get("generated_at"))
        _require(archive_time is not None and reconciliation_time is not None
                 and archive_time <= reconciliation_time < resume_cutoff,
                 "final_delivery_reconciliation_time_invalid")
        binding_fields = ("target", "tenant_id", "release_id", "release_batch_id", "execution_id", "artifacts")
        _require(all(original_reconciliation.get(field) == reconciliation[field] for field in binding_fields),
                 "final_delivery_reconciliation_mismatch")
        args = ["--report", str(readiness), "--target", target, "--tenant-id", tenant_id,
                "--max-age-hours", str(max_age_hours),
                "--trusted-key-directory", str(evidence_trust), "--expected-trust-directory-hash", evidence_trust_hash,
                "--review-receipt", str(review), "--bundle-verification", str(bundle), "--archive-manifest", str(archive_path),
                "--require-signatures", "--require-intake-manifest", "--require-independent-review", "--require-bundle-verification",
                "--require-archive-manifest", "--final-acceptance", str(signoff / ACCEPTANCE_FILE), "--require-final-acceptance",
                "--reconciliation-report", str(reconciliation_path),
                "--final-acceptance-signature", str(signoff / SIGNATURE_FILE), "--final-acceptance-trust-directory", str(signoff_trust),
                "--final-acceptance-trust-hash", signoff_trust_hash, "--require-final-acceptance-signature"]
        if execution_id is not None:
            args += ["--execution-id", execution_id]
        if preparation.is_file():
            args += ["--customer-acceptance", str(preparation), "--require-customer-acceptance"]
        elif target == "production":
            args += ["--require-customer-acceptance"]
        if optional["acceptance_sla_policy"].is_file():
            args += ["--customer-acceptance-sla-policy", str(optional["acceptance_sla_policy"])]
        output = io.StringIO()
        with redirect_stdout(output):
            code = pilot_release_gate.main(args, now=current)
        _require(code == 0, "final_delivery_gate_failed")
        gate = json.loads(output.getvalue())
        _require(gate.get("release_gate") == "passed" and gate.get("final_acceptance_check") == "signed_verified"
                 and gate.get("release_authorized") is False, "final_delivery_gate_failed")
        final_hours = gate.get("final_acceptance_evidence_max_age_hours")
        _require(valid_delivery_max_age(final_hours) and final_hours <= max_age_hours, "final_delivery_gate_failed")
        sources = {
            label: {"workflow_id": workflow_id, "run_id": request["run_id"], "run_attempt": request["run_attempt"],
                    "artifact_id": request["artifact_id"], "artifact_name": request["artifact_name"],
                    "archive_sha256": request["archive_sha256"], "artifact_created_at": created_at}
            for label, workflow_id, request, created_at in (
                ("resume", resume_workflow_id, resume_request, resume_created_at.isoformat()),
                ("signoff", signoff_workflow_id, signoff_request, signoff_reception["artifact_created_at"]),
            )
        }
        timing_field = "restore_verification_elapsed_ms"
        return {"verification_version": VERSION, "status": "passed", "target": target, "tenant_id": tenant_id,
                "release_batch_id": release_batch_id, "release_id": reconciliation["release_id"],
                "execution_id": reconciliation["execution_id"], "verified_at": current.isoformat(),
                "max_age_hours": max_age_hours, "final_acceptance_evidence_max_age_hours": final_hours,
                "final_acceptance_check": gate["final_acceptance_check"],
                "repository": repository, "commit_sha": commit_sha, "handoff_hash": expected_handoff_hash,
                "evidence_trust_hash": evidence_trust_hash, "signoff_trust_hash": signoff_trust_hash,
                "intake_manifest_hash": intake_manifest_hash,
                "sources": sources, "review_timeline": timeline, "accepted_at": accepted_at.isoformat(), "signed_at": signed_at.isoformat(),
                **({config_field: config_review} if config_field in handoff_index else {}),
                **({timing_field: handoff_index[timing_field]} if timing_field in handoff_index else {}),
                "verified_artifact_hashes": acceptance["artifact_hashes"],
                "verified_signoff_hashes": {"record": json_artifact_hash(signoff / ACCEPTANCE_FILE),
                                            "signature": json_artifact_hash(signoff / SIGNATURE_FILE)},
                "archive_generated_at": archive_time.isoformat(),
                "original_reconciliation_generated_at": reconciliation_time.isoformat(),
                "resume_artifact_id": resume_request["artifact_id"], "signoff_artifact_id": signoff_request["artifact_id"],
                "identity_verified": False, "release_authorized": False, "deployment_performed": False}


def main() -> int:
    parser = argparse.ArgumentParser(description="验证两个固定客户工件，不执行部署或批准发布")
    parser.add_argument("--repository", required=True)
    parser.add_argument("--commit-sha", required=True)
    parser.add_argument("--resume-workflow-id", type=int, required=True)
    parser.add_argument("--signoff-workflow-id", type=int, required=True)
    parser.add_argument("--target", choices=("pilot", "production"), required=True)
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--release-batch-id", required=True)
    parser.add_argument("--handoff-hash", required=True)
    parser.add_argument("--evidence-trust", type=Path, required=True)
    parser.add_argument("--evidence-trust-hash", required=True)
    parser.add_argument("--signoff-trust", type=Path, required=True)
    parser.add_argument("--signoff-trust-hash", required=True)
    parser.add_argument("--repository-trust-root", type=Path, help="将受信目录绑定到指定仓库根目录和检出提交")
    parser.add_argument("--max-age-hours", default=str(DEFAULT_DELIVERY_MAX_AGE_HOURS), help="证据有效期（1–168 小时）")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        _require(re.fullmatch(r"[0-9]{1,3}", args.max_age_hours), "final_delivery_max_age_invalid")
        max_age_hours = int(args.max_age_hours)
        _require(valid_delivery_max_age(max_age_hours), "final_delivery_max_age_invalid")
        _require(args.output is None or (not args.output.exists() and not args.output.is_symlink()), "final_delivery_output_exists")
        with _source_stage("resume_source"):
            resume_request = load_request(None, os.environ.get("FINAL_DELIVERY_RESUME_REQUEST", ""))
        with _source_stage("signoff_source"):
            signoff_request = load_request(None, os.environ.get("FINAL_DELIVERY_SIGNOFF_REQUEST", ""))
        with _source_stage("source_configuration"):
            client = GitHubArtifactClient(args.repository, os.environ.get("GH_TOKEN", ""))
        with ExitStack() as stack:
            evidence_trust, signoff_trust = args.evidence_trust, args.signoff_trust
            if args.repository_trust_root is not None:
                temp = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="delivery-trust-")))
                evidence_trust, signoff_trust = _snapshot_committed_trust(
                    args.repository_trust_root, (evidence_trust, signoff_trust), args.commit_sha, temp)
            result = verify_final_delivery(
                resume_request=resume_request, signoff_request=signoff_request, repository=args.repository, commit_sha=args.commit_sha,
                resume_workflow_id=args.resume_workflow_id, signoff_workflow_id=args.signoff_workflow_id, target=args.target,
                tenant_id=args.tenant_id, release_batch_id=args.release_batch_id, expected_handoff_hash=args.handoff_hash,
                evidence_trust=evidence_trust, evidence_trust_hash=args.evidence_trust_hash,
                signoff_trust=signoff_trust, signoff_trust_hash=args.signoff_trust_hash, client=client,
                max_age_hours=max_age_hours)
        rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8") as dest:
                dest.write(rendered)
        print(rendered, end="")
        step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if step_summary:
            try:
                with Path(step_summary).open("a", encoding="utf-8") as dest:
                    dest.write("## 最终交付配置核对\n\n" + adapter_config_review_markdown(result.get("adapter_config_review"))
                               + "\n\n## 备份恢复观测\n\n"
                               + restore_observation_markdown(result.get("restore_verification_elapsed_ms")) + "\n")
            except OSError:
                pass  # The JSON verification result remains authoritative.
        return 0
    except (ValueError, OSError, UnicodeDecodeError, TypeError, KeyError, RecursionError) as error:
        result = _blocked(error)
        rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            try:
                with args.output.open("x", encoding="utf-8") as dest:
                    dest.write(rendered)
            except OSError:
                pass
        print(rendered, end="")
        _append_run_block_summary(result)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
