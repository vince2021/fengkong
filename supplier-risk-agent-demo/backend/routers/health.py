from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import re

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import APIRouter, Depends, Response
from sqlalchemy import text

from backend.database import engine
from backend.security import APP_ENV, AUTH_MODE, Principal, get_current_principal
from backend.secret_provider import secret_provider_status


router = APIRouter(tags=["system"])
PROJECT_ROOT = Path(__file__).resolve().parents[2]
_RUNTIME_IDENTITY_SCHEMA = "deployment-runtime-identity-v1"
_RUNTIME_IMAGE_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_RUNTIME_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


@router.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "supplier-risk-api", "api_version": "v1"}


@router.get("/health/readiness")
def readiness(response: Response) -> dict:
    database_check = _database_status()
    provider = secret_provider_status()
    checks = {"database": database_check, "secret_provider": provider}
    states = {str(check["state"]) for check in checks.values()}
    if "blocked" in states:
        response.status_code = 503
        state = "blocked"
    elif "degraded" in states:
        state = "degraded"
    else:
        state = "ready"
    return {
        "status": state,
        "service": "supplier-risk-api",
        "api_version": "v1",
        "checks": checks,
    }


@router.get("/health/workspace")
def workspace_runtime_diagnostic(
    principal: Principal = Depends(get_current_principal),
) -> dict[str, object]:
    """Return an authenticated, non-secret summary of the active workspace wiring."""
    database = _database_status()
    state = str(database.get("state") or "blocked")
    return {
        "schema_version": "workspace-runtime-diagnostic-v1",
        "status": state,
        "service": "supplier-risk-api",
        "api_version": "v1",
        "runtime": {
            "environment": APP_ENV,
            "auth_mode": AUTH_MODE,
        },
        "scope": {
            "tenant_id": principal.tenant_id,
            "client_id": principal.client_id,
        },
        "database": {
            key: database.get(key)
            for key in ("state", "connected", "dialect", "reason", "at_head", "expected_heads", "current_heads")
            if key in database
        },
    }


@router.get("/health/deployment-identity")
def deployment_identity(response: Response) -> dict[str, object]:
    """Expose non-secret runtime identity for an external read-only probe.

    The endpoint never performs migrations or writes.  It only compares the
    explicitly declared release identity with the live migration head already
    observed by the readiness probe.  Missing or drifting identity is returned
    as a non-ready response so callers cannot mistake an unconfigured instance
    for a verified deployment.
    """
    image_digest = os.getenv("RELEASE_IMAGE_DIGEST", "").strip()
    commit_sha = os.getenv("RELEASE_COMMIT_SHA", "").strip()
    release_head = os.getenv("RELEASE_MIGRATION_HEAD", "").strip()
    database = _database_status()

    image_ok = bool(_RUNTIME_IMAGE_DIGEST.fullmatch(image_digest))
    commit_ok = bool(_RUNTIME_REFERENCE.fullmatch(commit_sha))
    release_head_ok = bool(_RUNTIME_REFERENCE.fullmatch(release_head))
    current_heads = database.get("current_heads") if isinstance(database, dict) else None
    migration_ok = (
        database.get("state") == "ready"
        and release_head_ok
        and isinstance(current_heads, list)
        and current_heads == [release_head]
    )
    checks = {
        "image_digest": {"status": "ready" if image_ok else "blocked", "reason": "configured" if image_ok else "missing_or_invalid"},
        "commit_sha": {"status": "ready" if commit_ok else "blocked", "reason": "configured" if commit_ok else "missing_or_invalid"},
        "migration_head": {
            "status": "ready" if migration_ok else "blocked",
            "reason": "matches_live_database" if migration_ok else "missing_or_drifted",
        },
    }
    status = "ready" if all(item["status"] == "ready" for item in checks.values()) else "blocked"
    if status != "ready":
        response.status_code = 503
    return {
        "schema_version": _RUNTIME_IDENTITY_SCHEMA,
        "status": status,
        "image_digest": image_digest if image_ok else None,
        "commit_sha": commit_sha if commit_ok else None,
        "migration_head": release_head if release_head_ok else None,
        "checks": checks,
    }


def _database_status() -> dict[str, object]:
    """Probe connectivity and migration head without changing the database."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            try:
                current_heads = sorted(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())
            except Exception:
                return {
                    "state": "blocked",
                    "connected": True,
                    "dialect": engine.dialect.name,
                    "reason": "migration_version_unavailable",
                }
    except Exception:
        return {
            "state": "blocked",
            "connected": False,
            "reason": "database_unavailable",
        }
    try:
        expected_heads = _expected_migration_heads()
    except Exception:
        return {
            "state": "blocked",
            "connected": True,
            "dialect": engine.dialect.name,
            "reason": "migration_metadata_unavailable",
        }
    at_head = len(expected_heads) == 1 and current_heads == expected_heads
    if not at_head:
        return {
            "state": "degraded" if os.getenv("APP_ENV", "production").strip().lower() == "development" else "blocked",
            "connected": True,
            "dialect": engine.dialect.name,
            "reason": "migration_head_mismatch",
            "expected_heads": expected_heads,
            "current_heads": current_heads,
            "at_head": False,
        }
    return {
        "state": "ready",
        "connected": True,
        "dialect": engine.dialect.name,
        "expected_heads": expected_heads,
        "current_heads": current_heads,
        "at_head": True,
    }


@lru_cache(maxsize=1)
def _expected_migration_heads() -> list[str]:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    return sorted(ScriptDirectory.from_config(config).get_heads())
