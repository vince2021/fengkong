"""Local synthetic Git sources verify backup CI custody, never a restore."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import customer_evidence_ci as ci
from test_customer_evidence_ci import setup as ci_setup, _git_fixture, _output, _save
from test_customer_postgres_backup_setup import backup_setup, configured
from test_customer_oidc_setup import browser_setup


def _wire(ci_setup, backup_setup):
    root, config, environment = ci_setup
    backup_config, backup_environment, data = backup_setup
    config["adapters"]["backup"] = backup_config["adapters"]["backup"]
    environment.update(backup_environment, CUSTOMER_POSTGRES_BACKUP_CONFIG_PATH="backup.json")
    _git_fixture(root, "add", "--", "backup.json")
    _save(ci_setup)
    return root, config, environment, data


def test_ci_backup_check_requires_no_approval_and_performs_no_restore_or_snapshot(ci_setup, backup_setup, monkeypatch):
    root, _, environment, _ = _wire(ci_setup, backup_setup)
    environment.update(CUSTOMER_CI_MODE="check", CUSTOMER_CI_BACKUP_AUTHORIZED="false", CUSTOMER_BACKUP_RESTORE_AUTHORIZED="stale-approval")
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("check executed backup"))
    monkeypatch.setattr(ci.tempfile, "TemporaryDirectory", lambda *a, **k: pytest.fail("check wrote snapshot"))
    result = ci.run_ci(root, env=environment)
    assert result["status"] == "configured" and not result["safe_for_upload"], result
    assert not result["configuration"]["external_checks_performed"]
    approval = next(item for item in result["configuration"]["checks"] if item["key"] == "backup_restore_authorization")
    assert approval["status"] == "not_configured"
    assert not _output(root).exists()


@pytest.mark.parametrize("mutation,reason", [
    ("missing-path", "controlled_file_required"),
    ("untracked", "controlled_file_not_in_commit"),
    ("modified", "controlled_file_content_mismatch"),
    ("symlink", "controlled_file_symlink"),
    ("absolute", "controlled_file_path_invalid"),
    ("traversal", "controlled_file_path_invalid"),
])
def test_ci_backup_config_must_belong_to_selected_commit(ci_setup, backup_setup, monkeypatch, mutation, reason):
    root, _, environment, data = _wire(ci_setup, backup_setup)
    if mutation == "missing-path": environment.pop("CUSTOMER_POSTGRES_BACKUP_CONFIG_PATH")
    elif mutation == "untracked":
        (root / "untracked.json").write_text(json.dumps(data))
        environment["CUSTOMER_POSTGRES_BACKUP_CONFIG_PATH"] = "untracked.json"
    elif mutation == "modified": (root / "backup.json").write_text(json.dumps({**data, "environment": "changed"}))
    elif mutation == "symlink":
        (root / "link.json").symlink_to(root / "backup.json")
        environment["CUSTOMER_POSTGRES_BACKUP_CONFIG_PATH"] = "link.json"
    elif mutation == "absolute": environment["CUSTOMER_POSTGRES_BACKUP_CONFIG_PATH"] = str(root / "backup.json")
    elif mutation == "traversal": environment["CUSTOMER_POSTGRES_BACKUP_CONFIG_PATH"] = "../backup.json"
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("unapproved backup config executed"))
    result = ci.run_ci(root, env=environment)
    assert result["status"] == "blocked"
    assert result["adapters_executed"] is result["safe_for_upload"] is False
    source_check = next(check for check in result["configuration"]["checks"] if check["key"] == "backup_controlled_config_source")
    assert (source_check["status"], source_check["reason_code"]) == ("failed", reason)
    assert not _output(root).exists()


def test_ci_backup_missing_url_stops_before_any_execution(ci_setup, backup_setup, monkeypatch):
    root, _, environment, _ = _wire(ci_setup, backup_setup)
    environment.pop("RESTORE_PG_URL")
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("missing URL executed"))
    result = ci.run_ci(root, env=environment)
    assert result["status"] == "blocked" and "backup_url_material" in result["configuration"]["failed"]
    assert not _output(root).exists()


def test_ci_backup_execute_rejects_inherited_approval_without_explicit_switch(ci_setup, backup_setup, monkeypatch):
    root, _, environment, _ = _wire(ci_setup, backup_setup)
    environment.update(CUSTOMER_CI_BACKUP_AUTHORIZED="false", CUSTOMER_BACKUP_RESTORE_AUTHORIZED="gha-223-2")
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("unapproved restore ran"))
    result = ci.run_ci(root, env=environment)
    assert result["status"] == "blocked"
    assert result["adapters_executed"] is result["safe_for_upload"] is False
    authorization = next(check for check in result["configuration"]["checks"] if check["key"] == "workflow_backup_authorization")
    assert (authorization["status"], authorization["reason_code"]) == ("failed", "backup_execution_not_authorized")
    assert not _output(root).exists()


def test_ci_rechecks_backup_config_changed_during_preflight(ci_setup, backup_setup, monkeypatch):
    root, _, environment, data = _wire(ci_setup, backup_setup)
    original = ci.inspect_runner_setup
    def mutate(*args, **kwargs):
        result = original(*args, **kwargs)
        (root / "backup.json").write_text(json.dumps({**data, "environment": "changed"}))
        return result
    monkeypatch.setattr(ci, "inspect_runner_setup", mutate)
    monkeypatch.setattr(ci, "run_customer_evidence", lambda *a, **k: pytest.fail("changed config executed"))
    with pytest.raises(ci.CIError, match="controlled_file_content_mismatch"): ci.run_ci(root, env=environment)
    assert not _output(root).exists()


@pytest.mark.parametrize("raise_error", [False, True])
def test_ci_backup_supplies_private_committed_snapshot_and_current_authorization(ci_setup, backup_setup, monkeypatch, raise_error):
    root, _, environment, data = _wire(ci_setup, backup_setup)
    environment["CUSTOMER_CI_BACKUP_AUTHORIZED"] = "true"
    seen = []
    def inspect_snapshot(config, output, **options):
        assert options["env"]["CUSTOMER_BACKUP_RESTORE_AUTHORIZED"] == config["execution_id"] == "gha-223-2"
        snapshot = Path(options["env"]["CUSTOMER_POSTGRES_BACKUP_CONFIG"])
        assert snapshot.is_absolute() and snapshot != root / "backup.json" and snapshot.stat().st_mode & 0o777 == 0o600
        (root / "backup.json").write_text(json.dumps({**data, "environment": "later-change"}))
        assert json.loads(snapshot.read_text()) == data
        seen.append(snapshot)
        if raise_error: raise RuntimeError("synthetic runner failure")
        return {"status": "blocked", "release_authorized": False}
    monkeypatch.setattr(ci, "run_customer_evidence", inspect_snapshot)
    if raise_error:
        with pytest.raises(RuntimeError): ci.run_ci(root, env=environment)
    else:
        result = ci.run_ci(root, env=environment)
        assert result["status"] == "blocked" and not result["safe_for_upload"]
        assert str(root) not in json.dumps(result)
    assert len(seen) == 1 and not seen[0].exists()


def test_workflow_injects_backup_config_tools_and_fixed_url_secrets():
    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/customer-evidence.yml").read_text()
    for key in ("CUSTOMER_POSTGRES_BACKUP_CONFIG_PATH", "CUSTOMER_POSTGRES_BIN"):
        assert key + ": ${{ vars." + key + " }}" in workflow
    for key in ("CUSTOMER_BACKUP_SOURCE_URL", "CUSTOMER_BACKUP_RESTORE_URL"):
        assert key + ": ${{ secrets." + key + " }}" in workflow
    assert "CUSTOMER_BACKUP_RESTORE_AUTHORIZED:" not in workflow


def test_ci_freezes_both_builtin_configs_together(ci_setup, backup_setup, browser_setup, monkeypatch):
    root, config, environment, backup_data = _wire(ci_setup, backup_setup)
    browser_config, browser_environment, browser_data = browser_setup
    config["adapters"]["oidc"] = browser_config["adapters"]["oidc"]
    environment.update(browser_environment, CUSTOMER_OIDC_BROWSER_CONFIG_PATH="browser.json", CUSTOMER_CI_BACKUP_AUTHORIZED="true")
    _git_fixture(root, "add", "--", "browser.json")
    _save(ci_setup)
    snapshots = []
    def inspect_snapshots(config, output, **options):
        for key, original, data in (("CUSTOMER_POSTGRES_BACKUP_CONFIG", "backup.json", backup_data),
                                    ("CUSTOMER_OIDC_BROWSER_CONFIG", "browser.json", browser_data)):
            snapshot = Path(options["env"][key])
            assert snapshot != root / original and snapshot.stat().st_mode & 0o777 == 0o600
            (root / original).write_text("changed-after-preflight")
            assert json.loads(snapshot.read_text()) == data
            snapshots.append(snapshot)
        assert snapshots[0].parent == snapshots[1].parent
        assert snapshots[0] != snapshots[1]
        return {"status": "blocked", "release_authorized": False}
    monkeypatch.setattr(ci, "run_customer_evidence", inspect_snapshots)
    result = ci.run_ci(root, env=environment)
    assert result["status"] == "blocked" and not result["safe_for_upload"]
    assert len(snapshots) == 2 and all(not path.exists() for path in snapshots)
