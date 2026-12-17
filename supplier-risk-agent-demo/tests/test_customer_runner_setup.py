"""Offline diagnostics plus actual subprocess failures with synthetic output."""
from __future__ import annotations

import json
from pathlib import Path
import socket
import sys

import pytest

from scripts import customer_evidence_runner as runner
from scripts.verify_release_artifact_safety import verify_artifacts
from test_customer_evidence_runner import _config, _signed_options


ROOT = Path(__file__).resolve().parents[1]


def _builtin(config):
    config["adapters"]["workspace"] = {"argv": [sys.executable, "-m", "scripts.customer_workspace_adapter"]}
    return config


def _environment():
    return {"PYTHONPATH": str(ROOT), "CUSTOMER_WORKSPACE_BASE_URL": "https://customer.example/api/v1",
            "RISK_PLATFORM_SMOKE_TOKEN": "synthetic-access-value"}


def test_setup_does_not_spawn_probe_import_or_create_evidence(tmp_path, monkeypatch):
    options, _ = _signed_options(tmp_path)
    options["env"].update(_environment())
    def forbidden(*args, **kwargs):
        raise AssertionError("offline setup cannot perform external execution")
    monkeypatch.setattr(runner.subprocess, "Popen", forbidden)
    monkeypatch.setattr(runner.tempfile, "TemporaryDirectory", forbidden)
    monkeypatch.setattr(runner, "intake_customer_evidence", forbidden)
    monkeypatch.setattr(socket, "socket", forbidden)
    before = set(tmp_path.iterdir())
    result = runner.inspect_runner_setup(_builtin(_config("production")), **options)
    assert result["status"] == "configured", result
    assert result["failed"] == []
    assert not result["release_authorized"] and not result["adapters_executed"] and not result["external_checks_performed"]
    assert set(tmp_path.iterdir()) == before
    rendered = json.dumps(result)
    assert options["env"]["EVIDENCE_ED25519_PRIVATE_KEY"] not in rendered
    assert options["env"]["RISK_PLATFORM_SMOKE_TOKEN"] not in rendered
    assert str(tmp_path) not in rendered and str(ROOT) not in rendered


def test_multiple_config_problems_are_reported_without_values(tmp_path):
    config = _config("production")
    config.update(tenant_id="<private-tenant-placeholder>", release_batch_id="<private-batch>")
    config["adapters"].pop("backup")
    config["private_key_unknown_field"] = "secret-config-must-not-appear"
    config["adapters"]["oidc"] = {"argv": ["/private-customer-location/missing-tool"], "timeout_seconds": False}
    result = runner.inspect_runner_setup(config, env={})
    assert result["status"] == "blocked"
    assert set(result["failed"]) >= {"config_fields", "tenant_id", "release_batch_id", "backup_adapter", "oidc_timeout", "oidc_executable",
                                     "signing_material", "trust_directory", "trust_anchor"}
    serialized = json.dumps(result)
    for private in ("private_key_unknown_field", "secret-config-must-not-appear", "private-customer-location", "private-tenant-placeholder", "private-batch"):
        assert private not in serialized
    path = tmp_path / "diagnostics.json"
    path.write_text(serialized)
    assert verify_artifacts({"setup": path})["status"] == "passed"


@pytest.mark.parametrize("change,key", [
    ("target_object", "target"), ("adapters_list", "adapters"), ("adapter_string", "oidc_adapter_fields"),
    ("argv_string", "oidc_argv"), ("argv_null", "oidc_argv"), ("argv_nul", "oidc_argv"),
    ("timeout_bool", "oidc_timeout"), ("identity_unknown", "deployment_identity"),
])
def test_diagnostics_and_execution_share_invalid_config_contract(change, key):
    config = _config()
    if change == "target_object": config["target"] = {"private": "value"}
    elif change == "adapters_list": config["adapters"] = []
    elif change == "adapter_string": config["adapters"]["oidc"] = "private command"
    elif change == "argv_string": config["adapters"]["oidc"]["argv"] = "private shell command"
    elif change == "argv_null": config["adapters"]["oidc"]["argv"] = [None]
    elif change == "argv_nul": config["adapters"]["oidc"]["argv"] = ["bad\x00command"]
    elif change == "timeout_bool": config["adapters"]["oidc"]["timeout_seconds"] = True
    else: config["deployment_identity"]["private_field"] = "hidden"
    result = runner.inspect_runner_setup(config, env={})
    assert key in result["failed"]
    with pytest.raises(ValueError):
        runner.validate_config(config)
    assert "private command" not in json.dumps(result) and "private_field" not in json.dumps(result)


