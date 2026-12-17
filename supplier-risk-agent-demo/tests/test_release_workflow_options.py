from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
from textwrap import dedent

import pytest

from scripts.release_workflow_options import BOOLEAN_OPTIONS, STRING_OPTIONS, load_release_options, main


def test_empty_and_documented_options_are_valid():
    assert load_release_options("{}") == {}
    path = Path(__file__).resolve().parents[1] / "docs/evidence-templates/release-workflow-options-v1.json"
    options = load_release_options(path.read_text())
    assert set(options) == BOOLEAN_OPTIONS | STRING_OPTIONS | {"customer_artifact_request", "customer_evidence_source", "release_batch_id"}
    assert options["customer_artifact_request"] is None
    assert options["customer_evidence_source"] == "auto"
    for key in BOOLEAN_OPTIONS:
        assert options[key] is False


@pytest.mark.parametrize("raw,reason", [
    ("invalid", "json_invalid"), ("[]", "fields_invalid"), ('{"typo":true}', "fields_invalid"),
    ('{"require_signed_evidence":"true"}', "boolean_invalid"), ('{"require_signed_evidence":1}', "boolean_invalid"),
    ('{"require_independent_review":"\"; echo injected"}', "json_invalid"),
    ('{"customer_execution_receipt":false}', "string_invalid"),
    ('{"customer_evidence_dir":"../outside"}', "path_invalid"), ('{"customer_evidence_dir":"/absolute"}', "path_invalid"),
    ('{"customer_evidence_dir":"C:/outside"}', "path_invalid"), ('{"customer_evidence_dir":"a\\\\b"}', "path_invalid"),
    ('{"release_archive_id":"injected\\nline"}', "string_invalid"),
    ('{"prepare_customer_review":true,"release_review_receipt":"review.json"}', "preparation_review_conflict"),
])
def test_bad_options_are_rejected_before_release_shell(raw, reason):
    with pytest.raises(ValueError, match=reason):
        load_release_options(raw)


@pytest.mark.parametrize("digest,paths,reason", [
    ("A" * 64, True, "intake_manifest_hash_invalid"),
    ("a" * 64, False, "intake_manifest_paths_missing"),
    ("a" * 64, True, None),
])
def test_file_intake_digest_requires_the_corresponding_paths(digest, paths, reason):
    options = {"customer_intake_manifest_hash": digest}
    if paths:
        options.update(customer_intake_manifest="evidence/intake-manifest.json", customer_evidence_dir="evidence")
    if reason:
        with pytest.raises(ValueError, match=reason):
            load_release_options(json.dumps(options))
    else:
        assert load_release_options(json.dumps(options)) == options


def test_options_cli_reports_keys_without_echoing_values(monkeypatch, capsys):
    monkeypatch.setenv("RELEASE_WORKFLOW_OPTIONS", '{"release_archive_id":"customer-reference"}')
    assert main() == 0
    assert json.loads(capsys.readouterr().out) == {"status": "validated", "option_keys": ["release_archive_id"]}
    monkeypatch.setenv("RELEASE_WORKFLOW_OPTIONS", '{"require_signed_evidence":"private-value"}')
    assert main() == 1
    assert "private-value" not in capsys.readouterr().out


@pytest.mark.parametrize(("probe_db", "options", "missing"), [
    ("false", {}, ["preflight_probe_database", "release_options.preflight_probe_oidc", "release_options.release_review_receipt"]),
    ("true", {"preflight_probe_oidc": True}, ["release_options.release_review_receipt"]),
    ("true", {"preflight_probe_oidc": True, "prepare_customer_review": True}, []),
    ("true", {"preflight_probe_oidc": True, "release_review_receipt": "review.json"}, []),
])
def test_production_dispatch_requires_explicit_probes_and_review_for_final_gate(monkeypatch, capsys, tmp_path, probe_db, options, missing):
    monkeypatch.setenv("RELEASE_DISPATCH_TARGET", "production")
    monkeypatch.setenv("RELEASE_DISPATCH_PROBE_DATABASE", probe_db)
    monkeypatch.setenv("RELEASE_WORKFLOW_OPTIONS", json.dumps(options))
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert main() == bool(missing)
    result = json.loads(capsys.readouterr().out)
    if missing:
        assert result == {"status": "blocked", "reason_code": "production_dispatch_inputs_missing", "missing": missing}
        assert all(f"`{key}`" in summary.read_text() for key in missing)
    else:
        assert result["status"] == "validated"
        assert not summary.exists()


