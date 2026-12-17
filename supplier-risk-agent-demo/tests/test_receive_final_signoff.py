from __future__ import annotations

import copy
import json

import pytest

from scripts import receive_final_signoff as signoff_module
from scripts.receive_final_signoff import ACCEPTANCE_FILE, SIGNATURE_FILE, receive_final_signoff
from scripts.customer_pilot_acceptance import build_acceptance, json_hash
from scripts.evidence_envelope import build_envelope
from scripts.final_release_acceptance import verify_final_acceptance
from scripts.resume_customer_release import resume_release
from scripts.pilot_release_gate import main as gate_main
from test_customer_review_handoff import IDENTITY
from test_final_release_acceptance import final_inputs, signed_inputs, NOW
from test_receive_customer_artifact import FakeClient
from test_resume_customer_release import _setup, _add_acceptance, _source


@pytest.fixture
def source(final_inputs, tmp_path):
    envelope, directory = signed_inputs(final_inputs)
    client = FakeClient({ACCEPTANCE_FILE: json.dumps(final_inputs["acceptance"]), SIGNATURE_FILE: json.dumps(envelope)})
    client.request.update(artifact_name="customer-final-signoff", release_batch_id="run-123")
    client.artifact.update(name="customer-final-signoff", created_at=NOW.isoformat())
    client.run.update(run_started_at="2026-10-05T11:00:00Z", updated_at=NOW.isoformat())
    client.repack()
    trust_path = tmp_path / "trust.json"
    trust_path.write_text(json.dumps(directory))
    options = {"repository": "customer/platform", "workflow_id": 42, "commit_sha": "a" * 40,
               "tenant_id": "tenant-a", "target": "pilot", "release_batch_id": "run-123",
               "trust_directory_path": trust_path, "expected_trust_directory_hash": directory["directory_hash"],
               "client": client, "now": NOW}
    return client, tmp_path / "received", options


def test_conflicting_trust_status_blocks_before_artifact_lookup(source):
    client, output, options = source
    path = options["trust_directory_path"]
    raw = path.read_text()
    assert '"status": "active"' in raw
    path.write_text(raw.replace('"status":', '"status": "revoked", "status":'))
    with pytest.raises(ValueError, match="final_signoff_trust_directory_invalid"):
        receive_final_signoff(client.request, output, **options)
    assert client.calls == []
    assert not output.exists()


def test_revoked_alias_blocks_signoff_before_lookup_even_with_matching_pin(source):
    from backend.evidence_signing_trust import directory_hash

    client, output, options = source
    path = options["trust_directory_path"]
    directory = json.loads(path.read_text())
    directory["keys"].append(dict(directory["keys"][0], key_id="old-alias",
                                  status="revoked", revocation_reference="receipt"))
    directory["directory_hash"] = directory_hash(directory)
    options["expected_trust_directory_hash"] = directory["directory_hash"]
    path.write_text(json.dumps(directory))
    with pytest.raises(ValueError, match="final_signoff_trust_directory_invalid"):
        receive_final_signoff(client.request, output, **options)
    assert client.calls == []
    assert not output.exists()


def test_signed_final_signoff_received_without_release_authorization(source):
    client, output, options = source
    result = receive_final_signoff(client.request, output, **options)
    assert result["status"] == "received"
    assert result["final_release_verified"] is False
    assert result["identity_verified"] is False
    assert result["release_authorized"] is False
    assert result["artifact_created_at"] == NOW.isoformat()
    assert result["accepted_at"] == json.loads(client.files[ACCEPTANCE_FILE])["accepted_at"]
    assert result["signed_at"] == NOW.isoformat()
    assert (output / ACCEPTANCE_FILE).read_bytes() == client.files[ACCEPTANCE_FILE].encode()


def _conflicting_decision(raw):
    assert raw.count('"decision":') == 1
    return raw.replace('"decision":', '"decision": "rejected", "decision":')


@pytest.mark.parametrize("name", [ACCEPTANCE_FILE, SIGNATURE_FILE])
def test_conflicting_decision_blocks_even_with_matching_transport_digest(source, name):
    client, output, options = source
    client.files[name] = _conflicting_decision(client.files[name])
    client.repack()
    with pytest.raises(ValueError, match="final_signoff_json_invalid"):
        receive_final_signoff(client.request, output, **options)
    assert not output.exists()
    assert not list(output.parent.glob(".final-signoff-*"))


def test_signoff_publication_failure_leaves_no_partial_directory(source, monkeypatch):
    client, output, options = source
    def fail(stage, target):
        assert (stage / "reception-summary.json").is_file()
        raise OSError("synthetic publish failure")
    monkeypatch.setattr(signoff_module, "_publish_directory_exclusive", fail)
    with pytest.raises(OSError):
        receive_final_signoff(client.request, output, **options)
    assert not output.exists()


@pytest.mark.parametrize("mutation", ["workflow", "digest", "prefix", "extra", "signature", "trust", "batch"])
def test_signoff_invalid_transport_or_signature_never_publishes(source, mutation):
    client, output, options = source
    if mutation == "workflow":
        client.run["workflow_id"] = 99
    elif mutation == "digest":
        client.data += b"tamper"
    elif mutation == "prefix":
        client.files = {"customer-final-signoff/" + key: value for key, value in client.files.items()}
        client.repack()
    elif mutation == "extra":
        client.files["unknown.json"] = "{}"
        client.repack()
    elif mutation == "signature":
        value = json.loads(client.files[SIGNATURE_FILE])
        value["signature"]["value"] = "invalid"
        client.files[SIGNATURE_FILE] = json.dumps(value)
        client.repack()
    elif mutation == "trust":
        options["expected_trust_directory_hash"] = "0" * 64
    else:
        options["release_batch_id"] = "different-batch"
    with pytest.raises(ValueError):
        receive_final_signoff(copy.deepcopy(client.request), output, **options)
    assert not output.exists()
    assert not list(output.parent.glob(".final-signoff-*"))


