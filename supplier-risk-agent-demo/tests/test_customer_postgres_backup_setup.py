"""Offline backup diagnostics use fake tools and synthetic URL references."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import socket
import sys

import pytest

from scripts import customer_evidence_ci as ci
from scripts import customer_evidence_runner as runner
from scripts import customer_postgres_backup_adapter as backup
from scripts import customer_postgres_backup_setup as setup
from scripts.verify_release_artifact_safety import verify_artifacts
from test_customer_evidence_runner import _config
from test_customer_postgres_backup_adapter import configured


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def backup_setup(configured, tmp_path):
    data, environment = configured
    environment["SOURCE_PG_URL"] += "?sslmode=verify-full"
    environment["RESTORE_PG_URL"] += "?sslmode=verify-full"
    config = _config()
    config["adapters"]["backup"] = {"argv": [sys.executable, "-m", setup.MODULE], "timeout_seconds": 600}
    data["migration_head"] = config["deployment_identity"]["migration_head"]
    path = tmp_path / "backup.json"
    path.write_text(json.dumps(data))
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("pg_dump", "pg_restore"):
        tool = tools / name
        tool.write_text("must never execute this fixture")
        tool.chmod(0o700)
    environment.update(PYTHONPATH=str(ROOT), CUSTOMER_POSTGRES_BACKUP_CONFIG=str(path), CUSTOMER_POSTGRES_BIN=str(tools))
    environment.pop("CUSTOMER_BACKUP_RESTORE_AUTHORIZED")
    return config, environment, data


def test_setup_reports_unverified_transport_without_exposing_url(backup_setup):
    config, environment, _ = backup_setup
    environment["SOURCE_PG_URL"] = environment["SOURCE_PG_URL"].replace("verify-full", "disable")
    result = runner.inspect_runner_setup(config, env=environment)
    assert result["status"] == "blocked"
    assert "backup_transport_security" in result["failed"]
    assert "private-db-password" not in json.dumps(result)


def _save(environment, data):
    Path(environment["CUSTOMER_POSTGRES_BACKUP_CONFIG"]).write_text(json.dumps(data))


def test_offline_backup_setup_never_connects_executes_or_creates_evidence(backup_setup, tmp_path, monkeypatch):
    config, environment, _ = backup_setup
    def forbidden(*args, **kwargs):
        pytest.fail("offline backup setup performed external work")
    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(backup, "create_engine", forbidden)
    monkeypatch.setattr(backup.subprocess, "run", forbidden)
    monkeypatch.setattr(runner.subprocess, "Popen", forbidden)
    monkeypatch.setattr(runner.tempfile, "TemporaryDirectory", forbidden)
    before = sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*"))
    result = runner.inspect_runner_setup(config, env=environment)
    assert result["status"] == "configured", result
    assert not result["adapters_executed"] and not result["external_checks_performed"] and not result["release_authorized"]
    authorization = next(item for item in result["checks"] if item["key"] == "backup_restore_authorization")
    assert authorization["status"] == "not_configured" and not authorization["required"]
    assert sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*")) == before
    job_summary = tmp_path / "job-summary.md"
    ci._write_check_summary(ci._configuration_result(result, "check"), job_summary)
    markdown = job_summary.read_text()
    assert "静态配置检查通过" in markdown
    assert "执行前待确认项" in markdown and "backup_restore_authorization" in markdown
    assert "阻断项：修复后重新预检。" not in markdown
    raw = json.dumps(result)
    for private in ("private-db-password", str(tmp_path), str(ROOT), environment["SOURCE_PG_URL"]):
        assert private not in raw
    summary = tmp_path / "summary.json"
    summary.write_text(raw)
    assert verify_artifacts({"summary": summary})["status"] == "passed"


@pytest.mark.parametrize("mutation,key", [
    ("missing-config", "backup_config_file"), ("relative-config", "backup_config_file"),
    ("symlink-config", "backup_config_file"), ("malformed", "backup_config_file"), ("oversize", "backup_config_file"),
    ("config-list", "backup_config_file"), ("nul-path", "backup_config_file"),
    ("missing-url", "backup_url_material"), ("private-key-reference", "backup_url_material"),
    ("unknown-field", "backup_config_contract"), ("wrong-url-driver", "backup_config_contract"),
    ("malformed-url", "backup_config_contract"), ("recursive-parent", "backup_config_contract"),
    ("missing-parent", "backup_config_contract"),
    ("existing-archive", "backup_config_contract"), ("missing-source", "backup_config_contract"),
    ("overlap", "backup_config_contract"), ("bool-timeout", "backup_config_contract"),
    ("missing-module", "backup_module_path"), ("relative-module", "backup_module_path"),
    ("nul-module", "backup_module_path"), ("missing-tools", "backup_client_tools"),
    ("non-executable-tool", "backup_client_tools"), ("relative-tools", "backup_client_tools"),
    ("nul-tools", "backup_client_tools"), ("stale-authorization", "backup_restore_authorization"),
    ("wrong-head", "backup_deployment_head"), ("missing-head", "backup_deployment_head"),
    ("short-timeout", "backup_total_timeout"), ("extra-argument", "backup_invocation"),
    ("direct-script", "backup_invocation"),
])
def test_backup_setup_identifies_failures_without_echoing_values(backup_setup, mutation, key):
    config, environment, data = backup_setup
    path = Path(environment["CUSTOMER_POSTGRES_BACKUP_CONFIG"])
    if mutation == "missing-config": environment.pop("CUSTOMER_POSTGRES_BACKUP_CONFIG")
    elif mutation == "relative-config": environment["CUSTOMER_POSTGRES_BACKUP_CONFIG"] = "private-config.json"
    elif mutation == "symlink-config":
        link = path.parent / "link.json"
        link.symlink_to(path)
        environment["CUSTOMER_POSTGRES_BACKUP_CONFIG"] = str(link)
    elif mutation == "malformed": path.write_text("not-json")
    elif mutation == "oversize": path.write_bytes(b"x" * 65537)
    elif mutation == "config-list": path.write_text("[]")
    elif mutation == "nul-path": environment["CUSTOMER_POSTGRES_BACKUP_CONFIG"] = "/private-nul\x00path"
    elif mutation == "missing-url": environment.pop("RESTORE_PG_URL")
    elif mutation == "private-key-reference":
        data["source_url_env"] = "EVIDENCE_ED25519_PRIVATE_KEY"
        environment["EVIDENCE_ED25519_PRIVATE_KEY"] = "private-signing-reference"
        _save(environment, data)
    elif mutation == "unknown-field": data["private-field"] = "private-detail"; _save(environment, data)
    elif mutation == "wrong-url-driver": environment["RESTORE_PG_URL"] = "sqlite:///:memory:"
    elif mutation == "malformed-url": environment["RESTORE_PG_URL"] = "private-malformed-connection"
    elif mutation == "recursive-parent":
        loop = path.parent / "private-directory-loop"
        loop.symlink_to(loop)
        data["archive_path"] = str(loop / "archive")
        _save(environment, data)
    elif mutation == "missing-parent": data["archive_path"] = str(path.parent / "missing-parent" / "archive"); _save(environment, data)
    elif mutation == "existing-archive": Path(data["archive_path"]).mkdir()
    elif mutation == "missing-source": data["source_objects_path"] += "-missing"; _save(environment, data)
    elif mutation == "overlap": data["restore_objects_path"] = str(Path(data["source_objects_path"]) / "nested"); _save(environment, data)
    elif mutation == "bool-timeout": data["timeout_seconds"] = True; _save(environment, data)
    elif mutation == "missing-module": environment.pop("PYTHONPATH")
    elif mutation == "relative-module": environment["PYTHONPATH"] = "."
    elif mutation == "nul-module": environment["PYTHONPATH"] = "/private-nul\x00path"
    elif mutation == "missing-tools": environment.pop("CUSTOMER_POSTGRES_BIN")
    elif mutation == "non-executable-tool": (Path(environment["CUSTOMER_POSTGRES_BIN"]) / "pg_restore").chmod(0o600)
    elif mutation == "relative-tools": environment["CUSTOMER_POSTGRES_BIN"] = "tools"
    elif mutation == "nul-tools": environment["CUSTOMER_POSTGRES_BIN"] = "/private-nul\x00path"
    elif mutation == "stale-authorization": environment["CUSTOMER_BACKUP_RESTORE_AUTHORIZED"] = "private-stale-execution"
    elif mutation == "wrong-head": data["migration_head"] = "different-head"; _save(environment, data)
    elif mutation == "missing-head": config.pop("deployment_identity")
    elif mutation == "short-timeout": config["adapters"]["backup"]["timeout_seconds"] = 120
    elif mutation == "extra-argument": config["adapters"]["backup"]["argv"].append("--rehearsal")
    elif mutation == "direct-script": config["adapters"]["backup"]["argv"] = [sys.executable, str(ROOT / "scripts" / setup.SCRIPT)]
    result = runner.inspect_runner_setup(config, env=environment)
    assert result["status"] == "blocked" and key in result["failed"], result
    if mutation == "overlap":
        assert "backup_directory_overlap" in result["failed"]
    raw = json.dumps(result)
    for private in ("private-db-password", "private-signing-reference", "private-detail", "private-stale-execution", "private-nul", "private-config.json"):
        assert private not in raw


def test_offline_backup_reports_all_storage_problems_even_when_url_missing(backup_setup, monkeypatch):
    config, environment, data = backup_setup
    environment.pop("RESTORE_PG_URL")
    data["source_objects_path"] += "-missing"
    data["archive_path"] = str(Path(data["archive_path"]).parent / "private-missing-parent" / "archive")
    Path(data["restore_objects_path"]).mkdir()
    _save(environment, data)
    monkeypatch.setattr(backup, "create_engine", lambda *a, **k: pytest.fail("connected during storage preflight"))
    result = runner.inspect_runner_setup(config, env=environment)
    assert {"backup_url_material", "backup_source_objects_path", "backup_restore_objects_path",
            "backup_archive_path"} <= set(result["failed"])
    assert "private-missing-parent" not in json.dumps(result)
    assert not Path(data["archive_path"]).exists()


def test_backup_runtime_rejects_missing_output_parent_before_connecting(backup_setup, monkeypatch):
    config, environment, data = backup_setup
    data["archive_path"] = str(Path(data["archive_path"]).parent / "private-missing-parent" / "archive")
    environment.update(CUSTOMER_BACKUP_RESTORE_AUTHORIZED=config["execution_id"],
                       CUSTOMER_EXECUTION_ID=config["execution_id"], CUSTOMER_EVIDENCE_TENANT_ID=config["tenant_id"],
                       CUSTOMER_EVIDENCE_TARGET=config["target"], CUSTOMER_DEPLOYMENT_MIGRATION_HEAD=data["migration_head"])
    monkeypatch.setattr(backup, "create_engine", lambda *a, **k: pytest.fail("connected before validating storage"))
    with pytest.raises(ValueError, match="^backup_check_failed$"):
        backup.run_backup(data, environment)
    assert not Path(data["archive_path"]).exists()


def test_backup_scope_uses_runner_config_over_inherited_environment(backup_setup):
    config, environment, _ = backup_setup
    # All inherited scope variables deliberately belong to another attempt.
    environment.update(CUSTOMER_EXECUTION_ID="old-attempt", CUSTOMER_EVIDENCE_TENANT_ID="other-tenant",
                       CUSTOMER_EVIDENCE_TARGET="rehearsal", CUSTOMER_DEPLOYMENT_MIGRATION_HEAD="old-head",
                       CUSTOMER_BACKUP_RESTORE_AUTHORIZED=config["execution_id"])
    result = runner.inspect_runner_setup(config, env=environment)
    assert result["status"] == "configured", result
    assert next(item for item in result["checks"] if item["key"] == "backup_restore_authorization")["status"] == "passed"
    assert environment["CUSTOMER_EXECUTION_ID"] == "old-attempt"


def test_custom_backup_adapter_does_not_require_builtin_configuration():
    config = _config("production")
    assert not setup.is_builtin_backup(config)
    assert setup.inspect_backup_setup(config, {}, runner._setup_check) == []


def test_configured_backup_diagnostic_never_grants_runtime_permission(backup_setup):
    config, environment, data = backup_setup
    assert runner.inspect_runner_setup(config, env=environment)["status"] == "configured"
    assert "CUSTOMER_BACKUP_RESTORE_AUTHORIZED" not in environment
    environment.update(CUSTOMER_EXECUTION_ID=config["execution_id"], CUSTOMER_EVIDENCE_TENANT_ID=config["tenant_id"],
                       CUSTOMER_EVIDENCE_TARGET=config["target"], CUSTOMER_DEPLOYMENT_MIGRATION_HEAD=data["migration_head"])
    with pytest.raises(ValueError): backup.validate_config(data, environment)


@pytest.mark.parametrize("key", backup.REDIRECT_ENV)
def test_backup_setup_identifies_implicit_connection_redirects(backup_setup, key):
    config, environment, _ = backup_setup
    environment[key] = "private-routing-value"
    result = runner.inspect_runner_setup(config, env=environment)
    assert result["status"] == "blocked" and "backup_connection_environment" in result["failed"]
    assert "private-routing-value" not in json.dumps(result)


@pytest.mark.parametrize("host,cluster", [("DB.EXAMPLE", "123"), ("restore-alias.example", "000123")])
def test_setup_blocks_same_database_even_with_different_access_options(backup_setup, monkeypatch, host, cluster):
    config, environment, data = backup_setup
    environment["RESTORE_PG_URL"] = (
        f"postgresql+psycopg://restorer:private-restore-password@{host}:5432/source_db"
        "?sslmode=verify-full&connect_timeout=5"
    )
    data["restore_identity"].update(database="source_db", role="restorer", cluster_id=cluster)
    _save(environment, data)
    monkeypatch.setattr(backup, "create_engine", lambda *a, **k: pytest.fail("preflight connected to a database"))
    report = runner.inspect_runner_setup(config, env=environment)
    assert report["status"] == "blocked"
    assert "backup_restore_database_overlap" in report["failed"]
    assert not report["external_checks_performed"] and not report["adapters_executed"]
    assert "private-restore-password" not in json.dumps(report)
    assert host not in json.dumps(report)
    assert not Path(data["archive_path"]).exists()
    assert not Path(data["restore_objects_path"]).exists()


def test_builtin_backup_requires_current_authorization_before_any_adapter(backup_setup, tmp_path, monkeypatch):
    config, environment, _ = backup_setup
    monkeypatch.setattr(runner, "_run_adapter", lambda *a, **k: pytest.fail("must not start"))
    output = tmp_path / "new" / "run"
    with pytest.raises(runner.RunnerSetupBlocked) as error:
        runner.run_customer_evidence(config, output, env=environment)
    assert error.value.diagnostic["failed"] == ["backup_restore_authorization"]
    assert not output.parent.exists()


def test_builtin_backup_receives_checked_bytes_only_after_earlier_adapters(backup_setup, tmp_path, monkeypatch):
    config, environment, _ = backup_setup
    environment["CUSTOMER_BACKUP_RESTORE_AUTHORIZED"] = config["execution_id"]
    config_key = "CUSTOMER_POSTGRES_BACKUP_CONFIG"
    original = Path(environment[config_key])
    checked = original.read_bytes()
    run_adapter = runner._run_adapter
    snapshots = []

    def run(adapter, *, cwd, env):
        if cwd.name == "oidc":
            original.write_text("{}")
        if cwd.name != "backup":
            assert config_key not in env
            assert not {"SOURCE_PG_URL", "RESTORE_PG_URL", "CUSTOMER_BACKUP_RESTORE_AUTHORIZED"} & env.keys()
            return run_adapter(adapter, cwd=cwd, env=env)
        assert env["SOURCE_PG_URL"] == environment["SOURCE_PG_URL"]
        assert env["RESTORE_PG_URL"] == environment["RESTORE_PG_URL"]
        snapshot = Path(env[config_key])
        snapshots.append(snapshot)
        assert snapshot != original and snapshot.read_bytes() == checked
        assert snapshot.stat().st_mode & 0o777 == 0o600
        return {"status": "failed", "exit_code": 1, "reason_code": "adapter_nonzero_exit"}

    monkeypatch.setattr(runner, "_run_adapter", run)
    output = tmp_path / "run"
    result = runner.run_customer_evidence(config, output, env=environment)
    assert [adapter["kind"] for adapter in result["adapters"]] == ["oidc", "workspace", "backup"]
    assert result["status"] == "blocked"
    assert len(snapshots) == 1 and not snapshots[0].exists()
    assert result["adapter_config_hashes"] == {"backup": sha256(checked).hexdigest()}
    assert {item.name for item in output.iterdir()} == {"runner-summary.json"}
    assert str(original) not in json.dumps(result)