def test_workflow_declares_only_ten_inputs_and_references_supported_options():
    path = Path(__file__).resolve().parents[2] / ".github/workflows/platform-quality.yml"
    content = path.read_text()
    header = content.split("permissions:", 1)[0]
    declared = set(re.findall(r"^      (\w+):$", header, re.M))
    assert len(declared) == 10
    assert set(re.findall(r"inputs\.(\w+)", content)) <= declared
    configured = set(re.findall(r"fromJSON\(inputs.release_options \|\| '\{\}'\)\.(\w+)", content))
    assert configured == BOOLEAN_OPTIONS | STRING_OPTIONS
    readiness = content.split("  pilot-readiness:", 1)[1].split("  pilot-release-gate:", 1)[0]
    gate = content.split("  pilot-release-gate:", 1)[1]
    for job in (readiness, gate):
        assert job.index("Validate Release Workflow Options") < job.index("Receive Pinned Customer Artifact")
        assert "actions: read" in job
        assert "--expected-commit-sha \"$GITHUB_SHA\"" in job
        assert "--github-output \"$GITHUB_OUTPUT\"" in job
    assert "CUSTOMER_ARTIFACT_REQUEST: ${{ needs.release-context.outputs.customer_artifact_request }}" in readiness
    assert "fromJSON(vars.CUSTOMER_EVIDENCE_ARTIFACT_REQUEST" not in content
    assert content.count("vars.CUSTOMER_EVIDENCE_ARTIFACT_REQUEST") == 1
    for job in ("backend-and-schema", "postgres-schema", "container-build", "pilot-readiness"):
        match = re.search(rf"^  {job}:\n(.*?)(?=^  [\w-]+:\n|\Z)", content, re.M | re.S)
        assert "needs: [release-context" in match[1]
        assert "RELEASE_BATCH_ID: ${{ needs.release-context.outputs.release_batch_id }}" in match[1]
    assert "release_batch_id: ${{ needs.release-context.outputs.release_batch_id }}" in readiness
    assert "RELEASE_BATCH_ID: ${{ needs.pilot-readiness.outputs.release_batch_id }}" in gate
    assert "${RELEASE_BATCH_ID:?Missing frozen release batch}" in readiness and "${RELEASE_BATCH_ID:?Missing frozen release batch}" in gate
    context = content.split("  release-context:", 1)[1].split("  python-runtime-matrix:", 1)[0]
    for kind in ("OIDC", "BACKUP"):
        variable = f"vars.CUSTOMER_EXPECTED_{kind}_CONFIG_SHA256"
        assert variable in context and content.count(variable) == 1
    assert 'FROZEN_ADAPTER_CONFIG_EXPECTATIONS: ${{ needs.release-context.outputs.adapter_config_expectations }}' in readiness
    for job in (readiness, gate):
        assert '--frozen-adapter-config-expectations "$FROZEN_ADAPTER_CONFIG_EXPECTATIONS"' in job
        assert "${FROZEN_ADAPTER_CONFIG_EXPECTATIONS:?Missing frozen adapter config expectations}" in job
    assert content.count("vars.CUSTOMER_EVIDENCE_WORKFLOW_ID") == 1
    assert "CUSTOMER_TRUSTED_WORKFLOW_ID: ${{ needs.release-context.outputs.trusted_workflow_id }}" in readiness
    assert "CUSTOMER_TRUSTED_WORKFLOW_ID: ${{ needs.pilot-readiness.outputs.customer_artifact_workflow_id }}" in gate
    assert "CUSTOMER_ARTIFACT_REQUEST: ${{ needs.pilot-readiness.outputs.customer_artifact_request }}" in gate
    assert "CUSTOMER_ARTIFACT_REQUEST: ${{ vars.CUSTOMER_EVIDENCE_ARTIFACT_REQUEST }}" not in gate
    assert 'args+=(--release-batch-id "run-' not in gate
    for line in gate.splitlines():
        if line.startswith("        if:") and "always()" in line:
            assert "steps.release_options.outcome == 'success'" in line
    assert "--prepare-review" in gate
    assert "customer_review_handoff" in gate
    assert gate.index("Capture Runtime Identity Evidence") < gate.index("Prepare Independent Review Handoff")
    assert "if: ${{ fromJSON(inputs.release_options || '{}').prepare_customer_review != true }}" in gate
    assert content.count("EVIDENCE_TENANT_ID: ${{ inputs.release_tenant_id }}") == 6  # five CI envelopes plus runtime capture


