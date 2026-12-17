"""Opt-in local SeaweedFS + independent API rehearsal, never customer proof.

Uses only newly allocated local data, generated credentials, a synthetic IdP
and a migrated SQLite database. No customer endpoints or inherited secrets.
Does not download/install a server or modify an existing service/bucket.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
import hashlib
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time

import boto3
from botocore.config import Config
from botocore.configprovider import ConstantProvider
from botocore.exceptions import BotoCoreError, ClientError
from botocore.session import Session as BotocoreSession
import httpx

from scripts.oidc_browser_rehearsal import ROOT, SyntheticIdP, managed_process, reserve_socket, wait_for


CHECKS = ("service_ready", "oidc_scope", "api_upload", "stored_content", "authorized_download", "download_audit",
          "anonymous_denied", "cross_tenant_denied", "missing_object_denied", "corruption_denied",
          "storage_permission_denied", "denied_writes_unchanged", "missing_bucket_unavailable",
          "independent_review", "service_outage_unavailable", "services_stopped")
HASH = re.compile(r"[a-f0-9]{64}")
VERSION = "4.51"


def require(condition):
    if not condition:
        raise ValueError("local_s3_rehearsal_check_failed")


def _new_file(path, value):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        output.write(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def validate_inputs(output_dir, binary, expected_hash, confirmed):
    require(confirmed is True and isinstance(expected_hash, str) and HASH.fullmatch(expected_hash))
    output_dir, binary = Path(output_dir), Path(binary)
    require(output_dir.is_absolute() and not output_dir.exists() and not output_dir.is_symlink())
    require(output_dir.parent.is_dir() and output_dir.parent.resolve(strict=True) == output_dir.parent)
    require(binary.is_absolute() and binary.is_file() and not binary.is_symlink() and os.access(binary, os.X_OK))
    require(binary.resolve(strict=True) == binary and binary.stat().st_size <= 512 * 1024 * 1024)
    fingerprint = hashlib.sha256()
    with binary.open("rb") as source:
        while block := source.read(1024 * 1024): fingerprint.update(block)
    require(fingerprint.hexdigest() == expected_hash)
    return output_dir, binary


def _environment():
    # In particular, no DATABASE_URL, OIDC, AWS, S3, proxy, signing or provider
    # variables are inherited from an operator's/customer's shell.
    return {key: os.environ[key] for key in ("PATH", "TMPDIR", "TEMP", "TMP") if key in os.environ}


def _client(endpoint, bucket_credentials, private, *, read_timeout=3):
    session = BotocoreSession()
    session.set_config_variable("config_file", str(private / "aws-config"))
    session.set_config_variable("credentials_file", str(private / "aws-credentials"))
    session.set_config_variable("profile", None)
    store = session.get_component("config_store")
    store.set_config_provider("profile", ConstantProvider(None))
    store.set_config_provider("data_path", ConstantProvider(None))
    return boto3.Session(botocore_session=session).client("s3", endpoint_url=endpoint, region_name="us-east-1",
        aws_access_key_id=bucket_credentials["accessKey"], aws_secret_access_key=bucket_credentials["secretKey"],
        config=Config(connect_timeout=2, read_timeout=read_timeout, retries={"total_max_attempts": 1}, proxies={},
                      s3={"addressing_style": "path"}))


def service_arguments(binary, private, ports):
    require(len(ports) == 8 and len(set(ports)) == 8 and all(type(p) is int and 1 <= p <= 65535 for p in ports))
    master, master_rpc, volume, volume_rpc, filer, filer_rpc, s3, s3_rpc = ports
    return [str(binary), "-logtostderr=true", "-config_dir=" + str(private / "config"), "server",
        "-dir=" + str(private / "store"), "-ip=127.0.0.1", "-ip.bind=127.0.0.1",
        "-master=true", "-volume=true", "-filer=true", "-s3=true", "-s3.ip.bind=127.0.0.1",
        "-master.port=" + str(master), "-master.port.grpc=" + str(master_rpc), "-master.telemetry=false",
        "-master.electionTimeout=1s", "-master.heartbeatInterval=300ms",
        "-volume.port=" + str(volume), "-volume.port.grpc=" + str(volume_rpc), "-volume.max=4",
        "-master.volumeSizeLimitMB=32", "-volume.preStopSeconds=1", "-filer.port=" + str(filer), "-filer.port.grpc=" + str(filer_rpc),
        "-s3.port=" + str(s3), "-s3.port.grpc=" + str(s3_rpc), "-s3.config=" + str(private / "identities.json"),
        "-s3.autoCreateBucket=false", "-s3.port.iceberg=0", "-s3.port.lance=0", "-s3.iam=false",
        "-iam=false", "-mq.agent=false", "-mq.broker=false", "-sftp=false", "-webdav=false", "-debug=false", "-metricsPort=0"]


def _wait_storage(client, process):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        require(process.poll() is None)
        try:
            client.list_buckets()
            return
        except (BotoCoreError, ClientError, OSError):
            time.sleep(0.15)
    raise ValueError("local_s3_service_not_ready")


@contextmanager
def _api(env, log):
    with reserve_socket() as sock:
        sock.listen(128)
        with managed_process([sys.executable, "-m", "uvicorn", "backend.main:app", "--fd", str(sock.fileno()), "--no-access-log"],
                             env=env, log=log, pass_fds=(sock.fileno(),)) as process:
            base = "http://127.0.0.1:" + str(sock.getsockname()[1])
            wait_for(base + "/api/v1/health", process)
            with httpx.Client(base_url=base + "/api/v1/", trust_env=False, timeout=15, follow_redirects=False) as client:
                yield client


def _read(client, bucket, key):
    response = client.get_object(Bucket=bucket, Key=key)
    try: return response["Body"].read()
    finally: response["Body"].close()


def _expect_s3_error(callback, code):
    try: callback()
    except ClientError as exc:
        require(exc.response["Error"]["Code"] == code)
        return
    raise ValueError("expected_local_s3_denial_missing")


def _http_status(response, status):
    require(response.status_code == status)
    if status in (401, 403, 404, 409, 503):
        require(all(key not in response.headers for key in ("x-content-sha256", "x-download-audit-id", "x-download-audit-hash")))
    if status == 503: require(response.json()["reason_code"] == "object_storage_unavailable")


def _verify_download_audit(before, after, response, document, principal):
    from backend.repository import audit_event_hash
    require(len(after) == len(before) + 1 and after[:-1] == before)
    event = after[-1]
    require(event["id"] == response.headers.get("x-download-audit-id"))
    require(event["event_hash"] == response.headers.get("x-download-audit-hash"))
    require(event["aggregate_type"] == "document" and event["aggregate_id"] == document["id"])
    require(event["event_type"] == "document_download_prepared" and event["actor"] == principal["subject"])
    require(event["tenant_id"] == principal["tenant_id"] and event["scope_type"] == "tenant")
    require(event["payload"] == {
        "tenant_id": principal["tenant_id"], "client_id": principal["client_id"], "subject": principal["subject"],
        "document_id": document["id"], "counterparty_id": document["counterparty_id"], "case_id": document["case_id"],
        "document_row_version": document["row_version"], "sha256": document["sha256"], "size_bytes": document["size_bytes"],
        "object_version_id": document.get("object_version_id"),
    })
    require(response.headers.get("x-object-version-id") == document.get("object_version_id"))
    parent = ""
    for row in after:
        require(row["previous_hash"] == parent)
        require(row["event_hash"] == audit_event_hash(event_id=row["id"], **{
            key: row[key] for key in ("tenant_id", "scope_type", "aggregate_type", "aggregate_id", "event_type", "actor", "payload", "previous_hash")}))
        parent = row["event_hash"]


def rehearse(output_dir, binary, expected_hash, confirmed=False):
    output_dir, binary = validate_inputs(output_dir, binary, expected_hash, confirmed)
    output_dir.mkdir(mode=0o700)
    private = output_dir / "private"
    private.mkdir(mode=0o700)
    checks = dict.fromkeys(CHECKS, "not_run")
    result = {"purpose": "s3_service_rehearsal", "evidence_scope": "local-synthetic-rehearsal", "passed": False,
              "release_authorized": False, "service_implementation": "seaweedfs", "service_version": VERSION,
              "service_binary_sha256": expected_hash, "checks": checks}
    active = "service_ready"
    try:
        env = _environment()
        version = subprocess.run([str(binary), "version"], env=env, cwd=private, capture_output=True, timeout=10, check=True)
        require(re.search(rb"\bversion\s+\S+\s+4\.51\s", version.stdout + version.stderr))
        config = private / "config"
        config.mkdir(mode=0o700)
        for name in ("aws-config", "aws-credentials"):
            _new_file(private / name, "# local rehearsal has no shared AWS credentials\n")
        for name in ("security.toml", "notification.toml", "replication.toml"):
            _new_file(config / name, "# isolated local rehearsal configuration\n")
        _new_file(config / "master.toml", "[master.volume_growth]\ncopy_1 = 1\ncopy_2 = 1\ncopy_3 = 1\ncopy_other = 1\n")
        _new_file(config / "filer.toml", "[leveldb2]\nenabled = true\ndir = " + json.dumps(str(private / "filer-db")) + "\n")
        (private / "store").mkdir(mode=0o700)
        owner = {"accessKey": secrets.token_hex(12), "secretKey": secrets.token_hex(24)}
        denied = {"accessKey": secrets.token_hex(12), "secretKey": secrets.token_hex(24)}
        _new_file(private / "identities.json", {"identities": [
            {"name": "synthetic-owner", "credentials": [owner], "actions": ["Admin", "Read", "Write", "List", "Tagging"]},
            {"name": "synthetic-denied", "credentials": [denied], "actions": ["Read:unrelated-bucket"]},
        ]})
        with ExitStack() as stack:
            sockets = [stack.enter_context(reserve_socket()) for _ in range(8)]
            ports = [sock.getsockname()[1] for sock in sockets]
            for sock in sockets: sock.close()
            log = stack.enter_context((private / "services.log").open("x", encoding="utf-8"))
            os.chmod(private / "services.log", 0o600)
            service = stack.enter_context(managed_process(service_arguments(binary, private, ports), env=env, log=log, cwd=private))
            endpoint = "http://127.0.0.1:" + str(ports[6])
            owner_client = _client(endpoint, owner, private)
            denied_client = _client(endpoint, denied, private)
            stack.callback(owner_client.close)
            stack.callback(denied_client.close)
            _wait_storage(owner_client, service)
            bucket = "fengkong-local-" + secrets.token_hex(10)
            owner_client.create_bucket(Bucket=bucket)
            checks[active] = "passed"
            fixture = SyntheticIdP("http://127.0.0.1")
            server = ThreadingHTTPServer(("127.0.0.1", 0), fixture.handler())
            fixture.issuer = "http://127.0.0.1:" + str(server.server_port)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            stack.callback(thread.join, 5)
            stack.callback(server.server_close)
            stack.callback(server.shutdown)
            api_env = {**env, "APP_ENV": "development", "AUTH_MODE": "oidc", "AUTO_CREATE_SCHEMA": "false",
                "DATABASE_URL": "sqlite:///" + str(private / "application.db"), "STORAGE_BACKEND": "s3",
                "S3_ENDPOINT_URL": endpoint, "S3_BUCKET": bucket, "S3_REGION": "us-east-1",
                "S3_ACCESS_KEY_ID": owner["accessKey"], "S3_SECRET_ACCESS_KEY": owner["secretKey"],
                "AWS_MAX_ATTEMPTS": "1", "AWS_RETRY_MODE": "standard",
                "AWS_CONFIG_FILE": str(private / "aws-config"), "AWS_SHARED_CREDENTIALS_FILE": str(private / "aws-credentials"),
                "AWS_EC2_METADATA_DISABLED": "true",
                "OIDC_ISSUER": fixture.issuer, "OIDC_JWKS_URL": fixture.issuer + "/jwks", "OIDC_AUDIENCE": "risk-platform-api"}
            subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=api_env, cwd=ROOT,
                           stdout=log, stderr=log, check=True, timeout=60)
            subprocess.run([sys.executable, "-c", "from scripts.oidc_browser_rehearsal import seed_local_database; seed_local_database()"],
                           env=api_env, cwd=ROOT, stdout=log, stderr=log, check=True, timeout=30)
            def auth(name): return {"Authorization": "Bearer " + fixture.tokens(name)["access_token"]}
            def mark(): checks[active] = "passed"
            with _api(api_env, log) as api:
                active = "oidc_scope"
                for name, tenant in (("operator", "tenant-demo-hengxin"), ("other_tenant", "tenant-demo-alt")):
                    me = api.get("auth/me", headers=auth(name))
                    _http_status(me, 200)
                    require(me.json()["tenant_id"] == tenant and "documents:view" in me.json()["permissions"])
                mark()
                active = "api_upload"
                content = b"%PDF-1.7\nsynthetic-local-s3-service-document\n%%EOF"
                def upload(client):
                    return client.post("documents", headers=auth("limited"),
                        data={"counterparty_id": "cp_supplier_low_001", "document_type": "营业执照"},
                        files={"file": ("synthetic.pdf", content, "application/pdf")})
                response = upload(api)
                _http_status(response, 201)
                document = response.json()
                path, key = "documents/" + document["id"], document["object_key"]
                download = path + "/download"
                mark()
                active = "stored_content"
                require(_read(owner_client, bucket, key) == content)
                require(document["sha256"] == hashlib.sha256(content).hexdigest() and document["size_bytes"] == len(content))
                mark()
                active = "authorized_download"
                principal = api.get("auth/me", headers=auth("operator")).json()
                audit_path = "audit-events?aggregate_id=" + document["id"]
                def audit_events():
                    response = api.get(audit_path, headers=auth("operator"))
                    _http_status(response, 200)
                    return response.json()
                def correct_download():
                    before = audit_events()
                    response = api.get(download, headers=auth("operator"))
                    _http_status(response, 200)
                    require(response.content == content and response.headers.get("x-content-sha256") == document["sha256"])
                    current = next(row for row in api.get("documents", headers=auth("operator")).json() if row["id"] == document["id"])
                    _verify_download_audit(before, audit_events(), response, current, principal)
                def denied_download(client, headers, status):
                    before = audit_events()
                    _http_status(client.get(download, headers=headers), status)
                    require(audit_events() == before)
                correct_download()
                mark()
                active = "download_audit"
                correct_download()
                mark()
                active = "anonymous_denied"
                denied_download(api, {}, 401)
                mark()
                active = "cross_tenant_denied"
                denied_download(api, auth("other_tenant"), 404)
                require(api.get("documents", headers=auth("other_tenant")).json() == [])
                # This fixture's other tenant also has audit:view permission.
                require(api.get(audit_path, headers=auth("other_tenant")).json() == [])
                mark()
                original_metadata = api.get("documents", headers=auth("operator")).json()
                def unchanged(): require(api.get("documents", headers=auth("operator")).json() == original_metadata)
                active = "missing_object_denied"
                owner_client.delete_object(Bucket=bucket, Key=key)
                _expect_s3_error(lambda: _read(owner_client, bucket, key), "NoSuchKey")
                denied_download(api, auth("operator"), 404)
                unchanged()
                owner_client.put_object(Bucket=bucket, Key=key, Body=content, ContentType="application/pdf")
                correct_download()
                mark()
                active = "corruption_denied"
                for corrupt in (content[:-1], b"x" * len(content)):
                    owner_client.put_object(Bucket=bucket, Key=key, Body=corrupt, ContentType="application/pdf")
                    denied_download(api, auth("operator"), 409)
                    unchanged()
                owner_client.put_object(Bucket=bucket, Key=key, Body=content, ContentType="application/pdf")
                correct_download()
                mark()
                from backend.document_policy import DOCUMENT_REVIEW_CHECKS
                review = {"decision": "verify", "comment": "隔离S3服务资料核验", "expected_row_version": document["row_version"],
                    "checks": [{"key": item["key"], "label": item["label"], "status": "pass", "note": ""} for item in DOCUMENT_REVIEW_CHECKS]}
                active = "storage_permission_denied"
                _expect_s3_error(lambda: _read(denied_client, bucket, key), "AccessDenied")
                with _api({**api_env, "S3_ACCESS_KEY_ID": denied["accessKey"], "S3_SECRET_ACCESS_KEY": denied["secretKey"]}, log) as limited_api:
                    _http_status(limited_api.get("auth/me", headers=auth("operator")), 200)
                    denied_download(limited_api, auth("operator"), 503)
                    mark()
                    active = "denied_writes_unchanged"
                    _http_status(upload(limited_api), 503)
                    _http_status(limited_api.post(path + "/review", headers=auth("operator"), json=review), 503)
                    unchanged()
                    require([item["Key"] for item in owner_client.list_objects_v2(Bucket=bucket).get("Contents", [])] == [key])
                    mark()
                active = "missing_bucket_unavailable"
                absent = "missing-local-" + secrets.token_hex(10)
                _expect_s3_error(lambda: _read(owner_client, absent, key), "NoSuchBucket")
                with _api({**api_env, "S3_BUCKET": absent}, log) as missing_api:
                    denied_download(missing_api, auth("operator"), 503)
                unchanged()
                mark()
                active = "independent_review"
                reviewed = api.post(path + "/review", headers=auth("operator"), json=review)
                _http_status(reviewed, 200)
                require(reviewed.json()["review_status"] == "verified" and reviewed.json()["row_version"] == document["row_version"] + 1)
                correct_download()
                mark()
                active = "service_outage_unavailable"
                before = api.get("documents", headers=auth("operator")).json()
                # Deliberate crash of this newly created local fixture only;
                # do not confuse a slow graceful shutdown with an API outage.
                service.kill()
                service.wait(timeout=8)
                denied_download(api, auth("operator"), 503)
                _http_status(upload(api), 503)
                require(api.get("documents", headers=auth("operator")).json() == before)
                mark()
        active = "services_stopped"
        require(service.poll() is not None and not thread.is_alive())
        checks[active] = "passed"
        result["passed"] = True
    except (OSError, ValueError, TypeError, KeyError, IndexError, RuntimeError, subprocess.SubprocessError,
            BotoCoreError, ClientError, httpx.HTTPError):
        checks[active] = "failed"
        result["reason_code"] = "local_s3_" + active + "_failed"
    _new_file(output_dir / "summary.json", result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="显式启动隔离的本机S3服务/API联演；不是客户验收证据")
    parser.add_argument("--service-binary", required=True, type=Path)
    parser.add_argument("--expected-service-sha256", required=True)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--confirm-local-service", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = rehearse(args.output_dir, args.service_binary, args.expected_service_sha256, args.confirm_local_service)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["passed"] else 1
    except (OSError, ValueError, TypeError, RuntimeError):
        print(json.dumps({"purpose": "s3_service_rehearsal", "passed": False, "release_authorized": False,
                          "reason_code": "local_s3_configuration_or_output_invalid"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
