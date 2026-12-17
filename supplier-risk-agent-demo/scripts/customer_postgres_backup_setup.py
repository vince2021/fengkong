"""Offline setup checks for the built-in PostgreSQL backup adapter.

Read local configuration and tool files only. Never connect to PostgreSQL,
execute client tools, import customer code, create directories or authorize a
restore. Runtime guards remain the authority for any actual restore attempt.
"""
from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy.exc import ArgumentError

from backend.evidence_json import read_evidence_json
from scripts import customer_postgres_backup_adapter as backup


MODULE = "scripts.customer_postgres_backup_adapter"
SCRIPT = "customer_postgres_backup_adapter.py"


def is_builtin_backup(config):
    adapters = config.get("adapters") if isinstance(config, dict) else None
    adapter = adapters.get("backup") if isinstance(adapters, dict) else None
    argv = adapter.get("argv") if isinstance(adapter, dict) else None
    return isinstance(argv, list) and any(isinstance(arg, str) and (arg == MODULE or arg.replace("\\", "/").split("/")[-1] == SCRIPT) for arg in argv)


def inspect_backup_setup(config, environment, check, *, execution_snapshot: dict[str, bytes] | None = None, credential_refs: set[str] | None = None):
    if not is_builtin_backup(config):
        return []
    checks = []
    argv = config["adapters"]["backup"]["argv"]
    checks.append(check("backup_invocation", len(argv) == 3 and argv[1:] == ["-m", MODULE],
                        "使用固定解释器和 -m scripts.customer_postgres_backup_adapter，不附加rehearsal或额外命令。"))
    try:
        available = any(location and Path(location).is_absolute() and (Path(location) / "scripts" / SCRIPT).is_file()
                        for location in environment.get("PYTHONPATH", "").split(os.pathsep))
    except (OSError, ValueError, TypeError):
        available = False
    checks.append(check("backup_module_path", available, "将项目根目录的绝对路径加入PYTHONPATH，使用装有项目依赖的解释器。"))
    try:
        directory = Path(environment.get("CUSTOMER_POSTGRES_BIN", ""))
        tools = directory.is_absolute() and all((directory / name).is_file() and os.access(directory / name, os.X_OK) for name in ("pg_dump", "pg_restore"))
    except (OSError, ValueError, TypeError):
        tools = False
    checks.append(check("backup_client_tools", bool(tools), "设置CUSTOMER_POSTGRES_BIN为兼容服务端的pg_dump/pg_restore绝对目录；预检不执行工具或核验版本。"))
    try:
        raw = environment.get("CUSTOMER_POSTGRES_BACKUP_CONFIG", "")
        path = Path(raw)
        backup.require(raw and path.is_absolute() and path.is_file() and not path.is_symlink() and path.stat().st_size <= 65536)
        with path.open("rb") as handle:
            content = handle.read(65537)
        backup.require(len(content) <= 65536)
        data = read_evidence_json(content)
        backup.require(isinstance(data, dict))
    except (OSError, ValueError, TypeError, RecursionError):
        checks.append(check("backup_config_file", False, "提供CUSTOMER_POSTGRES_BACKUP_CONFIG绝对路径，使用非符号链接普通JSON对象，最大64KiB。"))
        return checks
    checks.append(check("backup_config_file", True, ""))
    references = [data.get(name) for name in ("source_url_env", "restore_url_env")]
    if credential_refs is not None:
        credential_refs.update(name for name in references if isinstance(name, str) and backup.ENV_NAME.fullmatch(name))
    present = all(isinstance(name, str) and backup.ENV_NAME.fullmatch(name) and name != "EVIDENCE_ED25519_PRIVATE_KEY"
                  and isinstance(environment.get(name), str) and bool(environment[name]) for name in references)
    checks.append(check("backup_url_material", bool(present), "从受控secret store注入配置引用的两个数据库URL，不使用签名私钥引用，不把URL写入诊断。"))
    try:
        secure_transport = bool(present) and all(backup.secure_customer_transport(backup.make_url(environment[name])) for name in references)
    except (OSError, ValueError, TypeError, KeyError, ArgumentError):
        secure_transport = False
    checks.append(check("backup_transport_security", secure_transport,
                        "客户TCP数据库URL显式设置sslmode=verify-full；Unix socket依赖客户主机权限。预检不建立连接或验证证书。"))
    checks.append(check("backup_connection_environment", not any(environment.get(key) for key in backup.REDIRECT_ENV),
                        "移除PGSERVICE/PGSERVICEFILE/PGHOSTADDR/PGOPTIONS，通过批准URL明确同一个主机或socket及端口，不能使用多主机路由。"))
    identity = config.get("deployment_identity")
    head = identity.get("migration_head") if isinstance(identity, dict) else None
    checks.append(check("backup_deployment_head", backup.ref(head) and head == data.get("migration_head"),
                        "pilot 和 production 均须将备份配置的 <migration-head> 替换为源库实际迁移版本，并与 runner 的 deployment_identity.migration_head 核对。"))
    # Validate shape/paths/URLs with the runner's authoritative scope. This
    # substitute only lets an offline check inspect config without permission;
    # it is never returned as an execution environment or restore approval.
    scoped = dict(environment)
    scoped.update(CUSTOMER_EXECUTION_ID=config.get("execution_id"), CUSTOMER_EVIDENCE_TENANT_ID=config.get("tenant_id"),
                  CUSTOMER_EVIDENCE_TARGET=config.get("target"), CUSTOMER_BACKUP_RESTORE_AUTHORIZED=config.get("execution_id"),
                  CUSTOMER_DEPLOYMENT_MIGRATION_HEAD=head)
    overlap = False
    try:
        backup.validate_config(data, scoped)
        valid = True
    except backup.BackupDatabaseOverlap:
        overlap = True
        valid = False
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, ArgumentError):
        valid = False
    if overlap:
        checks.append(check("backup_restore_database_overlap", False,
                            "源库与恢复库的连接地址及数据库相同，或声明的 PostgreSQL 集群编号和数据库相同。改用获批的独立空库；不同域名、账号或 TLS 参数不会隔离数据库。"))
    checks.append(check("backup_config_contract", valid, "按当前备份模板核对字段、数据库URL/身份及目录；源对象目录与输出父目录已存在，归档与恢复目录全新且不嵌套。预检不核实实际数据库身份或空库。"))
    storage_actions = {
        "source_objects_path": "核对源附件目录：必须是存在的绝对目录，末级不能是符号链接。",
        "restore_objects_path": "核对恢复附件目录：必须是尚不存在的绝对路径，父目录已存在。",
        "archive_path": "核对归档目录：必须是尚不存在的绝对路径，父目录已存在。",
        "directory_overlap": "源附件、恢复附件和归档目录必须互不相同且不得相互嵌套。",
    }
    for issue in backup.backup_storage_issues(data):
        checks.append(check("backup_" + issue, False, storage_actions[issue]))
    authorization = environment.get("CUSTOMER_BACKUP_RESTORE_AUTHORIZED")
    checks.append(check("backup_restore_authorization", bool(authorization) and authorization == config.get("execution_id"),
                        "实际执行前批准本次空目标，将CUSTOMER_BACKUP_RESTORE_AUTHORIZED设为当前execution_id；CI由显式backup执行开关绑定。",
                        required=execution_snapshot is not None or bool(authorization)))
    timeout = data.get("timeout_seconds")
    outer = config["adapters"]["backup"].get("timeout_seconds", 300)
    sufficient = type(timeout) is int and type(outer) is int and outer >= 2 * timeout
    checks.append(check("backup_total_timeout", sufficient, "runner总timeout至少覆盖两次数据库工具超时，并为附件、逐表校验和回放留足余量；这不证明恢复SLA。"))
    if execution_snapshot is not None and not any(row["status"] == "failed" for row in checks):
        execution_snapshot["CUSTOMER_POSTGRES_BACKUP_CONFIG"] = content
    return checks
