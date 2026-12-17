"""Project local diagnostics into a handoff checklist without accepting customer evidence."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scripts.evidence_envelope import canonical_json
from scripts.intake_customer_evidence import (
    INPUT_FILES, INTAKE_MANIFEST_VERSION, REQUIRED_BY_TARGET, STATIC_CHECK_INPUT, UNRECOGNIZED_INPUT,
    _manifest_hash, intake_diagnostics, intake_manifest_matches_hash, known_unexpected_inputs,
    parse_intake_manifest_hash, scope_rejected_kinds,
)
from scripts.postgres_business_evidence import diagnostic_scenario_coverage, execution_error, missing_required_scenarios
from scripts.release_evidence_age import DEFAULT_DELIVERY_MAX_AGE_HOURS, parse_evidence_age_hours


def _read_report_bytes(path: Path) -> bytes:
    if not path.is_file() or path.is_symlink():
        raise ValueError("invalid report path")
    with path.open("rb") as stream:
        limit = 2 * 1024 * 1024
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("report too large")
    return raw


def _read_report(path: Path) -> object:
    return json.loads(_read_report_bytes(path))


def _load_local(path: Path | None, *, version: str, scope: str) -> tuple[str, dict]:
    if path is None:
        return "未提供", {}
    try:
        payload = _read_report(path)
        if (
            not isinstance(payload, dict)
            or payload.get("report_version") != version
            or payload.get("execution_scope") != scope
            or payload.get("customer_evidence") is not False
            or payload.get("release_authorized") is not False
        ):
            return "无法核验", {}
        body = {key: value for key, value in payload.items() if key != "report_hash"}
        if payload.get("report_hash") != hashlib.sha256(canonical_json(body).encode()).hexdigest():
            return "无法核验", {}
    except (OSError, ValueError, RecursionError):
        return "无法核验", {}
    return "", payload


def _regression_row(path: Path | None, execution_path: Path | None) -> tuple[str, str]:
    error, report = _load_local(path, version="local-postgres-acceptance-v1", scope="owned-local-postgresql")
    if error:
        return error, "运行本机隔离 PostgreSQL 完整验收，并保留摘要。"
    if report.get("status") != "passed" or report.get("cluster_stopped") is not True:
        return "本机未通过", "先核对私有执行日志和集群是否已停止；修复后换新目录重跑。"
    counts = report.get("summary")
    if not isinstance(counts, dict) or type(counts.get("passed")) is not int or counts["passed"] <= 0:
        return "无法核验", "使用本机验收命令产生的完整摘要。"
    detail = f"摘要记录 {counts['passed']} 项测试通过，隔离集群已停止。"
    backup = report.get("backup")
    if isinstance(backup, dict) and backup.get("status") == "passed" and type(backup.get("cases")) is int and backup["cases"] > 0:
        detail += f" 本机备份专项 {backup['cases']} 项通过。"
    else:
        detail += " 本机备份专项未确认。"
    if report.get("release_context_error") == "postgres_execution_source_not_clean":
        detail += " 源码未满足干净提交要求；在获批提交上重跑发布验收。"
    raw_path = execution_path or path.with_name("postgres-business-execution.json")
    try:
        raw = _read_report_bytes(raw_path)
        if hashlib.sha256(raw).hexdigest() != report.get("execution_sha256"):
            raise ValueError("execution hash mismatch")
        execution = json.loads(raw)
        if (not isinstance(execution, dict) or execution.get("summary") != counts
            or execution.get("execution_context") != report.get("execution_context")):
            raise ValueError("execution summary mismatch")
        coverage_error = execution_error(execution)
    except (OSError, ValueError, RecursionError):
        return "本机摘要记录通过 · 覆盖待核验", detail + " 请提供与摘要对应的原始逐项执行报告。"
    if coverage_error == "postgres_execution_required_scenario_missing":
        deficits = missing_required_scenarios(diagnostic_scenario_coverage(execution))
        if deficits:
            detail += " 必验缺项：" + "；".join(
                f"`{row['scenario']}`（报告记录 {row['observed']} / 要求 {row['required']}）" for row in deficits
            ) + "。"
        return "本机历史报告 · 缺少当前必验场景", detail + " 请重新执行当前完整验收，保留历史原件。"
    if coverage_error:
        return "本机原始执行未通过核验", detail + " 请复核原始报告或重新执行当前完整验收。"
    return "本机报告通过 · 已核对当前必验场景", detail


def _probe_row(path: Path | None) -> tuple[str, str]:
    error, report = _load_local(path, version="customer-pilot-preflight-v1", scope="local-postgresql-read-only")
    if error:
        return error, "在仍运行的私有隔离集群执行本机只读预检。"
    checks = report.get("checks")
    rows = [row for row in checks if isinstance(row, dict) and row.get("key") == "database_probe"] if isinstance(checks, list) else []
    if len(rows) == 1:
        status = rows[0].get("status")
        if status == "passed" and report.get("status") == "incomplete" and report.get("failed") == []:
            return "本机探针通过", "本机连接检查完成；客户 OIDC、证据摄取和发布就绪仍需受控验收。"
        if status == "failed":
            return "本机探针失败", "检查隔离集群、socket、数据库角色和目标迁移版本。"
        if status == "not_run":
            return "本机探针未执行", "先检查本机配置；确认私有集群运行后重试。"
    return "无法核验", "使用本机只读预检命令产生的完整报告。"


_RUNNER_GROUPS = (
    ("配置与执行范围", "客户环境管理员", ("config_", "workflow_binding_", "workflow_output_directory", "runner_controlled_config_", "target", "tenant_id", "release_batch_id", "execution_id", "source", "commit_sha", "deployment_identity", "adapters")),
    ("签名与信任目录", "交付负责人、客户信任管理员", ("signing_", "trust_", "ci_signing")),
    ("OIDC 与同源工作区", "客户身份管理员、实施人", ("oidc_", "workspace_")),
    ("备份恢复配置", "客户数据库和存储负责人", ("backup_",)),
)

_RUNNER_PENDING = (
    ("workflow_backup_authorization", "工作流备份授权", "交付负责人、客户数据库和存储负责人",
     "确认独立空恢复目标和执行窗口；获批后为实际执行任务启用 `authorize_backup`。"),
    ("backup_restore_authorization", "恢复目标与本次执行授权", "客户数据库和存储负责人",
     "确认隔离空目标已获批，并将批准绑定到实际恢复的执行编号。"),
)


# Only these locally authored texts can leave the original diagnostic. Unknown
# checks still count, but their keys and upstream remediation text stay private.
_RUNNER_ACTION_CATALOG = json.loads(
    (Path(__file__).resolve().parents[1] / "frontend/src/staticRunnerActions.json").read_text(encoding="utf-8")
)
_RUNNER_BLOCKER_ACTIONS = tuple(
    (entry["keys"], entry["label"], entry["owner"], entry["action"])
    for entry in _RUNNER_ACTION_CATALOG["actions"]
)
_RUNNER_BLOCKER_FALLBACK = _RUNNER_ACTION_CATALOG["fallback"]


_RUNNER_SCOPE_FIELDS = ("tenant_id", "release_batch_id", "execution_id", "commit_sha")


def project_static_runner_report(result: dict) -> dict:
    """Build a portable check report using fixed keys and no upstream text."""
    report = result.get("configuration")
    if (result.get("mode") != "check" or not isinstance(report, dict)
            or report.get("purpose") != "runner_configuration_diagnostic"
            or any(result.get(key) is not False for key in (
                "adapters_executed", "safe_for_upload", "release_authorized", "deployment_performed"
            )) or any(report.get(key) is not False for key in (
                "adapters_executed", "external_checks_performed", "release_authorized"
            ))):
        raise ValueError("not a static workflow diagnostic")
    known = {key for keys, *_ in _RUNNER_BLOCKER_ACTIONS for key in keys}
    known.update(key for key, *_ in _RUNNER_PENDING)
    known.update(prefix for _, _, prefixes in _RUNNER_GROUPS for prefix in prefixes if not prefix.endswith("_"))
    failed = report.get("failed")
    checks = report.get("checks")
    if (not isinstance(failed, list) or not all(isinstance(key, str) for key in failed)
            or not isinstance(checks, list) or
            report.get("status") != result.get("status")
            or result.get("status") != ("blocked" if failed else "configured")):
        raise ValueError("invalid static workflow diagnostic")
    distinct = set(failed)
    portable_failed = sorted(distinct & known)
    portable_failed.extend(f"unclassified_check_{number}" for number in range(1, len(distinct - known) + 1))
    pending = [
        {"key": key, "status": "not_configured", "required": False}
        for key, *_ in _RUNNER_PENDING if key not in distinct and any(
            isinstance(row, dict) and row.get("key") == key
            and row.get("status") == "not_configured" and row.get("required") is False for row in checks
        )
    ]
    portable = {key: report[key] for key in (
        "status", "purpose", "adapters_executed", "external_checks_performed", "release_authorized",
    )}
    portable.update(failed=portable_failed, checks=pending)
    if "scope_hash" in report:
        digest = report["scope_hash"]
        if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("invalid static workflow scope digest")
        portable["scope_hash"] = digest
    return {**{key: result[key] for key in (
        "status", "mode", "adapters_executed", "safe_for_upload", "release_authorized", "deployment_performed",
    )}, "configuration": portable}


def runner_diagnostic_scope_hash(scope: object) -> str | None:
    if not isinstance(scope, dict) or set(scope) != {"target", *_RUNNER_SCOPE_FIELDS}:
        return None
    if scope["target"] not in ("pilot", "production"):
        return None
    for key in _RUNNER_SCOPE_FIELDS:
        value = scope[key]
        pattern = r"[a-f0-9]{40}" if key == "commit_sha" else r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}"
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            return None
    return hashlib.sha256(canonical_json({"purpose": "runner-diagnostic-scope-v1", **scope}).encode()).hexdigest()


def render_runner_diagnostic(report: object, *, expected_scope: dict | None = None) -> str:
    """Return a value-free handoff view of a static diagnostic."""
    return _render_runner_diagnostic(report, expected_scope=expected_scope)[0]


def _render_runner_diagnostic(report: object, *, expected_scope: dict | None) -> tuple[str, bool]:
    header = "\n## Runner 静态配置排障\n\n仅反映静态报告；请对照受控工作流的来源、目标和批次。此视图不证明客户依赖已验收，也不授予执行或发布权限。\n"
    try:
        workflow_report = isinstance(report, dict) and ("mode" in report or "configuration" in report)
        if workflow_report:
            wrapper = report
            report = wrapper.get("configuration")
            if (
                wrapper.get("mode") != "check"
                or any(wrapper.get(key) is not False for key in (
                    "adapters_executed", "safe_for_upload", "release_authorized", "deployment_performed"
                ))
                or not isinstance(report, dict)
                or wrapper.get("status") != report.get("status")
            ):
                raise ValueError("not a static CI diagnostic")
        if not isinstance(report, dict) or report.get("purpose") != "runner_configuration_diagnostic" or any(
            report.get(key) is not False for key in ("release_authorized", "adapters_executed", "external_checks_performed")
        ):
            raise ValueError("not a static diagnostic")
        failed = report.get("failed")
        if not isinstance(failed, list) or not all(isinstance(key, str) for key in failed):
            raise ValueError("invalid diagnostics")
        failed_keys = set(failed)
        if report.get("status") != ("blocked" if failed_keys else "configured"):
            raise ValueError("inconsistent diagnostics")
    except (OSError, ValueError, RecursionError):
        return header + "\n无法读取静态配置诊断，请使用 `--check-config` 或工作流 `mode=check` 的输出。\n", False
    section = header
    if expected_scope is not None:
        expected = runner_diagnostic_scope_hash(expected_scope)
        if not expected or not workflow_report or "scope_hash" not in report:
            return header + "\n未能核对本批静态报告范围；请使用对应受控工作流的静态输出。\n", False
        if report["scope_hash"] != expected:
            return header + "\n静态报告与预期目标、租户、批次、执行编号或提交不符；未采用其待办。\n", False
        section += "\n报告所记录的范围与给定范围一致；请从受控运行确认来源。\n"
    if not failed_keys:
        section += "\n所附静态报告未列必需阻断项；执行前仍须核对受控配置与授权。\n"
    else:
        remaining = failed_keys.copy()
        rows = []
        for label, owner, keys in _RUNNER_GROUPS:
            grouped = {key for key in remaining if any(key.startswith(prefix) if prefix.endswith("_") else key == prefix for prefix in keys)}
            if grouped:
                rows.append(f"| {label} | {owner} | {len(grouped)} |")
                remaining -= grouped
        if remaining:
            rows.append(f"| 其他配置检查 | Runner 管理员 | {len(remaining)} |")
        section += "\n| 阻断范围 | 建议负责方 | 待处理项数 |\n| --- | --- | --- |\n" + "\n".join(rows) + "\n"
        unresolved = failed_keys.copy()
        action_rows = []
        for keys, label, owner, action in _RUNNER_BLOCKER_ACTIONS:
            matches = unresolved.intersection(keys)
            if matches:
                action_rows.append(f"| {label} | {owner} | {len(matches)} | {action} |")
                unresolved -= matches
        if unresolved:
            fallback = _RUNNER_BLOCKER_FALLBACK
            action_rows.append(f"| {fallback['label']} | {fallback['owner']} | {len(unresolved)} | {fallback['action']} |")
        section += ("\n### 阻断处理清单\n\n| 待处理事项 | 建议负责方 | 检查数 | 下一步 |\n"
                    "| --- | --- | --- | --- |\n" + "\n".join(action_rows) + "\n")

    checks = report.get("checks")
    pending_rows = [
        f"| {label} | {owner} | {action} |"
        for key, label, owner, action in _RUNNER_PENDING
        if isinstance(checks, list) and key not in failed_keys and any(
            isinstance(row, dict) and row.get("key") == key
            and row.get("status") == "not_configured" and row.get("required") is False
            for row in checks
        )
    ]
    if pending_rows:
        section += ("\n### 执行前待确认项\n\n| 待确认事项 | 建议负责方 | 下一步 |\n| --- | --- | --- |\n"
                    + "\n".join(pending_rows) + "\n")
    return section, True


def _runner_section(path: Path | None, expected_scope: dict | None) -> tuple[str, bool]:
    if path is None:
        return "", False
    try:
        report = _read_report(path)
    except (OSError, ValueError, RecursionError):
        report = None
    return _render_runner_diagnostic(report, expected_scope=expected_scope)


_INTAKE_OWNERS = {
    "oidc": ("OIDC", "客户身份管理员"),
    "backup": ("备份恢复", "客户数据库和存储负责人"),
    "workspace": ("同源工作区", "平台实施人"),
}
_INTAKE_SCOPE_FIELDS = ("tenant_id", "release_batch_id", "execution_id", "commit_sha")


def _intake_section(path: Path | None, target: str, scope: dict[str, str] | None, *,
                    max_age_hours: int, now: datetime, expected_manifest_hash: str | None = None) -> tuple[str, bool]:
    if path is None:
        return "", False
    header = (
        "\n## 摄取记录交接\n\n"
        "只根据摄取清单安排补件；未核验可信来源、签名、封套和实际客户执行，不提供恢复或发布授权。\n"
    )
    try:
        manifest = _read_report(path)
        if expected_manifest_hash is not None and not intake_manifest_matches_hash(manifest, expected_manifest_hash):
            return header + "\n清单与选定摘要不一致。请使用本次摄取输出的清单和摘要重新生成简报。\n", False
        if (not isinstance(manifest, dict) or manifest.get("manifest_version") != INTAKE_MANIFEST_VERSION
                or manifest.get("manifest_hash") != _manifest_hash(manifest)
                or manifest.get("target") not in REQUIRED_BY_TARGET
                or type(manifest.get("strict")) is not bool
                or not known_unexpected_inputs(manifest.get("unexpected_files"))):
            raise ValueError("invalid intake manifest")
        if manifest["target"] != target:
            return header + "\n清单目标不匹配；不使用其中的补件信息。\n", False
        if scope is not None and (set(scope) != set(_INTAKE_SCOPE_FIELDS)
                                  or any(not scope[key] or manifest.get(key) != scope[key] for key in scope)):
            return header + "\n清单租户、批次、执行编号或提交不匹配；不使用其中的补件信息。\n", False
        generated = datetime.fromisoformat(manifest["generated_at"].replace("Z", "+00:00"))
        if generated.tzinfo is None or generated > now + timedelta(minutes=5):
            raise ValueError("invalid intake timestamp")
        entries = manifest.get("entries")
        if not isinstance(entries, list) or len(entries) != len(INPUT_FILES):
            raise ValueError("invalid intake entries")
        seen = set()
        by_status = {"missing": [], "invalid": [], "accepted": []}
        for entry in entries:
            if not isinstance(entry, dict):
                raise ValueError("invalid intake entry")
            kind = entry.get("kind")
            if kind not in INPUT_FILES or kind in seen or entry.get("input_file") != INPUT_FILES[kind]:
                raise ValueError("invalid intake kind")
            seen.add(kind)
            by_status[entry["status"]].append(kind)
        if any(not isinstance(manifest.get(status), list) or sorted(manifest[status]) != sorted(kinds)
               for status, kinds in by_status.items()):
            raise ValueError("inconsistent intake statuses")
    except (OSError, ValueError, RecursionError, KeyError, TypeError, AttributeError):
        return header + "\n无法读取摄取清单；请提供摄取生成的 intake-manifest.json。\n", False

    if now - generated > timedelta(hours=max_age_hours):
        return header + f"\n清单已超过 {max_age_hours} 小时有效期；不使用其中的补件信息。请使用本次受控运行的清单。\n", False
    if scope is None:
        return header + "\n未指定完整批次范围；仅作历史排查参考，不列为当前补件待办。\n", False
    section = header + f"\n清单范围与指定值一致，按 {max_age_hours} 小时核对清单时间；请核对原运行来源。\n"
    if expected_manifest_hash is not None:
        section += "清单与本次选定的摘要一致。\n"

    rows = []
    scope_rejected = scope_rejected_kinds(manifest)
    for diagnostic in intake_diagnostics(manifest):
        if diagnostic["reason_code"] in (UNRECOGNIZED_INPUT, STATIC_CHECK_INPUT):
            rows.append(f"| 输入目录 | 平台交付负责人 | 阻断 | {diagnostic['action']} |")
            continue
        for kind in diagnostic["kinds"]:
            label, owner = _INTAKE_OWNERS[kind]
            required = kind in REQUIRED_BY_TARGET[target] or manifest["strict"]
            severity = "须补齐" if required else "试点可选"
            if kind in scope_rejected:
                action = "核对证据声明的目标和实际执行范围；按本次受控范围重新取得原件。"
            elif diagnostic["reason_code"] == "intake_inputs_missing":
                action = "从本次实际执行获取约定原件。" if required else "若试点包含恢复，先核对批准范围，再补原件。"
            else:
                action = "在受控环境核对原件、执行范围和签名配置。"
            rows.append(f"| {label} | {owner} | {severity} | {action} |")
    if not rows:
        return section + "\n清单未列缺失、无效或额外输入；仍须走受控摄取和独立复核。\n", True
    return section + "\n| 材料 | 建议负责方 | 处理优先级 | 下一步 |\n| --- | --- | --- | --- |\n" + "\n".join(rows) + "\n", True


def build_brief(**options) -> str:
    return _build_brief(**options)[0]


def _build_brief(*, target: str, regression_path: Path | None, preflight_path: Path | None,
                runner_check_path: Path | None = None, execution_path: Path | None = None,
                runner_scope: dict[str, str] | None = None,
                intake_manifest_path: Path | None = None, intake_scope: dict[str, str] | None = None,
                expected_intake_manifest_hash: str | None = None,
                max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS, now: datetime | None = None) -> tuple[str, bool]:
    if expected_intake_manifest_hash is not None:
        parse_intake_manifest_hash(expected_intake_manifest_hash)
        if intake_manifest_path is None or intake_scope is None:
            raise ValueError("指定摄取清单摘要时必须提供清单和完整范围")
    regression_status, regression_action = _regression_row(regression_path, execution_path)
    probe_status, probe_action = _probe_row(preflight_path)
    backup_status = "待客户确认范围" if target == "pilot" else "待客户验收"
    backup_action = ("确认试点是否纳入恢复；纳入后先批准隔离空库及执行窗口，再验收。"
                     if target == "pilot" else "批准隔离空恢复目标和执行窗口，执行远端恢复并核对业务探针。")
    runner_text, runner_accepted = _runner_section(runner_check_path, {**runner_scope, "target": target} if runner_scope is not None else None)
    intake_text, intake_accepted = _intake_section(
        intake_manifest_path, target, intake_scope, max_age_hours=max_age_hours, now=now or datetime.now(timezone.utc),
        expected_manifest_hash=expected_intake_manifest_hash,
    )
    return f"""# 供应商风险与授信平台｜实施交接简报

