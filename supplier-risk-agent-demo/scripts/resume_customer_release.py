"""Resume a frozen release from two independently approved GitHub workflows.

No downloaded code is executed, no review is manufactured, and no deployment
is performed. The final decision still comes from the existing release gate.
"""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from scripts import pilot_release_gate
from scripts.evidence_envelope import read_evidence_json
from scripts.customer_artifact_request import REQUEST_INPUT_ACTIONS, load_request
from backend.evidence_signing_trust import load_trust_directory
from scripts.customer_pilot_acceptance import verify_acceptance
from scripts.customer_pilot_preflight import build_preflight_report, non_customer_evidence_reason
from scripts.customer_pilot_release import assemble_release
from scripts.customer_execution_chain import execution_scope_hash
from scripts.customer_review_handoff import ARTIFACT_ARCHIVE_KINDS, ARTIFACT_FILES, INDEX, _ALLOWED, verify_handoff
from scripts.deployment_identity import report_deployment_identity
from scripts.final_release_acceptance import DEFAULT_DELIVERY_MAX_AGE_HOURS, valid_delivery_max_age
from scripts.receive_customer_artifact import (
    GitHubArtifactClient, ReceptionError, RunNotSuccessful, _time, extract_fixed_files, fetch_pinned_archive_with_origin,
    source_run_state_action, validate_request,
)
from scripts.reconcile_release_evidence import reconcile_release_evidence
from scripts.release_review_receipt import intake_evidence_hashes, json_artifact_hash, verify_receipt
from scripts.runtime_identity_evidence import verify_runtime_observation
from scripts.verify_release_artifact_safety import verify_artifacts


VERSION = "customer-release-resume-v1"
REVIEW_FILE = "release-review.json"
# Acceptance may arrive after the frozen preparation. No original file can be
# replaced. Custody bound to the preparation preflight must fail normal assembly.
REVIEW_FILES = {REVIEW_FILE, "customer-pilot-acceptance.json", "release-event-log.json"}

_RESUME_ACTIONS = {
    **REQUEST_INPUT_ACTIONS,
    "resume_review_artifact_binding_invalid": "请独立复核人核对冻结包与回执中的工件哈希，包括 runner 摘要。",
    "resume_review_handoff_mismatch": "核对回执绑定的交接包哈希及固定来源。",
    "resume_handoff_after_artifact_creation": "冻结预检的生成时间晚于交接工件创建。请核对 Runner 时钟并重新冻结、上传。",
    "resume_review_before_handoff_artifact": "独立复核时间早于交接工件创建。请独立复核人取得实际冻结工件后重新复核。",
    "resume_review_after_artifact_creation": "独立复核时间晚于复核工件创建。请核对时钟并重新上传有效回执。",
    "resume_acceptance_after_review": "客户验收时间晚于绑定它的复核回执。请先取得有效验收记录，再由独立复核人复核。",
    "resume_review_invalid": "核对独立复核决定、有效期及回执绑定的证据。",
    "resume_input_safety_failed": "检查源工件的安全校验结果，使用通过校验的交接材料。",
    "resume_trust_path_invalid": "核对工作流配置的受信目录路径。",
    "resume_output_already_exists": "保留上次结果，并使用新的续办输出目录。",
    "handoff_preflight_execution_mismatch": "核对冻结预检和摄取清单的执行编号。",
    "handoff_runner_summary_invalid": "核对冻结包中的 runner 摘要与摄取清单。",
    "workflow_not_trusted": "核对交接和复核工件来源的工作流 ID。",
    "run_identity_mismatch": "核对运行编号及尝试次数，使用对应尝试生成的固定请求。",
    "run_not_successful": "在 GitHub Actions 核对固定尝试是否成功完成。",
    "artifact_expired": "重新生成所需工件并固定新的来源。",
    "resume_handoff_max_age_mismatch": "续办不得放宽交接包固定的证据时限。",
    "resume_preflight_max_age_mismatch": "核对冻结预检采用的时限；续办不得放宽该时限。",
    "resume_max_age_invalid": "证据有效期须为 1 至 168 小时的整数。",
    "handoff_readiness_invalid": "复核冻结就绪报告及原始证据是否仍在有效期内。",
    "handoff_preflight_not_prepared": "复核冻结预检报告是否仍在有效期内。",
    "resume_diagnostic_output_invalid": "请为续办诊断选择输出包之外的可写新文件。",
}
_STAGE_ACTIONS = {
    "preflight": "查看预检报告的必需检查，核对客户数据库、OIDC 或运行身份。",
    "assembly": "查看组装报告，补齐发布包要求的证据及回执绑定。",
    "reconciliation": "查看对账报告，核对执行编号、工件与原始哈希。",
    "release_gate": "查看发布门禁报告，处理尚未满足的发布条件。",
    "artifact_safety": "在受控运行环境检查工件安全校验结果。",
}
_FALLBACK_REASON = "resume_input_or_execution_invalid"
_FALLBACK_ACTION = "在受控环境核对续办输入、来源和运行配置。"
_SOURCE_LABELS = {"handoff_source": "冻结交接工件", "review_source": "独立复核工件"}


