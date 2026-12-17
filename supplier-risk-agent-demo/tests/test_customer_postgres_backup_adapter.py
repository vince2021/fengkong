"""Configuration, output protection and filesystem failure boundaries."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts import customer_postgres_backup_adapter as backup
from scripts.validate_customer_evidence import validate_customer_payload
from sqlalchemy import create_engine, text


@pytest.fixture
def object_catalog():
    engine = create_engine("sqlite:///:memory:")
    try:
        with engine.begin() as connection:
            for table, key, digest in (("documents", "object_key", "sha256"), ("credit_reports", "object_key", "pdf_sha256"),
                                       ("supervised_validation_attachments", "storage_key", "sha256")):
                connection.execute(text(f"CREATE TABLE {table} ({key} TEXT,{digest} TEXT,size_bytes INTEGER,object_version_id TEXT)"))
                connection.execute(text(f"INSERT INTO {table} ({key},{digest},size_bytes) VALUES (:key,:hash,:size)"),
                    {"key": table + "/file.pdf", "hash": hashlib.sha256(table.encode()).hexdigest(), "size": len(table)})
            yield connection
    finally:
        engine.dispose()


def test_backup_includes_reports_and_all_validation_attachments_alongside_documents(object_catalog, tmp_path):
    entries = backup.local_object_entries(object_catalog)
    assert len(entries) == 3
    source, target = tmp_path / "original", tmp_path / "restored"
    source.mkdir()
    target.mkdir()
    for key, _, _ in entries:
        item = source / key
        item.parent.mkdir()
        item.write_bytes(key.split("/")[0].encode())
    backup.copy_objects(entries, source, target)
    assert sorted(str(path.relative_to(target)) for path in target.rglob("*.pdf")) == [item[0] for item in entries]


@pytest.mark.parametrize("table", ["documents", "credit_reports", "supervised_validation_attachments"])
def test_every_object_type_refuses_s3_binding_before_local_backup(object_catalog, table):
    object_catalog.execute(text(f"UPDATE {table} SET object_version_id='synthetic-s3-version'"))
    with pytest.raises(ValueError):
        backup.local_object_entries(object_catalog)


def test_conflicting_shared_key_never_silently_drops_an_object(object_catalog):
    object_catalog.execute(text("UPDATE credit_reports SET object_key='documents/file.pdf'"))
    with pytest.raises(ValueError):
        backup.local_object_entries(object_catalog)


@pytest.fixture
def configured(tmp_path):
    original = tmp_path / "source-objects"
    original.mkdir()
    config = {"config_version": "customer-postgres-backup-config-v1", "environment": "local-qa",
        "source_url_env": "SOURCE_PG_URL", "restore_url_env": "RESTORE_PG_URL",
        "source_identity": {"cluster_id": "123", "database": "source_db", "role": "operator"},
        "restore_identity": {"cluster_id": "123", "database": "restore_db", "role": "operator"},
        "restore_target": {"host": "isolated-cluster", "database": "restore-target", "schema": "public"},
        "source_objects_path": str(original), "restore_objects_path": str(tmp_path / "restored-objects"),
        "archive_path": str(tmp_path / "archive"), "migration_head": "20261011_0123",
        "decision_request_id": "approved-smoke-decision", "timeout_seconds": 120}
    env = {"CUSTOMER_EVIDENCE_TARGET": "rehearsal", "CUSTOMER_EVIDENCE_TENANT_ID": "tenant-qa",
           "CUSTOMER_EXECUTION_ID": "qa-249", "CUSTOMER_BACKUP_RESTORE_AUTHORIZED": "qa-249",
           "SOURCE_PG_URL": "postgresql+psycopg://operator:private-db-password@db.example/source_db",
           "RESTORE_PG_URL": "postgresql+psycopg://operator:private-db-password@db.example/restore_db"}
    return config, env


def test_valid_config_and_private_client_env_do_not_put_credentials_in_argv(configured):
    config, env = configured
    assert backup.validate_config(config, env, True) == config
    client = backup.client_environment(backup.make_url(env[config["source_url_env"]]), {**env, "PGSERVICE": "unexpected", "PGOPTIONS": "unsafe", "EVIDENCE_ED25519_PRIVATE_KEY": "never-child"})
    assert client["PGPASSWORD"] == "private-db-password"
    assert "PGSERVICE" not in client and "PGOPTIONS" not in client and "EVIDENCE_ED25519_PRIVATE_KEY" not in client


@pytest.mark.parametrize("mutation", ["no-authorization", "wrong-attempt", "wrong-target", "wrong-version", "identity", "unknown", "bool-timeout", "sqlite", "connection-options", "unsafe-dbname", "same-url", "same-db-different-role", "same-db-query-endpoint", "inline-key", "overlap", "existing-archive", "existing-objects"])
def test_config_refuses_unsafe_targets_before_any_connection(configured, monkeypatch, mutation):
    config, env = configured
    if mutation == "no-authorization": env.pop("CUSTOMER_BACKUP_RESTORE_AUTHORIZED")
    elif mutation == "wrong-attempt": env["CUSTOMER_BACKUP_RESTORE_AUTHORIZED"] = "another-attempt"
    elif mutation == "wrong-target": env["CUSTOMER_EVIDENCE_TARGET"] = "production"
    elif mutation == "wrong-version": config["config_version"] = "old-version"
    elif mutation == "identity": config["restore_identity"]["database"] = "different"
    elif mutation == "unknown": config["private_unknown_field"] = "private-value"
    elif mutation == "bool-timeout": config["timeout_seconds"] = True
    elif mutation == "sqlite": env["RESTORE_PG_URL"] = "sqlite:///:memory:"
    elif mutation == "connection-options": env["RESTORE_PG_URL"] += "?options=unsafe"
    elif mutation == "unsafe-dbname": env["RESTORE_PG_URL"] = "postgresql+psycopg://operator@db.example/host=other"
    elif mutation == "same-url": env["RESTORE_PG_URL"] = env["SOURCE_PG_URL"]
    elif mutation in ("same-db-different-role", "same-db-query-endpoint"):
        suffix = "@DB.EXAMPLE:5432/source_db?connect_timeout=5" if mutation == "same-db-different-role" else "@other.example/source_db?host=db.example&port=5432"
        env["RESTORE_PG_URL"] = "postgresql+psycopg://restorer" + suffix
        config["restore_identity"].update(database="source_db", role="restorer")
    elif mutation == "inline-key": config["source_url_env"] = "EVIDENCE_ED25519_PRIVATE_KEY"
    elif mutation == "overlap": config["restore_objects_path"] = str(Path(config["source_objects_path"]) / "nested")
    elif mutation == "existing-archive": Path(config["archive_path"]).mkdir()
    elif mutation == "existing-objects": Path(config["restore_objects_path"]).mkdir()
    monkeypatch.setattr(backup, "create_engine", lambda *a, **k: pytest.fail("unsafe config connected"))
    with pytest.raises(ValueError):
        backup.run_backup(config, env, True)


def test_customer_requires_bound_deployment_head_and_separate_rehearsal_schema(configured):
    config, env = configured
    env["CUSTOMER_EVIDENCE_TARGET"] = "pilot"
    with pytest.raises(ValueError): backup.validate_config(config, env)
    env["CUSTOMER_DEPLOYMENT_MIGRATION_HEAD"] = config["migration_head"]
    env["SOURCE_PG_URL"] += "?sslmode=verify-full"
    env["RESTORE_PG_URL"] += "?sslmode=verify-full"
    assert backup.validate_config(config, env) == config
    client = backup.client_environment(backup.make_url(env["SOURCE_PG_URL"]), {**env, "PGGSSENCMODE": "require"}, enforce_tls=True)
    assert client["PGSSLMODE"] == "verify-full" and client["PGGSSENCMODE"] == "disable"
    payload = {"schema_version": "postgres-backup-rehearsal-v1", "passed": True, "environment": "local-qa", "tenant_id": "tenant-qa",
               "backup_reference": "backup-qa", "restore_reference": "restore-qa", "restore_target": config["restore_target"],
               "restore_observation": {"migration_head": config["migration_head"], "decision_smoke_reference": "replay-qa"},
               "checks": dict.fromkeys(backup.CHECKS, "passed")}
    assert validate_customer_payload("backup", payload, expected_tenant_id="tenant-qa")


@pytest.mark.parametrize("mode", [None, "disable", "allow", "prefer", "require", "verify-ca"])
@pytest.mark.parametrize("name", ["SOURCE_PG_URL", "RESTORE_PG_URL"])
def test_customer_tcp_rejects_unverified_transport_before_connecting(configured, monkeypatch, name, mode):
    config, env = configured
    env.update(CUSTOMER_EVIDENCE_TARGET="pilot", CUSTOMER_DEPLOYMENT_MIGRATION_HEAD=config["migration_head"])
    env["SOURCE_PG_URL"] += "?sslmode=verify-full"
    env["RESTORE_PG_URL"] += "?sslmode=verify-full"
    env[name] = env[name].split("?")[0] + (f"?sslmode={mode}" if mode else "")
    monkeypatch.setattr(backup, "create_engine", lambda *a, **k: pytest.fail("unverified connection attempted"))
    with pytest.raises(ValueError):
        backup.run_backup(config, env)


def test_customer_unix_socket_uses_host_access_controls(configured):
    config, env = configured
    env.update(CUSTOMER_EVIDENCE_TARGET="production", CUSTOMER_DEPLOYMENT_MIGRATION_HEAD=config["migration_head"])
    env["SOURCE_PG_URL"] += "?host=%2Fprivate%2Fpostgres"
    env["RESTORE_PG_URL"] += "?host=%2Fprivate%2Fpostgres"
    assert backup.validate_config(config, env) == config


def test_customer_tcp_database_engines_force_tls_over_gss(configured, tmp_path, monkeypatch):
    config, env = configured
    env.update(CUSTOMER_EVIDENCE_TARGET="pilot", CUSTOMER_DEPLOYMENT_MIGRATION_HEAD=config["migration_head"])
    env["SOURCE_PG_URL"] += "?sslmode=verify-full"
    env["RESTORE_PG_URL"] += "?sslmode=verify-full"
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("pg_dump", "pg_restore"):
        tool = tools / name
        tool.write_text("synthetic")
        tool.chmod(0o700)
    env["CUSTOMER_POSTGRES_BIN"] = str(tools)
    observed = []
    class FakeEngine:
        def connect(self):
            raise RuntimeError("no connection in unit test")
        def dispose(self):
            pass
    def fake_engine(url, **kwargs):
        observed.append((url.query.get("sslmode"), kwargs["connect_args"]["gssencmode"]))
        return FakeEngine()
    monkeypatch.setattr(backup, "create_engine", fake_engine)
    for key in backup.REDIRECT_ENV:
        monkeypatch.delenv(key, raising=False)
    result = backup.run_backup(config, env)
    assert result["passed"] is False
    assert result["execution_id"] == env["CUSTOMER_EXECUTION_ID"]
    assert observed == [("verify-full", "disable"), ("verify-full", "disable")]


@pytest.mark.parametrize("failure", ["missing", "corrupt", "size", "symlink", "traversal", "absolute"])
def test_attachments_are_verified_and_never_overwrite_originals(configured, tmp_path, failure):
    config, _ = configured
    source, target = Path(config["source_objects_path"]), tmp_path / "copied"
    target.mkdir()
    content = b"local-synthetic-attachment"
    key = "tenant/file.pdf"
    path = source / key
    path.parent.mkdir()
    path.write_bytes(content)
    digest, size = hashlib.sha256(content).hexdigest(), len(content)
    if failure == "missing": key = "missing.pdf"
    elif failure == "corrupt": digest = "0" * 64
    elif failure == "size": size += 1
    elif failure == "symlink":
        (source / "link.pdf").symlink_to(path)
        key = "link.pdf"
    elif failure == "traversal": key = "../outside.pdf"
    elif failure == "absolute": key = str(path)
    with pytest.raises((ValueError, FileNotFoundError)):
        backup.copy_objects([(key, digest, size)], source, target)
    assert path.read_bytes() == content
    assert list(target.iterdir()) == []


def test_cli_refuses_old_output_before_any_database_or_tool(configured, tmp_path, monkeypatch, capsys):
    config, env = configured
    path, output = tmp_path / "config.json", tmp_path / "output.json"
    path.write_text(json.dumps(config))
    output.write_text("original-evidence")
    env.update(CUSTOMER_POSTGRES_BACKUP_CONFIG=str(path), CUSTOMER_EVIDENCE_OUTPUT=str(output))
    monkeypatch.setattr(backup.os, "environ", env)
    monkeypatch.setattr(backup, "run_backup", lambda *a, **k: pytest.fail("old output ran backup"))
    assert backup.main(["--rehearsal"]) == 2
    assert output.read_text() == "original-evidence"
    rendered = capsys.readouterr().out
    assert "private-db-password" not in rendered and str(tmp_path) not in rendered


@pytest.mark.parametrize("value,endpoint", [
    ("postgresql+psycopg://operator@/source_db", ("127.0.0.1", 5432)),
    ("postgresql+psycopg://operator@db.example:5433/source_db", ("db.example", 5433)),
    ("postgresql+psycopg://operator@db.example/source_db?host=/private/socket&port=56439", ("/private/socket", 56439)),
])
def test_database_checks_and_tools_share_one_canonical_endpoint(value, endpoint):
    url = backup.make_url(value)
    assert backup.connection_endpoint(url) == endpoint
    environment = backup.client_environment(url, {})
    assert (environment["PGHOST"], int(environment["PGPORT"])) == endpoint


@pytest.mark.parametrize("query", ["host=first,second", "port=5432,5433", "port=invalid", "port=0", "port=65536", "host=first%0asecond"])
def test_multiple_or_invalid_endpoints_never_connect(configured, monkeypatch, query):
    config, environment = configured
    environment["RESTORE_PG_URL"] += "?" + query
    monkeypatch.setattr(backup, "create_engine", lambda *a, **k: pytest.fail("unsafe endpoint connected"))
    with pytest.raises(ValueError): backup.run_backup(config, environment, True)


@pytest.mark.parametrize("key", backup.REDIRECT_ENV)
def test_ambient_libpq_routing_is_rejected_before_any_connection(configured, monkeypatch, key):
    config, environment = configured
    monkeypatch.setattr(backup, "create_engine", lambda *a, **k: pytest.fail("ambient routing connected"))
    environment[key] = "unexpected-routing-value"
    with pytest.raises(ValueError): backup.validate_config(config, environment, True)
    environment.pop(key)
    monkeypatch.setenv(key, "unexpected-routing-value")
    with pytest.raises(ValueError): backup.run_backup(config, environment, True)
