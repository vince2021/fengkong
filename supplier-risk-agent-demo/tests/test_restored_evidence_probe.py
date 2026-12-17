"""Selected report/issuance recovery checks, with no customer approval claims."""
from copy import deepcopy
from datetime import datetime, timezone
import base64
import hashlib
import json

import pytest

from scripts import restored_business_probe as probe
from scripts.validate_customer_evidence import validate_customer_payload
from scripts.verify_release_artifact_safety import verify_artifacts
from tests.test_restored_business_probe import BASE, TOKEN, api  # noqa: F401


@pytest.fixture
def evidence_api(api, monkeypatch):
    selection, payloads, state, calls = api
    rating = payloads["/ratings/runs/rating-a"]
    document = payloads["/documents?case_id=case-a"][0]
    pdf = b"%PDF-synthetic-credit-report"
    attachment = b"%PDF-synthetic-independent-validation"
    snapshot = {"case": {"case_id": "case-a", "counterparty_id": "cp-a"}, "counterparty": {"id": "cp-a"},
                "model": {"rating_run_id": "rating-a", "input_hash": rating["input_hash"], "result_hash": rating["result_hash"]},
                "documents": [{"id": "document-a", "sha256": document["sha256"]}]}
    report = {"id": "report-a", "tenant_id": "tenant-a", "case_id": "case-a", "counterparty_id": "cp-a",
              "snapshot": snapshot, "snapshot_hash": probe.digest(snapshot), "pdf_sha256": hashlib.sha256(pdf).hexdigest(),
              "size_bytes": len(pdf), "object_version_id": "private-report-version"}
    current = {"id": "attachment-a", "tenant_id": "tenant-a", "model_change_id": "change-a", "name": "私有验证附件.pdf",
               "content_type": "application/pdf", "size_bytes": len(attachment), "sha256": hashlib.sha256(attachment).hexdigest(),
               "status": "active", "scan_status": "passed", "object_version_id": "private-attachment-version", "row_version": 2}
    package = {"schema_version": "model-validation-issued-report-v1", "tenant_id": "tenant-a", "model_change": {"id": "change-a"},
               "report": {"report_hash": "a" * 64, "evidence_binding_hash": "b" * 64, "report_template_version": "synthetic-v1"},
               "independent_validation": {"status": "approved", "attachments": [{"attachment_id": "attachment-a", "sha256": current["sha256"]}]},
               "attachments": [{"attachment_id": "attachment-a", **{key: current[key] for key in
                                ("name", "content_type", "size_bytes", "sha256", "scan_status", "object_version_id")}}]}
    issuance = {"id": "issuance-a", "tenant_id": "tenant-a", "model_change_id": "change-a", **package["report"],
                "package_hash": probe.digest(package), "signature_algorithm": "SHA-256-CANONICAL-JSON", "signing_key_id": None,
                "public_key_fingerprint": None, "issued_by": "synthetic-validator", "issued_by_name": "合成验证人",
                "issued_at": "2026-10-27T01:02:03", "supersedes_issuance_id": None, "reissue_reason": None,
                "status": "active", "revoked_at": None, "replacement_issuance_id": None,
                "package_hash_valid": True, "signature_valid": True, "registry_valid": True, "trust_eligible": True, "row_version": 1}
    verification = {**{key: issuance[key] for key in ("package_hash", "signature_algorithm", "signing_key_id", "public_key_fingerprint",
                                                    "package_hash_valid", "signature_valid", "registry_valid")}, "signing_public_key": None}
    offline = {"schema_version": "model-validation-offline-verification-v1", "issued_at": issuance["issued_at"],
               "issuance": issuance, "package": package, "verification": verification}
    payloads.update({"/credit-reports/report-a": report,
                     "/model-governance/validation-issuances/issuance-a/offline-package": offline,
                     "/model-governance/changes/change-a/supervised-validation/attachments": [current]})
    report_path = "/credit-reports/report-a/download"
    attachment_path = "/model-governance/supervised-validation/attachments/attachment-a/download"
    files = {
        report_path: [200, {"x-report-pdf-sha256": report["pdf_sha256"], "x-report-snapshot-sha256": report["snapshot_hash"],
                            "x-object-version-id": report["object_version_id"]}, (len(pdf), report["pdf_sha256"])],
        attachment_path: [200, {"x-content-sha256": current["sha256"], "x-object-version-id": current["object_version_id"]},
                          (len(attachment), current["sha256"])],
    }
    original = probe._fetch
    extension = {"report": report, "offline": offline, "current": current, "files": files, "on_download": None, "anonymous_path": None}
    def fetch(endpoint, path, token, timeout, *, binary=False):
        if path not in files and path not in ("/credit-reports/report-a", "/model-governance/validation-issuances/issuance-a/offline-package",
                                              "/model-governance/changes/change-a/supervised-validation/attachments"):
            return original(endpoint, path, token, timeout, binary=binary)
        calls.append((path, token, binary))
        if not token:
            return (200 if path == extension["anonymous_path"] else 401), {}, None
        assert token == TOKEN
        if binary:
            if extension["on_download"]:
                extension["on_download"](path)
            return deepcopy(files[path])
        return 200, {}, deepcopy(payloads[path])
    monkeypatch.setattr(probe, "_fetch", fetch)
    _resign(extension)
    return api, extension


