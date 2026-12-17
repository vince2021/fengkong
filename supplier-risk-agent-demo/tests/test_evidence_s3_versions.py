"""Real loopback S3, actual PDFs and model evidence API; no customer acceptance."""
import hashlib
import os
from pathlib import Path
import secrets
import subprocess
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from scripts import s3_service_rehearsal as service
from scripts.oidc_browser_rehearsal import ROOT
from tests.test_s3_retention_probe import local_storage


def test_real_report_and_validation_attachment_versions_survive_overwrite_and_refuse_missing_original(tmp_path, monkeypatch):
    if os.getenv("RUN_S3_SERVICE_TESTS") != "1":
        pytest.skip("Real isolated S3 evidence integration is explicitly opt-in")
    binary, fingerprint = os.getenv("LOCAL_S3_SERVICE_BINARY"), os.getenv("LOCAL_S3_SERVICE_BINARY_SHA256")
    assert binary and fingerprint
    from fastapi.testclient import TestClient
    import backend.database as database
    from backend.db_models import CreditReportRecord, ModelChangeRecord, SupervisedValidationAttachmentRecord
    from backend.dependencies import demo_repository, get_object_storage
    from backend.main import app
    from backend.storage import S3ObjectStorage
    from tests.test_api import ApiTest
    from tests.test_evidence_storage import approved_evidence

    with local_storage(tmp_path, Path(binary), fingerprint) as (s3, endpoint, owner, output):
        bucket = "evidence-versions-" + secrets.token_hex(8)
        s3.create_bucket(Bucket=bucket)
        s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
        url = "sqlite:///" + str(output / "application.db")
        environment = {**service._environment(), "APP_ENV": "development", "AUTH_MODE": "dev", "AUTO_CREATE_SCHEMA": "false", "DATABASE_URL": url}
        with (output / "database-setup.log").open("x") as log:
            os.chmod(output / "database-setup.log", 0o600)
            for command in ([sys.executable, "-m", "alembic", "upgrade", "head"],
                            [sys.executable, "-c", "from scripts.oidc_browser_rehearsal import seed_local_database; seed_local_database()"]):
                subprocess.run(command, env=environment, cwd=ROOT, stdout=log, stderr=log, check=True, timeout=60)
        engine = create_engine(url, connect_args={"check_same_thread": False})
        monkeypatch.setattr(database, "engine", engine)
        monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=engine, autoflush=False, expire_on_commit=False))
        storage = S3ObjectStorage.__new__(S3ObjectStorage)
        storage.bucket, storage.client = bucket, s3
        old_override = app.dependency_overrides.get(get_object_storage)
        app.dependency_overrides[get_object_storage] = lambda: storage
        try:
            with TestClient(app) as api:
                headers = {"Authorization": "Bearer dev-risk"}
                counterparty = demo_repository.list_counterparties()[0]
                # Existing isolated completed-case fixture, not a claim of an
                # actual customer credit approval or calibrated risk model.
                case = ApiTest._seed_completed_report_case(SimpleNamespace(counterparty=counterparty), "CASE-S3-EVIDENCE-257")
                response = api.post("/api/v1/credit-reports", json={"case_id": case["case_id"]}, headers=headers)
                assert response.status_code == 201, response.text
                report = response.json()
                with database.SessionLocal() as session:
                    report_key = session.get(CreditReportRecord, report["id"]).object_key
                path = "/api/v1/credit-reports/" + report["id"]
                downloaded = api.get(path + "/download", headers=headers)
                assert downloaded.status_code == 200 and downloaded.content.startswith(b"%PDF-")
                content = downloaded.content
                assert report["object_version_id"] == downloaded.headers["x-object-version-id"] == s3.head_object(Bucket=bucket, Key=report_key)["VersionId"]
                assert hashlib.sha256(content).hexdigest() == report["pdf_sha256"]
                newer = s3.put_object(Bucket=bucket, Key=report_key, Body=b"x" * len(content))
                assert newer["VersionId"] != report["object_version_id"]
                assert api.get(path + "/download", headers=headers).content == content
                assert api.get(path + "/integrity", headers=headers).json()["valid"]

                with database.SessionLocal() as session:
                    change = ModelChangeRecord(id=str(uuid4()), template_key="general", base_version="v1", candidate_version="v2",
                        status="draft", config_json={}, validation_json={}, impact_json={}, comparison_evidence_json={},
                        change_reason="隔离真实S3验证", created_by="maker", created_by_name="合成制作者", entity_type="model")
                    session.add(change)
                    session.commit()
                    change_id = change.id
                base = "/api/v1/model-governance"
                attachment_content = b"%PDF-1.7\nreal-s3-version-bound-validation-evidence"
                uploaded = api.post(base + "/changes/" + change_id + "/supervised-validation/attachments",
                    files={"file": ("独立验证附件.pdf", attachment_content, "application/pdf")}, headers={"Authorization": "Bearer dev-model-admin"})
                assert uploaded.status_code == 201, uploaded.text
                attachment = uploaded.json()
                with database.SessionLocal() as session:
                    attachment_key = session.get(SupervisedValidationAttachmentRecord, attachment["id"]).storage_key
                assert attachment["object_version_id"] == s3.head_object(Bucket=bucket, Key=attachment_key)["VersionId"]
                latest = s3.put_object(Bucket=bucket, Key=attachment_key, Body=b"x" * len(attachment_content))
                assert latest["VersionId"] != attachment["object_version_id"]
                attachment_path = base + "/supervised-validation/attachments/" + attachment["id"]
                response = api.get(attachment_path + "/download", headers=headers)
                assert response.status_code == 200 and response.content == attachment_content
                assert response.headers["x-object-version-id"] == attachment["object_version_id"]
                assert "filename*=UTF-8''" in response.headers["content-disposition"]
                scan_request = {"expected_row_version": attachment["row_version"], "scan_status": "passed", "scan_engine": "synthetic-scanner", "result_reason": "隔离扫描回写，不代表真实恶意软件扫描服务"}
                scan = api.post(attachment_path + "/scan", json=scan_request, headers={"Authorization": "Bearer dev-model-admin"})
                assert scan.status_code == 200, scan.text
                with database.SessionLocal() as session:
                    approved_evidence(session, session.get(ModelChangeRecord, change_id), attachment)
                issuance_path = base + "/changes/" + change_id + "/validation-issuances"
                issued = api.post(issuance_path, headers=headers)
                assert issued.status_code == 201, issued.text
                assert issued.json()["package"]["attachments"][0]["object_version_id"] == attachment["object_version_id"]
                assert issued.json()["signature_valid"]

                # Same-byte newer versions must not substitute for either
                # original once its explicit version has been removed.
                s3.put_object(Bucket=bucket, Key=report_key, Body=content)
                s3.delete_object(Bucket=bucket, Key=report_key, VersionId=report["object_version_id"])
                assert api.get(path + "/download", headers=headers).status_code == 409
                assert not api.get(path + "/integrity", headers=headers).json()["pdf"]["valid"]
                s3.put_object(Bucket=bucket, Key=attachment_key, Body=attachment_content)
                s3.delete_object(Bucket=bucket, Key=attachment_key, VersionId=attachment["object_version_id"])
                assert api.get(attachment_path + "/download", headers=headers).status_code == 409
                assert api.post(issuance_path, headers=headers).status_code == 422
                service._new_file(output / "evidence-version-checks.json", {
                    "scope": "local-synthetic-rehearsal", "release_authorized": False,
                    "checks": dict.fromkeys(("actual_pdf_uploaded_and_bound", "report_overwrite_reads_original", "report_missing_version_denied",
                        "validation_overwrite_reads_original", "validation_scan_reads_original", "issued_package_freezes_version",
                        "validation_missing_version_denies_download_and_issuance", "unicode_download_filename"), "passed")})
        finally:
            if old_override is None:
                app.dependency_overrides.pop(get_object_storage, None)
            else:
                app.dependency_overrides[get_object_storage] = old_override
            engine.dispose()
