from __future__ import annotations

from datetime import datetime, timezone
import base64
import copy
import http.client
import io
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend.evidence_signing_trust import TRUST_DIRECTORY_SCHEMA_VERSION, directory_hash
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM, public_key_fingerprint

from scripts.customer_pilot_preflight import (
    _database_config,
    _database_probe,
    _deployment_identity_check,
    _intake_check,
    _oidc_probe,
    _readiness_check,
    _review_check,
    _runtime_config,
    _runtime_identity_probe,
    build_preflight_report,
    verify_preflight_report,
)
from scripts.intake_customer_evidence import intake_customer_evidence


NOW = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)
BASE_ENV = {
    "APP_ENV": "staging",
    "AUTH_MODE": "oidc",
    "VITE_AUTH_MODE": "oidc",
    "AUTO_CREATE_SCHEMA": "false",
    "OIDC_ISSUER": "https://identity.customer.example/realms/risk",
    "OIDC_AUDIENCE": "risk-platform-api",
    "OIDC_JWKS_URL": "https://identity.customer.example/realms/risk/protocol/openid-connect/certs",
    "DATABASE_URL": "postgresql+psycopg://platform:secret@db.internal:5432/risk",
}


def test_missing_external_inputs_are_incomplete_not_falsely_ready():
    report = build_preflight_report(target="pilot", env=BASE_ENV, now=NOW)
    assert report["status"] == "incomplete"
    assert "database_probe" in report["not_run"]
    assert "oidc_metadata_probe" in report["not_run"]
    assert "evidence_intake" in report["not_run"]
    assert len(report["report_hash"]) == 64
    assert "secret" not in json.dumps(report, ensure_ascii=False)


def test_preflight_can_bind_a_release_batch_id():
    report = build_preflight_report(target="pilot", env=BASE_ENV, release_batch_id="run-123", now=NOW)
    assert report["release_batch_id"] == "run-123"


def test_preflight_can_bind_customer_execution_id():
    report = build_preflight_report(
        target="pilot", env=BASE_ENV, release_batch_id="run-123", execution_id="execution-123", now=NOW,
    )
    assert report["execution_id"] == "execution-123"
    valid, failures = verify_preflight_report(
        report, target="pilot", expected_release_batch_id="run-123", expected_execution_id="execution-123", now=NOW,
    )
    assert valid, failures
    valid, failures = verify_preflight_report(report, expected_execution_id="execution-other", now=NOW)
    assert not valid
    assert "execution_id" in "；".join(failures)


def test_preflight_can_be_signed_and_verified_against_trusted_directory():
    private = Ed25519PrivateKey.generate()
    private_b64 = base64.b64encode(private.private_bytes_raw()).decode("ascii")
    public_key = base64.b64encode(private.public_key().public_bytes_raw()).decode("ascii")
    directory = {
        "schema_version": TRUST_DIRECTORY_SCHEMA_VERSION,
        "directory_id": "customer-preflight-keys-2026q4",
        "issuer": "customer-kms",
        "published_at": "2026-10-01T00:00:00Z",
        "keys": [{
            "key_id": "preflight-key-v1",
            "algorithm": ED25519_SIGNATURE_ALGORITHM,
            "public_key": public_key,
            "public_key_fingerprint": public_key_fingerprint(public_key),
            "status": "active",
            "not_before": "2026-01-01T00:00:00Z",
            "not_after": "2026-12-31T00:00:00Z",
        }],
    }
    directory["directory_hash"] = directory_hash(directory)
    report = build_preflight_report(
        target="pilot",
        env=BASE_ENV,
        release_batch_id="run-123",
        signing_private_key=private_b64,
        signing_key_id="preflight-key-v1",
        now=NOW,
    )
    valid, failures = verify_preflight_report(
        report,
        target="pilot",
        expected_release_batch_id="run-123",
        trusted_directory=directory,
        require_trusted_signature=True,
        now=NOW,
    )
    assert valid, failures
    assert "private" not in json.dumps(report).lower()

    valid, failures = verify_preflight_report(report, require_trusted_signature=True, now=NOW)
    assert not valid
    assert any("缺少受信目录" in failure for failure in failures)
    valid, failures = verify_preflight_report(report, require_trusted_signature=False, now=NOW)
    assert valid, failures

    tampered = copy.deepcopy(report)
    tampered["status"] = "ready"
    valid, failures = verify_preflight_report(tampered, trusted_directory=directory, require_trusted_signature=True, now=NOW)
    assert not valid
    assert any("hash" in failure or "签名" in failure for failure in failures)

    unsigned = copy.deepcopy(report)
    unsigned.pop("signature")
    valid, failures = verify_preflight_report(unsigned, trusted_directory=directory, require_trusted_signature=True, now=NOW)
    assert not valid
    assert any("缺少" in failure for failure in failures)


def test_runtime_config_rejects_development_auth_and_schema_creation():
    env = dict(BASE_ENV, APP_ENV="development", AUTH_MODE="dev", VITE_AUTH_MODE="dev", AUTO_CREATE_SCHEMA="true", DATABASE_URL="sqlite:///demo.db")
    check = _runtime_config(env, "production")
    assert check["status"] == "failed"
    assert "AUTH_MODE" in check["reason"]
    assert "AUTO_CREATE_SCHEMA" in check["reason"]
    report = build_preflight_report(target="production", env=env, now=NOW)
    assert report["status"] == "blocked"
    assert "database_config" in report["failed"]