@pytest.mark.parametrize("target,enforce,require_intake,expected_flags", [
    ("pilot", "false", "false", []),
    ("pilot", "true", "false", ["--strict"]),
    ("pilot", "true", "true", ["--strict", "--require-intake-manifest"]),
    ("production", "true", "false", ["--strict"]),
])
def test_release_dispatch_checks_target_before_customer_probes(tmp_path, target, enforce, require_intake, expected_flags):
    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/platform-quality.yml").read_text()
    readiness, gate = workflow.split("  pilot-readiness:\n", 1)[1].split("  pilot-release-gate:\n", 1)
    build_step = readiness.split("- name: Build Pilot Readiness Report\n", 1)[1].split("      - name:", 1)[0]
    preflight_step = gate.split("- name: Customer Pilot Preflight\n", 1)[1]
    preflight_condition = preflight_step.split("if: ${{ ", 1)[1].split(" }}", 1)[0]
    assert preflight_condition in build_step.split("REQUIRE_CUSTOMER_INTAKE:", 1)[1].splitlines()[0]
    run = dedent(build_step.split("        run: |\n", 1)[1])
    args = subprocess.run(
        ["bash", "-ec", 'python() { printf "%s\\n" "$@"; }\n' + run],
        cwd=tmp_path, env={"PATH": "/usr/bin:/bin", "PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS": "24", "RELEASE_TARGET": target,
                          "ENFORCE_RELEASE_GATE": enforce, "REQUIRE_CUSTOMER_INTAKE": require_intake,
                          "CUSTOMER_INTAKE_MANIFEST": "chosen/intake-manifest.json",
                          "CUSTOMER_INTAKE_MANIFEST_HASH": "a" * 64},
        check=True, capture_output=True, text=True, timeout=5,
    ).stdout.splitlines()
    assert args[args.index("--intake-target") + 1] == target
    assert args[args.index("--expected-intake-manifest-hash") + 1] == "a" * 64
    assert "outputs.customer_intake_manifest_hash" in build_step
    assert [arg for arg in args if arg in {"--strict", "--require-intake-manifest"}] == expected_flags
    assert "needs.pilot-readiness.result == 'success'" in gate.split("    steps:\n", 1)[0]
    assert "always() && steps.readiness_safety.outcome == 'success'" in readiness


