"""Run customer-controlled evidence adapters, then intake their fresh outputs.

Adapters are trusted programs supplied by the customer, not a sandbox or built-in
OIDC/restore implementation. Only an actual zero exit plus valid output can reach
intake. This entry point never creates an execution receipt or release approval.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
from typing import Any
from urllib.parse import urlsplit

from backend.evidence_signing_trust import load_trust_directory, verify_trusted_evidence_key
from scripts.customer_execution_receipt import normalize_deployment_identity
from scripts.evidence_envelope import build_envelope, canonical_json, payload_hash, read_evidence_json
from scripts.intake_customer_evidence import AtomicPublicationError, INPUT_FILES, REQUIRED_BY_TARGET, _publish_directory_exclusive, intake_customer_evidence, intake_diagnostics, validate_intake_manifest
from scripts.validate_customer_evidence import EXECUTION_FIELDS, project_customer_payload, validate_customer_payload
from scripts.verify_release_artifact_safety import verify_artifacts
from scripts.smoke_running_workspace import _local_or_ambiguous_host, _safe_target
from scripts.customer_oidc_setup import _origin, inspect_oidc_setup, is_builtin_oidc, read_browser_config_snapshot
from scripts.customer_postgres_backup_setup import inspect_backup_setup


CONFIG_VERSION = "customer-evidence-runner-config-v1"
RUN_VERSION = "customer-evidence-run-v1"
_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_MAX_PAYLOAD_BYTES = 2 * 1024 * 1024
_WORKSPACE_ORIGIN_ACTION = "内置工作区探针须使用浏览器 app_url 同一 HTTPS 主机和端口的 /api/v1；核对本次发布的两个配置入口。"


class WorkspaceOriginMismatch(ValueError):
    pass


class RunnerSetupBlocked(ValueError):
    def __init__(self, diagnostic: dict) -> None:
        super().__init__("runner_adapter_setup_blocked")
        self.diagnostic = diagnostic


_RUNNER_ONLY = {"EVIDENCE_ED25519_PRIVATE_KEY", "GH_TOKEN", "GITHUB_TOKEN"}
_ADAPTER_ENV = {
    "oidc": {
        "CUSTOMER_OIDC_ADAPTER_CREDENTIAL",
        *(f"CUSTOMER_OIDC_{account}_{field}" for account in ("OPERATOR", "LIMITED", "OTHER")
          for field in ("USER", "PASSWORD")),
    },
    "workspace": {"RISK_PLATFORM_SMOKE_TOKEN"},
    "backup": {
        "CUSTOMER_BACKUP_ADAPTER_CREDENTIAL", "CUSTOMER_BACKUP_SOURCE_URL",
        "CUSTOMER_BACKUP_RESTORE_URL", "CUSTOMER_BACKUP_RESTORE_AUTHORIZED",
    },
}


_CREDENTIAL_RESERVED = _RUNNER_ONLY | {
    "EVIDENCE_SIGNING_KEY_ID", "CUSTOMER_EXECUTION_ID", "CUSTOMER_EVIDENCE_TARGET",
    "CUSTOMER_EVIDENCE_TENANT_ID", "CUSTOMER_RELEASE_BATCH_ID", "CUSTOMER_RELEASE_COMMIT_SHA",
    "CUSTOMER_DEPLOYMENT_IMAGE_DIGEST", "CUSTOMER_DEPLOYMENT_COMMIT_SHA", "CUSTOMER_DEPLOYMENT_MIGRATION_HEAD",
    "CUSTOMER_EVIDENCE_OUTPUT", "CUSTOMER_OIDC_BROWSER_CONFIG", "CUSTOMER_POSTGRES_BACKUP_CONFIG",
}


def _browser_credential_refs(browser: dict | None) -> set[str]:
    accounts = browser.get("accounts") if isinstance(browser, dict) else None
    return {
        name for account in accounts.values() if isinstance(account, dict)
        for key in ("username_env", "password_env") if isinstance(name := account.get(key), str)
    } if isinstance(accounts, dict) else set()


def _builtin_workspace(config):
    adapters = config.get("adapters") if isinstance(config, dict) else None
    adapter = adapters.get("workspace") if isinstance(adapters, dict) else None
    argv = adapter.get("argv") if isinstance(adapter, dict) else None
    return isinstance(argv, list) and any(
        isinstance(arg, str) and (arg == "scripts.customer_workspace_adapter" or Path(arg).name == "customer_workspace_adapter.py")
        for arg in argv[1:]
    )


def _workspace_origin_matches(browser_config, env):
    value = browser_config.get("app_url") if isinstance(browser_config, dict) else None
    app = _origin(value, root=True)
    api = _safe_target(env.get("CUSTOMER_WORKSPACE_BASE_URL", ""))
    # The workspace transport strips a trailing DNS dot; Chrome keeps it in
    # the origin, so do not treat a dotted browser host as the same origin.
    return bool(app and not urlsplit(value).hostname.endswith(".") and api == ("https", *app, "/api/v1"))


def runner_config_hash(config: dict[str, Any]) -> str:
    """Hash the validated runner scope without exporting adapter arguments.

    The digest binds the exact adapter configuration used for an execution,
    while the handoff contains only the digest and never command arguments or
    environment values.
    """
    return hashlib.sha256(canonical_json(config).encode("utf-8")).hexdigest()


def runner_summary_hash(summary: dict[str, Any]) -> str:
    """Return the self-hash for a published, redacted runner summary."""
    return hashlib.sha256(
        canonical_json({key: value for key, value in summary.items() if key != "summary_hash"}).encode("utf-8")
    ).hexdigest()


def _summary_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def verify_runner_summary(
    summary: Any,
    *,
    expected_target: str,
    expected_tenant_id: str,
    expected_release_batch_id: str,
    expected_commit_sha: str,
    expected_manifest_hash: str | None = None,
    expected_manifest_generated_at: str | None = None,
    expected_execution_id: str | None = None,
    expected_adapter_kinds: set[str] | frozenset[str] | None = None,
) -> tuple[bool, list[str]]:
    """Verify the redacted runner handoff when transported with an artifact."""
    failures: list[str] = []
    if not isinstance(summary, dict) or summary.get("run_version") != RUN_VERSION:
        return False, ["runner summary 版本不受支持"]
    declared_hash = summary.get("summary_hash")
    if not isinstance(declared_hash, str) or declared_hash != runner_summary_hash(summary):
        failures.append("runner summary 哈希不匹配")
    if summary.get("target") != expected_target:
        failures.append("runner summary target 与发布目标不一致")
    if summary.get("tenant_id") != expected_tenant_id:
        failures.append("runner summary tenant_id 与当前租户不一致")
    if summary.get("release_batch_id") != expected_release_batch_id:
        failures.append("runner summary release_batch_id 与当前发布批次不一致")
    if summary.get("commit_sha") != expected_commit_sha:
        failures.append("runner summary commit_sha 与当前提交不一致")
    started_at = _summary_timestamp(summary.get("started_at"))
    finished_at = _summary_timestamp(summary.get("finished_at"))
    if started_at is None:
        failures.append("runner summary started_at 无效")
    if finished_at is None:
        failures.append("runner summary finished_at 无效")
    if started_at is not None and finished_at is not None and finished_at < started_at:
        failures.append("runner summary finished_at 早于 started_at")
    manifest_generated_at = _summary_timestamp(expected_manifest_generated_at)
    if expected_manifest_generated_at is not None and manifest_generated_at is None:
        failures.append("intake manifest generated_at 无效")
    if manifest_generated_at is not None:
        drift = timedelta(minutes=5)
        if started_at is not None and started_at > manifest_generated_at + drift:
            failures.append("runner summary started_at 晚于 intake manifest")
        if finished_at is not None and finished_at < manifest_generated_at - drift:
            failures.append("runner summary finished_at 早于 intake manifest")
    execution_id = summary.get("execution_id")
    if not isinstance(execution_id, str) or not _REFERENCE.fullmatch(execution_id):
        failures.append("runner summary execution_id 无效")
    elif expected_execution_id is not None and execution_id != expected_execution_id:
        failures.append("runner summary execution_id 与来源 run/attempt 不一致")
    config_digest = summary.get("config_hash")
    if not isinstance(config_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", config_digest):
        failures.append("runner summary config_hash 无效")
    if summary.get("release_authorized") is not False:
        failures.append("runner summary 不得声明 release_authorized=true")
    if summary.get("status") != "completed":
        failures.append("runner summary status 必须为 completed")
    if expected_manifest_hash is not None and summary.get("intake_manifest_hash") != expected_manifest_hash:
        failures.append("runner summary intake_manifest_hash 与 intake manifest 不一致")
    adapters = summary.get("adapters")
    adapter_kinds: list[str] = []
    if isinstance(adapters, list):
        adapter_kinds = [
            item["kind"] for item in adapters
            if isinstance(item, dict) and isinstance(item.get("kind"), str)
        ]
    if not isinstance(adapters, list) or not adapters or any(
        not isinstance(item, dict)
        or item.get("status") != "completed"
        or not isinstance(item.get("kind"), str)
        or not _REFERENCE.fullmatch(item.get("kind", ""))
        or item.get("kind") not in INPUT_FILES
        for item in adapters
    ):
        failures.append("runner summary adapters 必须全部 completed")
    if len(adapter_kinds) != len(set(adapter_kinds)):
        failures.append("runner summary adapters 不得重复")
    if expected_adapter_kinds is not None and set(adapter_kinds) != set(expected_adapter_kinds):
        failures.append("runner summary adapters 集合与当前配置不一致")
    if "adapter_config_hashes" in summary:
        inputs = summary["adapter_config_hashes"]
        if (not isinstance(inputs, dict) or not inputs
                or any(kind not in {"oidc", "backup"} or kind not in adapter_kinds
                       or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                       for kind, digest in inputs.items())):
            failures.append("runner summary adapter_config_hashes 无效")
    if summary.get("not_run") != []:
        failures.append("runner summary 不得包含未执行 adapter")
    return not failures, failures


def _setup_check(key: str, valid: bool, action: str, *, required: bool = True) -> dict:
    return {"key": key, "status": "passed" if valid else "failed" if required else "not_configured",
            "required": required, "reason_code": None if valid else key + "_invalid_or_missing",
            "action": None if valid else action}


def _config_checks(config: Any) -> list[dict]:
    """One config contract for execution and value-free setup diagnostics."""
    if not isinstance(config, dict):
        return [_setup_check("config_object", False, "使用当前 runner JSON 模板并替换占位值。")]
    checks = [_setup_check("config_version", config.get("config_version") == CONFIG_VERSION, "使用 customer-evidence-runner-config-v1。"),
              _setup_check("config_fields", not set(config) - {"config_version", "target", "tenant_id", "release_batch_id", "execution_id", "source", "commit_sha", "deployment_identity", "adapters"}, "删除模板之外的配置字段；凭据通过环境注入。")]
    target = config.get("target")
    target_valid = isinstance(target, str) and target in REQUIRED_BY_TARGET
    checks.append(_setup_check("target", target_valid, "target 使用 pilot 或 production。"))
    for field in ("tenant_id", "release_batch_id", "execution_id", "source", "commit_sha"):
        checks.append(_setup_check(field, isinstance(config.get(field), str) and bool(_REFERENCE.fullmatch(config[field])),
                                   "填写真实的安全引用并替换尖括号占位值；不要填写凭据。"))
    identity = config.get("deployment_identity")
    if identity is not None or target == "production":
        normalized, failures = normalize_deployment_identity(identity)
        checks.append(_setup_check("deployment_identity", not failures and normalized is not None,
                                   "固定实际 image digest、commit 和 migration head；生产三项均必需。"))
        if normalized is not None:
            checks.append(_setup_check("deployment_commit", normalized["commit_sha"] == config.get("commit_sha"),
                                       "使 tested commit 与部署身份 commit 一致，不改写旧证据。"))
    adapters = config.get("adapters")
    adapters_valid = isinstance(adapters, dict) and not set(adapters) - set(INPUT_FILES)
    checks.append(_setup_check("adapters", adapters_valid, "adapters 仅配置 oidc、workspace、backup。"))
    if not isinstance(adapters, dict):
        adapters = {}
    if target_valid:
        for kind in sorted(REQUIRED_BY_TARGET[target]):
            checks.append(_setup_check(kind + "_adapter", kind in adapters, "配置客户实际适配程序；不可用成功模板代替执行。"))
    for kind in sorted(set(adapters) & set(INPUT_FILES)):
        adapter = adapters[kind]
        valid = isinstance(adapter, dict) and not set(adapter) - {"argv", "timeout_seconds"}
        checks.append(_setup_check(kind + "_adapter_fields", valid, "适配配置仅允许 argv 数组和 timeout_seconds。"))
        if not isinstance(adapter, dict):
            continue
        argv = adapter.get("argv")
        valid = isinstance(argv, list) and 1 <= len(argv) <= 64 and all(
            isinstance(arg, str) and arg and "\x00" not in arg and len(arg) <= 8192 for arg in argv)
        checks.append(_setup_check(kind + "_argv", bool(valid), "argv 使用非空参数数组；runner 不执行 shell 字符串。"))
        timeout = adapter.get("timeout_seconds", 300)
        checks.append(_setup_check(kind + "_timeout", type(timeout) is int and 1 <= timeout <= 3600, "timeout_seconds 使用1至3600整数。"))
    return checks


def validate_config(config: Any) -> dict[str, Any]:
    failures = [item["key"] for item in _config_checks(config) if item["status"] == "failed"]
    if failures:
        raise ValueError("runner 配置无效：" + ",".join(failures))
    # Canonical copy: caller mutation cannot change what is run after validation.
    return json.loads(json.dumps(config))


def _signing_setup(target: str | None, env: dict[str, str], directory_path: Path | None, expected_hash: str | None) -> tuple[list[dict], dict | None]:
    checks = []
    private, key_id = env.get("EVIDENCE_ED25519_PRIVATE_KEY"), env.get("EVIDENCE_SIGNING_KEY_ID")
    required = target == "production" or bool(private or key_id or directory_path or expected_hash)
    checks.append(_setup_check("signing_material", bool(private and key_id), "从受控 secret store 同时注入 EVIDENCE_ED25519_PRIVATE_KEY 和 EVIDENCE_SIGNING_KEY_ID。", required=required))
    directory_required = target == "production" or bool(directory_path or expected_hash)
    checks.append(_setup_check("trust_directory", directory_path is not None, "提供受控公钥目录；不从待验收包自取信任根。", required=directory_required))
    checks.append(_setup_check("trust_anchor", bool(expected_hash), "通过独立批准渠道取得目录 SHA-256，并传入 --expected-trust-directory-hash。", required=target == "production"))
    directory = None
    if directory_path is not None:
        try:
            directory = load_trust_directory(directory_path, expected_hash)
            valid = True
        except (OSError, ValueError, TypeError, RecursionError):
            valid = False
        checks.append(_setup_check("trust_directory_content", valid, "核对目录结构、目录 hash 与独立锚点；不要重新封 hash 规避不匹配。"))
    if private and key_id:
        try:
            probe = build_envelope({}, source="runner-setup", commit_sha="runner-setup", signing_private_key=private, signing_key_id=key_id)
        except (TypeError, ValueError, RuntimeError):
            probe = None
        checks.append(_setup_check("signing_key", probe is not None, "核对 Ed25519 私钥编码和 key ID；不要把密钥写入诊断或配置文件。"))
        if directory is not None and probe is not None:
            trusted = verify_trusted_evidence_key(directory, probe["signature"])["verified"]
            checks.append(_setup_check("signing_trust", trusted, "核对 key ID、公钥、有效期和撤销状态，使用独立批准的有效签发密钥。"))
    return checks, directory


def inspect_runner_setup(config: Any, *, env: dict[str, str] | None = None,
                         trust_directory_path: Path | None = None, expected_trust_directory_hash: str | None = None) -> dict:
    """Offline checks only: never spawn adapters, import customer modules or probe."""
    environment = dict(os.environ if env is None else env)
    checks = _config_checks(config)
    target = config.get("target") if isinstance(config, dict) and isinstance(config.get("target"), str) else None
    signing, _ = _signing_setup(target, environment, trust_directory_path, expected_trust_directory_hash)
    checks.extend(signing)
    checks.extend(_adapter_setup_checks(config, environment))
    return _setup_diagnostic(checks)


def _adapter_setup_checks(
    config: Any, environment: dict[str, str], *, check_origin: bool = True,
    execution_snapshot: dict[str, bytes] | None = None, browser_snapshot=None,
    credential_scopes: dict[str, set[str]] | None = None,
) -> list[dict]:
    checks: list[dict] = []
    adapters = config.get("adapters") if isinstance(config, dict) else None
    for kind in ("oidc", "workspace", "backup"):
        adapter = adapters.get(kind) if isinstance(adapters, dict) else None
        argv = adapter.get("argv") if isinstance(adapter, dict) else None
        if not isinstance(argv, list) or not argv or any(not isinstance(arg, str) or not arg or "\x00" in arg for arg in argv):
            continue
        command = argv[0]
        if os.sep in command:
            executable = command if Path(command).is_absolute() else None
        else:
            executable = shutil.which(command, path=environment.get("PATH", os.defpath))
        valid = bool(executable and Path(executable).is_absolute() and Path(executable).is_file() and os.access(executable, os.X_OK))
        checks.append(_setup_check(kind + "_executable", valid, "安装适配工具，使用可执行绝对路径或稳定的绝对 PATH；每个适配程序在全新工作目录运行。"))
        if len(argv) > 1 and not argv[1].startswith("-") and argv[1].endswith(".py"):
            script = Path(argv[1])
            checks.append(_setup_check(kind + "_script", script.is_absolute() and script.is_file(), "Python 脚本使用存在的绝对路径；相对项目目录的脚本在新工作目录不可用。"))
        if kind == "workspace" and _builtin_workspace(config):
            checks.append(_setup_check("workspace_invocation", len(argv) == 3 and argv[1:] == ["-m", "scripts.customer_workspace_adapter"],
                                       "内置工作区入口使用 [解释器, -m, scripts.customer_workspace_adapter]，不附加-c、脚本直调或其他参数；自定义适配程序按客户合同维护。"))
            locations = environment.get("PYTHONPATH", "").split(os.pathsep)
            available = any(location and Path(location).is_absolute() and (Path(location) / "scripts/customer_workspace_adapter.py").is_file() for location in locations)
            checks.append(_setup_check("workspace_module_path", available, "将项目根目录的绝对路径加入 PYTHONPATH，并使用装有项目依赖的解释器；静态检查不运行解释器。"))
            url = _safe_target(environment.get("CUSTOMER_WORKSPACE_BASE_URL", ""))
            checks.append(_setup_check("workspace_endpoint", bool(url and url[0] == "https" and not _local_or_ambiguous_host(url[1])), "配置 CUSTOMER_WORKSPACE_BASE_URL 为客户非本机 HTTPS /api/v1 地址，无凭据、query或fragment。"))
            checks.append(_setup_check("workspace_credential", bool(environment.get("RISK_PLATFORM_SMOKE_TOKEN", "").strip()), "由受控环境注入受限 RISK_PLATFORM_SMOKE_TOKEN；不写入命令参数或配置。"))
    if browser_snapshot is None and is_builtin_oidc(config):
        browser_snapshot = read_browser_config_snapshot(environment)
    checks.extend(inspect_oidc_setup(config, environment, _setup_check, browser_snapshot=browser_snapshot))
    if check_origin and is_builtin_oidc(config) and _builtin_workspace(config):
        checks.append(_setup_check("oidc_workspace_origin", _workspace_origin_matches(browser_snapshot[0], environment),
                                   _WORKSPACE_ORIGIN_ACTION))
    backup_refs: set[str] = set()
    checks.extend(inspect_backup_setup(
        config, environment, _setup_check, execution_snapshot=execution_snapshot, credential_refs=backup_refs,
    ))
    browser_refs = _browser_credential_refs(browser_snapshot[0] if browser_snapshot is not None else None)
    scopes = {kind: set(keys) for kind, keys in _ADAPTER_ENV.items()}
    scopes["oidc"].update(browser_refs)
    scopes["backup"].update(backup_refs)
    scoped_keys = set().union(*scopes.values())
    valid_scope = (not scoped_keys & _CREDENTIAL_RESERVED
                   and not (browser_refs | backup_refs) & {"CUSTOMER_BACKUP_RESTORE_AUTHORIZED"}
                   and len(scoped_keys) == sum(map(len, scopes.values())))
    if browser_refs or backup_refs:
        checks.append(_setup_check(
            "adapter_credential_scope", valid_scope,
            "为 OIDC、工作区和备份分别配置专用凭据，不复用其他适配器变量、执行上下文或工作流令牌。",
        ))
    if credential_scopes is not None and valid_scope:
        credential_scopes.update(scopes)
    return checks


def _setup_diagnostic(checks: list[dict]) -> dict:
    failed = [item["key"] for item in checks if item["status"] == "failed"]
    return {"purpose": "runner_configuration_diagnostic", "status": "blocked" if failed else "configured",
            "failed": failed, "checks": checks, "release_authorized": False, "adapters_executed": False,
            "external_checks_performed": False, "note": "仅检查本机配置和文件可用性；不运行适配程序、不连接网络、不证明 OIDC/备份/客户验收通过。"}


def _write(path: Path, value: dict[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


_FAILURE_ACTIONS = {
    "adapter_start_failed": "先运行 --check-config 核对解释器、可执行文件和路径；确认工具在客户 runner 上可用。",
    "adapter_interrupted": "适配执行已中断；先核对客户进程与受控日志，保留本次阻断摘要，再使用新的执行编号和目录重试。",
    "adapter_timeout": "在客户受控日志中核对超时阶段、依赖连通性和工具退出；排除挂起后使用新的执行编号重试。",
    "adapter_nonzero_exit": "查看客户受控适配程序日志；先修复失败项，再使用新的执行编号和目录重试。",
    "adapter_processes_remain": "适配程序必须等待同一进程组的子进程退出；核对客户工具生命周期后使用新的执行编号重试。",
    "adapter_process_cleanup_failed": "无法确认或终止适配程序残留进程；停止后续操作，由客户运维检查进程与输出目录。",
    "adapter_output_missing_or_unsafe": "适配程序须向 CUSTOMER_EVIDENCE_OUTPUT 写入当前唯一普通文件，不能复用旧文件或符号链接。",
    "adapter_output_too_large": "仅输出脱敏合同字段；单份 payload 不超过2MiB，日志和业务明细留在客户日志系统。",
    "adapter_output_unreadable": "输出 UTF-8 JSON 对象；不要把日志或命令文本写入 payload。",
    "adapter_payload_invalid": "按目标、租户及对应 evidence 合同核对必需字段和检查结果；退出码0不能替代检查通过。",
    "adapter_execution_id_mismatch": "OIDC test_run_id 与备份 execution_id 必须来自当前 CUSTOMER_EXECUTION_ID。若备份已启动，先核对原运行和恢复目标，再安排新执行。",
    "adapter_migration_head_mismatch": "核对实际备份恢复目标及迁移版本与固定部署身份，不修改 payload 冒充匹配。",
    "adapter_observation_time_invalid": "使用本次真实 workspace probe 的观察时间，核对时钟；不能刷新旧材料时间续期。",
    "intake_verification_failed": "核对本次封套签名、信任目录、租户、批次、版本和 payload hash；保留失败记录并重新执行。",
    "handoff_safety_failed": "移除日志、业务明细、凭据及机器路径，只交付允许的脱敏证据字段。",
}
_WORKSPACE_ACTIONS = {
    "transport": "核对客户 HTTPS 同源代理和 /api/v1 路径，pilot/production 不使用本机地址。",
    "health": "检查客户 API 健康状态、代理路由和 TLS 连通性。",
    "auth": "核对短期令牌、OIDC 受众、租户和 client 权限；不要将令牌放入诊断。",
    "runtime": "核对 OIDC、目标环境、PostgreSQL、迁移 head 以及当前租户/client 的运行时状态。",
    "counterparties": "确认当前租户已有客商并具有读取权限，不使用其他租户的数据补齐。",
    "decision_contract": "确认当前租户已发布可用模型与管线，并允许读取 Decision contract。",
}
_BACKUP_ACTIONS = {
    "backup_created": "核对批准身份、源库与空目标身份、工具及附件可读性；不要清空已有目标或改写旧尝试。",
    "checksum_verified": "检查本次归档和附件是否完整，保留失败材料，不重写校验值掩盖损坏。",
    "restore_completed": "核对隔离目标、恢复事务、数据库内容及附件恢复；失败目标保留并分配新的空目标重试。",
    "migration_head_verified": "核对恢复库结构和当前固定migration head；不要自动upgrade或stamp补成通过。",
    "decision_smoke": "核对恢复后的固定输入/模型/管线与预期决策，完整客户API验收仍按原流程执行。",
}
_OIDC_ACTIONS = {
    "login": "核对客户issuer discovery、浏览器依赖、登录表单和测试账号；凭据及原始响应只留在客户受控环境。",
    "pkce_callback": "核对批准的redirect URI、PKCE回调和平台OIDC配置，不绕过state或nonce校验。",
    "token_refresh": "核对测试账号刷新权限、实际令牌期限与刷新等待窗口；不要复制旧令牌或修改成功标记。",
    "logout": "核对issuer退出端点、退出回调和本地会话清理；浏览器进程停止不证明身份提供方会话已注销。",
    "role_matrix": "核对三个测试账号的实际角色与最小权限配置，不扩大权限来掩盖拒绝访问检查失败。",
    "tenant_isolation": "核对测试账号租户、平台租户解析与跨租户拒绝；修复隔离后使用新执行编号重新验收。",
}
_ADAPTER_CHECK_ACTIONS = {"oidc": _OIDC_ACTIONS, "workspace": _WORKSPACE_ACTIONS, "backup": _BACKUP_ACTIONS}


def adapter_failure_checks(kind: str, diagnostics: object) -> tuple[list[tuple[str, str]], list[str]]:
    """Return fixed actions and known skipped checks without trusting diagnostic text."""
    if not isinstance(diagnostics, dict):
        return [], []
    actions = _ADAPTER_CHECK_ACTIONS.get(kind, {})
    failed = diagnostics.get("failed_checks")
    not_run = diagnostics.get("not_run_checks")
    failures = [(key, action) for key, action in actions.items() if isinstance(failed, list) and key in failed]
    skipped = [key for key in actions if isinstance(not_run, list) and key in not_run
               and not (isinstance(failed, list) and key in failed)]
    return failures, skipped


_OIDC_LOGOUT_ACTIONS = {
    "provider_response": "由客户身份管理员核对本次退出请求在 IdP 的拒绝记录、退出端点与客户端配置；请勿导出原始响应或凭据。",
    "return_to_app": "由客户身份管理员与平台接入负责人核对已登记的退出回调地址及反向代理路由，确认浏览器实际返回平台。",
    "provider_callback": "由客户身份管理员与平台接入负责人核对 IdP 是否实际请求平台退出回调，以及平台是否正确处理回调。",
    "login_button": "由平台接入负责人核对退出后是否显示机构账号登录入口，以及会话状态是否已刷新。",
    "local_session": "由平台接入负责人核对退出后浏览器的本地会话是否清除；无需导出会话数据。",
    "anonymous_request": "由平台 API 负责人核对退出后不带凭据的同源身份请求是否返回 401。",
}


def oidc_logout_action(step: object) -> str | None:
    """Return fixed guidance for a known browser failure step."""
    return _OIDC_LOGOUT_ACTIONS.get(step) if isinstance(step, str) else None


def _failure_checks(path: Path, config: dict, schema: str, actions: dict, *, check_target=False, kind_with_execution: str | None = None) -> dict | None:
    """Project known check states only; never copy adapter text or responses."""
    if path.is_symlink() or not path.is_file():
        return None
    try:
        with path.open("rb") as source:
            raw = source.read(_MAX_PAYLOAD_BYTES + 1)
        if len(raw) > _MAX_PAYLOAD_BYTES:
            return None
        payload = read_evidence_json(raw)
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(payload, dict) or "evidence_scope" in payload or payload.get("schema_version") != schema or payload.get("passed") is not False:
        return None
    if payload.get("tenant_id") != config["tenant_id"] or (check_target and payload.get("target") != config["target"]) or not isinstance(payload.get("checks"), dict):
        return None
    if kind_with_execution and payload.get(EXECUTION_FIELDS[kind_with_execution]) != config["execution_id"]:
        return None
    failed = [key for key in actions if payload["checks"].get(key) == "failed"]
    not_run = [key for key in actions if payload["checks"].get(key) == "not_run"]
    if not failed:
        return None
    guidance = [{"check": key, "action": actions[key]} for key in failed]
    result = {"failed_checks": failed, "not_run_checks": not_run, "actions": guidance}
    if (kind_with_execution == "oidc" and "logout" in failed
            and payload.get("reason_code") == "oidc_browser_logout_failed"):
        step = payload.get("logout_failure_step")
        action = oidc_logout_action(step)
        if action:
            result["logout_failure_step"] = step
            next(row for row in guidance if row["check"] == "logout")["action"] = action
    return result


def _workspace_failure(path: Path, config: dict) -> dict | None:
    return _failure_checks(path, config, "running-workspace-smoke-v1", _WORKSPACE_ACTIONS, check_target=True)


def _run_adapter(adapter: dict[str, Any], *, cwd: Path, env: dict[str, str]) -> dict[str, Any]:
    process = None
    try:
        process = subprocess.Popen(
            adapter["argv"], cwd=cwd, env=env, shell=False,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=os.name == "posix",
        )
        code = process.wait(timeout=adapter.get("timeout_seconds", 300))
        if os.name == "posix":
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except OSError:
                return {"status": "failed", "exit_code": code, "reason_code": "adapter_process_cleanup_failed"}
            else:
                return {"status": "failed", "exit_code": code, "reason_code": "adapter_processes_remain"}
        return {"status": "completed" if code == 0 else "failed", "exit_code": code,
                "reason_code": None if code == 0 else "adapter_nonzero_exit"}
    except (subprocess.TimeoutExpired, KeyboardInterrupt) as interrupted:
        reason = "adapter_interrupted" if isinstance(interrupted, KeyboardInterrupt) else "adapter_timeout"
        if process is None:
            return {"status": "failed", "exit_code": None, "reason_code": "adapter_process_cleanup_failed"}
        if os.name == "posix":
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except OSError:
                return {"status": "failed", "exit_code": None, "reason_code": "adapter_process_cleanup_failed"}
        else:
            try:
                process.kill()
            except OSError:
                return {"status": "failed", "exit_code": None, "reason_code": "adapter_process_cleanup_failed"}
        process.wait()
        return {"status": "failed", "exit_code": process.returncode, "reason_code": reason}
    except OSError:
        # Never interpolate argv, OS messages, stdout or stderr into a handoff.
        return {"status": "failed", "exit_code": None, "reason_code": "adapter_start_failed"}


def _read_output(path: Path, *, kind: str, config: dict[str, Any], started_at: datetime) -> tuple[dict[str, Any] | None, str | None]:
    if path.is_symlink() or not path.is_file():
        return None, "adapter_output_missing_or_unsafe"
    try:
        with path.open("rb") as handle:
            raw = handle.read(_MAX_PAYLOAD_BYTES + 1)
        if len(raw) > _MAX_PAYLOAD_BYTES:
            return None, "adapter_output_too_large"
        payload = read_evidence_json(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return None, "adapter_output_unreadable"
    try:
        errors = validate_customer_payload(kind, payload, expected_tenant_id=config["tenant_id"], expected_target=config["target"])
    except (TypeError, ValueError, KeyError, RecursionError):
        return None, "adapter_payload_invalid"
    if errors:
        return None, "adapter_payload_invalid"
    if kind in EXECUTION_FIELDS and payload.get(EXECUTION_FIELDS[kind]) != config["execution_id"]:
        return None, "adapter_execution_id_mismatch"
    identity = config.get("deployment_identity")
    if kind == "backup" and identity is not None and payload["restore_observation"]["migration_head"] != identity["migration_head"]:
        return None, "adapter_migration_head_mismatch"
    if kind == "workspace":
        observed = datetime.fromisoformat(payload["observed_at"].replace("Z", "+00:00"))
        if observed < started_at - timedelta(minutes=5) or observed > datetime.now(timezone.utc) + timedelta(minutes=5):
            return None, "adapter_observation_time_invalid"
    # Only the documented summary fields cross into the handoff. Adapter logs,
    # screenshots and arbitrary extra response data stay out of the envelopes.
    return project_customer_payload(kind, payload), None


def run_customer_evidence(
    config: dict[str, Any], output_dir: Path, *,
    env: dict[str, str] | None = None,
    trust_directory_path: Path | None = None,
    expected_trust_directory_hash: str | None = None,
    workflow_run: str | None = None,
) -> dict[str, Any]:
    config = validate_config(config)
    output_dir = output_dir.absolute()
    if output_dir.exists() or output_dir.is_symlink():
        raise ValueError("runner output_dir 已存在，拒绝覆盖")
    runtime_env = dict(os.environ if env is None else env)
    browser_snapshot = read_browser_config_snapshot(runtime_env) if is_builtin_oidc(config) else None
    if browser_snapshot is not None and _builtin_workspace(config):
        if not _workspace_origin_matches(browser_snapshot[0], runtime_env):
            raise WorkspaceOriginMismatch("oidc_workspace_origin")
    signing_private_key = runtime_env.get("EVIDENCE_ED25519_PRIVATE_KEY")
    signing_key_id = runtime_env.get("EVIDENCE_SIGNING_KEY_ID")
    production = config["target"] == "production"
    signing_checks, directory = _signing_setup(config["target"], runtime_env, trust_directory_path, expected_trust_directory_hash)
    failures = [item["key"] for item in signing_checks if item["status"] == "failed"]
    if failures:
        raise ValueError("runner 签名或信任配置无效：" + ",".join(failures))
    execution_snapshot: dict[str, bytes] = {}
    scopes: dict[str, set[str]] = {}
    diagnostic = _setup_diagnostic(_adapter_setup_checks(
        config, runtime_env, check_origin=False, execution_snapshot=execution_snapshot,
        browser_snapshot=browser_snapshot, credential_scopes=scopes,
    ))
    if diagnostic["failed"]:
        raise RunnerSetupBlocked(diagnostic)
    backup_key = "CUSTOMER_POSTGRES_BACKUP_CONFIG"
    scoped_keys = set().union(*scopes.values())
    started = datetime.now(timezone.utc)
    summary: dict[str, Any] = {
        "run_version": RUN_VERSION, "target": config["target"], "tenant_id": config["tenant_id"],
        "release_batch_id": config["release_batch_id"], "execution_id": config["execution_id"],
        "commit_sha": config["commit_sha"], "started_at": started.isoformat(),
        "config_hash": runner_config_hash(config),
        "status": "blocked", "release_authorized": False, "adapters": [],
        "note": "只记录客户适配命令的执行和摄取结果；不是执行回执、数据库验收或发布批准。",
    }
    if config.get("deployment_identity") is not None:
        summary["deployment_identity"] = config["deployment_identity"]
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".customer-evidence-run-", dir=output_dir.parent) as temporary:
        staging = Path(temporary)
        handoff = staging / "handoff"
        handoff.mkdir()
        payload_dir = staging / "payloads"
        payload_dir.mkdir()
        child_env = {key: value for key, value in runtime_env.items() if key not in _RUNNER_ONLY and key not in scoped_keys}
        adapter_snapshots = {}
        if browser_snapshot is not None:
            adapter_snapshots["oidc"] = ("CUSTOMER_OIDC_BROWSER_CONFIG", "browser-config.json", browser_snapshot[1])
        if backup_key in execution_snapshot:
            adapter_snapshots["backup"] = (backup_key, "postgres-backup-config.json", execution_snapshot[backup_key])
        for key, _, _ in adapter_snapshots.values():
            child_env.pop(key, None)
        child_env.update({
            "CUSTOMER_EVIDENCE_TARGET": config["target"], "CUSTOMER_EVIDENCE_TENANT_ID": config["tenant_id"],
            "CUSTOMER_RELEASE_BATCH_ID": config["release_batch_id"], "CUSTOMER_EXECUTION_ID": config["execution_id"],
            "CUSTOMER_RELEASE_COMMIT_SHA": config["commit_sha"],
        })
        for key, value in (config.get("deployment_identity") or {}).items():
            child_env[f"CUSTOMER_DEPLOYMENT_{key.upper()}"] = value
        # Stop on first failure: never start a restore after an earlier failure.
        for kind in ("oidc", "workspace", "backup"):
            if kind not in config["adapters"]:
                continue
            work = staging / kind
            work.mkdir()
            expected_output = work / INPUT_FILES[kind]
            adapter_env = {
                **child_env, **{key: runtime_env[key] for key in scopes[kind] if key in runtime_env},
                "CUSTOMER_EVIDENCE_OUTPUT": str(expected_output),
            }
            if kind in adapter_snapshots:
                key, filename, content = adapter_snapshots[kind]
                snapshot = staging / filename
                descriptor = os.open(snapshot, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(content)
                adapter_env[key] = str(snapshot)
                summary.setdefault("adapter_config_hashes", {})[kind] = hashlib.sha256(content).hexdigest()
            result = _run_adapter(config["adapters"][kind], cwd=work, env=adapter_env)
            result["kind"] = kind
            if result["status"] == "completed":
                payload, reason = _read_output(expected_output, kind=kind, config=config, started_at=started)
                if reason:
                    result.update(status="failed", reason_code=reason)
                else:
                    _write(payload_dir / INPUT_FILES[kind], payload)
                    result["payload_hash"] = payload_hash(payload)
            summary["adapters"].append(result)
            if result["status"] != "completed":
                result["action"] = _FAILURE_ACTIONS.get(result["reason_code"])
                if kind == "oidc":
                    diagnostics = _failure_checks(expected_output, config, "oidc-e2e-evidence-v1", _OIDC_ACTIONS, kind_with_execution="oidc")
                    if diagnostics is not None:
                        result["diagnostics"] = diagnostics
                elif kind == "workspace":
                    diagnostics = _workspace_failure(expected_output, config)
                    if diagnostics is not None:
                        result["diagnostics"] = diagnostics
                elif kind == "backup":
                    # A timeout/invalid output may leave no structured backup
                    # diagnostic even though restore work already occurred.
                    result["action"] = (
                        (result.get("action") or "核对客户受控备份日志。")
                        + " 备份恢复失败不证明远端事务已回滚；先核对进程及恢复目标状态，保留失败目标和归档。"
                        "经客户确认并授权后，使用新的空恢复目标、执行编号和目录重试，不自动清空或复用原目标。"
                    )
                    diagnostics = _failure_checks(expected_output, config, "backup-restore-evidence-v1", _BACKUP_ACTIONS, kind_with_execution="backup")
                    if diagnostics is not None:
                        result["diagnostics"] = diagnostics
                break
        executed = {item["kind"] for item in summary["adapters"]}
        summary["not_run"] = sorted(set(config["adapters"]) - executed)
        complete = not summary["not_run"] and all(item["status"] == "completed" for item in summary["adapters"])
        if complete:
            evidence_dir = handoff / "evidence"
            manifest = intake_customer_evidence(
                payload_dir, evidence_dir, target=config["target"], source=config["source"], commit_sha=config["commit_sha"],
                tenant_id=config["tenant_id"], release_batch_id=config["release_batch_id"], execution_id=config["execution_id"], workflow_run=workflow_run,
                signing_private_key=signing_private_key, signing_key_id=signing_key_id, strict=production,
            )
            valid, _ = validate_intake_manifest(
                manifest, evidence_dir, target=config["target"], expected_tenant_id=config["tenant_id"],
                expected_release_batch_id=config["release_batch_id"], expected_execution_id=config["execution_id"], expected_commit_sha=config["commit_sha"],
                expected_backup_migration_head=(config.get("deployment_identity") or {}).get("migration_head"),
                trusted_directory=directory, require_trusted_signature=production,
            )
            safe = verify_artifacts({path.name: path for path in evidence_dir.glob("*.json")})["status"] == "passed"
            if valid and safe:
                summary.update(status="completed", intake_manifest_hash=manifest["manifest_hash"])
            else:
                summary["reason_code"] = "intake_verification_failed" if not valid else "handoff_safety_failed"
                summary["action"] = _FAILURE_ACTIONS[summary["reason_code"]]
                if not valid:
                    diagnostics = intake_diagnostics(manifest)
                    if diagnostics:
                        summary["intake_diagnostics"] = diagnostics
                shutil.rmtree(evidence_dir)
        summary["finished_at"] = datetime.now(timezone.utc).isoformat()
        summary["summary_hash"] = runner_summary_hash(summary)
        _write(handoff / "runner-summary.json", summary)
        # Publish only the verified handoff or a blocked summary, never raw suite output.
        if output_dir.exists() or output_dir.is_symlink():
            raise ValueError("runner output_dir 已存在，拒绝覆盖")
        _publish_directory_exclusive(handoff, output_dir)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="执行客户受控 OIDC/工作台/备份适配命令并摄取其本次输出")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--check-config", action="store_true", help="只检查配置和本机文件，不运行适配程序、不连接客户环境")
    parser.add_argument("--trusted-key-directory", type=Path)
    parser.add_argument("--expected-trust-directory-hash")
    parser.add_argument("--workflow-run")
    args = parser.parse_args()
    try:
        if args.check_config:
            if args.output_dir is not None:
                print(json.dumps({"runner": "blocked", "reason_code": "configuration_check_cannot_publish_evidence", "release_authorized": False}))
                return 2
            try:
                config = read_evidence_json(args.config.read_text(encoding="utf-8"))
            except OSError:
                diagnostic = _setup_diagnostic([_setup_check(
                    "config_file", False, "确认 --config 指向存在且当前用户可读取的配置文件。",
                )])
            except (ValueError, RecursionError):
                diagnostic = _setup_diagnostic([_setup_check(
                    "config_json", False, "使用 UTF-8 编码的 JSON 配置，核对语法与嵌套结构。",
                )])
            else:
                diagnostic = inspect_runner_setup(config, trust_directory_path=args.trusted_key_directory,
                                                  expected_trust_directory_hash=args.expected_trust_directory_hash)
            print(json.dumps(diagnostic, ensure_ascii=False, indent=2))
            return 0 if diagnostic["status"] == "configured" else 2
        config = read_evidence_json(args.config.read_text(encoding="utf-8"))
        if args.output_dir is None:
            print(json.dumps({"runner": "blocked", "reason_code": "runner_output_directory_required", "release_authorized": False}))
            return 2
        def terminate(_signum, _frame):
            raise KeyboardInterrupt
        previous = signal.signal(signal.SIGTERM, terminate)
        try:
            summary = run_customer_evidence(config, args.output_dir, trust_directory_path=args.trusted_key_directory,
                                            expected_trust_directory_hash=args.expected_trust_directory_hash, workflow_run=args.workflow_run)
        finally:
            signal.signal(signal.SIGTERM, previous)
    except RunnerSetupBlocked as exc:
        print(json.dumps(exc.diagnostic, ensure_ascii=False, indent=2))
        return 2
    except WorkspaceOriginMismatch:
        print(json.dumps({"runner": "blocked", "reason_code": "oidc_workspace_origin", "release_authorized": False,
                          "action": _WORKSPACE_ORIGIN_ACTION}, ensure_ascii=False))
        return 2
    except AtomicPublicationError as exc:
        print(json.dumps({"runner": "blocked", "reason_code": exc.reason_code, "release_authorized": False,
                          "action": "检查输出路径是否已存在，并确认运行平台和目标文件系统支持原子排他发布。"}, ensure_ascii=False))
        return 2
    except (OSError, ValueError, TypeError, RuntimeError):
        print(json.dumps({"runner": "blocked", "reason_code": "runner_configuration_or_io_invalid", "release_authorized": False,
                          "action": "确认配置为可读的 UTF-8 JSON；使用 --check-config 定位配置/信任缺项，并核对输出目录可写且尚不存在。"}, ensure_ascii=False))
        return 2
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