def test_production_preflight_blocks_without_intake_trust_report_and_review():
    report = build_preflight_report(target="production", env=BASE_ENV, now=NOW)
    assert report["status"] == "blocked"
    missing_external = set(report["failed"]) | set(report["not_run"])
    assert {"evidence_intake", "trust_directory", "release_readiness", "independent_review"}.issubset(missing_external)


def test_production_database_config_requires_identity_anchor():
    check = _database_config(BASE_ENV, "production")
    assert check["status"] == "failed"
    assert "DATABASE_EXPECTED_HOST" in check["reason"]
    assert "DATABASE_EXPECTED_NAME" in check["reason"]


def test_production_database_config_requires_migration_head_anchor():
    env = dict(BASE_ENV, DATABASE_EXPECTED_HOST="db.internal", DATABASE_EXPECTED_NAME="risk", DATABASE_EXPECTED_SCHEMA="public")
    check = _database_config(env, "production")
    assert check["status"] == "failed"
    assert "DATABASE_EXPECTED_MIGRATION_HEAD" in check["reason"]


@pytest.mark.parametrize("url", [
    "postgresql+psycopg://platform:secret@db.internal/risk?host=other.internal",
    "postgresql+psycopg://platform:secret@db.internal/risk?hostaddr=192.0.2.1",
    "postgresql+psycopg://platform:secret@db.internal/risk?service=other",
    "postgresql+psycopg://platform:secret@db.internal/risk?host=db.internal,other.internal",
    "postgresql+psycopg://platform:secret@db.internal/risk?host=db.internal&host=other.internal",
])
def test_database_probe_rejects_redirect_before_connect(url, monkeypatch):
    monkeypatch.setattr("sqlalchemy.create_engine", lambda *args, **kwargs: pytest.fail("unexpected connection"))
    env = dict(BASE_ENV, DATABASE_URL=url, DATABASE_EXPECTED_HOST="db.internal")
    assert _database_config(env, "pilot")["status"] == "failed"
    assert _database_probe(env, enabled=True)["status"] == "failed"


@pytest.mark.parametrize("key", ["PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE"])
def test_database_probe_rejects_ambient_libpq_routing_before_connect(key, monkeypatch):
    monkeypatch.setenv(key, "private-override")
    monkeypatch.setattr("sqlalchemy.create_engine", lambda *args, **kwargs: pytest.fail("unexpected connection"))
    env = dict(BASE_ENV, DATABASE_EXPECTED_HOST="db.internal")
    assert _database_config(env, "pilot")["status"] == "failed"
    result = _database_probe(env, enabled=True)
    assert result["status"] == "failed"
    assert "private-override" not in json.dumps(result)


def test_database_host_query_is_checked_as_effective_host():
    env = dict(BASE_ENV, DATABASE_URL="postgresql+psycopg://platform:secret@different/risk?host=db.internal", DATABASE_EXPECTED_HOST="db.internal")
    assert _database_config(env, "pilot")["status"] == "passed"


@pytest.mark.parametrize("suffix", ["/other-db", "/risk?dbname=other-db", "/risk?database=other-db", ""])
def test_preflight_rejects_nonmatching_or_implicit_database_before_connect(suffix, monkeypatch):
    monkeypatch.setenv("PGDATABASE", "risk")
    monkeypatch.setattr("sqlalchemy.create_engine", lambda *args, **kwargs: pytest.fail("unexpected connection"))
    env = dict(BASE_ENV, DATABASE_URL=f"postgresql+psycopg://platform:secret@db.internal{suffix}",
               DATABASE_EXPECTED_NAME="risk")
    assert _database_config(env, "pilot")["status"] == "failed"
    result = _database_probe(env, enabled=True)
    assert result["status"] == "failed"
    assert "other-db" not in json.dumps(result)


def test_preflight_never_connects_or_creates_non_postgres_database(tmp_path, monkeypatch):
    database = tmp_path / "must-not-be-created.sqlite"
    env = dict(BASE_ENV, DATABASE_URL=f"sqlite:///{database}")
    monkeypatch.setattr("sqlalchemy.create_engine", lambda *args, **kwargs: pytest.fail("unexpected connection"))
    assert _database_config(env, "pilot")["status"] == "failed"
    assert _database_probe(env, enabled=True)["status"] == "failed"
    report = build_preflight_report(target="pilot", env=env, probe_database=True, now=NOW)
    assert report["status"] == "blocked"
    assert "database_config" in report["failed"]
    assert "database_probe" in report["not_run"]
    assert not database.exists()


def test_database_probe_binds_read_only_identity(monkeypatch):
    class Result:
        def __init__(self, row=None):
            self.row = row

        def one(self):
            return self.row

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def execute(self, statement):
            return Result(("risk", "public")) if "current_database" in statement else Result()

    class Engine:
        def connect(self):
            return Connection()

        def dispose(self):
            return None

    monkeypatch.setattr("sqlalchemy.create_engine", lambda *args, **kwargs: Engine())
    monkeypatch.setattr("sqlalchemy.text", lambda statement: statement)
    env = dict(BASE_ENV, DATABASE_EXPECTED_HOST="db.internal", DATABASE_EXPECTED_NAME="risk", DATABASE_EXPECTED_SCHEMA="public")
    check = _database_probe(env, enabled=True)
    assert check["status"] == "passed"
    assert check["observed"]["identity_pinned"] is True