@pytest.mark.parametrize("summary_path", ["", "_customer-evidence/runner-summary.json"])
def test_release_workflow_forwards_received_evidence(summary_path):
    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/platform-quality.yml").read_text()
    gate = workflow.split("  pilot-release-gate:\n", 1)[1]
    steps = dict(re.findall(r"^      - name: ([^\n]+)\n(.*?)(?=^      - name: |\Z)", gate, re.M | re.S))

    def argv(step, *, bundle_path="", pinned_request="", frozen_configs=""):
        run = dedent(steps[step].split("        run: |\n", 1)[1])
        run = re.sub(r"\$\{\{.*?\}\}", "false", run)
        result = subprocess.run(
            ["bash", "-ec", "exec 3>&1\npython() { printf '%s\\n' \"$@\" >&3; }\n" + run],
            env={"PATH": "/usr/bin:/bin", "PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS": "24", "CUSTOMER_RUNNER_SUMMARY": summary_path,
                 "PINNED_CUSTOMER_ARTIFACT_REQUEST": pinned_request, "FROZEN_ADAPTER_CONFIG_EXPECTATIONS": frozen_configs,
                 "CUSTOMER_EXECUTION_ID": "gha-223-2", "RELEASE_BUNDLE_VERIFICATION": bundle_path,
                 "CUSTOMER_EVIDENCE_DIR": "chosen", "CUSTOMER_INTAKE_MANIFEST": "chosen/intake-manifest.json",
                 "CUSTOMER_INTAKE_MANIFEST_HASH": "a" * 64},
            capture_output=True, text=True, timeout=5, check=True,
        )
        return result.stdout.splitlines()

    preflight = argv("Customer Pilot Preflight")
    assert preflight[preflight.index("--execution-id") + 1] == "gha-223-2"
    assert "outputs.customer_execution_id" in steps["Customer Pilot Preflight"]
    assert preflight[preflight.index("--expected-intake-manifest-hash") + 1] == "a" * 64
    assert "outputs.customer_intake_manifest_hash" in steps["Customer Pilot Preflight"]
    handoff_step = "Prepare Independent Review Handoff (No Release Approval)"
    assert "steps.customer_artifact.outputs.adapter_config_expectations" in steps[handoff_step]
    assert "needs.pilot-readiness.outputs.customer_artifact_request" in steps[handoff_step]
    handoff_args = argv(handoff_step)
    assert handoff_args[handoff_args.index("--expected-intake-manifest-hash") + 1] == "a" * 64
    config_option = "--frozen-adapter-config-expectations"
    assert config_option not in argv(handoff_step)
    for frozen in ("", "{}", '{"oidc":"' + "a" * 64 + '"}'):
        args = argv(handoff_step, pinned_request="{}", frozen_configs=frozen)
        assert args[args.index(config_option) + 1] == frozen

    for step, argument in {
        "Prepare Independent Review Handoff (No Release Approval)": "customer_runner_summary=",
        "Assemble Release Evidence Bundle and Archive": "",
        "Verify Customer Artifact Upload Safety": "customer-runner-summary=",
        "Reconcile Release Evidence": "",
    }.items():
        assert "outputs.customer_runner_summary" in steps[step]
        args = argv(step)
        if summary_path:
            assert argument + "../" + summary_path in args
        else:
            assert not any("runner-summary" in value or "runner_summary" in value for value in args)
    reconciliation = argv("Reconcile Release Evidence")
    assert reconciliation[reconciliation.index("--postgres-evidence") + 1] == "release-evidence/postgres-business-regression.json"
    assert reconciliation[reconciliation.index("--execution-id") + 1] == "gha-223-2"
    assert "outputs.customer_execution_id" in steps["Reconcile Release Evidence"]
    assert "outputs.customer_execution_id" in steps["Enforce Release Gate"]
    assert "--execution-id" not in argv("Enforce Release Gate")
    gate = argv("Enforce Release Gate", bundle_path="bundle.json")
    assert gate[gate.index("--execution-id") + 1] == "gha-223-2"


