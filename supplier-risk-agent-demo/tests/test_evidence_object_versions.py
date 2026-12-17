"""Historical data stays unbound; versioned evidence cannot be downgraded."""
from pathlib import Path
import shutil

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from backend.db_models import ApprovalCaseRecord, CreditReportRecord, ModelChangeRecord, SupervisedValidationAttachmentRecord
from backend.repository import AuditRepository
from backend.tenant_registry import seed_development_tenant_registry
from scripts.check_schema import check_database
from scripts.seed_counterparties import seed_development_counterparties
from tests.test_document_object_versions import migrate


@pytest.fixture(scope="module")
def legacy_evidence(tmp_path_factory):
    path = tmp_path_factory.mktemp("legacy-evidence") / "baseline.db"
    migrate(path, "upgrade", "20261027_0124")
    engine = create_engine("sqlite:///" + str(path))
    try:
        with Session(engine) as session:
            seed_development_tenant_registry(session)
            seed_development_counterparties(session)
            session.add(ApprovalCaseRecord(case_id="legacy-case", tenant_id="tenant-demo-hengxin", counterparty_id="cp_supplier_low_001",
                counterparty_name="合成企业", application_type="new_credit", current_stage="final_strategy", status="已完成",
                completed_stages=[], case_data={}, timeline=[]))
            session.add(ModelChangeRecord(id="legacy-change", template_key="general", base_version="v1", candidate_version="v2",
                status="draft", config_json={}, validation_json={}, impact_json={}, comparison_evidence_json={},
                supervised_validation_evidence_json={}, change_reason="历史保留测试", created_by="maker", created_by_name="合成制作者", entity_type="model"))
            session.flush()
            session.execute(CreditReportRecord.__table__.insert().values(id="legacy-report", tenant_id="tenant-demo-hengxin", report_no="legacy-report-no",
                case_id="legacy-case", counterparty_id="cp_supplier_low_001", report_version=1, snapshot_json={"historical": True},
                snapshot_hash="a" * 64, object_key="legacy/report.pdf", pdf_sha256="b" * 64, size_bytes=1, created_by="original-actor"))
            session.execute(SupervisedValidationAttachmentRecord.__table__.insert().values(id="legacy-attachment", tenant_id="tenant-demo-hengxin",
                model_change_id="legacy-change", original_name="original.pdf", content_type="application/pdf", size_bytes=1,
                sha256="c" * 64, storage_key="legacy/attachment.pdf", uploaded_by="maker", uploaded_by_name="合成制作者"))
            AuditRepository(session).append("credit_report", "legacy-report", "credit_report_sealed", "original-actor", {"historical": True})
            session.commit()
    finally:
        engine.dispose()
    return path


@pytest.fixture
def evidence_database(tmp_path, legacy_evidence):
    path = tmp_path / "evidence.db"
    shutil.copyfile(legacy_evidence, path)
    engine = create_engine("sqlite:///" + str(path))
    try:
        with engine.connect() as connection:
            before = {table: connection.execute(text(f"SELECT * FROM {table} ORDER BY id")).mappings().all()
                      for table in ("credit_reports", "supervised_validation_attachments", "audit_events")}
        migrate(path, "upgrade", "head")
        yield path, engine, before
    finally:
        engine.dispose()


def test_upgrade_preserves_legacy_objects_and_audit_without_backfill(evidence_database):
    path, engine, before = evidence_database
    with engine.connect() as connection:
        for table, previous in before.items():
            current = connection.execute(text(f"SELECT * FROM {table} ORDER BY id")).mappings().all()
            if table != "audit_events":
                assert all(row["object_version_id"] is None for row in current)
                current = [{key: value for key, value in row.items() if key != "object_version_id"} for row in current]
            assert current == previous
    migrate(path, "downgrade", "20261027_0124")
    migrate(path, "upgrade", "head")
    assert check_database("sqlite:///" + str(path))["passed"]


@pytest.mark.parametrize("table", ["credit_reports", "supervised_validation_attachments"])
@pytest.mark.parametrize("target", ["20261027_0124", "20260927_0114"])
def test_each_evidence_binding_blocks_entire_downgrade_before_ddl(evidence_database, table, target):
    path, engine, _ = evidence_database
    with engine.begin() as connection:
        connection.execute(text(f"UPDATE {table} SET object_version_id='original-synthetic-version'"))
    with engine.connect() as connection:
        before = connection.execute(text("SELECT type,name,sql FROM sqlite_master ORDER BY type,name")).all()
    with pytest.raises(RuntimeError, match="evidence object version bindings"):
        migrate(path, "downgrade", target)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT type,name,sql FROM sqlite_master ORDER BY type,name")).all() == before
        assert connection.scalar(text(f"SELECT object_version_id FROM {table}")) == "original-synthetic-version"
    assert check_database("sqlite:///" + str(path))["passed"]