def test_database_probe_binds_optional_role_and_tenant_session_setting(monkeypatch):
    class Result:
        def one(self):
            return ("risk", "public", "platform_runtime", "tenant-a")

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def execute(self, statement):
            return Result()

    class Engine:
        def connect(self):
            return Connection()

        def dispose(self):
            return None

    monkeypatch.setattr("sqlalchemy.create_engine", lambda *args, **kwargs: Engine())
    monkeypatch.setattr("sqlalchemy.text", lambda statement: statement)
    env = dict(
        BASE_ENV,
        DATABASE_EXPECTED_HOST="db.internal",
        DATABASE_EXPECTED_NAME="risk",
        DATABASE_EXPECTED_SCHEMA="public",
        DATABASE_EXPECTED_ROLE="platform_runtime",
        DATABASE_EXPECTED_TENANT_SETTING="tenant-a",
    )
    check = _database_probe(env, enabled=True)
    assert check["status"] == "passed"
    assert check["observed"]["role_pinned"] is True
    assert check["observed"]["tenant_setting_pinned"] is True


def test_database_probe_blocks_wrong_tenant_session_setting(monkeypatch):
    class Result:
        def one(self):
            return ("risk", "public", "platform_runtime", "tenant-b")

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def execute(self, statement):
            return Result()

    class Engine:
        def connect(self):
            return Connection()

        def dispose(self):
            return None

    monkeypatch.setattr("sqlalchemy.create_engine", lambda *args, **kwargs: Engine())
    monkeypatch.setattr("sqlalchemy.text", lambda statement: statement)
    env = dict(BASE_ENV, DATABASE_EXPECTED_TENANT_SETTING="tenant-a")
    check = _database_probe(env, enabled=True)
    assert check["status"] == "failed"
    assert "tenant session setting" in check["reason"]


def test_database_probe_rejects_wrong_database_identity(monkeypatch):
    class Result:
        def one(self):
            return ("wrong-db", "public")

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def execute(self, statement):
            return Result()

    class Engine:
        def connect(self):
            return Connection()

        def dispose(self):
            return None

    monkeypatch.setattr("sqlalchemy.create_engine", lambda *args, **kwargs: Engine())
    monkeypatch.setattr("sqlalchemy.text", lambda statement: statement)
    env = dict(BASE_ENV, DATABASE_EXPECTED_HOST="db.internal", DATABASE_EXPECTED_NAME="risk")
    check = _database_probe(env, enabled=True)
    assert check["status"] == "failed"
    assert "数据库名称" in check["reason"]


def test_database_probe_binds_migration_head(monkeypatch):
    class ScalarResult:
        def all(self):
            return ["20261001_0118"]

    class Result:
        def __init__(self, row=None):
            self.row = row

        def one(self):
            return self.row

        def scalars(self):
            return ScalarResult()

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def execute(self, statement):
            if "current_database" in statement:
                return Result(("risk", "public"))
            return Result()

    class Engine:
        def connect(self):
            return Connection()

        def dispose(self):
            return None

    monkeypatch.setattr("sqlalchemy.create_engine", lambda *args, **kwargs: Engine())
    monkeypatch.setattr("sqlalchemy.text", lambda statement: statement)
    env = dict(
        BASE_ENV,
        DATABASE_EXPECTED_HOST="db.internal",
        DATABASE_EXPECTED_NAME="risk",
        DATABASE_EXPECTED_SCHEMA="public",
        DATABASE_EXPECTED_MIGRATION_HEAD="20261001_0118",
    )
    check = _database_probe(env, enabled=True)
    assert check["status"] == "passed"
    assert check["observed"]["migration_head_pinned"] is True


def test_database_probe_rejects_wrong_migration_head(monkeypatch):
    class ScalarResult:
        def all(self):
            return ["20260928_0117"]

    class Result:
        def one(self):
            return ("risk", "public")

        def scalars(self):
            return ScalarResult()

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def execute(self, statement):
            return Result()

    class Engine:
        def connect(self):
            return Connection()

        def dispose(self):
            return None

    monkeypatch.setattr("sqlalchemy.create_engine", lambda *args, **kwargs: Engine())
    monkeypatch.setattr("sqlalchemy.text", lambda statement: statement)
    env = dict(BASE_ENV, DATABASE_EXPECTED_MIGRATION_HEAD="20261001_0118")
    check = _database_probe(env, enabled=True)
    assert check["status"] == "failed"
    assert "migration head" in check["reason"]


