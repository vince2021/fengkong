"""Opt-in real S3/API checks; all objects and identities are isolated fixtures."""
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import hashlib
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading

import pytest

from scripts import s3_retention_probe as probe
from scripts import s3_service_rehearsal as service
from scripts.oidc_browser_rehearsal import ROOT, SyntheticIdP
from tests.test_s3_retention_probe import CONTENT, local_storage


def test_real_business_documents_pin_upload_versions_across_overwrites_and_missing_versions(tmp_path):
    if os.getenv("RUN_S3_SERVICE_TESTS") != "1":
        pytest.skip("Real isolated S3/API version integration is explicitly opt-in")
    binary = os.getenv("LOCAL_S3_SERVICE_BINARY")
    fingerprint = os.getenv("LOCAL_S3_SERVICE_BINARY_SHA256")
    assert binary and fingerprint
    with local_storage(tmp_path, Path(binary), fingerprint) as (s3, endpoint, owner, output), ExitStack() as stack:
        bucket = "document-versions-" + secrets.token_hex(8)
        s3.create_bucket(Bucket=bucket, ObjectLockEnabledForBucket=True)
        s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
        fixture = SyntheticIdP("http://127.0.0.1")
        server = ThreadingHTTPServer(("127.0.0.1", 0), fixture.handler())
        fixture.issuer = "http://127.0.0.1:" + str(server.server_port)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        stack.callback(thread.join, 5)
        stack.callback(server.server_close)
        stack.callback(server.shutdown)
        log = stack.enter_context((output / "business-api.log").open("x"))
        os.chmod(output / "business-api.log", 0o600)
        env = {**service._environment(), "APP_ENV": "development", "AUTH_MODE": "oidc", "AUTO_CREATE_SCHEMA": "false",
               "DATABASE_URL": "sqlite:///" + str(output / "application.db"), "STORAGE_BACKEND": "s3",
               "S3_ENDPOINT_URL": endpoint, "S3_BUCKET": bucket, "S3_REGION": "us-east-1",
               "S3_ACCESS_KEY_ID": owner["accessKey"], "S3_SECRET_ACCESS_KEY": owner["secretKey"],
               "AWS_CONFIG_FILE": str(output / "aws-config"), "AWS_SHARED_CREDENTIALS_FILE": str(output / "aws-credentials"),
               "AWS_EC2_METADATA_DISABLED": "true", "AWS_MAX_ATTEMPTS": "1", "AWS_RETRY_MODE": "standard",
               "OIDC_ISSUER": fixture.issuer, "OIDC_JWKS_URL": fixture.issuer + "/jwks", "OIDC_AUDIENCE": "risk-platform-api"}
        for command in ([sys.executable, "-m", "alembic", "upgrade", "head"],
                        [sys.executable, "-c", "from scripts.oidc_browser_rehearsal import seed_local_database; seed_local_database()"]):
            subprocess.run(command, cwd=ROOT, env=env, stdout=log, stderr=log, check=True, timeout=60)

        def auth(name):
            return {"Authorization": "Bearer " + fixture.tokens(name)["access_token"]}

        with service._api(env, log) as api:
            principal = api.get("auth/me", headers=auth("operator")).json()

            def upload():
                response = api.post("documents", headers=auth("limited"),
                    data={"counterparty_id": "cp_supplier_low_001", "document_type": "营业执照"},
                    files={"file": ("synthetic.pdf", CONTENT, "application/pdf")})
                assert response.status_code == 201, response.text
                document = response.json()
                assert document["object_version_id"] not in (None, "null", "")
                assert s3.head_object(Bucket=bucket, Key=document["object_key"])["VersionId"] == document["object_version_id"]
                return document

            def audit(document):
                response = api.get("audit-events", params={"aggregate_id": document["id"]}, headers=auth("operator"))
                assert response.status_code == 200
                return response.json()

            def review(document):
                return api.post("documents/" + document["id"] + "/review", headers=auth("operator"), json={
                    "decision": "verify", "comment": "隔离合成版本核验", "expected_row_version": document["row_version"],
                    "checks": [{"key": key, "label": key, "status": "pass", "note": "隔离合成检查"}
                               for key in ("integrity", "entity_match", "validity", "completeness", "legibility")]})

            document = upload()
            until = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=1)
            version_parameters = {"Bucket": bucket, "Key": document["object_key"], "VersionId": document["object_version_id"]}
            s3.put_object_retention(**version_parameters, Retention={"Mode": "COMPLIANCE", "RetainUntilDate": until})
            newer = s3.put_object(Bucket=bucket, Key=document["object_key"], Body=b"x" * len(CONTENT))
            assert newer["VersionId"] != document["object_version_id"]
            assert service._read(s3, bucket, document["object_key"]) != CONTENT
            config = {"config_version": probe.VERSION, "target": "rehearsal", "endpoint_url": endpoint,
                      "region": "us-east-1", "bucket": bucket, "expected_bucket_owner": None,
                      "object_key": document["object_key"], "version_id": document["object_version_id"],
                      "expected_sha256": document["sha256"], "expected_size_bytes": document["size_bytes"],
                      "retention_mode": "COMPLIANCE", "minimum_retain_until": (until - timedelta(hours=1)).isoformat()}
            diagnostic = probe.probe(config, probe.digest(config), environment={
                "S3_PROBE_ACCESS_KEY_ID": owner["accessKey"], "S3_PROBE_SECRET_ACCESS_KEY": owner["secretKey"]})
            probe._write_new(output / "business-bound-retention.json", diagnostic)
            assert diagnostic["passed"] and not diagnostic["business_download_version_verified"]
            assert not diagnostic["release_authorized"]
            assert document["sha256"] == hashlib.sha256(CONTENT).hexdigest()

            def download_and_check(current):
                before = audit(current)
                response = api.get("documents/" + current["id"] + "/download", headers=auth("operator"))
                assert response.status_code == 200 and response.content == CONTENT
                service._verify_download_audit(before, audit(current), response, current, principal)

            download_and_check(document)
            reviewed = review(document)
            assert reviewed.status_code == 200, reviewed.text
            assert reviewed.json()["object_version_id"] == document["object_version_id"]
            assert reviewed.json()["row_version"] == document["row_version"] + 1
            download_and_check(reviewed.json())
            assert all(event["payload"]["object_version_id"] == document["object_version_id"] for event in audit(document)
                       if event["event_type"] in ("document_uploaded", "document_reviewed", "document_download_prepared"))
            before = audit(document)
            denied = api.get("documents/" + document["id"] + "/download", headers=auth("other_tenant"))
            assert denied.status_code == 404 and audit(document) == before

            # Same-byte latest version would pass a hash check: absence of the
            # pinned version must still fail instead of falling back to it.
            missing = upload()
            replacement = s3.put_object(Bucket=bucket, Key=missing["object_key"], Body=CONTENT)
            assert replacement["VersionId"] != missing["object_version_id"]
            s3.delete_object(Bucket=bucket, Key=missing["object_key"], VersionId=missing["object_version_id"])
            assert service._read(s3, bucket, missing["object_key"]) == CONTENT
            before = audit(missing)
            denied = api.get("documents/" + missing["id"] + "/download", headers=auth("operator"))
            assert denied.status_code == 404, denied.text
            assert "x-object-version-id" not in denied.headers and "x-download-audit-id" not in denied.headers
            assert review(missing).status_code == 409
            assert audit(missing) == before
            current = next(row for row in api.get("documents", headers=auth("operator")).json() if row["id"] == missing["id"])
            assert current == missing
            service._new_file(output / "business-version-checks.json", {
                "scope": "local-synthetic-rehearsal", "release_authorized": False,
                "checks": {key: "passed" for key in ("upload_version_persisted", "retained_bound_version_observed",
                    "overwrite_reads_original", "review_reads_original", "download_version_audit", "cross_tenant_denied",
                    "missing_bound_version_denied_without_latest_fallback", "failed_operations_preserve_metadata_and_audit")}})
