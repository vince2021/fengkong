"""Business-read-only API comparison; successful downloads append audit events.

Capture private identifiers and hashes before backup; verify them against an
operator-selected restored endpoint afterwards. Never POST, create business
records, start services, restore databases or infer the API's physical DB.
"""
from __future__ import annotations

import argparse
import base64
import binascii
from datetime import datetime, timezone
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import ssl
import time
from urllib.parse import urlencode

from scripts.smoke_running_workspace import _safe_target


VERSION = "restored-business-expectations-v1"
EVIDENCE_VERSION = "restored-business-expectations-v2"
REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
HASH = re.compile(r"[a-f0-9]{64}")
SELECTION = ("tenant_id", "client_id", "case_id", "rating_run_id", "facility_id", "decision_request_id")
FINGERPRINTS = ("approval", "rating", "facility", "decision", "document_metadata")
CHECKS = ("endpoint", "scope", "runtime", *FINGERPRINTS, "document_downloads", "business_recheck", "anonymous_denied")
EVIDENCE_FINGERPRINTS = ("credit_reports", "validation_issuances")
EVIDENCE_CHECKS = ("credit_reports", "report_downloads", "validation_issuances", "validation_attachment_downloads", "evidence_recheck")
EVIDENCE_SELECTION = ("credit_report_ids", "validation_issuance_ids")
MAX_EVIDENCE_SELECTION = 20
MAX_JSON = 4 * 1024 * 1024
MAX_DOCUMENT = 20 * 1024 * 1024
MAX_DOCUMENTS = 100
APPROVAL_FIELDS = ("case_id", "tenant_id", "counterparty_id", "decision_execution_id", "status", "current_stage", "row_version", "data", "timeline")
FACILITY_FIELDS = ("id", "tenant_id", "case_id", "counterparty_id", "approved_limit", "used_limit", "available_limit", "payment_term_days", "rating", "status", "row_version", "transactions")
DECISION_FIELDS = ("tenant_id", "client_id", "request_id", "counterparty_id", "status", "decision", "assets", "trace", "evidence", "approval_case_id")
DOCUMENT_FIELDS = ("id", "tenant_id", "counterparty_id", "case_id", "document_type", "sha256", "size_bytes", "review_status", "row_version")


def require(condition):
    if not condition:
        raise ValueError("restored_business_check_failed")


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _reference(value):
    return isinstance(value, str) and REFERENCE.fullmatch(value) is not None


def _selected_ids(values):
    require(isinstance(values, list) and len(values) <= MAX_EVIDENCE_SELECTION)
    require(all(_reference(value) for value in values) and len(set(values)) == len(values))
    return sorted(values)


def _object_version(value):
    require(value is None or isinstance(value, str) and 1 <= len(value) <= 1024
            and value != "null" and all(33 <= ord(c) <= 126 for c in value))
    return value


def _validate_documents(documents):
    require(isinstance(documents, list) and 1 <= len(documents) <= MAX_DOCUMENTS)
    ids = set()
    for item in documents:
        require(isinstance(item, dict) and set(item) == {"id", "sha256", "size_bytes"} and _reference(item["id"]))
        require(isinstance(item["sha256"], str) and HASH.fullmatch(item["sha256"]) and type(item["size_bytes"]) is int and 1 <= item["size_bytes"] <= MAX_DOCUMENT)
        require(item["id"] not in ids)
        ids.add(item["id"])


