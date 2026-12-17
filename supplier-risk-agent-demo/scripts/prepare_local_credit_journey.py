"""Create a synthetic registration fixture without resetting any business tables."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import make_url


# Keep the isolated journey independent of the sales demo's selected replay sample.
COUNTERPARTY_ID = "cp_supplier_mid_001"
INTEGRATION = {"Authorization": "Bearer dev-integration"}
MANAGER = {"Authorization": "Bearer dev-manager"}
APPROVALS = "/api/v1/approval-cases"


def require(condition, code):
    if not condition:
        raise ValueError(code)


def private_root(path: Path) -> Path:
    root = path.resolve(strict=True)
    info = root.stat()
    require(root.is_dir() and info.st_uid == os.getuid() and not info.st_mode & 0o077, "private_root_required")
    return root


def check_database_url(value: str, root: Path):
    url = make_url(value)
    socket = Path(str(url.query.get("host", "")))
    require(
        url.drivername == "postgresql+psycopg" and not url.host and not url.port and not url.password
        and bool(url.username) and bool(re.fullmatch(r"(?:platform_local|local_[a-z0-9_]+)", url.database or ""))
        and set(url.query) == {"host", "port"} and socket.is_absolute() and socket.is_dir()
        and socket.resolve().is_relative_to(root)
        and isinstance(url.query["port"], str) and url.query["port"].isdigit() and 1024 <= int(url.query["port"]) <= 65535,
        "isolated_socket_required",
    )


def prepare(root: Path, output: Path):
    require(os.environ.get("APP_ENV") == "development" and os.environ.get("AUTH_MODE") == "dev"
            and os.environ.get("AUTO_CREATE_SCHEMA") == "false", "development_mode_required")
    require(not any(key.startswith("PG") and value for key, value in os.environ.items()), "postgres_environment_not_empty")
    check_database_url(os.environ.get("DATABASE_URL", ""), root)
    require(output.parent == root and not output.exists() and not output.is_symlink(), "new_fixture_in_private_root_required")
    require(os.environ.get("STORAGE_BACKEND") == "local" and bool(os.environ.get("LOCAL_STORAGE_PATH"))
            and Path(os.environ["LOCAL_STORAGE_PATH"]).resolve().is_relative_to(root), "local_storage_required")

    from backend.database import SessionLocal, engine
    from backend.routers.health import _expected_migration_heads

    with engine.connect() as connection:
        server_addr, data_dir = connection.execute(text(
            "SELECT inet_server_addr(), current_setting('data_directory')"
        )).one()
        require(server_addr is None and Path(data_dir).resolve().is_relative_to(root), "foreign_cluster_refused")
        heads = connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
        require(sorted(heads) == _expected_migration_heads() and len(heads) == 1, "schema_not_at_head")

    from fastapi.testclient import TestClient
    from backend.main import app
    from backend.tenant_registry import seed_development_tenant_registry
    from scripts.seed_counterparties import seed_development_counterparties
    from scripts.seed_indicators import seed_from_pool_json
    from scripts.seed_rule_center import seed_all

    # Reserve the destination before making any changes. Keep a new path for
    # each attempt, including attempts that fail after the API has committed.
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        with SessionLocal() as session:
            seed_development_tenant_registry(session)
            seed_development_counterparties(session)
            seed_from_pool_json(session)
            seed_all(session=session)
        request_id = "LOCAL-CREDIT-JOURNEY-" + uuid4().hex
        with TestClient(app) as client:
            decision = client.post("/api/v1/decisions", headers=INTEGRATION, json={
                "request_id": request_id, "counterparty_id": COUNTERPARTY_ID,
                "assets": {"model_key": "general", "model_version": "MCR-20260711-001",
                           "pipeline_code": "PIPELINE-GENERAL", "pipeline_version": 1,
                           "rule_set_versions": {"STRONG-RULES-GENERAL": 1, "RISK-SCREENING-DEFAULT": 1}},
                "metadata": {"source_system": "local-credit-journey", "scenario": "synthetic-registration"},
            })
            require(decision.is_success and decision.json().get("decision", {}).get("ok") is True, "synthetic_decision_failed")
            reply = client.post(APPROVALS, headers=MANAGER, json={
                "counterparty_id": COUNTERPARTY_ID, "decision_request_id": request_id,
            })
            require(reply.is_success, "synthetic_registration_failed")
            case = reply.json()
            require(case.get("current_stage") == "registration" and case.get("idempotent") is False
                    and re.fullmatch(r"CR-[A-Z0-9-]+", case.get("case_id", "")), "new_registration_required")
        handle.write(json.dumps({"case_id": case["case_id"], "entry_stage": "approval_submit",
                                 "requested_limit": 123456.78, "requested_term_days": 45}) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-root", type=Path, required=True)
    parser.add_argument("--fixture-name", default="fixture.json")
    args = parser.parse_args()
    try:
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,60}\.json", args.fixture_name), "fixture_name_invalid")
        root = private_root(args.private_root)
        prepare(root, root / args.fixture_name)
    except ValueError as exc:
        code = str(exc)
        print(json.dumps({"status": "blocked", "reason_code": code if re.fullmatch(r"[a-z_]{1,64}", code) else "preparation_failed",
                          "release_authorized": False}))
        return 2
    except Exception:
        print(json.dumps({"status": "blocked", "reason_code": "preparation_failed", "release_authorized": False}))
        return 2
    print(json.dumps({"status": "prepared", "evidence_scope": "local-synthetic-fixture", "release_authorized": False}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
