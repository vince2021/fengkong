"""Read-only smoke check for a running frontend proxy or API endpoint."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import ssl
import time
from urllib.parse import urlparse


SCHEMA_VERSION = "running-workspace-smoke-v1"
_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{1,127}$")
_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{1,127}$")
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_TARGETS = {"development", "pilot", "production"}
_MAX_RESPONSE_BYTES = 256 * 1024
_ENDPOINTS = (
    ("health", "/health"),
    ("auth", "/auth/me"),
    ("runtime", "/health/workspace"),
    ("counterparties", "/counterparties"),
    ("decision_contract", "/decisions/contract"),
)


def _local_or_ambiguous_host(host: str) -> bool:
    host = host.lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host)
        address = getattr(address, "ipv4_mapped", None) or address
        return address.is_loopback or address.is_unspecified
    except ValueError:
        # Legacy numeric host syntaxes can resolve as loopback without being
        # accepted by ipaddress; do not classify them as customer hostnames.
        return bool(re.fullmatch(r"[0-9.]+", host) or host.startswith("0x"))


def probe_running_workspace(
    base_url: str,
    *,
    token: str,
    expected_tenant_id: str,
    expected_auth_mode: str | None = None,
    target: str = "development",
    timeout_seconds: int = 8,
) -> dict[str, object]:
    observed_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    if target not in _TARGETS:
        return _blocked("target 必须为 development、pilot 或 production", target="", observed_at=observed_at)
    evidence_target = target
    parsed_target = _safe_target(base_url)
    if parsed_target is None:
        return _blocked(
            "base_url 必须指向无凭据、无 query/fragment 的 /api/v1；非本机目标必须使用 HTTPS",
            target=evidence_target,
            observed_at=observed_at,
        )
    if not token.strip():
        return _blocked("未从指定环境变量取得访问令牌", target=evidence_target, observed_at=observed_at)
    if not _REFERENCE.fullmatch(expected_tenant_id.strip()):
        return _blocked("expected_tenant_id 格式无效", target=evidence_target, observed_at=observed_at)
    if expected_auth_mode not in {None, "dev", "oidc"}:
        return _blocked("expected_auth_mode 必须为 dev 或 oidc", target=evidence_target, observed_at=observed_at)

    scheme, host, port, base_path = parsed_target
    target_name = evidence_target
    transport = "https" if scheme == "https" else "local_http"
    payloads: dict[str, object] = {}
    checks: dict[str, str] = {"transport": "passed"}
    checks.update({name: "not_run" for name, _ in _ENDPOINTS})
    if target_name in {"pilot", "production"} and (transport != "https" or _local_or_ambiguous_host(host)):
        checks["transport"] = "failed"
        return _result(
            False,
            host,
            checks,
            target=target_name,
            observed_at=observed_at,
            transport=transport,
            tenant_id=expected_tenant_id,
            reason="pilot/production 工作区必须使用非本机 HTTPS endpoint",
        )
    for name, suffix in _ENDPOINTS:
        payload, error = _get_json(
            scheme,
            host,
            port,
            f"{base_path}{suffix}",
            token,
            timeout_seconds,
        )
        if error:
            checks[name] = "failed"
            return _result(
                False,
                host,
                checks,
                target=target_name,
                observed_at=observed_at,
                transport=transport,
                tenant_id=expected_tenant_id,
                reason=f"{name} 只读探针失败：{error}",
            )
        payloads[name] = payload
        checks[name] = "passed"

    health = payloads["health"]
    principal = payloads["auth"]
    runtime = payloads["runtime"]
    counterparties = payloads["counterparties"]
    contract = payloads["decision_contract"]
    scope = runtime.get("scope") if isinstance(runtime, dict) else None
    database = runtime.get("database") if isinstance(runtime, dict) else None
    runtime_config = runtime.get("runtime") if isinstance(runtime, dict) else None
    valid = {
        "health": isinstance(health, dict) and health.get("status") == "ok" and health.get("service") == "supplier-risk-api",
        "auth": isinstance(principal, dict)
        and principal.get("tenant_id") == expected_tenant_id
        and isinstance(principal.get("client_id"), str)
        and bool(_REFERENCE.fullmatch(principal.get("client_id", ""))),
        "runtime": isinstance(runtime, dict)
        and runtime.get("schema_version") == "workspace-runtime-diagnostic-v1"
        and runtime.get("status") == "ready"
        and isinstance(scope, dict) and isinstance(database, dict) and isinstance(runtime_config, dict)
        and isinstance(principal, dict)
        and scope.get("tenant_id") == expected_tenant_id
        and scope.get("client_id") == principal.get("client_id")
        and database.get("at_head") is True,
        "counterparties": isinstance(counterparties, list)
        and bool(counterparties)
        and all(
            isinstance(item, dict) and item.get("tenant_id") == expected_tenant_id
            and isinstance(item.get("id"), str) and bool(item["id"].strip())
            for item in counterparties
        ),
        "decision_contract": isinstance(contract, dict)
        and contract.get("tenant_id") == expected_tenant_id
        and isinstance(contract.get("contract_version"), str) and bool(contract["contract_version"].strip())
        and isinstance(contract.get("models"), list) and bool(contract["models"])
        and all(isinstance(item, dict) and isinstance(item.get("key"), str) and bool(item["key"].strip()) for item in contract["models"])
        and isinstance(contract.get("pipelines"), list) and bool(contract["pipelines"])
        and all(isinstance(item, dict) and isinstance(item.get("code"), str) and bool(item["code"].strip()) for item in contract["pipelines"]),
    }
    if expected_auth_mode is not None:
        valid["runtime"] = bool(
            valid["runtime"] and runtime_config.get("auth_mode") == expected_auth_mode
        )
    runtime_summary = {
        "environment": runtime_config.get("environment") if isinstance(runtime_config, dict) else None,
        "auth_mode": runtime_config.get("auth_mode") if isinstance(runtime_config, dict) else None,
        "database_dialect": database.get("dialect") if isinstance(database, dict) else None,
        "migration_at_head": database.get("at_head") if isinstance(database, dict) else None,
    }
    environment = str(runtime_summary["environment"] or "").lower()
    database_dialect = str(runtime_summary["database_dialect"] or "").lower()
    if target_name in {"pilot", "production"}:
        valid["runtime"] = bool(
            valid["runtime"]
            and runtime_summary["auth_mode"] == "oidc"
            and database_dialect == "postgresql"
            and environment in ({"production"} if target_name == "production" else {"staging", "production"})
        )
    for name, passed in valid.items():
        checks[name] = "passed" if passed else "failed"
    failed = [name for name, passed in valid.items() if not passed]
    if failed:
        return _result(
            False,
            host,
            checks,
            target=target_name,
            observed_at=observed_at,
            transport=transport,
            tenant_id=expected_tenant_id,
            client_id=principal.get("client_id") if isinstance(principal, dict) else None,
            runtime=runtime_summary,
            reason=f"运行中工作区契约不符合预期：{', '.join(failed)}",
        )

    return {
        **_result(
            True,
            host,
            checks,
            target=target_name,
            observed_at=observed_at,
            transport=transport,
        ),
        "tenant_id": expected_tenant_id,
        "client_id": principal["client_id"],
        "runtime": runtime_summary,
        "counterparty_count": len(counterparties),
        "decision_contract": {
            "contract_version": contract.get("contract_version"),
            "model_count": len(contract["models"]),
            "pipeline_count": len(contract["pipelines"]),
        },
    }


def _safe_target(value: str) -> tuple[str, str, int, str] | None:
    try:
        parsed = urlparse(value.strip())
        scheme = parsed.scheme.lower()
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError:
        return None
    path = parsed.path.rstrip("/")
    if (
        scheme not in {"http", "https"}
        or not host
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or not path.endswith("/api/v1")
        or (scheme == "http" and host not in _LOCAL_HOSTS)
    ):
        return None
    return scheme, host, port, path


def _get_json(
    scheme: str,
    host: str,
    port: int,
    path: str,
    token: str,
    timeout_seconds: int,
) -> tuple[object | None, str | None]:
    connection: http.client.HTTPConnection | http.client.HTTPSConnection | None = None
    try:
        deadline = time.monotonic() + timeout_seconds
        if scheme == "https":
            connection = http.client.HTTPSConnection(
                host, port, timeout=timeout_seconds, context=ssl.create_default_context()
            )
        else:
            connection = http.client.HTTPConnection(host, port, timeout=timeout_seconds)
        connection.request(
            "GET",
            path,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {token}",
            },
        )
        response = connection.getresponse()
        if response.status != 200:
            return None, f"HTTP {response.status}"
        raw = bytearray()
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None, "响应读取超时"
            if connection.sock is not None:
                connection.sock.settimeout(remaining)
            block = response.read1(min(65536, _MAX_RESPONSE_BYTES + 1 - len(raw)))
            if not block:
                if response.length is not None and response.length != 0:
                    return None, "响应内容不完整"
                break
            raw.extend(block)
            if len(raw) > _MAX_RESPONSE_BYTES:
                return None, "响应超过大小限制"
        payload = json.loads(raw.decode("utf-8"))
        return payload, None
    except (OSError, http.client.HTTPException, UnicodeDecodeError, ValueError, RecursionError):
        return None, "连接或 JSON 契约无效"
    finally:
        if connection is not None:
            connection.close()


def _result(
    passed: bool,
    host: str,
    checks: dict[str, str],
    *,
    target: str,
    observed_at: str,
    transport: str = "unknown",
    tenant_id: str | None = None,
    client_id: str | None = None,
    runtime: dict[str, object] | None = None,
    reason: str | None = None,
) -> dict[str, object]:
    result: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "target": target,
        "observed_at": observed_at,
        "status": "passed" if passed else "blocked",
        "passed": passed,
        "endpoint_host": host,
        "transport": transport,
        "read_only": True,
        "checks": checks,
    }
    if tenant_id:
        result["tenant_id"] = tenant_id
    if client_id:
        result["client_id"] = client_id
    if runtime:
        result["runtime"] = runtime
    if reason:
        result["reason"] = reason
    return result


def _blocked(reason: str, *, target: str, observed_at: str) -> dict[str, object]:
    checks = {"transport": "failed"}
    checks.update({name: "not_run" for name, _ in _ENDPOINTS})
    return _result(False, "", checks, target=target, observed_at=observed_at, reason=reason)


def main() -> int:
    parser = argparse.ArgumentParser(description="只读验证已运行的租户工作区与前端 API 代理")
    parser.add_argument("--base-url", required=True, help="以 /api/v1 结尾的后端或前端同源 API 地址")
    parser.add_argument("--expected-tenant-id", required=True)
    parser.add_argument("--expected-auth-mode", choices=("dev", "oidc"))
    parser.add_argument("--target", choices=sorted(_TARGETS), default="development")
    parser.add_argument("--token-env", default="RISK_PLATFORM_SMOKE_TOKEN")
    parser.add_argument("--timeout-seconds", type=int, default=8, choices=range(1, 31), metavar="1-30")
    parser.add_argument("--output", type=Path, help="可选脱敏原始证据输出；拒绝覆盖已有文件")
    args = parser.parse_args()
    observed_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    if not _ENV_NAME.fullmatch(args.token_env):
        result = _blocked("token-env 必须是大写环境变量名", target=args.target, observed_at=observed_at)
    else:
        result = probe_running_workspace(
            args.base_url,
            token=os.getenv(args.token_env, ""),
            expected_tenant_id=args.expected_tenant_id,
            expected_auth_mode=args.expected_auth_mode,
            target=args.target,
            timeout_seconds=args.timeout_seconds,
        )
    rendered = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output:
        try:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8") as handle:
                handle.write(rendered)
        except FileExistsError:
            print(json.dumps({"status": "blocked", "reason": "output 已存在，拒绝覆盖"}, ensure_ascii=False))
            return 2
    print(rendered, end="")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