def validate_expectation(data, expected_hash, target):
    fields = {"config_version", "target", *SELECTION, "migration_head", "counterparty_id", "fingerprints", "documents"}
    require(isinstance(data, dict))
    extended = data.get("config_version") == EVIDENCE_VERSION
    require(set(data) == fields | ({"evidence_selection"} if extended else set())
            and data["config_version"] in (VERSION, EVIDENCE_VERSION))
    if extended:
        selected = data["evidence_selection"]
        require(isinstance(selected, dict) and set(selected) == set(EVIDENCE_SELECTION))
        require(all(_selected_ids(selected[key]) == selected[key] for key in EVIDENCE_SELECTION))
        require(any(selected.values()))
    require(target in ("rehearsal", "pilot", "production") and data["target"] == target)
    require(all(_reference(data[key]) for key in (*SELECTION, "migration_head", "counterparty_id")))
    require(isinstance(expected_hash, str) and HASH.fullmatch(expected_hash) and digest(data) == expected_hash)
    hashes = data["fingerprints"]
    require(isinstance(hashes, dict) and set(hashes) == set(FINGERPRINTS + (EVIDENCE_FINGERPRINTS if extended else ()))
            and all(isinstance(value, str) and HASH.fullmatch(value) for value in hashes.values()))
    _validate_documents(data["documents"])
    return json.loads(json.dumps(data))


def load_expectation(path, expected_hash, target):
    path = Path(path)
    require(path.is_absolute() and path.is_file() and not path.is_symlink() and path.stat().st_size <= 65536)
    with path.open("rb") as source:
        raw = source.read(65537)
    require(len(raw) <= 65536)
    return validate_expectation(json.loads(raw), expected_hash, target)


def _endpoint(base_url, target):
    require(isinstance(base_url, str) and base_url == base_url.strip() and not any(c in base_url for c in ("\\", "\x00", "\r", "\n")))
    endpoint = _safe_target(base_url)
    require(endpoint is not None and target in ("rehearsal", "pilot", "production"))
    scheme, host, _, path = endpoint
    require(not any(part in (".", "..") for part in path.split("/")))
    local = host == "localhost"
    try:
        address = ipaddress.ip_address(host)
        address = getattr(address, "ipv4_mapped", None) or address
        local = address.is_loopback or address.is_unspecified
    except ValueError:
        require(not re.fullmatch(r"[0-9.]+", host) and not host.startswith("0x"))
        local = local or host.endswith(".localhost")
    require(local if target == "rehearsal" else scheme == "https" and not local)
    return endpoint


