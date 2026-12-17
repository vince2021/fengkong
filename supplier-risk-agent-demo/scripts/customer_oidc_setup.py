"""Value-free, filesystem-only preflight for the built-in OIDC adapter.

Never starts Node, imports JavaScript, opens sockets or creates evidence. File
availability cannot prove package integrity, runtime compatibility or login.
"""
from __future__ import annotations

import ipaddress
import os
from pathlib import Path
import platform
import re
from urllib.parse import urlsplit

from backend.evidence_json import read_evidence_json

SCRIPT_NAME = "customer_oidc_browser_adapter.cjs"
REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,127}")
NON_LOGIN_SECRETS = {"EVIDENCE_ED25519_PRIVATE_KEY", "RISK_PLATFORM_SMOKE_TOKEN", "GH_TOKEN"}
ACCOUNT_ROLES = {"operator": "risk_manager", "limited": "relationship_manager", "other_tenant": "risk_manager"}


def is_builtin_oidc(config):
    adapters = config.get("adapters") if isinstance(config, dict) else None
    adapter = adapters.get("oidc") if isinstance(adapters, dict) else None
    argv = adapter.get("argv") if isinstance(adapter, dict) else None
    return isinstance(argv, list) and any(isinstance(arg, str) and Path(arg).name == SCRIPT_NAME for arg in argv[1:])


def _ref(value):
    return isinstance(value, str) and REFERENCE.fullmatch(value) is not None


def _read_json(path, limit):
    try:
        if not path.is_file() or path.is_symlink() or path.stat().st_size > limit:
            return None
        with path.open("rb") as handle:
            raw = handle.read(limit + 1)
        return read_evidence_json(raw) if len(raw) <= limit else None
    except (OSError, ValueError, RecursionError):
        return None


def read_browser_config_snapshot(env):
    """Read one UTF-8 snapshot for validation and execution by the browser."""
    try:
        raw = env.get("CUSTOMER_OIDC_BROWSER_CONFIG", "")
        path = Path(raw)
        if not raw or not path.is_absolute() or path.is_symlink() or not path.is_file():
            return None, None
        with path.open("rb") as handle:
            content = handle.read(65537)
        if len(content) > 65536:
            return None, None
        payload = read_evidence_json(content.decode("utf-8"))
        return (payload, content) if isinstance(payload, dict) else (None, None)
    except (OSError, ValueError, TypeError, RecursionError):
        return None, None


def _origin(value, root=False):
    if not isinstance(value, str) or not value or value.strip() != value or "\\" in value:
        return None
    try:
        url = urlsplit(value)
        host = (url.hostname or "").rstrip(".").lower()
        if url.scheme != "https" or not host or url.username or url.password or url.query or url.fragment:
            return None
        if root and url.path not in ("", "/"):
            return None
        if host == "localhost" or host.endswith(".localhost"):
            return None
        try:
            address = ipaddress.ip_address(host)
            address = getattr(address, "ipv4_mapped", None) or address
            if address.is_loopback or address.is_unspecified or (address.version == 4 and str(address).startswith("0.")):
                return None
        except ValueError:
            # Numeric/short IPv4 forms are normalized by Node's URL parser.
            # Reject ambiguous forms without performing DNS resolution.
            if host.startswith(("127.", "0.")) or re.fullmatch(r"[0-9.]+", host) or host.startswith("0x"):
                return None
        return host, url.port or 443
    except ValueError:
        return None


def _package(script, name, env):
    # Conservative local Node lookup: script ancestors then explicit NODE_PATH.
    # Do not execute require()/npm or claim to emulate custom Node loaders.
    try:
        script = script.resolve()
    except (OSError, ValueError, RuntimeError):
        return None
    locations = [parent / "node_modules" for parent in script.parent.parents]
    locations.insert(0, script.parent / "node_modules")
    locations += [Path(value) for value in env.get("NODE_PATH", "").split(os.pathsep) if value and Path(value).is_absolute()]
    for location in locations:
        package = location / name
        if (package / "package.json").is_file():
            return package
    return None


