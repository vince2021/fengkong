from scripts.local_postgres_preflight import finalize_local_report, local_environment
from scripts.evidence_envelope import canonical_json
import hashlib
import json
import os
import sys
import pytest
from scripts import local_postgres_preflight as cli


def test_local_environment_anchors_socket_database_and_disables_schema_creation():
    env = local_environment(socket_dir="/private/tmp/fengkong-pg", port=55432, database="platform_local", role="ocean", migration_head="20261027_0125")
    assert env["AUTO_CREATE_SCHEMA"] == "false"
    assert env["DATABASE_EXPECTED_HOST"] == "/private/tmp/fengkong-pg"
    assert env["DATABASE_EXPECTED_NAME"] == "platform_local"
    assert env["DATABASE_EXPECTED_MIGRATION_HEAD"] == "20261027_0125"
    assert "secret" not in env["DATABASE_URL"]
    assert "host=%2Fprivate%2Ftmp%2Ffengkong-pg" in env["DATABASE_URL"]


def test_local_environment_rejects_non_absolute_socket_and_invalid_database():
    import pytest

    with pytest.raises(ValueError, match="绝对路径"):
        local_environment(socket_dir="relative", port=55432, database="platform_local", role="ocean", migration_head=None)
    with pytest.raises(ValueError, match="database"):
        local_environment(socket_dir="/tmp/pg", port=55432, database="platform/local", role="ocean", migration_head=None)


def test_wrapper_owned_fields_are_hash_bound():
    report = finalize_local_report({"status": "incomplete", "report_hash": "stale"})
    assert report["report_hash"] == hashlib.sha256(canonical_json({k: v for k, v in report.items() if k != "report_hash"}).encode("utf-8")).hexdigest()
    report["customer_evidence"] = True
    assert report["report_hash"] != hashlib.sha256(canonical_json({k: v for k, v in report.items() if k != "report_hash"}).encode("utf-8")).hexdigest()


@pytest.mark.parametrize("symlink", [False, True])
def test_existing_report_is_preserved_without_probing(tmp_path, monkeypatch, capsys, symlink):
    target = tmp_path / "previous.json"
    target.write_text("prior-attempt")
    output = tmp_path / "report.json"
    if symlink:
        output.symlink_to(target)
    else:
        output.write_text("prior-attempt")
    monkeypatch.setattr(sys, "argv", ["local-preflight", "--socket-dir", "/tmp/pg", "--output", str(output)])
    monkeypatch.setattr(cli, "build_local_preflight_report", lambda **kw: pytest.fail("existing attempt must block before probe"))
    assert cli.main() == 2
    assert json.loads(capsys.readouterr().out)["status"] == "invalid"
    assert output.read_text() == target.read_text() == "prior-attempt"


def test_output_appearing_during_probe_is_not_overwritten(tmp_path, monkeypatch, capsys):
    output = tmp_path / "report.json"
    def probe(**kwargs):
        output.write_text("competing-attempt")
        return {"status": "incomplete"}
    monkeypatch.setattr(cli, "build_local_preflight_report", probe)
    monkeypatch.setattr(sys, "argv", ["local-preflight", "--socket-dir", "/tmp/pg", "--output", str(output)])
    assert cli.main() == 2
    assert json.loads(capsys.readouterr().out)["status"] == "invalid"
    assert output.read_text() == "competing-attempt"


def test_fresh_strict_report_is_private_and_retains_incomplete_result(tmp_path, monkeypatch):
    output = tmp_path / "report.json"
    monkeypatch.setattr(cli, "build_local_preflight_report", lambda **kwargs: finalize_local_report({"status": "incomplete"}))
    monkeypatch.setattr(sys, "argv", ["local-preflight", "--socket-dir", "/tmp/pg", "--strict", "--output", str(output)])
    assert cli.main() == 1
    report = json.loads(output.read_text())
    assert report["status"] == "incomplete" and report["customer_evidence"] is False
    if os.name == "posix":
        assert output.stat().st_mode & 0o777 == 0o600


def test_invalid_environment_port_is_an_argument_error(monkeypatch, capsys):
    monkeypatch.setenv("LOCAL_PG_PORT", "invalid")
    monkeypatch.setattr(sys, "argv", ["local-preflight"])
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2
    assert "Traceback" not in capsys.readouterr().err


def test_local_probe_runs_with_customer_material_still_missing(tmp_path, monkeypatch):
    import socket
    from scripts.customer_pilot_preflight import non_customer_evidence_reason, verify_preflight_report

    tmp_path.chmod(0o700)
    env = local_environment(socket_dir=str(tmp_path), port=55432, database="platform_local",
                            role="runner", migration_head="20261110_0127")
    calls = []
    def probe(environment, *, enabled):
        calls.append((environment, enabled))
        return cli._check("database_probe", required=True, status="passed", reason="local test")

    monkeypatch.setattr(cli, "_database_probe", probe)
    monkeypatch.delenv("PGHOSTADDR", raising=False)
    monkeypatch.delenv("PGSERVICE", raising=False)
    monkeypatch.delenv("PGSERVICEFILE", raising=False)
    monkeypatch.delenv("PGOPTIONS", raising=False)
    with socket.socket(socket.AF_UNIX) as socket_file:
        # Bind via relative path to fit the sockaddr length limit on macOS.
        monkeypatch.chdir(tmp_path)
        socket_file.bind(".s.PGSQL.55432")
        report = cli.build_local_preflight_report(env=env, socket_dir=tmp_path, port=55432)
        assert calls == [(env, True)]
        assert report["status"] == "incomplete" and report["failed"] == []
        assert report["not_run"] == ["oidc_metadata_probe", "evidence_intake", "release_readiness"]
        assert report["release_authorized"] is False
        assert non_customer_evidence_reason(report)
        assert verify_preflight_report(report, target="pilot")[0]
        calls.clear()
        monkeypatch.setenv("PGHOSTADDR", "inherited-target")
        blocked = cli.build_local_preflight_report(env=env, socket_dir=tmp_path, port=55432)
        assert blocked["status"] == "blocked" and "database_config" in blocked["failed"]
        assert "database_probe" in blocked["not_run"]
        assert not calls


def test_writable_public_socket_directory_is_refused_before_probing(tmp_path, monkeypatch):
    import socket

    tmp_path.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "_database_probe", lambda *args, **kwargs: pytest.fail("must stay on private socket"))
    env = local_environment(socket_dir=str(tmp_path), port=55432, database="platform_local",
                            role="runner", migration_head=None)
    with socket.socket(socket.AF_UNIX) as socket_file:
        socket_file.bind(".s.PGSQL.55432")
        report = cli.build_local_preflight_report(env=env, socket_dir=tmp_path, port=55432)
    assert report["status"] == "blocked" and report["failed"] == ["database_probe"]
