from __future__ import annotations

import copy
import base64
from datetime import datetime, timedelta, timezone
import json
import sys

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend.evidence_signing_trust import directory_hash
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM, public_key_fingerprint
from scripts.customer_pilot_acceptance import build_acceptance, json_hash
from scripts.evidence_envelope import build_envelope
from scripts.final_release_acceptance import verify_final_acceptance
from scripts.reconcile_release_evidence import reconcile_release_evidence
from test_verify_release_bundle import _bundle_inputs
from scripts.verify_release_bundle import build_bundle_verification
from scripts.release_bundle_archive import build_archive_manifest
from scripts.pilot_release_gate import main as gate_main

NOW = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)


def build_final_inputs(tmp_path, *, bundle_hours=168, reconciliation_hours=168, schema_at=NOW, bind_customer_envelopes=False):
    evidence, _, readiness_path, preflight, manifest = _bundle_inputs(
        tmp_path, release_batch_id="run-123", tenant_id="tenant-a", include_optional_backup=bind_customer_envelopes,
    )
    readiness_payload = json.loads(readiness_path.read_text())
    readiness_payload["expected_commit_sha"] = "a" * 40
    if bind_customer_envelopes:
        intake = json.loads(manifest.read_text())
        readiness_payload["customer_envelope_binding_version"] = "v1"
        readiness_payload["intake"]["manifest_generated_at"] = intake["generated_at"]
        keys = {"oidc": "oidc_e2e", "workspace": "workspace_smoke", "backup": "backup_restore"}
        for field in ("accepted", "missing", "invalid"):
            readiness_payload["intake"][field] = intake[field]
        for entry in intake["entries"]:
            row = next(row for row in readiness_payload["checks"] if row["key"] == keys[entry["kind"]])
            if entry["status"] == "accepted":
                row["envelope_hash"] = entry["envelope_hash"]
            else:
                row["status"] = "not_run"
                row.pop("provenance", None)
    schema = next(item for item in readiness_payload["checks"] if item["key"] == "postgres_schema")
    schema["provenance"]["generated_at"] = schema_at.isoformat()
    readiness_path.write_text(json.dumps(readiness_payload))
    from test_verify_release_bundle import _preflight_row
    refreshed = json.loads(preflight.read_text())
    _preflight_row(refreshed, "release_readiness")["observed"]["readiness_report_hash"] = json_hash(readiness_payload)
    refreshed.pop("report_hash")
    refreshed["report_hash"] = json_hash(refreshed)
    preflight.write_text(json.dumps(refreshed))
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(json.dumps(build_bundle_verification(
        target="pilot", readiness_report_path=readiness_path, preflight_report_path=preflight,
        evidence_dir=evidence, intake_manifest_path=manifest, expected_tenant_id="tenant-a",
        now=NOW, max_age_hours=bundle_hours)))
    archive_path = tmp_path / "archive.json"
    archive_path.write_text(json.dumps(build_archive_manifest(
        release_id="release-1", target="pilot", tenant_id="tenant-a", bundle_path=bundle_path, readiness_path=readiness_path,
        artifact_paths={"preflight": preflight, "intake-manifest": manifest, "postgres-business": evidence / "postgres-business-regression.json"}, now=NOW,
        generated_at=NOW.isoformat())))
    reconciliation = reconcile_release_evidence(
        target="pilot", bundle_path=bundle_path, readiness_path=readiness_path,
        preflight_path=preflight, intake_manifest_path=manifest, archive_path=archive_path, evidence_dir=evidence,
        expected_tenant_id="tenant-a", expected_release_batch_id="run-123",
        now=NOW, max_age_hours=reconciliation_hours,
    )
    assert reconciliation["status"] == "passed", reconciliation["failures"]
    readiness = json.loads(readiness_path.read_text())
    bundle = json.loads(bundle_path.read_text())
    archive = json.loads(archive_path.read_text())
    acceptance = build_acceptance(
        target="pilot", release_id=archive["release_id"], release_batch_id="run-123", tenant_id="tenant-a",
        decision="accepted", operator_id="operator", approver_id="reviewer",
        rationale="Synthetic detached acceptance for testing only.", accepted_at=NOW.isoformat(),
        artifact_hashes={"readiness": json_hash(readiness), "bundle-verification": json_hash(bundle),
                         "release-archive": json_hash(archive), "reconciliation": json_hash(reconciliation)},
    )
    return dict(readiness=readiness, bundle=bundle, archive=archive, reconciliation=reconciliation,
                acceptance=acceptance, target="pilot", tenant_id="tenant-a", now=NOW)


@pytest.fixture
def final_inputs(tmp_path):
    return build_final_inputs(tmp_path)


def test_final_acceptance_binds_frozen_post_assembly_artifacts(final_inputs):
    passed, failures = verify_final_acceptance(**final_inputs)
    assert passed, failures


