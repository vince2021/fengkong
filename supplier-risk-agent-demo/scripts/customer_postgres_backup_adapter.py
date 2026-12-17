"""Explicitly authorized PostgreSQL + local attachment restore verification.

No database creation, drop, clean or schema migration. Source uses an exported
read-only snapshot; target must be a distinct, otherwise unused empty database.
Backups contain business data and remain in the operator's private directory.
"""
from __future__ import annotations

from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from backend.evidence_json import read_evidence_json

CHECKS = ("backup_created", "checksum_verified", "restore_completed", "migration_head_verified", "decision_smoke")
REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,127}")
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,62}")
URL_OPTIONS = {"host", "port", "sslmode", "sslrootcert", "sslcert", "sslkey", "connect_timeout"}
REDIRECT_ENV = ("PGSERVICE", "PGSERVICEFILE", "PGHOSTADDR", "PGOPTIONS")


def require(value):
    if not value:
        raise ValueError("backup_check_failed")


def ref(value):
    return isinstance(value, str) and REFERENCE.fullmatch(value) is not None


def connection_endpoint(url):
    # Both SQLAlchemy identity checks and libpq tools must address exactly the
    # same single endpoint, including when the URL omits host/port. Otherwise
    # SQLAlchemy's default Unix socket can differ from the tool's TCP default.
    host = url.query.get("host") or url.host or "127.0.0.1"
    port = str(url.query.get("port") or url.port or 5432)
    require(isinstance(host, str) and not any(char in host for char in (",", "\x00", "\r", "\n")))
    require(re.fullmatch(r"[0-9]{1,5}", port) and 1 <= int(port) <= 65535)
    return host, int(port)


class BackupDatabaseOverlap(ValueError):
    """The configured URLs route to the same endpoint and database."""


def configured_database_address(url):
    host, port = connection_endpoint(url)
    return (host if host.startswith("/") else host.lower(), port, url.database)


def secure_customer_transport(url):
    host, _ = connection_endpoint(url)
    return host.startswith("/") or url.query.get("sslmode") == "verify-full"


def load_config(env, rehearsal=False):
    raw = env.get("CUSTOMER_POSTGRES_BACKUP_CONFIG", "")
    path = Path(raw)
    require(raw and path.is_absolute() and path.is_file() and not path.is_symlink() and path.stat().st_size <= 65536)
    with path.open("rb") as handle:
        content = handle.read(65537)
    require(len(content) <= 65536)
    return validate_config(read_evidence_json(content), env, rehearsal)


def backup_storage_issues(config):
    """Check the same local storage layout before preflight or restore."""
    roots, issues = {}, []
    for name in ("source_objects_path", "restore_objects_path", "archive_path"):
        raw = config.get(name)
        try:
            path = Path(raw)
            require(path.is_absolute() and not path.is_symlink())
            parent = path.parent.resolve(strict=True)
            resolved = path.resolve()
            require(parent.is_dir() and resolved.parent != resolved)
            require(resolved.is_dir() if name == "source_objects_path" else not resolved.exists())
        except (OSError, ValueError, TypeError, RuntimeError):
            issues.append(name)
        else:
            roots[name] = resolved
    paths = list(roots.values())
    if any(left.is_relative_to(right) or right.is_relative_to(left)
           for i, left in enumerate(paths) for right in paths[i + 1:]):
        issues.append("directory_overlap")
    return issues


