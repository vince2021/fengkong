"""Observe an explicitly selected S3 version; never modify retention or objects.

This is a redacted diagnostic, not customer evidence, an approval, or proof that
the business API downloaded this version. Private configuration is hash-bound.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

import boto3
from botocore.config import Config
from botocore.configprovider import ConstantProvider
from botocore.exceptions import BotoCoreError, ClientError
from botocore.session import Session as BotocoreSession

from scripts.restored_business_probe import digest, _write_new


VERSION = "s3-retention-probe-config-v1"
CHECKS = ("configuration", "credentials", "bucket_versioning", "bucket_lock", "object_metadata",
          "object_retention", "version_content", "retention_recheck")
MAX_BYTES = 20 * 1024 * 1024
HASH = re.compile(r"[a-f0-9]{64}")
FIELDS = {"config_version", "target", "endpoint_url", "region", "bucket", "expected_bucket_owner",
          "object_key", "version_id", "expected_sha256", "expected_size_bytes", "retention_mode", "minimum_retain_until"}


def require(condition):
    if not condition:
        raise ValueError("s3_retention_probe_check_failed")


def _timestamp(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None)
    return value.astimezone(timezone.utc)


def _text(value, maximum):
    return isinstance(value, str) and 0 < len(value.encode("utf-8")) <= maximum and value == value.strip() and all(ord(c) >= 32 and ord(c) != 127 for c in value)


def _origin(url):
    require(_text(url, 2048) and "\\" not in url and not any(c.isspace() for c in url))
    parsed = urlsplit(url)
    require(parsed.scheme in ("http", "https") and parsed.hostname and not parsed.username and not parsed.password)
    require(parsed.path in ("", "/") and not parsed.query and not parsed.fragment and "?" not in url and "#" not in url)
    require(parsed.port is None or 1 <= parsed.port <= 65535)
    host = parsed.hostname.lower()
    local = host == "localhost" or host.endswith(".localhost")
    try:
        address = ipaddress.ip_address(host)
        address = getattr(address, "ipv4_mapped", None) or address
        local = local or address.is_loopback or address.is_unspecified
    except ValueError:
        require(re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", host) and not re.fullmatch(r"[0-9.]+", host) and not host.startswith("0x"))
    return (parsed.scheme, host, parsed.port or (443 if parsed.scheme == "https" else 80)), local


def validate_configuration(config, expected_hash, now=None):
    require(isinstance(config, dict) and set(config) == FIELDS and config["config_version"] == VERSION)
    require(isinstance(expected_hash, str) and HASH.fullmatch(expected_hash) and digest(config) == expected_hash)
    require(config["target"] in ("rehearsal", "pilot", "production"))
    origin, local = _origin(config["endpoint_url"])
    require(local if config["target"] == "rehearsal" else origin[0] == "https" and not local)
    require(isinstance(config["region"], str) and re.fullmatch(r"[a-z][a-z0-9-]{0,63}", config["region"]))
    bucket = config["bucket"]
    require(isinstance(bucket, str) and re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket))
    require(".." not in bucket and ".-" not in bucket and "-." not in bucket and not re.fullmatch(r"[0-9.]+", bucket))
    owner = config["expected_bucket_owner"]
    require(owner is None and config["target"] == "rehearsal" or isinstance(owner, str) and re.fullmatch(r"[0-9]{12}", owner))
    require(_text(config["object_key"], 1024) and _text(config["version_id"], 1024) and config["version_id"].lower() != "null")
    require(isinstance(config["expected_sha256"], str) and HASH.fullmatch(config["expected_sha256"]))
    require(type(config["expected_size_bytes"]) is int and 1 <= config["expected_size_bytes"] <= MAX_BYTES)
    require(config["retention_mode"] in ("GOVERNANCE", "COMPLIANCE"))
    require(isinstance(config["minimum_retain_until"], str))
    require(_timestamp(config["minimum_retain_until"]) > (now or datetime.now(timezone.utc)))
    return dict(config)


def load_configuration(path, expected_hash):
    path = Path(path)
    require(path.is_absolute() and path.resolve(strict=True) == path and path.is_file() and path.stat().st_size <= 16384)
    with path.open("rb") as source:
        raw = source.read(16385)
    require(len(raw) <= 16384)
    # Reject duplicate keys instead of silently selecting the last target.
    def unique(pairs):
        value = {}
        for key, item in pairs:
            require(key not in value)
            value[key] = item
        return value
    return validate_configuration(json.loads(raw, object_pairs_hook=unique), expected_hash)


def _credentials(environment):
    values = {"aws_access_key_id": environment.get("S3_PROBE_ACCESS_KEY_ID"),
              "aws_secret_access_key": environment.get("S3_PROBE_SECRET_ACCESS_KEY"),
              "aws_session_token": environment.get("S3_PROBE_SESSION_TOKEN") or None}
    require(all(_text(values[key], 16384) for key in ("aws_access_key_id", "aws_secret_access_key")))
    require(values["aws_session_token"] is None or _text(values["aws_session_token"], 16384))
    return values


def _request_guard(origin, request, **kwargs):
    # SDK region redirects or endpoint overrides must not change the approved
    # destination. Signed credentials are never sent by this tool to a new host.
    parsed = urlsplit(request.url)
    observed = (parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    require(observed == origin and request.method in ("GET", "HEAD") and not parsed.username and not parsed.password)


def _client(config, credentials, timeout):
    session = BotocoreSession()
    session.set_config_variable("config_file", os.devnull)
    session.set_config_variable("credentials_file", os.devnull)
    session.set_config_variable("profile", None)
    # Setting an instance variable to None does not suppress environment
    # fallback in botocore. Replace these providers on this session only.
    store = session.get_component("config_store")
    store.set_config_provider("profile", ConstantProvider(None))
    store.set_config_provider("data_path", ConstantProvider(None))
    client = boto3.Session(botocore_session=session).client("s3", endpoint_url=config["endpoint_url"],
        region_name=config["region"], **credentials, verify=True,
        config=Config(signature_version="s3v4", connect_timeout=timeout, read_timeout=timeout,
            retries={"total_max_attempts": 1}, proxies={}, ignore_configured_endpoint_urls=True,
            s3={"addressing_style": "path"}))
    origin, _ = _origin(config["endpoint_url"])
    client.meta.events.register("before-send.s3", lambda request, **kwargs: _request_guard(origin, request))
    return client


def _success(response):
    require(isinstance(response, dict) and response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 200)
    return response


def _retention(value, config, now):
    require(isinstance(value, dict) and value.get("Mode") == config["retention_mode"])
    until = _timestamp(value.get("RetainUntilDate"))
    require(until >= _timestamp(config["minimum_retain_until"]) and until > now)
    return value["Mode"], until


def _metadata(value, config, now):
    require(value.get("VersionId") == config["version_id"] and value.get("DeleteMarker", False) is False)
    require(type(value.get("ContentLength")) is int and value["ContentLength"] == config["expected_size_bytes"])
    return _retention({"Mode": value.get("ObjectLockMode"), "RetainUntilDate": value.get("ObjectLockRetainUntilDate")}, config, now)


def _content(value, config, timeout):
    body = value.get("Body")
    require(body is not None)
    try:
        require(value.get("VersionId") == config["version_id"] and value.get("DeleteMarker", False) is False)
        require(type(value.get("ContentLength")) is int and value["ContentLength"] == config["expected_size_bytes"])
        fingerprint, count, deadline = hashlib.sha256(), 0, time.monotonic() + timeout
        while True:
            require(time.monotonic() < deadline)
            block = body.read(min(65536, config["expected_size_bytes"] + 1 - count))
            if not block: break
            count += len(block)
            require(count <= config["expected_size_bytes"])
            fingerprint.update(block)
        require(count == config["expected_size_bytes"] and fingerprint.hexdigest() == config["expected_sha256"])
    finally:
        body.close()


def probe(config, expected_hash, *, environment=None, timeout_seconds=8):
    now = datetime.now(timezone.utc)
    report = {"purpose": "s3_retention_diagnostic", "passed": False, "read_only": True,
              "observed_at": now.isoformat(), "checks": dict.fromkeys(CHECKS, "not_run"),
              "release_authorized": False, "business_download_version_verified": False}
    active, client = "configuration", None
    try:
        config = validate_configuration(config, expected_hash, now)
        require(type(timeout_seconds) is int and 1 <= timeout_seconds <= 30)
        report.update(target=config["target"], config_hash=expected_hash,
                      evidence_scope="local-synthetic-rehearsal" if config["target"] == "rehearsal" else "customer-controlled-diagnostic",
                      bucket_owner_enforced=config["expected_bucket_owner"] is not None)
        report["checks"][active] = "passed"
        active = "credentials"
        credentials = _credentials(os.environ if environment is None else environment)
        client = _client(config, credentials, timeout_seconds)
        report["checks"][active] = "passed"
        bucket = {"Bucket": config["bucket"]}
        if config["expected_bucket_owner"] is not None: bucket["ExpectedBucketOwner"] = config["expected_bucket_owner"]
        version = {**bucket, "Key": config["object_key"], "VersionId": config["version_id"]}
        active = "bucket_versioning"
        require(_success(client.get_bucket_versioning(**bucket)).get("Status") == "Enabled")
        report["checks"][active] = "passed"
        active = "bucket_lock"
        require(_success(client.get_object_lock_configuration(**bucket)).get("ObjectLockConfiguration", {}).get("ObjectLockEnabled") == "Enabled")
        report["checks"][active] = "passed"
        active = "object_metadata"
        metadata = _metadata(_success(client.head_object(**version)), config, datetime.now(timezone.utc))
        report["checks"][active] = "passed"
        active = "object_retention"
        retention = _retention(_success(client.get_object_retention(**version)).get("Retention"), config, datetime.now(timezone.utc))
        require(metadata == retention)
        report["checks"][active] = "passed"
        active = "version_content"
        response = client.get_object(**version)
        # Close a body even if the HTTP response metadata is unexpected.
        try: _success(response)
        except (ValueError, TypeError):
            if response.get("Body") is not None: response["Body"].close()
            raise
        _content(response, config, timeout_seconds)
        report["checks"][active] = "passed"
        active = "retention_recheck"
        final_metadata = _metadata(_success(client.head_object(**version)), config, datetime.now(timezone.utc))
        final_retention = _retention(_success(client.get_object_retention(**version)).get("Retention"), config, datetime.now(timezone.utc))
        require(metadata == final_metadata == final_retention)
        require(final_retention[1] > datetime.now(timezone.utc))
        report["checks"][active] = "passed"
        report.update(passed=True, retention_mode=retention[0].lower(), retention_until=retention[1].isoformat())
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, BotoCoreError, ClientError):
        report["checks"][active] = "failed"
        report["reason_code"] = "s3_retention_" + active + "_failed"
    finally:
        if client is not None: client.close()
    report["completed_at"] = datetime.now(timezone.utc).isoformat()
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读核验批准的S3对象版本、正文指纹和保留期限；不是发布批准")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--expected-config-hash", required=True)
    parser.add_argument("--timeout-seconds", type=int, choices=range(1, 31), default=8)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        require(args.output.is_absolute() and args.output.parent.resolve(strict=True) == args.output.parent)
        require(not args.output.exists() and not args.output.is_symlink() and args.output.parent.is_dir())
        config = load_configuration(args.config, args.expected_config_hash)
        report = probe(config, args.expected_config_hash, timeout_seconds=args.timeout_seconds)
        _write_new(args.output, report)
        print(json.dumps(report, ensure_ascii=False))
        return 0 if report["passed"] else 1
    except (OSError, ValueError, TypeError, RuntimeError):
        print(json.dumps({"purpose": "s3_retention_diagnostic", "passed": False, "release_authorized": False,
                          "reason_code": "s3_retention_configuration_or_output_invalid"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
