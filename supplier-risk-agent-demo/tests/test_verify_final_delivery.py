from __future__ import annotations

import json
import io
import sys
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
import zipfile
import pytest

from scripts.customer_pilot_acceptance import build_acceptance, json_hash
from scripts.evidence_envelope import build_envelope
from scripts.receive_final_signoff import ACCEPTANCE_FILE, SIGNATURE_FILE
from scripts.receive_customer_artifact import ReceptionError, extract_fixed_files
from scripts.resume_customer_release import resume_release
from scripts.verify_final_delivery import verify_final_delivery
from scripts import verify_final_delivery as delivery_cli
from scripts import receive_final_signoff as signoff_cli, resume_customer_release as resume_cli
from test_customer_review_handoff import IDENTITY, NOW
from test_resume_customer_release import _add_acceptance, _setup, _source


class Sources:
    def __init__(self, resume, signoff):
        self.sources = {resume.request["run_id"]: resume, resume.request["artifact_id"]: resume,
                        signoff.request["run_id"]: signoff, signoff.request["artifact_id"]: signoff}

    def metadata(self, suffix):
        return self.sources[int(suffix.split("/")[1])].metadata(suffix)

    def archive(self, artifact_id):
        return self.sources[artifact_id].archive(artifact_id)


@pytest.fixture
def delivery(tmp_path, monkeypatch, request):
    mutation = getattr(request, "param", None)
    execution_id = "synthetic-intake-execution" if mutation == "bound" else None
    inputs, _, reviewer, receipt, options = _setup(
        tmp_path, monkeypatch, "production", execution=True, runtime=True, execution_id=execution_id,
        config_review_mode=mutation if mutation in {"mixed", "historical"} else None,
        restore_elapsed_ms=2650 if mutation == "restore-timing" else None,
    )
    _add_acceptance(inputs, reviewer, receipt, target="production")
    assert resume_release(**options, max_age_hours=1 if mutation == "short-window" else 168)["status"] == "passed"
    root = options["output_dir"]
    readiness = json.loads((root / "handoff/pilot-readiness.json").read_text())
    bundle = json.loads((root / "release-bundle-verification.json").read_text())
    archive = json.loads((root / "release-archive-manifest.json").read_text())
    reconciliation = json.loads((root / "release-evidence-reconciliation.json").read_text())
    if mutation == "execution":
        reconciliation["execution_id"] = "other-execution"
    elif mutation == "artifact":
        reconciliation["artifacts"]["customer-execution-receipt"]["hash"] = "f" * 64
    elif mutation == "early-reconciliation":
        reconciliation["generated_at"] = (NOW - timedelta(seconds=1)).isoformat()
    elif mutation in {"late-reconciliation", "same-second"}:
        offset = timedelta(seconds=1) if mutation == "late-reconciliation" else timedelta(microseconds=250000)
        reconciliation["generated_at"] = (NOW + offset).isoformat()
    if mutation in {"execution", "artifact", "early-reconciliation", "late-reconciliation", "same-second"}:
        reconciliation.pop("reconciliation_hash")
        reconciliation["reconciliation_hash"] = json_hash(reconciliation)
        (root / "release-evidence-reconciliation.json").write_text(json.dumps(reconciliation), encoding="utf-8")
    resume_created_at = NOW + timedelta(seconds=1) if mutation in {"backdated", "ordered"} else NOW
    accepted_at = NOW + timedelta(seconds=1) if mutation in {"ordered", "late-reconciliation"} else NOW
    signed_at = resume_created_at + timedelta(seconds=1) if mutation in {"backdated", "ordered", "late-reconciliation"} else NOW
    signoff_created_at = signed_at + timedelta(seconds=1) if mutation in {"backdated", "ordered", "late-reconciliation"} else NOW
    if mutation == "same-second":
        accepted_at = NOW + timedelta(microseconds=500000)
        signed_at = NOW + timedelta(microseconds=750000)
        signoff_created_at = NOW
    acceptance = build_acceptance(target="production", release_id="release-226", release_batch_id="batch-225",
        tenant_id="tenant-a", decision="accepted", operator_id="synthetic-runner", approver_id="synthetic-reviewer",
        rationale="Synthetic final acceptance for delivery test.", accepted_at=accepted_at.isoformat(), deployment_identity=IDENTITY,
        artifact_hashes={"readiness": json_hash(readiness), "bundle-verification": json_hash(bundle),
                         "release-archive": json_hash(archive), "reconciliation": json_hash(reconciliation)})
    envelope = build_envelope(acceptance, source="synthetic-customer", commit_sha=IDENTITY["commit_sha"], tenant_id="tenant-a",
        release_batch_id="batch-225", generated_at=signed_at.isoformat(), signing_private_key=inputs["options"]["signing_private_key"],
        signing_key_id="intake-test-key")
    resume = _source({str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()},
                     301, 302, 30, "customer-release-resume")
    resume.artifact["created_at"] = resume.run["updated_at"] = resume_created_at.isoformat()
    signoff = _source({ACCEPTANCE_FILE: json.dumps(acceptance), SIGNATURE_FILE: json.dumps(envelope)},
                      401, 402, 40, "customer-final-signoff")
    signoff.artifact["created_at"] = signoff.run["updated_at"] = signoff_created_at.isoformat()
    trust = inputs["scope"]["trust_directory"]
    trust_hash = inputs["scope"]["expected_trust_directory_hash"]
    args = dict(resume_request=resume.request, signoff_request=signoff.request, repository="customer/platform",
                commit_sha=IDENTITY["commit_sha"], resume_workflow_id=30, signoff_workflow_id=40,
                target="production", tenant_id="tenant-a", release_batch_id="batch-225",
                expected_handoff_hash=options["expected_handoff_hash"], evidence_trust=trust, evidence_trust_hash=trust_hash,
                signoff_trust=trust, signoff_trust_hash=trust_hash, client=Sources(resume, signoff), now=max(signoff_created_at, signed_at))
    return args, resume, signoff