def validate_config(config, env, rehearsal=False):
    fields = {"config_version", "environment", "source_url_env", "restore_url_env", "source_identity", "restore_identity",
              "restore_target", "source_objects_path", "restore_objects_path", "archive_path", "migration_head", "decision_request_id", "timeout_seconds"}
    require(isinstance(config, dict) and set(config) == fields and config["config_version"] == "customer-postgres-backup-config-v1")
    require(all(ref(config[key]) for key in ("environment", "migration_head", "decision_request_id")))
    require(type(config["timeout_seconds"]) is int and 1 <= config["timeout_seconds"] <= 1800)
    require(ref(env.get("CUSTOMER_EXECUTION_ID")) and ref(env.get("CUSTOMER_EVIDENCE_TENANT_ID")))
    require(env.get("CUSTOMER_EVIDENCE_TARGET") == "rehearsal" if rehearsal else env.get("CUSTOMER_EVIDENCE_TARGET") in ("pilot", "production"))
    require(env.get("CUSTOMER_BACKUP_RESTORE_AUTHORIZED") == env["CUSTOMER_EXECUTION_ID"])
    require(rehearsal or env.get("CUSTOMER_DEPLOYMENT_MIGRATION_HEAD") == config["migration_head"])
    require(not any(env.get(key) for key in REDIRECT_ENV))
    urls = []
    for name in ("source_url_env", "restore_url_env"):
        require(isinstance(config[name], str) and ENV_NAME.fullmatch(config[name]) and config[name] != "EVIDENCE_ED25519_PRIVATE_KEY")
        value = env.get(config[name])
        require(isinstance(value, str) and value)
        url = make_url(value)
        require(url.drivername == "postgresql+psycopg" and url.username and IDENTIFIER.fullmatch(url.database or "") and not set(url.query) - URL_OPTIONS)
        require(all(isinstance(value, str) for value in url.query.values()))
        connection_endpoint(url)
        require(rehearsal or secure_customer_transport(url))
        urls.append(url)
    if configured_database_address(urls[0]) == configured_database_address(urls[1]):
        raise BackupDatabaseOverlap("backup_check_failed")
    for name, url in zip(("source_identity", "restore_identity"), urls):
        identity = config[name]
        require(isinstance(identity, dict) and set(identity) == {"cluster_id", "database", "role"})
        require(isinstance(identity["cluster_id"], str) and bool(re.fullmatch(r"[0-9]{1,20}", identity["cluster_id"])))
        require(identity["database"] == url.database and identity["role"] == url.username)
    # Two hostnames, ports or proxies can reach the same PostgreSQL database.
    # The approved cluster identity is a second, independent offline check.
    source, restore = config["source_identity"], config["restore_identity"]
    if (int(source["cluster_id"]), source["database"]) == (int(restore["cluster_id"]), restore["database"]):
        raise BackupDatabaseOverlap("backup_check_failed")
    target = config["restore_target"]
    require(isinstance(target, dict) and set(target) == {"host", "database", "schema"} and all(ref(value) for value in target.values()) and target["schema"] == "public")
    require(not backup_storage_issues(config))
    # Canonical copy; no later caller mutation can alter this attempt.
    return json.loads(json.dumps(config))


