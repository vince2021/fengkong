"""Actual ZIP and signing contracts; all customer/GitHub network is synthetic."""
from __future__ import annotations

from datetime import timedelta
import hashlib
import json
from pathlib import Path
import sys

import pytest

from scripts import customer_pilot_preflight as preflight
from scripts import resume_customer_release as resume
from scripts.customer_execution_receipt import sign_customer_execution_receipt
from scripts.customer_evidence_runner import RUN_VERSION, runner_summary_hash
from scripts.customer_artifact_custody import build_custody_manifest
from scripts.customer_pilot_acceptance import build_acceptance
from scripts.customer_review_handoff import prepare_handoff, _index_hash
from scripts.evidence_envelope import build_envelope
from scripts.release_review_receipt import build_receipt, intake_evidence_hashes, json_artifact_hash, receipt_hash
from test_customer_review_handoff import _inputs, _write, NOW, IDENTITY
from test_receive_customer_artifact import FakeClient


class TwoClients:
    def __init__(self, handoff, review):
        self.handoff, self.review = handoff, review

    def metadata(self, suffix):
        ident = int(suffix.split("/")[1])
        source = self.handoff if ident in {101, 102} else self.review
        return source.metadata(suffix)

    def archive(self, artifact_id):
        return (self.handoff if artifact_id == 102 else self.review).archive(artifact_id)


def _source(files, run_id, artifact_id, workflow_id, name):
    result = FakeClient(files)
    result.run.update(id=run_id, workflow_id=workflow_id, run_started_at="2026-10-05T11:00:00Z", updated_at=NOW.isoformat())
    result.artifact.update(id=artifact_id, name=name, created_at=NOW.isoformat())
    result.artifact["workflow_run"]["id"] = run_id
    result.request.update(run_id=run_id, artifact_id=artifact_id, artifact_name=name, release_batch_id="batch-225")
    result.repack()
    return result


