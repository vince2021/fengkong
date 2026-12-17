"""Run the read-only pilot preflight against the project's isolated local PostgreSQL.

This is a convenience wrapper for local development.  It supplies the safe
staging/OIDC configuration and database identity anchors, then delegates all
checks to :mod:`scripts.customer_pilot_preflight`.  It never migrates, writes
business data, starts services, or turns a local result into customer evidence.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import stat
from pathlib import Path
from urllib.parse import quote

from scripts.customer_pilot_preflight import _check, _database_probe, build_preflight_report
from scripts.evidence_envelope import canonical_json


def local_environment(*, socket_dir: str, port: int, database: str, role: str, migration_head: str | None) -> dict[str, str]:
    if not socket_dir or not Path(socket_dir).is_absolute():
        raise ValueError("socket_dir 必须是绝对路径")
    if not database or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for char in database):
        raise ValueError("database 只能包含字母、数字、下划线或连字符")
    if not role or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for char in role):
        raise ValueError("role 只能包含字母、数字、下划线或连字符")
    if not 1 <= port <= 65535:
        raise ValueError("port 超出范围")
    if migration_head and (len(migration_head) > 80 or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for char in migration_head)):
        raise ValueError("migration_head 格式无效")
    env = {
        "APP_ENV": "staging",
        "AUTH_MODE": "oidc",
        "VITE_AUTH_MODE": "oidc",
        "AUTO_CREATE_SCHEMA": "false",
        "OIDC_ISSUER": "https://identity.example.test/realm",
        "OIDC_AUDIENCE": "risk-platform",
        "OIDC_JWKS_URL": "https://identity.example.test/keys",
        "DATABASE_URL": f"postgresql+psycopg://{quote(role, safe='') }@/{quote(database, safe='')}?host={quote(socket_dir, safe='')}&port={port}",
        "DATABASE_EXPECTED_HOST": socket_dir,
        "DATABASE_EXPECTED_NAME": database,
        "DATABASE_EXPECTED_SCHEMA": "public",
        "DATABASE_EXPECTED_ROLE": role,
    }
    if migration_head:
        env["DATABASE_EXPECTED_MIGRATION_HEAD"] = migration_head
    return env


def finalize_local_report(report: dict) -> dict:
    """Add local-only provenance and bind every field into ``report_hash``."""
    report["execution_scope"] = "local-postgresql-read-only"
    report["customer_evidence"] = False
    report["release_authorized"] = False
    report.pop("report_hash", None)
    report["report_hash"] = hashlib.sha256(canonical_json(report).encode("utf-8")).hexdigest()
    return report


def _private_socket_available(socket_dir: Path, port: int) -> bool:
    try:
        directory = socket_dir.lstat()
        socket = (socket_dir / f".s.PGSQL.{port}").lstat()
    except OSError:
        return False
    return (stat.S_ISDIR(directory.st_mode) and directory.st_uid == os.getuid()
            and directory.st_mode & 0o077 == 0
            and stat.S_ISSOCK(socket.st_mode) and socket.st_uid == os.getuid())


def build_local_preflight_report(*, env: dict[str, str], socket_dir: Path, port: int) -> dict:
    report = build_preflight_report(target="pilot", env=env)
    checks = report["checks"]
    if any(row["status"] != "passed" for row in checks if row["key"] in {"runtime_config", "database_config"}):
        probe = _check("database_probe", required=True, status="not_run", reason="请先修正本机运行或数据库配置")
    elif any(os.environ.get(key) for key in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS")):
        probe = _check("database_probe", required=True, status="failed", reason="请先清除可能改变连接目标或会话的 libpq 环境变量")
    elif not _private_socket_available(socket_dir, port):
        probe = _check("database_probe", required=True, status="failed", reason="未找到当前用户所有的私有 PostgreSQL socket；请确认隔离集群仍在运行")
    else:
        probe = _database_probe(env, enabled=True)
    index = next(i for i, row in enumerate(checks) if row["key"] == "database_probe")
    checks[index] = probe
    report["failed"] = [row["key"] for row in checks if row["required"] and row["status"] == "failed"]
    report["not_run"] = [row["key"] for row in checks if row["required"] and row["status"] == "not_run"]
    report["status"] = "blocked" if report["failed"] else "incomplete"
    return finalize_local_report(report)


def main() -> int:
    parser = argparse.ArgumentParser(description="本机隔离 PostgreSQL 只读 pilot preflight（不生成客户验收证据）")
    parser.add_argument("--socket-dir", default=os.getenv("LOCAL_PG_SOCKET_DIR"), help="PostgreSQL Unix socket 目录（绝对路径）")
    parser.add_argument("--port", type=int, default=os.getenv("LOCAL_PG_PORT", "55432"))
    parser.add_argument("--database", default=os.getenv("LOCAL_PG_DATABASE", "platform_local"))
    parser.add_argument("--role", default=os.getenv("LOCAL_PG_ROLE", getpass.getuser()))
    parser.add_argument("--migration-head", default=os.getenv("LOCAL_PG_MIGRATION_HEAD"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--strict", action="store_true", help="材料未齐或探针失败时返回非零；默认只输出报告并返回0")
    args = parser.parse_args()
    try:
        if not args.socket_dir:
            raise ValueError("请提供 --socket-dir 或 LOCAL_PG_SOCKET_DIR")
        if args.output and (args.output.exists() or args.output.is_symlink()):
            raise ValueError("output 已存在，拒绝覆盖已有尝试；请使用新的报告文件")
        env = local_environment(socket_dir=args.socket_dir, port=args.port, database=args.database, role=args.role, migration_head=args.migration_head)
        report = build_local_preflight_report(env=env, socket_dir=Path(args.socket_dir), port=args.port)
        rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            # Exclusive creation also closes the race after the early check.
            descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                output.write(rendered)
        else:
            print(rendered, end="")
        return 0 if not args.strict or report["status"] == "ready" else 1
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "invalid", "execution_scope": "local-postgresql-read-only", "customer_evidence": False, "release_authorized": False, "failures": [str(exc)]}, ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
