"""Real subprocess tests with synthetic payloads; never customer acceptance."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import errno
import json
import os
from pathlib import Path
import sys
import time

import pytest

from scripts import customer_evidence_runner as runner_module
from scripts.customer_evidence_runner import CONFIG_VERSION, main, run_customer_evidence, runner_config_hash, runner_summary_hash, validate_config, verify_runner_summary
from scripts.intake_customer_evidence import validate_intake_manifest
from scripts.pilot_readiness import build_report
from test_intake_customer_evidence import _trusted_directory, backup_payload, oidc_payload, workspace_payload


IDENTITY = {"image_digest": "sha256:" + "a" * 64, "commit_sha": "tested-commit", "migration_head": "20261001_0118"}
ADAPTER = """
import datetime, json, os, pathlib, sys
payload = json.loads(sys.argv[1])
assert 'EVIDENCE_ED25519_PRIVATE_KEY' not in os.environ
payload['tenant_id'] = os.environ['CUSTOMER_EVIDENCE_TENANT_ID']
if payload['schema_version'] == 'oidc-e2e-evidence-v1':
    payload['test_run_id'] = os.environ['CUSTOMER_EXECUTION_ID']
if payload['schema_version'] == 'backup-restore-evidence-v1':
    payload.setdefault('execution_id', os.environ['CUSTOMER_EXECUTION_ID'])