@pytest.mark.parametrize(("change", "expected_failure"), [
    ("none", None),
    ("bundle_envelope", "bundle: release bundle 客户证据封套与 readiness 不一致"),
    ("unreconciled_intake", "对账报告未绑定当前 intake-manifest"),
])
def test_signed_final_acceptance_keeps_customer_evidence_bound(tmp_path, change, expected_failure):
    inputs = build_final_inputs(tmp_path, bind_customer_envelopes=True)
    bundle, archive, audit, acceptance = (inputs[key] for key in ("bundle", "archive", "reconciliation", "acceptance"))

    def rehash(artifact, field):
        artifact[field] = json_hash({key: value for key, value in artifact.items() if key != field})

    if change == "bundle_envelope":
        bundle["artifacts"]["customer_evidence_hashes"]["oidc"] = "f" * 64
        rehash(bundle, "verification_hash")
        archive["bundle_verification_hash"] = bundle["verification_hash"]
        next(row for row in archive["artifacts"] if row["kind"] == "bundle-verification")["content_hash"] = bundle["verification_hash"]
        rehash(archive, "archive_hash")
        audit["artifacts"]["bundle-verification"]["hash"] = json_hash(bundle)
        audit["artifacts"]["archive"]["hash"] = json_hash(archive)
    elif change == "unreconciled_intake":
        del audit["artifacts"]["intake-manifest"]
    rehash(audit, "reconciliation_hash")
    acceptance["artifact_hashes"].update({"bundle-verification": json_hash(bundle),
                                          "release-archive": json_hash(archive), "reconciliation": json_hash(audit)})
    rehash(acceptance, "acceptance_hash")
    envelope, directory = signed_inputs(inputs)
    passed, failures = verify_final_acceptance(
        **inputs, signature_envelope=envelope, trusted_directory=directory, require_trusted_signature=True,
    )
    assert passed is (expected_failure is None), failures
    assert failures == ([] if expected_failure is None else [expected_failure])

    from backend.release_readiness import load_release_operations

    def mount(name, payload):
        path = tmp_path / f"mounted-{name}.json"
        path.write_text(json.dumps(payload))
        return str(path)

    result = load_release_operations(
        readiness_path=mount("readiness", inputs["readiness"]),
        archive_path=mount("archive", archive),
        expected_tenant_id="tenant-a", now=NOW,
        final_acceptance_policy="signed",
        final_acceptance_paths={
            "record": mount("acceptance", acceptance), "bundle": mount("bundle", bundle),
            "reconciliation": mount("reconciliation", audit), "signature": mount("signature", envelope),
            "trust_directory": mount("trust_directory", directory), "trust_hash": directory["directory_hash"],
        },
    )
    projected = result["release_chain"]["final_acceptance"]
    if change == "none":
        assert projected["verification"] == "trusted_signature"
    else:
        assert projected == {
            "status": "blocked", "policy": "signed", "evidence_max_age_hours": 168,
            "reason_code": ("signoff_customer_evidence_mismatch" if change == "bundle_envelope"
                            else "signoff_intake_not_reconciled"),
        }



def test_final_acceptance_compares_declared_identity_with_delivery_bundle(final_inputs):
    bundle, archive, audit, acceptance = (final_inputs[key] for key in ("bundle", "archive", "reconciliation", "acceptance"))
    identity = {"image_digest": "sha256:" + "a" * 64, "commit_sha": "a" * 40, "migration_head": "20261110_0127"}

    def rehash(artifact, field):
        artifact[field] = json_hash({key: value for key, value in artifact.items() if key != field})

    bundle["artifacts"]["deployment_identity"] = identity
    rehash(bundle, "verification_hash")
    archive["deployment_identity"] = identity
    archive["bundle_verification_hash"] = bundle["verification_hash"]
    entry = next(item for item in archive["artifacts"] if item["kind"] == "bundle-verification")
    entry["content_hash"] = bundle["verification_hash"]
    rehash(archive, "archive_hash")
    audit["artifacts"]["bundle-verification"]["hash"] = json_hash(bundle)
    audit["artifacts"]["archive"]["hash"] = json_hash(archive)
    rehash(audit, "reconciliation_hash")
    acceptance["artifact_hashes"].update({"bundle-verification": json_hash(bundle),
                                          "release-archive": json_hash(archive), "reconciliation": json_hash(audit)})
    acceptance["deployment_identity"] = identity
    rehash(acceptance, "acceptance_hash")
    passed, failures = verify_final_acceptance(**final_inputs)
    assert passed, failures

    acceptance["deployment_identity"] = dict(identity, migration_head="20261027_0125")
    rehash(acceptance, "acceptance_hash")
    passed, failures = verify_final_acceptance(**final_inputs)
    assert not passed
    assert any("final-acceptance:" in message and "deployment_identity" in message for message in failures)


@pytest.mark.parametrize("kind", ["readiness", "bundle-verification", "release-archive", "reconciliation"])
def test_final_acceptance_rejects_missing_binding_even_after_rehash(final_inputs, kind):
    record = final_inputs["acceptance"]
    del record["artifact_hashes"][kind]
    record["acceptance_hash"] = json_hash({k: v for k, v in record.items() if k != "acceptance_hash"})
    passed, failures = verify_final_acceptance(**final_inputs)
    assert not passed
    assert any(kind in failure for failure in failures)


