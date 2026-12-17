"""Manual, environment-protected CI bridge to the existing customer runner.

Runs only checked-out customer-approved configuration, never downloaded code.
Upload outputs form a candidate request, not proof that the source run succeeded.
"""
from __future__ import annotations

import argparse
import copy
from contextlib import nullcontext
import hashlib
from html import escape
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from backend.evidence_json import read_evidence_json
from backend.evidence_signing_trust import load_trust_directory
from scripts.customer_evidence_runner import (
    RunnerSetupBlocked,
    adapter_failure_checks,
    inspect_runner_setup,
    oidc_logout_action,
    run_customer_evidence,
    runner_config_hash,
    verify_runner_summary,
    validate_config,
)
from scripts.customer_oidc_setup import is_builtin_oidc
from scripts.customer_postgres_backup_setup import is_builtin_backup
from scripts.intake_customer_evidence import OUTPUT_FILES, validate_intake_manifest
from scripts.pilot_implementation_brief import project_static_runner_report, render_runner_diagnostic, runner_diagnostic_scope_hash
from scripts.receive_customer_artifact import customer_evidence_artifact_name, validate_request
from scripts.verify_release_artifact_safety import verify_artifacts


_SHA = re.compile(r"[a-f0-9]{40}")
_HASH = re.compile(r"[a-f0-9]{64}")
_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
OUTPUT_DIRECTORY = "customer-evidence-run"
_CHECK_SUMMARY_ACTIONS = {
    "ci_adapter_config_scope_mismatch": "已执行适配器的配置摘要与受控提交不一致；用当前获批提交重新执行，不上传本次材料。",
    "ci_signing_required": "在受控环境配置证据签名私钥和签名密钥编号。",
    "independent_trust_hash_required": "核对独立批准的受信目录 SHA-256 配置。",
    "checkout_source_unavailable": "检查受控 Runner 的 Git 安装和检出目录是否可读。",
    "checkout_root_mismatch": "从本次工作流的仓库检出根目录核对客户配置，避免使用其他工作区。",
    "checkout_commit_mismatch": "核对工作流选定提交与检出的版本。",
    "controlled_file_content_mismatch": "核对配置文件与选定提交中的原始版本。",
    "backup_execution_not_authorized": "实际恢复前，请核对恢复目标及本次执行的显式授权。",
    "fresh_output_directory_required": "核对并保留已有输出。确认原运行及恢复目标状态后，再在干净工作区发起新的执行。",
    "ci_intake_verification_failed": "核对本次执行编号、原始摄取清单、封套及签名信任；不要改写原件。",
    "ci_runner_summary_invalid": "核对本次原始运行摘要与摄取清单是否对应；不要补写摘要或混用历史工件。",
    "ci_runner_config_scope_mismatch": "核对运行摘要与本次获批配置的绑定，确认范围后再安排执行。",
    "upload_file_type_invalid": "核对本次交付目录的文件类型，保留原目录供排查。",
    "upload_file_set_invalid": "核对本次交付目录的约定文件和大小，保留原目录供排查。",
    "upload_safety_failed": "在受控目录核对脱敏检查，不复制原始字段或日志。",
    "ci_upload_review_unreadable": "检查本次原始交付目录及摄取清单是否可读、完整，不使用旧材料替代。",
}


class CIError(ValueError):
    """Fixed, value-free reason code."""


class UploadReviewError(CIError):
    """Upload review failed after the runner reported completion."""


def _require(condition, reason):
    if not condition:
        raise CIError(reason)


