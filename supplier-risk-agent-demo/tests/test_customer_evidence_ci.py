"""Synthetic subprocesses and real signed ZIP handoff; no external CI execution."""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from textwrap import dedent

import pytest

from scripts import customer_evidence_ci as ci
from scripts.customer_evidence_runner import runner_summary_hash
from scripts.pilot_implementation_brief import build_brief
from scripts.receive_customer_artifact import ReceptionError, receive_customer_artifact
from test_customer_evidence_runner import _config, _signed_options
from test_receive_customer_artifact import FakeClient


def _git_fixture(root, *args, data=None):
    """Synthetic Git objects in pytest's temporary directory, never the project."""
    result = subprocess.run(["git", "-C", str(root), *args], input=data, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, check=True, env={"PATH": ci.os.defpath, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": ci.os.devnull, "GIT_AUTHOR_NAME": "Synthetic Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Synthetic Test", "GIT_COMMITTER_EMAIL": "test@example.invalid"})
    return result.stdout.strip().decode()


def _snapshot(root, env, *inputs):
    _git_fixture(root, "add", "--", "approved.json", "trust.json", *inputs)
    tree = _git_fixture(root, "write-tree")
    commit = _git_fixture(root, "commit-tree", tree, data=b"Synthetic approved input fixture\n")
    _git_fixture(root, "update-ref", "HEAD", commit)
    env["GITHUB_SHA"] = commit


def _client(files, env):
    client = FakeClient(files)
    client.artifact["name"] = client.request["artifact_name"] = f"customer-evidence-gha-{env['GITHUB_RUN_ID']}-{env['GITHUB_RUN_ATTEMPT']}"
    client.run["head_sha"] = env["GITHUB_SHA"]
    client.artifact["workflow_run"]["head_sha"] = env["GITHUB_SHA"]
    return client


@pytest.fixture
def setup(tmp_path):
    (tmp_path / "supplier-risk-agent-demo").mkdir()
    options, _ = _signed_options(tmp_path)
    env = {**options["env"], "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SERVER_URL": "https://github.com",
           "GITHUB_REPOSITORY": "customer/platform", "GITHUB_RUN_ID": "223", "GITHUB_RUN_ATTEMPT": "2",
           "CUSTOMER_CI_MODE": "execute", "CUSTOMER_CI_TARGET": "pilot", "CUSTOMER_CI_TENANT_ID": "tenant-a",
           "CUSTOMER_CI_BATCH_ID": "customer-batch-224", "CUSTOMER_CI_BACKUP_AUTHORIZED": "false",
           "CUSTOMER_EVIDENCE_CONFIG_PATH": "approved.json", "CUSTOMER_EVIDENCE_TRUST_PATH": "trust.json",
           "CUSTOMER_EVIDENCE_TRUST_HASH": options["expected_trust_directory_hash"]}
    config = _config()
    config.update(commit_sha="workflow-commit", execution_id="workflow-execution", release_batch_id=env["CUSTOMER_CI_BATCH_ID"])
    config["deployment_identity"]["commit_sha"] = "workflow-commit"
    (tmp_path / "approved.json").write_text(json.dumps(config))
    _git_fixture(tmp_path, "init", "-q", "--object-format=sha1")
    _snapshot(tmp_path, env)
    return tmp_path, config, env


def _save(setup):
    root, config, env = setup
    (root / "approved.json").write_text(json.dumps(config))
    _snapshot(root, env)


def _output(root):
    return root / "supplier-risk-agent-demo" / ci.OUTPUT_DIRECTORY


def _configuration_reason_codes(result):
    assert result["status"] == "blocked"
    assert result["adapters_executed"] is result["safe_for_upload"] is False
    return {check["reason_code"] for check in result["configuration"]["checks"] if check["status"] == "failed"}


@pytest.mark.parametrize("target", ["pilot", "production"])
def test_executes_signed_evidence_then_existing_receiver_accepts(setup, target, monkeypatch):
    root, config, env = setup
    if target == "production":
        config["target"] = env["CUSTOMER_CI_TARGET"] = target
        config["adapters"]["backup"] = _config("production")["adapters"]["backup"]
        config["adapters"]["workspace"] = _config("production")["adapters"]["workspace"]
        env["CUSTOMER_CI_BACKUP_AUTHORIZED"] = "true"
        _save(setup)
    before = (root / "approved.json").read_bytes()
    result = ci.run_ci(root, env=env)
    assert result["status"] == "completed" and result["safe_for_upload"], result
    assert result["mode"] == "execute" and result["adapters_executed"] is True
    assert result["runner"]["execution_id"] == "gha-223-2"
    assert result["runner"]["commit_sha"] == env["GITHUB_SHA"]
    assert not result["release_authorized"] and not result["deployment_performed"]
    assert (root / "approved.json").read_bytes() == before
    files = {p.relative_to(_output(root)).as_posix(): p.read_bytes() for p in _output(root).rglob("*.json")}
    assert not any(name.endswith(".payload.json") for name in files)
    rendered = json.dumps(result) + b"".join(files.values()).decode()
    assert env["EVIDENCE_ED25519_PRIVATE_KEY"] not in rendered
    assert str(root) not in rendered and "sensitive-value-must-not-leak" not in rendered
    client = _client(files, env)
    now = datetime.now(timezone.utc)
    client.run.update(run_started_at=(now - timedelta(minutes=5)).isoformat(), updated_at=now.isoformat())
    client.artifact["created_at"] = now.isoformat()
    request_env = {**env, "CUSTOMER_UPLOAD_ARTIFACT_ID": "224", "CUSTOMER_UPLOAD_ARTIFACT_DIGEST": client.artifact["digest"]}
    request_path = root / "customer-artifact-request.json"
    with monkeypatch.context() as handoff:
        handoff.setattr(ci.os, "environ", request_env)
        assert ci.main(["--upload-request", "--request-output", str(request_path)]) == 0
    request = json.loads(request_path.read_text())
    assert request == client.request
    received = receive_customer_artifact(request, root / "received", repository=env["GITHUB_REPOSITORY"], workflow_id=42,
        commit_sha=env["GITHUB_SHA"], tenant_id="tenant-a", target=target, release_batch_id=env["CUSTOMER_CI_BATCH_ID"],
        trust_directory_path=root / "trust.json", expected_trust_directory_hash=env["CUSTOMER_EVIDENCE_TRUST_HASH"],
        deployment_identity={**config["deployment_identity"], "commit_sha": env["GITHUB_SHA"]}, client=client, now=now)
    assert received["status"] == "received"


def test_ci_rejects_summary_with_recomputed_but_incomplete_adapter_set(setup, monkeypatch):
    root, _, env = setup
    original = ci.run_customer_evidence

    def run_and_remove_adapter(*args, **kwargs):
        result = original(*args, **kwargs)
        summary_path = _output(root) / "runner-summary.json"
        summary = json.loads(summary_path.read_text())
        summary["adapters"] = summary["adapters"][:1]
        summary["summary_hash"] = runner_summary_hash(summary)
        summary_path.write_text(json.dumps(summary))
        return result

    monkeypatch.setattr(ci, "run_customer_evidence", run_and_remove_adapter)
    with pytest.raises(ci.CIError, match="ci_runner_summary_invalid"):
        ci.run_ci(root, env=env)


def test_check_only_never_runs_or_publishes(setup, monkeypatch):
    root, _, env = setup
    env["CUSTOMER_CI_MODE"] = "check"
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("check mode executed"))
    result = ci.run_ci(root, env=env)
    assert result["status"] == "configured" and not result["safe_for_upload"]
    assert result["mode"] == "check" and result["adapters_executed"] is False
    assert not result["configuration"]["adapters_executed"] and not _output(root).exists()
    assert result["configuration"]["scope_hash"] == ci.runner_diagnostic_scope_hash({
        "target": env["CUSTOMER_CI_TARGET"], "tenant_id": env["CUSTOMER_CI_TENANT_ID"],
        "release_batch_id": env["CUSTOMER_CI_BATCH_ID"], "commit_sha": env["GITHUB_SHA"],
        "execution_id": f"gha-{env['GITHUB_RUN_ID']}-{env['GITHUB_RUN_ATTEMPT']}",
    })
    assert env["GITHUB_SHA"] not in json.dumps(result)


def test_candidate_request_does_not_bypass_source_run_completion(setup):
    root, _, env = setup
    assert ci.run_ci(root, env=env)["safe_for_upload"]
    files = {p.relative_to(_output(root)).as_posix(): p.read_bytes() for p in _output(root).rglob("*.json")}
    client = _client(files, env)
    client.run.update(status="in_progress", conclusion=None)
    request = ci.upload_request({**env, "CUSTOMER_UPLOAD_ARTIFACT_ID": "224",
                                "CUSTOMER_UPLOAD_ARTIFACT_DIGEST": client.artifact["digest"]})
    with pytest.raises(ReceptionError, match="run_not_successful"):
        receive_customer_artifact(request, root / "received", repository=env["GITHUB_REPOSITORY"], workflow_id=42,
            commit_sha=env["GITHUB_SHA"], tenant_id="tenant-a", target="pilot", release_batch_id=env["CUSTOMER_CI_BATCH_ID"],
            trust_directory_path=root / "trust.json", expected_trust_directory_hash=env["CUSTOMER_EVIDENCE_TRUST_HASH"],
            client=client)
    assert not (root / "received").exists()


@pytest.mark.parametrize("mutation", ["hash", "signer", "revoked"])
def test_pilot_ci_cannot_relax_signing_trust(setup, monkeypatch, mutation):
    from backend.evidence_signing_trust import directory_hash
    root, _, env = setup
    if mutation == "hash":
        env["CUSTOMER_EVIDENCE_TRUST_HASH"] = "f" * 64
    elif mutation == "signer":
        env["EVIDENCE_SIGNING_KEY_ID"] = "unapproved-key"
    else:
        path = root / "trust.json"
        directory = json.loads(path.read_text())
        directory["keys"][0].update(status="revoked", revocation_reference="synthetic-revocation")
        directory["directory_hash"] = directory_hash(directory)
        env["CUSTOMER_EVIDENCE_TRUST_HASH"] = directory["directory_hash"]
        path.write_text(json.dumps(directory))
        _snapshot(root, env)
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("untrusted execution"))
    result = ci.run_ci(root, env=env)
    assert result["status"] == "blocked"
    assert result["safe_for_upload"] is result["adapters_executed"] is False
    failed_key = "trust_directory_content" if mutation == "hash" else "signing_trust"
    assert failed_key in result["configuration"]["failed"]
    assert not _output(root).exists()


