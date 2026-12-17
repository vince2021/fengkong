"""Filesystem-only readiness, malformed input and cross-language contract checks."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys

import pytest

from scripts import customer_evidence_runner as runner
from scripts import customer_oidc_setup as setup
from test_customer_evidence_runner import _config

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def browser_setup(tmp_path):
    config = _config()
    config["adapters"]["oidc"] = {"argv": [sys.executable, str(ROOT / "scripts" / setup.SCRIPT_NAME)], "timeout_seconds": 600}
    # A Node-named executable is not required for static file checking: no
    # interpreter is run here. Real Node/Playwright is separately opt-in tested.
    browser = tmp_path / "chromium"
    browser.write_text("raise AssertionError('offline must not execute')")
    browser.chmod(0o700)
    modules = tmp_path / "modules"
    for name in ("playwright", "playwright-core"):
        package = modules / name
        package.mkdir(parents=True)
        (package / "package.json").write_text(json.dumps({"name": name, "version": "1.0.0"}))
        (package / "index.js").write_text("throw Error('offline must not import')")
    data = {"config_version": "customer-oidc-browser-config-v1", "app_url": "https://app.example", "issuer": "https://id.example/realm",
            "client_id": "platform-console", "environment": "customer-pilot", "refresh_timeout_seconds": 180,
            "selectors": {"username": "input[name=username]", "password": "input[name=password]", "submit": "button"}, "accounts": {}}
    env = {"NODE_PATH": str(modules), "CUSTOMER_OIDC_BROWSER_EXECUTABLE": str(browser),
           "CUSTOMER_OIDC_BROWSER_CONFIG": str(tmp_path / "browser.json")}
    for kind, role in setup.ACCOUNT_ROLES.items():
        username, password = kind.upper() + "_USER", kind.upper() + "_PASSWORD"
        data["accounts"][kind] = {"subject": "subject-" + kind, "tenant_id": "tenant-b" if kind == "other_tenant" else "tenant-a",
                                  "role": role, "username_env": username, "password_env": password}
        env[username], env[password] = "synthetic-" + kind, "must-not-leak-credential"
    Path(env["CUSTOMER_OIDC_BROWSER_CONFIG"]).write_text(json.dumps(data))
    return config, env, data


def _save(env, data):
    Path(env["CUSTOMER_OIDC_BROWSER_CONFIG"]).write_text(json.dumps(data))


def _checks(config, env):
    return setup.inspect_oidc_setup(config, env, runner._setup_check)


def _failed(config, env):
    return {item["key"] for item in _checks(config, env) if item["status"] == "failed"}


def test_offline_builtin_check_never_executes_imports_probes_or_writes(browser_setup, tmp_path, monkeypatch):
    config, env, _ = browser_setup
    def forbidden(*args, **kwargs):
        pytest.fail("offline check performed execution, network or evidence creation")
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(runner.tempfile, "TemporaryDirectory", forbidden)
    monkeypatch.setattr(runner, "intake_customer_evidence", forbidden)
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    report = runner.inspect_runner_setup(config, env=env)
    assert report["status"] == "configured", report
    assert report["adapters_executed"] is report["external_checks_performed"] is report["release_authorized"] is False
    assert {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()} == before
    text = json.dumps(report)
    assert str(tmp_path) not in text and "must-not-leak" not in text and "subject-operator" not in text
    assert not _failed(config, env)


@pytest.mark.parametrize("mutation,key", [
    ("missing-config", "config_file"), ("relative-config", "config_file"), ("symlink-config", "config_file"),
    ("large-config", "config_file"), ("bad-json", "config_file"), ("array", "config_file"),
    ("missing-credential", "operator_credential"), ("blank-credential", "limited_credential"),
    ("signing-key-as-credential", "operator_credential"),
    ("same-tenant", "account_scope"), ("wrong-role", "account_scope"), ("same-subject", "account_scope"),
    ("inline-password", "account_scope"), ("unknown-config-field", "config_contract"),
    ("missing-package", "package_files"), ("version-mismatch", "package_files"),
    ("missing-browser", "executable"), ("non-executable-browser", "executable"),
    ("relative-browser", "executable"), ("timeout", "timeout"), ("bool-window", "timeout"),
    ("bad-selector", "selectors"), ("rehearsal-argv", "invocation"), ("relative-script", "script"),
    ("nul-script", "script"),
])
def test_dependency_failures_are_specific_and_value_free(browser_setup, tmp_path, mutation, key):
    config, env, data = browser_setup
    config_path = Path(env["CUSTOMER_OIDC_BROWSER_CONFIG"])
    if mutation == "missing-config": env.pop("CUSTOMER_OIDC_BROWSER_CONFIG")
    elif mutation == "relative-config": env["CUSTOMER_OIDC_BROWSER_CONFIG"] = "browser.json"
    elif mutation == "symlink-config":
        link = tmp_path / "link.json"
        link.symlink_to(config_path)
        env["CUSTOMER_OIDC_BROWSER_CONFIG"] = str(link)
    elif mutation == "large-config": config_path.write_text(" " * 65537)
    elif mutation == "bad-json": config_path.write_text("private-invalid-json")
    elif mutation == "array": config_path.write_text("[]")
    elif mutation == "missing-credential": env.pop("OPERATOR_PASSWORD")
    elif mutation == "blank-credential": env["LIMITED_PASSWORD"] = "   "
    elif mutation == "signing-key-as-credential":
        data["accounts"]["operator"]["password_env"] = "EVIDENCE_ED25519_PRIVATE_KEY"
        env["EVIDENCE_ED25519_PRIVATE_KEY"] = "never-forwarded-to-adapter"
    elif mutation == "same-tenant": data["accounts"]["other_tenant"]["tenant_id"] = "tenant-a"
    elif mutation == "wrong-role": data["accounts"]["limited"]["role"] = "risk_manager"
    elif mutation == "same-subject": data["accounts"]["limited"]["subject"] = data["accounts"]["operator"]["subject"]
    elif mutation == "inline-password": data["accounts"]["operator"]["password"] = "private-inline-password"
    elif mutation == "unknown-config-field": data["private-unknown-field"] = "private-config-value"
    elif mutation == "missing-package": env["NODE_PATH"] = str(tmp_path / "missing")
    elif mutation == "version-mismatch":
        (Path(env["NODE_PATH"]) / "playwright-core/package.json").write_text(json.dumps({"name": "playwright-core", "version": "2.0.0"}))
    elif mutation == "missing-browser": env["CUSTOMER_OIDC_BROWSER_EXECUTABLE"] = str(tmp_path / "missing-browser")
    elif mutation == "non-executable-browser": Path(env["CUSTOMER_OIDC_BROWSER_EXECUTABLE"]).chmod(0o600)
    elif mutation == "relative-browser": env["CUSTOMER_OIDC_BROWSER_EXECUTABLE"] = "chromium"
    elif mutation == "timeout": config["adapters"]["oidc"]["timeout_seconds"] = data["refresh_timeout_seconds"]
    elif mutation == "bool-window": data["refresh_timeout_seconds"] = True
    elif mutation == "bad-selector": data["selectors"]["submit"] = False
    elif mutation == "rehearsal-argv": config["adapters"]["oidc"]["argv"].append("--rehearsal")
    elif mutation == "relative-script": config["adapters"]["oidc"]["argv"][1] = "scripts/" + setup.SCRIPT_NAME
    elif mutation == "nul-script": config["adapters"]["oidc"]["argv"][1] = "/private\0/" + setup.SCRIPT_NAME
    if mutation not in ("symlink-config", "large-config", "bad-json", "array"):
        _save({**env, "CUSTOMER_OIDC_BROWSER_CONFIG": str(config_path)}, data)
    checks = _checks(config, env)
    assert "oidc_browser_" + key in {item["key"] for item in checks if item["status"] == "failed"}
    rendered = json.dumps(checks)
    assert str(tmp_path) not in rendered and "private-" not in rendered and "must-not-leak" not in rendered


@pytest.mark.parametrize("name", ["EVIDENCE_ED25519_PRIVATE_KEY", "RISK_PLATFORM_SMOKE_TOKEN", "GH_TOKEN"])
@pytest.mark.parametrize("field", ["username_env", "password_env"])
def test_reserved_secrets_are_not_browser_credentials(browser_setup, name, field):
    config, env, data = browser_setup
    data["accounts"]["operator"][field] = name
    env[name] = "private-credential-sentinel"
    _save(env, data)
    checks = _checks(config, env)
    assert "oidc_browser_operator_credential_refs" in {item["key"] for item in checks if item["status"] == "failed"}
    assert "private-credential-sentinel" not in json.dumps(checks)


@pytest.mark.parametrize("host", ["127.0.0.2", "127.1", "2130706433", "0x7f000001", "0.0.0.0", "localhost.", "login.localhost", "[::1]", "[::ffff:127.0.0.1]"])
def test_static_and_node_both_reject_local_customer_targets(browser_setup, host):
    config, env, data = browser_setup
    data["app_url"] = "https://" + host
    _save(env, data)
    assert "oidc_browser_endpoints" in _failed(config, env)
    node = shutil.which("node")
    if node:
        node_env = {**env, "CUSTOMER_EXECUTION_ID": config["execution_id"], "CUSTOMER_EVIDENCE_TENANT_ID": config["tenant_id"], "CUSTOMER_EVIDENCE_TARGET": config["target"]}
        code = "const x=JSON.parse(require('fs').readFileSync(0,'utf8'));try {require('./scripts/customer_oidc_browser_adapter.cjs').validateConfig(x.config,x.env);process.exitCode=1;}catch{}"
        assert subprocess.run([node, "-e", code], cwd=ROOT, input=json.dumps({"config": data, "env": node_env}), text=True, capture_output=True, timeout=10).returncode == 0


@pytest.mark.parametrize("field", ["subject", "tenant_id", "role", "username_env", "password_env"])
@pytest.mark.parametrize("value", [None, 42, [], {}])
def test_malformed_account_types_are_blocked_without_exceptions(browser_setup, field, value):
    config, env, data = browser_setup
    data["accounts"]["operator"][field] = value
    _save(env, data)
    assert _failed(config, env)


def test_matching_cached_headless_shell_can_be_found_without_running_it(browser_setup, tmp_path, monkeypatch):
    config, env, _ = browser_setup
    env.pop("CUSTOMER_OIDC_BROWSER_EXECUTABLE")
    env["PLAYWRIGHT_BROWSERS_PATH"] = str(tmp_path / "browser-cache")
    core = Path(env["NODE_PATH"]) / "playwright-core"
    (core / "browsers.json").write_text(json.dumps({"browsers": [{"name": "chromium-headless-shell", "revision": "1234"}]}))
    monkeypatch.setattr(setup.platform, "system", lambda: "Linux")
    monkeypatch.setattr(setup.platform, "machine", lambda: "x86_64")
    browser = Path(env["PLAYWRIGHT_BROWSERS_PATH"]) / "chromium_headless_shell-1234/chrome-headless-shell-linux64/chrome-headless-shell"
    browser.parent.mkdir(parents=True)
    browser.write_text("not executed")
    browser.chmod(0o700)
    assert "oidc_browser_executable" not in _failed(config, env)
    browser.rename(browser.with_name("wrong-revision"))
    assert "oidc_browser_executable" in _failed(config, env)


@pytest.mark.skipif(not os.getenv("RUN_OIDC_DEPENDENCY_CHECK"), reason="Explicit check of operator-installed dependencies")
def test_real_preinstalled_packages_can_be_checked_without_execution(browser_setup, monkeypatch):
    config, env, _ = browser_setup
    env["NODE_PATH"] = os.environ["OIDC_SETUP_NODE_PATH"]
    env["CUSTOMER_OIDC_BROWSER_EXECUTABLE"] = os.environ["OIDC_SETUP_BROWSER_EXECUTABLE"]
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("dependency check started process"))
    monkeypatch.setattr(socket, "socket", lambda *a, **k: pytest.fail("dependency check opened socket"))
    assert _failed(config, env) == set()