@pytest.mark.parametrize("change,key", [("relative_executable", "oidc_executable"), ("relative_script", "oidc_script"),
                                       ("missing_script", "oidc_script"), ("not_executable", "oidc_executable")])
def test_fresh_working_directory_path_errors_are_identified(tmp_path, monkeypatch, change, key):
    monkeypatch.chdir(tmp_path)
    config = _config()
    script = tmp_path / "customer.py"
    script.write_text("raise AssertionError('must not run')")
    if change == "relative_executable":
        config["adapters"]["oidc"]["argv"] = ["./customer.py"]
    elif change == "relative_script":
        config["adapters"]["oidc"]["argv"] = [sys.executable, "customer.py"]
    elif change == "missing_script":
        config["adapters"]["oidc"]["argv"] = [sys.executable, str(tmp_path / "missing.py")]
    else:
        config["adapters"]["oidc"]["argv"] = [str(script)]
    assert key in runner.inspect_runner_setup(config, env={})["failed"]


@pytest.mark.parametrize("env_key,value,check", [
    ("PYTHONPATH", ".", "workspace_module_path"), ("PYTHONPATH", "", "workspace_module_path"),
    ("CUSTOMER_WORKSPACE_BASE_URL", "http://localhost:8000/api/v1", "workspace_endpoint"),
    ("CUSTOMER_WORKSPACE_BASE_URL", "https://customer.example/api/v1?credential=hidden", "workspace_endpoint"),
    ("RISK_PLATFORM_SMOKE_TOKEN", "  ", "workspace_credential"),
])
def test_builtin_workspace_dependencies_are_checked_without_network(env_key, value, check):
    env = _environment()
    env[env_key] = value
    result = runner.inspect_runner_setup(_builtin(_config()), env=env)
    assert check in result["failed"]
    assert "credential=hidden" not in json.dumps(result)


@pytest.mark.parametrize("arguments", [
    ["-c", "raise AssertionError('private-command-must-not-run')", "-m", "scripts.customer_workspace_adapter"],
    ["-m", "scripts.customer_workspace_adapter", "--extra-private-argument"],
    [str(ROOT / "scripts/customer_workspace_adapter.py")],
    ["-m", "scripts.customer_workspace_adapter"],
])
def test_builtin_workspace_invocation_is_exact_and_offline(arguments, monkeypatch):
    config = _builtin(_config())
    config["adapters"]["workspace"]["argv"] = [sys.executable, *arguments]
    def forbidden(*args, **kwargs):
        pytest.fail("static invocation check must not spawn or connect")
    monkeypatch.setattr(runner.subprocess, "Popen", forbidden)
    monkeypatch.setattr(socket, "socket", forbidden)
    result = runner.inspect_runner_setup(config, env=_environment())
    valid = arguments == ["-m", "scripts.customer_workspace_adapter"]
    assert (result["status"] == "configured") is valid
    assert ("workspace_invocation" not in result["failed"]) is valid
    assert result["adapters_executed"] is result["external_checks_performed"] is False
    rendered = json.dumps(result)
    assert "private-command-must-not-run" not in rendered
    assert "extra-private-argument" not in rendered
    assert str(ROOT) not in rendered


