"""Synthetic local Git sources verify OIDC config custody; no customer login."""
from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

from scripts import customer_evidence_ci as ci
from scripts import customer_evidence_runner as runner
from test_customer_evidence_ci import setup as ci_setup, _git_fixture, _output, _save
from test_customer_oidc_setup import browser_setup
from test_customer_evidence_runner import _config


def _wire(ci_setup, browser_setup):
    root, config, env = ci_setup
    browser_config, browser_env, data = browser_setup
    config["adapters"]["oidc"] = browser_config["adapters"]["oidc"]
    env.update(browser_env, CUSTOMER_OIDC_BROWSER_CONFIG_PATH="browser.json")
    _git_fixture(root, "add", "--", "browser.json")
    _save(ci_setup)
    return root, config, env, data


def test_ci_browser_check_uses_approved_config_and_does_not_execute(ci_setup, browser_setup, monkeypatch):
    root, _, env, _ = _wire(ci_setup, browser_setup)
    env["CUSTOMER_CI_MODE"] = "check"
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("check mode executed"))
    monkeypatch.setattr(ci.tempfile, "TemporaryDirectory", lambda *a, **k: pytest.fail("check mode wrote snapshot"))
    result = ci.run_ci(root, env=env)
    assert result["status"] == "configured" and not result["safe_for_upload"]
    assert not result["configuration"]["adapters_executed"]
    assert not _output(root).exists()


def _wire_workspace(config, env, url):
    config["adapters"]["workspace"] = {"argv": [sys.executable, "-m", "scripts.customer_workspace_adapter"]}
    env.update(PYTHONPATH=str(Path(runner.__file__).resolve().parents[1]),
               CUSTOMER_WORKSPACE_BASE_URL=url, RISK_PLATFORM_SMOKE_TOKEN="private-workspace-token")


@pytest.mark.parametrize("url", ["https://different.example/api/v1", "https://app.example:444/api/v1",
                                 "https://app.example/other/api/v1"])
def test_mixed_deployment_origin_blocks_ci_and_direct_runner(ci_setup, browser_setup, monkeypatch, url):
    root, config, env, _ = _wire(ci_setup, browser_setup)
    _wire_workspace(config, env, url)
    _save(ci_setup)
    monkeypatch.setattr(runner, "_run_adapter", lambda *a, **k: pytest.fail("different origin executed"))
    result = ci.run_ci(root, env=env)
    assert result["status"] == "blocked" and not result["safe_for_upload"]
    assert result["configuration"]["failed"] == ["oidc_workspace_origin"]
    assert url not in json.dumps(result) and "private-workspace-token" not in json.dumps(result)
    with pytest.raises(runner.WorkspaceOriginMismatch, match="^oidc_workspace_origin$"):
        runner.run_customer_evidence(ci._bound_config(config, env, "gha-223-2"), _output(root), env=env)
    assert not _output(root).exists()


@pytest.mark.parametrize("builtin_workspace", [False, True])
def test_browser_uses_one_validated_config_snapshot(browser_setup, tmp_path, monkeypatch, builtin_workspace):
    config, env, _ = browser_setup
    if builtin_workspace:
        _wire_workspace(config, env, "https://APP.example:443/api/v1/")
    assert runner.inspect_runner_setup(config, env=env)["status"] == "configured"
    original = Path(env["CUSTOMER_OIDC_BROWSER_CONFIG"])
    checked_bytes = original.read_bytes()
    read_snapshot = runner.read_browser_config_snapshot
    reads = []
    seen = []
    run_adapter = runner._run_adapter

    def read_then_change(environment):
        reads.append(True)
        snapshot = read_snapshot(environment)
        original.write_text("{}")
        return snapshot

    def check_config(adapter, *, cwd, env):
        if cwd.name == "workspace":
            assert "CUSTOMER_OIDC_BROWSER_CONFIG" not in env
            assert "OPERATOR_PASSWORD" not in env
            return {"status": "failed", "reason_code": "adapter_nonzero_exit"}
        assert env["OPERATOR_PASSWORD"] == "must-not-leak-credential"
        snapshot = Path(env["CUSTOMER_OIDC_BROWSER_CONFIG"])
        assert snapshot != original and snapshot.stat().st_mode & 0o777 == 0o600
        assert snapshot.read_bytes() == checked_bytes
        seen.append(snapshot)
        # Emit the standard synthetic OIDC payload without starting a browser.
        return run_adapter(_config()["adapters"]["oidc"], cwd=cwd, env=env)

    monkeypatch.setattr(runner, "read_browser_config_snapshot", read_then_change)
    monkeypatch.setattr(runner, "_run_adapter", check_config)
    output = tmp_path / "run"
    result = runner.run_customer_evidence(config, output, env=env)
    assert result["status"] == "blocked"
    assert [item["status"] for item in result["adapters"]] == ["completed", "failed"]
    assert len(reads) == 1
    assert len(seen) == 1 and not seen[0].exists()
    assert {item.name for item in output.iterdir()} == {"runner-summary.json"}