def test_deployment_identity_matches_customer_expected_values():
    report = {
        "checks": [
            {
                "key": "deployment_identity",
                "status": "passed",
                "observed": {
                    "image_digest": "sha256:" + "a" * 64,
                    "commit_sha": "test-commit",
                    "migration_head": "20261001_0118",
                },
            }
        ]
    }
    env = {
        "DEPLOYMENT_EXPECTED_IMAGE_DIGEST": "sha256:" + "a" * 64,
        "DEPLOYMENT_EXPECTED_COMMIT_SHA": "test-commit",
        "DEPLOYMENT_EXPECTED_MIGRATION_HEAD": "20261001_0118",
    }
    check = _deployment_identity_check(report, "production", env)
    assert check["status"] == "passed"
    assert check["observed"]["image_digest_pinned"] is True


def test_deployment_identity_rejects_drift_and_missing_production_expectations():
    report = {
        "checks": [
            {
                "key": "deployment_identity",
                "status": "passed",
                "observed": {
                    "image_digest": "sha256:" + "a" * 64,
                    "commit_sha": "test-commit",
                    "migration_head": "20261001_0118",
                },
            }
        ]
    }
    drifted = {
        "DEPLOYMENT_EXPECTED_IMAGE_DIGEST": "sha256:" + "b" * 64,
        "DEPLOYMENT_EXPECTED_COMMIT_SHA": "test-commit",
        "DEPLOYMENT_EXPECTED_MIGRATION_HEAD": "20261001_0118",
    }
    check = _deployment_identity_check(report, "production", drifted)
    assert check["status"] == "failed"
    assert "image_digest" in check["reason"]
    missing = _deployment_identity_check(report, "production", {})
    assert missing["status"] == "failed"