def test_pilot_unsigned_local_setup_is_not_promoted_to_trusted_ci_evidence():
    result = runner.inspect_runner_setup(_config(), env={})
    assert result["status"] == "configured"
    assert next(check for check in result["checks"] if check["key"] == "signing_material")["status"] == "not_configured"
    assert result["purpose"] == "runner_configuration_diagnostic" and not result["release_authorized"]
    assert not result["adapters_executed"]


def test_successful_setup_diagnostic_cannot_be_used_as_executed_customer_evidence(tmp_path):
    from scripts.pilot_release_gate import evaluate_report
    diagnostic = runner.inspect_runner_setup(_config(), env={})
    assert diagnostic["status"] == "configured"
    assert evaluate_report(diagnostic, target="pilot")[0] is False
    config = _config()
    config["adapters"]["oidc"] = {"argv": [sys.executable, "-c",
        "import os,pathlib,sys; pathlib.Path(os.environ['CUSTOMER_EVIDENCE_OUTPUT']).write_text(sys.argv[1])", json.dumps(diagnostic)]}
    result = runner.run_customer_evidence(config, tmp_path / "run", env={})
    assert result["status"] == "blocked"
    assert result["adapters"][0]["reason_code"] == "adapter_payload_invalid"
    assert not (tmp_path / "run/evidence").exists()


@pytest.mark.parametrize("failure,check", [("partial", "signing_material"), ("bad_key", "signing_key"),
                                         ("hash", "trust_directory_content"), ("key_id", "signing_trust")])
def test_signing_defects_report_safe_repair_and_still_block_execution(tmp_path, failure, check):
    options, _ = _signed_options(tmp_path)
    if failure == "partial": options["env"].pop("EVIDENCE_SIGNING_KEY_ID")
    elif failure == "bad_key": options["env"]["EVIDENCE_ED25519_PRIVATE_KEY"] = "private-unsupported-key"
    elif failure == "hash": options["expected_trust_directory_hash"] = "0" * 64
    else: options["env"]["EVIDENCE_SIGNING_KEY_ID"] = "private-unknown-key-id"
    result = runner.inspect_runner_setup(_config("production"), **options)
    assert check in result["failed"]
    with pytest.raises(ValueError):
        runner.run_customer_evidence(_config("production"), tmp_path / "must-not-exist", **options)
    assert not (tmp_path / "must-not-exist").exists()
    assert "private-unsupported-key" not in json.dumps(result) and "private-unknown-key-id" not in json.dumps(result)


@pytest.mark.parametrize("failed_check", list(runner._OIDC_ACTIONS))
@pytest.mark.parametrize("exit_code", [0, 9])
def test_failed_oidc_subprocess_reports_current_attempt_checks_and_stops_followups(tmp_path, failed_check, exit_code):
    config = _config("production")
    payload = {"schema_version": "oidc-e2e-evidence-v1", "passed": False, "tenant_id": config["tenant_id"],
               "test_run_id": config["execution_id"], "checks": {key: "failed" if key == failed_check else "not_run" for key in runner._OIDC_ACTIONS},
               "reason": "private-browser-error", "username": "private-user", "raw_response": "private-token"}
    payload["checks"]["private-check"] = "failed"
    script = "import os,pathlib,sys; pathlib.Path(os.environ['CUSTOMER_EVIDENCE_OUTPUT']).write_text(sys.argv[1]); sys.exit(int(sys.argv[2]))"
    config["adapters"]["oidc"] = {"argv": [sys.executable, "-c", script, json.dumps(payload), str(exit_code)]}
    options, _ = _signed_options(tmp_path)
    result = runner.run_customer_evidence(config, tmp_path / "run", **options)
    assert result["status"] == "blocked" and result["release_authorized"] is False
    assert result["not_run"] == ["backup", "workspace"]
    assert len(result["adapters"]) == 1
    failed = result["adapters"][0]
    assert failed["reason_code"] == ("adapter_nonzero_exit" if exit_code else "adapter_payload_invalid")
    assert failed["diagnostics"]["failed_checks"] == [failed_check]
    assert failed["diagnostics"]["not_run_checks"] == [key for key in runner._OIDC_ACTIONS if key != failed_check]
    assert failed["diagnostics"]["actions"] == [{"check": failed_check, "action": runner._OIDC_ACTIONS[failed_check]}]
    assert sorted(path.name for path in (tmp_path / "run").iterdir()) == ["runner-summary.json"]
    raw = (tmp_path / "run/runner-summary.json").read_text()
    for private in ("private-browser-error", "private-user", "private-token", "private-check", str(tmp_path)):
        assert private not in raw
    assert verify_artifacts({"summary": tmp_path / "run/runner-summary.json"})["status"] == "passed"