@pytest.mark.parametrize("mutation,reason", [
    ("missing-path", "controlled_file_required"),
    ("untracked", "controlled_file_not_in_commit"),
    ("modified", "controlled_file_content_mismatch"),
    ("symlink", "controlled_file_symlink"),
    ("absolute", "controlled_file_path_invalid"),
    ("traversal", "controlled_file_path_invalid"),
])
def test_ci_refuses_browser_config_without_current_commit_custody(ci_setup, browser_setup, monkeypatch, mutation, reason):
    root, _, env, data = _wire(ci_setup, browser_setup)
    if mutation == "missing-path": env.pop("CUSTOMER_OIDC_BROWSER_CONFIG_PATH")
    elif mutation == "untracked":
        (root / "untracked.json").write_text(json.dumps(data))
        env["CUSTOMER_OIDC_BROWSER_CONFIG_PATH"] = "untracked.json"
    elif mutation == "modified": (root / "browser.json").write_text(json.dumps({**data, "environment": "changed"}))
    elif mutation == "symlink":
        (root / "link.json").symlink_to(root / "browser.json")
        env["CUSTOMER_OIDC_BROWSER_CONFIG_PATH"] = "link.json"
    elif mutation == "absolute": env["CUSTOMER_OIDC_BROWSER_CONFIG_PATH"] = str(root / "browser.json")
    elif mutation == "traversal": env["CUSTOMER_OIDC_BROWSER_CONFIG_PATH"] = "../browser.json"
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("invalid config executed"))
    result = ci.run_ci(root, env=env)
    assert result["status"] == "blocked"
    assert result["adapters_executed"] is result["safe_for_upload"] is False
    source_check = next(check for check in result["configuration"]["checks"] if check["key"] == "oidc_controlled_config_source")
    assert (source_check["status"], source_check["reason_code"]) == ("failed", reason)
    assert not _output(root).exists()


def test_ci_missing_browser_credential_blocks_before_execution(ci_setup, browser_setup, monkeypatch):
    root, _, env, _ = _wire(ci_setup, browser_setup)
    env.pop("OTHER_TENANT_PASSWORD")
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("missing credential executed"))
    result = ci.run_ci(root, env=env)
    assert result["status"] == "blocked" and not result["safe_for_upload"]
    assert "oidc_browser_other_tenant_credential" in result["configuration"]["failed"]
    assert not _output(root).exists()


@pytest.mark.parametrize("mode", ["check", "execute"])
def test_ci_reused_browser_login_is_diagnosed_without_executing(ci_setup, browser_setup, monkeypatch, mode):
    root, _, env, _ = _wire(ci_setup, browser_setup)
    env.update(CUSTOMER_CI_MODE=mode, OTHER_TENANT_USER=env["OPERATOR_USER"],
               OTHER_TENANT_PASSWORD=env["OPERATOR_PASSWORD"])
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("reused login executed"))
    result = ci.run_ci(root, env=env)
    assert result["status"] == "blocked"
    assert result["adapters_executed"] is result["safe_for_upload"] is result["release_authorized"] is False
    assert set(result["configuration"]["failed"]) == {
        "oidc_browser_operator_credential_reused", "oidc_browser_other_tenant_credential_reused",
    }
    text = json.dumps(result)
    assert env["OPERATOR_USER"] not in text and env["OPERATOR_PASSWORD"] not in text
    assert not _output(root).exists()


def test_ci_rechecks_browser_config_changed_during_preflight(ci_setup, browser_setup, monkeypatch):
    root, _, env, data = _wire(ci_setup, browser_setup)
    original = ci.inspect_runner_setup
    def mutate(*args, **kwargs):
        result = original(*args, **kwargs)
        (root / "browser.json").write_text(json.dumps({**data, "environment": "changed-after-check"}))
        return result
    monkeypatch.setattr(ci, "inspect_runner_setup", mutate)
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("changed config executed"))
    with pytest.raises(ci.CIError, match="controlled_file_content_mismatch"):
        ci.run_ci(root, env=env)
    assert not _output(root).exists()