@pytest.mark.parametrize("key,value,reason", [
    ("GITHUB_EVENT_NAME", "pull_request", "manual_workflow_required"),
    ("GITHUB_SERVER_URL", "https://enterprise.example", "github_com_required"),
    ("GITHUB_REPOSITORY", "bad/repo/injected", "repository_invalid"),
    ("GITHUB_SHA", "branch", "workflow_commit_invalid"),
    ("GITHUB_RUN_ID", "0", "workflow_run_invalid"),
    ("GITHUB_RUN_ATTEMPT", "2\ninjected=true", "workflow_run_invalid"),
    ("CUSTOMER_CI_MODE", "auto", "execution_mode_invalid"),
    ("CUSTOMER_CI_TENANT_ID", "tenant-b", "configuration_scope_mismatch"),
    ("CUSTOMER_CI_BATCH_ID", "other", "configuration_scope_mismatch"),
    ("CUSTOMER_CI_TARGET", "production", "configuration_scope_mismatch"),
    ("EVIDENCE_ED25519_PRIVATE_KEY", "", "ci_signing_required"),
    ("EVIDENCE_SIGNING_KEY_ID", "", "ci_signing_required"),
    ("CUSTOMER_EVIDENCE_TRUST_HASH", "", "independent_trust_hash_required"),
    ("CUSTOMER_EVIDENCE_CONFIG_PATH", "../private.json", "controlled_file_path_invalid"),
    ("CUSTOMER_EVIDENCE_CONFIG_PATH", "/private.json", "controlled_file_path_invalid"),
])
def test_invalid_context_stops_before_execution(setup, monkeypatch, key, value, reason):
    root, _, env = setup
    env[key] = value
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("invalid context executed"))
    if key.startswith("GITHUB_") or key == "CUSTOMER_CI_MODE":
        with pytest.raises(ci.CIError, match=reason):
            ci.run_ci(root, env=env)
    else:
        assert reason in _configuration_reason_codes(ci.run_ci(root, env=env))
    assert not _output(root).exists()


@pytest.mark.parametrize("kind", ["file", "parent"])
def test_controlled_input_cannot_use_symlinks(setup, kind):
    root, _, env = setup
    if kind == "file":
        (root / "link.json").symlink_to(root / "approved.json")
        env["CUSTOMER_EVIDENCE_CONFIG_PATH"] = "link.json"
    else:
        (root / "linked").symlink_to(root, target_is_directory=True)
        env["CUSTOMER_EVIDENCE_TRUST_PATH"] = "linked/trust.json"
    assert "controlled_file_symlink" in _configuration_reason_codes(ci.run_ci(root, env=env))


@pytest.mark.parametrize("field", ["commit_sha", "execution_id", "deployment_commit"])
def test_no_silent_rebinding_of_existing_identity(setup, field):
    root, config, env = setup
    if field == "deployment_commit":
        config["deployment_identity"]["commit_sha"] = "b" * 40
    else:
        config[field] = "old-execution"
    _save(setup)
    reason = "deployment_commit_mismatch" if field == "deployment_commit" else "configuration_execution_mismatch"
    assert reason in _configuration_reason_codes(ci.run_ci(root, env=env))


@pytest.mark.parametrize("target", ["pilot", "production"])
def test_configured_backup_requires_separate_explicit_authorization(setup, monkeypatch, capsys, target):
    root, config, env = setup
    config["target"] = env["CUSTOMER_CI_TARGET"] = target
    config["adapters"]["backup"] = _config("production")["adapters"]["backup"]
    _save(setup)
    env["CUSTOMER_BACKUP_RESTORE_AUTHORIZED"] = f"gha-{env['GITHUB_RUN_ID']}-{env['GITHUB_RUN_ATTEMPT']}"
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("unauthorized execution"))
    check = ci.run_ci(root, env={**env, "CUSTOMER_CI_MODE": "check"})
    assert check["status"] == "configured" and not check["safe_for_upload"]
    authorization = next(row for row in check["configuration"]["checks"] if row["key"] == "workflow_backup_authorization")
    assert authorization["status"] == "not_configured" and authorization["required"] is False
    assert "workflow_backup_authorization" not in check["configuration"]["failed"]
    check_summary = root / "check-summary.md"
    ci._write_check_summary(check, check_summary)
    assert "执行前待确认项" in check_summary.read_text()
    assert "authorize_backup" in check_summary.read_text()
    static_json = root / "check.json"
    static_json.write_text(json.dumps(check))
    brief_args = dict(target=target, regression_path=None, preflight_path=None, runner_check_path=static_json)
    brief = build_brief(**brief_args)
    assert "未列必需阻断项" in brief and "### 执行前待确认项" in brief
    assert "| 工作流备份授权 |" in brief and "`authorize_backup`" in brief
    handoff = check_summary.read_text().split("## Runner 静态配置排障", 1)[1].strip()
    assert handoff in brief
    check_with_flag = ci.run_ci(root, env={**env, "CUSTOMER_CI_MODE": "check", "CUSTOMER_CI_BACKUP_AUTHORIZED": "true"})
    assert check_with_flag["status"] == "configured" and not check_with_flag["safe_for_upload"]
    assert not any(row["key"] == "workflow_backup_authorization" for row in check_with_flag["configuration"]["checks"])
    static_json.write_text(json.dumps(check_with_flag))
    brief_with_flag = build_brief(**brief_args)
    assert "执行前待确认项" not in brief_with_flag and "执行前仍须核对受控配置与授权" in brief_with_flag
    summary = root / "step-summary.md"
    output = root / "step-output"
    monkeypatch.setattr(ci.os, "environ", {**env, "GITHUB_STEP_SUMMARY": str(summary)})
    original = ci.run_ci
    monkeypatch.setattr(ci, "run_ci", lambda _source: original(root))
    assert ci.main(["--github-output", str(output)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert _configuration_reason_codes(result) == {"backup_execution_not_authorized"}
    markdown = summary.read_text()
    assert "backup_execution_not_authorized" in markdown
    assert "适配器和客户环境探针未运行" in markdown
    assert "Runner 静态配置排障" not in markdown
    assert output.read_text() == "safe_for_upload=false\n"
    assert not _output(root).exists()


def test_check_cli_surfaces_handoff_even_when_configuration_is_blocked(setup, monkeypatch, capsys):
    root, config, env = setup
    config["adapters"]["backup"] = _config("production")["adapters"]["backup"]
    _save(setup)
    _output(root).mkdir()
    summary, outputs = root / "summary.md", root / "outputs"
    env.update(CUSTOMER_CI_MODE="check", GITHUB_STEP_SUMMARY=str(summary))
    monkeypatch.setattr(ci.os, "environ", env)
    original = ci.run_ci
    monkeypatch.setattr(ci, "run_ci", lambda _source: original(root))
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("static check executed"))
    assert ci.main(["--github-output", str(outputs)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert _configuration_reason_codes(result) == {"fresh_output_directory_required"}
    assert outputs.read_text() == "safe_for_upload=false\n"
    handoff = summary.read_text().split("## Runner 静态配置排障", 1)[1]
    assert "| 配置与执行范围 | 客户环境管理员 | 1 |" in handoff
    assert "### 执行前待确认项" in handoff and "| 工作流备份授权 |" in handoff
    assert "customer-batch-224" not in handoff and "fresh_output_directory_required" not in handoff


def test_setup_failures_return_existing_value_free_actions(setup, monkeypatch):
    root, config, env = setup
    config["adapters"]["oidc"]["argv"] = ["/private-not-present/secret-command"]
    _save(setup)
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("bad setup executed"))
    result = ci.run_ci(root, env=env)
    assert result["status"] == "blocked" and not result["safe_for_upload"]
    assert "oidc_executable" in result["configuration"]["failed"]
    assert "secret-command" not in json.dumps(result)


@pytest.mark.parametrize("mode", ["check", "execute"])
def test_reports_missing_ci_prerequisites_together(setup, monkeypatch, mode):
    root, _, env = setup
    env.update(
        CUSTOMER_CI_MODE=mode, CUSTOMER_EVIDENCE_CONFIG_PATH="",
        CUSTOMER_EVIDENCE_TRUST_PATH="missing-private-name.json",
        CUSTOMER_EVIDENCE_TRUST_HASH="private-hash-sentinel",
        EVIDENCE_ED25519_PRIVATE_KEY="", EVIDENCE_SIGNING_KEY_ID="",
    )
    monkeypatch.setattr(ci, "inspect_runner_setup", lambda *a, **k: pytest.fail("used unverified configuration"))
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("check mode executed adapters"))
    result = ci.run_ci(root, env=env)
    assert result["status"] == "blocked"
    assert result["adapters_executed"] is result["safe_for_upload"] is False
    assert result["configuration"]["external_checks_performed"] is False
    assert {check["key"]: check["reason_code"] for check in result["configuration"]["checks"]} == {
        "runner_controlled_config_source": "controlled_file_required",
        "trust_controlled_config_source": "controlled_file_unavailable",
        "trust_hash": "independent_trust_hash_required",
        "ci_signing": "ci_signing_required",
    }
    summary = root / "step-summary.md"
    ci._write_check_summary(result, summary)
    assert all(key in summary.read_text() for key in result["configuration"]["failed"])
    if mode == "check":
        handoff = summary.read_text().split("### 阻断处理清单", 1)[1]
        assert "未绑定批准范围" in summary.read_text()
        assert "获批 Runner 主配置" in handoff and "CUSTOMER_EVIDENCE_CONFIG_PATH" in handoff
        assert "公钥目录与独立摘要" in handoff and "执行证据签名" in handoff
        portable = ci.project_static_runner_report(result)["configuration"]
        assert set(portable["failed"]) == set(result["configuration"]["failed"])
        assert "scope_hash" not in portable

    for sentinel in ("missing-private-name", "private-hash-sentinel"):
        assert sentinel not in json.dumps(result)
        assert sentinel not in summary.read_text()
    assert not _output(root).exists()


@pytest.mark.parametrize(("mode", "change", "failed_key", "reason"), [
    ("check", "malformed", "runner_controlled_config_content", "runner_config_json_invalid"),
    ("check", "duplicate", "runner_controlled_config_content", "runner_config_json_invalid"),
    ("execute", "duplicate", "runner_controlled_config_content", "runner_config_json_invalid"),
    ("check", "scope", "workflow_binding_tenant_id", "configuration_scope_mismatch"),
    ("check", "fields", "config_fields", None),
    ("check", "trust", "trust_directory_content", None),
    ("execute", "malformed", "runner_controlled_config_content", "runner_config_json_invalid"),
    ("execute", "fields", "config_fields", None),
    ("execute", "trust", "trust_directory_content", None),
])
def test_diagnoses_present_but_invalid_configuration(setup, monkeypatch, mode, change, failed_key, reason):
    root, config, env = setup
    env["CUSTOMER_CI_MODE"] = mode
    if change == "malformed":
        (root / "approved.json").write_text('{"private-sentinel"')
        _snapshot(root, env)
    elif change == "duplicate":
        (root / "approved.json").write_text('{"adapters":"private-sentinel",' + json.dumps(config)[1:])
        _snapshot(root, env)
    elif change == "scope":
        config["tenant_id"] = "private-sentinel"
        _save(setup)
    elif change == "fields":
        config["private-sentinel"] = True
        config["config_version"] = "private-sentinel"
        _save(setup)
    else:
        env["CUSTOMER_EVIDENCE_TRUST_HASH"] = "f" * 64
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("invalid configuration executed adapters"))
    result = ci.run_ci(root, env=env)
    assert result["status"] == "blocked"
    assert result["mode"] == mode
    assert result["safe_for_upload"] is result["adapters_executed"] is False
    assert result["configuration"]["external_checks_performed"] is False
    failed = {item["key"]: item for item in result["configuration"]["checks"] if item["status"] == "failed"}
    assert failed_key in failed
    if reason is not None:
        assert failed[failed_key]["reason_code"] == reason
    if change == "fields":
        assert "config_version" in failed
    summary = root / "summary.md"
    output = root / "step-output"
    main_run_ci = ci.run_ci
    monkeypatch.setattr(ci.os, "environ", {**env, "GITHUB_STEP_SUMMARY": str(summary)})
    monkeypatch.setattr(ci, "run_ci", lambda _source: main_run_ci(root))
    assert ci.main(["--github-output", str(output)]) == 1
    assert output.read_text() == "safe_for_upload=false\n"
    assert failed_key in summary.read_text()
    assert "private-sentinel" not in json.dumps(result)
    assert "private-sentinel" not in summary.read_text()
    assert not _output(root).exists()