def _setup(tmp_path, monkeypatch, target="pilot", execution=False, custody=False, runtime=False, extra_checks=(),
           execution_id=None, runner_summary=False, preparation_hours=None, config_review_mode=None, restore_elapsed_ms=None):
    if target == "production" and execution_id is None:
        execution_id = "synthetic-execution"
    inputs = _inputs(tmp_path, monkeypatch, target, execution_id=execution_id, restore_elapsed_ms=restore_elapsed_ms)
    if preparation_hours is not None:
        prepared = preflight.build_preflight_report(
            **inputs["options"], prepare_review=True, max_age_hours=preparation_hours,
        )
        inputs["preflight"].write_text(json.dumps(prepared))
    artifacts = {}
    runner_summary = runner_summary or config_review_mode == "mixed"
    if runner_summary:
        manifest = json.loads((inputs["evidence"] / "intake-manifest.json").read_text())
        summary = {
            "run_version": RUN_VERSION, "target": target, "tenant_id": "tenant-a", "release_batch_id": "batch-225",
            "execution_id": execution_id, "commit_sha": IDENTITY["commit_sha"], "config_hash": "a" * 64,
            "started_at": NOW.isoformat(), "finished_at": NOW.isoformat(), "status": "completed", "release_authorized": False,
            "adapters": [{"kind": kind, "status": "completed"} for kind in manifest["accepted"]],
            "not_run": [], "intake_manifest_hash": manifest["manifest_hash"],
        }
        if config_review_mode == "mixed":
            summary["adapter_config_hashes"] = {"oidc": "b" * 64, "backup": "c" * 64}
        summary["summary_hash"] = runner_summary_hash(summary)
        artifacts["customer_runner_summary"] = _write(tmp_path / "runner-summary.json", summary)
    if runtime:
        payload = {"schema_version": "deployment-runtime-observation-evidence-v1", "passed": True,
                   "environment": "synthetic-customer", "endpoint_host": "runtime.customer.example", "runtime_status": "ready",
                   "checks": {key: "passed" for key in ("https_endpoint", "runtime_ready", "expected_identity")},
                   "tenant_id": "tenant-a", "release_batch_id": "batch-225", **IDENTITY}
        envelope = build_envelope(payload, source="synthetic-runtime", commit_sha=IDENTITY["commit_sha"],
                                   tenant_id="tenant-a", release_batch_id="batch-225", generated_at=NOW.isoformat(),
                                   signing_private_key=inputs["options"]["signing_private_key"], signing_key_id=inputs["options"]["signing_key_id"])
        artifacts["runtime_identity"] = _write(tmp_path / "runtime.json", envelope)
    if execution:
        hashes = intake_evidence_hashes(inputs["evidence"] / "intake-manifest.json")
        checks = ["oidc", "database", "backup_restore", "workspace_smoke", *extra_checks]
        payload = {"receipt_version": "customer-execution-receipt-v1", "target": target, "execution_id": execution_id or "synthetic-execution",
                   "release_batch_id": "batch-225", "tenant_id": "tenant-a", "source": "synthetic-customer",
                   "generated_at": NOW.isoformat(), "status": "passed", "deployment_identity": IDENTITY,
                   "required_checks": checks,
                   "checks": [{"key": key, "status": "passed", "reference": "synthetic-check", "evidence_hash": hashes.get(key, "d" * 64)} for key in checks]}
        if runner_summary:
            payload["customer_runner_summary_hash"] = json_artifact_hash(artifacts["customer_runner_summary"])
        signed = sign_customer_execution_receipt(payload, signing_private_key=inputs["options"]["signing_private_key"],
                                                 signing_key_id=inputs["options"]["signing_key_id"])
        artifacts["customer_execution_receipt"] = _write(tmp_path / "execution.json", signed)
    if custody:
        record = build_custody_manifest(target=target, custody_id="synthetic-custody", received_by="synthetic-recipient",
                                        artifacts={"readiness": inputs["readiness"], "preflight": inputs["preflight"]},
                                        release_batch_id="batch-225", now=NOW)
        artifacts["customer_custody_manifest"] = _write(tmp_path / "custody.json", record)
    index = prepare_handoff(output_dir=inputs["output"], readiness_report=inputs["readiness"], preflight_report=inputs["preflight"],
                            evidence_dir=inputs["evidence"], artifacts=artifacts, now=NOW,
                            expected_adapter_config_hashes={"oidc": "b" * 64} if config_review_mode == "mixed" else None,
                            **inputs["scope"])
    root = inputs["output"]
    if config_review_mode == "historical":
        from scripts.customer_review_handoff import INDEX, _index_hash
        del index["adapter_config_review"]
        del index["adapter_config_expectations"]
        index["handoff_hash"] = _index_hash(index)
        _write(root / INDEX, index)
    receipt = build_receipt(json.loads(inputs["readiness"].read_text()), target=target, reviewer_id="independent-reviewer",
                            reviewer_role="auditor", decision="approved", independent=True,
                            rationale="Synthetic independent review of the exact handoff for testing.", reviewed_at=NOW.isoformat(),
                            handoff_hash=index["handoff_hash"],
                            customer_runner_summary_hash=json_artifact_hash(artifacts["customer_runner_summary"]) if runner_summary else None,
                            customer_execution_receipt_hash=json_artifact_hash(artifacts["customer_execution_receipt"]) if execution else None,
                            runtime_identity_observation_hash=json_artifact_hash(artifacts["runtime_identity"]) if runtime else None,
                            customer_evidence_hashes=intake_evidence_hashes(root / "evidence/intake-manifest.json"))
    handoff = _source({str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()},
                      101, 102, 10, "customer-review-handoff")
    reviewer = _source({resume.REVIEW_FILE: json.dumps(receipt)}, 201, 202, 20, "customer-release-review")
    monkeypatch.setattr(preflight, "_runtime_identity_probe", lambda env, enabled: (
        inputs["calls"].append(("runtime_identity_probe", enabled)) or
        preflight._check("runtime_identity_probe", required=True, status="passed", reason="Synthetic runtime probe")))
    environment = {**inputs["options"]["env"], "EVIDENCE_ED25519_PRIVATE_KEY": inputs["options"]["signing_private_key"],
                   "EVIDENCE_SIGNING_KEY_ID": inputs["options"]["signing_key_id"]}
    options = dict(output_dir=tmp_path / "resumed", handoff_request=handoff.request, review_request=reviewer.request,
                   repository="customer/platform", handoff_workflow_id=10, review_workflow_id=20,
                   expected_handoff_hash=index["handoff_hash"], release_id="release-226", env=environment,
                   client=TwoClients(handoff, reviewer), now=NOW, **inputs["scope"])
    return inputs, handoff, reviewer, receipt, options


@pytest.fixture
def setup(tmp_path, monkeypatch):
    return _setup(tmp_path, monkeypatch)


def test_complete_pilot_resume_preserves_readiness_and_reruns_all_probes(setup):
    inputs, _, _, _, options = setup
    before = len(inputs["calls"])
    result = resume.resume_release(**options)
    assert result["status"] == "passed", result
    assert result["stage"] == "release_gate" and result["release_ready"]
    assert result["safe_for_upload"]
    assert result["release_authorized"] is False and result["deployment_performed"] is False
    assert inputs["calls"][before:] == [("database_probe", True), ("oidc_metadata_probe", True), ("runtime_identity_probe", True)]
    output = options["output_dir"]
    assert (output / "handoff/pilot-readiness.json").read_bytes() == inputs["readiness"].read_bytes()
    assert json.loads((output / "handoff/preflight-for-review.json").read_text())["status"] == "incomplete"
    assert json.loads((output / "release-gate.json").read_text())["release_gate"] == "passed"
    assert result["adapter_config_review"] == {
        "oidc": {"status": "not_provided"}, "backup": {"status": "not_provided"},
    }
    assert not list(output.parent.glob(".release-resume-*"))