def test_ci_execute_supplies_verified_snapshot_not_later_checkout_bytes(ci_setup, browser_setup, monkeypatch):
    root, _, env, data = _wire(ci_setup, browser_setup)
    seen = []
    def inspect_snapshot(config, output, **options):
        snapshot = Path(options["env"]["CUSTOMER_OIDC_BROWSER_CONFIG"])
        assert snapshot != root / "browser.json" and snapshot.is_absolute()
        assert snapshot.stat().st_mode & 0o777 == 0o600
        # Simulate a later checkout mutation: the adapter still sees precisely
        # the previously verified committed bytes through its private snapshot.
        (root / "browser.json").write_text(json.dumps({**data, "environment": "later-change"}))
        assert json.loads(snapshot.read_text()) == data
        seen.append(snapshot)
        return {"status": "blocked", "release_authorized": False}
    monkeypatch.setattr(ci, "run_customer_evidence", inspect_snapshot)
    result = ci.run_ci(root, env=env)
    assert result["status"] == "blocked" and not result["safe_for_upload"]
    assert len(seen) == 1 and not seen[0].exists()
    assert str(root) not in json.dumps(result)


def test_ci_workflow_binds_fixed_browser_variables_and_secret_names():
    workflow = Path(__file__).resolve().parents[2] / ".github/workflows/customer-evidence.yml"
    text = workflow.read_text()
    for name in ("CUSTOMER_OIDC_BROWSER_CONFIG_PATH", "CUSTOMER_OIDC_BROWSER_EXECUTABLE"):
        assert name + ": ${{ vars." + name + " }}" in text
    for name in ("OPERATOR", "LIMITED", "OTHER"):
        for kind in ("USER", "PASSWORD"):
            key = "CUSTOMER_OIDC_" + name + "_" + kind
            assert key + ": ${{ secrets." + key + " }}" in text
    assert "NODE_PATH: ${{ vars.CUSTOMER_OIDC_NODE_PATH }}" in text
    assert "PLAYWRIGHT_BROWSERS_PATH: ${{ vars.CUSTOMER_OIDC_BROWSERS_PATH }}" in text


@pytest.mark.parametrize("reference", ["CUSTOMER_BACKUP_ADAPTER_CREDENTIAL", "CUSTOMER_EXECUTION_ID"])
def test_credential_scope_conflict_blocks_offline_and_execution(browser_setup, tmp_path, monkeypatch, reference):
    config, env, data = browser_setup
    data["accounts"]["operator"]["password_env"] = reference
    env[reference] = "credential-value-sentinel"
    Path(env["CUSTOMER_OIDC_BROWSER_CONFIG"]).write_text(json.dumps(data))
    monkeypatch.setattr(runner, "_run_adapter", lambda *a, **k: pytest.fail("credential scope conflict must not execute"))
    output = tmp_path / "new" / "run"
    static = runner.inspect_runner_setup(config, env=env)
    assert static["status"] == "blocked"
    assert static["failed"] == ["adapter_credential_scope"]
    with pytest.raises(runner.RunnerSetupBlocked) as error:
        runner.run_customer_evidence(config, output, env=env)
    assert error.value.diagnostic["failed"] == static["failed"]
    assert "credential-value-sentinel" not in json.dumps([static, error.value.diagnostic])
    assert not output.parent.exists()


@pytest.mark.parametrize("change", [None, "missing", "different"])
def test_ci_binds_uploaded_summary_to_approved_browser_bytes(ci_setup, browser_setup, monkeypatch, change):
    from hashlib import sha256

    root, _, env, _ = _wire(ci_setup, browser_setup)
    expected = sha256((root / "browser.json").read_bytes()).hexdigest()
    launch = runner._run_adapter
    real_runner = ci.run_customer_evidence

    def synthetic_launch(adapter, *, cwd, env):
        if cwd.name == "oidc":
            adapter = _config()["adapters"]["oidc"]
        return launch(adapter, cwd=cwd, env=env)

    def run_and_check(config, output, **options):
        summary = real_runner(config, output, **options)
        assert summary["status"] == "completed"
        assert summary["adapter_config_hashes"] == {"oidc": expected}
        if change is not None:
            path = output / "runner-summary.json"
            summary = json.loads(path.read_text())
            if change == "missing":
                summary.pop("adapter_config_hashes")
            else:
                summary["adapter_config_hashes"]["oidc"] = "f" * 64
            summary["summary_hash"] = runner.runner_summary_hash(summary)
            path.write_text(json.dumps(summary))
        return summary

    monkeypatch.setattr(runner, "_run_adapter", synthetic_launch)
    monkeypatch.setattr(ci, "run_customer_evidence", run_and_check)
    if change is None:
        result = ci.run_ci(root, env=env)
        assert result["safe_for_upload"] is True
        assert result["runner"]["adapter_config_hashes"] == {"oidc": expected}
    else:
        with pytest.raises(ci.CIError, match="^ci_adapter_config_scope_mismatch$"):
            ci.run_ci(root, env=env)
