"""Additive migration preserves legacy provenance and refuses binding loss."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
from unittest.mock import patch

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from backend.repository import AuditRepository
from backend.tenant_registry import seed_development_tenant_registry
from scripts.seed_counterparties import seed_development_counterparties
from scripts.check_schema import check_database


ROOT = Path(__file__).resolve().parents[1]


def migrate(path, direction, revision):
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    with patch.dict(os.environ, {"DATABASE_URL": "sqlite:///" + str(path)}):
        getattr(command, direction)(config, revision)


@pytest.fixture(scope="module")
def legacy_database(tmp_path_factory):
    path = tmp_path_factory.mktemp("legacy-version-binding") / "previous.db"
    migrate(path, "upgrade", "20261011_0123")
    engine = create_engine("sqlite:///" + str(path))
    try:
        with Session(engine) as session:
            seed_development_tenant_registry(session)
            seed_development_counterparties(session)
            session.execute(text("""INSERT INTO documents
                (id,tenant_id,counterparty_id,document_type,original_name,object_key,content_type,size_bytes,sha256,
                 uploaded_by,status,checklist_json,review_status,row_version)
                VALUES ('legacy-document','tenant-demo-hengxin','cp_supplier_low_001','营业执照','legacy.pdf',
                 'legacy/object.pdf','application/pdf',10,:hash,'manager-demo','待检查','[]','pending_review',1)"""), {"hash": "a" * 64})
            AuditRepository(session).append("document", "legacy-document", "document_uploaded", "original-actor",
                                            {"tenant_id": "tenant-demo-hengxin", "sha256": "a" * 64})
            session.commit()
    finally: engine.dispose()
    return path


@pytest.fixture
def migrated(tmp_path, legacy_database):
    path = tmp_path / "migration.db"
    shutil.copyfile(legacy_database, path)
    engine = create_engine("sqlite:///" + str(path))
    try:
        with engine.connect() as connection:
            before = connection.execute(text("SELECT * FROM documents")).mappings().all()
            audit = connection.execute(text("SELECT * FROM audit_events ORDER BY id")).all()
        migrate(path, "upgrade", "head")
        yield path, engine, before, audit
    finally: engine.dispose()


def test_additive_migration_does_not_invent_versions_or_rewrite_history(migrated):
    path, engine, before, audit = migrated
    with engine.connect() as connection:
        after = connection.execute(text("SELECT * FROM documents")).mappings().all()
        assert after[0]["object_version_id"] is None
        assert [{key: value for key, value in row.items() if key != "object_version_id"} for row in after] == before
        assert connection.execute(text("SELECT * FROM audit_events ORDER BY id")).all() == audit
    assert check_database("sqlite:///" + str(path))["passed"]
    migrate(path, "downgrade", "20261011_0123")
    migrate(path, "upgrade", "head")
    assert check_database("sqlite:///" + str(path))["passed"]


@pytest.mark.parametrize("target", ["20261011_0123", "20260927_0114"])
def test_downgrade_preflight_preserves_binding_and_entire_schema(migrated, target):
    path, engine, _, _ = migrated
    with engine.begin() as connection:
        connection.execute(text("UPDATE documents SET object_version_id='original-version' WHERE id='legacy-document'"))
    with engine.connect() as connection:
        before = connection.execute(text("SELECT type,name,sql FROM sqlite_master ORDER BY type,name")).all()
    with pytest.raises(RuntimeError, match="document object version bindings"):
        migrate(path, "downgrade", target)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT type,name,sql FROM sqlite_master ORDER BY type,name")).all() == before
        assert connection.scalar(text("SELECT object_version_id FROM documents WHERE id='legacy-document'")) == "original-version"
    assert check_database("sqlite:///" + str(path))["passed"]