@pytest.mark.parametrize("mutation", ["tenant", "attempt", "missing_attempt", "rehearsal", "scope_override", "success", "unknown_status", "symlink", "oversize"])
def test_oidc_failure_diagnostic_rejects_other_attempts_and_unsafe_payloads(tmp_path, mutation):
    config = _config()
    payload = {"schema_version": "oidc-e2e-evidence-v1", "passed": False, "tenant_id": config["tenant_id"],
               "test_run_id": config["execution_id"], "checks": {"token_refresh": "failed"}}
    if mutation == "tenant": payload["tenant_id"] = "other-tenant"
    elif mutation == "attempt": payload["test_run_id"] = "old-attempt"
    elif mutation == "missing_attempt": payload.pop("test_run_id")
    elif mutation == "rehearsal": payload["schema_version"] = "oidc-browser-rehearsal-v1"
    elif mutation == "scope_override": payload["evidence_scope"] = "local-synthetic-rehearsal"
    elif mutation == "success": payload["passed"] = True
    elif mutation == "unknown_status": payload["checks"]["token_refresh"] = "private-failure"
    path = tmp_path / "payload.json"
    path.write_text(json.dumps(payload) if mutation != "oversize" else " " * (runner._MAX_PAYLOAD_BYTES + 1))
    if mutation == "symlink":
        link = tmp_path / "link.json"; link.symlink_to(path); path = link
    assert runner._failure_checks(path, config, "oidc-e2e-evidence-v1", runner._OIDC_ACTIONS, kind_with_execution="oidc") is None


def test_failed_workspace_subprocess_retains_only_safe_check_names(tmp_path):
    config = _config("production")
    payload = {"schema_version": "running-workspace-smoke-v1", "passed": False, "target": "production", "tenant_id": "tenant-a",
               "checks": {"transport": "passed", "auth": "failed", "runtime": "not_run", "private_unknown_check": "failed"},
               "reason": "credential-secret-in-private-log", "private_key": "must-not-copy", "raw_response": {"private": "business-detail"}}
    script = "import json,os,pathlib,sys; pathlib.Path(os.environ['CUSTOMER_EVIDENCE_OUTPUT']).write_text(sys.argv[1]); sys.exit(9)"
    config["adapters"]["workspace"] = {"argv": [sys.executable, "-c", script, json.dumps(payload)]}
    options, _ = _signed_options(tmp_path)
    result = runner.run_customer_evidence(config, tmp_path / "run", **options)
    assert result["status"] == "blocked" and result["not_run"] == ["backup"]
    failed = result["adapters"][-1]
    assert failed["reason_code"] == "adapter_nonzero_exit" and failed["exit_code"] == 9
    assert failed["diagnostics"]["failed_checks"] == ["auth"]
    assert failed["diagnostics"]["not_run_checks"] == ["runtime"]
    assert failed["action"] and failed["diagnostics"]["actions"][0]["action"]
    raw = (tmp_path / "run/runner-summary.json").read_text()
    for private in ("credential-secret", "must-not-copy", "private_unknown_check", "business-detail", str(tmp_path)):
        assert private not in raw
    assert not (tmp_path / "run/evidence").exists()
    assert verify_artifacts({"summary": tmp_path / "run/runner-summary.json"})["status"] == "passed"