def test_production_final_delivery_uses_two_pinned_sources(delivery):
    args, _, _ = delivery
    result = verify_final_delivery(**args)
    assert result["status"] == "passed"
    assert result["final_acceptance_check"] == "signed_verified"
    assert result["identity_verified"] is False and result["release_authorized"] is False
    assert result["deployment_performed"] is False
    assert "restore_verification_elapsed_ms" not in result


@pytest.mark.parametrize("delivery", ["restore-timing"], indirect=True)
def test_final_delivery_reports_only_the_reverified_restore_observation(delivery):
    args, resume, _ = delivery
    field = "restore_verification_elapsed_ms"
    for name in ("reception.json", "resume-summary.json"):
        record = json.loads(resume.files[name])
        record[field] = 9999
        resume.files[name] = json.dumps(record)
    resume.repack()
    result = verify_final_delivery(**args)
    assert result["status"] == "passed"
    assert result[field] == 2650
    assert result["release_authorized"] is False


@pytest.mark.parametrize("mode", ["historical", "missing_summary", "different_reception"])
def test_final_delivery_checks_recorded_intake_selection_before_signoff(delivery, mode):
    args, resume, signoff = delivery
    reception = json.loads(resume.files["reception.json"])
    summary = json.loads(resume.files["resume-summary.json"])
    manifest_hash = json.loads(resume.files["handoff/evidence/intake-manifest.json"])["manifest_hash"]
    assert reception["intake_manifest_hash"] == summary["intake_manifest_hash"] == manifest_hash
    if mode in {"historical", "missing_summary"}:
        del summary["intake_manifest_hash"]
    if mode == "historical":
        del reception["intake_manifest_hash"]
    if mode == "different_reception":
        reception["intake_manifest_hash"] = "0" * 64
    resume.files["reception.json"] = json.dumps(reception)
    resume.files["resume-summary.json"] = json.dumps(summary)
    resume.repack()
    options = {**args, "resume_request": resume.request}
    if mode == "historical":
        assert verify_final_delivery(**options)["intake_manifest_hash"] == manifest_hash
    else:
        with pytest.raises(ValueError, match="^final_delivery_resume_intake_mismatch$"):
            verify_final_delivery(**options)
        assert not signoff.calls


@pytest.mark.parametrize("case", ["current", "historical", "missing", "review_too_late", "handoff_too_early"])
def test_final_delivery_checks_review_timeline_before_signoff(delivery, case):
    args, resume, signoff = delivery
    reception = json.loads(resume.files["reception.json"])
    if case in {"historical", "missing"}:
        del reception["review_source_creation"]
    if case == "historical":
        summary = json.loads(resume.files["resume-summary.json"])
        del summary["review_timeline_recorded"]
        resume.files["resume-summary.json"] = json.dumps(summary)
    if case == "review_too_late":
        reception["review_source_creation"]["review"] = (NOW + timedelta(seconds=1)).isoformat()
    if case == "handoff_too_early":
        reception["review_source_creation"]["handoff"] = (NOW - timedelta(seconds=1)).isoformat()
    resume.files["reception.json"] = json.dumps(reception)
    resume.repack()
    if case in {"current", "historical"}:
        expected = {"status": "not_recorded"} if case == "historical" else {
            "status": "consistent_with_resume_record", "handoff_artifact_created_at": NOW.isoformat(),
            "review_artifact_created_at": NOW.isoformat(),
        }
        assert verify_final_delivery(**args)["review_timeline"] == expected
    else:
        with pytest.raises(ValueError, match="^final_delivery_review_timeline_invalid$"):
            verify_final_delivery(**args)
        assert not signoff.calls


@pytest.mark.parametrize("delivery", ["mixed", "historical"], indirect=True)
def test_final_delivery_projects_reverified_configuration_status(delivery):
    args, resume, _ = delivery
    result = verify_final_delivery(**args)
    for record in (result, *(json.loads(resume.files[name]) for name in ("reception.json", "resume-summary.json"))):
        if "adapter_config_review" not in json.loads(resume.files["handoff/handoff-manifest.json"]):
            assert "adapter_config_review" not in record
        else:
            assert record["adapter_config_review"] == {
                "oidc": {"status": "matched_independent_expectation", "sha256": "b" * 64},
                "backup": {"status": "source_reported_only", "sha256": "c" * 64},
            }


@pytest.mark.parametrize("delivery,file_name", [
    ("mixed", "resume-summary.json"), ("mixed", "reception.json"), ("historical", "reception.json"),
], indirect=["delivery"])
def test_final_delivery_rejects_configuration_status_drift_before_contacting_signoff(delivery, file_name):
    args, resume, signoff = delivery
    record = json.loads(resume.files[file_name])
    if file_name == "resume-summary.json":
        del record["adapter_config_review"]
    else:
        record["adapter_config_review"] = None
    resume.files[file_name] = json.dumps(record)
    resume.repack()
    with pytest.raises(ValueError, match="^final_delivery_resume_adapter_config_review_mismatch$"):
        verify_final_delivery(**{**args, "resume_request": resume.request})
    assert not signoff.calls