def test_resume_binds_final_preflight_to_frozen_intake_execution(tmp_path, monkeypatch):
    _, _, _, _, options = _setup(tmp_path, monkeypatch, execution_id="oidc-run-505", runner_summary=True)
    result = resume.resume_release(**options)
    assert result["status"] == "passed", result
    report = json.loads((options["output_dir"] / "customer-pilot-preflight.json").read_text())
    assert report["execution_id"] == result["execution_id"] == "oidc-run-505"
    received = json.loads((options["output_dir"] / "reception.json").read_text())
    assert received["execution_id"] == result["execution_id"]
    manifest = json.loads((options["output_dir"] / "handoff/evidence/intake-manifest.json").read_text())
    intake_check = next(row for row in report["checks"] if row["key"] == "evidence_intake")
    assert intake_check["observed"]["manifest_hash"] == manifest["manifest_hash"]
    assert received["intake_manifest_hash"] == result["intake_manifest_hash"] == manifest["manifest_hash"]
    reconciliation = json.loads((options["output_dir"] / "release-evidence-reconciliation.json").read_text())
    assert reconciliation["execution_id"] == "oidc-run-505"


@pytest.mark.parametrize("binding", ["missing", "wrong-hash", "without-summary"])
def test_resume_rejects_wrong_runner_review_binding_before_probes(tmp_path, monkeypatch, binding):
    inputs, _, reviewer, receipt, options = _setup(
        tmp_path, monkeypatch, execution_id="oidc-run-505", runner_summary=binding != "without-summary",
    )
    if binding == "missing":
        receipt.pop("customer_runner_summary_hash")
    else:
        receipt["customer_runner_summary_hash"] = "f" * 64
    receipt["receipt_hash"] = receipt_hash(receipt)
    reviewer.files[resume.REVIEW_FILE] = json.dumps(receipt)
    reviewer.repack()
    before = list(inputs["calls"])
    with pytest.raises(ValueError, match="^resume_review_artifact_binding_invalid$"):
        resume.resume_release(**options)
    assert inputs["calls"] == before
    assert not options["output_dir"].exists()


@pytest.mark.parametrize("mutation", ["workflow", "same-workflow", "same-run", "commit", "batch", "hash", "digest", "fork", "event", "expired",
                                      "missing-review", "extra-file", "traversal", "rejected", "wrong-report", "unsigned-independent", "stale", "other-handoff"])
def test_invalid_sources_never_reach_probes_or_create_output(setup, mutation):
    inputs, handoff, reviewer, receipt, options = setup
    if mutation == "workflow": reviewer.run["workflow_id"] = 99
    elif mutation == "same-workflow": options["review_workflow_id"] = 10
    elif mutation == "same-run": options["review_request"] = {**reviewer.request, "run_id": 101}
    elif mutation == "commit": reviewer.run["head_sha"] = "c" * 40
    elif mutation == "batch": options["release_batch_id"] = "other-batch"
    elif mutation == "hash": options["expected_handoff_hash"] = "0" * 64
    elif mutation == "digest": reviewer.data += b"tamper"
    elif mutation == "fork": reviewer.run["head_repository"]["full_name"] = "fork/platform"
    elif mutation == "event": reviewer.run["event"] = "pull_request"
    elif mutation == "expired": reviewer.artifact["expired"] = True
    elif mutation == "stale": options["now"] = NOW + timedelta(days=8)
    else:
        if mutation == "missing-review": reviewer.files.clear()
        elif mutation == "extra-file": reviewer.files["run.sh"] = "echo unsafe"
        elif mutation == "traversal": reviewer.files["../outside.json"] = "{}"
        else:
            if mutation == "rejected": receipt["decision"] = "rejected"
            elif mutation == "wrong-report": receipt["report_hash"] = "0" * 64
            elif mutation == "other-handoff": receipt["handoff_hash"] = "0" * 64
            else: receipt["independent"] = False
            receipt["receipt_hash"] = receipt_hash(receipt)
            reviewer.files[resume.REVIEW_FILE] = json.dumps(receipt)
        reviewer.repack()
    before = list(inputs["calls"])
    with pytest.raises(ValueError):
        resume.resume_release(**options)
    assert inputs["calls"] == before
    assert not options["output_dir"].exists()
    assert not list(options["output_dir"].parent.glob(".release-resume-*"))