def _context(env):
    _require(env.get("GITHUB_EVENT_NAME") == "workflow_dispatch", "manual_workflow_required")
    _require(env.get("GITHUB_SERVER_URL") == "https://github.com", "github_com_required")
    _require(bool(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", env.get("GITHUB_REPOSITORY", ""))), "repository_invalid")
    _require(bool(_SHA.fullmatch(env.get("GITHUB_SHA", ""))), "workflow_commit_invalid")
    for key in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"):
        _require(bool(re.fullmatch(r"[1-9][0-9]{0,19}", env.get(key, ""))), "workflow_run_invalid")
    return f"gha-{env['GITHUB_RUN_ID']}-{env['GITHUB_RUN_ATTEMPT']}"


def _file(root, raw):
    _require(isinstance(raw, str) and bool(raw), "controlled_file_required")
    relative = Path(raw)
    _require(not relative.is_absolute() and not any(part in (".", "..") for part in raw.split("/")), "controlled_file_path_invalid")
    path = root
    for part in relative.parts:
        path = path / part
        _require(not path.is_symlink(), "controlled_file_symlink")
    _require(path.is_file() and path.stat().st_size <= 2 * 1024 * 1024, "controlled_file_unavailable")
    _require(path.resolve().is_relative_to(root.resolve()), "controlled_file_path_invalid")
    return path


def _git_read(root: Path, *args: str) -> bytes:
    # Only local object reads. Ignore caller Git redirection/config overrides;
    # never invoke hooks, filters, shell commands, fetches or remote helpers.
    environment = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "TMPDIR", "TEMP", "TMP") if key in os.environ}
    environment.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, LC_ALL="C")
    try:
        result = subprocess.run(["git", "--no-replace-objects", "--literal-pathspecs", "-C", str(root), *args],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=environment, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise CIError("checkout_source_unavailable") from None
    _require(result.returncode == 0, "checkout_source_unavailable")
    return result.stdout


def _verify_checkout(root: Path, commit_sha: str) -> None:
    top = _git_read(root, "rev-parse", "--show-toplevel").rstrip(b"\n")
    _require(Path(os.fsdecode(top)).resolve() == root.resolve(), "checkout_root_mismatch")
    _require(_git_read(root, "rev-parse", "HEAD").strip() == commit_sha.encode("ascii"), "checkout_commit_mismatch")


def _committed_input(root: Path, path: Path, commit_sha: str) -> bytes:
    """Read once, verifying bytes against the ordinary blob in the selected tree."""
    relative = path.relative_to(root).as_posix()
    entry = _git_read(root, "ls-tree", "-z", commit_sha, "--", relative)
    metadata, separator, name = entry.partition(b"\t")
    fields = metadata.split()
    _require(separator and name == os.fsencode(relative) + b"\0" and len(fields) == 3,
             "controlled_file_not_in_commit")
    _require(fields[0] in (b"100644", b"100755") and fields[1] == b"blob", "controlled_file_not_regular_in_commit")
    with path.open("rb") as source:
        content = source.read(2 * 1024 * 1024 + 1)
    _require(len(content) <= 2 * 1024 * 1024, "controlled_file_unavailable")
    # GitHub's current 40-character commit/object format uses Git SHA-1 blobs.
    # Trust/signature authentication still uses the independent SHA-256 anchor.
    blob_id = hashlib.sha1(b"blob " + str(len(content)).encode("ascii") + b"\0" + content).hexdigest()
    _require(fields[2] == blob_id.encode("ascii"), "controlled_file_content_mismatch")
    return content


def _binding_failures(config, env, execution_id):
    def failed(key, reason, action):
        return {"key": key, "status": "failed", "required": True, "reason_code": reason, "action": action}

    if not isinstance(config, dict):
        return [failed("runner_controlled_config_content", "configuration_invalid", "runner JSON 顶层必须为对象。")]
    failures = []
    for key, variable, label in (("target", "CUSTOMER_CI_TARGET", "目标"), ("tenant_id", "CUSTOMER_CI_TENANT_ID", "租户"),
                                  ("release_batch_id", "CUSTOMER_CI_BATCH_ID", "批次")):
        value = env.get(variable, "")
        if not _REF.fullmatch(value) or config.get(key) != value:
            failures.append(failed("workflow_binding_" + key, "configuration_scope_mismatch", f"核对工作流输入与获批 runner 配置中的{label}。"))
    for key, marker, actual, action in (
        ("commit_sha", "workflow-commit", env["GITHUB_SHA"], "使用 workflow-commit 绑定检出的批准提交。"),
        ("execution_id", "workflow-execution", execution_id, "使用 workflow-execution 绑定本次 run/attempt，不沿用旧编号。"),
    ):
        if config.get(key) not in (marker, actual):
            failures.append(failed("workflow_binding_" + key, "configuration_execution_mismatch", action))
    identity = config.get("deployment_identity")
    if isinstance(identity, dict) and identity.get("commit_sha") not in ("workflow-commit", env["GITHUB_SHA"]):
        failures.append(failed("workflow_binding_deployment_commit", "deployment_commit_mismatch", "核对部署镜像对应的提交与检出的批准提交。"))
    return failures


def _bound_config(config, env, execution_id):
    # Runtime substitutions avoid a self-referential commit in a tracked config.
    config = copy.deepcopy(config)
    config["commit_sha"] = env["GITHUB_SHA"]
    config["execution_id"] = execution_id
    if isinstance(config.get("deployment_identity"), dict):
        config["deployment_identity"]["commit_sha"] = env["GITHUB_SHA"]
    return config


def _precheck_sources(root: Path, env: dict, trust_hash: str, signing_configured: bool) -> tuple[dict, list[dict]]:
    """Collect independent CI setup failures before interpreting adapter config."""
    failed = []
    sources = {}
    for kind, variable in (("runner", "CUSTOMER_EVIDENCE_CONFIG_PATH"), ("trust", "CUSTOMER_EVIDENCE_TRUST_PATH")):
        try:
            path = _file(root, env.get(variable))
            sources[kind] = (path, _committed_input(root, path, env["GITHUB_SHA"]))
        except (CIError, OSError) as error:
            failed.append({
                "key": f"{kind}_controlled_config_source", "status": "failed", "required": True,
                "reason_code": str(error) if isinstance(error, CIError) else "controlled_file_unavailable",
                "action": f"核对 {variable} 及选定提交中的同一普通 JSON 文件。",
            })
    for key, reason in (
        ("trust_hash", None if _HASH.fullmatch(trust_hash) else "independent_trust_hash_required"),
        ("ci_signing", None if signing_configured else "ci_signing_required"),
    ):
        if reason:
            failed.append({"key": key, "status": "failed", "required": True,
                           "reason_code": reason, "action": _CHECK_SUMMARY_ACTIONS[reason]})
    return sources, failed


def _configuration_result(diagnostic: dict, mode: str) -> dict:
    return {"status": diagnostic["status"], "mode": mode, "adapters_executed": False, "safe_for_upload": False,
            "configuration": diagnostic, "release_authorized": False, "deployment_performed": False}


def _configuration_blocked(checks: list[dict], mode: str, *, scope_hash: str | None = None) -> dict:
    diagnostic = {
        "status": "blocked", "purpose": "runner_configuration_diagnostic",
        "adapters_executed": False, "external_checks_performed": False, "release_authorized": False,
        "checks": checks, "failed": [check["key"] for check in checks],
    }
    if scope_hash is not None:
        diagnostic["scope_hash"] = scope_hash
    return _configuration_result(diagnostic, mode)


def run_ci(root: Path, *, env=None):
    """Check, explicitly execute, and revalidate the fixed upload directory."""
    env = dict(os.environ if env is None else env)
    execution_id = _context(env)
    mode = env.get("CUSTOMER_CI_MODE")
    _require(mode in ("check", "execute"), "execution_mode_invalid")
    trust_hash = env.get("CUSTOMER_EVIDENCE_TRUST_HASH", "")
    signing_configured = bool(env.get("EVIDENCE_ED25519_PRIVATE_KEY") and env.get("EVIDENCE_SIGNING_KEY_ID"))
    _verify_checkout(root, env["GITHUB_SHA"])
    sources, failed_checks = _precheck_sources(root, env, trust_hash, signing_configured)
    if "runner" not in sources:
        return _configuration_blocked(failed_checks, mode)
    _, config_bytes = sources["runner"]
    try:
        config = read_evidence_json(config_bytes.decode("utf-8"))
    except (ValueError, RecursionError):
        failure = {
            "key": "runner_controlled_config_content", "status": "failed", "required": True,
            "reason_code": "runner_config_json_invalid", "action": "核对 runner 配置是否为可读取的 UTF-8 JSON，且各层没有重复字段。",
        }
        return _configuration_blocked(failed_checks + [failure], mode)
    failures = _binding_failures(config, env, execution_id)
    if failures:
        return _configuration_blocked(failed_checks + failures, mode)
    config = _bound_config(config, env, execution_id)
    scope_hash = None
    if mode == "check":
        scope_hash = runner_diagnostic_scope_hash({key: config.get(key) for key in (
            "target", "tenant_id", "release_batch_id", "execution_id", "commit_sha",
        )})
    adapter_inputs = []
    if is_builtin_oidc(config):
        adapter_inputs.append(("oidc", "CUSTOMER_OIDC_BROWSER_CONFIG"))
    if is_builtin_backup(config):
        adapter_inputs.append(("backup", "CUSTOMER_POSTGRES_BACKUP_CONFIG"))
        # A stale or inherited approval must not authorize this attempt. Only
        # the explicit workflow execution switch binds the current run ID.
        env.pop("CUSTOMER_BACKUP_RESTORE_AUTHORIZED", None)
        if mode == "execute" and env.get("CUSTOMER_CI_BACKUP_AUTHORIZED") == "true":
            env["CUSTOMER_BACKUP_RESTORE_AUTHORIZED"] = execution_id
    verified_inputs = {}
    input_checks = []
    for kind, variable in adapter_inputs:
        env.pop(variable, None)
        try:
            path = _file(root, env.get(variable + "_PATH"))
            content = _committed_input(root, path, env["GITHUB_SHA"])
        except (CIError, OSError) as error:
            input_checks.append({
                "key": f"{kind}_controlled_config_source", "status": "failed", "required": True,
                "reason_code": str(error) if isinstance(error, CIError) else "controlled_file_unavailable",
                "action": f"核对 {variable}_PATH 和选定提交中的同一普通 JSON 文件。",
            })
        else:
            verified_inputs[kind] = (path, content)
            env[variable] = str(path.resolve())
    output = root / "supplier-risk-agent-demo" / OUTPUT_DIRECTORY
    if output.exists() or output.is_symlink():
        reason = "fresh_output_directory_required"
        input_checks.append({
            "key": "workflow_output_directory", "status": "failed", "required": True,
            "reason_code": reason, "action": _CHECK_SUMMARY_ACTIONS[reason],
        })
    # Local source checks are independent of trust and signing. Defer
    # setup inspection until those prerequisites are available.
    if failed_checks:
        return _configuration_blocked(failed_checks + input_checks, mode, scope_hash=scope_hash)
    trust_path, trust_bytes = sources["trust"]
    # This is the same setup check used by the CLI, with mandatory CI signing.
    diagnostic = inspect_runner_setup(config, env=env, trust_directory_path=trust_path,
                                     expected_trust_directory_hash=trust_hash)
    # Helpers read the trust directory by path. Reject changes during setup;
    # config execution uses the already-verified in-memory snapshot.
    _require(_committed_input(root, trust_path, env["GITHUB_SHA"]) == trust_bytes, "controlled_file_content_mismatch")
    for path, content in verified_inputs.values():
        _require(_committed_input(root, path, env["GITHUB_SHA"]) == content, "controlled_file_content_mismatch")
    if input_checks:
        diagnostic["checks"] = input_checks + diagnostic["checks"]
        diagnostic["failed"] = [check["key"] for check in input_checks] + diagnostic["failed"]
        diagnostic["status"] = "blocked"
    configured_adapters = config.get("adapters")
    backup_needs_authorization = (isinstance(configured_adapters, dict) and "backup" in configured_adapters
                                  and env.get("CUSTOMER_CI_BACKUP_AUTHORIZED") != "true")
    if mode == "check" and backup_needs_authorization:
        reason = "backup_execution_not_authorized"
        diagnostic["checks"].append({
            "key": "workflow_backup_authorization", "status": "not_configured", "required": False,
            "reason_code": reason,
            "action": "确认独立空恢复目标和执行窗口后，再为实际 execute 任务勾选 authorize_backup。",
        })
    if scope_hash is not None:
        diagnostic["scope_hash"] = scope_hash
    if diagnostic["status"] != "configured" or mode == "check":
        return _configuration_result(diagnostic, mode)
    config = validate_config(config)
    directory = load_trust_directory(trust_path, trust_hash)
    execution_checks = []
    if backup_needs_authorization:
        execution_checks.append(("workflow_backup_authorization", "backup_execution_not_authorized"))
    if output.exists() or output.is_symlink():
        execution_checks.append(("workflow_output_directory", "fresh_output_directory_required"))
    if execution_checks:
        return _configuration_blocked([
            {"key": key, "status": "failed", "required": True, "reason_code": reason,
             "action": _CHECK_SUMMARY_ACTIONS[reason]}
            for key, reason in execution_checks
        ], mode)
    workflow_run = f"{env['GITHUB_SERVER_URL']}/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}/attempts/{env['GITHUB_RUN_ATTEMPT']}"
    browser_bytes = verified_inputs.get("oidc", (None, None))[1]
    backup_bytes = verified_inputs.get("backup", (None, None))[1]
    # Bind adapter configs to verified bytes; neither adapter may reread a
    # checkout file changed after preflight. Check mode creates no snapshot.
    with (tempfile.TemporaryDirectory(prefix="customer-adapter-config-") if browser_bytes is not None or backup_bytes is not None else nullcontext()) as temporary:
        for content, name, key in ((browser_bytes, "browser.json", "CUSTOMER_OIDC_BROWSER_CONFIG"),
                                   (backup_bytes, "postgres-backup.json", "CUSTOMER_POSTGRES_BACKUP_CONFIG")):
            if content is None:
                continue
            snapshot = Path(temporary) / name
            with snapshot.open("xb") as handle:
                os.chmod(snapshot, 0o600)
                handle.write(content)
            env[key] = str(snapshot)
        try:
            summary = run_customer_evidence(config, output, env=env, trust_directory_path=trust_path,
                expected_trust_directory_hash=trust_hash, workflow_run=workflow_run)
        except RunnerSetupBlocked as exc:
            return _configuration_result(exc.diagnostic, mode)
    if summary["status"] != "completed":
        return {"status": "blocked", "mode": mode, "adapters_executed": bool(summary.get("adapters")), "safe_for_upload": False, "runner": summary,
                "release_authorized": False, "deployment_performed": False}
    try:
        _verify_upload(output, config, directory, execution_id, verified_inputs)
    except CIError as exc:
        raise UploadReviewError(str(exc)) from None
    except (OSError, ValueError, RecursionError):
        raise UploadReviewError("ci_upload_review_unreadable") from None
    return {"status": "completed", "mode": mode, "adapters_executed": True, "safe_for_upload": True, "runner": summary,
            "release_authorized": False, "deployment_performed": False}


def _verify_upload(output, config, directory, execution_id, verified_inputs):
    manifest_path = output / "evidence/intake-manifest.json"
    manifest = read_evidence_json(manifest_path.read_text(encoding="utf-8"))
    valid, _ = validate_intake_manifest(manifest, output / "evidence", target=config["target"],
        expected_tenant_id=config["tenant_id"], expected_release_batch_id=config["release_batch_id"],
        expected_commit_sha=config["commit_sha"], expected_execution_id=execution_id,
        trusted_directory=directory, require_trusted_signature=True,
        expected_backup_migration_head=(config.get("deployment_identity") or {}).get("migration_head"))
    _require(valid, "ci_intake_verification_failed")
    expected = {"runner-summary.json", "evidence/intake-manifest.json",
                *("evidence/" + OUTPUT_FILES[kind] for kind in config["adapters"])}
    paths = list(output.rglob("*"))
    _require(all(not path.is_symlink() and (path.is_file() or path == output / "evidence") for path in paths), "upload_file_type_invalid")
    files = {path.relative_to(output).as_posix(): path for path in paths if path.is_file()}
    _require(set(files) == expected and all(path.stat().st_size <= 2 * 1024 * 1024 for path in files.values()), "upload_file_set_invalid")
    _require(verify_artifacts(files)["status"] == "passed", "upload_safety_failed")
    try:
        runner_summary = read_evidence_json((output / "runner-summary.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        raise CIError("ci_runner_summary_invalid") from None
    summary_valid, _ = verify_runner_summary(
        runner_summary,
        expected_target=config["target"],
        expected_tenant_id=config["tenant_id"],
        expected_release_batch_id=config["release_batch_id"],
        expected_commit_sha=config["commit_sha"],
        expected_manifest_hash=manifest["manifest_hash"],
        expected_manifest_generated_at=manifest.get("generated_at"),
        expected_execution_id=execution_id,
        expected_adapter_kinds=set(config["adapters"]),
    )
    _require(summary_valid, "ci_runner_summary_invalid")
    _require(runner_summary.get("config_hash") == runner_config_hash(config), "ci_runner_config_scope_mismatch")
    expected_config_hashes = {kind: hashlib.sha256(content).hexdigest()
                              for kind, (_, content) in verified_inputs.items()}
    _require(runner_summary.get("adapter_config_hashes", {}) == expected_config_hashes,
             "ci_adapter_config_scope_mismatch")


def upload_request(env):
    """Use actual action outputs; the receiver later checks run completion/API/ZIP."""
    _context(env)
    artifact_id = env.get("CUSTOMER_UPLOAD_ARTIFACT_ID", "")
    _require(bool(re.fullmatch(r"[1-9][0-9]{0,19}", artifact_id)), "upload_artifact_id_invalid")
    digest = env.get("CUSTOMER_UPLOAD_ARTIFACT_DIGEST", "")
    if digest.startswith("sha256:"):
        digest = digest[7:]
    run_id, attempt = int(env["GITHUB_RUN_ID"]), int(env["GITHUB_RUN_ATTEMPT"])
    return validate_request({"request_version": "customer-artifact-request-v1",
        "run_id": run_id, "run_attempt": attempt,
        "artifact_id": int(artifact_id), "artifact_name": customer_evidence_artifact_name(run_id, attempt),
        "archive_sha256": digest,
        "release_batch_id": env.get("CUSTOMER_CI_BATCH_ID")})


_INTAKE_SUMMARY_ACTIONS = {
    "intake_inputs_missing": "按当前目标补齐本次实际执行的证据。",
    "intake_inputs_invalid": "在受控环境核对原始结果、执行范围和签名配置。",
    "intake_unrecognized_input": "检查摄取目录是否仅含约定的证据文件。",
    "intake_static_check_input": "将静态报告留作实施排查，改用本次获批实际执行的客户证据。",
}


def _intake_summary_lines(result):
    runner = result.get("runner")
    if not isinstance(runner, dict) or runner.get("reason_code") != "intake_verification_failed":
        return []
    diagnostics = runner.get("intake_diagnostics")
    entries = diagnostics if isinstance(diagnostics, list) else []
    lines = []
    seen = set()
    for entry in entries:
        code = entry.get("reason_code") if isinstance(entry, dict) else None
        if not isinstance(code, str) or code not in _INTAKE_SUMMARY_ACTIONS or code in seen:
            continue
        seen.add(code)
        reported = entry.get("kinds")
        kinds = [kind for kind in OUTPUT_FILES if isinstance(reported, list) and kind in reported]
        scope = "（" + "、".join(kinds) + "）" if kinds else ""
        lines.append(f"- `{code}`{scope}：{_INTAKE_SUMMARY_ACTIONS[code]}")
    return ["", "摄取问题：", *lines] if lines else []


def _blocked_adapter_summary_lines(result):
    runner = result.get("runner")
    if result.get("mode") != "execute" or not isinstance(runner, dict) or runner.get("status") != "blocked":
        return []
    adapters, not_run = runner.get("adapters"), runner.get("not_run")
    if not isinstance(adapters, list) or not isinstance(not_run, list):
        return []
    labels = {"oidc": "OIDC", "workspace": "同源工作区", "backup": "备份恢复"}
    states = {"completed": "已完成适配器检查", "failed": "执行失败", "not_run": "尚未执行"}
    rows = {}
    for adapter in adapters:
        if not isinstance(adapter, dict):
            return []
        kind, status = adapter.get("kind"), adapter.get("status")
        if (not isinstance(kind, str) or kind not in labels or kind in rows
                or status not in ("completed", "failed")):
            return []
        rows[kind] = status
    for kind in not_run:
        if not isinstance(kind, str) or kind not in labels or kind in rows:
            return []
        rows[kind] = "not_run"
    if not rows:
        return []
    lines = ["", "本次适配器执行记录", ""]
    lines.extend(f"- {label} · {states[rows[kind]]}" for kind, label in labels.items() if kind in rows)
    for adapter in adapters:
        if adapter["status"] != "failed":
            continue
        kind, diagnostic = adapter["kind"], adapter.get("diagnostics")
        failures, skipped = adapter_failure_checks(kind, diagnostic)
        for check, action in failures:
            if kind == "oidc" and check == "logout":
                step = diagnostic.get("logout_failure_step")
                logout_action = oidc_logout_action(step)
                if logout_action:
                    lines.append(f"- OIDC 退出排查（`{step}`）：{logout_action}")
                    continue
            lines.append(f"- {labels[kind]} · `{check}` 检查失败：{action}")
        if skipped:
            lines.append(f"- {labels[kind]} · 未运行的检查：" + "、".join(f"`{key}`" for key in skipped))
    if runner.get("reason_code") == "intake_verification_failed":
        lines.append("适配器输出未通过整批摄取核验。请先核对已有原件和签名配置。")
    if rows.get("backup") == "failed":
        backup = next(adapter for adapter in adapters if adapter["kind"] == "backup")
        if backup.get("reason_code") == "adapter_migration_head_mismatch":
            lines.append("- 备份恢复验收未接收（`adapter_migration_head_mismatch`）："
                         "请客户数据库负责人和发布负责人核对恢复库实际迁移版本与本批批准的部署版本。"
                         "不要修改报告或手动标记迁移版本来补齐证据。")
        lines.append("重试备份前，请核对受控环境中的恢复进程和上次目标状态。再次恢复需确认新的空目标并取得本次授权。")
    return lines


def _write_check_summary(result, path):
    if not path:
        return
    configuration = result.get("configuration")
    lines = ["## 客户证据验收", ""]
    if configuration:
        failed = [check for check in configuration["checks"] if check["status"] == "failed"]
        pending = [check for check in configuration["checks"] if check["status"] == "not_configured"]
        if result.get("mode") == "execute":
            lines.append("执行在配置预检阶段阻断。适配器和客户环境探针未运行，证据禁止上传。")
        else:
            lines.append("本次仅检查配置。适配器和客户环境探针未运行。")
            if not configuration.get("scope_hash"):
                lines.append("本次未绑定批准范围。以下事项仅供本次运行排障，请勿计入发布批次；修正后重新预检。")
        if not failed:
            lines.append("静态配置检查通过；实际依赖验收和执行授权尚未验证。")
        for entries, heading in (
            (failed, "阻断项：修复后重新预检。"),
            (pending, "执行前待确认项：不阻断静态预检。"),
        ):
            if entries:
                lines += ["", heading, ""]
                for check in entries:
                    key = escape(check["key"])
                    code = escape(check["reason_code"])
                    lines.append(f"- `{key}`（`{code}`）{escape(check['action'])}")
    elif result["status"] == "blocked":
        lines.append("客户证据上传已阻断。")
        if result.get("failure_stage") == "upload_review":
            lines.append("运行器已返回执行完成；本次阻断发生在上传前复核，不能作为客户验收或发布依据。")
        code = result.get("reason_code")
        if code in _CHECK_SUMMARY_ACTIONS:
            lines.append(f"`{code}` {_CHECK_SUMMARY_ACTIONS[code]}")
        else:
            lines.append("请查看执行步骤日志中的诊断。")
        lines.extend(_blocked_adapter_summary_lines(result))
        lines.extend(_intake_summary_lines(result))
        if result.get("failure_stage") == "upload_review":
            lines.append("先保留并核对本次原件，再决定是否重跑。涉及备份时，先核对恢复进程及目标状态；再次恢复须确认新的空目标并取得本次授权。")
        if result.get("adapters_executed") is None:
            lines.append("适配器执行状态未知。重试前请确认原运行状态和备份恢复目标。")
    else:
        lines.append("客户证据已通过来源工作流的上传前检查，等待固定来源接收和独立复核。")
    handoff = render_runner_diagnostic(result) if configuration and result.get("mode") == "check" else ""
    try:
        with Path(path).open("a", encoding="utf-8") as summary:
            summary.write("\n".join(lines) + "\n" + handoff)
    except OSError:
        # The step log still has the result and the evidence contract still
        # determines the exit code and upload eligibility.
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(description="受保护的客户证据来源 CI；检查默认不执行，上传不代表发布批准")
    parser.add_argument("--upload-request", action="store_true")
    parser.add_argument("--request-output", type=Path, help="upload-request 模式的新建候选接收请求 JSON")
    parser.add_argument("--github-output", type=Path)
    parser.add_argument("--static-report", type=Path, help="check 模式的新建脱敏交接 JSON")
    args = parser.parse_args(argv)
    result = None

    def failure_execution_context():
        mode = "upload-request" if args.upload_request else os.environ.get("CUSTOMER_CI_MODE")
        # An exception can occur after a restore or during upload validation.
        # Without a returned result, execute mode cannot prove non-execution.
        executed = result.get("adapters_executed") if result is not None else (False if mode in ("check", "upload-request") else None)
        return {"mode": mode if mode in ("check", "execute", "upload-request") else None,
                "adapters_executed": executed}

    try:
        _require(args.static_report is None or (not args.upload_request and os.environ.get("CUSTOMER_CI_MODE") == "check"),
                 "static_report_check_only")
        _require(args.request_output is None or args.upload_request, "request_output_upload_request_only")
        if args.upload_request:
            request = upload_request(os.environ)
            if args.request_output is not None:
                with args.request_output.open("x", encoding="utf-8") as request_file:
                    request_file.write(json.dumps(request, indent=2) + "\n")
            result = {"status": "candidate", "mode": "upload-request", "adapters_executed": False,
                      "safe_for_upload": False, "request": request, "source_run_success_verified": False,
                      "release_authorized": False,
                      "note": "等待来源工作流全部成功结束，再由接收器核对 API、批准 workflow ID 与 ZIP digest。"}
            summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
            if summary_path:
                with Path(summary_path).open("a", encoding="utf-8") as summary:
                    summary.write("候选接收请求：等待本工作流成功结束后使用；不代表发布批准。\n\n```json\n" + json.dumps(request, indent=2) + "\n```\n")
        else:
            result = run_ci(Path(__file__).resolve().parents[2])
        static_report_ready = False
        if args.static_report is not None:
            portable = project_static_runner_report(result)
            with args.static_report.open("x", encoding="utf-8") as report_file:
                json.dump(portable, report_file, ensure_ascii=False, indent=2)
                report_file.write("\n")
            _require(verify_artifacts({"runner-static-check": args.static_report})["status"] == "passed",
                     "static_report_safety_failed")
            static_report_ready = True
        if args.github_output:
            with args.github_output.open("a", encoding="utf-8") as output:
                output.write("safe_for_upload=" + ("true" if result.get("safe_for_upload") else "false") + "\n"
                             + ("static_report_ready=true\n" if static_report_ready else ""))
        code = 0 if result["status"] in ("configured", "completed", "candidate") else 1
    except UploadReviewError as exc:
        result = {"status": "blocked", "mode": "execute", "adapters_executed": True,
                  "failure_stage": "upload_review", "reason_code": str(exc),
                  "safe_for_upload": False, "release_authorized": False, "deployment_performed": False}
        code = 2
    except CIError as exc:
        result = {"status": "blocked", **failure_execution_context(), "reason_code": str(exc),
                  "safe_for_upload": False, "release_authorized": False}
        code = 2
    except (OSError, ValueError, TypeError, RuntimeError):
        # Never copy config values, file paths, commands or server bodies.
        result = {"status": "blocked", **failure_execution_context(),
                  "reason_code": "customer_ci_configuration_or_io_invalid",
                  "safe_for_upload": False, "release_authorized": False,
                  "action": "核对受控配置路径、工作流范围、签名信任和恢复授权。使用 check 模式定位配置缺项。"}
        code = 2
    if not args.upload_request:
        _write_check_summary(result, os.environ.get("GITHUB_STEP_SUMMARY"))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