def test_detached_production_signoff_requires_intake_execution_even_with_matching_runner(delivery):
    from scripts.final_release_acceptance import verify_final_acceptance

    args, resume, signoff = delivery
    readiness = json.loads(resume.files["handoff/pilot-readiness.json"])
    bundle = json.loads(resume.files["release-bundle-verification.json"])
    archive = json.loads(resume.files["release-archive-manifest.json"])
    reconciliation = json.loads(resume.files["release-evidence-reconciliation.json"])
    acceptance = json.loads(signoff.files[ACCEPTANCE_FILE])

    def rehash(payload, key):
        payload[key] = json_hash({field: value for field, value in payload.items() if field != key})

    options = dict(readiness=readiness, bundle=bundle, archive=archive, reconciliation=reconciliation,
                   acceptance=acceptance, tenant_id=args["tenant_id"], target="production", now=args["now"])
    assert verify_final_acceptance(**options) == (True, [])

    execution_id = bundle["artifacts"].pop("customer_intake_execution_id")
    bundle["artifacts"]["customer_runner_execution_id"] = execution_id
    rehash(bundle, "verification_hash")
    archive["bundle_verification_hash"] = bundle["verification_hash"]
    next(row for row in archive["artifacts"] if row["kind"] == "bundle-verification")["content_hash"] = json_hash(bundle)
    rehash(archive, "archive_hash")
    reconciliation["artifacts"]["bundle-verification"]["hash"] = json_hash(bundle)
    reconciliation["artifacts"]["archive"]["hash"] = json_hash(archive)
    rehash(reconciliation, "reconciliation_hash")
    acceptance["artifact_hashes"].update({"bundle-verification": json_hash(bundle),
                                          "release-archive": json_hash(archive), "reconciliation": json_hash(reconciliation)})
    rehash(acceptance, "acceptance_hash")

    diagnostics = set()
    assert verify_final_acceptance(**options, expected_execution_id=execution_id, diagnostic_codes=diagnostics) == (
        False, ["bundle: production release bundle 未绑定客户摄取执行编号"],
    )
    assert diagnostics == {"signoff_intake_execution_unverified"}


@pytest.mark.parametrize("delivery", ["ordered"], indirect=True)
def test_final_delivery_summary_preserves_verified_replay_inputs(delivery):
    args, resume, signoff = delivery
    verified_at = args["now"] + timedelta(minutes=3)
    result = verify_final_delivery(**{**args, "now": verified_at})
    assert result["status"] == "passed"
    assert result["release_id"] == "release-226"
    assert result["verified_at"] == verified_at.isoformat()
    for key in ("repository", "commit_sha", "evidence_trust_hash", "signoff_trust_hash"):
        assert result[key] == args[key]
    assert result["handoff_hash"] == args["expected_handoff_hash"]
    for label, source in (("resume", resume), ("signoff", signoff)):
        assert result["sources"][label] == {
            "workflow_id": source.run["workflow_id"],
            "run_id": source.request["run_id"],
            "run_attempt": source.request["run_attempt"],
            "artifact_id": source.request["artifact_id"],
            "artifact_name": source.request["artifact_name"],
            "archive_sha256": source.request["archive_sha256"],
            "artifact_created_at": source.artifact["created_at"],
        }
        assert result[f"{label}_artifact_id"] == source.request["artifact_id"]
    acceptance = json.loads(signoff.files[ACCEPTANCE_FILE])
    envelope = json.loads(signoff.files[SIGNATURE_FILE])
    assert result["verified_signoff_hashes"] == {"record": json_hash(acceptance), "signature": json_hash(envelope)}
    assert result["accepted_at"] == acceptance["accepted_at"]
    assert result["signed_at"] == envelope["provenance"]["generated_at"]
    files = {"readiness": "handoff/pilot-readiness.json", "bundle-verification": "release-bundle-verification.json",
             "release-archive": "release-archive-manifest.json", "reconciliation": "release-evidence-reconciliation.json"}
    payloads = {kind: json.loads(resume.files[name]) for kind, name in files.items()}
    assert result["verified_artifact_hashes"] == acceptance["artifact_hashes"] == {
        kind: json_hash(payload) for kind, payload in payloads.items()
    }
    assert result["archive_generated_at"] == datetime.fromisoformat(payloads["release-archive"]["generated_at"]).isoformat()
    assert result["original_reconciliation_generated_at"] == datetime.fromisoformat(payloads["reconciliation"]["generated_at"]).isoformat()
    serialized = json.dumps(result)
    for safe_to_omit in ("synthetic-runner", "synthetic-reviewer", "Synthetic final acceptance", envelope["signature"]["value"]):
        assert safe_to_omit not in serialized


@pytest.mark.parametrize("marker", [None, "not_requested", "binding_verified"])
def test_final_delivery_requires_explicit_signed_gate_result(delivery, monkeypatch, marker):
    from contextlib import redirect_stdout

    args, _, _ = delivery
    gate_main = delivery_cli.pilot_release_gate.main

    def gate_without_confirmed_signoff(argv, *, now):
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            code = gate_main(argv, now=now)
        report = json.loads(stdout.getvalue())
        assert code == 0 and report["final_acceptance_check"] == "signed_verified"
        if marker is None:
            report.pop("final_acceptance_check")
        else:
            report["final_acceptance_check"] = marker
        print(json.dumps(report))
        return code

    monkeypatch.setattr(delivery_cli.pilot_release_gate, "main", gate_without_confirmed_signoff)
    with pytest.raises(ValueError, match="^final_delivery_gate_failed$"):
        verify_final_delivery(**args)