def test_production_intake_requires_matching_backup_target_identity(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    source.mkdir()
    source.joinpath("oidc-e2e.payload.json").write_text(
        json.dumps(
            {
                "schema_version": "oidc-e2e-evidence-v1",
                "passed": True,
                "environment": "sandbox",
                "test_run_id": "oidc-001",
                "checks": {key: "passed" for key in ("login", "pkce_callback", "token_refresh", "logout", "role_matrix", "tenant_isolation")},
            }
        ),
        encoding="utf-8",
    )
    source.joinpath("backup-restore.payload.json").write_text(
        json.dumps(
            {
                "schema_version": "backup-restore-evidence-v1",
                "passed": True,
                "environment": "sandbox",
                "execution_id": "oidc-001",
                "backup_reference": "backup-001",
                "restore_reference": "restore-001",
                "restore_target": {"host": "restore.internal", "database": "risk_restore", "schema": "public"},
                "restore_observation": {"migration_head": "20261001_0118", "decision_smoke_reference": "smoke-001"},
                "checks": {key: "passed" for key in ("backup_created", "checksum_verified", "restore_completed", "migration_head_verified", "decision_smoke")},
            }
        ),
        encoding="utf-8",
    )
    source.joinpath("workspace-smoke.payload.json").write_text(
        json.dumps(
            {
                "schema_version": "running-workspace-smoke-v1",
                "target": "production",
                "observed_at": "2026-10-05T11:55:00Z",
                "status": "passed",
                "passed": True,
                "endpoint_host": "risk.customer.example",
                "transport": "https",
                "read_only": True,
                "tenant_id": "tenant-a",
                "client_id": "platform-console",
                "runtime": {
                    "environment": "production",
                    "auth_mode": "oidc",
                    "database_dialect": "postgresql",
                    "migration_at_head": True,
                },
                "checks": {key: "passed" for key in ("transport", "health", "auth", "runtime", "counterparties", "decision_contract")},
            }
        ),
        encoding="utf-8",
    )
    intake_customer_evidence(source, output, target="production", source="pytest", commit_sha="test", execution_id="oidc-001", strict=True, generated_at="2026-10-05T12:00:00Z")
    manifest_path = output / "intake-manifest.json"
    matching_env = dict(BASE_ENV, BACKUP_EXPECTED_TARGET_HOST="restore.internal", BACKUP_EXPECTED_TARGET_NAME="risk_restore", BACKUP_EXPECTED_TARGET_SCHEMA="public", BACKUP_EXPECTED_MIGRATION_HEAD="20261001_0118")
    check = _intake_check(manifest_path, output, "production", NOW, matching_env, expected_execution_id="oidc-001")
    assert check["status"] == "passed"
    check = _intake_check(manifest_path, output, "production", NOW, matching_env, expected_execution_id="other-execution")
    assert check["status"] == "failed"
    assert "execution_id" in check["reason"]
    mismatching_env = dict(matching_env, BACKUP_EXPECTED_TARGET_NAME="wrong")
    check = _intake_check(manifest_path, output, "production", NOW, mismatching_env)
    assert check["status"] == "failed"
    assert "期望环境" in check["reason"]


def test_intake_check_uses_configured_trust_directory_for_customer_envelopes(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "evidence"
    source.mkdir()
    # Pilot only needs OIDC and workspace smoke; both payloads are deliberately
    # unsigned so the configured trust directory must make the check fail.
    source.joinpath("oidc-e2e.payload.json").write_text(json.dumps({
        "schema_version": "oidc-e2e-evidence-v1",
        "passed": True,
        "environment": "sandbox",
        "test_run_id": "oidc-001",
        "checks": {key: "passed" for key in ("login", "pkce_callback", "token_refresh", "logout", "role_matrix", "tenant_isolation")},
    }), encoding="utf-8")
    source.joinpath("workspace-smoke.payload.json").write_text(json.dumps({
        "schema_version": "running-workspace-smoke-v1",
        "target": "pilot",
        "observed_at": "2026-10-05T11:55:00Z",
        "status": "passed",
        "passed": True,
        "endpoint_host": "risk.customer.example",
        "transport": "https",
        "read_only": True,
        "tenant_id": "tenant-a",
        "client_id": "platform-console",
        "runtime": {"environment": "staging", "auth_mode": "oidc", "database_dialect": "postgresql", "migration_at_head": True},
        "checks": {key: "passed" for key in ("transport", "health", "auth", "runtime", "counterparties", "decision_contract")},
    }), encoding="utf-8")
    intake_customer_evidence(source, output, target="pilot", source="pytest", commit_sha="test", strict=False, generated_at="2026-10-05T12:00:00Z")
    private = Ed25519PrivateKey.generate()
    public_key = base64.b64encode(private.public_key().public_bytes_raw()).decode("ascii")
    directory = {
        "schema_version": TRUST_DIRECTORY_SCHEMA_VERSION,
        "directory_id": "preflight-test-directory",
        "issuer": "pytest",
        "published_at": "2026-10-01T00:00:00Z",
        "keys": [{
            "key_id": "preflight-test-key",
            "algorithm": ED25519_SIGNATURE_ALGORITHM,
            "public_key": public_key,
            "public_key_fingerprint": public_key_fingerprint(public_key),
            "status": "active",
            "not_before": "2026-01-01T00:00:00Z",
            "not_after": "2026-12-31T00:00:00Z",
        }],
    }
    directory["directory_hash"] = directory_hash(directory)
    check = _intake_check(output / "intake-manifest.json", output, "pilot", NOW, BASE_ENV, trusted_directory=directory)
    assert check["status"] == "failed"
    assert "数字签名" in check["reason"] or "受信" in check["reason"]


@pytest.mark.parametrize("suffix", ["", "/"])
def test_oidc_probe_validates_metadata_without_returning_body(monkeypatch, suffix):
    env = dict(BASE_ENV, OIDC_ISSUER=BASE_ENV["OIDC_ISSUER"] + suffix)

    class Response:
        status = 200

        def read(self, _limit):
            return json.dumps({"issuer": env["OIDC_ISSUER"], "jwks_uri": env["OIDC_JWKS_URL"]}).encode("utf-8")

        def getresponse(self):
            return self

    class Connection:
        def __init__(self, *args, **kwargs):
            self.requested = None

        def request(self, method, path, headers):
            assert path == "/realms/risk/.well-known/openid-configuration"

        def getresponse(self):
            return Response()

        def close(self):
            return None

    monkeypatch.setattr("http.client.HTTPSConnection", Connection)
    check = _oidc_probe(env, enabled=True)
    assert check["status"] == "passed"
    assert check["observed"]["host"] == "identity.customer.example"
    assert BASE_ENV["OIDC_JWKS_URL"] not in json.dumps(check, ensure_ascii=False)


def test_oidc_probe_is_not_run_by_default():
    check = _oidc_probe(BASE_ENV, enabled=False)
    assert check["status"] == "not_run"


@pytest.mark.parametrize(("key", "endpoint"), [
    ("OIDC_ISSUER", "https://operator:private@identity.example/realm"),
    ("OIDC_ISSUER", "https://identity.example/realm?"),
    ("OIDC_JWKS_URL", "https://identity.example:invalid/keys"),
    ("OIDC_JWKS_URL", "https://identity.example/keys#"),
])
def test_invalid_oidc_configuration_is_rejected_before_https(monkeypatch, key, endpoint):
    monkeypatch.setattr("http.client.HTTPSConnection", lambda *args, **kwargs: pytest.fail("unexpected HTTPS connection"))
    env = dict(BASE_ENV, **{key: endpoint})
    assert _runtime_config(env, "pilot")["status"] == "failed"
    result = _oidc_probe(env, enabled=True)
    assert result["status"] == "failed"
    assert endpoint not in json.dumps(result)


@pytest.mark.parametrize("probe", ["oidc", "runtime"])
@pytest.mark.parametrize("response_type", ["complete", "truncated", "over_limit"])
def test_preflight_http_probes_require_complete_bounded_response(monkeypatch, probe, response_type):
    env = dict(BASE_ENV, RUNTIME_IDENTITY_URL="https://risk.example.com/identity",
               DEPLOYMENT_EXPECTED_IMAGE_DIGEST="sha256:" + "a" * 64,
               DEPLOYMENT_EXPECTED_COMMIT_SHA="test-commit", DEPLOYMENT_EXPECTED_MIGRATION_HEAD="20261001_0118")
    payload = ({"issuer": env["OIDC_ISSUER"], "jwks_uri": env["OIDC_JWKS_URL"]} if probe == "oidc" else {
        "schema_version": "deployment-runtime-identity-v1", "status": "ready",
        "image_digest": env["DEPLOYMENT_EXPECTED_IMAGE_DIGEST"], "commit_sha": env["DEPLOYMENT_EXPECTED_COMMIT_SHA"],
        "migration_head": env["DEPLOYMENT_EXPECTED_MIGRATION_HEAD"],
        "checks": {key: {"status": "ready"} for key in ("image_digest", "commit_sha", "migration_head")}})
    body = json.dumps(payload).encode()
    if response_type == "over_limit":
        body += b" " * (65537 - len(body))
    declared = len(body) + (12 if response_type == "truncated" else 0)
    wire = f"HTTP/1.1 200 OK\r\nContent-Length: {declared}\r\n\r\n".encode() + body
    class FakeSocket:
        def makefile(self, mode): return io.BytesIO(wire)
    class Connection:
        def __init__(self, *args, **kwargs): pass
        def request(self, *args, **kwargs): pass
        def getresponse(self):
            response = http.client.HTTPResponse(FakeSocket())
            response.begin()
            return response
        def close(self): pass
    monkeypatch.setattr("http.client.HTTPSConnection", Connection)
    check = _oidc_probe(env, enabled=True) if probe == "oidc" else _runtime_identity_probe(env, enabled=True)
    assert check["status"] == ("passed" if response_type == "complete" else "failed")
    assert "test-commit" not in json.dumps(check)


@pytest.mark.parametrize("authority,expected_host", [
    ("identity.example:8443", "identity.example:8443"),
    ("[2001:db8::12]:8443", "[2001:db8::12]:8443"),
    ("[2001:db8::12]", "[2001:db8::12]"),
])
@pytest.mark.parametrize("probe", ["oidc", "runtime"])
@pytest.mark.parametrize("conflict", [False, True])
def test_preflight_http_probes_serialize_correct_host_header(monkeypatch, authority, expected_host, probe, conflict):
    issuer = f"https://{authority}/realm"
    env = dict(BASE_ENV, OIDC_ISSUER=issuer, OIDC_JWKS_URL=issuer + "/keys",
               RUNTIME_IDENTITY_URL=f"https://{authority}/identity",
               DEPLOYMENT_EXPECTED_IMAGE_DIGEST="sha256:" + "a" * 64,
               DEPLOYMENT_EXPECTED_COMMIT_SHA="test-commit", DEPLOYMENT_EXPECTED_MIGRATION_HEAD="20261001_0118")
    payload = ({"issuer": issuer, "jwks_uri": issuer + "/keys"} if probe == "oidc" else {
        "schema_version": "deployment-runtime-identity-v1", "status": "ready",
        "image_digest": env["DEPLOYMENT_EXPECTED_IMAGE_DIGEST"], "commit_sha": env["DEPLOYMENT_EXPECTED_COMMIT_SHA"],
        "migration_head": env["DEPLOYMENT_EXPECTED_MIGRATION_HEAD"],
        "checks": {key: {"status": "ready"} for key in ("image_digest", "commit_sha", "migration_head")}})
    sent = []
    class Socket:
        def sendall(self, data): sent.append(data)
        def close(self): pass
    class Response:
        status = 200
        def read(self, limit):
            body = json.dumps(payload)
            if conflict:
                field = '"issuer":' if probe == "oidc" else '"status":'
                body = body.replace(field, field + ' "private-conflict", ' + field, 1)
            return body.encode()
    base_connection = http.client.HTTPConnection
    class Connection(base_connection):
        default_port = 443
        def __init__(self, host, port, *, timeout, context):
            super().__init__(host, port, timeout=timeout)
            self.sock = Socket()
        def getresponse(self): return Response()
    monkeypatch.setattr("http.client.HTTPSConnection", Connection)
    check = _oidc_probe(env, enabled=True) if probe == "oidc" else _runtime_identity_probe(env, enabled=True)
    assert check["status"] == ("failed" if conflict else "passed")
    assert "private-conflict" not in json.dumps(check)
    headers = b"".join(sent).decode("ascii").split("\r\n")
    assert [line for line in headers if line.lower().startswith("host:")] == [f"Host: {expected_host}"]


@pytest.mark.parametrize("issuer", ["https://other.example/realm", BASE_ENV["OIDC_ISSUER"] + "/"])
def test_oidc_probe_rejects_metadata_for_different_issuer(monkeypatch, issuer):
    class Response:
        status = 200

        def read(self, _limit):
            return json.dumps({"issuer": issuer, "jwks_uri": BASE_ENV["OIDC_JWKS_URL"]}).encode("utf-8")

    class Connection:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, method, path, headers):
            pass

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr("http.client.HTTPSConnection", Connection)
    check = _oidc_probe(BASE_ENV, enabled=True)
    assert check["status"] == "failed"


@pytest.mark.parametrize("jwks_url", ["https://identity.customer.example/other-certs", BASE_ENV["OIDC_JWKS_URL"] + "/"])
def test_oidc_probe_rejects_metadata_jwks_that_differs_from_configured_endpoint(monkeypatch, jwks_url):
    class Response:
        status = 200

        def read(self, _limit):
            return json.dumps(
                {
                    "issuer": BASE_ENV["OIDC_ISSUER"],
                    "jwks_uri": jwks_url,
                }
            ).encode("utf-8")

    class Connection:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, method, path, headers):
            pass

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr("http.client.HTTPSConnection", Connection)
    check = _oidc_probe(BASE_ENV, enabled=True)
    assert check["status"] == "failed"


