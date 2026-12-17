"""Synthetic API fixtures verify read-only comparison and failure boundaries."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import http.client
import io
import json
from pathlib import Path

import pytest

from scripts import restored_business_probe as probe
from scripts.validate_customer_evidence import validate_customer_payload
from scripts.verify_release_artifact_safety import verify_artifacts


BASE = "http://127.0.0.1:5811/api/v1"
TOKEN = "private-restricted-token"


@pytest.fixture
def api(monkeypatch):
    selection = dict(zip(probe.SELECTION, ("tenant-a", "console", "case-a", "rating-a", "facility-a", "decision-a")))
    contents = b"%PDF-synthetic-private-document"
    file_hash = hashlib.sha256(contents).hexdigest()
    origin = {"request_id": "decision-a", "evidence_hash": "a" * 64}
    rating = {"id": "rating-a", "tenant_id": "tenant-a", "counterparty_id": "cp-a", "case_id": "case-a",
              "input": {"value": 5}, "result": {"rating": "AA"}, "asset_snapshot": {"model_version": 1}}
    for field, value in (("input_hash", "input"), ("result_hash", "result"), ("assets_hash", "asset_snapshot")):
        rating[field] = probe.digest(rating[value])
    decision = {"tenant_id": "tenant-a", "client_id": "console", "request_id": "decision-a", "counterparty_id": "cp-a",
                "status": "completed", "decision": {"ok": True}, "assets": {"model": "version-a"},
                "trace": {"private-business-trace": True}, "approval_case_id": "case-a"}
    decision["evidence"] = {"evidence_hash": "a" * 64, "result_hash": probe.digest(decision["decision"]), "trace_hash": probe.digest(decision["trace"])}
    payloads = {
        "/auth/me": {"tenant_id": "tenant-a", "client_id": "console"},
        "/health/workspace": {"status": "ready", "scope": {"tenant_id": "tenant-a", "client_id": "console"},
                              "database": {"dialect": "postgresql", "at_head": True, "current_heads": ["20261011_0123"]},
                              "runtime": {"environment": "development", "auth_mode": "dev"}},
        "/approval-cases/case-a": {"case_id": "case-a", "tenant_id": "tenant-a", "counterparty_id": "cp-a",
                                   "decision_execution_id": "execution-a", "status": "已完成", "current_stage": "completed", "row_version": 10,
                                   "data": {"_workflow": {"decision_origin": origin}, "scoring": {"rating_run_id": "rating-a"}, "private-company": "business-detail"}, "timeline": []},
        "/ratings/runs/rating-a": rating,
        "/credit-facilities/facility-a": {"id": "facility-a", "tenant_id": "tenant-a", "case_id": "case-a", "counterparty_id": "cp-a",
                                         "approved_limit": 1000, "used_limit": 100, "available_limit": 900, "payment_term_days": 30,
                                         "rating": "AA", "status": "active", "row_version": 3, "transactions": [{"id": "transaction-a", "amount": 100}]},
        "/decisions/decision-a": decision,
        "/documents?case_id=case-a": [{"id": "document-a", "tenant_id": "tenant-a", "case_id": "case-a", "counterparty_id": "cp-a",
                                        "document_type": "合成资料", "sha256": file_hash, "size_bytes": len(contents), "review_status": "verified", "row_version": 2}],
    }
    state = {"status": 200, "file": (len(contents), file_hash), "headers": {"x-content-sha256": file_hash}, "anonymous": 401}
    calls = []
    def fetch(endpoint, path, token, timeout, *, binary=False):
        assert endpoint == ("http", "127.0.0.1", 5811, "/api/v1")
        calls.append((path, token, binary))
        if not token:
            return state["anonymous"], {}, None
        assert token == TOKEN
        if binary:
            assert path == "/documents/document-a/download"
            return state["status"], state["headers"], state["file"]
        return 200, {}, deepcopy(payloads[path])
    monkeypatch.setattr(probe, "_fetch", fetch)
    return selection, payloads, state, calls


def _capture(api):
    return probe.probe(BASE, token=TOKEN, selection=api[0])


@pytest.mark.parametrize("binary", [False, True])
@pytest.mark.parametrize("declared_length,truncated", [(2, False), (12, True)])
def test_fetch_rejects_truncated_content_length(monkeypatch, binary, declared_length, truncated):
    wire = f"HTTP/1.1 200 OK\r\nContent-Length: {declared_length}\r\n\r\n{{}}".encode()
    class FakeSocket:
        def makefile(self, mode): return io.BytesIO(wire)
    class Connection:
        sock = None
        def __init__(self, *args, **kwargs): pass
        def request(self, *args, **kwargs): pass
        def getresponse(self):
            response = http.client.HTTPResponse(FakeSocket())
            response.begin()
            return response
        def close(self): pass
    monkeypatch.setattr("http.client.HTTPConnection", Connection)
    if truncated:
        with pytest.raises(ValueError, match="restored_business_check_failed"):
            probe._fetch(("http", "localhost", 80, "/api/v1"), "/example", TOKEN, 8, binary=binary)
    else:
        status, _, value = probe._fetch(("http", "localhost", 80, "/api/v1"), "/example", TOKEN, 8, binary=binary)
        assert status == 200
        assert value == ((2, hashlib.sha256(b"{}").hexdigest()) if binary else {})


def test_capture_then_verify_matches_business_without_exposing_details(api, tmp_path):
    report, expected = _capture(api)
    assert report["passed"] and expected
    assert report["mode"] == "capture" and report["comparison_passed"] is False
    assert report["database_identity_verified"] is False
    assert set(expected["fingerprints"]) == set(probe.FINGERPRINTS)
    assert all(value == "passed" for value in report["checks"].values())
    result, observed = probe.probe(BASE, token=TOKEN, expectation=expected, expected_hash=report["expectation_hash"])
    assert result["passed"] and observed == expected and result["business_read_only"]
    assert result["mode"] == "verify" and result["comparison_passed"] is True
    assert result["database_identity_verified"] is False
    assert result["download_audit_appends"] and "read_only" not in result
    assert result["release_authorized"] is False
    assert api[3][-2:] == [("/credit-facilities/facility-a", "", True), ("/documents/document-a/download", "", True)]
    assert len(api[3]) == 30
    raw = json.dumps(result)
    for private in (TOKEN, "case-a", "cp-a", "business-detail", "private-business-trace", "1000", "5811"):
        assert private not in raw
    assert "business-detail" not in json.dumps(expected) and "private-business-trace" not in json.dumps(expected)
    path = tmp_path / "diagnostic.json"
    path.write_text(raw)
    assert verify_artifacts({"diagnostic": path})["status"] == "passed"
    # An API diagnostic is deliberately not one of the accepted customer schemas.
    assert validate_customer_payload("backup", result)
    assert validate_customer_payload("workspace", result)


@pytest.mark.parametrize("path,field", [
    ("/approval-cases/case-a", "row_version"),
    ("/ratings/runs/rating-a", "result_hash"),
    ("/credit-facilities/facility-a", "used_limit"),
    ("/decisions/decision-a", "status"),
    ("/documents?case_id=case-a", "review_status"),
])
def test_business_recheck_blocks_changes_during_download(api, monkeypatch, path, field):
    original = probe._fetch

    def fetch(endpoint, request_path, token, timeout, *, binary=False):
        result = original(endpoint, request_path, token, timeout, binary=binary)
        if token and request_path == "/documents/document-a/download":
            value = api[1][path]
            if isinstance(value, list):
                value = value[0]
            value[field] = "changed-private-value"
        return result

    monkeypatch.setattr(probe, "_fetch", fetch)
    result, expected = _capture(api)
    assert not result["passed"] and expected is None
    assert result["checks"]["document_downloads"] == "passed"
    assert result["checks"]["business_recheck"] == "failed"
    assert result["checks"]["anonymous_denied"] == "not_run"
    assert "changed-private-value" not in json.dumps(result)


def test_failed_comparison_is_not_reported_as_passed(api):
    report, expected = _capture(api)
    api[1]["/credit-facilities/facility-a"]["approved_limit"] += 1
    result, observed = probe.probe(BASE, token=TOKEN, expectation=expected, expected_hash=report["expectation_hash"])
    assert not result["passed"] and observed is None
    assert result["mode"] == "verify" and result["comparison_passed"] is False
    assert result["database_identity_verified"] is False


@pytest.mark.parametrize("heads", ["x", {"x": "head"}, [], ["first", "second"]])
def test_runtime_migration_heads_must_be_a_single_item_list(api, heads):
    api[1]["/health/workspace"]["database"]["current_heads"] = heads
    result, expected = _capture(api)
    assert not result["passed"] and expected is None
    assert result["checks"]["runtime"] == "failed"


def test_restored_document_version_is_fingerprinted_and_header_must_match(api):
    selection, payloads, state, _ = api
    document = payloads["/documents?case_id=case-a"][0]
    document["object_version_id"] = "private-original-version"
    state["headers"]["x-object-version-id"] = "private-original-version"
    report, expected = _capture(api)
    assert report["passed"]
    state["headers"]["x-object-version-id"] = "other-version"
    denied, _ = probe.probe(BASE, token=TOKEN, expectation=expected, expected_hash=report["expectation_hash"])
    assert denied["checks"]["document_downloads"] == "failed"
    document["object_version_id"] = "other-version"
    changed, _ = probe.probe(BASE, token=TOKEN, expectation=expected, expected_hash=report["expectation_hash"])
    assert changed["checks"]["document_metadata"] == "failed"


@pytest.mark.parametrize("mutation,stage", [
    ("tenant", "scope"), ("client", "scope"), ("sqlite", "runtime"), ("head", "runtime"),
    ("incomplete", "approval"), ("wrong-decision", "approval"), ("rating-hash", "rating"),
    ("facility-case", "facility"), ("decision-origin", "decision"), ("decision-trace", "decision"),
    ("document-tenant", "document_metadata"), ("document-path", "document_metadata"),
    ("duplicate-documents", "document_metadata"), ("empty-documents", "document_metadata"),
    ("missing-file", "document_downloads"), ("corrupt-file", "document_downloads"),
    ("wrong-size", "document_downloads"), ("wrong-hash", "document_downloads"),
    ("missing-header", "document_downloads"), ("anonymous-access", "anonymous_denied"),
])
def test_capture_blocks_broken_links_integrity_and_downloads(api, mutation, stage):
    _, payloads, state, _ = api
    if mutation == "tenant": payloads["/auth/me"]["tenant_id"] = "other-tenant"
    elif mutation == "client": payloads["/auth/me"]["client_id"] = "other-client"
    elif mutation == "sqlite": payloads["/health/workspace"]["database"]["dialect"] = "sqlite"
    elif mutation == "head": payloads["/health/workspace"]["database"]["at_head"] = False
    elif mutation == "incomplete": payloads["/approval-cases/case-a"]["status"] = "处理中"
    elif mutation == "wrong-decision": payloads["/approval-cases/case-a"]["data"]["_workflow"]["decision_origin"]["request_id"] = "other-request"
    elif mutation == "rating-hash": payloads["/ratings/runs/rating-a"]["result"]["rating"] = "BB"
    elif mutation == "facility-case": payloads["/credit-facilities/facility-a"]["case_id"] = "other-case"
    elif mutation == "decision-origin": payloads["/decisions/decision-a"]["evidence"]["evidence_hash"] = "b" * 64
    elif mutation == "decision-trace": payloads["/decisions/decision-a"]["trace"]["changed"] = True
    elif mutation == "document-tenant": payloads["/documents?case_id=case-a"][0]["tenant_id"] = "other-tenant"
    elif mutation == "document-path": payloads["/documents?case_id=case-a"][0]["id"] = "../outside"
    elif mutation == "duplicate-documents": payloads["/documents?case_id=case-a"] *= 2
    elif mutation == "empty-documents": payloads["/documents?case_id=case-a"] = []
    elif mutation == "missing-file": state["status"] = 404
    elif mutation == "corrupt-file": state["status"] = 409
    elif mutation == "wrong-size": state["file"] = (state["file"][0] + 1, state["file"][1])
    elif mutation == "wrong-hash": state["file"] = (state["file"][0], "0" * 64)
    elif mutation == "missing-header": state["headers"] = {}
    elif mutation == "anonymous-access": state["anonymous"] = 200
    result, expected = _capture(api)
    assert not result["passed"] and expected is None and result["checks"][stage] == "failed"
    assert result["reason_code"] == "restored_business_" + stage + "_failed"
    keys = list(result["checks"])
    assert all(result["checks"][key] == "not_run" for key in keys[keys.index(stage) + 1:])
    assert TOKEN not in json.dumps(result) and "other-tenant" not in json.dumps(result)


@pytest.mark.parametrize("change,stage", [("amount", "facility"), ("term", "facility"), ("transactions", "facility"),
                                         ("approval", "approval"), ("rating", "rating"), ("document-review", "document_metadata")])
def test_restore_must_match_original_business_even_when_new_values_are_valid(api, change, stage):
    original, expected = _capture(api)
    assert original["passed"]
    payloads = api[1]
    if change == "amount": payloads["/credit-facilities/facility-a"]["approved_limit"] += 100
    elif change == "term": payloads["/credit-facilities/facility-a"]["payment_term_days"] = 60
    elif change == "transactions": payloads["/credit-facilities/facility-a"]["transactions"].append({"id": "new-tx", "amount": 1})
    elif change == "approval": payloads["/approval-cases/case-a"]["data"]["private-company"] = "different-business-detail"
    elif change == "rating":
        rating = payloads["/ratings/runs/rating-a"]
        rating["result"]["rating"] = "BB"
        rating["result_hash"] = probe.digest(rating["result"])
    elif change == "document-review": payloads["/documents?case_id=case-a"][0]["review_status"] = "pending_review"
    result, _ = probe.probe(BASE, token=TOKEN, expectation=expected, expected_hash=original["expectation_hash"])
    assert not result["passed"] and result["checks"][stage] == "failed"


@pytest.mark.parametrize("url,target", [("http://customer.example/api/v1", "pilot"), (BASE, "production"),
                                         ("https://customer.example/api/v1", "rehearsal"),
                                         ("https://127.0.0.1/api/v1", "pilot"), ("https://0x7f000001/api/v1", "pilot"),
                                         (BASE + "?token=private-value", "rehearsal"), ("https://user:private-value@example.com/api/v1", "pilot")])
def test_unsafe_target_never_receives_credentials(api, url, target):
    result, expected = probe.probe(url, token=TOKEN, selection=api[0], target=target)
    assert not result["passed"] and expected is None and not api[3]
    assert "private-value" not in json.dumps(result)


def test_modified_or_relabelled_source_expectation_is_rejected_before_network(api):
    original, expected = _capture(api)
    api[3].clear()
    expected["facility_id"] = "replaced-facility"
    result, _ = probe.probe(BASE, token=TOKEN, expectation=expected, expected_hash=original["expectation_hash"])
    assert not result["passed"] and not api[3]
    with pytest.raises(ValueError): probe.validate_expectation(expected, probe.digest(expected), "production")


def test_cli_capture_private_file_then_verify_and_preserve_old_outputs(api, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("RISK_PLATFORM_SMOKE_TOKEN", TOKEN)
    expected_file, summary = tmp_path / "expected.json", tmp_path / "summary.json"
    arguments = ["--base-url", BASE, "--target", "rehearsal", "--expectation", str(expected_file)]
    capture = ["capture", *arguments]
    for key, value in api[0].items(): capture.extend(["--" + key.replace("_", "-"), value])
    assert probe.main(capture) == 0
    result = json.loads(capsys.readouterr().out)
    assert expected_file.stat().st_mode & 0o777 == 0o600
    verify = ["verify", *arguments, "--expected-hash", result["expectation_hash"], "--output", str(summary)]
    assert probe.main(verify) == 0
    assert summary.stat().st_mode & 0o777 == 0o600
    old_expected, old_summary, count = expected_file.read_bytes(), summary.read_bytes(), len(api[3])
    assert probe.main(capture) == 2 and probe.main(verify) == 2
    assert len(api[3]) == count
    assert expected_file.read_bytes() == old_expected and summary.read_bytes() == old_summary
    raw = capsys.readouterr().out
    assert TOKEN not in raw and str(tmp_path) not in raw


@pytest.mark.parametrize("failure", ["wrong-hash", "symlink", "oversize", "signing-key", "same-output"])
def test_cli_invalid_private_input_never_contacts_endpoint(api, tmp_path, monkeypatch, failure):
    report, expected = _capture(api)
    path = tmp_path / "expected.json"
    path.write_text(json.dumps(expected))
    arguments = ["verify", "--base-url", BASE, "--target", "rehearsal", "--expectation", str(path), "--expected-hash", report["expectation_hash"]]
    if failure == "wrong-hash": arguments[-1] = "0" * 64
    elif failure == "symlink":
        link = tmp_path / "link.json"
        link.symlink_to(path)
        arguments[arguments.index(str(path))] = str(link)
    elif failure == "oversize": path.write_bytes(b"x" * 65537)
    elif failure == "signing-key": arguments.extend(["--token-env", "EVIDENCE_ED25519_PRIVATE_KEY"])
    elif failure == "same-output": arguments.extend(["--output", str(path)])
    monkeypatch.setenv("RISK_PLATFORM_SMOKE_TOKEN", TOKEN)
    api[3].clear()
    assert probe.main(arguments) == 2 and not api[3]


def test_transport_only_gets_and_does_not_follow_redirects(monkeypatch):
    calls = []
    class Response:
        status = 302
        def getheaders(self): return [("Location", "https://private-other-origin.example")]
        def read1(self, _): pytest.fail("redirect body should not be consumed")
    class Connection:
        def __init__(self, *args, **kwargs): self.sock = None
        def request(self, method, path, headers): calls.append((method, path, headers))
        def getresponse(self): return Response()
        def close(self): pass
    monkeypatch.setattr(probe.http.client, "HTTPConnection", Connection)
    status, _, body = probe._fetch(("http", "127.0.0.1", 5811, "/api/v1"), "/auth/me", TOKEN, 8)
    assert status == 302 and body is None
    assert len(calls) == 1 and calls[0][0] == "GET" and calls[0][1] == "/api/v1/auth/me"


@pytest.mark.parametrize("target,environment", [("pilot", "staging"), ("production", "production")])
def test_customer_target_checks_actual_oidc_environment_and_keeps_scope(api, monkeypatch, target, environment):
    original_fetch = probe._fetch
    def customer_fetch(endpoint, *args, **kwargs):
        assert endpoint == ("https", "restored.example", 443, "/api/v1")
        return original_fetch(("http", "127.0.0.1", 5811, "/api/v1"), *args, **kwargs)
    monkeypatch.setattr(probe, "_fetch", customer_fetch)
    runtime = api[1]["/health/workspace"]["runtime"]
    runtime.update(environment=environment, auth_mode="oidc")
    report, expected = probe.probe("https://restored.example/api/v1", token=TOKEN, selection=api[0], target=target)
    assert report["passed"] and expected["target"] == target
    assert report["evidence_scope"] == "customer-controlled-diagnostic" and not report["release_authorized"]
    runtime["auth_mode"] = "dev"
    result, _ = probe.probe("https://restored.example/api/v1", token=TOKEN, expectation=expected, expected_hash=report["expectation_hash"], target=target)
    assert not result["passed"] and result["checks"]["runtime"] == "failed"


@pytest.mark.parametrize("binary", [False, True])
def test_transport_rejects_oversize_json_and_document_streams(monkeypatch, binary):
    closed = []
    class Response:
        status = 200
        def getheaders(self): return []
        def read1(self, count): return b"x" * count
    class Connection:
        def __init__(self, *args, **kwargs): self.sock = None
        def request(self, method, path, headers): assert method == "GET"
        def getresponse(self): return Response()
        def close(self): closed.append(True)
    monkeypatch.setattr(probe.http.client, "HTTPConnection", Connection)
    monkeypatch.setattr(probe, "MAX_DOCUMENT" if binary else "MAX_JSON", 8)
    with pytest.raises(ValueError): probe._fetch(("http", "127.0.0.1", 5811, "/api/v1"), "/bounded", TOKEN, 8, binary=binary)
    assert closed == [True]


def test_transport_failure_never_copies_exception_or_partial_business_data(api, monkeypatch):
    def fail(*args, **kwargs): raise OSError("private-token-and-customer-body")
    monkeypatch.setattr(probe, "_fetch", fail)
    report, expected = _capture(api)
    assert not report["passed"] and report["checks"]["scope"] == "failed" and expected is None
    assert "private-token" not in json.dumps(report) and "customer-body" not in json.dumps(report)


@pytest.mark.parametrize("invalid_scope", [None, [], "private-customer-response"])
def test_malformed_runtime_scope_fails_without_traceback_or_leaking_response(api, invalid_scope):
    api[1]["/health/workspace"]["scope"] = invalid_scope
    report, expected = _capture(api)
    assert not report["passed"] and expected is None
    assert report["checks"]["runtime"] == "failed"
    assert report["reason_code"] == "restored_business_runtime_failed"
    assert all(report["checks"][key] == "not_run" for key in (*probe.FINGERPRINTS, "document_downloads", "anonymous_denied"))
    assert "private-customer-response" not in json.dumps(report)