def test_signed_after_artifact_creation_is_blocked(source):
    client, output, options = source
    client.artifact["created_at"] = "2026-10-05T11:59:59Z"
    with pytest.raises(ValueError, match="final_signoff_after_artifact_creation"):
        receive_final_signoff(client.request, output, **options)
    assert not output.exists()
    assert not list(output.parent.glob(".final-signoff-*"))


def test_synthetic_production_resume_then_received_signed_final_signoff(tmp_path, monkeypatch, capsys):
    inputs, _, reviewer, receipt, options = _setup(tmp_path, monkeypatch, "production", execution=True, runtime=True)
    _add_acceptance(inputs, reviewer, receipt, target="production")
    result = resume_release(**options)
    assert result["status"] == "passed", result
    root = options["output_dir"]
    readiness = json.loads((root / "handoff/pilot-readiness.json").read_text())
    bundle = json.loads((root / "release-bundle-verification.json").read_text())
    archive = json.loads((root / "release-archive-manifest.json").read_text())
    reconciliation = json.loads((root / "release-evidence-reconciliation.json").read_text())
    acceptance = build_acceptance(
        target="production", release_id="release-226", release_batch_id="batch-225", tenant_id="tenant-a",
        decision="accepted", operator_id="synthetic-operator", approver_id="synthetic-approver",
        rationale="Synthetic final signoff for production contract testing.", accepted_at=NOW.isoformat(),
        deployment_identity=IDENTITY, artifact_hashes={"readiness": json_hash(readiness), "bundle-verification": json_hash(bundle),
            "release-archive": json_hash(archive), "reconciliation": json_hash(reconciliation)})
    envelope = build_envelope(acceptance, source="synthetic-customer", commit_sha=IDENTITY["commit_sha"],
                              tenant_id="tenant-a", release_batch_id="batch-225", generated_at=NOW.isoformat(),
                              signing_private_key=inputs["options"]["signing_private_key"], signing_key_id="intake-test-key")
    client = _source({ACCEPTANCE_FILE: json.dumps(acceptance), SIGNATURE_FILE: json.dumps(envelope)}, 301, 302, 30, "customer-final-signoff")
    client.artifact["created_at"] = NOW.isoformat()
    output = tmp_path / "final-signoff"
    summary = receive_final_signoff(client.request, output, repository="customer/platform", workflow_id=30,
                                    commit_sha=IDENTITY["commit_sha"], tenant_id="tenant-a", target="production",
                                    release_batch_id="batch-225", trust_directory_path=inputs["scope"]["trust_directory"],
                                    expected_trust_directory_hash=inputs["scope"]["expected_trust_directory_hash"], client=client, now=NOW)
    directory = json.loads(inputs["scope"]["trust_directory"].read_text())
    passed, failures = verify_final_acceptance(readiness=readiness, bundle=bundle, archive=archive, reconciliation=reconciliation,
                                                acceptance=json.loads((output / ACCEPTANCE_FILE).read_text()), target="production", tenant_id="tenant-a",
                                                signature_envelope=json.loads((output / SIGNATURE_FILE).read_text()), trusted_directory=directory,
                                                require_trusted_signature=True, now=NOW)
    assert passed, failures
    assert summary["release_authorized"] is False and summary["identity_verified"] is False
    trust_path = inputs["scope"]["trust_directory"]
    trust_hash = inputs["scope"]["expected_trust_directory_hash"]
    args = ["--report", str(root / "handoff/pilot-readiness.json"), "--target", "production", "--tenant-id", "tenant-a",
            "--trusted-key-directory", str(trust_path), "--expected-trust-directory-hash", trust_hash,
            "--review-receipt", str(root / "review/release-review.json"), "--bundle-verification", str(root / "release-bundle-verification.json"),
            "--archive-manifest", str(root / "release-archive-manifest.json"), "--require-signatures", "--require-intake-manifest",
            "--require-independent-review", "--require-bundle-verification", "--require-archive-manifest",
            "--customer-acceptance", str(root / "review/customer-pilot-acceptance.json"), "--require-customer-acceptance",
            "--final-acceptance", str(output / ACCEPTANCE_FILE), "--reconciliation-report", str(root / "release-evidence-reconciliation.json"),
            "--require-final-acceptance", "--final-acceptance-signature", str(output / SIGNATURE_FILE),
            "--final-acceptance-trust-directory", str(trust_path), "--final-acceptance-trust-hash", trust_hash,
            "--require-final-acceptance-signature"]
    assert gate_main(args, now=NOW) == 0
    assert json.loads(capsys.readouterr().out)["release_gate"] == "passed"
    for name in (ACCEPTANCE_FILE, SIGNATURE_FILE):
        path = output / name
        original = path.read_text()
        path.write_text(_conflicting_decision(original))
        assert gate_main(args, now=NOW) == 1
        blocked = json.loads(capsys.readouterr().out)
        assert blocked["release_gate"] == "blocked"
        assert blocked["final_acceptance_check"] != "signed_verified"
        assert blocked["release_authorized"] is False
        path.write_text(original)