def test_failed_customer_preflight_report_can_be_uploaded_only_after_safety_check(tmp_path):
    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/platform-quality.yml").read_text()
    gate = workflow.split("  pilot-release-gate:\n", 1)[1]
    steps = dict(re.findall(r"^      - name: ([^\n]+)\n(.*?)(?=^      - name: |\Z)", gate, re.M | re.S))
    safety = steps["Verify Customer Preflight Artifact Safety"]
    upload = steps["Upload Customer Pilot Preflight"]
    assert "steps.customer_preflight.outcome == 'failure'" in safety
    assert "steps.preflight_safety.outcome == 'success'" in upload
    assert "inputs.require_bundle_verification" not in upload
    report = tmp_path / "release-evidence" / "customer-pilot-preflight.json"
    report.parent.mkdir()
    run = dedent(safety.split("        run: |\n", 1)[1])
    env = {"PATH": str(Path(sys.executable).parent) + ":/usr/bin:/bin",
           "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    report.write_text(json.dumps({"status": "blocked", "failed": ["deployment_identity"]}))
    result = subprocess.run(["bash", "-ec", run], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=5)
    assert result.returncode == 0
    report.write_text(json.dumps({"status": "blocked", "client_secret": "synthetic-private-value"}))
    result = subprocess.run(["bash", "-ec", run], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=5)
    assert result.returncode == 1
    assert "failed artifact safety checks" in result.stdout
    assert "synthetic-private-value" not in result.stdout + result.stderr


def test_production_gate_uses_current_run_bundle_and_archive_when_optional_inputs_are_off():
    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/platform-quality.yml").read_text()
    step = workflow.split("- name: Enforce Release Gate\n", 1)[1].split("\n      - name:", 1)[0]
    run = dedent(step.split("        run: |\n", 1)[1])
    run = re.sub(r"\$\{\{ (.*?) \}\}", lambda match: (
        "production" if match[1] == "inputs.release_target" else
        "true" if "inputs.release_target == 'production'" in match[1] else "false"
    ), run)
    result = subprocess.run(
        ["bash", "-ec", "python() { printf '%s\\n' \"$@\"; }\n" + run],
        env={"PATH": "/usr/bin:/bin", "PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS": "24", "RELEASE_BUNDLE_VERIFICATION": "previous-bundle.json",
             "CUSTOMER_EXECUTION_ID": "gha-223-2"},
        check=True, capture_output=True, text=True, timeout=5,
    )
    args = result.stdout.splitlines()
    assert args[args.index("--bundle-verification") + 1] == "release-evidence/release-bundle-verification.json"
    assert args[args.index("--archive-manifest") + 1] == "release-evidence/release-archive-manifest.json"
    assert args[args.index("--execution-id") + 1] == "gha-223-2"


@pytest.mark.parametrize(("step_name", "module"), [
    ("Build Pilot Readiness Report", "pilot_readiness"),
    ("Assemble Release Evidence Bundle and Archive", "customer_pilot_release"),
    ("Reconcile Release Evidence", "reconcile_release_evidence"),
    ("Enforce Release Gate", "pilot_release_gate"),
])
@pytest.mark.parametrize("configured", ["", "168", "2"])
def test_platform_quality_passes_common_evidence_age(tmp_path, step_name, module, configured):
    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/platform-quality.yml").read_text()
    step = workflow.split(f"- name: {step_name}\n", 1)[1].split("      - name:", 1)[0]
    assert workflow.count("vars.PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS") == 1
    assert "PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS: ${{ needs.release-context.outputs.release_evidence_max_age_hours }}" in workflow
    assert "PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS: ${{ needs.pilot-readiness.outputs.release_evidence_max_age_hours }}" in workflow
    run = re.sub(r"\$\{\{.*?\}\}", "false", dedent(step.split("        run: |\n", 1)[1]))
    result = subprocess.run(
        ["bash", "-ec", 'python() { printf "%s\\n" "$@"; }\n' + run],
        cwd=tmp_path, env={"PATH": "/usr/bin:/bin", "PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS": configured},
        capture_output=True, text=True, timeout=5,
    )
    if not configured:
        assert result.returncode != 0 and "Missing frozen evidence max age" in result.stderr
        return
    assert result.returncode == 0, result.stderr
    args = result.stdout.splitlines()
    assert args[:2] == ["-m", f"scripts.{module}"]
    assert [arg for arg in args if arg.startswith("--max-age-hours")] == [f"--max-age-hours={configured}"]


@pytest.mark.parametrize(("module", "required"), [
    ("pilot_readiness", []),
    ("customer_pilot_release", [
        "--readiness-report", "missing.json", "--preflight-report", "missing.json",
        "--evidence-dir", ".", "--intake-manifest", "missing.json", "--bundle-output", "bundle.json",
    ]),
    ("reconcile_release_evidence", ["--bundle-verification", "missing.json", "--readiness-report", "missing.json"]),
    ("pilot_release_gate", ["--report", "missing.json"]),
])
@pytest.mark.parametrize("invalid", ["0", "169", "invalid-private-value"])
def test_release_commands_reject_invalid_evidence_age_before_reading_files(tmp_path, module, required, invalid):
    result = subprocess.run(
        [sys.executable, "-m", f"scripts.{module}", *required, f"--max-age-hours={invalid}"],
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
        cwd=tmp_path, capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 2
    assert "证据有效期须为 1 至 168 小时的整数" in result.stderr
    assert "invalid-private-value" not in result.stderr + result.stdout
    assert not list(tmp_path.iterdir())


def test_failed_reconciliation_is_retained_only_after_safety_check(tmp_path):
    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/platform-quality.yml").read_text()
    gate = workflow.split("  pilot-release-gate:\n", 1)[1]
    steps = dict(re.findall(r"^      - name: ([^\n]+)\n(.*?)(?=^      - name: |\Z)", gate, re.M | re.S))
    for name in ("Reconcile Release Evidence", "Upload Release Bundle Verification", "Upload Release Archive Manifest"):
        assert "steps.artifact_safety.outcome == 'success'" in steps[name].split("        if:", 1)[1].splitlines()[0]
    safety = steps["Verify Reconciliation Report Safety"]
    assert "steps.reconciliation.outcome == 'failure'" in safety
    assert "steps.reconciliation_safety.outcome == 'success'" in steps["Upload Release Evidence Reconciliation"]
    assert "--strict" in safety
    from scripts.verify_release_artifact_safety import verify_artifacts
    report = tmp_path / "release-evidence-reconciliation.json"
    for value, status in (
        ({"status": "blocked", "failures": ["signature not verified"]}, "passed"),
        ({"status": "blocked", "diagnostic": "/private/report.json"}, "blocked"),
    ):
        report.write_text(json.dumps(value))
        assert verify_artifacts({"reconciliation": report})["status"] == status


def test_customer_diagnostic_uploads_require_their_own_safety_check(tmp_path):
    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/platform-quality.yml").read_text()
    gate = workflow.split("  pilot-release-gate:\n", 1)[1]
    steps = dict(re.findall(r"^      - name: ([^\n]+)\n(.*?)(?=^      - name: |\Z)", gate, re.M | re.S))
    safety = steps["Verify Customer Artifact Upload Safety"]
    assert "!cancelled()" in safety and "steps.release_options.outcome == 'success'" in safety
    for name in (
        "Customer Runner Summary", "Customer Pilot Acceptance", "Customer Acceptance SLA Policy",
        "Customer Intake Manifest", "Trusted Signing Directory", "Customer Custody Manifest",
        "Customer Execution Chain", "Customer Rehearsal Verification", "Customer Execution Receipt",
        "Release Review Receipt", "Release Event Log",
    ):
        upload = steps["Upload " + name]
        assert "steps.customer_upload_safety.outcome == 'success'" in upload
        assert "if-no-files-found: error" in upload
    assert "steps.runtime_identity_safety.outcome == 'success'" in steps["Upload Runtime Identity Evidence"]
    assert "steps.preflight_safety.outcome == 'success'" in steps["Upload Customer Pilot Preflight"]
    assert "steps.customer_upload_safety.outcome == 'success'" in steps["Verify Release Artifact Safety"]

    workspace = tmp_path / "workspace"
    cwd = workspace / "app"
    cwd.mkdir(parents=True)
    report = workspace / "acceptance.json"
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text('{"status":"blocked"}')
    (workspace / "symlink.json").symlink_to(elsewhere)
    (workspace / "acceptance[1].json").write_text('{"status":"blocked"}')
    run = dedent(safety.split("        run: |\n", 1)[1])
    env = {"PATH": str(Path(sys.executable).parent) + ":/usr/bin:/bin",
           "PYTHONPATH": str(Path(__file__).resolve().parents[1])}

    for filename, payload, code in (
        ("", {}, 0),
        ("acceptance.json", {"status": "blocked"}, 0),
        ("acceptance.json", {"status": "blocked", "details": "/synthetic/private"}, 1),
        ("acceptance[1].json", {}, 1),
        ("missing.json", {}, 1),
        ("symlink.json", {}, 1),
    ):
        report.write_text(json.dumps(payload))
        result = subprocess.run(["bash", "-ec", run], cwd=cwd,
                                env={**env, "CUSTOMER_ACCEPTANCE": filename},
                                capture_output=True, text=True, timeout=5)
        assert result.returncode == code
        assert "/synthetic/private" not in result.stdout + result.stderr
        if code:
            assert "Customer artifact uploads blocked by safety checks" in result.stdout


@pytest.mark.parametrize("step, env, expected, excluded", [
    ("Summarize Release Readiness", {"RECEPTION_OUTCOME": "failure"},
     ["客户工件接收失败", "未确认就绪报告已上传"], ["可下载本次运行", "就绪任务通过"]),
    ("Summarize Release Readiness", {"READINESS_OUTCOME": "failure", "REPORT_UPLOAD_OUTCOME": "success"},
     ["严格就绪检查失败", "后续发布门禁不会执行", "可下载本次运行"], ["就绪任务通过"]),
    ("Summarize Release Gate", {"PREPARE_REVIEW": "true", "REVIEW_UPLOAD": "success", "JOB_STATUS": "success"},
     ["独立复核材料已上传", "未执行发布门禁", "customer-review-handoff"], ["技术发布门禁通过"]),
    ("Summarize Release Gate", {"GATE_OUTCOME": "skipped", "PREFLIGHT_OUTCOME": "failure", "PREFLIGHT_UPLOAD": "success"},
     ["发布门禁未执行", "客户预检：", "customer-pilot-preflight"], ["技术发布门禁通过"]),
    ("Summarize Release Gate", {"RECONCILIATION_OUTCOME": "failure", "RECONCILIATION_SAFETY": "failure"},
     ["对账未通过", "对账报告未通过安全检查"], ["可下载", "技术发布门禁通过"]),
    ("Summarize Release Gate", {"GATE_OUTCOME": "failure"},
     ["发布门禁未通过"], ["技术发布门禁通过"]),
    ("Summarize Release Gate", {"GATE_OUTCOME": "success", "JOB_STATUS": "success"},
     ["技术发布门禁通过", "没有执行部署", "未核验独立后置签收"], ["未确认通过"]),
    ("Summarize Release Gate", {"GATE_OUTCOME": "success", "JOB_STATUS": "failure"},
     ["发布门禁未确认通过"], ["技术发布门禁通过"]),
])
def test_release_workflow_summary_reports_actual_outcomes(tmp_path, step, env, expected, excluded):
    source = (Path(__file__).resolve().parents[2] / ".github/workflows/platform-quality.yml").read_text()
    steps = dict(re.findall(r"^      - name: ([^\n]+)\n(.*?)(?=^      - name: |^  [\w-]+:|\Z)", source, re.M | re.S))
    block = steps[step]
    assert "!cancelled()" in block
    assert "job.status" in block
    if step == "Summarize Release Readiness":
        assert "steps.readiness_upload.outputs['artifact-id'] != ''" in block
    summary = tmp_path / "summary.md"
    code = dedent(block.split("        run: |\n", 1)[1])
    subprocess.run(
        ["bash", "-e", "-c", code], cwd=tmp_path, check=True, timeout=5,
        env={"PATH": "/usr/bin:/bin", "GITHUB_STEP_SUMMARY": str(summary),
             "CUSTOMER_SAFETY": "synthetic-sensitive-input", **env},
    )
    content = summary.read_text()
    assert all(marker in content for marker in expected)
    assert all(marker not in content for marker in [*excluded, "synthetic-sensitive-input"])