def test_conflicting_preflight_files_are_rejected_before_projection(tmp_path):
    path = tmp_path / "input.json"
    path.write_text('{"checks":[{"status":"private-conflict","status":"passed"}]}')
    intake = _intake_check(path, tmp_path, "production", NOW, BASE_ENV)
    readiness, report = _readiness_check(path, "production", NOW, None)
    review = _review_check(path, {}, "production", NOW)
    assert report is None
    for check in (intake, readiness, review):
        assert check["status"] == "failed"
        assert "无法读取" in check["reason"]
        assert not check["observed"]
        assert "private-conflict" not in json.dumps(check)


def test_runtime_identity_probe_matches_expected_values_without_echoing_body(monkeypatch):
    env = dict(
        BASE_ENV,
        RUNTIME_IDENTITY_URL="https://risk.example.com/api/v1/health/deployment-identity",
        DEPLOYMENT_EXPECTED_IMAGE_DIGEST="sha256:" + "a" * 64,
        DEPLOYMENT_EXPECTED_COMMIT_SHA="test-commit",
        DEPLOYMENT_EXPECTED_MIGRATION_HEAD="20261001_0118",
    )

    class Response:
        status = 200

        def read(self, _limit):
            return json.dumps(
                {
                    "schema_version": "deployment-runtime-identity-v1",
                    "status": "ready",
                    "image_digest": env["DEPLOYMENT_EXPECTED_IMAGE_DIGEST"],
                    "commit_sha": env["DEPLOYMENT_EXPECTED_COMMIT_SHA"],
                    "migration_head": env["DEPLOYMENT_EXPECTED_MIGRATION_HEAD"],
                    "checks": {
                        "image_digest": {"status": "ready"},
                        "commit_sha": {"status": "ready"},
                        "migration_head": {"status": "ready"},
                    },
                }
            ).encode("utf-8")

    class Connection:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, method, path, headers):
            assert method == "GET"
            assert path == "/api/v1/health/deployment-identity"

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr("http.client.HTTPSConnection", Connection)
    check = _runtime_identity_probe(env, enabled=True)
    assert check["status"] == "passed"
    assert check["observed"]["host"] == "risk.example.com"
    assert env["RUNTIME_IDENTITY_URL"] not in json.dumps(check, ensure_ascii=False)
    assert "deployment-runtime-identity-v1" not in json.dumps(check, ensure_ascii=False)