@pytest.mark.parametrize("which,prefix", [("handoff", "customer-review-handoff/"),
                                          ("review", "customer-release-review/")])
def test_resume_rejects_archive_directory_prefix_before_handoff_or_review(setup, which, prefix):
    """Selected upload directories must not become ZIP path prefixes."""
    inputs, handoff, reviewer, _, options = setup
    source = handoff if which == "handoff" else reviewer
    source.files = {prefix + name: value for name, value in source.files.items()}
    source.repack()
    before = list(inputs["calls"])
    with pytest.raises(ValueError, match="archive_entry_unsafe"):
        resume.resume_release(**options)
    assert inputs["calls"] == before
    assert not options["output_dir"].exists()
    assert not list(options["output_dir"].parent.glob(".release-resume-*"))


def test_resume_workflows_use_fixed_upload_roots():
    project_root = Path(__file__).resolve().parents[2]
    resume_workflow = (project_root / ".github/workflows/customer-release-resume.yml").read_text()
    platform_workflow = (project_root / ".github/workflows/platform-quality.yml").read_text()
    assert "name: customer-review-handoff\n          path: supplier-risk-agent-demo/customer-review-handoff" in platform_workflow
    assert "name: customer-release-resume\n          path: supplier-risk-agent-demo/customer-release-resume/" in resume_workflow


def test_probe_failure_preserves_diagnostics_and_cannot_assemble(setup, monkeypatch):
    _, _, _, _, options = setup
    monkeypatch.setattr(preflight, "_database_probe", lambda env, enabled: preflight._check(
        "database_probe", required=True, status="failed", reason="Synthetic unavailable database"))
    result = resume.resume_release(**options)
    assert result["status"] == "blocked" and result["stage"] == "preflight"
    assert not result["release_ready"] and result["safe_for_upload"]
    assert not (options["output_dir"] / "release-bundle-verification.json").exists()


def test_unsigned_final_preflight_cannot_pass_assembly(setup):
    *_, options = setup
    options["env"].pop("EVIDENCE_ED25519_PRIVATE_KEY")
    options["env"].pop("EVIDENCE_SIGNING_KEY_ID")
    result = resume.resume_release(**options)
    assert result["status"] == "blocked" and result["stage"] == "assembly"
    assert not (options["output_dir"] / "release-archive-manifest.json").exists()


def test_resume_refuses_to_overwrite(setup):
    *_, options = setup
    resume.resume_release(**options)
    before = (options["output_dir"] / "resume-summary.json").read_bytes()
    with pytest.raises(ValueError, match="already_exists"):
        resume.resume_release(**options)
    assert (options["output_dir"] / "resume-summary.json").read_bytes() == before


def test_production_without_execution_contract_cannot_pass(setup, tmp_path, monkeypatch):
    other = tmp_path / "production"
    other.mkdir()
    *_, options = _setup(other, monkeypatch, "production")
    result = resume.resume_release(**options)
    assert result["status"] == "blocked" and result["stage"] == "assembly"
    assert not result["release_ready"]


def _add_acceptance(inputs, reviewer, receipt, *, target="pilot", bound=True, accepted_at=None):
    acceptance = build_acceptance(
        target=target, release_id="release-226", release_batch_id="batch-225", tenant_id="tenant-a", decision="accepted",
        operator_id="synthetic-operator", approver_id="synthetic-approver", rationale="Synthetic customer acceptance for contract testing only.",
        artifact_hashes={"readiness": json_artifact_hash(inputs["readiness"])}, accepted_at=accepted_at or NOW.isoformat(),
        deployment_identity=IDENTITY)
    reviewer.files["customer-pilot-acceptance.json"] = json.dumps(acceptance)
    if bound:
        from scripts.customer_pilot_acceptance import json_hash
        receipt["customer_acceptance_hash"] = json_hash(acceptance)
        receipt["receipt_hash"] = receipt_hash(receipt)
        reviewer.files[resume.REVIEW_FILE] = json.dumps(receipt)
    reviewer.repack()