@pytest.mark.parametrize(("field", "value", "code"), [
    ("evidence_trust_hash", "", "final_delivery_evidence_trust_invalid"),
    ("evidence_trust_hash", "f" * 64, "final_delivery_evidence_trust_invalid"),
    ("signoff_trust_hash", "f" * 64, "final_signoff_trust_directory_invalid"),
    ("expected_handoff_hash", "bad", "final_delivery_scope_invalid"),
    ("signoff_request", {"release_batch_id": "different-batch"}, "release_batch_mismatch"),
    ("signoff_request", {"artifact_name": "different-artifact"}, "final_signoff_artifact_name_invalid"),
])
def test_final_delivery_checks_both_inputs_before_downloading(delivery, monkeypatch, field, value, code):
    args, _, _ = delivery
    options = {**args, field: {**args[field], **value} if isinstance(value, dict) else value}
    monkeypatch.setattr(delivery_cli, "fetch_pinned_archive_with_origin",
                        lambda *args, **kwargs: pytest.fail("unexpected artifact download"))
    with pytest.raises(ValueError, match=f"^{code}$") as error:
        verify_final_delivery(**options)
    assert delivery_cli._blocked(error.value)["reason_code"] == code


@pytest.mark.parametrize("delivery", ["bound"], indirect=True)
def test_final_delivery_reports_verified_intake_execution_with_no_runner_summary(delivery):
    args, _, _ = delivery
    result = verify_final_delivery(**args)
    assert result["status"] == "passed"
    assert result["execution_id"] == "synthetic-intake-execution"


@pytest.mark.parametrize("delivery", ["same-second"], indirect=True)
def test_final_delivery_accepts_subsecond_record_times_with_github_second_precision(delivery):
    args, _, _ = delivery
    result = verify_final_delivery(**args)
    assert result["status"] == "passed"
    assert result["original_reconciliation_generated_at"] == (NOW + timedelta(microseconds=250000)).isoformat()
    assert result["signed_at"] == (NOW + timedelta(microseconds=750000)).isoformat()


def test_final_delivery_accepts_recheck_at_a_later_time(delivery):
    args, _, _ = delivery
    assert verify_final_delivery(**{**args, "now": NOW + timedelta(minutes=3)})["status"] == "passed"


@pytest.mark.parametrize("delivery", ["execution", "artifact"], indirect=True)
def test_final_delivery_rejects_signed_report_that_disagrees_with_fresh_reconciliation(delivery):
    args, _, _ = delivery
    with pytest.raises(ValueError, match="^final_delivery_reconciliation_mismatch$") as error:
        verify_final_delivery(**args)
    diagnostic = delivery_cli._blocked(error.value)
    assert diagnostic["stage"] == "reconciliation"
    assert diagnostic["reason_code"] == "final_delivery_reconciliation_mismatch"


@pytest.mark.parametrize("delivery", ["early-reconciliation", "late-reconciliation"], indirect=True)
def test_original_reconciliation_must_fit_archive_and_resume_timeline(delivery):
    args, _, _ = delivery
    with pytest.raises(ValueError, match="^final_delivery_reconciliation_time_invalid$") as error:
        verify_final_delivery(**args)
    diagnostic = delivery_cli._blocked(error.value)
    assert diagnostic["stage"] == "reconciliation"


@pytest.mark.parametrize("scope_change", ["new_scenario", "increased_count"])
def test_final_delivery_rechecks_current_scope_without_changing_signed_artifacts(delivery, monkeypatch, scope_change):
    from scripts.postgres_business_evidence import REQUIRED_SCENARIOS

    args, resume, signoff = delivery
    original_resume, original_signoff = resume.data, signoff.data
    original_requests = json.dumps([args["resume_request"], args["signoff_request"]], sort_keys=True)
    assert verify_final_delivery(**args)["status"] == "passed"

    # Simulate the verifier's mandatory suite expanding after both immutable
    # artifacts were created. No rehashing or resigning of historical evidence.
    with monkeypatch.context() as current_scope:
        name = "test_future_mandatory_business_scenario" if scope_change == "new_scenario" else next(iter(REQUIRED_SCENARIOS))
        current_scope.setitem(REQUIRED_SCENARIOS, name, REQUIRED_SCENARIOS.get(name, 0) + 1)
        with pytest.raises(ValueError, match="^handoff_readiness_invalid$") as error:
            verify_final_delivery(**args)
        diagnostic = delivery_cli._blocked(error.value)
        assert diagnostic["stage"] == "handoff"
        assert diagnostic["reason_code"] == "handoff_readiness_invalid"

    assert resume.data == original_resume and signoff.data == original_signoff
    assert json.dumps([args["resume_request"], args["signoff_request"]], sort_keys=True) == original_requests
    assert verify_final_delivery(**args)["status"] == "passed"