def test_runtime_identity_probe_rejects_http_and_drift(monkeypatch):
    env = dict(
        BASE_ENV,
        RUNTIME_IDENTITY_URL="http://risk.example.com/api/v1/health/deployment-identity",
        DEPLOYMENT_EXPECTED_IMAGE_DIGEST="sha256:" + "a" * 64,
        DEPLOYMENT_EXPECTED_COMMIT_SHA="test-commit",
        DEPLOYMENT_EXPECTED_MIGRATION_HEAD="20261001_0118",
    )
    check = _runtime_identity_probe(env, enabled=True)
    assert check["status"] == "failed"
    assert "HTTPS" in check["reason"]


def test_runtime_identity_probe_rejects_malformed_url():
    env = dict(
        BASE_ENV,
        RUNTIME_IDENTITY_URL="https://[invalid",
        DEPLOYMENT_EXPECTED_IMAGE_DIGEST="sha256:" + "a" * 64,
        DEPLOYMENT_EXPECTED_COMMIT_SHA="test-commit",
        DEPLOYMENT_EXPECTED_MIGRATION_HEAD="20261001_0118",
    )
    check = _runtime_identity_probe(env, enabled=True)
    assert check["status"] == "failed"


def test_runtime_identity_probe_is_opt_in():
    check = _runtime_identity_probe(BASE_ENV, enabled=False)
    assert check["status"] == "not_run"
    assert check["required"] is False


@pytest.mark.parametrize("static_report", [False, True])
def test_preflight_explains_rejected_intake_only_in_matching_scope(tmp_path, monkeypatch, static_report):
    from scripts import customer_pilot_preflight
    from test_intake_customer_evidence import write_payloads

    source, evidence = tmp_path / "source", tmp_path / "evidence"
    write_payloads(source, target="pilot")
    name = "runner-static-check.json" if static_report else "private-browser-artifact.json"
    (source / name).write_text("local-only", encoding="utf-8")
    manifest = intake_customer_evidence(
        source, evidence, target="pilot", source="synthetic-test", commit_sha="test", tenant_id="tenant-a",
        release_batch_id="batch-a", generated_at=NOW.isoformat(),
    )
    assert manifest["status"] == "invalid"
    assert not (evidence / "oidc-e2e.json").exists()
    manifest_path = evidence / "intake-manifest.json"
    monkeypatch.setattr(customer_pilot_preflight, "_oidc_probe", lambda *_a, **_kw: pytest.fail("network probe attempted"))
    for batch, tenant, expected_notice in (
        ("batch-a", "tenant-a", True),
        ("batch-b", "tenant-a", False),
        ("batch-a", "tenant-b", False),
        (None, "tenant-a", False),
    ):
        report = build_preflight_report(
            target="pilot", evidence_dir=evidence, intake_manifest=manifest_path, env=BASE_ENV,
            expected_tenant_id=tenant, release_batch_id=batch, now=NOW,
            probe_oidc=True, prepare_review=True,
        )
        rows = {row["key"]: row for row in report["checks"]}
        assert report["status"] == "blocked"
        assert report["release_authorized"] is False
        assert rows["oidc_metadata_probe"]["status"] == "not_run"
        check = rows["evidence_intake"]
        assert check["status"] == "failed"
        code = "intake_static_check_input" if static_report else "intake_unrecognized_input"
        action = "静态预检报告只用于实施简报" if static_report else "只用约定证据文件重新摄取"
        assert (check["observed"].get("reason_code") == code) is expected_notice
        assert (action in check["reason"]) is expected_notice
        assert name not in json.dumps(report)

    manifest["status"] = {"private-status": "local-only"}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    result = _intake_check(manifest_path, evidence, "pilot", NOW, BASE_ENV, "tenant-a", "batch-a")
    assert result["status"] == "failed"
    assert result["observed"] == {}