@pytest.mark.parametrize(("case", "reason"), [
    ("frozen_preflight", "resume_handoff_after_artifact_creation"),
    ("review_before_handoff", "resume_review_before_handoff_artifact"),
    ("review_after_upload", "resume_review_after_artifact_creation"),
    ("acceptance_after_review", "resume_acceptance_after_review"),
])
def test_resume_rejects_out_of_order_sources_before_running_probes(setup, case, reason):
    inputs, handoff, reviewer, receipt, options = setup
    if case == "frozen_preflight":
        handoff.artifact["created_at"] = (NOW - timedelta(seconds=1)).isoformat()
    elif case == "review_before_handoff":
        receipt["reviewed_at"] = (NOW - timedelta(seconds=1)).isoformat()
    elif case == "review_after_upload":
        receipt["reviewed_at"] = (NOW + timedelta(seconds=1)).isoformat()
    else:
        handoff.artifact["created_at"] = (NOW + timedelta(microseconds=500_000)).isoformat()
        handoff.run["updated_at"] = handoff.artifact["created_at"]
        options["now"] = NOW + timedelta(seconds=1)
        receipt["reviewed_at"] = (NOW + timedelta(microseconds=100_000)).isoformat()
        _add_acceptance(inputs, reviewer, receipt, accepted_at=(NOW + timedelta(microseconds=200_000)).isoformat())
    receipt["receipt_hash"] = receipt_hash(receipt)
    reviewer.files[resume.REVIEW_FILE] = json.dumps(receipt)
    reviewer.repack()
    before = list(inputs["calls"])
    with pytest.raises(ValueError, match=reason):
        resume.resume_release(**options)
    assert inputs["calls"] == before
    assert not options["output_dir"].exists()


def test_production_contract_resume_and_acceptance_gate(tmp_path, monkeypatch):
    inputs, _, reviewer, receipt, options = _setup(tmp_path, monkeypatch, "production", execution=True, runtime=True)
    _add_acceptance(inputs, reviewer, receipt, target="production")
    result = resume.resume_release(**options)
    assert result["status"] == "passed", result
    assert result["release_ready"] and not result["release_authorized"]


def test_production_rejects_different_approved_review_after_final_preflight(tmp_path, monkeypatch, capsys):
    from scripts.pilot_release_gate import main as gate_main
    from scripts.reconcile_release_evidence import reconcile_release_evidence
    from scripts.verify_release_bundle import build_bundle_verification

    inputs, _, reviewer, receipt, options = _setup(tmp_path, monkeypatch, "production", execution=True, runtime=True)
    _add_acceptance(inputs, reviewer, receipt, target="production")
    assert resume.resume_release(**options)["status"] == "passed"
    root = options["output_dir"]
    original = root / "review" / resume.REVIEW_FILE
    value = json.loads(original.read_text())
    value["rationale"] += " A second independent assessment."
    value["receipt_hash"] = receipt_hash(value)
    replacement = _write(tmp_path / "replacement-review.json", value)
    evidence = root / "handoff" / "evidence"
    readiness = root / "handoff" / "pilot-readiness.json"
    final_preflight = root / "customer-pilot-preflight.json"
    manifest = evidence / "intake-manifest.json"
    scope = inputs["scope"]
    trust = dict(trust_directory_path=scope["trust_directory"],
                 expected_trust_directory_hash=scope["expected_trust_directory_hash"])
    bundle = root / "release-bundle-verification.json"
    message = "生产预检未绑定本次独立复核回执；请使用该回执重新运行最终预检"
    assembled = build_bundle_verification(
        target="production", readiness_report_path=readiness, preflight_report_path=final_preflight,
        evidence_dir=evidence, intake_manifest_path=manifest, review_receipt_path=replacement, now=NOW, **trust,
    )
    assert message in assembled["failures"]
    reconciled = reconcile_release_evidence(
        target="production", bundle_path=bundle, readiness_path=readiness, preflight_path=final_preflight,
        evidence_dir=evidence, intake_manifest_path=manifest, review_receipt_path=replacement, now=NOW, **trust,
    )
    assert message in reconciled["failures"]
    assert gate_main(["--target", "production", "--report", str(readiness), "--review-receipt", str(replacement),
                      "--bundle-verification", str(bundle)], now=NOW) == 1
    assert "生产门禁的独立复核回执与发布包记录不一致" in json.loads(capsys.readouterr().out)["failures"]


def test_resume_maps_optional_files_to_canonical_archive_kinds(tmp_path, monkeypatch):
    inputs, _, reviewer, receipt, options = _setup(tmp_path, monkeypatch, "production", execution=True, runtime=True)
    _add_acceptance(inputs, reviewer, receipt, target="production")
    result = resume.resume_release(**options)
    assert result["status"] == "passed", result
    archive = json.loads((options["output_dir"] / "release-archive-manifest.json").read_text())
    kinds = {entry["kind"] for entry in archive["artifacts"]}
    assert {"runtime-identity", "customer-execution-receipt", "customer-acceptance"} <= kinds