def _browser_available(env, core):
    explicit = env.get("CUSTOMER_OIDC_BROWSER_EXECUTABLE", "")
    if explicit:
        browser = Path(explicit)
        return browser.is_absolute() and browser.is_file() and os.access(browser, os.X_OK)
    if core is None:
        return False
    manifest = _read_json(core / "browsers.json", 65536)
    rows = manifest.get("browsers") if isinstance(manifest, dict) else None
    if not isinstance(rows, list):
        return False
    descriptor = next((row for row in rows if isinstance(row, dict) and row.get("name") == "chromium-headless-shell"), None)
    if not descriptor or descriptor.get("revisionOverrides") or not isinstance(descriptor.get("revision"), str) or not descriptor["revision"].isdigit():
        return False
    system, arch = platform.system(), platform.machine().lower()
    relative = {
        ("Darwin", "arm64"): "chrome-headless-shell-mac-arm64/chrome-headless-shell",
        ("Darwin", "x86_64"): "chrome-headless-shell-mac-x64/chrome-headless-shell",
        ("Linux", "x86_64"): "chrome-headless-shell-linux64/chrome-headless-shell",
        ("Linux", "aarch64"): "chrome-headless-shell-linux64/chrome-headless-shell",
        ("Windows", "amd64"): "chrome-headless-shell-win64/chrome-headless-shell.exe",
    }.get((system, arch))
    cache = env.get("PLAYWRIGHT_BROWSERS_PATH")
    if cache == "0":
        base = core / ".local-browsers"
    elif cache:
        base = Path(cache)
        if not base.is_absolute():
            return False
    else:
        home = env.get("USERPROFILE" if system == "Windows" else "HOME", "")
        if not home or not Path(home).is_absolute():
            return False
        if system == "Darwin":
            base = Path(home) / "Library/Caches/ms-playwright"
        elif system == "Linux":
            base = Path(env.get("XDG_CACHE_HOME") or str(Path(home) / ".cache")) / "ms-playwright"
        elif system == "Windows" and env.get("LOCALAPPDATA"):
            base = Path(env["LOCALAPPDATA"]) / "ms-playwright"
        else:
            return False
    if relative is None or not base.is_absolute():
        return False
    browser = base / ("chromium_headless_shell-" + descriptor["revision"]) / relative
    return browser.is_file() and os.access(browser, os.X_OK)