class ResumeSourceError(ReceptionError):
    def __init__(self, source: str, error: ReceptionError):
        super().__init__(str(error))
        self.stage = f"{source}_source"
        self.run_state = error.state if isinstance(error, RunNotSuccessful) else None


def _blocked_diagnostic(result: dict) -> dict:
    stage = result.get("stage")
    if stage in _STAGE_ACTIONS:
        code = f"resume_{stage}_blocked"
        action = _STAGE_ACTIONS[stage]
    else:
        if stage not in _SOURCE_LABELS:
            stage = "input_or_reception"
        code = result.get("reason_code")
        if code not in _RESUME_ACTIONS:
            code = _FALLBACK_REASON
        action = _RESUME_ACTIONS.get(code, _FALLBACK_ACTION)
    diagnostic = {"diagnostic_version": "customer-release-resume-diagnostic-v1",
            "status": "blocked", "stage": stage, "reason_code": code, "action": action,
            "release_ready": False, "release_authorized": False, "deployment_performed": False}
    if stage in _SOURCE_LABELS and code == "run_not_successful":
        run_state = result.get("source_run_state")
        run_action = source_run_state_action(run_state)
        if run_action is not None:
            diagnostic.update(source_run_state=run_state, action=run_action)
    return diagnostic


def _append_source_summary(diagnostic: dict) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    label = _SOURCE_LABELS.get(diagnostic["stage"])
    if path and label:
        try:
            with Path(path).open("a", encoding="utf-8") as dest:
                dest.write(f"## 客户发布续办已阻断\n\n来源：**{label}**。{diagnostic['action']}\n")
        except OSError:
            pass  # The JSON diagnostic remains authoritative.


def _require(condition, code):
    if not condition:
        raise ValueError(code)


def _write(path: Path, value: dict) -> None:
    with path.open("x", encoding="utf-8") as dest:
        dest.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def _read(path: Path) -> dict:
    value = read_evidence_json(path.read_text(encoding="utf-8"))
    _require(isinstance(value, dict), "resume_json_invalid")
    return value


def _verify_runtime(root: Path, *, now: datetime, max_age_hours: int, **scope) -> None:
    path = root / ARTIFACT_FILES["runtime_identity"]
    if not path.exists():
        return
    directory = load_trust_directory(scope["trust_directory"], expected_hash=scope["expected_trust_directory_hash"])
    identity, errors = report_deployment_identity(_read(root / "pilot-readiness.json"), "readiness", required=True)
    valid, _ = verify_runtime_observation(path, now=now, trusted_directory=directory, expected_tenant_id=scope["tenant_id"],
                                         expected_release_batch_id=scope["release_batch_id"], expected_commit_sha=scope["commit_sha"],
                                         expected_deployment_identity=identity, max_age_hours=max_age_hours)
    _require(not errors and valid, "resume_runtime_envelope_invalid")