def test_unsigned_frozen_runtime_is_rejected_even_with_transport_and_review_hashes(tmp_path, monkeypatch):
    inputs, handoff, reviewer, receipt, options = _setup(tmp_path, monkeypatch, runtime=True)
    value = json.loads(handoff.files["runtime-identity-observation.json"])
    value.pop("signature")
    raw = json.dumps(value).encode()
    handoff.files["runtime-identity-observation.json"] = raw
    index = json.loads(handoff.files["handoff-manifest.json"])
    index["files"]["runtime-identity-observation.json"] = hashlib.sha256(raw).hexdigest()
    index["handoff_hash"] = _index_hash(index)
    handoff.files["handoff-manifest.json"] = json.dumps(index)
    handoff.repack()
    options["expected_handoff_hash"] = index["handoff_hash"]
    receipt["handoff_hash"] = index["handoff_hash"]
    receipt["receipt_hash"] = receipt_hash(receipt)
    reviewer.files[resume.REVIEW_FILE] = json.dumps(receipt)
    reviewer.repack()
    before = list(inputs["calls"])
    with pytest.raises(ValueError, match="runtime_envelope_invalid"):
        resume.resume_release(**options)
    assert inputs["calls"] == before


def test_production_without_customer_acceptance_blocks_final_gate(tmp_path, monkeypatch):
    *_, options = _setup(tmp_path, monkeypatch, "production", execution=True)
    result = resume.resume_release(**options)
    assert result["status"] == "blocked" and result["stage"] == "release_gate", result
    assert not result["release_ready"]


def test_resume_preserves_additional_signed_execution_requirements(tmp_path, monkeypatch):
    inputs, _, reviewer, receipt, options = _setup(tmp_path, monkeypatch, "production", execution=True, extra_checks=("runtime_identity",))
    _add_acceptance(inputs, reviewer, receipt, target="production")
    assert resume.resume_release(**options)["status"] == "passed"
    bundle = json.loads((options["output_dir"] / "release-bundle-verification.json").read_text())
    assert "runtime_identity" in bundle["artifacts"]["customer_execution_required_checks"]


def test_sensitive_generated_diagnostics_are_not_uploadable(setup, monkeypatch):
    *_, options = setup
    original = resume.build_preflight_report
    def with_sensitive_field(**kwargs):
        result = original(**kwargs)
        result["access_token"] = "synthetic-sensitive-field"
        return result
    monkeypatch.setattr(resume, "build_preflight_report", with_sensitive_field)
    result = resume.resume_release(**options)
    assert result["status"] == "blocked" and result["safe_for_upload"] is False
    assert result["stage"] == "artifact_safety" and not result["release_ready"]


def test_returned_acceptance_must_be_reviewed_before_probes(setup):
    inputs, _, reviewer, receipt, options = setup
    _add_acceptance(inputs, reviewer, receipt, bound=False)
    before = list(inputs["calls"])
    with pytest.raises(ValueError, match="acceptance_not_reviewed"):
        resume.resume_release(**options)
    assert inputs["calls"] == before


def test_returned_acceptance_binds_actual_readiness(setup):
    inputs, _, reviewer, receipt, options = setup
    _add_acceptance(inputs, reviewer, receipt)
    assert resume.resume_release(**options)["status"] == "passed"


def test_review_cannot_claim_absent_acceptance(setup):
    inputs, _, reviewer, receipt, options = setup
    receipt["customer_acceptance_hash"] = "e" * 64
    receipt["receipt_hash"] = receipt_hash(receipt)
    reviewer.files[resume.REVIEW_FILE] = json.dumps(receipt)
    reviewer.repack()
    before = list(inputs["calls"])
    with pytest.raises(ValueError, match="artifact_binding_invalid"):
        resume.resume_release(**options)
    assert inputs["calls"] == before


@pytest.mark.parametrize("mutation", ["missing", "unsigned", "changed"])
def test_reconciliation_requires_and_rechecks_archived_runtime(tmp_path, monkeypatch, mutation):
    from scripts.reconcile_release_evidence import reconcile_release_evidence
    _, _, _, _, options = _setup(tmp_path, monkeypatch, runtime=True)
    assert resume.resume_release(**options)["status"] == "passed"
    root = options["output_dir"]
    frozen = root / "handoff"
    path = frozen / "runtime-identity-observation.json"
    if mutation != "missing":
        payload = json.loads(path.read_text())
        if mutation == "unsigned": payload.pop("signature")
        else: payload["payload"]["image_digest"] = "sha256:" + "f" * 64
        _write(path, payload)
    report = reconcile_release_evidence(
        target="pilot", bundle_path=root / "release-bundle-verification.json", readiness_path=frozen / "pilot-readiness.json",
        preflight_path=root / "customer-pilot-preflight.json", intake_manifest_path=frozen / "evidence/intake-manifest.json",
        trust_directory_path=options["trust_directory"], expected_trust_directory_hash=options["expected_trust_directory_hash"],
        evidence_dir=frozen / "evidence", archive_path=root / "release-archive-manifest.json", review_receipt_path=root / "review/release-review.json",
        runtime_identity_observation_path=None if mutation == "missing" else path,
        expected_tenant_id="tenant-a", expected_release_batch_id="batch-225", now=NOW)
    assert report["status"] == "blocked"
    assert any("runtime" in failure for failure in report["failures"])