def _fetch(endpoint, path, token, timeout, *, binary=False):
    """Same-origin GET only, no proxy/redirect; bounded JSON or streaming hash."""
    scheme, host, port, base = endpoint
    connection = (http.client.HTTPSConnection(host, port, timeout=timeout, context=ssl.create_default_context())
                  if scheme == "https" else http.client.HTTPConnection(host, port, timeout=timeout))
    try:
        headers = {"Accept": "application/octet-stream" if binary else "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        deadline = time.monotonic() + timeout
        connection.request("GET", base + path, headers=headers)
        response = connection.getresponse()
        observed_headers = {key.lower(): value for key, value in response.getheaders()}
        if response.status != 200:
            return response.status, observed_headers, None
        limit = MAX_DOCUMENT if binary else MAX_JSON
        count, fingerprint, content = 0, hashlib.sha256(), bytearray()
        while True:
            remaining = deadline - time.monotonic()
            require(remaining > 0)
            if connection.sock is not None:
                connection.sock.settimeout(remaining)
            block = response.read1(min(65536, limit + 1 - count))
            if not block:
                require(response.length is None or response.length == 0)
                break
            count += len(block)
            require(count <= limit)
            if binary:
                fingerprint.update(block)
            else:
                content.extend(block)
        value = (count, fingerprint.hexdigest()) if binary else json.loads(content)
        return response.status, observed_headers, value
    finally:
        connection.close()


def _pick(value, keys):
    require(isinstance(value, dict) and all(key in value for key in keys))
    return {key: value[key] for key in keys}


def _document_projection(documents):
    require(isinstance(documents, list) and 1 <= len(documents) <= MAX_DOCUMENTS)
    return sorted(({**_pick(item, DOCUMENT_FIELDS), "object_version_id": _object_version(item.get("object_version_id"))}
                   for item in documents), key=lambda item: item["id"])


def _report_metadata(get, report_id, selection, counterparty, rating, documents):
    value = get("/credit-reports/" + report_id)
    require(value["id"] == report_id and value["tenant_id"] == selection["tenant_id"]
            and value["case_id"] == selection["case_id"] and value["counterparty_id"] == counterparty)
    snapshot = value["snapshot"]
    require(digest(snapshot) == value["snapshot_hash"] and snapshot["case"]["case_id"] == selection["case_id"]
            and snapshot["case"]["counterparty_id"] == counterparty and snapshot["counterparty"]["id"] == counterparty)
    require(snapshot["model"]["rating_run_id"] == selection["rating_run_id"]
            and snapshot["model"]["input_hash"] == rating["input_hash"] and snapshot["model"]["result_hash"] == rating["result_hash"])
    _validate_documents([{"id": report_id, "sha256": value["pdf_sha256"], "size_bytes": value["size_bytes"]}])
    _object_version(value.get("object_version_id"))
    refs = snapshot["documents"]
    require(isinstance(refs, list) and len(refs) <= MAX_DOCUMENTS)
    by_id = {item["id"]: item for item in documents}
    require(len({item["id"] for item in refs}) == len(refs))
    for item in refs:
        current = by_id[item["id"]]
        require(item["sha256"] == current["sha256"]
                and item.get("object_version_id") == current.get("object_version_id"))
    return value


def _verify_issuance_signature(issuance, verification):
    """Check consistency locally; the supplied key is NOT an institutional trust anchor."""
    algorithm = issuance["signature_algorithm"]
    issued_at = datetime.fromisoformat(issuance["issued_at"])
    issued_at = issued_at.replace(tzinfo=timezone.utc) if issued_at.tzinfo is None else issued_at.astimezone(timezone.utc)
    body = {**_pick(issuance, ("id", "package_hash", "signature_algorithm", "issued_by", "issued_by_name",
                             "supersedes_issuance_id", "reissue_reason")), "issued_at": issued_at.isoformat()}
    if issuance.get("signing_key_id"):
        body["signing_key_id"] = issuance["signing_key_id"]
    require(all(verification[key] == issuance.get(key) for key in
                ("package_hash", "signature_algorithm", "signing_key_id", "public_key_fingerprint")))
    if algorithm == "SHA-256-CANONICAL-JSON":
        require(verification["signing_public_key"] is None and issuance.get("public_key_fingerprint") is None)
        require(isinstance(issuance["signature"], str) and hmac.compare_digest(digest(body), issuance["signature"]))
    else:
        require(algorithm == "ED25519-SHA256-CANONICAL-JSON")
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        try:
            raw = base64.b64decode(verification["signing_public_key"], validate=True)
            require(hashlib.sha256(raw).hexdigest() == issuance["public_key_fingerprint"])
            encoded = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
            Ed25519PublicKey.from_public_bytes(raw).verify(base64.b64decode(issuance["signature"], validate=True), encoded)
        except (InvalidSignature, binascii.Error) as exc:
            raise ValueError("restored_business_check_failed") from exc


def _issuance_metadata(get, issuance_id, tenant_id):
    path = "/model-governance/validation-issuances/" + issuance_id + "/offline-package"
    offline = get(path)
    require(offline["schema_version"] == "model-validation-offline-verification-v1")
    issuance, package, verification = offline["issuance"], offline["package"], offline["verification"]
    require(issuance["id"] == issuance_id and issuance["tenant_id"] == tenant_id and issuance["status"] == "active")
    require(issuance["revoked_at"] is None and issuance["replacement_issuance_id"] is None)
    require(all(issuance[key] is True for key in ("package_hash_valid", "signature_valid", "registry_valid", "trust_eligible")))
    require(all(verification[key] is True for key in ("package_hash_valid", "signature_valid", "registry_valid")))
    change_id = issuance["model_change_id"]
    require(_reference(change_id) and offline["issued_at"] == issuance["issued_at"])
    require(package["schema_version"] == "model-validation-issued-report-v1" and package["tenant_id"] == tenant_id
            and package["model_change"]["id"] == change_id and digest(package) == issuance["package_hash"])
    require(all(package["report"][key] == issuance[key] for key in ("report_hash", "evidence_binding_hash", "report_template_version")))
    require(package["independent_validation"]["status"] == "approved")
    _verify_issuance_signature(issuance, verification)
    frozen = package["attachments"]
    require(isinstance(frozen, list) and len(frozen) <= MAX_DOCUMENTS)
    if frozen:
        _validate_documents([{"id": item["attachment_id"], "sha256": item["sha256"], "size_bytes": item["size_bytes"]} for item in frozen])
    refs = package["independent_validation"].get("attachments") or []
    require(isinstance(refs, list) and len(refs) == len(frozen)
            and len({item["attachment_id"] for item in refs}) == len(refs))
    require({item["attachment_id"]: item["sha256"] for item in frozen} == {item["attachment_id"]: item["sha256"] for item in refs})
    current = get("/model-governance/changes/" + change_id + "/supervised-validation/attachments")
    require(isinstance(current, list) and len(current) <= MAX_DOCUMENTS)
    require(all(_reference(item["id"]) for item in current) and len({item["id"] for item in current}) == len(current))
    by_id = {item["id"]: item for item in current}
    selected = []
    for item in sorted(frozen, key=lambda row: row["attachment_id"]):
        record = by_id[item["attachment_id"]]
        require(record["tenant_id"] == tenant_id and record["model_change_id"] == change_id
                and record["status"] == "active" and record["scan_status"] == item["scan_status"] == "passed")
        require(all(record[key] == item[key] for key in ("name", "content_type", "sha256", "size_bytes")))
        require(_object_version(record.get("object_version_id")) == _object_version(item.get("object_version_id")))
        selected.append(record)
    return {"offline": offline, "attachments": selected}


def probe(base_url, *, token, selection=None, expectation=None, expected_hash=None, target="rehearsal", timeout_seconds=8,
          credit_report_ids=None, validation_issuance_ids=None):
    checks = dict.fromkeys(CHECKS, "not_run")
    report = {"purpose": "restored_business_diagnostic", "target": target if isinstance(target, str) and target in ("rehearsal", "pilot", "production") else "", "passed": False,
              "business_read_only": True, "download_audit_appends": True,
              "observed_at": datetime.now(timezone.utc).isoformat(), "checks": checks,
              "evidence_scope": "local-synthetic-rehearsal" if target == "rehearsal" else "customer-controlled-diagnostic",
              "mode": "verify" if expectation is not None else "capture", "comparison_passed": False,
              "database_identity_verified": False, "release_authorized": False}
    active = "endpoint"
    try:
        require(type(timeout_seconds) is int and 1 <= timeout_seconds <= 30)
        require(isinstance(token, str) and bool(token.strip()) and not any(char in token for char in ("\r", "\n", "\x00")))
        endpoint = _endpoint(base_url, target)
        evidence_selection = {"credit_report_ids": _selected_ids([] if credit_report_ids is None else credit_report_ids),
                              "validation_issuance_ids": _selected_ids([] if validation_issuance_ids is None else validation_issuance_ids)}
        if expectation is not None:
            require(credit_report_ids is None and validation_issuance_ids is None)
            expectation = validate_expectation(expectation, expected_hash, target)
            selection = {key: expectation[key] for key in SELECTION}
            evidence_selection = expectation.get("evidence_selection", evidence_selection)
            report["expectation_hash"] = expected_hash
        extended = any(evidence_selection.values())
        if extended:
            checks = dict.fromkeys((*CHECKS[:-1], *EVIDENCE_CHECKS, "anonymous_denied"), "not_run")
            report["checks"] = checks
        report["coverage"] = {"ordinary_documents": "selected_case", "credit_report_count": len(evidence_selection["credit_report_ids"]),
                              "validation_issuance_count": len(evidence_selection["validation_issuance_ids"]),
                              "institutional_key_trust_verified": False}
        require(isinstance(selection, dict) and set(selection) == set(SELECTION) and all(_reference(value) for value in selection.values()))
        checks[active] = "passed"

        def get(path):
            status, _, value = _fetch(endpoint, path, token, timeout_seconds)
            require(status == 200)
            return value

        active = "scope"
        principal = get("/auth/me")
        require(isinstance(principal, dict) and all(principal.get(key) == selection[key] for key in ("tenant_id", "client_id")))
        checks[active] = "passed"
        active = "runtime"
        runtime = get("/health/workspace")
        require(isinstance(runtime, dict) and isinstance(runtime.get("scope"), dict))
        require(runtime["status"] == "ready" and all(runtime["scope"].get(key) == selection[key] for key in ("tenant_id", "client_id")))
        database = runtime["database"]
        require(database["dialect"] == "postgresql" and database["at_head"] is True
                and isinstance(database["current_heads"], list) and len(database["current_heads"]) == 1)
        head = database["current_heads"][0]
        require(_reference(head))
        environment, auth = runtime["runtime"]["environment"], runtime["runtime"]["auth_mode"]
        require(environment == "development" if target == "rehearsal" else auth == "oidc" and environment in (("production",) if target == "production" else ("staging", "production")))
        if expectation is not None:
            require(head == expectation["migration_head"])
        checks[active] = "passed"
        observed = {"config_version": EVIDENCE_VERSION if extended else VERSION, "target": target, **selection, "migration_head": head, "fingerprints": {}}
        if extended:
            observed["evidence_selection"] = evidence_selection

        def record(key, value):
            observed["fingerprints"][key] = digest(value)
            if expectation is not None:
                require(observed["fingerprints"][key] == expectation["fingerprints"][key])
            checks[key] = "passed"

        active = "approval"
        case = get("/approval-cases/" + selection["case_id"])
        require(case["case_id"] == selection["case_id"] and case["tenant_id"] == selection["tenant_id"] and case["status"] == "已完成")
        counterparty = case["counterparty_id"]
        require(_reference(counterparty))
        observed["counterparty_id"] = counterparty
        if expectation is not None:
            require(counterparty == expectation["counterparty_id"])
        origin = case["data"]["_workflow"]["decision_origin"]
        require(origin["request_id"] == selection["decision_request_id"] and case["data"]["scoring"]["rating_run_id"] == selection["rating_run_id"])
        record(active, _pick(case, APPROVAL_FIELDS))
        active = "rating"
        rating = get("/ratings/runs/" + selection["rating_run_id"])
        require(rating["id"] == selection["rating_run_id"] and rating["case_id"] == selection["case_id"] and rating["tenant_id"] == selection["tenant_id"] and rating["counterparty_id"] == counterparty)
        require(digest(rating["result"]) == rating["result_hash"] and digest(rating["input"]) == rating["input_hash"] and digest(rating["asset_snapshot"]) == rating["assets_hash"])
        record(active, rating)
        active = "facility"
        facility_path = "/credit-facilities/" + selection["facility_id"]
        facility = get(facility_path)
        require(facility["id"] == selection["facility_id"] and facility["case_id"] == selection["case_id"] and facility["tenant_id"] == selection["tenant_id"] and facility["counterparty_id"] == counterparty)
        record(active, _pick(facility, FACILITY_FIELDS))
        active = "decision"
        decision = get("/decisions/" + selection["decision_request_id"])
        require(decision["request_id"] == selection["decision_request_id"] and decision["tenant_id"] == selection["tenant_id"] and decision["counterparty_id"] == counterparty)
        require(decision["approval_case_id"] == selection["case_id"] and decision["evidence"]["evidence_hash"] == origin["evidence_hash"])
        require(digest(decision["decision"]) == decision["evidence"]["result_hash"] and digest(decision["trace"]) == decision["evidence"]["trace_hash"])
        record(active, _pick(decision, DECISION_FIELDS))
        active = "document_metadata"
        documents = get("/documents?" + urlencode({"case_id": selection["case_id"]}))
        require(isinstance(documents, list) and 1 <= len(documents) <= MAX_DOCUMENTS)
        entries = []
        versions = {}
        for item in documents:
            require(item["case_id"] == selection["case_id"] and item["tenant_id"] == selection["tenant_id"] and item["counterparty_id"] == counterparty)
            entries.append(_pick(item, ("id", "sha256", "size_bytes")))
            versions[item["id"]] = _object_version(item.get("object_version_id"))
        observed["documents"] = sorted(entries, key=lambda item: item["id"])
        # Validate every metadata field before constructing download paths.
        _validate_documents(observed["documents"])
        record(active, _document_projection(documents))
        if expectation is not None:
            require(observed["documents"] == expectation["documents"])
        active = "document_downloads"
        for item in observed["documents"]:
            status, headers, content = _fetch(endpoint, "/documents/" + item["id"] + "/download", token, timeout_seconds, binary=True)
            require(status == 200 and content == (item["size_bytes"], item["sha256"]) and headers.get("x-content-sha256") == item["sha256"])
            require(headers.get("x-object-version-id") == versions[item["id"]])
        checks[active] = "passed"
        anonymous_paths = [facility_path, "/documents/" + observed["documents"][0]["id"] + "/download"]
        if extended:
            active = "credit_reports"
            reports = [_report_metadata(get, report_id, selection, counterparty, rating, documents)
                       for report_id in evidence_selection["credit_report_ids"]]
            record(active, reports)
            checks[active] = "passed" if reports else "not_selected"
            active = "report_downloads"
            for item in reports:
                path = "/credit-reports/" + item["id"] + "/download"
                status, headers, content = _fetch(endpoint, path, token, timeout_seconds, binary=True)
                require(status == 200 and content == (item["size_bytes"], item["pdf_sha256"]))
                require(headers.get("x-report-pdf-sha256") == item["pdf_sha256"]
                        and headers.get("x-report-snapshot-sha256") == item["snapshot_hash"]
                        and headers.get("x-object-version-id") == item.get("object_version_id"))
                anonymous_paths.append(path)
            checks[active] = "passed" if reports else "not_selected"
            active = "validation_issuances"
            issuances = [_issuance_metadata(get, issuance_id, selection["tenant_id"])
                         for issuance_id in evidence_selection["validation_issuance_ids"]]
            record(active, issuances)
            checks[active] = "passed" if issuances else "not_selected"
            active = "validation_attachment_downloads"
            attachments = {}
            for issued in issuances:
                for item in issued["attachments"]:
                    previous = attachments.get(item["id"])
                    require(previous is None or previous == item)
                    attachments[item["id"]] = item
            require(len(attachments) <= MAX_DOCUMENTS)
            for item in attachments.values():
                path = "/model-governance/supervised-validation/attachments/" + item["id"] + "/download"
                status, headers, content = _fetch(endpoint, path, token, timeout_seconds, binary=True)
                require(status == 200 and content == (item["size_bytes"], item["sha256"])
                        and headers.get("x-content-sha256") == item["sha256"]
                        and headers.get("x-object-version-id") == item.get("object_version_id"))
                anonymous_paths.append(path)
            checks[active] = "passed" if attachments else "not_selected"
            report["coverage"]["validation_attachment_count"] = len(attachments)
            active = "evidence_recheck"
            # Detect state changes observed across downloads. This is not an
            # atomic multi-request snapshot or a guarantee against later changes.
            require(digest([_report_metadata(get, item["id"], selection, counterparty, rating, documents) for item in reports])
                    == observed["fingerprints"]["credit_reports"])
            require(digest([_issuance_metadata(get, item["offline"]["issuance"]["id"], selection["tenant_id"]) for item in issuances])
                    == observed["fingerprints"]["validation_issuances"])
            checks[active] = "passed"
            for issuance_id in evidence_selection["validation_issuance_ids"]:
                anonymous_paths.append("/model-governance/validation-issuances/" + issuance_id + "/offline-package")
        active = "business_recheck"
        rechecked = {
            "approval": _pick(get("/approval-cases/" + selection["case_id"]), APPROVAL_FIELDS),
            "rating": get("/ratings/runs/" + selection["rating_run_id"]),
            "facility": _pick(get(facility_path), FACILITY_FIELDS),
            "decision": _pick(get("/decisions/" + selection["decision_request_id"]), DECISION_FIELDS),
            "document_metadata": _document_projection(get("/documents?" + urlencode({"case_id": selection["case_id"]}))),
        }
        require(all(digest(value) == observed["fingerprints"][key] for key, value in rechecked.items()))
        checks[active] = "passed"
        active = "anonymous_denied"
        for path in anonymous_paths:
            status, _, _ = _fetch(endpoint, path, "", timeout_seconds, binary=True)
            require(status == 401)
        checks[active] = "passed"
        report.update(passed=True, comparison_passed=expectation is not None,
                      expectation_hash=digest(observed), document_count=len(entries))
        return report, observed
    except (OSError, ValueError, TypeError, KeyError, IndexError, RecursionError, http.client.HTTPException):
        checks[active] = "failed"
        report["reason_code"] = "restored_business_" + active + "_failed"
        return report, None


def _write_new(path, value):
    path = Path(path)
    require(path.is_absolute() and not path.exists() and not path.is_symlink())
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        json.dump(value, output, ensure_ascii=False, indent=2, allow_nan=False)
        output.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description="采集源业务指纹或核对恢复API；业务只读、下载追加审计，不是发布证据或批准")
    parser.add_argument("mode", choices=("capture", "verify"))
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--target", choices=("rehearsal", "pilot", "production"), required=True)
    parser.add_argument("--token-env", default="RISK_PLATFORM_SMOKE_TOKEN")
    parser.add_argument("--expectation", type=Path, required=True, help="capture的新私有输出；verify的既有绝对路径")
    parser.add_argument("--expected-hash", help="verify必需，通过独立渠道确认的源expectation hash")
    parser.add_argument("--timeout-seconds", type=int, choices=range(1, 31), default=8)
    parser.add_argument("--output", type=Path, help="可选全新脱敏诊断文件，不上传为客户证据")
    for name in SELECTION:
        parser.add_argument("--" + name.replace("_", "-"))
    parser.add_argument("--credit-report-id", action="append", help="capture显式选取，可重复；需属于所选审批/评级")
    parser.add_argument("--validation-issuance-id", action="append", help="capture显式选取，可重复；核对本租户签发包及其附件")
    args = parser.parse_args(argv)
    try:
        require(re.fullmatch(r"[A-Z][A-Z0-9_]{0,127}", args.token_env) and args.token_env != "EVIDENCE_ED25519_PRIVATE_KEY")
        require(not args.output or args.output.resolve() != args.expectation.resolve())
        for output in ((args.expectation,) if args.mode == "capture" else ()) + ((args.output,) if args.output else ()):
            require(output.is_absolute() and output.parent.is_dir() and not output.exists() and not output.is_symlink())
        if args.mode == "verify":
            require(all(getattr(args, key) is None for key in SELECTION))
            require(args.credit_report_id is None and args.validation_issuance_id is None)
            expected = load_expectation(args.expectation, args.expected_hash, args.target)
            options = {"expectation": expected, "expected_hash": args.expected_hash}
        else:
            require(args.expected_hash is None)
            options = {"selection": {key: getattr(args, key) for key in SELECTION},
                       "credit_report_ids": args.credit_report_id, "validation_issuance_ids": args.validation_issuance_id}
        report, expectation = probe(args.base_url, token=os.environ.get(args.token_env, ""), target=args.target,
                                    timeout_seconds=args.timeout_seconds, **options)
        if args.mode == "capture" and report["passed"]:
            _write_new(args.expectation, expectation)
        if args.output:
            _write_new(args.output, report)
        print(json.dumps(report, ensure_ascii=False))
        return 0 if report["passed"] else 1
    except (OSError, ValueError, TypeError, RuntimeError):
        print(json.dumps({"purpose": "restored_business_diagnostic", "passed": False, "reason_code": "restored_business_configuration_or_output_invalid", "release_authorized": False}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