def verify_review_timeline(
    *, prepared: dict, receipt: dict, acceptance: dict | None,
    handoff_created_at: datetime, review_created_at: datetime,
) -> None:
    # GitHub creation timestamps may only identify a whole second.
    handoff_second = handoff_created_at.replace(microsecond=0)
    review_cutoff = review_created_at.replace(microsecond=0) + timedelta(seconds=1)
    _require(_time(prepared.get("generated_at")) < handoff_second + timedelta(seconds=1),
             "resume_handoff_after_artifact_creation")
    reviewed_at = _time(receipt.get("reviewed_at"))
    _require(reviewed_at >= handoff_second, "resume_review_before_handoff_artifact")
    _require(reviewed_at < review_cutoff, "resume_review_after_artifact_creation")
    if acceptance is not None:
        _require(_time(acceptance.get("accepted_at")) <= reviewed_at, "resume_acceptance_after_review")


def _receive(stage: Path, *, handoff_request: dict, review_request: dict, repository: str,
             handoff_workflow_id: int, review_workflow_id: int, expected_handoff_hash: str,
             client: GitHubArtifactClient, now: datetime, max_age_hours: int, **scope) -> dict:
    _require(type(handoff_workflow_id) is int and type(review_workflow_id) is int
             and handoff_workflow_id > 0 and review_workflow_id > 0
             and handoff_workflow_id != review_workflow_id, "independent_workflows_required")
    handoff_request, review_request = validate_request(handoff_request), validate_request(review_request)
    _require(handoff_request["run_id"] != review_request["run_id"], "independent_runs_required")
    _require(handoff_request["artifact_name"] == "customer-review-handoff"
             and review_request["artifact_name"] == "customer-release-review", "resume_artifact_name_invalid")
    created_at: dict[str, datetime] = {}
    for name, request, workflow_id, allowed, required in (
        ("handoff", handoff_request, handoff_workflow_id, _ALLOWED | {INDEX}, {INDEX}),
        ("review", review_request, review_workflow_id, REVIEW_FILES, {REVIEW_FILE}),
    ):
        try:
            archive, created_at[name] = fetch_pinned_archive_with_origin(
                request, repository=repository, workflow_id=workflow_id, commit_sha=scope["commit_sha"],
                release_batch_id=scope["release_batch_id"], client=client, now=now,
            )
            root = stage / name
            root.mkdir()
            paths = extract_fixed_files(archive, root, allowed_files=allowed, required_files=required)
        except ReceptionError as error:
            raise ResumeSourceError(name, error) from None
        _require(verify_artifacts(paths)["status"] == "passed", "resume_input_safety_failed")
    index = verify_handoff(stage / "handoff", expected_handoff_hash=expected_handoff_hash, now=now, max_age_hours=max_age_hours, **scope)
    _verify_runtime(stage / "handoff", now=now, max_age_hours=max_age_hours, **scope)
    review = stage / "review"
    frozen = stage / "handoff"
    for name in REVIEW_FILES - {REVIEW_FILE}:
        _require(not ((review / name).exists() and (frozen / name).exists()), "resume_original_replacement_forbidden")
    prepared = _read(frozen / "preflight-for-review.json")
    if "evidence_max_age_hours" in prepared:
        preparation_hours = prepared["evidence_max_age_hours"]
        _require(valid_delivery_max_age(preparation_hours) and max_age_hours <= preparation_hours,
                 "resume_preflight_max_age_mismatch")
    if "max_age_hours" in index:
        _require(max_age_hours <= index["max_age_hours"], "resume_handoff_max_age_mismatch")
    receipt = _read(review / REVIEW_FILE)
    _require(receipt.get("handoff_hash") == expected_handoff_hash, "resume_review_handoff_mismatch")
    review_event_log = review / "release-event-log.json"
    review_event_log_hash = json_artifact_hash(review_event_log) if review_event_log.exists() else None
    valid, _ = verify_receipt(receipt, _read(frozen / "pilot-readiness.json"), target=scope["target"], now=now, max_age_hours=max_age_hours,
                              customer_evidence_hashes=intake_evidence_hashes(frozen / "evidence/intake-manifest.json"),
                              reject_unbound_customer_evidence=True,
                              release_event_log_hash=review_event_log_hash,
                              reject_unbound_release_event_log=True)
    _require(valid, "resume_review_invalid")
    # A newly returned acceptance cannot attest future bundle/archive bytes.
    # Require it to bind the actual, already-reviewed readiness instead.
    acceptance = review / "customer-pilot-acceptance.json"
    record = None
    if acceptance.exists():
        record = _read(acceptance)
        _require(set(record.get("artifact_hashes") or {}) == {"readiness"}, "resume_acceptance_must_bind_frozen_readiness")
        valid, _ = verify_acceptance(record, target=scope["target"], tenant_id=scope["tenant_id"],
                                     release_batch_id=scope["release_batch_id"], now=now, max_age_hours=max_age_hours,
                                     expected_artifact_hashes={"readiness": json_artifact_hash(frozen / "pilot-readiness.json")},
                                     require_accepted=True, reject_unexpected_artifacts=True)
        _require(valid, "resume_acceptance_invalid")
        _require(receipt.get("customer_acceptance_hash") == json_artifact_hash(acceptance), "resume_acceptance_not_reviewed")
    bindings = {}
    for kind, field in (("runtime_identity", "runtime_identity_observation_hash"),
                        ("customer_runner_summary", "customer_runner_summary_hash"),
                        ("customer_execution_receipt", "customer_execution_receipt_hash"),
                        ("customer_execution_chain", "customer_execution_chain_hash"),
                        ("customer_rehearsal_verification", "customer_rehearsal_verification_hash"),
                        ("acceptance_sla_policy", "customer_acceptance_sla_policy_hash"),
                        ("customer_acceptance", "customer_acceptance_hash")):
        path = acceptance if kind == "customer_acceptance" and acceptance.exists() else frozen / ARTIFACT_FILES[kind]
        bindings[field] = json_artifact_hash(path) if path.exists() else None
    chain = frozen / ARTIFACT_FILES["customer_execution_chain"]
    if chain.exists() and scope["target"] == "production":
        bindings["customer_execution_scope_hash"] = execution_scope_hash(_read(chain))
    bindings["release_event_log_hash"] = review_event_log_hash
    valid, _ = verify_receipt(
        receipt, _read(frozen / "pilot-readiness.json"), target=scope["target"], now=now, max_age_hours=max_age_hours,
        expected_handoff_hash=expected_handoff_hash, reject_unbound_runtime_hash=True,
        reject_unbound_customer_execution=True, reject_unbound_customer_rehearsal=True,
        reject_unbound_customer_sla_policy=True, reject_unbound_customer_acceptance=True,
        reject_unbound_customer_runner_summary=True, reject_unbound_release_event_log=True, **bindings)
    _require(valid, "resume_review_artifact_binding_invalid")
    verify_review_timeline(
        prepared=prepared, receipt=receipt, acceptance=record,
        handoff_created_at=created_at["handoff"], review_created_at=created_at["review"],
    )
    reception = {"repository": repository, "handoff_workflow_id": handoff_workflow_id,
            "review_workflow_id": review_workflow_id, "handoff_request": handoff_request,
            "review_request": review_request, "handoff_hash": index["handoff_hash"],
            "intake_manifest_hash": _read(frozen / "evidence/intake-manifest.json")["manifest_hash"],
            "review_receipt_hash": json_artifact_hash(review / REVIEW_FILE),
            "review_source_creation": {name: stamp.astimezone(timezone.utc).isoformat()
                                       for name, stamp in created_at.items()}}
    if "execution_id" in index:
        reception["execution_id"] = index["execution_id"]
    if "adapter_config_review" in index:
        reception["adapter_config_review"] = index["adapter_config_review"]
    return reception