def test_evidence_window_blocks_preflight_before_configured_live_probes(tmp_path, monkeypatch):
    from datetime import timedelta

    from scripts import customer_pilot_preflight as preflight
    from scripts.release_review_receipt import build_receipt
    from test_verify_release_bundle import _bundle_inputs

    evidence, _, readiness, _, manifest = _bundle_inputs(tmp_path)
    receipt = tmp_path / "receipt.json"
    receipt.write_text(json.dumps(build_receipt(
        json.loads(readiness.read_text()), target="pilot", reviewer_id="synthetic-reviewer",
        reviewer_role="auditor", decision="approved", independent=True,
        rationale="Synthetic acceptance for offline testing only.", reviewed_at=NOW.isoformat(),
    )))
    calls = []
    for name, key in (("_database_probe", "database_probe"), ("_oidc_probe", "oidc_metadata_probe"),
                      ("_runtime_identity_probe", "runtime_identity_probe")):
        def probe(env, *, enabled, probe_key=key):
            calls.append(probe_key)
            return preflight._check(probe_key, required=True, status="passed", reason="synthetic")
        monkeypatch.setattr(preflight, name, probe)
    options = dict(target="pilot", env=BASE_ENV, readiness_report=readiness, evidence_dir=evidence,
                   intake_manifest=manifest, review_receipt=receipt, now=NOW + timedelta(hours=1, seconds=1),
                   probe_database=True, probe_oidc=True, probe_runtime_identity=True)
    blocked = preflight.build_preflight_report(**options, max_age_hours=1)
    assert not calls
    assert blocked["evidence_max_age_hours"] == 1 and blocked["status"] == "blocked"
    checks = {item["key"]: item for item in blocked["checks"]}
    assert all(checks[key]["status"] == "failed" for key in ("release_readiness", "evidence_intake", "independent_review"))
    assert {"database_probe", "oidc_metadata_probe", "runtime_identity_probe"} <= set(blocked["not_run"])
    allowed = preflight.build_preflight_report(**options, max_age_hours=2)
    assert calls == ["database_probe", "oidc_metadata_probe", "runtime_identity_probe"]
    assert allowed["evidence_max_age_hours"] == 2 and allowed["status"] == "ready"


def test_preflight_cli_rejects_invalid_window_without_echoing_the_value(monkeypatch, capsys):
    import sys
    from scripts import customer_pilot_preflight as preflight

    def unexpected(**kwargs):
        pytest.fail("invalid configuration must not start preflight")

    monkeypatch.setattr(preflight, "build_preflight_report", unexpected)
    monkeypatch.setenv("PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS", "private-malformed-policy")
    monkeypatch.setattr(sys, "argv", ["customer_pilot_preflight", "--probe-oidc", "--strict"])
    assert preflight.main() == 2
    response = capsys.readouterr().out
    assert json.loads(response)["status"] == "invalid"
    assert "private-malformed-policy" not in response


@pytest.mark.parametrize(("declared_hours", "configured_hours", "elapsed_seconds", "valid"), [
    (2, 24, 7200, True),
    (2, 24, 7201, False),
    (24, 2, 7200, True),
    (24, 2, 7201, False),
])
def test_preflight_verifier_and_operations_apply_the_shorter_window(
    tmp_path, declared_hours, configured_hours, elapsed_seconds, valid,
):
    from datetime import timedelta

    from backend.release_readiness import _preflight_projection

    report = build_preflight_report(
        target="pilot", env=BASE_ENV, now=NOW, max_age_hours=declared_hours, release_batch_id="run-threshold",
    )
    current = NOW + timedelta(seconds=elapsed_seconds)
    verified, reasons = verify_preflight_report(report, now=current, max_age_hours=configured_hours)
    assert verified is valid
    path = tmp_path / "preflight.json"
    path.write_text(json.dumps(report))
    projected = _preflight_projection(
        str(path), target="pilot", expected_release_batch_id="run-threshold",
        now=current, max_age_hours=configured_hours,
    )
    if valid:
        assert reasons == []
        assert projected["status"] == report["status"]
    else:
        assert projected["status"] == "invalid"
        assert projected["verification_failures"] == reasons == ["preflight 报告已过期，请重新执行客户预检"]