def _resign(extension, ed25519=False):
    offline = extension["offline"]
    issuance, verification = offline["issuance"], offline["verification"]
    issuance["package_hash"] = verification["package_hash"] = probe.digest(offline["package"])
    if ed25519:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        key = Ed25519PrivateKey.generate()
        raw = key.public_key().public_bytes_raw()
        verification["signing_public_key"] = base64.b64encode(raw).decode()
        issuance["public_key_fingerprint"] = verification["public_key_fingerprint"] = hashlib.sha256(raw).hexdigest()
        issuance["signature_algorithm"] = verification["signature_algorithm"] = "ED25519-SHA256-CANONICAL-JSON"
        issuance["signing_key_id"] = verification["signing_key_id"] = "synthetic-ed25519"
    body = {key: issuance[key] for key in ("id", "package_hash", "signature_algorithm", "issued_by", "issued_by_name",
                                         "supersedes_issuance_id", "reissue_reason")}
    moment = datetime.fromisoformat(issuance["issued_at"])
    body["issued_at"] = (moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)).isoformat()
    if issuance["signing_key_id"]:
        body["signing_key_id"] = issuance["signing_key_id"]
    if ed25519:
        issuance["signature"] = base64.b64encode(key.sign(json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())).decode()
    else:
        issuance["signature"] = probe.digest(body)


def capture(evidence_api, **options):
    return probe.probe(BASE, token=TOKEN, selection=evidence_api[0][0],
                       **({"credit_report_ids": ["report-a"], "validation_issuance_ids": ["issuance-a"]} | options))


@pytest.mark.parametrize("conflict", [False, True])
def test_shared_attachment_requires_consistent_metadata(evidence_api, monkeypatch, conflict):
    original = probe._issuance_metadata

    def issuance(get, issuance_id, tenant_id):
        value = original(get, "issuance-a", tenant_id)
        if issuance_id == "issuance-b":
            value["offline"]["issuance"]["id"] = issuance_id
            if conflict:
                value["attachments"][0]["sha256"] = "0" * 64
        return value

    monkeypatch.setattr(probe, "_issuance_metadata", issuance)
    result, expected = capture(evidence_api, validation_issuance_ids=["issuance-a", "issuance-b"])
    assert result["passed"] is not conflict
    if conflict:
        assert expected is None
        assert result["checks"]["validation_attachment_downloads"] == "failed"
        assert not any(path.endswith("/attachments/attachment-a/download") for path, _, _ in evidence_api[0][3])
    else:
        assert result["coverage"]["validation_attachment_count"] == 1