def test_old_custody_is_not_rewritten_or_silently_dropped(tmp_path, monkeypatch):
    inputs, *_rest, options = _setup(tmp_path, monkeypatch, custody=True)
    original = (inputs["output"] / "customer-artifact-custody.json").read_bytes()
    result = resume.resume_release(**options)
    assert result["status"] == "blocked" and result["stage"] == "assembly"
    assert (options["output_dir"] / "handoff/customer-artifact-custody.json").read_bytes() == original
    failures = json.loads((options["output_dir"] / "assembly.json").read_text())["failures"]
    assert any("custody" in failure for failure in failures)


def test_unreviewed_additional_acceptance_cannot_replace_frozen_file(setup):
    inputs, handoff, reviewer, receipt, options = setup
    handoff.files["customer-pilot-acceptance.json"] = "{}"
    index = json.loads(handoff.files["handoff-manifest.json"])
    index["files"]["customer-pilot-acceptance.json"] = hashlib.sha256(b"{}").hexdigest()
    index["handoff_hash"] = _index_hash(index)
    handoff.files["handoff-manifest.json"] = json.dumps(index)
    options["expected_handoff_hash"] = index["handoff_hash"]
    receipt["handoff_hash"] = index["handoff_hash"]
    handoff.repack()
    _add_acceptance(inputs, reviewer, receipt)
    with pytest.raises(ValueError, match="original_replacement_forbidden"):
        resume.resume_release(**options)
    assert not options["output_dir"].exists()


def test_handoff_hash_cli_is_included_in_review_receipt(setup, tmp_path, monkeypatch, capsys):
    from scripts import release_review_receipt as module
    inputs, _, _, _, options = setup
    monkeypatch.setattr(sys, "argv", ["review", "--report", str(inputs["readiness"]), "--reviewer-id", "independent-human",
                                      "--reviewer-role", "auditor", "--decision", "approved", "--independent",
                                      "--rationale", "Synthetic manual decision used for CLI contract testing.",
                                      "--reviewed-at", NOW.isoformat(), "--handoff-hash", options["expected_handoff_hash"]])
    assert module.main() == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["handoff_hash"] == options["expected_handoff_hash"]
    assert receipt["receipt_hash"] == receipt_hash(receipt)


@pytest.mark.parametrize("source,label", [("handoff", "冻结交接工件"), ("review", "独立复核工件")])
@pytest.mark.parametrize("mutation,state,advice", [
    ({"status": "in_progress", "conclusion": None}, "pending", "等待同一次尝试成功完成"),
    ({"conclusion": "failure"}, "completed_without_success", "用成功尝试生成的新接收请求"),
    ({"conclusion": "private-source-sentinel"}, "unconfirmed", "无法确认来源尝试状态"),
    ({"run_attempt": 9}, None, "核对运行编号及尝试次数"),
])
def test_cli_identifies_blocked_source_before_dependency_probes(
    setup, tmp_path, monkeypatch, capsys, source, label, mutation, state, advice,
):
    *_, options = setup
    clients = options["client"]
    origin = getattr(clients, source)
    origin.run.update(mutation)
    output = options["output_dir"]
    diagnostic, summary, github = [tmp_path / name for name in ("diagnostic.json", "step.md", "github-output")]
    monkeypatch.setattr(sys, "argv", ["resume", "--output-dir", str(output),
                                      "--trust-directory", str(options["trust_directory"]),
                                      "--diagnostic-output", str(diagnostic), "--github-output", str(github)])
    monkeypatch.setenv("RESUME_HANDOFF_REQUEST", json.dumps(clients.handoff.request))
    monkeypatch.setenv("RESUME_REVIEW_REQUEST", json.dumps(clients.review.request))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    actual_resume = resume.resume_release
    monkeypatch.setattr(resume, "resume_release", lambda **_: actual_resume(**options))
    monkeypatch.setattr(resume, "build_preflight_report", lambda **_: pytest.fail("dependency preflight was reached"))

    assert resume.main() == 1
    stdout = capsys.readouterr().out
    result = json.loads(stdout)
    assert result == {**json.loads(diagnostic.read_text()), "safe_for_upload": False}
    assert result["stage"] == f"{source}_source"
    assert result["reason_code"] == ("run_not_successful" if state else "run_identity_mismatch")
    if state is None:
        assert "source_run_state" not in result
    else:
        assert result["source_run_state"] == state
    assert all(result[key] is False for key in ("release_ready", "release_authorized", "deployment_performed"))
    markdown = summary.read_text()
    assert advice in result["action"] and advice in markdown and label in markdown
    assert "private-source-sentinel" not in stdout + markdown
    assert not output.exists() and not list(output.parent.glob(".release-resume-*"))
    assert set(github.read_text().splitlines()) == {"safe_for_upload=false", "diagnostic_written=true"}
    run = origin.request["run_id"]
    assert origin.calls == [f"runs/{run}", f"runs/{run}/attempts/2"]
    if source == "handoff":
        assert clients.review.calls == []