def test_final_acceptance_rejects_modified_reconciliation_even_if_self_rehashed(final_inputs):
    report = final_inputs["reconciliation"]
    report["artifacts"]["archive"]["hash"] = "a" * 64
    report["reconciliation_hash"] = json_hash({k: v for k, v in report.items() if k != "reconciliation_hash"})
    record = final_inputs["acceptance"]
    record["artifact_hashes"]["reconciliation"] = json_hash(report)
    record["acceptance_hash"] = json_hash({k: v for k, v in record.items() if k != "acceptance_hash"})
    passed, failures = verify_final_acceptance(**final_inputs)
    assert not passed
    assert "对账报告未绑定当前 archive" in failures


def test_final_acceptance_rejects_execution_drift_even_when_artifacts_match(final_inputs):
    archive = final_inputs["archive"]
    archive["execution_id"] = "current-attempt"
    archive["archive_hash"] = json_hash({k: v for k, v in archive.items() if k != "archive_hash"})
    report = final_inputs["reconciliation"]
    report["execution_id"] = "previous-attempt"
    report["artifacts"]["archive"]["hash"] = json_hash(archive)
    report["reconciliation_hash"] = json_hash({k: v for k, v in report.items() if k != "reconciliation_hash"})
    record = final_inputs["acceptance"]
    record["artifact_hashes"].update({"release-archive": json_hash(archive), "reconciliation": json_hash(report)})
    record["acceptance_hash"] = json_hash({k: v for k, v in record.items() if k != "acceptance_hash"})
    passed, failures = verify_final_acceptance(**final_inputs)
    assert not passed
    assert failures == [
        "archive: release archive execution_id 与 bundle/期望执行不一致",
        "对账报告 execution_id 与发布归档不一致",
    ]


def test_final_acceptance_rejects_execution_claim_found_only_in_reconciliation(final_inputs):
    report = final_inputs["reconciliation"]
    report["execution_id"] = "unbound-attempt"
    report["reconciliation_hash"] = json_hash({k: v for k, v in report.items() if k != "reconciliation_hash"})
    record = final_inputs["acceptance"]
    record["artifact_hashes"]["reconciliation"] = json_hash(report)
    record["acceptance_hash"] = json_hash({k: v for k, v in record.items() if k != "acceptance_hash"})
    passed, failures = verify_final_acceptance(**final_inputs)
    assert not passed
    assert failures == ["对账报告 execution_id 与发布归档不一致"]


def test_final_acceptance_rejects_preassembly_signoff(final_inputs):
    record = copy.deepcopy(final_inputs["acceptance"])
    record["accepted_at"] = (NOW - timedelta(seconds=1)).isoformat()
    record["acceptance_hash"] = json_hash({k: v for k, v in record.items() if k != "acceptance_hash"})
    final_inputs["acceptance"] = record
    passed, failures = verify_final_acceptance(**final_inputs)
    assert not passed
    assert any("早于 reconciliation" in failure for failure in failures)


def test_final_acceptance_rejects_cross_tenant_and_extra_claim(final_inputs):
    record = final_inputs["acceptance"]
    record["tenant_id"] = "tenant-b"
    record["artifact_hashes"]["unverified"] = "a" * 64
    record["acceptance_hash"] = json_hash({k: v for k, v in record.items() if k != "acceptance_hash"})
    passed, failures = verify_final_acceptance(**final_inputs)
    assert not passed
    assert any("tenant_id" in failure for failure in failures)
    assert any("未对账 artifact" in failure for failure in failures)


def test_gate_can_require_detached_final_acceptance(final_inputs, tmp_path, capsys):
    paths = {}
    for name in ("readiness", "bundle", "archive", "reconciliation", "acceptance"):
        paths[name] = tmp_path / (name + ".json")
        paths[name].write_text(json.dumps(final_inputs[name]), encoding="utf-8")
    args = ["--target", "pilot", "--tenant-id", "tenant-a", "--report", str(paths["readiness"]),
            "--bundle-verification", str(paths["bundle"]), "--archive-manifest", str(paths["archive"]),
            "--require-final-acceptance"]
    assert gate_main(args, now=NOW) == 1
    result = json.loads(capsys.readouterr().out)
    assert "未提供独立后置签收记录" in result["failures"]
    assert result["final_acceptance_check"] == "blocked"
    assert gate_main(args + ["--final-acceptance", str(paths["acceptance"]),
                             "--reconciliation-report", str(paths["reconciliation"])], now=NOW) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["release_gate"] == "passed"
    assert result["final_acceptance_check"] == "binding_verified"