@pytest.mark.parametrize("ed25519", [False, True])
def test_selected_evidence_capture_restore_privacy_and_independent_signature(evidence_api, tmp_path, ed25519):
    if ed25519:
        _resign(evidence_api[1], ed25519=True)
    result, expected = capture(evidence_api)
    assert result["passed"], result
    assert all(status == "passed" for status in result["checks"].values())
    assert expected["config_version"] == probe.EVIDENCE_VERSION
    assert probe.validate_expectation(expected, result["expectation_hash"], "rehearsal") == expected
    restored, same = probe.probe(BASE, token=TOKEN, expectation=expected, expected_hash=result["expectation_hash"])
    assert restored["passed"] and same == expected
    assert restored["coverage"] == {"ordinary_documents": "selected_case", "credit_report_count": 1,
        "validation_issuance_count": 1, "validation_attachment_count": 1, "institutional_key_trust_verified": False}
    assert not restored["release_authorized"]
    raw = json.dumps(restored)
    for private in (TOKEN, "report-a", "issuance-a", "change-a", "attachment-a", "private-report-version", "私有验证附件", "signing_public_key"):
        assert private not in raw
    path = tmp_path / "diagnostic.json"
    path.write_text(raw)
    assert verify_artifacts({"diagnostic": path})["status"] == "passed"
    assert validate_customer_payload("backup", restored) and validate_customer_payload("workspace", restored)