def test_cli_error_redacts_private_values(tmp_path, monkeypatch, capsys):
    path = tmp_path / "diagnostic.json"
    github = tmp_path / "github-output"
    monkeypatch.setattr(sys, "argv", ["resume", "--output-dir", str(tmp_path / "out"),
                                      "--trust-directory", str(tmp_path / "secret"), "--diagnostic-output", str(path),
                                      "--github-output", str(github)])
    monkeypatch.setenv("RESUME_HANDOFF_REQUEST", "bad private configuration")
    assert resume.main() == 1
    output = capsys.readouterr().out
    assert str(tmp_path) not in output and "private configuration" not in output
    assert json.loads(output)["safe_for_upload"] is False
    diagnostic = json.loads(path.read_text())
    assert diagnostic["reason_code"] == "request_json_invalid"
    assert diagnostic["stage"] == "handoff_source"
    assert diagnostic["release_authorized"] is False and diagnostic["deployment_performed"] is False
    assert set(github.read_text().splitlines()) == {"safe_for_upload=false", "diagnostic_written=true"}
    assert not (tmp_path / "out").exists()


def test_cli_preserves_existing_diagnostic_and_refuses_to_upload_it(tmp_path, monkeypatch, capsys):
    path = tmp_path / "diagnostic.json"
    path.write_text("previous diagnostic")
    github = tmp_path / "github-output"
    monkeypatch.setattr(sys, "argv", ["resume", "--output-dir", str(tmp_path / "out"),
                                      "--trust-directory", str(tmp_path / "trust"), "--diagnostic-output", str(path),
                                      "--github-output", str(github)])
    monkeypatch.setenv("RESUME_HANDOFF_REQUEST", "invalid")
    assert resume.main() == 1
    assert path.read_text() == "previous diagnostic"
    assert json.loads(capsys.readouterr().out)["reason_code"] == "resume_diagnostic_output_invalid"
    assert "diagnostic_written=false" in github.read_text().splitlines()


def test_cli_independent_review_block_produces_actionable_diagnostic(tmp_path, monkeypatch, capsys):
    path = tmp_path / "diagnostic.json"
    monkeypatch.setattr(sys, "argv", ["resume", "--output-dir", str(tmp_path / "out"),
                                      "--trust-directory", str(tmp_path / "trust"), "--diagnostic-output", str(path)])
    monkeypatch.setenv("RESUME_HANDOFF_REQUEST", json.dumps(_source({}, 101, 102, 10, "customer-review-handoff").request))
    monkeypatch.setenv("RESUME_REVIEW_REQUEST", json.dumps(_source({}, 201, 202, 20, "customer-release-review").request))

    def invalid_review(**_kwargs):
        raise ValueError("resume_review_artifact_binding_invalid")

    monkeypatch.setattr(resume, "resume_release", invalid_review)
    assert resume.main() == 1
    output = json.loads(capsys.readouterr().out)
    assert output["reason_code"] == "resume_review_artifact_binding_invalid"
    assert "工件哈希" in output["action"]
    assert not (tmp_path / "out").exists()


def test_resume_applies_configured_window_before_probes_or_output(setup):
    inputs, _, _, _, options = setup
    before = list(inputs["calls"])
    with pytest.raises(ValueError, match="^handoff_readiness_invalid$"):
        resume.resume_release(**{**options, "now": NOW + timedelta(hours=2)}, max_age_hours=1)
    assert not options["output_dir"].exists()
    assert inputs["calls"] == before

    result = resume.resume_release(**options, max_age_hours=1)
    assert result["status"] == "passed" and result["max_age_hours"] == 1
    preflight = json.loads((options["output_dir"] / "customer-pilot-preflight.json").read_text())
    assert preflight["evidence_max_age_hours"] == 1


def test_resume_cannot_widen_frozen_preflight_window(tmp_path, monkeypatch):
    inputs, _, _, _, options = _setup(tmp_path, monkeypatch, preparation_hours=1)
    before = list(inputs["calls"])
    with pytest.raises(ValueError, match="^resume_preflight_max_age_mismatch$"):
        resume.resume_release(**options, max_age_hours=2)
    assert not options["output_dir"].exists()
    assert inputs["calls"] == before
    assert resume.resume_release(**options, max_age_hours=1)["status"] == "passed"