目标：{'试点' if target == 'pilot' else '生产'}

客户交付：未在本简报核验。此简报只用于安排实施工作，不可作为客户证据或发布授权。

## 本机验证记录

| 项目 | 状态 | 下一步 |
| --- | --- | --- |
| PostgreSQL 业务、迁移与恢复 | {regression_status} | {regression_action} |
| PostgreSQL 只读预检 | {probe_status} | {probe_action} |

{runner_text}{intake_text}
## 客户侧待办

| 项目 | 建议负责方 | 状态 | 下一步 |
| --- | --- | --- | --- |
| 批准版本、执行范围及信任配置 | 客户环境管理员、交付负责人 | 待客户核验 | 固定租户、批次、批准提交、公钥目录及独立摘要，在受控 runner 执行 `mode=check`。 |
| OIDC 与同源工作区 | 客户身份管理员、平台实施人 | 待客户验收 | 在获批窗口用实际角色和 HTTPS 工作区运行浏览器与工作区验收，保留同批次原件。 |
| 备份恢复 | 客户数据库和存储负责人 | {backup_status} | {backup_action} |
| 固定来源接收与证据摄取 | 平台交付负责人 | 待客户原件 | 用获批的运行和工件引用接收，核对租户、批次、签名和证据有效期。 |
| 独立复核、对账与签收 | 客户独立复核人、签收人 | 待客户复核 | 冻结交接材料、取得独立回执，并按交付约定完成对账和后置签收。 |