def client_environment(url, env, *, enforce_tls=False):
    host, port = connection_endpoint(url)
    result = {key: env[key] for key in ("PATH", "HOME", "SYSTEMROOT", "WINDIR", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL") if key in env}
    result.update(PGHOST=host, PGPORT=str(port),
                  PGUSER=url.username, PGPASSWORD=url.password or "", PGDATABASE=url.database, PGCONNECT_TIMEOUT="10")
    for key in URL_OPTIONS - {"host", "port"}:
        if key in url.query:
            result["PGCONNECT_TIMEOUT" if key == "connect_timeout" else "PG" + key.upper()] = url.query[key]
    if enforce_tls:
        result["PGGSSENCMODE"] = "disable"
    return result


def identity(connection):
    row = connection.execute(text("SELECT (SELECT system_identifier::text FROM pg_control_system()), current_database(), current_user, (SELECT oid::text FROM pg_database WHERE datname=current_database())")).one()
    return {"cluster_id": row[0], "database": row[1], "role": row[2]}, (row[0], row[3])


def require_empty_target(connection):
    require(connection.scalar(text("SELECT pg_try_advisory_lock(794103712)")))
    # This target is intentionally offline: a monitoring/app session can race
    # pg_restore too. The lock coordinates other instances of this adapter.
    require(connection.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datid=(SELECT oid FROM pg_database WHERE datname=current_database()) AND pid<>pg_backend_pid()")) == 0)
    require(not connection.scalar(text("SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname NOT IN ('public','information_schema','pg_catalog') AND nspname NOT LIKE 'pg_%')")))
    for catalog, namespace in (("pg_class", "relnamespace"), ("pg_proc", "pronamespace"), ("pg_type", "typnamespace")):
        require(not connection.scalar(text(f"SELECT EXISTS (SELECT 1 FROM {catalog} c JOIN pg_namespace n ON n.oid=c.{namespace} WHERE n.nspname='public')")))
    require(connection.scalar(text("SELECT count(*) FROM pg_extension WHERE extname<>'plpgsql'")) == 0)


def digest_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while block := source.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def object_path(root, key):
    require(isinstance(key, str) and key and not Path(key).is_absolute() and ".." not in Path(key).parts)
    path = root
    for part in Path(key).parts:
        path = path / part
        require(not path.is_symlink())
    require(path.resolve().is_relative_to(root) and path != root)
    return path


def copy_objects(entries, source, target):
    for key, expected_hash, size in entries:
        require(isinstance(expected_hash, str) and re.fullmatch(r"[a-f0-9]{64}", expected_hash) and type(size) is int and size >= 0)
        original, destination = object_path(source, key), object_path(target, key)
        require(original.is_file() and original.stat().st_size == size and digest_file(original) == expected_hash)
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with original.open("rb") as content, destination.open("xb") as output:
            os.chmod(destination, 0o600)
            while block := content.read(1024 * 1024):
                output.write(block)
        require(destination.stat().st_size == size and digest_file(destination) == expected_hash)


def local_object_entries(connection):
    """Include all application object types; never downgrade S3 bindings."""
    entries = {}
    for table, key_column, digest_column in (
        ("documents", "object_key", "sha256"),
        ("credit_reports", "object_key", "pdf_sha256"),
        ("supervised_validation_attachments", "storage_key", "sha256"),
    ):
        require(connection.scalar(text(f"SELECT count(*) FROM {table} WHERE object_version_id IS NOT NULL")) == 0)
        for key, digest, size in connection.execute(text(f"SELECT {key_column},{digest_column},size_bytes FROM {table}")):
            item = (key, digest, size)
            require(key not in entries or entries[key] == item)
            entries[key] = item
    return [entries[key] for key in sorted(entries)]


def fingerprint(connection):
    result = {}
    quote = connection.dialect.identifier_preparer.quote
    for name in sorted(inspect(connection).get_table_names(schema="public")):
        digest, count = hashlib.sha256(), 0
        with connection.execution_options(stream_results=True).execute(text(f'SELECT row_to_json(t)::text FROM public.{quote(name)} t ORDER BY row_to_json(t)::text COLLATE "C"')) as rows:
            for row in rows:
                value = row[0].encode()
                digest.update(str(len(value)).encode() + b":" + value)
                count += 1
        connection.execution_options(stream_results=False)
        result[name] = (count, digest.hexdigest())
    return result


def replay_decision(connection, tenant_id, request_id):
    # Frozen inputs/versions only: no runtime asset fallback, API writes or new
    # credit transactions. Full customer API acceptance is a separate check.
    from backend.repository import content_hash
    from backend.tenant_runtime_assets import TenantRuntimeAssetResolver as Resolver
    from rating.decision_pipeline import run_decision_pipeline_sandbox
    row = connection.execute(text("SELECT normalized_input_json,asset_snapshot_json,result_json,input_hash,assets_hash,result_hash FROM decision_executions WHERE tenant_id=:tenant AND request_id=:request"), {"tenant": tenant_id, "request": request_id}).one()
    profile, assets, expected, input_hash, assets_hash, result_hash = row
    require(content_hash(profile) == input_hash and content_hash(assets) == assets_hash and content_hash(expected) == result_hash)
    runtime = Resolver.pipeline_context(profile, assets)
    result = run_decision_pipeline_sandbox(Resolver.execution_definition(assets["pipeline"]),
        {item["code"]: Resolver.execution_definition(item) for item in assets["rule_sets"]},
        {item["code"]: Resolver.execution_definition(item) for item in assets["rules"]}, runtime)
    require(result and result.get("ok") is True and content_hash(result) == result_hash)


def run_backup(config, env, rehearsal=False):
    config = validate_config(config, env, rehearsal)
    # SQLAlchemy/psycopg also consult the actual process environment, whereas
    # pg_dump/restore receive only the explicit child environment below.
    require(not any(os.environ.get(key) for key in REDIRECT_ENV))
    from scripts.check_schema import inspect_schema
    checks = dict.fromkeys(CHECKS, "not_run")
    attempt = hashlib.sha256(env["CUSTOMER_EXECUTION_ID"].encode()).hexdigest()[:24]
    payload = {"schema_version": "postgres-backup-rehearsal-v1" if rehearsal else "backup-restore-evidence-v1", "passed": False,
        "environment": config["environment"], "tenant_id": env["CUSTOMER_EVIDENCE_TENANT_ID"],
        "execution_id": env["CUSTOMER_EXECUTION_ID"], "backup_reference": "backup-" + attempt, "restore_reference": "restore-" + attempt,
        "restore_target": config["restore_target"], "restore_observation": {"migration_head": None, "decision_smoke_reference": "replay-" + attempt}, "checks": checks}
    if rehearsal:
        payload["evidence_scope"] = "local-synthetic-rehearsal"
    active = "backup_created"
    try:
        urls = [make_url(env[config[name]]) for name in ("source_url_env", "restore_url_env")]
        tools = {}
        for name in ("pg_dump", "pg_restore"):
            path = Path(env.get("CUSTOMER_POSTGRES_BIN", "")) / name
            require(path.is_absolute() and path.is_file() and os.access(path, os.X_OK))
            tools[name] = str(path)
        archive, restored = Path(config["archive_path"]).resolve(), Path(config["restore_objects_path"]).resolve()
        with ExitStack() as stack:
            engines = [create_engine(url, poolclass=NullPool, connect_args={"connect_timeout": 10,
                "host": connection_endpoint(url)[0], "port": connection_endpoint(url)[1],
                **({"gssencmode": "disable"} if not rehearsal and not connection_endpoint(url)[0].startswith("/") else {})}) for url in urls]
            for engine in engines:
                stack.callback(engine.dispose)
            source = stack.enter_context(engines[0].connect().execution_options(isolation_level="REPEATABLE READ"))
            target = stack.enter_context(engines[1].connect())
            source.execute(text("SET TRANSACTION READ ONLY"))
            target.execute(text("SET TRANSACTION READ ONLY"))
            for connection in (source, target):
                connection.execute(text("SET LOCAL TIME ZONE 'UTC'"))
                connection.execute(text("SET LOCAL statement_timeout='60000'"))
            source_identity, source_key = identity(source)
            target_identity, target_key = identity(target)
            require(source_identity == config["source_identity"] and target_identity == config["restore_identity"] and source_key != target_key)
            require_empty_target(target)
            source_schema = inspect_schema(source)
            require(source_schema["passed"] and source_schema["current_heads"] == [config["migration_head"]])
            replay_decision(source, env["CUSTOMER_EVIDENCE_TENANT_ID"], config["decision_request_id"])
            # This adapter restores local attachment files. It cannot preserve
            # an S3 VersionId or silently turn a pinned object into a local file.
            entries = local_object_entries(source)
            snapshot = source.scalar(text("SELECT pg_export_snapshot()"))
            before = fingerprint(source)
            archive.mkdir(mode=0o700)
            restored.mkdir(mode=0o700)
            backup_objects = archive / "objects"
            backup_objects.mkdir(mode=0o700)
            copy_objects(entries, Path(config["source_objects_path"]).resolve(), backup_objects)
            dump = archive / "database.dump"
            with dump.open("xb") as output:
                os.chmod(dump, 0o600)
                result = subprocess.run([tools["pg_dump"], "--format=custom", "--snapshot", snapshot], env=client_environment(urls[0], env, enforce_tls=not rehearsal and not connection_endpoint(urls[0])[0].startswith("/")),
                    stdout=output, stderr=subprocess.DEVNULL, timeout=config["timeout_seconds"], check=False)
            require(result.returncode == 0 and dump.stat().st_size > 0)
            checksum = digest_file(dump)
            checks[active] = "passed"
            active = "checksum_verified"
            with (archive / "checksums.json").open("x") as output:
                os.chmod(archive / "checksums.json", 0o600)
                json.dump({"database_sha256": checksum, "objects": [list(row) for row in entries]}, output)
            require(digest_file(dump) == checksum)
            for key, digest, size in entries:
                item = object_path(backup_objects, key)
                require(item.stat().st_size == size and digest_file(item) == digest)
            checks[active] = "passed"
            active = "restore_completed"
            restore_started_ns = time.monotonic_ns()
            # A second guard immediately before pg_restore; never --clean or
            # --create. The advisory lock lives until this connection closes.
            require_empty_target(target)
            require(digest_file(dump) == checksum)
            with dump.open("rb") as content:
                result = subprocess.run([tools["pg_restore"], "--exit-on-error", "--single-transaction", "--no-owner", "--no-privileges", "--dbname", urls[1].database],
                    env=client_environment(urls[1], env, enforce_tls=not rehearsal and not connection_endpoint(urls[1])[0].startswith("/")), stdin=content, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=config["timeout_seconds"], check=False)
            require(result.returncode == 0 and digest_file(dump) == checksum)
            copy_objects(entries, backup_objects, restored)
            require(fingerprint(target) == before)
            checks[active] = "passed"
            active = "migration_head_verified"
            schema = inspect_schema(target)
            require(schema["passed"] and schema["current_heads"] == [config["migration_head"]])
            payload["restore_observation"]["migration_head"] = schema["current_heads"][0]
            checks[active] = "passed"
            active = "decision_smoke"
            replay_decision(target, env["CUSTOMER_EVIDENCE_TENANT_ID"], config["decision_request_id"])
            elapsed_ns = time.monotonic_ns() - restore_started_ns
            payload["restore_observation"]["restore_verification_elapsed_ms"] = (elapsed_ns + 999_999) // 1_000_000
            checks[active] = "passed"
        payload["passed"] = True
    except Exception:
        payload["passed"] = False
        checks[active] = "failed"
        payload["reason_code"] = "postgres_backup_" + active + "_failed"
    return payload


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    rehearsal = argv == ["--rehearsal"]
    try:
        require(not argv or rehearsal)
        env = dict(os.environ)
        config = load_config(env, rehearsal)
        output = Path(env.get("CUSTOMER_EVIDENCE_OUTPUT", ""))
        require(output.is_absolute() and not output.exists() and not output.is_symlink())
        result = run_backup(config, env, rehearsal)
        with output.open("x") as handle:
            os.chmod(output, 0o600)
            json.dump(result, handle, indent=2)
            handle.write("\n")
        return 0 if result["passed"] else 1
    except Exception:
        print(json.dumps({"adapter": "blocked", "reason_code": "postgres_backup_configuration_or_output_invalid"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