@pytest.mark.parametrize("mutation", ["workflow", "same-workflow", "digest", "prefix", "signature", "handoff-hash", "preflight"])
def test_final_delivery_blocks_source_drift(delivery, mutation):
    args, resume, signoff = delivery
    if mutation == "workflow":
        signoff.run["workflow_id"] = 77
    elif mutation == "same-workflow":
        args["signoff_workflow_id"] = 30
    elif mutation == "digest":
        resume.data += b"tamper"
    elif mutation == "prefix":
        resume.files = {"customer-release-resume/" + name: value for name, value in resume.files.items()}
        resume.repack()
    elif mutation == "signature":
        value = json.loads(signoff.files[SIGNATURE_FILE])
        value["signature"]["value"] = "invalid"
        signoff.files[SIGNATURE_FILE] = json.dumps(value)
        signoff.repack()
    elif mutation == "preflight":
        value = json.loads(resume.files["customer-pilot-preflight.json"])
        value["status"] = "blocked"
        resume.files["customer-pilot-preflight.json"] = json.dumps(value)
        resume.repack()
    else:
        args["expected_handoff_hash"] = "0" * 64
    with pytest.raises(ValueError):
        verify_final_delivery(**args)


def test_final_delivery_rejects_signoff_before_resume_upload(delivery):
    args, resume, _ = delivery
    later = NOW + timedelta(seconds=1)
    resume.artifact["created_at"] = later.isoformat()
    resume.run["updated_at"] = later.isoformat()
    args["now"] = later
    with pytest.raises(ValueError, match="final_delivery_signoff_before_resume_artifact"):
        verify_final_delivery(**args)


@pytest.mark.parametrize("delivery,expected_code", [
    ("backdated", "final_delivery_acceptance_before_resume_artifact"),
    ("ordered", None),
], indirect=["delivery"])
def test_final_delivery_requires_acceptance_at_or_after_resume_upload(delivery, expected_code):
    args, _, _ = delivery
    if expected_code is None:
        assert verify_final_delivery(**args)["status"] == "passed"
    else:
        with pytest.raises(ValueError, match=f"^{expected_code}$") as error:
            verify_final_delivery(**args)
        assert delivery_cli._blocked(error.value)["reason_code"] == expected_code


@pytest.mark.parametrize("source,expected", [("resume", "resume_source"), ("signoff", "signoff_source")])
def test_source_diagnostics_identify_untrusted_workflow(delivery, source, expected):
    args, resume, signoff = delivery
    (resume if source == "resume" else signoff).run["workflow_id"] = 999
    with pytest.raises(delivery_cli.DeliverySourceError) as error:
        verify_final_delivery(**args)
    result = delivery_cli._blocked(error.value)
    assert result["stage"] == expected
    assert result["reason_code"] == "workflow_not_trusted"
    assert result["release_authorized"] is False


@pytest.mark.parametrize("source", ["resume", "signoff"])
@pytest.mark.parametrize("field,code", [
    ("event", "run_event_not_trusted"),
    ("workflow_run", "artifact_run_mismatch"),
    ("size_in_bytes", "artifact_size_invalid"),
    ("created_at", "artifact_time_invalid"),
])
def test_source_metadata_failures_keep_actionable_codes(delivery, source, field, code):
    args, resume, signoff = delivery
    origin = resume if source == "resume" else signoff
    metadata = origin.run if field == "event" else origin.artifact
    metadata[field] = "private-metadata-sentinel"
    with pytest.raises(delivery_cli.DeliverySourceError) as error:
        verify_final_delivery(**args)
    result = delivery_cli._blocked(error.value)
    assert result["stage"] == f"{source}_source"
    assert result["reason_code"] == code
    assert result["action"] and result["release_authorized"] is False
    assert "private-metadata-sentinel" not in json.dumps(result)


def test_unknown_source_exception_is_redacted():
    with pytest.raises(delivery_cli.DeliverySourceError) as error:
        with delivery_cli._source_stage("signoff_source"):
            raise ReceptionError("secret-token https://example.invalid/private")
    result = delivery_cli._blocked(error.value)
    assert result["stage"] == "signoff_source"
    assert result["reason_code"] == "final_delivery_input_or_runtime_invalid"
    assert "secret-token" not in json.dumps(result)
    assert "example.invalid" not in json.dumps(result)


@pytest.mark.parametrize("source,label", [("resume", "续办工件"), ("signoff", "最终签收工件")])
@pytest.mark.parametrize("status,conclusion,state,advice", [
    ("queued", None, "pending", "等待同一次尝试成功完成"),
    ("completed", "failure", "completed_without_success", "用成功尝试生成的新接收请求"),
    ("completed", {"private-metadata-sentinel": True}, "unconfirmed", "无法确认来源尝试状态"),
])
def test_final_delivery_cli_retains_safe_source_run_state(delivery, tmp_path, monkeypatch, capsys,
                                                           source, label, status, conclusion, state, advice):
    args, resume, signoff = delivery
    origin = resume if source == "resume" else signoff
    origin.run.update(status=status, conclusion=conclusion)
    for client in (resume, signoff):
        client.calls.clear()
    output, summary = tmp_path / "summary.json", tmp_path / "step-summary.md"
    _cli_args(monkeypatch, output)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(delivery_cli, "verify_final_delivery", lambda **_: verify_final_delivery(**args))

    assert delivery_cli.main() == 1
    stdout = capsys.readouterr().out
    assert json.loads(stdout) == json.loads(output.read_text())
    result = json.loads(stdout)
    assert result["stage"] == f"{source}_source"
    assert result["reason_code"] == "run_not_successful"
    assert result["source_run_state"] == state
    assert all(result[key] is False for key in ("identity_verified", "release_authorized", "deployment_performed"))
    markdown = summary.read_text()
    assert advice in result["action"] and advice in markdown and label in markdown
    assert "private-metadata-sentinel" not in stdout + markdown
    run = origin.request["run_id"]
    attempt = origin.request["run_attempt"]
    assert origin.calls == [f"runs/{run}", f"runs/{run}/attempts/{attempt}"]
    if source == "resume":
        assert not signoff.calls