@pytest.mark.parametrize("change", ["tenant", "target", "schema", "success", "unknown_status", "symlink", "oversize"])
def test_workspace_diagnostic_does_not_accept_unscoped_or_unsafe_payload(tmp_path, change):
    path = tmp_path / "payload.json"
    payload = {"schema_version": "running-workspace-smoke-v1", "passed": False, "target": "pilot", "tenant_id": "tenant-a", "checks": {"auth": "failed"}}
    if change == "tenant": payload["tenant_id"] = "other-tenant"
    elif change == "target": payload["target"] = "production"
    elif change == "schema": payload["schema_version"] = "other"
    elif change == "success": payload["passed"] = True
    elif change == "unknown_status": payload["checks"]["auth"] = "private-unknown-status"
    path.write_text(json.dumps(payload))
    if change == "symlink":
        link = tmp_path / "link.json"
        link.symlink_to(path)
        path = link
    elif change == "oversize": path.write_bytes(b"x" * (2 * 1024 * 1024 + 1))
    assert runner._workspace_failure(path, _config()) is None


@pytest.mark.parametrize("exit_code", [0, 9])
@pytest.mark.parametrize("attempt", ["current", "previous", "missing"])
def test_failed_backup_exposes_safe_checks_but_never_handoff(tmp_path, exit_code, attempt):
    config = _config("production")
    payload = {"schema_version": "backup-restore-evidence-v1", "passed": False, "tenant_id": "tenant-a",
               "checks": {"backup_created": "passed", "checksum_verified": "passed", "restore_completed": "failed",
                          "migration_head_verified": "not_run", "decision_smoke": "not_run", "private_check": "failed"},
               "reason_code": "private-customer-error", "database_url": "private-connection-string",
               "archive_path": str(tmp_path), "raw_response": "private-business-detail"}
    if attempt != "missing":
        payload["execution_id"] = config["execution_id"] if attempt == "current" else "private-previous-attempt"
    script = "import os,pathlib,sys; pathlib.Path(os.environ['CUSTOMER_EVIDENCE_OUTPUT']).write_text(sys.argv[1]); sys.exit(int(sys.argv[2]))"
    config["adapters"]["backup"] = {"argv": [sys.executable, "-c", script, json.dumps(payload), str(exit_code)]}
    options, _ = _signed_options(tmp_path)
    result = runner.run_customer_evidence(config, tmp_path / "run", **options)
    assert result["status"] == "blocked" and not result["release_authorized"]
    failed = result["adapters"][-1]
    assert failed["kind"] == "backup" and failed["exit_code"] == exit_code
    assert failed["reason_code"] == ("adapter_nonzero_exit" if exit_code else "adapter_payload_invalid")
    if attempt == "current":
        assert failed["diagnostics"]["failed_checks"] == ["restore_completed"]
        assert failed["diagnostics"]["not_run_checks"] == ["migration_head_verified", "decision_smoke"]
        assert failed["diagnostics"]["actions"] == [{"check": "restore_completed", "action": runner._BACKUP_ACTIONS["restore_completed"]}]
    else:
        assert "diagnostics" not in failed
        assert "不证明远端事务已回滚" in failed["action"]
    assert sorted(path.name for path in (tmp_path / "run").iterdir()) == ["runner-summary.json"]
    raw = (tmp_path / "run/runner-summary.json").read_text()
    for private in ("private_check", "private-customer-error", "private-connection-string", "private-business-detail", "private-previous-attempt", str(tmp_path)):
        assert private not in raw
    assert verify_artifacts({"summary": tmp_path / "run/runner-summary.json"})["status"] == "passed"