@pytest.mark.parametrize("mutation,stage", [
    ("report-tenant", "credit_reports"), ("report-case", "credit_reports"), ("snapshot", "credit_reports"),
    ("snapshot-rating", "credit_reports"), ("snapshot-input", "credit_reports"), ("snapshot-document", "credit_reports"),
    ("report-version-metadata", "credit_reports"), ("report-missing", "report_downloads"),
    ("report-hash", "report_downloads"), ("report-size", "report_downloads"), ("report-version", "report_downloads"),
    ("snapshot-header", "report_downloads"), ("issuance-tenant", "validation_issuances"),
    ("issuance-revoked", "validation_issuances"), ("issuance-replaced", "validation_issuances"),
    ("package-change", "validation_issuances"), ("package-hash", "validation_issuances"),
    ("package-report", "validation_issuances"), ("signature", "validation_issuances"),
    ("signature-algorithm", "validation_issuances"), ("verification-flag", "validation_issuances"),
    ("attachment-tenant", "validation_issuances"), ("attachment-change", "validation_issuances"),
    ("attachment-revoked", "validation_issuances"), ("attachment-scan", "validation_issuances"),
    ("attachment-version", "validation_issuances"), ("attachment-content", "validation_issuances"),
    ("attachment-duplicate", "validation_issuances"), ("attachment-reference", "validation_issuances"),
    ("attachment-missing", "validation_attachment_downloads"), ("attachment-body", "validation_attachment_downloads"),
    ("attachment-header", "validation_attachment_downloads"), ("attachment-version-header", "validation_attachment_downloads"),
    ("anonymous-report", "anonymous_denied"), ("anonymous-issuance", "anonymous_denied"), ("anonymous-attachment", "anonymous_denied"),
])
def test_evidence_failures_block_without_leaking_business(evidence_api, mutation, stage):
    _, ext = evidence_api
    report, offline, current = ext["report"], ext["offline"], ext["current"]
    issuance, package = offline["issuance"], offline["package"]
    report_file, attachment_file = list(ext["files"].values())
    if mutation == "report-tenant": report["tenant_id"] = "wrong-tenant"
    elif mutation == "report-case": report["case_id"] = "other-case"
    elif mutation == "snapshot": report["snapshot"]["case"]["case_id"] = "other-case"
    elif mutation in ("snapshot-rating", "snapshot-input", "snapshot-document"):
        if mutation == "snapshot-rating": report["snapshot"]["model"]["rating_run_id"] = "other-rating"
        elif mutation == "snapshot-input": report["snapshot"]["model"]["input_hash"] = "0" * 64
        else: report["snapshot"]["documents"][0]["sha256"] = "0" * 64
        report["snapshot_hash"] = probe.digest(report["snapshot"])
    elif mutation == "report-version-metadata": report["object_version_id"] = "null"
    elif mutation == "report-missing": report_file[0] = 409
    elif mutation == "report-hash": report_file[2] = (report_file[2][0], "0" * 64)
    elif mutation == "report-size": report_file[2] = (report_file[2][0] + 1, report_file[2][1])
    elif mutation == "report-version": report_file[1]["x-object-version-id"] = "wrong-version"
    elif mutation == "snapshot-header": report_file[1].pop("x-report-snapshot-sha256")
    elif mutation == "issuance-tenant": issuance["tenant_id"] = "wrong-tenant"
    elif mutation == "issuance-revoked": issuance["status"] = "revoked"
    elif mutation == "issuance-replaced": issuance["replacement_issuance_id"] = "other-issuance"
    elif mutation == "package-change": package["model_change"]["id"] = "other-change"; _resign(ext)
    elif mutation == "package-hash": package["changed"] = True
    elif mutation == "package-report": package["report"]["report_hash"] = "0" * 64; _resign(ext)
    elif mutation == "signature": issuance["signature"] = "0" * 64
    elif mutation == "signature-algorithm": issuance["signature_algorithm"] = "unknown"
    elif mutation == "verification-flag": offline["verification"]["registry_valid"] = False
    elif mutation == "attachment-tenant": current["tenant_id"] = "wrong-tenant"
    elif mutation == "attachment-change": current["model_change_id"] = "other-change"
    elif mutation == "attachment-revoked": current["status"] = "revoked"
    elif mutation == "attachment-scan": current["scan_status"] = "rejected"
    elif mutation == "attachment-version": current["object_version_id"] = "new-version"
    elif mutation == "attachment-content": current["sha256"] = "0" * 64
    elif mutation == "attachment-duplicate": package["attachments"] *= 2; _resign(ext)
    elif mutation == "attachment-reference": package["independent_validation"]["attachments"][0]["attachment_id"] = "other-attachment"; _resign(ext)
    elif mutation == "attachment-missing": attachment_file[0] = 410
    elif mutation == "attachment-body": attachment_file[2] = (attachment_file[2][0], "0" * 64)
    elif mutation == "attachment-header": attachment_file[1].pop("x-content-sha256")
    elif mutation == "attachment-version-header": attachment_file[1]["x-object-version-id"] = "new-version"
    elif mutation == "anonymous-report": ext["anonymous_path"] = next(iter(ext["files"]))
    elif mutation == "anonymous-attachment": ext["anonymous_path"] = list(ext["files"])[1]
    elif mutation == "anonymous-issuance": ext["anonymous_path"] = "/model-governance/validation-issuances/issuance-a/offline-package"
    result, expected = capture(evidence_api)
    assert not result["passed"] and expected is None and result["checks"][stage] == "failed", result
    assert result["reason_code"] == "restored_business_" + stage + "_failed"
    keys = list(result["checks"])
    assert all(result["checks"][key] == "not_run" for key in keys[keys.index(stage) + 1:])
    assert "wrong-tenant" not in json.dumps(result) and TOKEN not in json.dumps(result)


@pytest.mark.parametrize("field", ["signature", "signing_public_key", "public_key_fingerprint"])
def test_ed25519_independent_verification_does_not_trust_server_flags(evidence_api, field):
    ext = evidence_api[1]
    _resign(ext, ed25519=True)
    if field == "signature": ext["offline"]["issuance"][field] = base64.b64encode(bytes(64)).decode()
    elif field == "signing_public_key": ext["offline"]["verification"][field] = "invalid-base64"
    else:
        ext["offline"]["issuance"][field] = ext["offline"]["verification"][field] = "0" * 64
    report, _ = capture(evidence_api)
    assert report["checks"]["validation_issuances"] == "failed"


