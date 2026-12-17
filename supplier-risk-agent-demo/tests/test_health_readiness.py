from __future__ import annotations

import os
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from backend.main import app
from backend.routers import health as health_module
from tests.database_support import IsolatedTestDatabase


def test_readiness_reports_non_sensitive_development_provider_state():
    with patch.dict(os.environ, {"WEBHOOK_SECRET_PROVIDER": "env"}, clear=False):
        response = TestClient(app).get("/api/v1/health/readiness")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["checks"]["secret_provider"]["provider"] == "environment"
    assert body["checks"]["database"]["state"] in {"ready", "degraded"}
    assert body["checks"]["database"]["connected"] is True
    assert "private-value" not in response.text


def test_readiness_returns_503_for_unknown_provider():
    with patch.dict(os.environ, {"WEBHOOK_SECRET_PROVIDER": "vault"}, clear=False):
        response = TestClient(app).get("/api/v1/health/readiness")
    assert response.status_code == 503
    assert response.json()["status"] == "blocked"


def test_readiness_returns_503_without_database_connectivity():
    class BrokenEngine:
        dialect = type("Dialect", (), {"name": "postgresql"})()

        def connect(self):
            raise RuntimeError("postgres://user:secret@db.internal/platform")

    with patch("backend.routers.health.engine", BrokenEngine()), patch.dict(
        os.environ, {"WEBHOOK_SECRET_PROVIDER": "env"}, clear=False
    ):
        response = TestClient(app).get("/api/v1/health/readiness")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "blocked"
    assert body["checks"]["database"] == {
        "state": "blocked", "connected": False, "reason": "database_unavailable"
    }
    assert "db.internal" not in response.text
    assert "postgres://" not in response.text


def test_workspace_runtime_diagnostic_requires_authentication():
    response = TestClient(app).get("/api/v1/health/workspace")
    assert response.status_code == 401


def test_workspace_runtime_diagnostic_exposes_only_safe_active_scope():
    isolated = IsolatedTestDatabase()
    isolated.start()
    try:
        with isolated.engine.begin() as connection:
            connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
            connection.execute(text("INSERT INTO alembic_version(version_num) VALUES ('head-1')"))
        with patch.object(health_module, "engine", isolated.engine), patch.object(
            health_module, "_expected_migration_heads", return_value=["head-1"]
        ):
            response = TestClient(app).get(
                "/api/v1/health/workspace",
                headers={"Authorization": "Bearer dev-integration"},
            )
        assert response.status_code == 200
        body = response.json()
        assert body == {
            "schema_version": "workspace-runtime-diagnostic-v1",
            "status": "ready",
            "service": "supplier-risk-api",
            "api_version": "v1",
            "runtime": {"environment": "development", "auth_mode": "dev"},
            "scope": {
                "tenant_id": "tenant-demo-hengxin",
                "client_id": "erp-integration-sandbox",
            },
            "database": {
                "state": "ready",
                "connected": True,
                "dialect": "sqlite",
                "at_head": True,
                "expected_heads": ["head-1"],
                "current_heads": ["head-1"],
            },
        }
        assert "DATABASE_URL" not in response.text
        assert "password" not in response.text.lower()
        assert "secret" not in response.text.lower()
    finally:
        isolated.stop()


def test_database_readiness_requires_current_migration_head():
    isolated_engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    with isolated_engine.begin() as connection:
        connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        connection.execute(text("INSERT INTO alembic_version(version_num) VALUES ('head-1')"))

    with patch.object(health_module, "engine", isolated_engine), patch.object(
        health_module, "_expected_migration_heads", return_value=["head-1"]
    ):
        status = health_module._database_status()
    assert status["state"] == "ready"
    assert status["at_head"] is True

    with patch.object(health_module, "engine", isolated_engine), patch.object(
        health_module, "_expected_migration_heads", return_value=["head-2"]
    ), patch.dict(os.environ, {"APP_ENV": "production"}, clear=False):
        status = health_module._database_status()
    assert status["state"] == "blocked"
    assert status["reason"] == "migration_head_mismatch"
    assert status["current_heads"] == ["head-1"]
    isolated_engine.dispose()


def test_runtime_deployment_identity_is_blocked_without_release_metadata():
    with patch.dict(os.environ, {"RELEASE_IMAGE_DIGEST": "", "RELEASE_COMMIT_SHA": "", "RELEASE_MIGRATION_HEAD": ""}, clear=False):
        response = TestClient(app).get("/api/v1/health/deployment-identity")
    assert response.status_code == 503
    body = response.json()
    assert body["schema_version"] == "deployment-runtime-identity-v1"
    assert body["status"] == "blocked"
    assert body["image_digest"] is None
    assert body["commit_sha"] is None
    assert body["migration_head"] is None
    assert "DATABASE_URL" not in response.text


def test_runtime_deployment_identity_requires_live_migration_head():
    isolated_engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    with isolated_engine.begin() as connection:
        connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        connection.execute(text("INSERT INTO alembic_version(version_num) VALUES ('head-1')"))

    env = {
        "RELEASE_IMAGE_DIGEST": "sha256:" + "a" * 64,
        "RELEASE_COMMIT_SHA": "commit-1",
        "RELEASE_MIGRATION_HEAD": "head-2",
    }
    with patch.object(health_module, "engine", isolated_engine), patch.object(
        health_module, "_expected_migration_heads", return_value=["head-1"]
    ), patch.dict(os.environ, env, clear=False):
        response = TestClient(app).get("/api/v1/health/deployment-identity")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "blocked"
    assert body["checks"]["migration_head"]["reason"] == "missing_or_drifted"
    isolated_engine.dispose()


def test_runtime_deployment_identity_returns_safe_ready_metadata():
    isolated_engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    with isolated_engine.begin() as connection:
        connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        connection.execute(text("INSERT INTO alembic_version(version_num) VALUES ('head-1')"))

    env = {
        "RELEASE_IMAGE_DIGEST": "sha256:" + "a" * 64,
        "RELEASE_COMMIT_SHA": "commit-1",
        "RELEASE_MIGRATION_HEAD": "head-1",
    }
    with patch.object(health_module, "engine", isolated_engine), patch.object(
        health_module, "_expected_migration_heads", return_value=["head-1"]
    ), patch.dict(os.environ, env, clear=False):
        response = TestClient(app).get("/api/v1/health/deployment-identity")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["image_digest"] == env["RELEASE_IMAGE_DIGEST"]
    assert body["commit_sha"] == "commit-1"
    assert body["migration_head"] == "head-1"
    assert "sqlite" not in response.text
    isolated_engine.dispose()
