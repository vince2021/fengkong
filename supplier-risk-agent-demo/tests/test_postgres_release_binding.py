"""Original CI-envelope binding contracts, using explicitly synthetic signatures."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import json

import pytest

from scripts.evidence_envelope import build_envelope
from scripts.postgres_release_binding import POSTGRES_EVIDENCE_FILE, verify_postgres_binding
from scripts import pilot_readiness
from scripts.customer_review_handoff import verify_handoff
from scripts.customer_pilot_release import assemble_release
from scripts.pilot_release_gate import verify_archive_manifest, verify_bundle_report
from scripts.release_bundle_archive import build_archive_manifest, json_hash
from tests.test_customer_review_handoff import _inputs, _prepare
from tests.test_verify_release_bundle import _bundle_inputs

NOW = datetime(2026, 10, 5, 12, tzinfo=timezone.utc)


@pytest.fixture
def records(tmp_path, monkeypatch):
    inputs = _inputs(tmp_path, monkeypatch, "pilot")
    return inputs, json.loads(inputs["readiness"].read_text()), json.loads(inputs["scope"]["trust_directory"].read_text())


def verify(records):
    inputs, report, directory = records
    return verify_postgres_binding(report, inputs["evidence"], now=NOW, trusted_directory=directory)


def resign(inputs, envelope):
    return build_envelope(envelope["payload"], **envelope["provenance"],
        signing_private_key=inputs["options"]["signing_private_key"], signing_key_id="intake-test-key")


def test_signed_original_is_frozen_byte_for_byte_and_rechecked_after_download(records):
    inputs, report, directory = records
    path = inputs["evidence"] / POSTGRES_EVIDENCE_FILE
    envelope = json.loads(path.read_text())
    assert verify(records) == (json_hash(envelope), None)
    prepared = _prepare(inputs)
    downloaded = inputs["output"] / "evidence" / POSTGRES_EVIDENCE_FILE
    assert downloaded.read_bytes() == path.read_bytes()
    assert "evidence/" + POSTGRES_EVIDENCE_FILE in prepared["files"]
    assert verify_handoff(inputs["output"], expected_handoff_hash=prepared["handoff_hash"], now=NOW, **inputs["scope"]) == prepared


@pytest.mark.parametrize("mutation,expected", [
    ("missing", "postgres_binding_file_missing_or_unsafe"),
    ("symlink", "postgres_binding_file_missing_or_unsafe"),
    ("directory", "postgres_binding_file_missing_or_unsafe"),
    ("json", "postgres_binding_envelope_invalid"),
    ("utf8", "postgres_binding_envelope_invalid"),
    ("oversize", "postgres_binding_file_invalid"),
    ("unsigned", "postgres_binding_envelope_invalid"),
    ("tampered_payload", "postgres_binding_envelope_invalid"),
    ("tampered_signature", "postgres_binding_envelope_invalid"),
    ("other_commit", "postgres_execution_commit_mismatch"),
    ("missing_scenario", "postgres_execution_required_scenario_missing"),
    ("different_run", "postgres_binding_observed_mismatch"),
])
def test_original_envelope_must_be_real_complete_and_bound(records, tmp_path, mutation, expected):
    inputs, report, directory = records
    path = inputs["evidence"] / POSTGRES_EVIDENCE_FILE
    envelope = json.loads(path.read_text())
    if mutation == "missing": path.unlink()
    elif mutation == "symlink":
        outside = tmp_path / "outside.json"
        path.rename(outside)
        path.symlink_to(outside)
    elif mutation == "directory": path.unlink(); path.mkdir()
    elif mutation == "json": path.write_text("not-json")
    elif mutation == "utf8": path.write_bytes(b"\xff")
    elif mutation == "oversize": path.write_bytes(b" " * (2 * 1024 * 1024 + 1))
    else:
        if mutation == "unsigned": envelope.pop("signature")
        elif mutation == "tampered_payload": envelope["payload"]["summary"]["passed"] = 1
        elif mutation == "tampered_signature": envelope["signature"]["value"] = "bad-signature"
        elif mutation == "other_commit": envelope["provenance"]["commit_sha"] = "b" * 40; envelope = resign(inputs, envelope)
        elif mutation == "missing_scenario":
            envelope["payload"]["cases"].pop()
            for key in ("passed", "collected"): envelope["payload"]["summary"][key] -= 1
            envelope = resign(inputs, envelope)
        elif mutation == "different_run":
            envelope["payload"]["execution_context"]["run_id"] = "00000000-0000-4000-8000-000000000001"
            envelope = resign(inputs, envelope)
        path.write_text(json.dumps(envelope))
    assert verify(records) == (None, expected)


@pytest.mark.parametrize("mutation", ["context", "summary", "scope_claim", "scope_missing", "signature_claim", "source_claim", "missing_projection", "extra_projection"])
def test_readiness_claims_are_compared_with_verified_original(records, mutation):
    inputs, report, _ = records
    item = next(row for row in report["checks"] if row["key"] == "postgres_business")
    if mutation == "context": item["observed"]["execution_context"]["run_id"] = "00000000-0000-4000-8000-000000000001"
    elif mutation == "summary": item["observed"]["summary"]["collected"] += 1
    elif mutation == "scope_claim":
        coverage = item["observed"]["scenario_coverage"]
        coverage[next(iter(coverage))] += 1
    elif mutation == "scope_missing": item["observed"].pop("scenario_coverage")
    elif mutation == "signature_claim": item["provenance"]["signature"]["public_key_fingerprint"] = "b" * 64
    elif mutation == "source_claim": item["provenance"]["source"] = "claimed-runner"
    elif mutation == "missing_projection": item.pop("observed")
    else: item["observed"]["extra"] = "must-not-project"
    digest, error = verify(records)
    assert digest is None
    assert error == ("postgres_binding_provenance_mismatch" if mutation in {"signature_claim", "source_claim"} else "postgres_binding_observed_mismatch")


def test_changed_file_during_validation_is_not_hash_bound_as_the_original(records, monkeypatch):
    inputs, _, _ = records
    path = inputs["evidence"] / POSTGRES_EVIDENCE_FILE
    original = pilot_readiness._load_envelope
    observed = []
    def load(*args, **kwargs):
        observed.append(kwargs["encoded"])
        result = original(*args, **kwargs)
        path.write_bytes(path.read_bytes() + b"\n")
        return result
    monkeypatch.setattr(pilot_readiness, "_load_envelope", load)
    assert verify(records) == (None, "postgres_binding_file_changed")
    assert observed


def test_handoff_rejects_forged_trust_claims_against_original_signature(records):
    inputs, report, _ = records
    envelope_path = inputs["evidence"] / POSTGRES_EVIDENCE_FILE
    envelope = json.loads(envelope_path.read_text())
    envelope.pop("signature")
    envelope_path.write_text(json.dumps(envelope))
    with pytest.raises(ValueError, match="postgres_binding_envelope_invalid"):
        _prepare(inputs)
    assert not inputs["output"].exists()


def test_bundle_and_archive_bind_exact_original_envelope_hash(tmp_path):
    evidence, readiness, ready_path, preflight, manifest = _bundle_inputs(tmp_path)
    bundle_path, archive_path = tmp_path / "bundle.json", tmp_path / "archive.json"
    result = assemble_release(target="pilot", readiness_report_path=ready_path, preflight_report_path=preflight,
        evidence_dir=evidence, intake_manifest_path=manifest, bundle_output_path=bundle_path,
        archive_output_path=archive_path, release_id="synthetic-441", now=NOW)
    assert result["status"] == "passed"
    bundle, archive = json.loads(bundle_path.read_text()), json.loads(archive_path.read_text())
    expected = json_hash(json.loads((evidence / POSTGRES_EVIDENCE_FILE).read_text()))
    assert bundle["artifacts"]["postgres_business_envelope_hash"] == expected
    assert next(item for item in archive["artifacts"] if item["kind"] == "postgres-business")["content_hash"] == expected
    assert verify_archive_manifest(archive, bundle, readiness, target="pilot", now=NOW) == (True, [])
    for mutation in ("missing", "changed"):
        altered = copy.deepcopy(archive)
        if mutation == "missing": altered["artifacts"] = [item for item in altered["artifacts"] if item["kind"] != "postgres-business"]
        else: next(item for item in altered["artifacts"] if item["kind"] == "postgres-business")["content_hash"] = "b" * 64
        altered["archive_hash"] = json_hash({key: value for key, value in altered.items() if key != "archive_hash"})
        passed, failures = verify_archive_manifest(altered, bundle, readiness, target="pilot", now=NOW)
        assert not passed and any("postgres-business" in failure for failure in failures)
    with pytest.raises(ValueError, match="postgres-business"):
        build_archive_manifest(release_id="missing-441", target="pilot", bundle_path=bundle_path, readiness_path=ready_path, now=NOW)
    (evidence / POSTGRES_EVIDENCE_FILE).write_text(json.dumps({"substituted": True}))
    with pytest.raises(ValueError, match="postgres-business"):
        build_archive_manifest(release_id="changed-441", target="pilot", bundle_path=bundle_path, readiness_path=ready_path,
            artifact_paths={"postgres-business": evidence / POSTGRES_EVIDENCE_FILE}, now=NOW)
    altered_bundle = copy.deepcopy(bundle)
    altered_bundle["artifacts"].pop("postgres_business_envelope_hash")
    altered_bundle["verification_hash"] = json_hash({key: value for key, value in altered_bundle.items() if key != "verification_hash"})
    passed, failures = verify_bundle_report(altered_bundle, readiness, target="pilot", now=NOW)
    assert not passed and any("postgres_business_envelope_hash" in failure for failure in failures)


def test_reconciliation_requires_and_rechecks_original_envelope(tmp_path):
    from scripts.reconcile_release_evidence import reconcile_release_evidence
    from scripts.verify_release_bundle import build_bundle_verification
    evidence, _, ready_path, preflight, manifest = _bundle_inputs(tmp_path)
    bundle = build_bundle_verification(target="pilot", readiness_report_path=ready_path,
        preflight_report_path=preflight, evidence_dir=evidence, intake_manifest_path=manifest, now=NOW)
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(json.dumps(bundle))
    arguments = dict(target="pilot", bundle_path=bundle_path, readiness_path=ready_path,
        preflight_path=preflight, intake_manifest_path=manifest, now=NOW)
    missing = reconcile_release_evidence(**arguments)
    assert missing["status"] == "blocked"
    assert any("postgres-business" in failure for failure in missing["failures"])
    valid = reconcile_release_evidence(**arguments, evidence_dir=evidence)
    assert valid["status"] == "passed", valid["failures"]
    assert valid["artifacts"]["postgres-business"]["match"] is True
    path = evidence / POSTGRES_EVIDENCE_FILE
    envelope = json.loads(path.read_text())
    envelope["payload"]["execution_context"]["run_id"] = "00000000-0000-4000-8000-000000000001"
    path.write_text(json.dumps(envelope))
    altered = reconcile_release_evidence(**arguments, evidence_dir=evidence)
    assert altered["status"] == "blocked"
    assert "postgres_binding_envelope_invalid" in altered["failures"]
    assert altered["artifacts"]["postgres-business"]["match"] is False


def test_self_signed_original_cannot_inherit_readiness_trust_stamp(records):
    from tests.test_intake_customer_evidence import _trusted_directory
    inputs, _, _ = records
    path = inputs["evidence"] / POSTGRES_EVIDENCE_FILE
    envelope = json.loads(path.read_text())
    private, _ = _trusted_directory()
    replacement = build_envelope(envelope["payload"], **envelope["provenance"],
        signing_private_key=private, signing_key_id="intake-test-key")
    path.write_text(json.dumps(replacement))
    assert verify(records) == (None, "postgres_binding_envelope_invalid")


def test_separate_ci_directory_is_frozen_without_modifying_customer_inputs(records, tmp_path):
    from scripts.customer_review_handoff import prepare_handoff
    inputs, report, directory = records
    source = inputs["evidence"] / POSTGRES_EVIDENCE_FILE
    ci = tmp_path / "ci-evidence"
    ci.mkdir()
    raw = ci / POSTGRES_EVIDENCE_FILE
    source.rename(raw)
    original_customer = {path.name: path.read_bytes() for path in inputs["evidence"].iterdir()}
    assert verify(records) == (None, "postgres_binding_file_missing_or_unsafe")
    expected, error = verify_postgres_binding(report, inputs["evidence"], now=NOW,
        trusted_directory=directory, postgres_evidence_path=raw)
    assert error is None and expected == json_hash(json.loads(raw.read_text()))
    result = prepare_handoff(output_dir=inputs["output"], readiness_report=inputs["readiness"],
        preflight_report=inputs["preflight"], evidence_dir=inputs["evidence"], postgres_evidence_path=raw, now=NOW, **inputs["scope"])
    assert (inputs["output"] / "evidence" / POSTGRES_EVIDENCE_FILE).read_bytes() == raw.read_bytes()
    assert {path.name: path.read_bytes() for path in inputs["evidence"].iterdir()} == original_customer
    assert verify_handoff(inputs["output"], expected_handoff_hash=result["handoff_hash"], now=NOW, **inputs["scope"]) == result


def test_separate_ci_directory_flows_through_bundle_archive_and_reconciliation(tmp_path):
    from scripts.reconcile_release_evidence import reconcile_release_evidence
    evidence, _, ready_path, preflight, manifest = _bundle_inputs(tmp_path)
    ci = tmp_path / "ci-evidence"
    ci.mkdir()
    raw = ci / POSTGRES_EVIDENCE_FILE
    (evidence / POSTGRES_EVIDENCE_FILE).rename(raw)
    bundle, archive = tmp_path / "bundle.json", tmp_path / "archive.json"
    original_customer = {path.name: path.read_bytes() for path in evidence.iterdir()}
    result = assemble_release(target="pilot", readiness_report_path=ready_path, preflight_report_path=preflight,
        evidence_dir=evidence, intake_manifest_path=manifest, postgres_evidence_path=raw, bundle_output_path=bundle,
        archive_output_path=archive, archive_artifacts={"preflight": preflight, "intake-manifest": manifest},
        release_id="split-441", now=NOW)
    assert result["status"] == "passed", result
    reconciled = reconcile_release_evidence(target="pilot", bundle_path=bundle, readiness_path=ready_path,
        preflight_path=preflight, intake_manifest_path=manifest, archive_path=archive,
        evidence_dir=evidence, postgres_evidence_path=raw, now=NOW)
    assert reconciled["status"] == "passed", reconciled["failures"]
    assert reconciled["artifacts"]["postgres-business"]["match"] is True
    assert {path.name: path.read_bytes() for path in evidence.iterdir()} == original_customer