@pytest.mark.parametrize("mutation", ["report", "revoked-issuance", "revoked-attachment", "rejected-scan", "version"])
def test_download_interval_state_change_is_caught_by_metadata_recheck(evidence_api, mutation):
    ext = evidence_api[1]
    def mutate(path):
        if not path.startswith("/model-governance/supervised-validation/attachments/"):
            return
        if mutation == "report": ext["report"]["changed_after_download"] = True
        elif mutation == "revoked-issuance": ext["offline"]["issuance"]["status"] = "revoked"
        elif mutation == "revoked-attachment": ext["current"]["status"] = "revoked"
        elif mutation == "rejected-scan": ext["current"]["scan_status"] = "rejected"
        else: ext["current"]["object_version_id"] = "later-version"
    ext["on_download"] = mutate
    report, expected = capture(evidence_api)
    assert not report["passed"] and expected is None and report["checks"]["evidence_recheck"] == "failed"
    assert report["checks"]["validation_attachment_downloads"] == "passed"


@pytest.mark.parametrize("mutation,stage", [("report", "credit_reports"), ("issuance", "validation_issuances"), ("attachment", "validation_issuances")])
def test_restore_rejects_valid_but_different_frozen_evidence(evidence_api, mutation, stage):
    first, expected = capture(evidence_api)
    ext = evidence_api[1]
    if mutation == "report": ext["report"]["changed"] = True
    elif mutation == "issuance":
        ext["offline"]["package"]["changed"] = True
        _resign(ext)
    else: ext["current"]["row_version"] += 1
    result, _ = probe.probe(BASE, token=TOKEN, expectation=expected, expected_hash=first["expectation_hash"])
    assert not result["passed"] and result["checks"][stage] == "failed"


@pytest.mark.parametrize("values", [["../report"], ["report-a", "report-a"], ["report-a"] * 21, "report-a", [None]])
def test_invalid_selection_never_reaches_network(evidence_api, values):
    calls = evidence_api[0][3]
    report, expected = capture(evidence_api, credit_report_ids=values)
    assert not report["passed"] and expected is None and not calls


def test_empty_package_has_explicit_zero_attachment_coverage(evidence_api):
    ext = evidence_api[1]
    ext["offline"]["package"]["attachments"] = []
    ext["offline"]["package"]["independent_validation"]["attachments"] = []
    _resign(ext)
    report, _ = capture(evidence_api, credit_report_ids=[])
    assert report["passed"] and report["coverage"]["validation_attachment_count"] == 0
    assert report["checks"]["validation_attachment_downloads"] == "not_selected"
    assert report["checks"]["report_downloads"] == "not_selected"


def test_legacy_unversioned_files_are_checked_without_invented_binding(evidence_api):
    ext = evidence_api[1]
    ext["report"]["object_version_id"] = ext["current"]["object_version_id"] = None
    ext["offline"]["package"]["attachments"][0].pop("object_version_id")
    for _, headers, _ in ext["files"].values(): headers.pop("x-object-version-id")
    _resign(ext)
    report, _ = capture(evidence_api)
    assert report["passed"]


def test_cli_selected_capture_then_verify_cannot_replace_selection(evidence_api, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("RISK_PLATFORM_SMOKE_TOKEN", TOKEN)
    path = tmp_path / "private-expectation.json"
    common = ["--base-url", BASE, "--target", "rehearsal", "--expectation", str(path)]
    command = ["capture", *common, "--credit-report-id", "report-a", "--validation-issuance-id", "issuance-a"]
    for key, value in evidence_api[0][0].items(): command.extend(["--" + key.replace("_", "-"), value])
    assert probe.main(command) == 0
    result = json.loads(capsys.readouterr().out)
    verify = ["verify", *common, "--expected-hash", result["expectation_hash"]]
    assert probe.main(verify) == 0
    assert path.stat().st_mode & 0o777 == 0o600
    evidence_api[0][3].clear()
    assert probe.main([*verify, "--credit-report-id", "replacement"]) == 2
    assert not evidence_api[0][3]