本机报告摘要校验只用于发现内容变化。客户进展请先在已有受控发布流程核验，再回填客户工单。
""", (runner_scope is None or runner_accepted) and (intake_scope is None or intake_accepted)


def main() -> int:
    parser = argparse.ArgumentParser(description="输出本机验收和客户待办的脱敏实施简报")
    parser.add_argument("--target", choices=("pilot", "production"), default="pilot")
    parser.add_argument("--local-acceptance", type=Path)
    parser.add_argument("--local-execution", type=Path, help="原始逐项执行 JSON；默认读取本机验收摘要旁的固定文件")
    parser.add_argument("--local-preflight", type=Path)
    parser.add_argument("--runner-check", type=Path, help="可选 --check-config 或工作流 mode=check 的 JSON 静态诊断")
    for field in _RUNNER_SCOPE_FIELDS:
        parser.add_argument("--runner-" + field.replace("_", "-"))
    parser.add_argument("--intake-manifest", type=Path, help="可选摄取清单，用于脱敏补件交接")
    parser.add_argument("--expected-intake-manifest-hash", type=parse_intake_manifest_hash, help="本次摄取输出的 manifest_hash")
    parser.add_argument("--max-age-hours", type=parse_evidence_age_hours,
                        default=os.getenv("PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS") or DEFAULT_DELIVERY_MAX_AGE_HOURS,
                        help="摄取清单有效期（1–168 小时）；默认沿用 PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS")
    for field in _INTAKE_SCOPE_FIELDS:
        parser.add_argument("--intake-" + field.replace("_", "-"))
    parser.add_argument("--output", type=Path, help="可选新建 Markdown 文件；默认输出到终端")
    args = parser.parse_args()
    if args.local_execution is not None and args.local_acceptance is None:
        parser.error("--local-execution 须与 --local-acceptance 一起使用")
    runner_scope = {key: value for key in _RUNNER_SCOPE_FIELDS if (value := getattr(args, "runner_" + key)) is not None}
    if runner_scope and (args.runner_check is None or not runner_diagnostic_scope_hash({"target": args.target, **runner_scope})):
        parser.error("核对静态报告范围须与 --runner-check 一起提供有效的租户、批次、执行编号和提交")
    scope = {key: value for key in _INTAKE_SCOPE_FIELDS if (value := getattr(args, "intake_" + key)) is not None}
    if scope and (args.intake_manifest is None or len(scope) != len(_INTAKE_SCOPE_FIELDS)
                  or not all(value and value == value.strip() for value in scope.values())):
        parser.error("摄取范围须与 --intake-manifest 一起提供，租户、批次、执行编号和提交必须全部填写")
    if args.expected_intake_manifest_hash is not None and not scope:
        parser.error("--expected-intake-manifest-hash 须与清单和完整摄取范围一起使用")
    brief, scoped_reports_accepted = _build_brief(target=args.target, regression_path=args.local_acceptance, preflight_path=args.local_preflight,
                        runner_check_path=args.runner_check, execution_path=args.local_execution,
                        runner_scope=runner_scope or None,
                        intake_manifest_path=args.intake_manifest, intake_scope=scope or None,
                        expected_intake_manifest_hash=args.expected_intake_manifest_hash, max_age_hours=args.max_age_hours)
    code = 0 if scoped_reports_accepted else 1
    if args.output is None:
        print(brief, end="")
        return code
    try:
        with args.output.open("x", encoding="utf-8") as output:
            output.write(brief)
    except OSError:
        print("无法新建简报，请使用未占用的输出文件名。")
        return 2
    return code


if __name__ == "__main__":
    raise SystemExit(main())