def test_unrecognized_run_state_is_not_exported():
    result = delivery_cli._blocked(delivery_cli.DeliverySourceError(
        "signoff_source", "run_not_successful", run_state="private-metadata-sentinel",
    ))
    assert "source_run_state" not in result
    assert "private-metadata-sentinel" not in json.dumps(result)


def test_signoff_signature_failure_has_safe_diagnostic(delivery):
    args, _, signoff = delivery
    value = json.loads(signoff.files[SIGNATURE_FILE])
    value["signature"]["value"] = "invalid"
    signoff.files[SIGNATURE_FILE] = json.dumps(value)
    signoff.repack()
    with pytest.raises(delivery_cli.DeliverySourceError) as error:
        verify_final_delivery(**args)
    result = delivery_cli._blocked(error.value)
    assert result["stage"] == "signoff_source"
    assert result["reason_code"] == "final_signoff_signature_invalid"


def test_nested_zip_directory_entries_allow_only_ancestors(tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("handoff/", "")
        archive.writestr("handoff/evidence/", "")
        archive.writestr("handoff/evidence/intake.json", "{}")
    result = extract_fixed_files(buffer.getvalue(), tmp_path, allowed_files={"handoff/evidence/intake.json"},
                                 required_files={"handoff/evidence/intake.json"})
    assert result["handoff/evidence/intake.json"].read_text() == "{}"


def test_final_delivery_workflow_requires_environment_and_separate_workflow_ids():
    text = (Path(__file__).resolve().parents[2] / ".github/workflows/customer-final-delivery.yml").read_text()
    assert "environment: customer-final-delivery" in text
    assert "CUSTOMER_RESUME_WORKFLOW_ID" in text
    assert "CUSTOMER_SIGNOFF_WORKFLOW_ID" in text
    assert "--repository-trust-root .." in text
    assert "vars.CUSTOMER_FINAL_DELIVERY_MAX_AGE_HOURS" in text
    assert '--max-age-hours "$DELIVERY_MAX_AGE_HOURS"' in text
    assert "persist-credentials: false" in text
    assert "mktemp -d" in text
    assert "always() && steps.verification.outcome != 'skipped'" in text
    assert "path: ${{ steps.summary.outputs.path }}" in text
    assert "if-no-files-found: ignore" in text


def _cli_args(monkeypatch, output):
    monkeypatch.setattr(sys, "argv", ["verify_final_delivery", "--repository", "example/repo", "--commit-sha", "a" * 40,
        "--resume-workflow-id", "1", "--signoff-workflow-id", "2", "--target", "pilot", "--tenant-id", "tenant",
        "--release-batch-id", "batch", "--handoff-hash", "b" * 64, "--evidence-trust", "trust.json",
        "--evidence-trust-hash", "c" * 64, "--signoff-trust", "signoff.json", "--signoff-trust-hash", "d" * 64,
        "--output", str(output)])
    monkeypatch.setenv("FINAL_DELIVERY_RESUME_REQUEST", json.dumps(_source({}, 301, 302, 1, "customer-release-resume").request))
    monkeypatch.setenv("FINAL_DELIVERY_SIGNOFF_REQUEST", json.dumps(_source({}, 401, 402, 2, "customer-final-signoff").request))
    monkeypatch.setattr(delivery_cli, "GitHubArtifactClient", lambda *args: object())


@pytest.mark.parametrize("variable,stage", [
    ("RESUME_HANDOFF_REQUEST", "handoff_source"),
    ("RESUME_REVIEW_REQUEST", "review_source"),
    ("FINAL_DELIVERY_RESUME_REQUEST", "resume_source"),
    ("FINAL_DELIVERY_SIGNOFF_REQUEST", "signoff_source"),
    ("FINAL_SIGNOFF_REQUEST", None),
])
@pytest.mark.parametrize("reason", ["request_duplicate_fields", "request_too_large", "request_json_invalid"])
def test_invalid_transport_request_stops_before_source_access(tmp_path, monkeypatch, capsys, variable, stage, reason):
    def unexpected(*args, **kwargs):
        pytest.fail("invalid request reached source access")

    output = tmp_path / "result"
    if variable.startswith("RESUME_"):
        main = resume_cli.main
        monkeypatch.setattr(resume_cli, "resume_release", unexpected)
        monkeypatch.setattr(sys, "argv", ["resume", "--output-dir", str(output), "--trust-directory", "trust"])
        monkeypatch.setenv("RESUME_HANDOFF_REQUEST", json.dumps(_source({}, 101, 102, 10, "customer-review-handoff").request))
        monkeypatch.setenv("RESUME_REVIEW_REQUEST", json.dumps(_source({}, 201, 202, 20, "customer-release-review").request))
    elif variable.startswith("FINAL_DELIVERY_"):
        main = delivery_cli.main
        _cli_args(monkeypatch, output)
        monkeypatch.setattr(delivery_cli, "GitHubArtifactClient", unexpected)
    else:
        main = signoff_cli.main
        monkeypatch.setattr(signoff_cli, "receive_final_signoff", unexpected)
        monkeypatch.setattr(sys, "argv", ["signoff", "--output-dir", str(output), "--trust-directory", "trust",
                            "--expected-trust-directory-hash", "a" * 64, "--repository", "example/repo",
                            "--trusted-workflow-id", "2", "--expected-commit-sha", "a" * 40,
                            "--tenant-id", "tenant", "--target", "pilot", "--release-batch-id", "batch-225"])
    valid = json.dumps(_source({}, 401, 402, 2, "customer-final-signoff").request)
    raw = {"request_duplicate_fields": '{"run_id":"private-sentinel",' + valid[1:],
           "request_too_large": " " * 4096 + valid,
           "request_json_invalid": "private-sentinel"}[reason]
    monkeypatch.setenv(variable, raw)
    assert main() == 1
    stdout = capsys.readouterr().out
    result = json.loads(stdout)
    assert result["status"] == "blocked" and result["release_authorized"] is False
    assert result["reason_code"] == reason and result.get("stage") == stage
    assert "private-sentinel" not in stdout
    if variable.startswith("FINAL_DELIVERY_"):
        assert json.loads(output.read_text()) == result
    else:
        assert not output.exists()


@pytest.mark.parametrize("restore_elapsed_ms", [None, 2650])
def test_cli_summary_labels_restore_timing_as_an_observation(tmp_path, monkeypatch, capsys, restore_elapsed_ms):
    output = tmp_path / "summary.json"
    summary = tmp_path / "step-summary.md"
    _cli_args(monkeypatch, output)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    result = {"status": "passed"}
    if restore_elapsed_ms is not None:
        result["restore_verification_elapsed_ms"] = restore_elapsed_ms
    monkeypatch.setattr(delivery_cli, "verify_final_delivery", lambda **kwargs: result)
    assert delivery_cli.main() == 0
    assert json.loads(capsys.readouterr().out) == json.loads(output.read_text()) == result
    markdown = summary.read_text()
    if restore_elapsed_ms is None:
        assert "未记录恢复核验耗时" in markdown
    else:
        assert "**2650 毫秒**" in markdown and "不用于判定 RTO、RPO 或发布资格" in markdown


@pytest.mark.parametrize("error,reason", [
    (ValueError("final_delivery_gate_failed"), "final_delivery_gate_failed"),
    (ValueError("handoff_restore_observation_mismatch"), "handoff_restore_observation_mismatch"),
    (ValueError("secret-token /customer/path"), "final_delivery_input_or_runtime_invalid"),
    (KeyError("secret-token"), "final_delivery_input_or_runtime_invalid"),
])
def test_failure_summary_is_redacted_and_retained(tmp_path, monkeypatch, capsys, error, reason):
    output = tmp_path / "summary.json"
    _cli_args(monkeypatch, output)
    def fail(**kwargs):
        raise error
    monkeypatch.setattr(delivery_cli, "verify_final_delivery", fail)
    assert delivery_cli.main() == 1
    stdout = capsys.readouterr().out
    result = json.loads(stdout)
    assert json.loads(output.read_text()) == result
    assert result["reason_code"] == reason
    if reason == "final_delivery_gate_failed":
        assert result["stage"] == "release_gate"
    elif reason == "handoff_restore_observation_mismatch":
        assert result["stage"] == "handoff"
        assert "签名备份封套" in result["action"]
    else:
        assert "stage" not in result
    assert all(result[key] is False for key in ("identity_verified", "release_authorized", "deployment_performed"))
    assert "secret-token" not in stdout and "/customer/path" not in stdout


def test_failure_does_not_overwrite_existing_summary(tmp_path, monkeypatch, capsys):
    output = tmp_path / "summary.json"
    output.write_text("original")
    _cli_args(monkeypatch, output)
    assert delivery_cli.main() == 1
    assert output.read_text() == "original"
    assert json.loads(capsys.readouterr().out)["reason_code"] == "final_delivery_output_exists"


def test_failure_with_unwritable_output_still_reports_safely(tmp_path, monkeypatch, capsys):
    _cli_args(monkeypatch, tmp_path / "missing" / "summary.json")
    def fail(**kwargs):
        raise ValueError("secret-token")
    monkeypatch.setattr(delivery_cli, "verify_final_delivery", fail)
    assert delivery_cli.main() == 1
    assert json.loads(capsys.readouterr().out)["reason_code"] == "final_delivery_input_or_runtime_invalid"


@pytest.fixture
def trust_checkout(tmp_path):
    root = tmp_path / "checkout"
    root.mkdir()
    def git(*args):
        return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()
    git("init")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "Test")
    first, second = root / "evidence.json", root / "signoff.json"
    first.write_text('{"key":"one"}')
    second.write_text('{"key":"two"}')
    git("add", "evidence.json", "signoff.json")
    git("commit", "-m", "test")
    destination = tmp_path / "snapshots"
    destination.mkdir()
    return root, first, second, git("rev-parse", "HEAD"), destination