@pytest.mark.parametrize("change", ["tenant", "rehearsal", "success", "unknown_status", "unknown_check", "symlink", "oversize", "malformed", "checks_list"])
def test_backup_failure_diagnostic_rejects_unscoped_or_unsafe_payload(tmp_path, change):
    path = tmp_path / "payload.json"
    payload = {"schema_version": "backup-restore-evidence-v1", "passed": False, "tenant_id": "tenant-a", "checks": {"restore_completed": "failed"}}
    payload["execution_id"] = _config()["execution_id"]
    if change == "tenant": payload["tenant_id"] = "other-tenant"
    elif change == "rehearsal": payload["schema_version"] = "postgres-backup-rehearsal-v1"
    elif change == "success": payload["passed"] = True
    elif change == "unknown_status": payload["checks"]["restore_completed"] = "private-status"
    elif change == "unknown_check": payload["checks"] = {"private-check": "failed"}
    elif change == "checks_list": payload["checks"] = ["restore_completed"]
    path.write_text(json.dumps(payload))
    if change == "symlink":
        link = tmp_path / "link.json"
        link.symlink_to(path)
        path = link
    elif change == "oversize": path.write_bytes(b"x" * (2 * 1024 * 1024 + 1))
    elif change == "malformed": path.write_text("not-json")
    assert runner._failure_checks(path, _config(), "backup-restore-evidence-v1", runner._BACKUP_ACTIONS, kind_with_execution="backup") is None