def signed_inputs(final_inputs):
    private = Ed25519PrivateKey.generate()
    private_raw = private.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    public = base64.b64encode(private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
    directory = {"schema_version": "evidence-signing-key-directory-v1", "directory_id": "customer-signoff",
                 "issuer": "customer", "published_at": NOW.isoformat(), "keys": [{"key_id": "signoff-key",
                 "algorithm": ED25519_SIGNATURE_ALGORITHM, "public_key": public, "public_key_fingerprint": public_key_fingerprint(public),
                 "status": "active"}]}
    directory["directory_hash"] = directory_hash(directory)
    envelope = build_envelope(final_inputs["acceptance"], source="customer-signoff", commit_sha=final_inputs["readiness"]["expected_commit_sha"],
                              tenant_id="tenant-a", release_batch_id="run-123", generated_at=NOW.isoformat(),
                              signing_private_key=base64.b64encode(private_raw).decode(), signing_key_id="signoff-key")
    return envelope, directory


def test_detached_signoff_and_gate_reject_reconciliation_older_than_archive(final_inputs, tmp_path, capsys):
    reconciliation = final_inputs["reconciliation"]
    acceptance = final_inputs["acceptance"]
    reconciliation["generated_at"] = (NOW - timedelta(seconds=1)).isoformat()
    reconciliation["reconciliation_hash"] = json_hash({k: v for k, v in reconciliation.items() if k != "reconciliation_hash"})
    acceptance["artifact_hashes"]["reconciliation"] = json_hash(reconciliation)
    acceptance["acceptance_hash"] = json_hash({k: v for k, v in acceptance.items() if k != "acceptance_hash"})
    envelope, directory = signed_inputs(final_inputs)
    passed, failures = verify_final_acceptance(**final_inputs, signature_envelope=envelope,
                                               trusted_directory=directory, require_trusted_signature=True)
    assert not passed and failures == ["对账报告生成时间早于发布归档"]

    files = {}
    for name, payload in {**{key: final_inputs[key] for key in ("readiness", "bundle", "archive", "reconciliation", "acceptance")},
                          "envelope": envelope, "directory": directory}.items():
        files[name] = tmp_path / f"{name}.json"
        files[name].write_text(json.dumps(payload), encoding="utf-8")
    assert gate_main(["--target", "pilot", "--tenant-id", "tenant-a", "--report", str(files["readiness"]),
                      "--bundle-verification", str(files["bundle"]), "--archive-manifest", str(files["archive"]),
                      "--require-final-acceptance", "--final-acceptance", str(files["acceptance"]),
                      "--reconciliation-report", str(files["reconciliation"]), "--require-final-acceptance-signature",
                      "--final-acceptance-signature", str(files["envelope"]),
                      "--final-acceptance-trust-directory", str(files["directory"]),
                      "--final-acceptance-trust-hash", directory["directory_hash"]], now=NOW) == 1
    assert json.loads(capsys.readouterr().out)["failures"] == ["final-acceptance: 对账报告生成时间早于发布归档"]


def test_trusted_signature_binds_acceptance_and_scope(final_inputs):
    envelope, directory = signed_inputs(final_inputs)
    passed, failures = verify_final_acceptance(**final_inputs, signature_envelope=envelope, trusted_directory=directory,
                                                require_trusted_signature=True)
    assert passed, failures
    envelope["provenance"]["release_batch_id"] = "other-batch"
    passed, failures = verify_final_acceptance(**final_inputs, signature_envelope=envelope, trusted_directory=directory,
                                                require_trusted_signature=True)
    assert not passed
    assert any("release_batch_id" in item for item in failures)


def test_trusted_signature_rejects_revoked_key_and_missing_envelope(final_inputs):
    envelope, directory = signed_inputs(final_inputs)
    directory["keys"][0]["status"] = "revoked"
    directory["keys"][0]["revocation_reference"] = "revocation-1"
    directory["directory_hash"] = directory_hash(directory)
    passed, failures = verify_final_acceptance(**final_inputs, signature_envelope=envelope, trusted_directory=directory,
                                                require_trusted_signature=True)
    assert not passed
    assert any("受信目录" in item for item in failures)
    passed, failures = verify_final_acceptance(**final_inputs, require_trusted_signature=True)
    assert not passed
    assert any("缺少签名封套" in item for item in failures)


def test_gate_pins_separate_final_acceptance_trust_directory(final_inputs, tmp_path, capsys):
    envelope, directory = signed_inputs(final_inputs)
    values = {**{name: final_inputs[name] for name in ("readiness", "bundle", "archive", "reconciliation", "acceptance")},
              "signature": envelope, "directory": directory}
    paths = {}
    for name, value in values.items():
        paths[name] = tmp_path / (name + ".json")
        paths[name].write_text(json.dumps(value), encoding="utf-8")
    args = ["--target", "pilot", "--tenant-id", "tenant-a", "--report", str(paths["readiness"]),
            "--bundle-verification", str(paths["bundle"]), "--archive-manifest", str(paths["archive"]),
            "--final-acceptance", str(paths["acceptance"]), "--reconciliation-report", str(paths["reconciliation"]),
            "--require-final-acceptance-signature", "--final-acceptance-signature", str(paths["signature"]),
            "--final-acceptance-trust-directory", str(paths["directory"]), "--final-acceptance-trust-hash"]
    assert gate_main(args + [directory["directory_hash"]], now=NOW) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["final_acceptance_check"] == "signed_verified"
    assert result["release_authorized"] is False
    assert gate_main(args + ["0" * 64], now=NOW) == 1
    assert json.loads(capsys.readouterr().out)["release_gate"] == "blocked"
    paths["signature"].write_text("null", encoding="utf-8")
    assert gate_main(args + [directory["directory_hash"]], now=NOW) == 1
    assert json.loads(capsys.readouterr().out)["release_gate"] == "blocked"


def test_trusted_signature_rejects_mutated_signed_payload(final_inputs):
    envelope, directory = signed_inputs(final_inputs)
    envelope["payload"]["decision"] = "rejected"
    passed, failures = verify_final_acceptance(**final_inputs, signature_envelope=envelope, trusted_directory=directory,
                                                require_trusted_signature=True)
    assert not passed
    assert any("验收记录" in item or "哈希" in item for item in failures)


@pytest.mark.parametrize("mode", ["verified", "signed", "partial_signature", "other_tenant", "missing", "tampered"])
def test_operations_projects_detached_signoff_separately(final_inputs, tmp_path, mode):
    from backend.release_readiness import load_release_operations

    paths = {}
    for field in ("readiness", "bundle", "archive", "reconciliation", "acceptance"):
        path = tmp_path / f"{field}.json"
        path.write_text(json.dumps(final_inputs[field]))
        paths[field] = str(path)
    mounts = {"record": paths["acceptance"], "bundle": paths["bundle"], "reconciliation": paths["reconciliation"]}
    if mode in {"signed", "partial_signature"}:
        envelope, directory = signed_inputs(final_inputs)
        for key, payload in (("signature", envelope), ("trust_directory", directory)):
            path = tmp_path / f"{key}.json"
            path.write_text(json.dumps(payload))
            mounts[key] = str(path)
        if mode == "signed":
            mounts["trust_hash"] = directory["directory_hash"]
    if mode == "missing":
        mounts.pop("record")
    if mode == "tampered":
        from pathlib import Path
        Path(paths["acceptance"]).write_text(json.dumps({**final_inputs["acceptance"], "rationale": "private-tampered-content"}))
    result = load_release_operations(
        paths["readiness"], archive_path=paths["archive"], final_acceptance_paths=mounts,
        expected_tenant_id="tenant-b" if mode == "other_tenant" else "tenant-a", now=final_inputs["now"],
    )
    assert result["release_authorized"] is False
    assert result["release_chain"]["customer_acceptance"]["status"] == "not_configured"
    projected = result["release_chain"]["final_acceptance"]
    if mode in {"signed", "verified"}:
        assert projected == {"status": "verified", "evidence_max_age_hours": 168,
                             "verification": "trusted_signature" if mode == "signed" else "artifact_binding"}
    elif mode in {"missing", "partial_signature", "other_tenant"}:
        assert projected["status"] == "incomplete"
    else:
        assert projected == {"status": "blocked", "reason_code": "signoff_verification_failed", "evidence_max_age_hours": 168}
    assert "private-tampered-content" not in json.dumps(result)


@pytest.mark.parametrize(("policy", "mode", "expected"), [
    ("optional", "empty", "not_configured"),
    ("required", "empty", "incomplete"),
    ("required", "unsigned", "verified"),
    ("signed", "unsigned", "incomplete"),
    ("signed", "signed", "verified"),
    ("signed", "wrong_anchor", "blocked"),
    ("private-invalid-policy", "unsigned", "blocked"),
])
def test_operations_policy_does_not_treat_unsigned_binding_as_signed_signoff(
    final_inputs, tmp_path, policy, mode, expected,
):
    from backend.release_readiness import load_release_operations

    def write(name, payload):
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return str(path)

    readiness = write("readiness", final_inputs["readiness"])
    archive = write("archive", final_inputs["archive"])
    mounts = {} if mode == "empty" else {
        "record": write("acceptance", final_inputs["acceptance"]),
        "bundle": write("bundle", final_inputs["bundle"]),
        "reconciliation": write("reconciliation", final_inputs["reconciliation"]),
    }
    if mode in ("signed", "wrong_anchor"):
        envelope, directory = signed_inputs(final_inputs)
        mounts.update(signature=write("signature", envelope), trust_directory=write("directory", directory),
                      trust_hash="0" * 64 if mode == "wrong_anchor" else directory["directory_hash"])
    response = load_release_operations(
        readiness, archive_path=archive, expected_tenant_id="tenant-a", now=final_inputs["now"],
        final_acceptance_paths=mounts, final_acceptance_policy=policy,
    )
    signoff = response["release_chain"]["final_acceptance"]
    assert signoff["status"] == expected
    assert response["release_authorized"] is False
    if policy == "signed" and mode == "unsigned":
        assert signoff["missing"] == ["signature", "trust_directory", "trust_hash"]
        assert "verification" not in signoff
    if expected == "verified":
        assert signoff["verification"] == ("trusted_signature" if policy == "signed" else "artifact_binding")
    assert "private-invalid-policy" not in json.dumps(response)
    assert str(tmp_path) not in json.dumps(signoff)


def test_gate_signed_policy_reports_all_missing_inputs_without_falling_back(final_inputs, tmp_path, capsys):
    names = ("readiness", "bundle", "archive", "reconciliation", "acceptance")
    paths = {name: tmp_path / f"{name}.json" for name in names}
    for name, path in paths.items():
        path.write_text(json.dumps(final_inputs[name]), encoding="utf-8")
    args = ["--target", "pilot", "--tenant-id", "tenant-a", "--report", str(paths["readiness"]),
            "--bundle-verification", str(paths["bundle"]), "--archive-manifest", str(paths["archive"])]
    assert gate_main(args + ["--require-final-acceptance-signature"], now=NOW) == 1
    output = json.loads(capsys.readouterr().out)
    assert output["release_gate"] == "blocked"
    assert set(output["failures"]) >= {
        "未提供独立后置签收记录", "缺少后置签收对账报告", "缺少后置签收签名封套",
        "缺少后置签收受信目录", "缺少独立确认的后置签收目录 SHA-256",
    }

    args += ["--final-acceptance", str(paths["acceptance"]), "--reconciliation-report", str(paths["reconciliation"])]
    assert gate_main(args + ["--require-final-acceptance"], now=NOW) == 0
    capsys.readouterr()
    assert gate_main(args + ["--final-acceptance-trust-hash", ""], now=NOW) == 1
    failures = json.loads(capsys.readouterr().out)["failures"]
    assert "缺少独立确认的后置签收目录 SHA-256" in failures
    assert str(tmp_path) not in json.dumps(failures)


@pytest.mark.parametrize(("artifact", "timestamp", "reason"), [
    ("reconciliation", None, "对账报告生成时间无效"),
    ("reconciliation", "2026-10-05T12:00:00", "对账报告生成时间无效"),
    ("reconciliation", (NOW + timedelta(minutes=6)).isoformat(), "对账报告生成时间来自未来"),
    ("bundle", (NOW - timedelta(seconds=1)).isoformat(), "发布包生成时间早于就绪报告"),
    ("archive", (NOW - timedelta(seconds=1)).isoformat(), "归档生成时间早于发布包"),
])
def test_signoff_rejects_invalid_timeline_even_with_matching_artifact_hashes(final_inputs, artifact, timestamp, reason):
    bundle, archive = final_inputs["bundle"], final_inputs["archive"]
    reconciliation, acceptance = final_inputs["reconciliation"], final_inputs["acceptance"]
    if timestamp is None:
        final_inputs[artifact].pop("generated_at")
    else:
        final_inputs[artifact]["generated_at"] = timestamp
    bundle["verification_hash"] = json_hash({k: v for k, v in bundle.items() if k != "verification_hash"})
    archive["bundle_verification_hash"] = bundle["verification_hash"]
    archive["archive_hash"] = json_hash({k: v for k, v in archive.items() if k != "archive_hash"})
    reconciliation["artifacts"]["bundle-verification"]["hash"] = json_hash(bundle)
    reconciliation["artifacts"]["archive"]["hash"] = json_hash(archive)
    reconciliation["reconciliation_hash"] = json_hash({k: v for k, v in reconciliation.items() if k != "reconciliation_hash"})
    acceptance["artifact_hashes"].update({
        "bundle-verification": json_hash(bundle), "release-archive": json_hash(archive), "reconciliation": json_hash(reconciliation),
    })
    acceptance["acceptance_hash"] = json_hash({k: v for k, v in acceptance.items() if k != "acceptance_hash"})
    passed, failures = verify_final_acceptance(**final_inputs)
    assert not passed
    assert reason in failures


def test_signoff_applies_same_freshness_window_to_reconciliation(final_inputs):
    assert verify_final_acceptance(**{**final_inputs, "now": NOW + timedelta(hours=1)}, max_age_hours=1)[0]
    passed, failures = verify_final_acceptance(**{**final_inputs, "now": NOW + timedelta(hours=1, seconds=1)}, max_age_hours=1)
    assert not passed
    assert "对账报告已过期" in failures


def test_detached_signoff_cli_uses_configured_window(final_inputs, monkeypatch, tmp_path, capsys):
    import sys
    from scripts import final_release_acceptance as cli

    class VerificationClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(hours=1, seconds=1)

    monkeypatch.setattr(cli, "datetime", VerificationClock)
    args = ["final_release_acceptance", "--target", "pilot", "--tenant-id", "tenant-a"]
    for artifact in ("readiness", "bundle", "archive", "reconciliation", "acceptance"):
        path = tmp_path / (artifact + ".json")
        path.write_text(json.dumps(final_inputs[artifact]))
        args.extend(("--" + artifact, str(path)))
    monkeypatch.setattr(sys, "argv", [*args, "--max-age-hours", "1"])
    assert cli.main() == 1
    assert "对账报告已过期" in json.loads(capsys.readouterr().out)["failures"]
    monkeypatch.setattr(sys, "argv", [*args, "--max-age-hours", "2"])
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out)["final_acceptance"] == "passed"