def test_committed_trust_is_snapshotted(trust_checkout):
    root, first, second, commit, destination = trust_checkout
    snapshots = delivery_cli._snapshot_committed_trust(root, (first, second), commit, destination)
    first.write_text("changed after snapshot")
    assert snapshots[0].read_text() == '{"key":"one"}'
    assert snapshots[1].read_text() == '{"key":"two"}'


@pytest.mark.parametrize("mutation", ["modified", "untracked", "symlink", "wrong-commit", "outside"])
def test_committed_trust_rejects_drift(trust_checkout, tmp_path, mutation):
    root, first, second, commit, destination = trust_checkout
    if mutation == "modified":
        first.write_text("modified")
    elif mutation == "untracked":
        first = root / "untracked.json"
        first.write_text("untracked")
    elif mutation == "symlink":
        first = root / "alias.json"
        first.symlink_to(second)
    elif mutation == "wrong-commit":
        commit = "0" * 40
    else:
        first = tmp_path / "outside.json"
        first.write_text("outside")
    with pytest.raises(ValueError, match="final_delivery_trust_commit_invalid"):
        delivery_cli._snapshot_committed_trust(root, (first, second), commit, destination)


def test_cli_uses_committed_trust_snapshots(trust_checkout, monkeypatch, tmp_path, capsys):
    root, first, second, commit, _ = trust_checkout
    _cli_args(monkeypatch, tmp_path / "summary.json")
    step_summary = tmp_path / "step-summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(step_summary))
    sys.argv.extend(["--repository-trust-root", str(root)])
    sys.argv[sys.argv.index("--commit-sha") + 1] = commit
    sys.argv[sys.argv.index("--evidence-trust") + 1] = str(first)
    sys.argv[sys.argv.index("--signoff-trust") + 1] = str(second)
    def verify(**kwargs):
        assert kwargs["evidence_trust"] != first
        assert kwargs["evidence_trust"].read_bytes() == first.read_bytes()
        assert kwargs["signoff_trust"].read_bytes() == second.read_bytes()
        return {"status": "passed", "adapter_config_review": {
            "oidc": {"status": "matched_independent_expectation", "sha256": "b" * 64},
            "backup": {"status": "source_reported_only", "sha256": "c" * 64},
        }}
    monkeypatch.setattr(delivery_cli, "verify_final_delivery", verify)
    assert delivery_cli.main() == 0
    assert json.loads(capsys.readouterr().out)["status"] == "passed"
    markdown = step_summary.read_text()
    assert "OIDC配置：与独立批准值一致" in markdown and "备份恢复配置：仅来源报告" in markdown
    assert "b" * 64 not in markdown and "c" * 64 not in markdown