def resume_release(*, output_dir: Path, handoff_request: dict, review_request: dict, repository: str,
                   handoff_workflow_id: int, review_workflow_id: int, expected_handoff_hash: str,
                   release_id: str, env: dict[str, str] | None = None, token: str = "",
                   client: GitHubArtifactClient | None = None, now: datetime | None = None,
                   max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS, **scope) -> dict:
    """Fail before probes on untrusted inputs; preserve diagnostic gate failures."""
    _require(valid_delivery_max_age(max_age_hours), "resume_max_age_invalid")
    _require(isinstance(release_id, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", release_id), "resume_release_id_invalid")
    _require(not output_dir.exists() and not output_dir.is_symlink(), "resume_output_already_exists")
    environment = dict(os.environ if env is None else env)
    current = now or datetime.now(timezone.utc)
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".release-resume-", dir=output_dir.parent) as temp:
        stage = Path(temp) / "received"
        stage.mkdir()
        reception = _receive(stage, handoff_request=handoff_request, review_request=review_request,
                             repository=repository, handoff_workflow_id=handoff_workflow_id, review_workflow_id=review_workflow_id,
                             expected_handoff_hash=expected_handoff_hash, client=client or GitHubArtifactClient(repository, token), now=current,
                             max_age_hours=max_age_hours, **scope)
        output_dir.mkdir()
        for path in stage.iterdir():
            shutil.move(str(path), output_dir / path.name)
    _write(output_dir / "reception.json", {**reception, "release_authorized": False})
    root, returned = output_dir / "handoff", output_dir / "review"
    readiness, evidence = root / "pilot-readiness.json", root / "evidence"
    review = returned / REVIEW_FILE
    manifest = evidence / "intake-manifest.json"
    execution_id = reception.get("execution_id")
    final_preflight = output_dir / "customer-pilot-preflight.json"
    preflight = build_preflight_report(
        target=scope["target"], evidence_dir=evidence, intake_manifest=manifest,
        expected_intake_manifest_hash=reception["intake_manifest_hash"],
        trust_directory=scope["trust_directory"], expected_trust_directory_hash=scope["expected_trust_directory_hash"],
        readiness_report=readiness, review_receipt=review, env=environment,
        probe_database=True, probe_oidc=True, probe_runtime_identity=True,
        release_batch_id=scope["release_batch_id"], expected_tenant_id=scope["tenant_id"], execution_id=execution_id,
        signing_private_key=environment.get("EVIDENCE_ED25519_PRIVATE_KEY"), signing_key_id=environment.get("EVIDENCE_SIGNING_KEY_ID"), now=now,
        max_age_hours=max_age_hours,
    )
    _write(final_preflight, preflight)
    result = {"resume_version": VERSION, "target": scope["target"], "tenant_id": scope["tenant_id"],
              "release_batch_id": scope["release_batch_id"], "commit_sha": scope["commit_sha"],
              "handoff_hash": expected_handoff_hash, "status": "blocked", "stage": "preflight",
              "release_authorized": False, "release_ready": False, "deployment_performed": False,
              "max_age_hours": max_age_hours, "review_timeline_recorded": True,
              "intake_manifest_hash": reception["intake_manifest_hash"]}

    if execution_id is not None:
        result["execution_id"] = execution_id
    if "adapter_config_review" in reception:
        result["adapter_config_review"] = reception["adapter_config_review"]

    def finish():
        # Uploads include inputs only after the same non-secret safety contract.
        paths = {str(path.relative_to(output_dir)): path for path in output_dir.rglob("*") if path.is_file()}
        result["safe_for_upload"] = verify_artifacts(paths)["status"] == "passed"
        if not result["safe_for_upload"]:
            result.update(status="blocked", stage="artifact_safety", release_ready=False)
        _write(output_dir / "resume-summary.json", result)
        return result

    if preflight["status"] != "ready" or non_customer_evidence_reason(preflight):
        return finish()
    # Full binding/signature checks remain in assembly; transport is not enough.
    paths = {kind: root / name for kind, name in ARTIFACT_FILES.items() if (root / name).is_file()}
    required_checks = set()
    for kind in ("customer_execution_receipt", "customer_execution_chain"):
        if kind in paths:
            declared = _read(paths[kind]).get("required_checks", [])
            _require(isinstance(declared, list) and all(isinstance(key, str) for key in declared), "resume_execution_scope_invalid")
            required_checks.update(declared)
    acceptance = returned / "customer-pilot-acceptance.json"
    if not acceptance.exists():
        acceptance = paths.get("customer_acceptance")
    events = returned / "release-event-log.json"
    events = events if events.exists() else None
    arguments = dict(runtime_identity_observation_path=paths.get("runtime_identity"),
                     customer_execution_receipt_path=paths.get("customer_execution_receipt"),
                     customer_execution_chain_path=paths.get("customer_execution_chain"),
                     customer_runner_summary_path=paths.get("customer_runner_summary"),
                     customer_rehearsal_verification_path=paths.get("customer_rehearsal_verification"),
                     customer_acceptance_sla_policy_path=paths.get("acceptance_sla_policy"), release_event_log_path=events)
    bundle, archive = output_dir / "release-bundle-verification.json", output_dir / "release-archive-manifest.json"
    archive_inputs = {"preflight": final_preflight, "intake-manifest": manifest,
                      "trust-directory": scope["trust_directory"], "review-receipt": review}
    for artifact_key, archive_kind in ARTIFACT_ARCHIVE_KINDS.items():
        artifact_path = acceptance if artifact_key == "customer_acceptance" else paths.get(artifact_key)
        if artifact_path is not None and artifact_path.is_file():
            archive_inputs[archive_kind] = artifact_path
    assembly = assemble_release(
        target=scope["target"], readiness_report_path=readiness, preflight_report_path=final_preflight,
        evidence_dir=evidence, intake_manifest_path=manifest, trust_directory_path=scope["trust_directory"],
        expected_trust_directory_hash=scope["expected_trust_directory_hash"], review_receipt_path=review,
        bundle_output_path=bundle, archive_output_path=archive, release_id=release_id, archive_artifacts=archive_inputs,
        custody_manifest_path=paths.get("customer_custody_manifest"), expected_tenant_id=scope["tenant_id"],
        required_customer_checks=required_checks or None,
        require_signed_preflight=True, require_independent_review=True, require_archive=True, now=now, max_age_hours=max_age_hours, **arguments)
    _write(output_dir / "assembly.json", assembly)
    result["stage"] = "assembly"
    if assembly["status"] != "passed":
        return finish()
    reconciliation = reconcile_release_evidence(
        target=scope["target"], bundle_path=bundle, readiness_path=readiness, preflight_path=final_preflight,
        intake_manifest_path=manifest, trust_directory_path=scope["trust_directory"],
        expected_trust_directory_hash=scope["expected_trust_directory_hash"], evidence_dir=evidence,
        archive_path=archive, custody_path=paths.get("customer_custody_manifest"), review_receipt_path=review,
        acceptance_path=acceptance, expected_tenant_id=scope["tenant_id"], expected_release_batch_id=scope["release_batch_id"],
        require_signed_preflight=True, now=now, max_age_hours=max_age_hours, **arguments)
    _write(output_dir / "release-evidence-reconciliation.json", reconciliation)
    result["stage"] = "reconciliation"
    if reconciliation["status"] != "passed":
        return finish()
    verify_handoff(root, expected_handoff_hash=expected_handoff_hash, now=now, max_age_hours=max_age_hours, **scope)
    _verify_runtime(root, now=now or datetime.now(timezone.utc), max_age_hours=max_age_hours, **scope)
    gate_args = ["--report", str(readiness), "--target", scope["target"], "--tenant-id", scope["tenant_id"],
                 "--trusted-key-directory", str(scope["trust_directory"]), "--expected-trust-directory-hash", scope["expected_trust_directory_hash"],
                 "--max-age-hours", str(max_age_hours), "--review-receipt", str(review), "--bundle-verification", str(bundle), "--archive-manifest", str(archive),
                 "--require-signatures", "--require-intake-manifest", "--require-independent-review",
                 "--require-bundle-verification", "--require-archive-manifest"]
    if execution_id is not None:
        gate_args += ["--execution-id", execution_id]
    if acceptance:
        gate_args += ["--customer-acceptance", str(acceptance)]
    if scope["target"] == "production" or acceptance:
        gate_args += ["--require-customer-acceptance"]
    if paths.get("acceptance_sla_policy"):
        gate_args += ["--customer-acceptance-sla-policy", str(paths["acceptance_sla_policy"])]
    output = io.StringIO()
    with redirect_stdout(output):
        code = pilot_release_gate.main(gate_args, now=now)
    gate = json.loads(output.getvalue())
    _write(output_dir / "release-gate.json", gate)
    result.update(stage="release_gate", status="passed" if code == 0 else "blocked", release_ready=code == 0)
    return finish()


def _load_source_request(source: str) -> dict:
    try:
        return load_request(None, os.environ.get(f"RESUME_{source.upper()}_REQUEST", ""))
    except ReceptionError as error:
        raise ResumeSourceError(source, error) from None


def main() -> int:
    parser = argparse.ArgumentParser(description="从独立受控 CI 工件续办固定发布批次；不执行部署")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--trust-directory", type=Path, required=True)
    parser.add_argument("--github-output", type=Path)
    parser.add_argument("--diagnostic-output", type=Path, help="在续办包外保存失败原因和补正提示")
    parser.add_argument("--max-age-hours", default=os.getenv("PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS") or str(DEFAULT_DELIVERY_MAX_AGE_HOURS))
    args = parser.parse_args()
    diagnostic_written = False
    try:
        if args.diagnostic_output is not None:
            _require(not args.diagnostic_output.resolve().is_relative_to(args.output_dir.resolve()),
                     "resume_diagnostic_output_invalid")
        _require(re.fullmatch(r"[0-9]{1,3}", args.max_age_hours), "resume_max_age_invalid")
        max_age_hours = int(args.max_age_hours)
        _require(valid_delivery_max_age(max_age_hours), "resume_max_age_invalid")
        repository_trust = os.environ.get("RESUME_TRUST_DIRECTORY")
        if repository_trust is not None:
            _require(bool(repository_trust) and not Path(repository_trust).is_absolute()
                     and "\\" not in repository_trust and ".." not in Path(repository_trust).parts,
                     "resume_trust_path_invalid")
            _require(args.trust_directory.resolve().is_relative_to(Path.cwd().parent.resolve()), "resume_trust_path_invalid")
        result = resume_release(
            output_dir=args.output_dir, trust_directory=args.trust_directory,
            handoff_request=_load_source_request("handoff"),
            review_request=_load_source_request("review"),
            repository=os.environ.get("GITHUB_REPOSITORY", ""), commit_sha=os.environ.get("GITHUB_SHA", ""),
            handoff_workflow_id=int(os.environ.get("CUSTOMER_HANDOFF_WORKFLOW_ID", "0")),
            review_workflow_id=int(os.environ.get("CUSTOMER_REVIEW_WORKFLOW_ID", "0")),
            expected_handoff_hash=os.environ.get("RESUME_HANDOFF_HASH", ""),
            expected_trust_directory_hash=os.environ.get("RESUME_TRUST_HASH", ""),
            release_id=os.environ.get("RESUME_RELEASE_ID", ""), target=os.environ.get("RESUME_TARGET", ""),
            tenant_id=os.environ.get("RESUME_TENANT_ID", ""), release_batch_id=os.environ.get("RESUME_BATCH_ID", ""),
            token=os.environ.get("GITHUB_TOKEN", ""), max_age_hours=max_age_hours)
    except (ValueError, OSError, TypeError, KeyError) as exc:
        result = {"status": "blocked", "reason_code": str(exc), "safe_for_upload": False}
        if isinstance(exc, ResumeSourceError):
            result.update(stage=exc.stage, source_run_state=exc.run_state)
    if result["status"] == "blocked":
        diagnostic = _blocked_diagnostic(result)
        _append_source_summary(diagnostic)
        if args.diagnostic_output is not None and result.get("reason_code") != "resume_diagnostic_output_invalid":
            try:
                _write(args.diagnostic_output, diagnostic)
                diagnostic_written = True
            except OSError:
                diagnostic = _blocked_diagnostic({"reason_code": "resume_diagnostic_output_invalid"})
        result = {**diagnostic, "safe_for_upload": result["safe_for_upload"]}
    if args.github_output:
        with args.github_output.open("a", encoding="utf-8") as dest:
            dest.write("safe_for_upload=" + str(result["safe_for_upload"]).lower() + "\n")
            dest.write("diagnostic_written=" + str(diagnostic_written).lower() + "\n")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