def test_detached_signoff_cli_reports_readiness_window_even_if_later_records_are_wider(
    final_inputs, monkeypatch, tmp_path, capsys,
):
    from scripts import final_release_acceptance as cli

    class VerificationClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(hours=1, seconds=1)

    monkeypatch.setattr(cli, "datetime", VerificationClock)
    final_inputs["readiness"]["evidence_max_age_hours"] = 1
    args = ["final_release_acceptance", "--target", "pilot", "--tenant-id", "tenant-a"]
    for artifact in ("readiness", "bundle", "archive", "reconciliation", "acceptance"):
        path = tmp_path / (artifact + ".json")
        path.write_text(json.dumps(final_inputs[artifact]))
        args.extend(("--" + artifact, str(path)))
    monkeypatch.setattr(sys, "argv", args)
    assert cli.main() == 1
    result = json.loads(capsys.readouterr().out)
    assert result["evidence_max_age_hours"] == 1
    assert "对账报告已过期" in result["failures"]


def test_operations_uses_evidence_window_for_current_archive_and_signed_delivery(final_inputs, tmp_path):
    from backend.release_readiness import load_release_operations

    def write(name, payload):
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(payload))
        return str(path)

    envelope, directory = signed_inputs(final_inputs)
    options = {
        "readiness_path": write("readiness", final_inputs["readiness"]),
        "archive_path": write("archive", final_inputs["archive"]),
        "final_acceptance_paths": {
            "record": write("acceptance", final_inputs["acceptance"]),
            "bundle": write("bundle", final_inputs["bundle"]),
            "reconciliation": write("reconciliation", final_inputs["reconciliation"]),
            "signature": write("signature", envelope),
            "trust_directory": write("trust_directory", directory),
            "trust_hash": directory["directory_hash"],
        },
        "expected_tenant_id": "tenant-a",
        "now": NOW + timedelta(hours=1, seconds=1),
    }
    extended = load_release_operations(**options, evidence_max_age="2")
    assert extended["release_chain"]["final_acceptance"]["verification"] == "trusted_signature"
    narrowed = load_release_operations(**options, evidence_max_age="1")
    assert narrowed["release_archive"]["status"] == "blocked"
    assert "交付归档已超过证据有效期。" in narrowed["release_archive"]["failures"]
    assert narrowed["release_chain"]["status"] == "blocked"
    assert narrowed["release_chain"]["final_acceptance"]["status"] != "verified"