@pytest.mark.parametrize("delivery,file_name,execution_id", [
    ("bound", "resume-summary.json", None),
    ("bound", "reception.json", "previous-attempt"),
    (None, "reception.json", "invented-attempt"),
], indirect=["delivery"])
def test_final_delivery_rejects_inconsistent_resume_execution(delivery, file_name, execution_id):
    args, resume, _ = delivery
    payload = json.loads(resume.files[file_name])
    if execution_id is None:
        payload.pop("execution_id")
    else:
        payload["execution_id"] = execution_id
    resume.files[file_name] = json.dumps(payload)
    resume.repack()
    with pytest.raises(ValueError, match="^final_delivery_resume_execution_mismatch$"):
        verify_final_delivery(**{**args, "resume_request": resume.request})


@pytest.mark.parametrize("delivery", ["bound"], indirect=True)
@pytest.mark.parametrize("field,value", [
    ("review_receipt_hash", None), ("review_receipt_hash", "f" * 64),
    ("handoff_hash", "a" * 64), ("repository", "another/platform"),
])
def test_final_delivery_checks_review_reception_against_frozen_files(delivery, field, value):
    args, resume, _ = delivery
    reception = json.loads(resume.files["reception.json"])
    if value is None:
        reception.pop(field)
    else:
        reception[field] = value
    resume.files["reception.json"] = json.dumps(reception)
    resume.repack()
    with pytest.raises(ValueError, match="^final_delivery_review_reception_mismatch$"):
        verify_final_delivery(**{**args, "resume_request": resume.request})


def test_final_delivery_rejects_stale_chain_under_configured_window(delivery):
    args, _, _ = delivery
    fresh = verify_final_delivery(**{**args, "now": NOW + timedelta(minutes=2)}, max_age_hours=1)
    assert fresh["status"] == "passed" and fresh["max_age_hours"] == 1
    assert fresh["final_acceptance_evidence_max_age_hours"] == 1
    later = {**args, "now": NOW + timedelta(hours=1, seconds=1)}
    assert verify_final_delivery(**later)["status"] == "passed"
    with pytest.raises(ValueError, match="^handoff_readiness_invalid$"):
        verify_final_delivery(**later, max_age_hours=1)


@pytest.mark.parametrize("value", ["0", "169", "invalid"])
def test_invalid_delivery_window_is_reported_without_accessing_sources(monkeypatch, tmp_path, capsys, value):
    output = tmp_path / "summary.json"
    _cli_args(monkeypatch, output)
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--max-age-hours", value])
    monkeypatch.delenv("FINAL_DELIVERY_RESUME_REQUEST")
    assert delivery_cli.main() == 1
    result = json.loads(capsys.readouterr().out)
    assert result["reason_code"] == "final_delivery_max_age_invalid"
    assert result == json.loads(output.read_text())


@pytest.mark.parametrize("delivery", ["short-window"], indirect=True)
def test_final_delivery_cannot_widen_resumed_evidence_window(delivery):
    args, _, _ = delivery
    with pytest.raises(ValueError, match="^final_delivery_resume_max_age_mismatch$"):
        verify_final_delivery(**args)
    assert verify_final_delivery(**args, max_age_hours=1)["status"] == "passed"
