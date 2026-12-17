"""Freeze the same evidence request for concurrent dispatch preparation."""
import json

import pytest

from scripts.customer_artifact_request import CUSTOMER_EVIDENCE_FILE_OPTIONS
from scripts.release_workflow_context import main, resolve_context
from scripts.release_workflow_options import PATH_OPTIONS


def request(batch, *, run=223, attempt=2):
    return {
        "request_version": "customer-artifact-request-v1",
        "run_id": run, "run_attempt": attempt, "artifact_id": 456,
        "artifact_name": f"customer-evidence-gha-{run}-{attempt}",
        "archive_sha256": "a" * 64, "release_batch_id": batch,
    }


@pytest.mark.parametrize(("event", "options", "legacy", "expected"), [
    ("workflow_dispatch", {"customer_artifact_request": request("current")}, json.dumps(request("old")), request("current")),
    ("workflow_dispatch", {"customer_artifact_request": request("current")}, "malformed legacy", request("current")),
    ("workflow_dispatch", {"customer_artifact_request": None}, json.dumps(request("old")), request("old")),
    ("workflow_dispatch", {}, "", None),
    ("push", {}, json.dumps(request("old")), None),
    ("pull_request", {"customer_artifact_request": request("current")}, "malformed legacy", None),
])
def test_explicit_dispatch_request_is_frozen_with_one_batch(event, options, legacy, expected):
    raw, batch, workflow = resolve_context(json.dumps(options), legacy, event=event, run_id="750", trusted_workflow_id="42")
    if expected is None:
        assert raw == "" and batch == "run-750" and not workflow
    else:
        assert json.loads(raw) == expected and batch == expected["release_batch_id"]
        assert "\n" not in raw and workflow == "42"


@pytest.mark.parametrize("legacy", [json.dumps(request("old")), "invalid old value"])
def test_files_mode_uses_existing_file_path_flow_without_consulting_legacy(legacy):
    options = {
        "customer_evidence_source": "files", "customer_evidence_dir": "evidence/candidate",
        "customer_intake_manifest": "evidence/candidate/intake-manifest.json", "customer_intake_manifest_hash": "a" * 64,
    }
    assert resolve_context(json.dumps(options), legacy, event="workflow_dispatch", run_id="750", trusted_workflow_id="42") == ("", "run-750", "")


@pytest.mark.parametrize("field", sorted(CUSTOMER_EVIDENCE_FILE_OPTIONS & PATH_OPTIONS))
def test_mixed_sources_fail_during_context_resolution(field):
    options = {"customer_evidence_source": "artifact", field: "checked-in/evidence.json"}
    with pytest.raises(ValueError, match="^mixed_customer_inputs$"):
        resolve_context(json.dumps(options), json.dumps(request("old")), event="workflow_dispatch", run_id="750", trusted_workflow_id="42")


def test_independent_governance_files_can_accompany_a_candidate_request():
    options = {"customer_evidence_source": "artifact", "customer_artifact_request": request("current"),
               "release_review_receipt": "governance/review.json", "customer_acceptance_sla_policy": "governance/sla.json"}
    raw, batch, workflow = resolve_context(json.dumps(options), "", event="workflow_dispatch", run_id="750", trusted_workflow_id="42")
    assert json.loads(raw) == request("current") and batch == "current" and workflow == "42"


@pytest.mark.parametrize(("options", "summary_hint"), [
    ({"customer_evidence_source": "artifact"}, "请提供本次候选请求"),
    ({"customer_evidence_source": "files", "customer_artifact_request": request("current")}, "已选择 files"),
    ({"customer_evidence_source": ["artifact"]}, "只接受 auto、artifact 或 files"),
    ({"customer_evidence_dir": "evidence", "customer_artifact_request": request("current")}, "不能同时使用"),
])
def test_source_selection_blocker_is_visible_before_evidence_jobs(options, summary_hint, tmp_path, monkeypatch, capsys):
    output, summary = tmp_path / "output", tmp_path / "summary"
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("GITHUB_RUN_ID", "750")
    monkeypatch.setenv("RELEASE_WORKFLOW_OPTIONS", json.dumps(options))
    monkeypatch.setenv("LEGACY_CUSTOMER_ARTIFACT_REQUEST", "")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert main() == 1
    assert json.loads(capsys.readouterr().out)["status"] == "blocked"
    assert summary_hint in summary.read_text() and not output.exists()


@pytest.mark.parametrize(("options", "reason"), [
    ('{"customer_artifact_request":{}}', "request_fields_invalid"),
    ('{"customer_artifact_request":"private-input"}', "release_options_customer_artifact_request_invalid"),
    ('{"customer_artifact_request":null,"customer_artifact_request":{}}', "release_options_json_invalid"),
    (json.dumps({"customer_artifact_request": {**request("current"), "artifact_name": "customer-evidence-request-gha-223-2"}}),
     "customer_evidence_artifact_name_invalid"),
])
def test_invalid_override_blocks_without_legacy_fallback(options, reason, tmp_path, monkeypatch, capsys):
    output, summary = tmp_path / "output", tmp_path / "summary"
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("GITHUB_RUN_ID", "750")
    monkeypatch.setenv("RELEASE_WORKFLOW_OPTIONS", options)
    monkeypatch.setenv("LEGACY_CUSTOMER_ARTIFACT_REQUEST", json.dumps(request("old")))
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert main() == 1
    stdout = capsys.readouterr().out
    assert json.loads(stdout)["reason_code"] == reason
    assert not output.exists()
    assert "customer_artifact_request" in summary.read_text()
    assert "private-input" not in stdout + summary.read_text()