if payload['schema_version'] == 'running-workspace-smoke-v1':
    payload['observed_at'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
print('stdout-sensitive-value-must-not-leak')
print('stderr-sensitive-value-must-not-leak', file=sys.stderr)
pathlib.Path(os.environ['CUSTOMER_EVIDENCE_OUTPUT']).write_text(json.dumps(payload))
"""


def _adapter(payload):
    return {"argv": [sys.executable, "-c", ADAPTER, json.dumps(payload)], "timeout_seconds": 5}


def _config(target="pilot"):
    config = {
        "config_version": CONFIG_VERSION, "target": target, "tenant_id": "tenant-a",
        "release_batch_id": "run-223", "execution_id": "execution-223", "source": "synthetic-subprocess-test",
        "commit_sha": IDENTITY["commit_sha"], "deployment_identity": IDENTITY,
        "adapters": {"oidc": _adapter(oidc_payload()), "workspace": _adapter(workspace_payload(target=target))},
    }
    if target == "production":
        config["adapters"]["backup"] = _adapter(backup_payload())
    return copy.deepcopy(config)


def _signed_options(tmp_path):
    private, directory = _trusted_directory()
    # Keep the fixture valid regardless of the machine's current date.
    from backend.evidence_signing_trust import directory_hash
    directory["keys"][0]["not_before"] = "2020-01-01T00:00:00Z"
    directory["keys"][0]["not_after"] = "2099-01-01T00:00:00Z"
    directory["directory_hash"] = directory_hash(directory)
    path = tmp_path / "trust.json"
    path.write_text(json.dumps(directory))
    return {"env": {"EVIDENCE_ED25519_PRIVATE_KEY": private, "EVIDENCE_SIGNING_KEY_ID": "intake-test-key"},
            "trust_directory_path": path, "expected_trust_directory_hash": directory["directory_hash"]}, directory


def test_pilot_executes_fresh_outputs_and_accepts_optional_backup_absence(tmp_path, capsys):
    output = tmp_path / "run"
    result = run_customer_evidence(_config(), output, env={})
    assert result["status"] == "completed"
    assert result["release_authorized"] is False
    assert [entry["kind"] for entry in result["adapters"]] == ["oidc", "workspace"]
    assert result["not_run"] == []
    summary = json.loads((output / "runner-summary.json").read_text())
    assert summary["config_hash"] == runner_config_hash(_config())
    assert summary["summary_hash"] == runner_summary_hash(summary)
    assert verify_runner_summary(summary, expected_target="pilot", expected_tenant_id="tenant-a",
                                 expected_release_batch_id="run-223", expected_commit_sha=IDENTITY["commit_sha"],
                                 expected_manifest_hash=result["intake_manifest_hash"]) == (True, [])
    evidence = output / "evidence"
    manifest = json.loads((evidence / "intake-manifest.json").read_text())
    assert manifest["status"] == "accepted_with_warnings"
    assert validate_intake_manifest(manifest, evidence, target="pilot", expected_tenant_id="tenant-a", expected_release_batch_id="run-223") == (True, [])
    assert manifest["manifest_hash"] == result["intake_manifest_hash"]
    rendered = "".join(path.read_text() for path in output.rglob("*.json"))
    assert "stdout-sensitive-value" not in rendered + capsys.readouterr().out
    assert "stderr-sensitive-value" not in rendered
    assert str(tmp_path) not in rendered
    assert not list(output.rglob("*.payload.json"))
    # The runner cannot satisfy unrelated CI/database/execution requirements.
    readiness = build_report(evidence, intake_manifest=evidence / "intake-manifest.json", intake_target="pilot")
    assert readiness["pilot_status"] != "ready"


def test_runner_publish_failure_never_leaves_partial_output(tmp_path, monkeypatch):
    output = tmp_path / "run"
    def fail(stage, target):
        assert (stage / "runner-summary.json").is_file()
        raise OSError("synthetic publish failure")
    monkeypatch.setattr(runner_module, "_publish_directory_exclusive", fail)
    with pytest.raises(OSError):
        run_customer_evidence(_config(), output, env={})
    assert not output.exists()


def test_runner_cli_reports_unsupported_atomic_publication_without_paths(tmp_path, monkeypatch, capsys):
    config = tmp_path / "config.json"
    config.write_text(json.dumps(_config()))
    monkeypatch.setattr(sys, "argv", ["customer_evidence_runner", "--config", str(config), "--output-dir", str(tmp_path / "run")])
    def fail(*args, **kwargs):
        raise runner_module.AtomicPublicationError(errno.ENOTSUP)
    monkeypatch.setattr(runner_module, "run_customer_evidence", fail)
    assert runner_module.main() == 2
    stdout = capsys.readouterr().out
    assert json.loads(stdout)["reason_code"] == "publication_not_supported"
    assert str(tmp_path) not in stdout


def test_runner_cli_rejects_deep_config_without_traceback(tmp_path, monkeypatch, capsys):
    config = tmp_path / "config.json"
    config.write_text("[" * 2000 + "0" + "]" * 2000)
    monkeypatch.setattr(sys, "argv", ["customer_evidence_runner", "--config", str(config), "--check-config"])
    loads = json.loads
    def limited_loads(value, *args, **kwargs):
        if isinstance(value, str) and value.startswith("[["):
            raise RecursionError("synthetic parser depth")
        return loads(value, *args, **kwargs)
    monkeypatch.setattr(runner_module.json, "loads", limited_loads)
    assert runner_module.main() == 2
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["failed"] == ["config_json"]
    assert result["adapters_executed"] is False
    assert str(tmp_path) not in captured.out + captured.err


def test_production_executes_and_revalidates_trusted_signatures(tmp_path):
    options, directory = _signed_options(tmp_path)
    output = tmp_path / "run"
    result = run_customer_evidence(_config("production"), output, **options)
    assert result["status"] == "completed", result
    assert result["release_authorized"] is False
    evidence = output / "evidence"
    manifest = json.loads((evidence / "intake-manifest.json").read_text())
    assert manifest["status"] == "accepted"
    assert validate_intake_manifest(manifest, evidence, target="production", trusted_directory=directory, require_trusted_signature=True,
                                    expected_commit_sha=IDENTITY["commit_sha"], expected_tenant_id="tenant-a", expected_release_batch_id="run-223",
                                    expected_backup_migration_head=IDENTITY["migration_head"]) == (True, [])
    assert all(entry["exit_code"] == 0 for entry in result["adapters"])
    assert not list(output.rglob("*receipt*"))
    envelope_path = evidence / "oidc-e2e.json"
    envelope = json.loads(envelope_path.read_text())
    envelope["payload"]["test_run_id"] = "replacement"
    envelope_path.write_text(json.dumps(envelope))
    valid, failures = validate_intake_manifest(manifest, evidence, target="production", trusted_directory=directory, require_trusted_signature=True)
    assert not valid
    assert failures


@pytest.mark.parametrize("argv,reason", [
    ([sys.executable, "-c", "import sys; print('hidden-error'); sys.exit(7)"], "adapter_nonzero_exit"),
    ([sys.executable, "-c", "pass"], "adapter_output_missing_or_unsafe"),
    ([sys.executable, "-c", "import time; time.sleep(10)"], "adapter_timeout"),
    (None, "adapter_start_failed"),
    ([sys.executable, "-c", "import os,pathlib; pathlib.Path(os.environ['CUSTOMER_EVIDENCE_OUTPUT']).write_text('not-json')"], "adapter_output_unreadable"),
    ([sys.executable, "-c", "import os,pathlib; pathlib.Path(os.environ['CUSTOMER_EVIDENCE_OUTPUT']).write_text('[' * 2000 + '0' + ']' * 2000)"], "adapter_payload_invalid"),
    ([sys.executable, "-c", "import os,pathlib; pathlib.Path(os.environ['CUSTOMER_EVIDENCE_OUTPUT']).write_text('x' * (2*1024*1024+1))"], "adapter_output_too_large"),
    ([sys.executable, "-c", "import os,pathlib; pathlib.Path(os.environ['CUSTOMER_EVIDENCE_OUTPUT']).symlink_to('/etc/hosts')"], "adapter_output_missing_or_unsafe"),
])
def test_failed_adapter_blocks_all_handoff_and_later_commands(tmp_path, argv, reason):
    if argv is None:
        # It exists and is executable at setup time but the OS cannot launch it.
        executable = tmp_path / "bad-executable"
        executable.write_text("not an executable format")
        executable.chmod(0o700)
        argv = [str(executable)]
    config = _config()
    config["adapters"]["oidc"] = {"argv": argv, "timeout_seconds": 1}
    output = tmp_path / "run"
    result = run_customer_evidence(config, output, env={})
    assert result["status"] == "blocked"
    assert result["adapters"][0]["reason_code"] == reason
    assert result["not_run"] == ["workspace"]
    assert list(path.name for path in output.iterdir()) == ["runner-summary.json"]
    assert not list(tmp_path.glob(".customer-evidence-run-*"))


def test_runner_rejects_stale_backup_before_publishing_evidence(tmp_path):
    config = _config()
    config["adapters"]["backup"] = _adapter({**backup_payload(), "execution_id": "previous-attempt"})
    output = tmp_path / "run"
    summary = run_customer_evidence(config, output, env={})
    assert summary["status"] == "blocked"
    assert summary["adapters"][-1]["reason_code"] == "adapter_execution_id_mismatch"
    assert not (output / "evidence").exists()


def test_deep_failure_diagnostic_does_not_abort_blocked_handoff(tmp_path):
    config = _config()
    config["adapters"]["workspace"] = {"argv": [sys.executable, "-c", "import os,pathlib,sys; pathlib.Path(os.environ['CUSTOMER_EVIDENCE_OUTPUT']).write_text('[' * 2000 + '0' + ']' * 2000); sys.exit(1)"], "timeout_seconds": 5}
    output = tmp_path / "run"
    result = run_customer_evidence(config, output, env={})
    assert result["status"] == "blocked"
    assert result["adapters"][-1]["reason_code"] == "adapter_nonzero_exit"
    assert "diagnostics" not in result["adapters"][-1]
    assert json.loads((output / "runner-summary.json").read_text())["status"] == "blocked"


@pytest.mark.parametrize("reason", ["adapter_timeout", "adapter_nonzero_exit", "adapter_process_cleanup_failed"])
def test_backup_failure_without_payload_requires_target_review_before_retry(tmp_path, monkeypatch, reason):
    config = _config()
    config["adapters"]["backup"] = _adapter(backup_payload())
    original = runner_module._run_adapter
    def run(adapter, **kwargs):
        if adapter == config["adapters"]["backup"]:
            return {"status": "failed", "exit_code": None, "reason_code": reason}
        return original(adapter, **kwargs)
    monkeypatch.setattr(runner_module, "_run_adapter", run)
    output = tmp_path / "run"
    summary = run_customer_evidence(config, output, env={})
    backup = summary["adapters"][-1]
    assert backup["kind"] == "backup" and backup["reason_code"] == reason
    assert "diagnostics" not in backup
    assert "不证明远端事务已回滚" in backup["action"]
    assert "新的空恢复目标" in backup["action"]
    assert summary["status"] == "blocked" and summary["release_authorized"] is False
    assert list(output.iterdir()) == [output / "runner-summary.json"]
    assert json.loads((output / "runner-summary.json").read_text())["adapters"][-1]["action"] == backup["action"]


def test_parser_recursion_is_handled_in_output_and_failure_diagnostic(tmp_path, monkeypatch):
    path = tmp_path / "payload.json"
    path.write_text("[]")
    def fail(*args, **kwargs):
        raise RecursionError("synthetic parser depth")
    monkeypatch.setattr(runner_module.json, "loads", fail)
    payload, reason = runner_module._read_output(path, kind="oidc", config=_config(), started_at=datetime.now(timezone.utc))
    assert payload is None and reason == "adapter_output_unreadable"
    assert runner_module._workspace_failure(path, _config()) is None


def test_payload_validation_recursion_blocks_output(tmp_path, monkeypatch):
    path = tmp_path / "payload.json"
    path.write_text("{}")
    def fail(*args, **kwargs):
        raise RecursionError("synthetic validation depth")
    monkeypatch.setattr(runner_module, "validate_customer_payload", fail)
    payload, reason = runner_module._read_output(path, kind="oidc", config=_config(), started_at=datetime.now(timezone.utc))
    assert payload is None and reason == "adapter_payload_invalid"


@pytest.mark.skipif(os.name != "posix", reason="process group isolation requires POSIX")
@pytest.mark.parametrize("timeout", [False, True])
def test_runner_blocks_and_terminates_same_group_background_child(tmp_path, timeout):
    marker = tmp_path / "late-write"
    started = tmp_path / "child-started"
    child = "import pathlib,sys,time; pathlib.Path(sys.argv[2]).write_text('started'); time.sleep(2); pathlib.Path(sys.argv[1]).write_text('late')"
    parent = "import subprocess,sys,time; subprocess.Popen([sys.executable, '-c', sys.argv[1], sys.argv[2], sys.argv[3]]); "
    if timeout:
        parent += "time.sleep(10)"
    else:
        # Ensure the descendant really started before testing cleanup.
        parent += "exec('from pathlib import Path\\nwhile not Path(sys.argv[3]).exists(): time.sleep(0.01)')"
    config = _config()
    config["adapters"]["oidc"] = {"argv": [sys.executable, "-c", parent, child, str(marker), str(started)], "timeout_seconds": 1 if timeout else 5}
    # A timed-out identity check must also prevent a later restore attempt.
    config["adapters"]["backup"] = _adapter(backup_payload())
    output = tmp_path / "run"
    result = run_customer_evidence(config, output, env={})
    assert result["status"] == "blocked"
    assert result["adapters"][0]["reason_code"] == ("adapter_timeout" if timeout else "adapter_processes_remain")
    assert result["not_run"] == ["backup", "workspace"]
    assert list(output.iterdir()) == [output / "runner-summary.json"]
    assert started.read_text() == "started"
    time.sleep(2.2)
    assert not marker.exists()


@pytest.mark.skipif(os.name != "posix", reason="process group isolation requires POSIX")
def test_runner_blocks_when_process_group_cleanup_cannot_be_confirmed(tmp_path, monkeypatch):
    def fail(*args):
        raise PermissionError("private process detail")
    monkeypatch.setattr(runner_module.os, "killpg", fail)
    result = runner_module._run_adapter({"argv": [sys.executable, "-c", "pass"], "timeout_seconds": 5}, cwd=tmp_path, env={})
    assert result == {"status": "failed", "exit_code": 0, "reason_code": "adapter_process_cleanup_failed"}


@pytest.mark.parametrize("mutation,reason", [
    ("tenant", "adapter_payload_invalid"), ("scope", "adapter_execution_id_mismatch"),
    ("status", "adapter_payload_invalid"), ("secret", "adapter_payload_invalid"),
])
def test_success_exit_does_not_upgrade_bad_payload(tmp_path, mutation, reason):
    config = _config()
    script = ADAPTER
    if mutation == "tenant":
        script += "\npayload['tenant_id'] = 'tenant-b'\n"
    elif mutation == "scope":
        script += "\npayload['test_run_id'] = 'old-execution'\n"
    elif mutation == "status":
        script += "\npayload['checks']['login'] = 'failed'\n"
    else:
        script += "\npayload['access_token'] = 'credential-must-not-leak'\n"
    script += "pathlib.Path(os.environ['CUSTOMER_EVIDENCE_OUTPUT']).write_text(json.dumps(payload))\n"
    config["adapters"]["oidc"]["argv"][2] = script
    result = run_customer_evidence(config, tmp_path / "run", env={})
    assert result["adapters"][0]["exit_code"] == 0
    assert result["adapters"][0]["reason_code"] == reason
    assert result["status"] == "blocked"
    assert "credential-must-not-leak" not in (tmp_path / "run" / "runner-summary.json").read_text()


@pytest.mark.parametrize("future", [False, True])
def test_workspace_requires_current_observation_time(tmp_path, future):
    config = _config()
    script = ADAPTER + f"\npayload['observed_at'] = '{'2099' if future else '2020'}-01-01T00:00:00Z'\npathlib.Path(os.environ['CUSTOMER_EVIDENCE_OUTPUT']).write_text(json.dumps(payload))\n"
    config["adapters"]["workspace"]["argv"][2] = script
    result = run_customer_evidence(config, tmp_path / "run", env={})
    assert result["status"] == "blocked"
    assert result["adapters"][-1]["reason_code"] == "adapter_observation_time_invalid"


def test_backup_migration_must_match_deployment(tmp_path):
    config = _config("production")
    config["deployment_identity"]["migration_head"] = "different-head"
    options, _ = _signed_options(tmp_path)
    result = run_customer_evidence(config, tmp_path / "run", **options)
    assert result["status"] == "blocked"
    assert result["adapters"][-1]["reason_code"] == "adapter_migration_head_mismatch"
    assert not (tmp_path / "run" / "evidence").exists()


@pytest.mark.parametrize("failure", ["no_key", "wrong_hash", "revoked", "key_mismatch", "partial_key"])
def test_production_configuration_rejected_before_any_command(tmp_path, monkeypatch, failure):
    options, directory = _signed_options(tmp_path)
    if failure == "no_key":
        options["env"] = {}
    elif failure == "wrong_hash":
        options["expected_trust_directory_hash"] = "0" * 64
    elif failure == "revoked":
        from backend.evidence_signing_trust import directory_hash
        directory["keys"][0].update(status="revoked", revocation_reference="revocation-1")
        directory["directory_hash"] = directory_hash(directory)
        options["trust_directory_path"].write_text(json.dumps(directory))
        options["expected_trust_directory_hash"] = directory["directory_hash"]
    elif failure == "key_mismatch":
        options["env"]["EVIDENCE_SIGNING_KEY_ID"] = "another-key"
    else:
        options["env"].pop("EVIDENCE_SIGNING_KEY_ID")
    def forbidden(*args, **kwargs):
        raise AssertionError("adapter must not run")
    monkeypatch.setattr("scripts.customer_evidence_runner.subprocess.Popen", forbidden)
    with pytest.raises(ValueError):
        run_customer_evidence(_config("production"), tmp_path / "run", **options)
    assert not (tmp_path / "run").exists()


def test_existing_output_is_preserved_and_relative_output_works(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = _config()
    assert run_customer_evidence(config, Path("run"), env={})["status"] == "completed"
    original = (tmp_path / "run" / "runner-summary.json").read_bytes()
    with pytest.raises(ValueError, match="拒绝覆盖"):
        run_customer_evidence(config, Path("run"), env={})
    assert (tmp_path / "run" / "runner-summary.json").read_bytes() == original


def test_extra_payload_data_is_not_copied_to_evidence(tmp_path):
    config = _config()
    payload = oidc_payload()
    payload["raw_customer_response"] = {"amount": 100, "value": "customer-detail-must-stay-out"}
    payload["status"] = {"value": "customer-detail-must-stay-out"}
    payload["read_only"] = {"value": "customer-detail-must-stay-out"}
    payload["checks"]["additional_diagnostic"] = {"body": "customer-detail-must-stay-out"}
    config["adapters"]["oidc"] = _adapter(payload)
    result = run_customer_evidence(config, tmp_path / "run", env={})
    assert result["status"] == "completed"
    assert "customer-detail-must-stay-out" not in "".join(path.read_text() for path in (tmp_path / "run").rglob("*.json"))


def test_runner_summary_rejects_scope_or_hash_drift(tmp_path):
    config = _config()
    output = tmp_path / "run"
    result = run_customer_evidence(config, output, env={})
    summary_path = output / "runner-summary.json"
    summary = json.loads(summary_path.read_text())
    summary["tenant_id"] = "tenant-b"
    valid, failures = verify_runner_summary(
        summary, expected_target="pilot", expected_tenant_id="tenant-a",
        expected_release_batch_id="run-223", expected_commit_sha=IDENTITY["commit_sha"],
        expected_manifest_hash=result["intake_manifest_hash"],
    )
    assert not valid
    assert "runner summary 哈希不匹配" in failures
    assert "runner summary tenant_id 与当前租户不一致" in failures


def test_runner_summary_requires_closed_adapter_set(tmp_path):
    config = _config()
    output = tmp_path / "run"
    result = run_customer_evidence(config, output, env={})
    summary = json.loads((output / "runner-summary.json").read_text())
    summary["adapters"] = [summary["adapters"][0]]
    summary["summary_hash"] = runner_summary_hash(summary)
    valid, failures = verify_runner_summary(
        summary, expected_target="pilot", expected_tenant_id="tenant-a",
        expected_release_batch_id="run-223", expected_commit_sha=IDENTITY["commit_sha"],
        expected_manifest_hash=result["intake_manifest_hash"], expected_adapter_kinds={"oidc", "workspace"},
    )
    assert not valid
    assert "runner summary adapters 集合与当前配置不一致" in failures


@pytest.mark.parametrize("mutation,expected_failure", [
    ("missing_started", "runner summary started_at 无效"),
    ("reversed", "runner summary finished_at 早于 started_at"),
    ("after_manifest", "runner summary started_at 晚于 intake manifest"),
])
def test_runner_summary_requires_valid_time_window(tmp_path, mutation, expected_failure):
    config = _config()
    output = tmp_path / "run"
    result = run_customer_evidence(config, output, env={})
    summary = json.loads((output / "runner-summary.json").read_text())
    manifest = json.loads((output / "evidence/intake-manifest.json").read_text())
    if mutation == "missing_started":
        summary.pop("started_at")
    elif mutation == "reversed":
        summary["finished_at"] = "2000-01-01T00:00:00Z"
    else:
        summary["started_at"] = "2099-01-01T00:00:00Z"
    summary["summary_hash"] = runner_summary_hash(summary)
    valid, failures = verify_runner_summary(
        summary, expected_target="pilot", expected_tenant_id="tenant-a",
        expected_release_batch_id="run-223", expected_commit_sha=IDENTITY["commit_sha"],
        expected_manifest_hash=result["intake_manifest_hash"],
        expected_manifest_generated_at=manifest["generated_at"], expected_adapter_kinds={"oidc", "workspace"},
    )
    assert not valid
    assert expected_failure in failures


def test_cli_rejects_invalid_config_without_exposing_paths(tmp_path, monkeypatch, capsys):
    path = tmp_path / "config.json"
    path.write_text("{bad-json")
    monkeypatch.setattr(sys, "argv", ["runner", "--config", str(path), "--output-dir", str(tmp_path / "run")])
    assert main() == 2
    rendered = capsys.readouterr().out
    assert str(tmp_path) not in rendered
    assert "runner_configuration_or_io_invalid" in rendered


@pytest.mark.parametrize("change", ["missing_adapter", "unknown_adapter", "shell_string", "timeout_bool", "timeout_zero", "identity_commit", "unknown_config"])
def test_config_contract_catches_incomplete_and_unsafe_shapes(change):
    config = _config()
    if change == "missing_adapter":
        config["adapters"].pop("workspace")
    elif change == "unknown_adapter":
        config["adapters"]["arbitrary"] = _adapter({})
    elif change == "shell_string":
        config["adapters"]["oidc"]["argv"] = "python unsafe-shell-command"
    elif change == "timeout_bool":
        config["adapters"]["oidc"]["timeout_seconds"] = True
    elif change == "timeout_zero":
        config["adapters"]["oidc"]["timeout_seconds"] = 0
    elif change == "identity_commit":
        config["deployment_identity"]["commit_sha"] = "wrong-commit"
    else:
        config["unknown"] = "must-not-be-accepted"
    with pytest.raises(ValueError):
        validate_config(config)


@pytest.mark.skipif(os.name != 'posix', reason='POSIX process-group and signal contract')
@pytest.mark.parametrize('kind,signum', [('oidc', 'SIGINT'), ('oidc', 'SIGTERM'), ('backup', 'SIGTERM')])
def test_cli_interrupt_stops_adapter_tree_and_preserves_blocked_handoff(tmp_path, kind, signum):
    import signal
    import subprocess
    config = _config()
    config['adapters']['backup'] = _adapter(backup_payload())
    marker = tmp_path/'started.json'
    backup_started = tmp_path/'backup-must-not-start'
    program = """
import json,os,pathlib,subprocess,sys,time
child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'])
pathlib.Path(sys.argv[1]).write_text(json.dumps({'adapter':os.getpid(),'child':child.pid}))
print('interruption-private-sentinel',flush=True)
time.sleep(60)
"""
    config['adapters'][kind] = {'argv': [sys.executable, '-c', program, str(marker)], 'timeout_seconds': 30}
    if kind == 'oidc':
        config['adapters']['backup'] = {'argv': [sys.executable, '-c', 'from pathlib import Path;import sys;Path(sys.argv[1]).touch()', str(backup_started)], 'timeout_seconds': 5}
    config_path = tmp_path/'runner-config.json'; config_path.write_text(json.dumps(config))
    output = tmp_path/'interrupted'
    env = {key:value for key,value in os.environ.items() if key not in {'EVIDENCE_ED25519_PRIVATE_KEY','EVIDENCE_SIGNING_KEY_ID'}}
    root = Path(runner_module.__file__).resolve().parents[1]
    process = subprocess.Popen([sys.executable,'-m','scripts.customer_evidence_runner','--config',str(config_path),'--output-dir',str(output)],
        cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        deadline = time.monotonic()+10
        while not marker.exists() and process.poll() is None and time.monotonic()<deadline:
            time.sleep(0.05)
        assert marker.exists(), 'adapter did not start'
        identities = json.loads(marker.read_text())
        process.send_signal(getattr(signal, signum))
        stdout, stderr = process.communicate(timeout=10)
        assert process.returncode == 1, stderr
        summary = json.loads((output/'runner-summary.json').read_text())
        assert summary['status'] == 'blocked' and summary['release_authorized'] is False
        assert summary['summary_hash'] == runner_summary_hash(summary)
        assert summary['tenant_id'] == config['tenant_id']
        assert summary['commit_sha'] == config['commit_sha']
        assert summary['release_batch_id'] == config['release_batch_id']
        assert summary['execution_id'] == config['execution_id']
        failed = summary['adapters'][-1]
        assert failed['kind'] == kind and failed['reason_code'] == 'adapter_interrupted'
        assert '新的执行编号和目录' in failed['action']
        assert not (output/'evidence').exists()
        assert list(output.iterdir()) == [output/'runner-summary.json']
        assert 'interruption-private-sentinel' not in stdout+stderr+json.dumps(summary)
        if kind == 'oidc':
            assert summary['not_run'] == ['backup','workspace']
            assert not backup_started.exists()
        else:
            assert summary['not_run'] == []
            assert '不证明远端事务已回滚' in failed['action']
            assert '新的空恢复目标' in failed['action']
        for pid in identities.values():
            state = subprocess.run(['ps','-p',str(pid),'-o','stat='],capture_output=True,text=True).stdout.strip()
            assert not state or state.startswith('Z'), 'adapter or child survived interruption'
        assert not list(tmp_path.glob('.customer-evidence-run-*'))
        original = (output/'runner-summary.json').read_bytes()
        with pytest.raises(ValueError, match='拒绝覆盖'):
            run_customer_evidence(_config(), output, env={})
        assert (output/'runner-summary.json').read_bytes() == original
        valid, _ = verify_runner_summary(summary, expected_target=config['target'], expected_tenant_id=config['tenant_id'],
            expected_release_batch_id=config['release_batch_id'], expected_commit_sha=config['commit_sha'],
            expected_adapter_kinds=set(config['adapters']))
        assert valid is False
        retry = _config(); retry['execution_id'] = 'execution-469-retry'
        retry['adapters']['backup'] = _adapter(backup_payload())
        recovered = run_customer_evidence(retry, tmp_path/'new-attempt', env={})
        assert recovered['status'] == 'completed' and recovered['execution_id'] == retry['execution_id']
        evidence = tmp_path/'new-attempt'/'evidence'
        manifest = json.loads((evidence/'intake-manifest.json').read_text())
        assert validate_intake_manifest(manifest, evidence, target='pilot', expected_tenant_id=retry['tenant_id'],
            expected_release_batch_id=retry['release_batch_id'], expected_commit_sha=retry['commit_sha']) == (True, [])
        assert (output/'runner-summary.json').read_bytes() == original
    finally:
        if process.poll() is None:
            process.kill(); process.communicate(timeout=5)
        if marker.exists():
            # Only the group created by this test adapter; ensure cleanup on assertion failures.
            pid = json.loads(marker.read_text())['adapter']
            try: os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError: pass


@pytest.mark.skipif(os.name != 'posix', reason='POSIX process-group cleanup')
def test_interrupt_cleanup_failure_stays_blocked_without_private_diagnostics(tmp_path, monkeypatch):
    class Process:
        pid = 12345
        def wait(self, **kwargs): raise KeyboardInterrupt
    monkeypatch.setattr(runner_module.subprocess, 'Popen', lambda *args, **kwargs: Process())
    def deny(*args): raise PermissionError('private-interrupt-sentinel')
    monkeypatch.setattr(runner_module.os, 'killpg', deny)
    result = runner_module._run_adapter({'argv':['unused'], 'timeout_seconds':1}, cwd=tmp_path, env={})
    assert result == {'status':'failed','exit_code':None,'reason_code':'adapter_process_cleanup_failed'}
    assert 'private-interrupt-sentinel' not in json.dumps(result)


def test_cli_restores_sigterm_handler_after_execution_failure(tmp_path, monkeypatch, capsys):
    import signal
    path = tmp_path/'config.json'; path.write_text(json.dumps(_config()))
    monkeypatch.setattr(sys,'argv',['runner','--config',str(path),'--output-dir',str(tmp_path/'run')])
    previous = signal.getsignal(signal.SIGTERM)
    def fail(*args, **kwargs): raise ValueError('private-failure-sentinel')
    monkeypatch.setattr(runner_module,'run_customer_evidence',fail)
    assert runner_module.main() == 2
    assert signal.getsignal(signal.SIGTERM) == previous
    assert 'private-failure-sentinel' not in capsys.readouterr().out


def test_runner_binds_execution_id_into_manifest_and_rejects_mixed_retry_summary(tmp_path):
    first = _config(); first['execution_id'] = 'execution-470-old'
    old = run_customer_evidence(first, tmp_path/'old', env={})
    old_summary = json.loads((tmp_path/'old'/'runner-summary.json').read_text())
    old_manifest = json.loads((tmp_path/'old'/'evidence/intake-manifest.json').read_text())
    assert old_manifest['execution_id'] == first['execution_id']
    second = _config(); second['execution_id'] = 'execution-470-new'
    new = run_customer_evidence(second, tmp_path/'new', env={})
    new_manifest = json.loads((tmp_path/'new'/'evidence/intake-manifest.json').read_text())
    assert new_manifest['execution_id'] == second['execution_id']
    mixed = dict(old_summary)
    mixed['intake_manifest_hash'] = new['intake_manifest_hash']
    mixed['summary_hash'] = runner_summary_hash(mixed)
    valid, failures = verify_runner_summary(
        mixed, expected_target=second['target'], expected_tenant_id=second['tenant_id'],
        expected_release_batch_id=second['release_batch_id'], expected_commit_sha=second['commit_sha'],
        expected_manifest_hash=new['intake_manifest_hash'], expected_execution_id=new_manifest['execution_id'],
        expected_adapter_kinds=set(second['adapters']))
    assert not valid and 'runner summary execution_id 与来源 run/attempt 不一致' in failures
    assert (tmp_path/'old'/'runner-summary.json').exists() and (tmp_path/'new'/'runner-summary.json').exists()


def test_manifest_execution_id_is_optional_for_legacy_intake_but_strict_when_expected(tmp_path):
    config = _config(); result = run_customer_evidence(config, tmp_path/'run', env={})
    manifest = json.loads((tmp_path/'run'/'evidence/intake-manifest.json').read_text())
    manifest.pop('execution_id'); from scripts.intake_customer_evidence import _manifest_hash
    manifest['manifest_hash'] = _manifest_hash(manifest)
    valid, failures = validate_intake_manifest(manifest, tmp_path/'run/evidence', target='pilot',
        expected_tenant_id=config['tenant_id'], expected_release_batch_id=config['release_batch_id'],
        expected_execution_id=config['execution_id'])
    assert not valid and 'intake manifest execution_id 与当前执行不一致' in failures
    valid, failures = validate_intake_manifest(manifest, tmp_path/'run/evidence', target='pilot',
        expected_tenant_id=config['tenant_id'], expected_release_batch_id=config['release_batch_id'])
    assert valid, failures


@pytest.mark.parametrize('scope', ['manifest', 'expected'])
@pytest.mark.parametrize('kind,filename,field,label', [
    ('oidc', 'oidc-e2e.json', 'test_run_id', 'OIDC'),
    ('backup', 'backup-restore.json', 'execution_id', 'backup'),
])
def test_trusted_old_payload_cannot_be_rebound_to_another_execution(tmp_path, scope, kind, filename, field, label):
    from scripts.intake_customer_evidence import _manifest_hash
    options, directory = _signed_options(tmp_path)
    config = _config(); config['execution_id'] = 'execution-472-old'
    if kind == 'backup':
        config['adapters']['backup'] = _adapter(backup_payload())
    output = tmp_path/'signed-old-run'
    assert run_customer_evidence(config, output, **options)['status'] == 'completed'
    evidence = output/'evidence'
    original_files = {p:p.read_bytes() for p in output.rglob('*.json')}
    manifest = json.loads((evidence/'intake-manifest.json').read_text())
    envelope = json.loads((evidence/filename).read_text())
    assert envelope['payload'][field] == config['execution_id']
    mismatch = f'{label} {field} 与执行编号不一致'
    arguments = dict(target='pilot', expected_tenant_id=config['tenant_id'],
        expected_release_batch_id=config['release_batch_id'], expected_commit_sha=config['commit_sha'],
        trusted_directory=directory, require_trusted_signature=True)
    assert validate_intake_manifest(manifest, evidence, **arguments) == (True, [])
    if scope == 'manifest':
        manifest['execution_id'] = 'execution-472-new'
        manifest['manifest_hash'] = _manifest_hash(manifest)
    else:
        arguments['expected_execution_id'] = 'execution-472-new'
    valid, failures = validate_intake_manifest(manifest, evidence, **arguments)
    assert not valid
    assert any(mismatch in failure for failure in failures)
    if scope == 'manifest':
        # Inspect an independent copy; never rewrite the signed original run.
        import shutil
        from scripts.pilot_release_gate import evaluate_report
        copied = tmp_path/'mixed-evidence'
        shutil.copytree(evidence, copied)
        (copied/'intake-manifest.json').write_text(json.dumps(manifest))
        report = build_report(copied, intake_manifest=copied/'intake-manifest.json', intake_target='pilot',
            trusted_directory=directory, expected_commit_sha=config['commit_sha'],
            expected_tenant_id=config['tenant_id'], release_batch_id=config['release_batch_id'])
        assert report['intake']['status'] == 'invalid'
        assert any(mismatch in value for value in report['intake']['failures'])
        passed, reasons = evaluate_report(report, target='pilot', require_intake_manifest=True)
        assert not passed and 'intake manifest is missing or not fully accepted' in reasons
    assert all(p.read_bytes() == content for p,content in original_files.items())


def test_runner_preserves_safe_intake_diagnostics_after_all_adapters_complete(tmp_path, monkeypatch):
    from scripts import intake_customer_evidence as intake

    original = intake.build_envelope

    def fail_backup_envelope(payload, **options):
        if payload["schema_version"] == "backup-restore-evidence-v1":
            raise ValueError("private-signing-error")
        return original(payload, **options)

    monkeypatch.setattr(intake, "build_envelope", fail_backup_envelope)
    options, _ = _signed_options(tmp_path)
    output = tmp_path / "run"
    result = run_customer_evidence(_config("production"), output, **options)
    assert result["status"] == "blocked"
    assert all(item["status"] == "completed" for item in result["adapters"])
    assert result["reason_code"] == "intake_verification_failed"
    assert [(row["reason_code"], row["kinds"]) for row in result["intake_diagnostics"]] == [
        ("intake_inputs_invalid", ["backup"]),
    ]
    assert {path.name for path in output.iterdir()} == {"runner-summary.json"}
    summary = (output / "runner-summary.json").read_text()
    assert json.loads(summary) == result
    assert "private-signing-error" not in summary


def test_adapter_credential_environment_is_scoped_before_subprocess(tmp_path, monkeypatch):
    config = _config("production")
    options, _ = _signed_options(tmp_path)
    groups = {
        "oidc": {"CUSTOMER_OIDC_OTHER_PASSWORD", "CUSTOMER_OIDC_ADAPTER_CREDENTIAL"},
        "workspace": {"RISK_PLATFORM_SMOKE_TOKEN"},
        "backup": {"CUSTOMER_BACKUP_RESTORE_URL", "CUSTOMER_BACKUP_ADAPTER_CREDENTIAL"},
    }
    known = set().union(*groups.values())
    options["env"].update({key: "synthetic-secret-value" for key in known | {"GH_TOKEN", "GITHUB_TOKEN"}})
    launch = runner_module._run_adapter

    def check(adapter, *, cwd, env):
        assert set(env) & known == groups[cwd.name]
        assert not {"GH_TOKEN", "GITHUB_TOKEN", "EVIDENCE_ED25519_PRIVATE_KEY"} & set(env)
        return launch(adapter, cwd=cwd, env=env)

    monkeypatch.setattr(runner_module, "_run_adapter", check)
    outcome = run_customer_evidence(config, tmp_path / "run", **options)
    assert outcome["status"] == "completed"
    assert "synthetic-secret-value" not in json.dumps(outcome)