def test_configuration_cli_never_publishes_evidence(tmp_path, monkeypatch, capsys):
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(_config()))
    monkeypatch.setattr(sys, "argv", ["runner", "--check-config", "--config", str(config_path)])
    monkeypatch.delenv("EVIDENCE_ED25519_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("EVIDENCE_SIGNING_KEY_ID", raising=False)
    assert runner.main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["purpose"] == "runner_configuration_diagnostic" and not result["adapters_executed"]
    assert sorted(path.name for path in tmp_path.iterdir()) == ["config.json"]
    monkeypatch.setattr(sys, "argv", ["runner", "--check-config", "--config", str(config_path), "--output-dir", str(tmp_path / "run")])
    assert runner.main() == 2
    assert "configuration_check_cannot_publish_evidence" in capsys.readouterr().out
    assert not (tmp_path / "run").exists()


def test_template_check_identifies_all_unconfigured_inputs_without_running(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["runner", "--check-config", "--config", str(ROOT / "docs/evidence-templates/customer-evidence-runner-config-v1.json")])
    for key in ("EVIDENCE_ED25519_PRIVATE_KEY", "EVIDENCE_SIGNING_KEY_ID", "CUSTOMER_WORKSPACE_BASE_URL", "RISK_PLATFORM_SMOKE_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    assert runner.main() == 2
    result = json.loads(capsys.readouterr().out)
    assert set(result["failed"]) >= {"tenant_id", "release_batch_id", "execution_id", "commit_sha", "deployment_identity",
                                     "signing_material", "trust_directory", "trust_anchor", "workspace_endpoint", "workspace_credential"}
    assert not result["external_checks_performed"]


@pytest.mark.parametrize(("content", "failed_check"), [
    (None, "config_file"), (b"private-config: invalid", "config_json"), (b"\xff", "config_json"),
])
def test_precheck_reports_unreadable_or_malformed_config(tmp_path, monkeypatch, capsys, content, failed_check):
    config_path = tmp_path / "private-config.json"
    if content is not None:
        config_path.write_bytes(content)
    monkeypatch.setattr(sys, "argv", ["runner", "--check-config", "--config", str(config_path)])
    assert runner.main() == 2
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["status"] == "blocked"
    assert result["failed"] == [failed_check]
    assert result["checks"][0]["action"]
    assert result["adapters_executed"] is result["external_checks_performed"] is result["release_authorized"] is False
    assert "private-config" not in captured.out + captured.err

@pytest.mark.parametrize("case", ["workspace_credentials", "backup_executable"])
def test_execute_reports_later_setup_failure_before_any_adapter_or_output(tmp_path, monkeypatch, capsys, case):
    config = _config()
    if case == "workspace_credentials":
        _builtin(config)
        monkeypatch.setenv("PYTHONPATH", str(ROOT))
        monkeypatch.setenv("CUSTOMER_WORKSPACE_BASE_URL", "https://customer.example/api/v1")
        monkeypatch.delenv("RISK_PLATFORM_SMOKE_TOKEN", raising=False)
        check = "workspace_credential"
    else:
        config["adapters"]["backup"] = {"argv": [str(tmp_path / "private-missing-backup")]}
        check = "backup_executable"
    for key in ("EVIDENCE_ED25519_PRIVATE_KEY", "EVIDENCE_SIGNING_KEY_ID"):
        monkeypatch.delenv(key, raising=False)
    path = tmp_path / "runner.json"
    path.write_text(json.dumps(config))
    output = tmp_path / "fresh-parent" / "run"
    monkeypatch.setattr(sys, "argv", ["customer_evidence_runner", "--config", str(path), "--output-dir", str(output)])

    def unexpected_adapter(*args, **kwargs):
        pytest.fail("No adapter should start when a later adapter fails offline setup")

    monkeypatch.setattr(runner, "_run_adapter", unexpected_adapter)
    assert runner.main() == 2
    raw = capsys.readouterr().out
    diagnostic = json.loads(raw)
    assert diagnostic["status"] == "blocked"
    assert check in diagnostic["failed"]
    assert not diagnostic["adapters_executed"] and not diagnostic["external_checks_performed"]
    assert not output.parent.exists()
    assert str(tmp_path) not in raw


@pytest.mark.parametrize("step,reason,check,expected", [
    ("provider_response", "oidc_browser_logout_failed", "logout", "IdP 的拒绝记录"),
    ("return_to_app", "oidc_browser_logout_failed", "logout", "反向代理路由"),
    ("provider_callback", "oidc_browser_logout_failed", "logout", "实际请求平台退出回调"),
    ("local_session", "oidc_browser_logout_failed", "logout", "本地会话是否清除"),
    ("anonymous_request", "oidc_browser_logout_failed", "logout", "是否返回 401"),
    ("private-step", "oidc_browser_logout_failed", "logout", None),
    (["private-step"], "oidc_browser_logout_failed", "logout", None),
    ("provider_response", "private-reason", "logout", None),
    ("provider_response", "oidc_browser_logout_failed", "login", None),
])
def test_oidc_logout_handoff_does_not_copy_raw_subprocess_diagnostics(tmp_path, step, reason, check, expected):
    config = _config("production")
    payload = {"schema_version": "oidc-e2e-evidence-v1", "passed": False,
               "tenant_id": config["tenant_id"], "test_run_id": config["execution_id"],
               "checks": {check: "failed"}, "logout_failure_step": step, "reason_code": reason,
               "logout_ui_state": "private-page-state", "logout_session_present": True}
    script = "import os,pathlib,sys; pathlib.Path(os.environ['CUSTOMER_EVIDENCE_OUTPUT']).write_text(sys.argv[1]); sys.exit(1)"
    config["adapters"]["oidc"] = {"argv": [sys.executable, "-c", script, json.dumps(payload)]}
    options, _ = _signed_options(tmp_path)
    result = runner.run_customer_evidence(config, tmp_path / "run", **options)
    assert result["status"] == "blocked" and result["release_authorized"] is False
    assert result["not_run"] == ["backup", "workspace"]
    diagnostic = result["adapters"][0]["diagnostics"]
    if expected:
        assert diagnostic["logout_failure_step"] == step
        assert expected in diagnostic["actions"][0]["action"]
    else:
        assert "logout_failure_step" not in diagnostic
        assert diagnostic["actions"] == [{"check": check, "action": runner._OIDC_ACTIONS[check]}]
    report = tmp_path / "run/runner-summary.json"
    raw = report.read_text()
    for marker in ("private-step", "private-reason", "private-page-state", "logout_session_present"):
        assert marker not in raw
    assert verify_artifacts({"summary": report})["status"] == "passed"
    assert sorted(path.name for path in report.parent.iterdir()) == ["runner-summary.json"]