@pytest.mark.parametrize("nested", ['{"private-sentinel":' + '[' * 3000 + '0',
                                    '{"accounts":{"operator":"private-sentinel","operator":"ok"}}'],
                         ids=["too-deep", "duplicate-field"])
def test_check_reports_both_unreadable_adapter_documents_in_job_summary(setup, monkeypatch, capsys, nested):
    root, config, env = setup
    config["adapters"]["oidc"] = {"argv": [sys.executable, str(root / "customer_oidc_browser_adapter.cjs")]}
    config["adapters"]["backup"] = {"argv": [sys.executable, "-m", "scripts.customer_postgres_backup_adapter"]}
    (root / "approved.json").write_text(json.dumps(config))
    (root / "browser.json").write_text(nested)
    (root / "backup.json").write_text(nested)
    _snapshot(root, env, "browser.json", "backup.json")
    summary = root / "summary.md"
    output = root / "step-output"
    env.update(CUSTOMER_CI_MODE="check", CUSTOMER_OIDC_BROWSER_CONFIG_PATH="browser.json",
               CUSTOMER_POSTGRES_BACKUP_CONFIG_PATH="backup.json", GITHUB_STEP_SUMMARY=str(summary))
    original = ci.run_ci
    monkeypatch.setattr(ci.os, "environ", env)
    monkeypatch.setattr(ci, "run_ci", lambda _: original(root))
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("check executed adapters"))

    assert ci.main(["--github-output", str(output)]) == 1
    raw = capsys.readouterr().out
    result = json.loads(raw)
    assert result["status"] == "blocked"
    assert result["adapters_executed"] is result["safe_for_upload"] is False
    assert output.read_text() == "safe_for_upload=false\n"
    assert {"oidc_browser_config_file", "backup_config_file"} <= set(result["configuration"]["failed"])
    markdown = summary.read_text()
    assert "oidc_browser_config_file" in markdown and "backup_config_file" in markdown
    assert "private-sentinel" not in raw + markdown
    assert not _output(root).exists()


@pytest.mark.parametrize("mode", ["check", "execute"])
def test_reports_both_builtin_config_source_failures_without_using_inherited_paths(setup, monkeypatch, mode):
    root, config, env = setup
    config["adapters"]["oidc"] = {"argv": [sys.executable, "/private/customer_oidc_browser_adapter.cjs"]}
    config["adapters"]["backup"] = {"argv": [sys.executable, "-m", "scripts.customer_postgres_backup_adapter"]}
    _save(setup)
    env.update(
        CUSTOMER_CI_MODE=mode,
        CUSTOMER_OIDC_BROWSER_CONFIG_PATH="../private-oidc.json",
        CUSTOMER_POSTGRES_BACKUP_CONFIG_PATH="private-missing-backup.json",
        CUSTOMER_OIDC_BROWSER_CONFIG=str(root / "approved.json"),
        CUSTOMER_POSTGRES_BACKUP_CONFIG=str(root / "approved.json"),
    )
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("check executed"))
    result = ci.run_ci(root, env=env)
    checks = {item["key"]: item for item in result["configuration"]["checks"]}
    assert result["status"] == "blocked"
    assert result["adapters_executed"] is result["safe_for_upload"] is False
    assert checks["oidc_controlled_config_source"]["reason_code"] == "controlled_file_path_invalid"
    assert checks["backup_controlled_config_source"]["reason_code"] == "controlled_file_unavailable"
    assert checks["oidc_browser_config_file"]["status"] == checks["backup_config_file"]["status"] == "failed"
    assert "private-oidc.json" not in json.dumps(result)
    assert "private-missing-backup.json" not in json.dumps(result)
    assert not _output(root).exists()

    summary = root / "step-summary.md"
    output = root / "step-output"
    monkeypatch.setattr(ci.os, "environ", {**env, "GITHUB_STEP_SUMMARY": str(summary)})
    original = ci.run_ci
    monkeypatch.setattr(ci, "run_ci", lambda _source: original(root))
    assert ci.main(["--github-output", str(output)]) == 1
    markdown = summary.read_text()
    assert "oidc_controlled_config_source" in markdown and "backup_controlled_config_source" in markdown
    assert "private-oidc.json" not in markdown and "private-missing-backup.json" not in markdown
    assert str(root) not in markdown
    assert output.read_text() == "safe_for_upload=false\n"

    if mode == "execute":
        assert "执行在配置预检阶段阻断" in markdown
        assert "适配器执行状态未知" not in markdown