def inspect_oidc_setup(config, env, check, *, browser_snapshot=None):
    """Return known static checks, using runner scope rather than inherited scope."""
    if not is_builtin_oidc(config):
        return []
    checks = []
    add = lambda key, valid, action: checks.append(check("oidc_browser_" + key, bool(valid), action))
    adapter = config["adapters"]["oidc"]
    argv = adapter["argv"]
    valid_argv = len(argv) == 2 and isinstance(argv[1], str) and "\x00" not in argv[1] and Path(argv[1]).name == SCRIPT_NAME
    add("invocation", valid_argv, "内置入口使用 [node, 绝对CJS路径]，不传rehearsal或shell参数；自定义MFA入口按客户合同维护。")
    script = Path(argv[1]) if valid_argv else Path(SCRIPT_NAME)
    add("script", valid_argv and script.is_absolute() and script.is_file(), "内置浏览器脚本须是存在的绝对路径。")
    payload, _ = read_browser_config_snapshot(env) if browser_snapshot is None else browser_snapshot
    add("config_file", isinstance(payload, dict), "配置CUSTOMER_OIDC_BROWSER_CONFIG为非符号链接的绝对JSON普通文件，最大64KiB。")
    data = payload if isinstance(payload, dict) else {}
    fields = {"config_version", "app_url", "issuer", "client_id", "environment", "accounts", "selectors", "refresh_timeout_seconds"}
    add("config_contract", data.get("config_version") == "customer-oidc-browser-config-v1" and set(data) == fields and _ref(data.get("client_id")) and _ref(data.get("environment")), "使用浏览器配置模板，替换占位值，引用使用安全字符串；凭据不写入JSON。")
    app, issuer = _origin(data.get("app_url"), True), _origin(data.get("issuer"))
    add("endpoints", app and issuer and app != issuer, "使用不同origin的非本机HTTPS平台根地址和issuer，无账号、query或fragment。")
    window, timeout = data.get("refresh_timeout_seconds"), adapter.get("timeout_seconds", 300)
    add("timeout", type(window) is int and 1 <= window <= 3600 and type(timeout) is int and window < timeout <= 3600,
        "真实刷新等待窗口为1至3600整数；runner总timeout须更长，并为三个登录及退出预留时间。")
    selectors = data.get("selectors")
    add("selectors", isinstance(selectors, dict) and set(selectors) == {"username", "password", "submit"} and all(isinstance(value, str) and 0 < len(value) <= 256 for value in selectors.values()), "提供issuer单步表单的三个非空CSS选择器；静态检查不证明选择器有效。")
    accounts = data.get("accounts")
    accounts = accounts if isinstance(accounts, dict) else {}
    scope_ok = set(accounts) == set(ACCOUNT_ROLES)
    subjects = []
    login_pairs = {}
    for kind, role in ACCOUNT_ROLES.items():
        account = accounts.get(kind)
        account = account if isinstance(account, dict) else {}
        valid = set(account) == {"subject", "tenant_id", "role", "username_env", "password_env"} and account.get("role") == role and _ref(account.get("subject")) and _ref(account.get("tenant_id"))
        scope_ok = scope_ok and valid
        subjects.append(account.get("subject"))
        tenant = account.get("tenant_id")
        scope_ok = scope_ok and ((tenant != config.get("tenant_id")) if kind == "other_tenant" else (tenant == config.get("tenant_id")))
        refs = [account.get(key) for key in ("username_env", "password_env")]
        refs_ok = all(isinstance(name, str) and ENV_NAME.fullmatch(name) and name not in NON_LOGIN_SECRETS for name in refs)
        add(kind + "_credential_refs", refs_ok, "使用专用浏览器登录变量；不要引用证据签名私钥、工作区探针令牌或 GitHub 令牌。")
        credentials = refs_ok and all(isinstance(env.get(name), str) and env[name].strip() for name in refs)
        add(kind + "_credential", credentials, "由受控secret store注入该账号配置引用的用户名和密码；不要写入命令或诊断。")
        if credentials:
            login_pairs[kind] = tuple(env[name] for name in refs)
    add("account_scope", scope_ok and len(set(subjects)) == 3, "三个不同subject：主租户risk_manager、relationship_manager及异租户risk_manager，使用单一角色。")
    for kind, pair in login_pairs.items():
        if sum(other == pair for other in login_pairs.values()) > 1:
            add(kind + "_credential_reused", False, "此测试身份的用户名和密码与另一测试身份完全相同；分别注入独立账号的凭据。")
    package = _package(script, "playwright", env) if script.is_absolute() else None
    core = _package(package / "index.js", "playwright-core", env) if package else None
    info = _read_json(package / "package.json", 65536) if package else None
    core_info = _read_json(core / "package.json", 65536) if core else None
    package_ok = isinstance(info, dict) and info.get("name") == "playwright" and (package / "index.js").is_file()
    core_ok = isinstance(core_info, dict) and core_info.get("name") == "playwright-core" and (core / "index.js").is_file()
    add("package_files", package_ok and core_ok and isinstance(info.get("version"), str) and bool(info["version"]) and info["version"] == core_info.get("version"), "预装匹配版本的playwright/playwright-core文件；使用脚本可见的node_modules或绝对NODE_PATH。静态检查不导入包。")
    add("executable", _browser_available(env, core), "预装匹配Chromium headless shell，或设置绝对CUSTOMER_OIDC_BROWSER_EXECUTABLE；检查仅确认文件及执行权限。")
    return checks