@pytest.mark.parametrize(("bundle_hours", "reconciliation_hours"), [(1, 168), (168, 1)])
def test_signoff_and_operations_cannot_widen_frozen_evidence_window(tmp_path, bundle_hours, reconciliation_hours, capsys):
    from backend.release_readiness import load_release_operations

    inputs = build_final_inputs(tmp_path, bundle_hours=bundle_hours, reconciliation_hours=reconciliation_hours,
                                schema_at=NOW - timedelta(minutes=45))
    envelope, directory = signed_inputs(inputs)
    options = {**inputs, "signature_envelope": envelope, "trusted_directory": directory, "require_trusted_signature": True}
    boundary = NOW + timedelta(minutes=15)
    assert verify_final_acceptance(**{**options, "now": boundary}) == (True, [])
    later = boundary + timedelta(minutes=1)
    assert verify_final_acceptance(**{**options, "now": later}) == (
        False, ["readiness: postgres_schema: evidence_expired"],
    )

    def mount(name, payload):
        path = tmp_path / f"mounted-{name}.json"
        path.write_text(json.dumps(payload))
        return str(path)

    mounted = {
        "readiness_path": mount("readiness", inputs["readiness"]),
        "archive_path": mount("archive", inputs["archive"]),
        "expected_tenant_id": "tenant-a",
        "evidence_max_age": "168",
        "final_acceptance_policy": "signed",
        "final_acceptance_paths": {
            "record": mount("record", inputs["acceptance"]),
            "bundle": mount("bundle", inputs["bundle"]),
            "reconciliation": mount("reconciliation", inputs["reconciliation"]),
            "signature": mount("signature", envelope),
            "trust_directory": mount("trust-directory", directory),
            "trust_hash": directory["directory_hash"],
        },
    }
    checked = load_release_operations(**mounted, now=boundary)["release_chain"]["final_acceptance"]
    assert checked == {"status": "verified", "verification": "trusted_signature",
                       "policy": "signed", "evidence_max_age_hours": 1}
    late = load_release_operations(**mounted, now=later)["release_chain"]["final_acceptance"]
    assert late == {"status": "blocked", "reason_code": "signoff_verification_failed",
                    "policy": "signed", "evidence_max_age_hours": 1}

    gate_args = [
        "--target", "pilot", "--tenant-id", "tenant-a", "--report", mounted["readiness_path"],
        "--archive-manifest", mounted["archive_path"], "--bundle-verification", mounted["final_acceptance_paths"]["bundle"],
        "--final-acceptance", mounted["final_acceptance_paths"]["record"],
        "--reconciliation-report", mounted["final_acceptance_paths"]["reconciliation"],
    ]
    assert gate_main(gate_args, now=boundary) == 0
    gate_result = json.loads(capsys.readouterr().out)
    assert gate_result["evidence_max_age_hours"] == bundle_hours
    assert gate_result["final_acceptance_evidence_max_age_hours"] == checked["evidence_max_age_hours"]
    assert gate_main(gate_args, now=later) == 1
    assert json.loads(capsys.readouterr().out)["final_acceptance_evidence_max_age_hours"] == late["evidence_max_age_hours"]