@pytest.mark.parametrize("failed_kind", ["oidc", "backup"])
def test_failed_adapter_stops_and_no_partial_evidence_is_uploadable(setup, failed_kind):
    root, config, env = setup
    config["adapters"]["backup"] = _config("production")["adapters"]["backup"]
    config["adapters"][failed_kind]["argv"][2] = "raise SystemExit(7)"
    env["CUSTOMER_CI_BACKUP_AUTHORIZED"] = "true"
    _save(setup)
    result = ci.run_ci(root, env=env)
    assert result["status"] == "blocked" and not result["safe_for_upload"]
    assert result["runner"]["not_run"] == (["backup", "workspace"] if failed_kind == "oidc" else [])
    assert list(_output(root).iterdir()) == [_output(root) / "runner-summary.json"]
    result["runner"]["adapters"][-1]["action"] = "private-log-details"
    summary = root / "step-summary.md"
    ci._write_check_summary(result, summary)
    markdown = summary.read_text()
    if failed_kind == "oidc":
        assert "OIDC · 执行失败" in markdown
        assert "备份恢复 · 尚未执行" in markdown
        assert "重试备份前" not in markdown
    else:
        assert "同源工作区 · 已完成适配器检查" in markdown
        assert "备份恢复 · 执行失败" in markdown
        assert "重试备份前" in markdown
    assert "private-log-details" not in markdown


@pytest.mark.parametrize("mode", ["check", "execute"])
@pytest.mark.parametrize("existing", ["directory", "dangling_symlink"])
def test_existing_output_is_preserved(setup, monkeypatch, existing, mode):
    root, _, env = setup
    env["CUSTOMER_CI_MODE"] = mode
    output = _output(root)
    if existing == "directory":
        output.mkdir()
        (output / "keep").write_text("keep")
    else:
        output.symlink_to("missing-output")
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("reused output"))
    result = ci.run_ci(root, env=env)
    assert result["status"] == "blocked"
    assert result["adapters_executed"] is result["safe_for_upload"] is False
    assert result["configuration"]["failed"] == ["workflow_output_directory"]
    assert _configuration_reason_codes(result) == {"fresh_output_directory_required"}
    summary = root / "workflow-summary.md"
    ci._write_check_summary(result, summary)
    assert "fresh_output_directory_required" in summary.read_text()
    assert str(output) not in summary.read_text()
    if existing == "directory":
        assert (output / "keep").read_text() == "keep"
    else:
        assert output.readlink() == Path("missing-output")


@pytest.mark.parametrize("kind,staged", [("config", False), ("config", True), ("trust", False), ("trust", True)])
def test_dirty_inputs_are_rejected_even_when_staged(setup, monkeypatch, kind, staged):
    root, _, env = setup
    path = root / ("approved.json" if kind == "config" else "trust.json")
    # Whitespace-only changes still differ from the selected version's bytes.
    path.write_bytes(path.read_bytes() + b"\n")
    if staged:
        _git_fixture(root, "add", "--", path.name)
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("dirty input executed"))
    assert "controlled_file_content_mismatch" in _configuration_reason_codes(ci.run_ci(root, env=env))
    assert not _output(root).exists()


@pytest.mark.parametrize("kind", ["config", "trust"])
def test_untracked_inputs_cannot_claim_the_checked_out_commit(setup, kind):
    root, _, env = setup
    original = "approved.json" if kind == "config" else "trust.json"
    path = root / "untracked.json"
    path.write_bytes((root / original).read_bytes())
    env["CUSTOMER_EVIDENCE_CONFIG_PATH" if kind == "config" else "CUSTOMER_EVIDENCE_TRUST_PATH"] = path.name
    assert "controlled_file_not_in_commit" in _configuration_reason_codes(ci.run_ci(root, env=env))


def test_selected_commit_must_equal_actual_head(setup):
    root, _, env = setup
    env["GITHUB_SHA"] = "b" * 40
    with pytest.raises(ci.CIError, match="checkout_commit_mismatch"):
        ci.run_ci(root, env=env)


def test_nested_directory_cannot_claim_repository_root(setup):
    root, _, env = setup
    with pytest.raises(ci.CIError, match="checkout_root_mismatch"):
        ci._verify_checkout(root / "supplier-risk-agent-demo", env["GITHUB_SHA"])


def test_inherited_git_redirection_cannot_change_source_repository(setup, monkeypatch):
    root, _, env = setup
    monkeypatch.setenv("GIT_DIR", str(root / "not-the-approved-repo"))
    monkeypatch.setenv("GIT_WORK_TREE", str(root / "not-the-approved-tree"))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.worktree")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "/private/unapproved-tree")
    assert ci.run_ci(root, env=env)["safe_for_upload"]


def test_git_reads_never_receive_customer_or_signing_secrets(setup, monkeypatch):
    root, _, env = setup
    secrets = ("EVIDENCE_ED25519_PRIVATE_KEY", "RISK_PLATFORM_SMOKE_TOKEN", "CUSTOMER_OIDC_ADAPTER_CREDENTIAL", "GITHUB_TOKEN")
    for key in secrets:
        monkeypatch.setenv(key, "synthetic-value-not-for-git")
    original = ci.subprocess.run
    calls = []
    def inspected(*args, **kwargs):
        calls.append(args[0])
        assert not set(secrets) & set(kwargs["env"])
        return original(*args, **kwargs)
    monkeypatch.setattr(ci.subprocess, "run", inspected)
    env["CUSTOMER_CI_MODE"] = "check"
    assert ci.run_ci(root, env=env)["status"] == "configured"
    assert calls


def test_literal_path_does_not_expand_wildcards(setup):
    root, _, env = setup
    path = root / "approved[1].json"
    path.write_bytes((root / "approved.json").read_bytes())
    _git_fixture(root, "--literal-pathspecs", "add", "--", path.name)
    tree = _git_fixture(root, "write-tree")
    commit = _git_fixture(root, "commit-tree", tree, data=b"Synthetic literal path fixture\n")
    _git_fixture(root, "update-ref", "HEAD", commit)
    env.update(GITHUB_SHA=commit, CUSTOMER_EVIDENCE_CONFIG_PATH=path.name)
    assert ci.run_ci(root, env=env)["safe_for_upload"]


def test_approved_tree_symlink_cannot_be_replaced_by_a_regular_working_file(setup):
    root, _, env = setup
    blob = _git_fixture(root, "hash-object", "-w", "--stdin", data=b"trust.json")
    _git_fixture(root, "update-index", "--cacheinfo", "120000," + blob + ",approved.json")
    tree = _git_fixture(root, "write-tree")
    commit = _git_fixture(root, "commit-tree", tree, data=b"Synthetic symlink fixture\n")
    _git_fixture(root, "update-ref", "HEAD", commit)
    env["GITHUB_SHA"] = commit
    assert "controlled_file_not_regular_in_commit" in _configuration_reason_codes(ci.run_ci(root, env=env))


def test_trust_file_changes_during_setup_are_rejected(setup, monkeypatch):
    root, _, env = setup
    original = ci.inspect_runner_setup
    def altered(*a, **kwargs):
        result = original(*a, **kwargs)
        path = root / "trust.json"
        path.write_bytes(path.read_bytes() + b"\n")
        return result
    monkeypatch.setattr(ci, "inspect_runner_setup", altered)
    with pytest.raises(ci.CIError, match="controlled_file_content_mismatch"):
        ci.run_ci(root, env=env)
    assert not _output(root).exists()


def test_git_replace_objects_cannot_substitute_an_unapproved_tree(setup):
    root, _, env = setup
    original_commit = env["GITHUB_SHA"]
    path = root / "approved.json"
    path.write_bytes(path.read_bytes() + b"\n")
    _snapshot(root, env)
    replacement = env["GITHUB_SHA"]
    _git_fixture(root, "update-ref", "HEAD", original_commit)
    _git_fixture(root, "replace", original_commit, replacement)
    env["GITHUB_SHA"] = original_commit
    assert "controlled_file_content_mismatch" in _configuration_reason_codes(ci.run_ci(root, env=env))


@pytest.mark.parametrize("failure", ["missing", "timeout"])
def test_git_execution_errors_have_fixed_reason_codes(setup, monkeypatch, failure):
    root, _, env = setup
    def fail(*a, **k):
        if failure == "timeout":
            raise subprocess.TimeoutExpired("private-git-command", 10)
        raise OSError("private-machine-path")
    monkeypatch.setattr(ci.subprocess, "run", fail)
    with pytest.raises(ci.CIError, match="checkout_source_unavailable"):
        ci.run_ci(root, env=env)


def test_config_execution_uses_verified_memory_snapshot(setup, monkeypatch):
    root, _, env = setup
    original = ci.inspect_runner_setup
    def altered(*a, **kwargs):
        result = original(*a, **kwargs)
        (root / "approved.json").write_text("this is not approved JSON")
        return result
    monkeypatch.setattr(ci, "inspect_runner_setup", altered)
    result = ci.run_ci(root, env=env)
    assert result["status"] == "completed" and result["safe_for_upload"]


@pytest.mark.parametrize("mutation,reason", [("unsigned", "ci_intake_verification_failed"),
    ("extra", "upload_file_set_invalid"), ("symlink", "upload_file_type_invalid"), ("sensitive", "upload_safety_failed"),
    ("unreadable", "ci_upload_review_unreadable"),
    ("duplicate_manifest", "ci_upload_review_unreadable"),
    ("duplicate_summary", "ci_runner_summary_invalid")])