@pytest.mark.parametrize(("source", "legacy"), [("files", "invalid legacy"), ("auto", "")])
def test_files_dispatch_keeps_preallocated_batch_across_release_runs(source, legacy):
    options = json.dumps({"customer_evidence_source": source,
                          "customer_evidence_dir": "evidence/customer-pilot", "release_batch_id": "pilot:cohort-007"})
    for run_id in ("750", "751"):
        assert resolve_context(options, legacy, event="workflow_dispatch", run_id=run_id, trusted_workflow_id="42") == ("", "pilot:cohort-007", "")
    assert resolve_context(options, legacy, event="push", run_id="752", trusted_workflow_id="42") == ("", "run-752", "")


@pytest.mark.parametrize("explicit_request", [False, True])
def test_selected_artifact_batch_must_match_independent_expected_batch(explicit_request):
    candidate = request("approved-batch")
    options = {"customer_evidence_source": "artifact", "release_batch_id": "approved-batch"}
    if explicit_request:
        options["customer_artifact_request"] = candidate
    legacy = "" if explicit_request else json.dumps(candidate)
    raw, batch, workflow = resolve_context(json.dumps(options), legacy, event="workflow_dispatch", run_id="750", trusted_workflow_id="42")
    assert json.loads(raw) == candidate and batch == "approved-batch" and workflow == "42"
    options["release_batch_id"] = "Approved-batch"
    with pytest.raises(ValueError, match="^release_context_batch_mismatch$"):
        resolve_context(json.dumps(options), legacy, event="workflow_dispatch", run_id="750", trusted_workflow_id="42")


@pytest.mark.parametrize("batch", [None, 7, " ", "a\nb", "a/b", "." + "a", "a" * 129])
def test_invalid_expected_batch_is_rejected_before_emitting_outputs(batch):
    with pytest.raises(ValueError, match="^release_options_batch_invalid$"):
        resolve_context(json.dumps({"release_batch_id": batch}), "", event="workflow_dispatch", run_id="750", trusted_workflow_id="42")


@pytest.mark.parametrize("workflow_id", ["", "0", "001", "42\nother=1", "actions.yml", "-42"])
def test_artifact_requires_independently_configured_workflow_before_export(tmp_path, monkeypatch, capsys, workflow_id):
    output, summary = tmp_path / "output", tmp_path / "summary"
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("GITHUB_RUN_ID", "750")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("CUSTOMER_TRUSTED_WORKFLOW_ID", workflow_id)
    monkeypatch.setenv("RELEASE_WORKFLOW_OPTIONS", json.dumps({"customer_artifact_request": request("current")}))
    assert main() == 1
    assert json.loads(capsys.readouterr().out)["reason_code"] == "release_context_workflow_id_invalid"
    assert not output.exists()
    assert "CUSTOMER_EVIDENCE_WORKFLOW_ID" in summary.read_text()


def test_files_does_not_require_source_workflow_approval():
    assert resolve_context('{"customer_evidence_source":"files"}', "invalid legacy",
                           event="workflow_dispatch", run_id="750", trusted_workflow_id="") == ("", "run-750", "")


@pytest.mark.parametrize(("source", "oidc", "backup", "expected"), [
    ("artifact", "", "", {}),
    ("artifact", "a" * 64, "b" * 64, {"oidc": "a" * 64, "backup": "b" * 64}),
    ("artifact", "", "b" * 64, {"backup": "b" * 64}),
    ("artifact", "private-invalid-value", "", None),
    ("artifact", "", "B" * 64, None),
    ("files", "private-invalid-value", "", ""),
])
def test_context_freezes_adapter_expectations_only_for_artifact_mode(
    source, oidc, backup, expected, tmp_path, monkeypatch, capsys,
):
    output, summary = tmp_path / "output", tmp_path / "summary.md"
    options = {"customer_evidence_source": source}
    if source == "artifact":
        options["customer_artifact_request"] = request("current")
    for key, value in {
        "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_RUN_ID": "750", "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(summary), "CUSTOMER_TRUSTED_WORKFLOW_ID": "42",
        "RELEASE_WORKFLOW_OPTIONS": json.dumps(options), "LEGACY_CUSTOMER_ARTIFACT_REQUEST": "",
        "CUSTOMER_EXPECTED_OIDC_CONFIG_SHA256": oidc, "CUSTOMER_EXPECTED_BACKUP_CONFIG_SHA256": backup,
    }.items():
        monkeypatch.setenv(key, value)
    assert main() == int(expected is None)
    if expected is None:
        assert not output.exists()
        assert json.loads(capsys.readouterr().out)["reason_code"] == "adapter_config_expectation_invalid"
        assert "private-invalid-value" not in summary.read_text()
    else:
        outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
        frozen = outputs["adapter_config_expectations"]
        assert (json.loads(frozen) if frozen else "") == expected


@pytest.mark.parametrize(("configured", "expected"), [
    ("", "168"), ("1", "1"), ("024", "24"), ("168", "168"),
    ("0", None), ("169", None), ("-2", None), (" 2", None), ("24\nvalue", None),
])
def test_context_freezes_and_validates_evidence_age(configured, expected, tmp_path, monkeypatch, capsys):
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("GITHUB_RUN_ID", "750")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("RELEASE_WORKFLOW_OPTIONS", '{"customer_evidence_source":"files"}')
    monkeypatch.setenv("PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS", configured)
    assert main() == int(expected is None)
    if expected is None:
        assert not output.exists()
        assert json.loads(capsys.readouterr().out)["reason_code"] == "release_context_max_age_invalid"
    else:
        assert f"release_evidence_max_age_hours={expected}" in output.read_text().splitlines()