@pytest.mark.parametrize("mode", ["valid", "legacy_without_intake", "bad_duration", "unsafe_duration", "wrong_intake", "invalid_intake", "missing_pin", "changed_bytes",
                                      "other_record", "other_batch", "stale", "future", "legacy", "bad_original", "duplicate_record", "duplicate_summary"])
def test_operations_dual_source_requires_pinned_summary_and_verifies_originals(final_inputs, tmp_path, mode):
    import hashlib
    from backend.release_readiness import load_release_operations

    envelope, directory = signed_inputs(final_inputs)
    data = {**{key: final_inputs[key] for key in ("readiness", "bundle", "archive", "reconciliation")},
            "record": final_inputs["acceptance"], "signature": envelope, "trust_directory": directory}
    rec = data["reconciliation"]
    summary = {
        "verification_version": "customer-final-delivery-verification-v1", "status": "passed",
        "final_acceptance_check": "signed_verified", "target": "pilot", "tenant_id": "tenant-a",
        "release_id": rec["release_id"], "release_batch_id": rec["release_batch_id"],
        "execution_id": rec.get("execution_id"), "commit_sha": envelope["provenance"]["commit_sha"],
        "verified_at": NOW.isoformat(), "signoff_trust_hash": directory["directory_hash"],
        "verified_artifact_hashes": data["record"]["artifact_hashes"],
        "intake_manifest_hash": data["bundle"]["artifacts"]["intake_manifest_hash"],
        "verified_signoff_hashes": {"record": json_hash(data["record"]), "signature": json_hash(envelope)},
        "identity_verified": False, "release_authorized": False, "deployment_performed": False,
    }
    if mode != "legacy_without_intake":
        summary["restore_verification_elapsed_ms"] = {"bad_duration": True, "unsafe_duration": 2**53}.get(mode, 2650)
    if mode == "legacy":
        summary.pop("verified_signoff_hashes")
    if mode == "legacy_without_intake":
        summary.pop("intake_manifest_hash")
    if mode == "wrong_intake":
        summary["intake_manifest_hash"] = "0" * 64
    if mode == "invalid_intake":
        summary["intake_manifest_hash"] = None
    if mode == "other_record":
        summary["verified_signoff_hashes"]["record"] = "0" * 64
    if mode == "other_batch":
        summary["release_batch_id"] = "other-batch"
    if mode == "stale":
        summary["verified_at"] = (NOW - timedelta(days=8)).isoformat()
    if mode == "future":
        summary["verified_at"] = (NOW + timedelta(seconds=1)).isoformat()
    if mode == "bad_original":
        data["signature"] = {**envelope, "payload": {}}
    paths = {}
    for key, payload in {**data, "delivery_summary": summary}.items():
        path = tmp_path / f"{key}.json"
        path.write_text(json.dumps(payload))
        paths[key] = str(path)
    if mode == "duplicate_record":
        record = tmp_path / "record.json"
        record.write_text(record.read_text().replace('"decision":', '"decision": "rejected", "decision":', 1))
    raw = json.dumps(summary).encode()
    if mode == "duplicate_summary":
        raw = raw.replace(b'"status":', b'"status": "blocked", "status":', 1)
        (tmp_path / "delivery_summary.json").write_bytes(raw)
    mounts = {key: paths[key] for key in ("bundle", "reconciliation", "record", "signature", "trust_directory", "delivery_summary")}
    mounts["trust_hash"] = directory["directory_hash"]
    if mode != "missing_pin":
        mounts["delivery_summary_hash"] = hashlib.sha256(raw).hexdigest()
    if mode == "changed_bytes":
        (tmp_path / "delivery_summary.json").write_bytes(raw + b" ")
    result = load_release_operations(
        paths["readiness"], archive_path=paths["archive"], final_acceptance_policy="dual_source",
        final_acceptance_paths=mounts, expected_tenant_id="tenant-a", now=NOW,
    )
    chain = result["release_chain"]
    signoff = chain["final_acceptance"]
    assert result["release_authorized"] is False
    if mode in ("valid", "legacy_without_intake", "bad_duration", "unsafe_duration"):
        assert signoff["status"] == "verified"
        assert signoff["verification"] == "pinned_dual_source_summary"
    elif mode == "missing_pin":
        assert signoff["missing"] == ["delivery_summary_hash"]
        assert "final_signoff_required_missing" in chain["failure_codes"]
    else:
        assert signoff["status"] == "blocked"
        expected_reason = {
            "bad_original": "signoff_verification_failed",
            "duplicate_record": "unreadable_signoff_inputs",
            "duplicate_summary": "signoff_delivery_summary_unverified",
            "wrong_intake": "signoff_summary_intake_mismatch",
            "invalid_intake": "signoff_summary_intake_mismatch",
            "changed_bytes": "signoff_delivery_summary_digest_mismatch",
            "other_batch": "signoff_delivery_summary_scope_mismatch",
            "stale": "signoff_delivery_summary_expired",
            "future": "signoff_delivery_summary_time_invalid",
            "other_record": "signoff_delivery_summary_artifact_mismatch",
            "legacy": "signoff_delivery_summary_artifact_mismatch",
        }.get(mode, "signoff_delivery_summary_unverified")
        assert signoff["reason_code"] == expected_reason
        assert "final_signoff_required_blocked" in chain["failure_codes"]
    if mode == "valid":
        assert signoff["restore_verification_elapsed_ms"] == 2650
    else:
        assert "restore_verification_elapsed_ms" not in signoff
    assert str(tmp_path) not in json.dumps(result)