def test_post_execution_revalidation_blocks_upload(setup, monkeypatch, capsys, mutation, reason):
    root, _, env = setup
    original = ci.run_customer_evidence
    def altered(config, output, **kwargs):
        result = original(config, output, **kwargs)
        if mutation == "unsigned":
            path = output / "evidence/oidc-e2e.json"
            payload = json.loads(path.read_text())
            payload.pop("signature")
            path.write_text(json.dumps(payload))
        elif mutation == "extra":
            (output / "config.json").write_text("{}")
        elif mutation == "symlink":
            (output / "secret-link").symlink_to(root / "approved.json")
        elif mutation == "unreadable":
            (output / "evidence/intake-manifest.json").write_text("private-invalid-manifest")
        elif mutation in {"duplicate_manifest", "duplicate_summary"}:
            path = output / ("runner-summary.json" if mutation == "duplicate_summary" else "evidence/intake-manifest.json")
            raw = path.read_text().lstrip()
            assert raw.startswith("{") and "tenant_id" in json.loads(raw)
            path.write_text('{"tenant_id":"private-invalid-manifest",' + raw[1:])
        else:
            path = output / "runner-summary.json"
            payload = json.loads(path.read_text())
            payload["access_token"] = "never-upload"
            path.write_text(json.dumps(payload))
        return result
    monkeypatch.setattr(ci, "run_customer_evidence", altered)
    summary, output = root / "step-summary", root / "step-output"
    real_run_ci = ci.run_ci
    monkeypatch.setattr(ci.os, "environ", {**env, "GITHUB_STEP_SUMMARY": str(summary)})
    monkeypatch.setattr(ci, "run_ci", lambda _: real_run_ci(root))
    assert ci.main(["--github-output", str(output)]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["mode"] == "execute" and result["adapters_executed"] is True
    assert result["failure_stage"] == "upload_review" and result["reason_code"] == reason
    assert result["safe_for_upload"] is result["release_authorized"] is result["deployment_performed"] is False
    assert not output.exists()
    rendered = summary.read_text()
    assert "本次阻断发生在上传前复核" in rendered
    assert reason in rendered and "新的空目标并取得本次授权" in rendered
    assert "适配器执行状态未知" not in rendered
    for value in ("private-invalid-manifest", "never-upload", str(root)):
        assert value not in rendered and value not in json.dumps(result)


def test_upload_rejects_runner_config_scope_drift(setup, monkeypatch):
    root, _, env = setup
    original = ci.run_customer_evidence

    def altered(config, output, **kwargs):
        result = original(config, output, **kwargs)
        path = output / "runner-summary.json"
        summary = json.loads(path.read_text())
        summary["config_hash"] = "f" * 64
        summary["summary_hash"] = runner_summary_hash(summary)
        path.write_text(json.dumps(summary))
        return result

    monkeypatch.setattr(ci, "run_customer_evidence", altered)
    with pytest.raises(ci.CIError, match="ci_runner_config_scope_mismatch"):
        ci.run_ci(root, env=env)


def test_upload_rejects_runner_summary_scope_drift_even_with_rehashed_summary(setup, monkeypatch):
    root, _, env = setup
    original = ci.run_customer_evidence

    def altered(config, output, **kwargs):
        result = original(config, output, **kwargs)
        path = output / "runner-summary.json"
        summary = json.loads(path.read_text())
        summary["tenant_id"] = "tenant-b"
        summary["summary_hash"] = runner_summary_hash(summary)
        path.write_text(json.dumps(summary))
        return result

    monkeypatch.setattr(ci, "run_customer_evidence", altered)
    with pytest.raises(ci.CIError, match="ci_runner_summary_invalid"):
        ci.run_ci(root, env=env)


def test_upload_rejects_execution_id_drift_even_with_rehashed_summary(setup, monkeypatch):
    root, _, env = setup
    original = ci.run_customer_evidence

    def altered(config, output, **kwargs):
        result = original(config, output, **kwargs)
        path = output / "runner-summary.json"
        summary = json.loads(path.read_text())
        summary["execution_id"] = "gha-223-1"
        summary["summary_hash"] = runner_summary_hash(summary)
        path.write_text(json.dumps(summary))
        return result

    monkeypatch.setattr(ci, "run_customer_evidence", altered)
    with pytest.raises(ci.CIError, match="ci_runner_summary_invalid"):
        ci.run_ci(root, env=env)


@pytest.mark.parametrize("digest", ["a" * 64, "sha256:" + "a" * 64])
def test_request_uses_actual_upload_outputs(setup, digest):
    _, _, env = setup
    request = ci.upload_request({**env, "CUSTOMER_UPLOAD_ARTIFACT_ID": "456", "CUSTOMER_UPLOAD_ARTIFACT_DIGEST": digest})
    assert request["artifact_id"] == 456 and request["archive_sha256"] == "a" * 64
    assert request["artifact_name"] == "customer-evidence-gha-223-2"
    assert request["run_attempt"] == 2 and request["release_batch_id"] == env["CUSTOMER_CI_BATCH_ID"]


@pytest.mark.parametrize("key,value", [("CUSTOMER_UPLOAD_ARTIFACT_ID", ""), ("CUSTOMER_UPLOAD_ARTIFACT_DIGEST", ""),
    ("CUSTOMER_UPLOAD_ARTIFACT_ID", "0"),
    ("CUSTOMER_UPLOAD_ARTIFACT_DIGEST", "latest"), ("CUSTOMER_CI_BATCH_ID", "bad\ninjected=true")])
def test_invalid_upload_outputs_do_not_create_request(setup, key, value):
    _, _, env = setup
    env.update(CUSTOMER_UPLOAD_ARTIFACT_ID="456", CUSTOMER_UPLOAD_ARTIFACT_DIGEST="a" * 64)
    env[key] = value
    with pytest.raises(ValueError):
        ci.upload_request(env)


def test_cli_errors_do_not_echo_private_config_or_exception(setup, monkeypatch, capsys):
    def fail(*a, **k):
        raise ValueError("private-command-with-sensitive-value")
    monkeypatch.setattr(ci, "run_ci", fail)
    assert ci.main([]) == 2
    rendered = capsys.readouterr().out
    assert "private-command" not in rendered
    result = json.loads(rendered)
    assert result["safe_for_upload"] is False
    assert result["adapters_executed"] is None


@pytest.mark.parametrize("error", [ci.CIError("ci_intake_verification_failed"), OSError("private-output-path")])
@pytest.mark.parametrize("mode,executed", [("check", False), ("execute", None)])
def test_cli_exception_does_not_claim_execute_mode_never_ran(monkeypatch, capsys, error, mode, executed):
    monkeypatch.setenv("CUSTOMER_CI_MODE", mode)
    def fail(*args, **kwargs):
        raise error
    monkeypatch.setattr(ci, "run_ci", fail)
    assert ci.main([]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["mode"] == mode
    assert result["adapters_executed"] is executed
    assert result["safe_for_upload"] is False
    assert "private-output-path" not in json.dumps(result)


def test_cli_preserves_execution_fact_when_github_output_write_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CUSTOMER_CI_MODE", "execute")
    monkeypatch.setattr(ci, "run_ci", lambda *a, **k: {"status": "completed", "adapters_executed": True, "safe_for_upload": True})
    assert ci.main(["--github-output", str(tmp_path / "missing" / "output")]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["adapters_executed"] is True
    assert result["safe_for_upload"] is False


def test_candidate_summary_is_not_source_success_or_release_approval(setup, monkeypatch, capsys):
    root, _, env = setup
    env.update(CUSTOMER_UPLOAD_ARTIFACT_ID="456", CUSTOMER_UPLOAD_ARTIFACT_DIGEST="a" * 64,
               GITHUB_STEP_SUMMARY=str(root / "summary"))
    monkeypatch.setattr(ci.os, "environ", env)
    assert ci.main(["--upload-request"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert not result["source_run_success_verified"] and not result["release_authorized"]
    assert result["status"] == "candidate"
    assert result["mode"] == "upload-request" and result["adapters_executed"] is False and result["safe_for_upload"] is False
    assert "等待本工作流成功结束" in (root / "summary").read_text()


@pytest.mark.parametrize("scenario", ["invalid_digest", "existing_file", "existing_symlink", "check_mode"])
def test_candidate_file_rejects_invalid_or_existing_destination(setup, monkeypatch, capsys, scenario):
    root, _, env = setup
    env.update(CUSTOMER_UPLOAD_ARTIFACT_ID="456", CUSTOMER_UPLOAD_ARTIFACT_DIGEST="a" * 64,
               GITHUB_STEP_SUMMARY=str(root / "summary"))
    request_path, original = root / "request.json", root / "original.json"
    args = ["--upload-request", "--request-output", str(request_path)]
    if scenario == "invalid_digest":
        env["CUSTOMER_UPLOAD_ARTIFACT_DIGEST"] = ""
    elif scenario == "existing_file":
        request_path.write_text("existing request")
    elif scenario == "existing_symlink":
        original.write_text("existing request")
        request_path.symlink_to(original)
    else:
        args.pop(0)
        env["CUSTOMER_CI_MODE"] = "check"
        monkeypatch.setattr(ci, "run_ci", lambda *_: pytest.fail("invalid mode should stop before CI"))
    monkeypatch.setattr(ci.os, "environ", env)
    assert ci.main(args) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "blocked"
    if scenario in ("existing_file", "existing_symlink"):
        assert request_path.read_text() == "existing request"
        assert request_path.is_symlink() == (scenario == "existing_symlink")
    else:
        assert not request_path.exists()


def test_workflow_has_manual_protected_execution_and_guarded_fixed_upload():
    # Keep this guard dependency-free; YAML/shell parsing is also done at stage QA.
    workflow = Path(__file__).resolve().parents[2] / ".github/workflows/customer-evidence.yml"
    text = workflow.read_text()
    assert "workflow_dispatch:" in text and "pull_request:" not in text
    assert "environment: customer-evidence" in text and "default: check" in text
    assert "cancel-in-progress: false" in text and "persist-credentials: false" in text
    assert "ref: ${{ github.sha }}" in text
    assert "success() && steps.evidence.outputs.safe_for_upload == 'true'" in text
    formal_upload = text.split("      - name: Upload Verified Customer Evidence", 1)[1].split("      - name:", 1)[0]
    assert "overwrite:" not in formal_upload
    assert "name: customer-evidence-gha-${{ github.run_id }}-${{ github.run_attempt }}\n" in formal_upload and "path: supplier-risk-agent-demo/customer-evidence-run/" in text
    assert "artifact-id" in text and "artifact-digest" in text
    assert "actions: write" not in text and "id-token: write" not in text
    assert "!cancelled() && inputs.mode == 'check' && steps.evidence.outputs.static_report_ready == 'true'" in text
    static_upload, remainder = text.split("      - name: Upload Static Check Report\n", 1)[1].split(
        "      - name: Link This Attempt's Static Report\n", 1
    )
    summary_step = remainder.split("      - name: Upload Verified Customer Evidence", 1)[0]
    assert "id: upload_static" in static_upload
    assert "name: customer-evidence-static-check-gha-${{ github.run_id }}-${{ github.run_attempt }}\n" in static_upload
    assert "overwrite:" not in static_upload
    assert "!cancelled() && steps.upload_static.outcome == 'success'" in summary_step
    assert "${{ steps.upload_static.outputs.artifact-url }}" in summary_step

    missing_step = summary_step.split("      - name: Explain Missing Static Report", 1)[1]
    assert "!cancelled() && inputs.mode == 'check'" in missing_step
    assert "steps.upload_static.outputs.artifact-url == ''" in missing_step
    assert "working-directory: ${{ runner.temp }}" in missing_step
    assert "不用历史工件替代" in missing_step
    candidate, missing_candidate = text.split("      - name: Describe Candidate Reception Request", 1)[1].split(
        "      - name: Explain Missing Candidate Reception Request", 1
    )
    assert "steps.upload.outcome == 'success'" in candidate
    assert "outputs.artifact-id != ''" not in candidate
    assert "${{ steps.upload.outputs.artifact-id }}" in candidate
    assert "${{ steps.upload.outputs.artifact-digest }}" in candidate
    request_upload = candidate.split("      - name: Upload Candidate Reception Request", 1)[1].split("      - name:", 1)[0]
    assert "steps.reception_request.outcome == 'success'" in request_upload
    assert "inputs.mode == 'execute'" in request_upload and "overwrite:" not in request_upload
    assert "name: customer-evidence-request-gha-${{ github.run_id }}-${{ github.run_attempt }}" in request_upload
    assert "path: ${{ steps.reception_request.outputs.path }}" in request_upload
    assert "continue-on-error" not in request_upload and "if-no-files-found: error" in request_upload
    assert "!cancelled() && inputs.mode == 'execute' && steps.confirm_request.outcome != 'success'" in missing_candidate


@pytest.mark.parametrize("artifact_id,url,upload,generated,confirmed,expected", [
    ("", "", "success", "success", False, "未确认有效的上传回执"),
    ("not-an-id", "", "success", "success", False, "未确认有效的上传回执"),
    ("", "", "failure", "success", False, "未确认独立请求工件已上传"),
    ("", "", "skipped", "failure", False, "候选请求未生成"),
    ("789", "", "success", "success", True, "customer-evidence-request-gha-223-2"),
    ("789", "https://github.com/example/repo/actions/runs/223/artifacts/789",
     "success", "success", True, "[下载本次尝试的候选接收请求]"),
])
def test_candidate_handoff_executes_workflow_shell(tmp_path, artifact_id, url, upload, generated, confirmed, expected):
    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/customer-evidence.yml").read_text()
    summary = tmp_path / "step-summary.md"
    env = {
        "GITHUB_STEP_SUMMARY": str(summary), "GITHUB_RUN_ID": "223", "GITHUB_RUN_ATTEMPT": "2",
        "REQUEST_ARTIFACT_ID": artifact_id, "REQUEST_ARTIFACT_URL": url, "REQUEST_UPLOAD_OUTCOME": upload,
        "REQUEST_OUTCOME": generated, "UPLOAD_OUTCOME": "success", "SAFE_FOR_UPLOAD": "true",
        "EVIDENCE_OUTCOME": "success",
    }

    def run_step(name):
        step = workflow.split(f"      - name: {name}\n", 1)[1].split("\n      - name:", 1)[0]
        return subprocess.run(["bash", "-e", "-o", "pipefail", "-c", dedent(step.split("        run: |\n", 1)[1])],
                              env=env, capture_output=True, text=True, check=False)

    if upload == "success":
        check = run_step("Link This Attempt's Candidate Request")
        assert check.returncode == (0 if confirmed else 1)
    if not confirmed:
        assert not summary.exists()
        assert run_step("Explain Missing Candidate Reception Request").returncode == 0
    markdown = summary.read_text()
    assert expected in markdown
    if confirmed:
        assert "来源工作流成功结束后" in markdown
    else:
        assert "不要使用日志中的预览、历史请求或手工拼接请求" in markdown
        assert "下载本次尝试的候选接收请求" not in markdown



@pytest.mark.parametrize("blocked", [False, True])
def test_static_check_file_is_portable_and_never_eligible_as_evidence(setup, monkeypatch, blocked):
    root, _, env = setup
    env["CUSTOMER_CI_MODE"] = "check"
    original = ci.run_ci

    def check(_):
        result = original(root, env=env)
        if blocked:
            config = result["configuration"]
            result["status"] = config["status"] = "blocked"
            config["failed"] = ["workspace_credential", "private-value"]
            config["checks"].append({"key": "private-value", "status": "failed", "action": "/private/raw-value"})
        return result

    monkeypatch.setenv("CUSTOMER_CI_MODE", "check")
    monkeypatch.setattr(ci, "run_ci", check)
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("executed a static adapter"))
    report, output = root / "runner-static-check.json", root / "github-output"
    assert ci.main(["--static-report", str(report), "--github-output", str(output)]) == int(blocked)
    assert output.read_text().splitlines() == ["safe_for_upload=false", "static_report_ready=true"]
    raw = report.read_text()
    assert "private-value" not in raw and "raw-value" not in raw and env["GITHUB_SHA"] not in raw
    brief = build_brief(target="pilot", regression_path=None, preflight_path=None, runner_check_path=report,
                        runner_scope={"tenant_id": env["CUSTOMER_CI_TENANT_ID"], "release_batch_id": env["CUSTOMER_CI_BATCH_ID"],
                                      "execution_id": "gha-223-2", "commit_sha": env["GITHUB_SHA"]})
    assert "范围与给定范围一致" in brief
    assert ("其他阻断 | Runner 管理员 | 1" in brief) is blocked
    assert not _output(root).exists()
    output.unlink()
    assert ci.main(["--static-report", str(report), "--github-output", str(output)]) == 2
    assert report.read_text() == raw and not output.exists()


def test_execute_mode_cannot_write_portable_static_report(tmp_path, monkeypatch):
    monkeypatch.setenv("CUSTOMER_CI_MODE", "execute")
    monkeypatch.setattr(ci, "run_ci", lambda *a: pytest.fail("ran with a check-only argument"))
    report = tmp_path / "runner-static-check.json"
    assert ci.main(["--static-report", str(report)]) == 2
    assert not report.exists()


@pytest.mark.parametrize('mutation', ['missing', 'null', 'previous_attempt', 'another_run'])
def test_ci_rejects_manifest_attempt_drift_even_after_all_summary_hashes_refresh(setup, monkeypatch, mutation):
    from scripts.intake_customer_evidence import _manifest_hash
    root, _, env = setup
    original = ci.run_customer_evidence
    saved = {}
    def altered(config, output, **kwargs):
        result = original(config, output, **kwargs)
        path = output/'evidence/intake-manifest.json'
        manifest = json.loads(path.read_text())
        assert manifest['execution_id'] == 'gha-223-2'
        if mutation == 'missing': manifest.pop('execution_id')
        else: manifest['execution_id'] = {'null':None, 'previous_attempt':'gha-223-1', 'another_run':'gha-222-2'}[mutation]
        manifest['manifest_hash'] = _manifest_hash(manifest)
        path.write_text(json.dumps(manifest))
        summary_path = output/'runner-summary.json'
        summary = json.loads(summary_path.read_text())
        summary['intake_manifest_hash'] = manifest['manifest_hash']
        summary['summary_hash'] = runner_summary_hash(summary)
        summary_path.write_text(json.dumps(summary))
        saved.update({p:p.read_bytes() for p in output.rglob('*.json')})
        return result
    monkeypatch.setattr(ci, 'run_customer_evidence', altered)
    with pytest.raises(ci.CIError, match='ci_intake_verification_failed'):
        ci.run_ci(root, env=env)
    assert saved and all(p.read_bytes() == value for p,value in saved.items())


@pytest.mark.parametrize('mutation', ['missing', 'null', 'previous_attempt', 'another_run'])
def test_receiver_rejects_manifest_attempt_drift_after_verified_origin_and_zip(setup, mutation):
    from scripts.intake_customer_evidence import _manifest_hash
    root, config, env = setup
    assert ci.run_ci(root, env=env)['safe_for_upload']
    files = {p.relative_to(_output(root)).as_posix():p.read_bytes() for p in _output(root).rglob('*.json')}
    manifest = json.loads(files['evidence/intake-manifest.json'])
    if mutation == 'missing': manifest.pop('execution_id')
    else: manifest['execution_id'] = {'null':None, 'previous_attempt':'gha-223-1', 'another_run':'gha-222-2'}[mutation]
    manifest['manifest_hash'] = _manifest_hash(manifest)
    files['evidence/intake-manifest.json'] = json.dumps(manifest).encode()
    summary = json.loads(files['runner-summary.json'])
    summary['intake_manifest_hash'] = manifest['manifest_hash']
    summary['summary_hash'] = runner_summary_hash(summary)
    files['runner-summary.json'] = json.dumps(summary).encode()
    client = _client(files, env)
    now = datetime.now(timezone.utc)
    client.run.update(run_started_at=(now-timedelta(minutes=5)).isoformat(), updated_at=now.isoformat())
    client.artifact['created_at'] = now.isoformat()
    output = root/'rejected-receipt'
    before = {p:p.read_bytes() for p in _output(root).rglob('*.json')}
    with pytest.raises(ReceptionError, match='intake_verification_failed'):
        receive_customer_artifact(client.request, output, repository=env['GITHUB_REPOSITORY'], workflow_id=42,
            commit_sha=env['GITHUB_SHA'], tenant_id='tenant-a', target='pilot', release_batch_id=env['CUSTOMER_CI_BATCH_ID'],
            trust_directory_path=root/'trust.json', expected_trust_directory_hash=env['CUSTOMER_EVIDENCE_TRUST_HASH'],
            deployment_identity={**config['deployment_identity'], 'commit_sha':env['GITHUB_SHA']}, client=client, now=now)
    assert not output.exists()
    assert not list(root.glob('.customer-artifact-*'))
    assert all(p.read_bytes() == value for p,value in before.items())


def _replace_with_old_signed_oidc(root, env):
    """Run local synthetic adapters twice; preserve old signed bytes as-is."""
    from scripts.customer_evidence_runner import run_customer_evidence
    from scripts.intake_customer_evidence import _manifest_hash
    old_config = _config()
    old_config.update(commit_sha=env['GITHUB_SHA'], execution_id='gha-223-1', release_batch_id=env['CUSTOMER_CI_BATCH_ID'])
    old_config['deployment_identity']['commit_sha'] = env['GITHUB_SHA']
    old = root/'previous-attempt'
    assert run_customer_evidence(old_config, old, env=env, trust_directory_path=root/'trust.json',
        expected_trust_directory_hash=env['CUSTOMER_EVIDENCE_TRUST_HASH'])['status'] == 'completed'
    old_files = {p:p.read_bytes() for p in old.rglob('*.json')}
    files = {p.relative_to(_output(root)).as_posix():p.read_bytes() for p in _output(root).rglob('*.json')}
    manifest = json.loads(files['evidence/intake-manifest.json'])
    old_manifest = json.loads((old/'evidence/intake-manifest.json').read_text())
    oidc_entry = next(row for row in old_manifest['entries'] if row['kind'] == 'oidc')
    manifest['entries'] = [oidc_entry if row['kind'] == 'oidc' else row for row in manifest['entries']]
    manifest['manifest_hash'] = _manifest_hash(manifest)
    files['evidence/intake-manifest.json'] = json.dumps(manifest).encode()
    files['evidence/oidc-e2e.json'] = (old/'evidence/oidc-e2e.json').read_bytes()
    summary = json.loads(files['runner-summary.json'])
    summary['intake_manifest_hash'] = manifest['manifest_hash']
    summary['summary_hash'] = runner_summary_hash(summary)
    files['runner-summary.json'] = json.dumps(summary).encode()
    assert manifest['execution_id'] == summary['execution_id'] == 'gha-223-2'
    assert json.loads(files['evidence/oidc-e2e.json'])['payload']['test_run_id'] == 'gha-223-1'
    return files, old_files


def test_ci_rejects_intact_old_signed_oidc_under_new_attempt_manifest(setup, monkeypatch):
    root, _, env = setup
    original = ci.run_customer_evidence
    saved = {}
    def altered(config, output, **kwargs):
        result = original(config, output, **kwargs)
        files, old_files = _replace_with_old_signed_oidc(root, env)
        saved.update(old_files)
        for name, content in files.items(): (output/name).write_bytes(content)
        return result
    monkeypatch.setattr(ci, 'run_customer_evidence', altered)
    with pytest.raises(ci.CIError, match='ci_intake_verification_failed'):
        ci.run_ci(root, env=env)
    assert saved and all(p.read_bytes() == content for p,content in saved.items())


def test_receiver_rejects_intact_old_signed_oidc_even_when_outer_attempt_matches(setup):
    root, config, env = setup
    assert ci.run_ci(root, env=env)['safe_for_upload']
    files, old_files = _replace_with_old_signed_oidc(root, env)
    client = _client(files, env)
    now = datetime.now(timezone.utc)
    client.run.update(run_started_at=(now-timedelta(minutes=5)).isoformat(), updated_at=now.isoformat())
    client.artifact['created_at'] = now.isoformat()
    output = root/'rejected-old-payload'
    with pytest.raises(ReceptionError, match='intake_verification_failed'):
        receive_customer_artifact(client.request, output, repository=env['GITHUB_REPOSITORY'], workflow_id=42,
            commit_sha=env['GITHUB_SHA'], tenant_id='tenant-a', target='pilot', release_batch_id=env['CUSTOMER_CI_BATCH_ID'],
            trust_directory_path=root/'trust.json', expected_trust_directory_hash=env['CUSTOMER_EVIDENCE_TRUST_HASH'],
            deployment_identity={**config['deployment_identity'], 'commit_sha':env['GITHUB_SHA']}, client=client, now=now)
    assert not output.exists() and not list(root.glob('.customer-artifact-*'))
    assert all(p.read_bytes() == content for p,content in old_files.items())


@pytest.mark.parametrize("mode", ["check", "execute"])
def test_reports_all_workflow_scope_mismatches_before_adapter_config(setup, monkeypatch, mode):
    root, config, env = setup
    env["CUSTOMER_CI_MODE"] = mode
    for field in ("target", "tenant_id", "release_batch_id", "commit_sha", "execution_id"):
        config[field] = "private-sentinel"
    config["deployment_identity"]["commit_sha"] = "private-sentinel"
    _save(setup)
    monkeypatch.setattr(ci, "inspect_runner_setup", lambda *a, **k: pytest.fail("used mismatched configuration"))
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("executed mismatched configuration"))
    result = ci.run_ci(root, env=env)
    assert result["status"] == "blocked"
    assert result["safe_for_upload"] is result["adapters_executed"] is False
    assert result["configuration"]["external_checks_performed"] is False
    assert "scope_hash" not in result["configuration"]
    assert result["configuration"]["failed"] == [
        "workflow_binding_target", "workflow_binding_tenant_id", "workflow_binding_release_batch_id",
        "workflow_binding_commit_sha", "workflow_binding_execution_id", "workflow_binding_deployment_commit",
    ]
    summary = root / "binding-summary.md"
    ci._write_check_summary(result, summary)
    assert all(key in summary.read_text() for key in result["configuration"]["failed"])
    assert "private-sentinel" not in json.dumps(result) + summary.read_text()
    assert not _output(root).exists()


def test_blocked_ci_shows_intake_issue_on_workflow_summary_without_enabling_upload(setup, monkeypatch, capsys):
    from scripts import intake_customer_evidence as intake

    root, _, env = setup
    original_run, original_envelope = ci.run_ci, intake.build_envelope

    def fail_oidc(payload, **options):
        if payload["schema_version"] == "oidc-e2e-evidence-v1":
            raise ValueError("private-signing-error")
        return original_envelope(payload, **options)

    monkeypatch.setattr(intake, "build_envelope", fail_oidc)
    monkeypatch.setattr(ci, "run_ci", lambda _: original_run(root))
    summary, output = root / "step-summary", root / "step-output"
    monkeypatch.setattr(ci.os, "environ", {**env, "GITHUB_STEP_SUMMARY": str(summary)})
    assert ci.main(["--github-output", str(output)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "blocked"
    assert all(adapter["status"] == "completed" for adapter in result["runner"]["adapters"])
    assert "OIDC · 已完成适配器检查" in summary.read_text()
    assert "适配器输出未通过整批摄取核验" in summary.read_text()
    assert "intake_inputs_invalid" in summary.read_text()
    assert "（oidc）" in summary.read_text()
    assert "private-signing-error" not in summary.read_text()
    assert output.read_text() == "safe_for_upload=false\n"
    assert not (_output(root) / "evidence").exists()


@pytest.mark.parametrize("mode", ["check", "execute"])
def test_trust_blockers_do_not_hide_controlled_adapter_sources(setup, monkeypatch, mode):
    root, config, env = setup
    config["adapters"]["oidc"] = {"argv": [sys.executable, "/private/customer_oidc_browser_adapter.cjs"]}
    config["adapters"]["backup"] = {"argv": [sys.executable, "-m", "scripts.customer_postgres_backup_adapter"]}
    _save(setup)
    env.update(
        CUSTOMER_CI_MODE=mode,
        CUSTOMER_EVIDENCE_TRUST_HASH="",
        EVIDENCE_ED25519_PRIVATE_KEY="",
        CUSTOMER_OIDC_BROWSER_CONFIG_PATH="missing-browser.json",
        CUSTOMER_POSTGRES_BACKUP_CONFIG_PATH="missing-backup.json",
    )
    monkeypatch.setattr(ci, "inspect_runner_setup", lambda *a, **k: pytest.fail("inspected setup without trust"))
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("executed with blocked setup"))
    result = ci.run_ci(root, env=env)
    assert set(result["configuration"]["failed"]) == {
        "trust_hash", "ci_signing", "oidc_controlled_config_source", "backup_controlled_config_source",
    }
    assert result["status"] == "blocked"
    assert result["adapters_executed"] is result["safe_for_upload"] is False
    assert "missing-browser.json" not in json.dumps(result)
    assert not _output(root).exists()

    if mode == "check":
        scope = {
            "target": env["CUSTOMER_CI_TARGET"], "tenant_id": env["CUSTOMER_CI_TENANT_ID"],
            "release_batch_id": env["CUSTOMER_CI_BATCH_ID"], "commit_sha": env["GITHUB_SHA"],
            "execution_id": f"gha-{env['GITHUB_RUN_ID']}-{env['GITHUB_RUN_ATTEMPT']}",
        }
        portable = ci.project_static_runner_report(result)
        matched = ci.render_runner_diagnostic(portable, expected_scope=scope)
        assert "阻断处理清单" in matched
        for label in ("执行证据签名", "公钥目录与独立摘要", "获批 OIDC 配置文件", "备份与恢复目标配置"):
            assert label in matched
        wrong_scope = {**scope, "execution_id": scope["execution_id"].rsplit("-", 1)[0] + "-999"}
        mismatched = ci.render_runner_diagnostic(portable, expected_scope=wrong_scope)
        assert "未采用其待办" in mismatched
        assert "阻断处理清单" not in mismatched
    else:
        assert "scope_hash" not in result["configuration"]



@pytest.mark.parametrize("step,shown", [
    ("provider_response", "IdP 的拒绝记录"),
    ("return_to_app", "反向代理路由"),
    ("provider_callback", "实际请求平台退出回调"),
    ("private-unrecognized-step", None),
])
def test_oidc_logout_handoff_in_source_workflow_summary(setup, monkeypatch, capsys, step, shown):
    root, config, env = setup
    config["adapters"]["backup"] = _config("production")["adapters"]["backup"]
    env["CUSTOMER_CI_BACKUP_AUTHORIZED"] = "true"
    config["adapters"]["oidc"]["argv"][2] = (
        "import os, json, pathlib;"
        "pathlib.Path(os.environ['CUSTOMER_EVIDENCE_OUTPUT']).write_text(json.dumps(dict("
        "schema_version='oidc-e2e-evidence-v1', passed=False,"
        "tenant_id=os.environ['CUSTOMER_EVIDENCE_TENANT_ID'], test_run_id=os.environ['CUSTOMER_EXECUTION_ID'],"
        "checks=dict(logout='failed'), reason_code='oidc_browser_logout_failed',"
        f"logout_failure_step={step!r}, logout_ui_state='private-page-text')));"
        "raise SystemExit(1)"
    )
    _save(setup)
    summary = root / "step-summary.md"
    output = root / "step-output"
    real_run_ci = ci.run_ci
    monkeypatch.setattr(ci.os, "environ", {**env, "GITHUB_STEP_SUMMARY": str(summary)})
    monkeypatch.setattr(ci, "run_ci", lambda _: real_run_ci(root))
    assert ci.main(["--github-output", str(output)]) == 1
    assert output.read_text() == "safe_for_upload=false\n"
    assert sorted(path.name for path in _output(root).iterdir()) == ["runner-summary.json"]
    result = json.loads(capsys.readouterr().out)
    assert not result["release_authorized"]
    assert result["runner"]["not_run"] == ["backup", "workspace"]
    markdown = summary.read_text()
    assert "OIDC · 执行失败" in markdown and "备份恢复 · 尚未执行" in markdown
    assert "private-page-text" not in markdown and "private-unrecognized-step" not in markdown
    if shown:
        assert f"OIDC 退出排查（`{step}`）" in markdown
        assert shown in markdown
    else:
        assert "OIDC 退出排查" not in markdown


def test_workflow_does_not_publish_upstream_logout_action_text():
    result = {
        "mode": "execute", "runner": {"status": "blocked", "not_run": ["workspace"],
            "adapters": [{"kind": "oidc", "status": "failed", "diagnostics": {
                "failed_checks": ["logout"], "logout_failure_step": "provider_response",
                "actions": [{"check": "logout", "action": "private-action-text"}],
            }}]},
    }
    summary = "\n".join(ci._blocked_adapter_summary_lines(result))
    assert "客户身份管理员" in summary
    assert "private-action-text" not in summary


@pytest.mark.parametrize("kind,schema,failed,not_run,execution_field,action", [
    ("oidc", "oidc-e2e-evidence-v1", "token_refresh", "logout", "test_run_id", "刷新权限"),
    ("workspace", "running-workspace-smoke-v1", "auth", "runtime", None, "短期令牌"),
    ("backup", "backup-restore-evidence-v1", "restore_completed", "decision_smoke", "execution_id", "恢复事务"),
])
def test_source_workflow_handoff_shows_known_adapter_check_results(
        setup, monkeypatch, capsys, kind, schema, failed, not_run, execution_field, action):
    root, config, env = setup
    config["adapters"]["backup"] = _config("production")["adapters"]["backup"]
    env["CUSTOMER_CI_BACKUP_AUTHORIZED"] = "true"
    config["adapters"][kind]["argv"][2] = (
        "import os, json, pathlib;"
        f"p=dict(schema_version={schema!r}, passed=False, "
        "tenant_id=os.environ['CUSTOMER_EVIDENCE_TENANT_ID'], "
        f"target={config['target']!r}, checks={{{failed!r}:'failed', {not_run!r}:'not_run', 'private-check':'failed'}}, "
        "private_detail='private-output');"
        f"p.update({{{execution_field!r}:os.environ['CUSTOMER_EXECUTION_ID']}} if {execution_field is not None!r} else {{}});"
        "pathlib.Path(os.environ['CUSTOMER_EVIDENCE_OUTPUT']).write_text(json.dumps(p));"
        "raise SystemExit(1)"
    )
    _save(setup)
    summary, output = root / "step-summary", root / "step-output"
    real_run_ci = ci.run_ci
    monkeypatch.setattr(ci.os, "environ", {**env, "GITHUB_STEP_SUMMARY": str(summary)})
    monkeypatch.setattr(ci, "run_ci", lambda _: real_run_ci(root))
    assert ci.main(["--github-output", str(output)]) == 1
    assert output.read_text() == "safe_for_upload=false\n"
    assert sorted(path.name for path in _output(root).iterdir()) == ["runner-summary.json"]
    result = json.loads(capsys.readouterr().out)
    assert result["release_authorized"] is False
    markdown = summary.read_text()
    assert f"`{failed}` 检查失败" in markdown
    assert action in markdown
    assert f"未运行的检查：`{not_run}`" in markdown
    assert "private-" not in markdown
    if kind == "backup":
        assert "新的空目标并取得本次授权" in markdown


@pytest.mark.parametrize("target", ["pilot", "production"])
def test_source_workflow_explains_backup_head_mismatch_after_adapter_exit_zero(setup, monkeypatch, capsys, target):
    root, config, env = setup
    config["target"] = env["CUSTOMER_CI_TARGET"] = target
    config["adapters"]["backup"] = _config("production")["adapters"]["backup"]
    config["adapters"]["workspace"] = _config(target)["adapters"]["workspace"]
    config["deployment_identity"]["migration_head"] = "approved-head-private-sentinel"
    env["CUSTOMER_CI_BACKUP_AUTHORIZED"] = "true"
    _save(setup)

    summary, output = root / "step-summary", root / "step-output"
    real_run_ci = ci.run_ci
    monkeypatch.setattr(ci.os, "environ", {**env, "GITHUB_STEP_SUMMARY": str(summary)})
    monkeypatch.setattr(ci, "run_ci", lambda _: real_run_ci(root))
    assert ci.main(["--github-output", str(output)]) == 1
    result = json.loads(capsys.readouterr().out)
    backup = next(item for item in result["runner"]["adapters"] if item["kind"] == "backup")
    assert backup["exit_code"] == 0 and backup["status"] == "failed"
    assert backup["reason_code"] == "adapter_migration_head_mismatch"
    assert result["runner"]["not_run"] == []
    assert not result["release_authorized"]
    assert output.read_text() == "safe_for_upload=false\n"
    assert sorted(path.name for path in _output(root).iterdir()) == ["runner-summary.json"]
    markdown = summary.read_text()
    assert "备份恢复验收未接收（`adapter_migration_head_mismatch`）" in markdown
    assert "客户数据库负责人和发布负责人" in markdown
    assert "新的空目标并取得本次授权" in markdown
    assert "approved-head-private-sentinel" not in markdown
