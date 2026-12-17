import hashlib
import json

import pytest

from scripts.evidence_envelope import canonical_json
from scripts.pilot_implementation_brief import build_brief, main, project_static_runner_report, runner_diagnostic_scope_hash
from test_postgres_business_evidence import passing_payload


def sealed(path, data):
    digest = hashlib.sha256(canonical_json(data).encode()).hexdigest()
    path.write_text(json.dumps({**data, "report_hash": digest}))
    return path


@pytest.mark.parametrize("probe_status", ["passed", "failed"])
def test_brief_separates_local_health_from_customer_work(tmp_path, probe_status):
    summary = sealed(tmp_path / "private-url.json", {
        "report_version": "local-postgres-acceptance-v1", "execution_scope": "owned-local-postgresql",
        "customer_evidence": False, "release_authorized": False, "status": "passed", "cluster_stopped": True,
        "summary": {"passed": 178}, "backup": {"status": "passed", "cases": 9},
        "release_context_error": "postgres_execution_source_not_clean", "private_notes": "example-private-value",
    })
    probe = sealed(tmp_path / "preflight.json", {
        "report_version": "customer-pilot-preflight-v1", "execution_scope": "local-postgresql-read-only",
        "customer_evidence": False, "release_authorized": False, "status": "incomplete" if probe_status == "passed" else "blocked",
        "failed": [] if probe_status == "passed" else ["database_probe"],
        "checks": [{"key": "database_probe", "status": probe_status, "reason": "private-value-from-probe"}],
    })
    pilot = build_brief(target="pilot", regression_path=summary, preflight_path=probe)
    production = build_brief(target="production", regression_path=summary, preflight_path=probe)
    assert "178 项测试通过" in pilot and "本机备份专项 9 项通过" in pilot
    expected = "本机探针通过" if probe_status == "passed" else "本机探针失败"
    for brief in (pilot, production):
        assert expected in brief and "在获批提交上重跑发布验收" in brief
        assert "客户交付：未在本简报核验" in brief and "待客户原件" in brief
        assert "private-" not in brief
    assert "待客户确认范围" in pilot
    assert "远端恢复并核对业务探针" in production


def test_brief_does_not_treat_corrupt_input_or_provided_customer_report_as_local_success(tmp_path):
    report = {
        "report_version": "customer-pilot-preflight-v1", "execution_scope": "local-postgresql-read-only",
        "customer_evidence": False, "release_authorized": False, "status": "incomplete", "failed": [],
        "checks": [{"key": "database_probe", "status": "passed"}],
    }
    p = sealed(tmp_path / "report.json", {**report, "customer_evidence": True})
    args = {"target": "pilot", "regression_path": None, "preflight_path": p}
    assert "无法核验" in build_brief(**args)
    sealed(p, report)
    p.write_text(p.read_text().replace('"passed"', '"not_run"'))
    assert "无法核验" in build_brief(**args)


def test_cli_preserves_preexisting_output(tmp_path, monkeypatch):
    target = tmp_path / "brief.md"
    target.write_text("previous")
    monkeypatch.setattr("sys.argv", ["pilot_implementation_brief", "--output", str(target)])
    assert main() == 2
    assert target.read_text() == "previous"


@pytest.mark.parametrize(("state", "label"), [
    ("current", "已核对当前必验场景"),
    ("older", "缺少当前必验场景"),
    ("invalid_execution", "原始执行未通过核验"),
    ("changed_bytes", "覆盖待核验"),
    ("different_context", "覆盖待核验"),
    ("missing", "覆盖待核验"),
    ("explicit", "已核对当前必验场景"),
])
def test_local_summary_distinguishes_counts_from_verified_coverage(tmp_path, state, label):
    execution = passing_payload()
    if state == "older":
        # Keep passing counts unchanged: a different test cannot stand in for a required one.
        for case in execution["cases"]:
            if case["nodeid"].endswith("::test_postgres_supplier_replay_to_approval_reference"):
                case["nodeid"] = case["nodeid"].replace("test_postgres_supplier_replay_to_approval_reference", "test_historical_extra_case")
    if state == "invalid_execution":
        execution["database_dialect"] = "sqlite"
    raw = json.dumps(execution).encode()
    summary = sealed(tmp_path / "summary.json", {
        "report_version": "local-postgres-acceptance-v1", "execution_scope": "owned-local-postgresql",
        "customer_evidence": False, "release_authorized": False, "status": "passed", "cluster_stopped": True,
        "summary": execution["summary"], "execution_sha256": hashlib.sha256(raw).hexdigest(),
        "execution_context": passing_payload()["execution_context"] if state == "different_context" else execution["execution_context"],
    })
    raw_path = tmp_path / ("relocated-private.json" if state == "explicit" else "postgres-business-execution.json")
    if state != "missing":
        raw_path.write_bytes(raw + (b"\n" if state == "changed_bytes" else b""))
    brief = build_brief(target="pilot", regression_path=summary, preflight_path=None,
                        execution_path=raw_path if state == "explicit" else None)
    assert label in brief
    assert ("已核对当前必验场景" in brief) is (state in {"current", "explicit"})
    assert "客户交付：未在本简报核验" in brief
    deficit = "`test_postgres_supplier_replay_to_approval_reference`（报告记录 0 / 要求 1）"
    assert (deficit in brief) is (state == "older")
    assert "relocated-private" not in brief and "test_historical_extra_case" not in brief


def test_runner_diagnostic_groups_only_static_blockers_and_never_echoes_details(tmp_path):
    path = tmp_path / "runner.json"
    diagnostic = {
        "purpose": "runner_configuration_diagnostic", "status": "blocked",
        "release_authorized": False, "adapters_executed": False, "external_checks_performed": False,
        "failed": ["tenant_id", "signing_material", "oidc_script", "backup_script", "secret-sentinel"],
        "checks": [{"action": "private-sentinel"}],
    }
    path.write_text(json.dumps(diagnostic))
    args = dict(target="pilot", regression_path=None, preflight_path=None, runner_check_path=path)
    brief = build_brief(**args)
    assert "| 签名与信任目录 | 交付负责人、客户信任管理员 | 1 |" in brief
    assert "| 其他配置检查 | Runner 管理员 | 1 |" in brief
    assert "| 目标、租户、批次与执行编号 | 客户环境管理员 | 1 |" in brief
    assert "| OIDC 适配程序 | 客户身份管理员、Runner 管理员 | 1 |" in brief
    assert "| 其他阻断 | Runner 管理员 | 1 |" in brief
    assert "请对照受控工作流的来源、目标和批次" in brief and "待客户原件" in brief
    assert "sentinel" not in brief
    path.write_text(json.dumps({**diagnostic, "adapters_executed": True}))
    assert "无法读取静态配置诊断" in build_brief(**args)


def _static_diagnostic(*, failed=(), checks=()):
    return {
        "purpose": "runner_configuration_diagnostic", "status": "blocked" if failed else "configured",
        "release_authorized": False, "adapters_executed": False, "external_checks_performed": False,
        "failed": list(failed), "checks": list(checks),
    }


def _ci_check(diagnostic):
    return {
        "status": diagnostic["status"], "mode": "check", "adapters_executed": False,
        "safe_for_upload": False, "configuration": diagnostic, "release_authorized": False,
        "deployment_performed": False,
    }


def test_runner_blocker_actions_split_customer_material_from_runner_setup(tmp_path):
    path = tmp_path / "diagnostic.json"
    diagnostic = _static_diagnostic(
        failed=("workspace_module_path", "workspace_endpoint", "workspace_credential", "workspace_credential", "oidc_browser_new_check"),
        checks=[{"key": "workspace_credential", "action": "private|value"}],
    )
    path.write_text(json.dumps(_ci_check(diagnostic)))
    brief = build_brief(target="production", regression_path=None, preflight_path=None, runner_check_path=path)
    assert "| OIDC 与同源工作区 | 客户身份管理员、实施人 | 4 |" in brief
    assert "| 工作区适配程序 | Runner 管理员 | 1 |" in brief
    assert "| 工作区 HTTPS 地址与凭据 | 平台实施人、客户身份管理员 | 2 |" in brief
    assert "| 其他阻断 | Runner 管理员 | 1 |" in brief
    assert "oidc_browser_new_check" not in brief and "private|value" not in brief


@pytest.mark.parametrize("case", ["match", "target", "tenant_id", "release_batch_id", "execution_id", "commit_sha", "legacy", "local"])
def test_scoped_runner_brief_only_adopts_matching_workflow_actions(tmp_path, case):
    path = tmp_path / "diagnostic.json"
    expected = {"target": "pilot", "tenant_id": "tenant-sensitive", "release_batch_id": "batch-sensitive",
                "execution_id": "gha-123-1", "commit_sha": "a" * 40}
    observed = dict(expected)
    if case in expected:
        observed[case] = {"target": "production", "commit_sha": "b" * 40}.get(case, "other")
    diagnostic = _static_diagnostic(failed=["workspace_credential"])
    if case != "legacy":
        diagnostic["scope_hash"] = runner_diagnostic_scope_hash(observed)
    path.write_text(json.dumps(diagnostic if case == "local" else _ci_check(diagnostic)))
    scope = {k: v for k, v in expected.items() if k != "target"}
    brief = build_brief(target="pilot", regression_path=None, preflight_path=None, runner_check_path=path, runner_scope=scope)
    assert ("阻断处理清单" in brief) is (case == "match")
    assert ("未能核对本批" in brief) is (case in {"legacy", "local"})
    assert ("与预期目标" in brief) is (case in expected)
    assert all(value not in brief for value in scope.values())
    assert diagnostic.get("scope_hash", "not-in-brief") not in brief


@pytest.mark.parametrize(("case", "code"), [("current", 0), ("retry", 1), ("legacy", 1), ("malformed", 1)])
def test_scoped_cli_preserves_brief_and_signals_unusable_report(tmp_path, monkeypatch, case, code):
    scope = dict(target="pilot", tenant_id="tenant-a", release_batch_id="batch-a",
                 execution_id="gha-123-2", commit_sha="a" * 40)
    observed = dict(scope)
    if case == "retry":
        observed["execution_id"] = "gha-123-1"
    diagnostic = _static_diagnostic(failed=["workspace_credential"])
    if case != "legacy":
        diagnostic["scope_hash"] = runner_diagnostic_scope_hash(observed)
    source, output = tmp_path / "runner-static-check.json", tmp_path / "brief.md"
    source.write_text("{" if case == "malformed" else json.dumps(project_static_runner_report(_ci_check(diagnostic))))
    args = ["brief", "--runner-check", str(source), "--output", str(output)]
    for key, value in scope.items():
        args.extend(["--target" if key == "target" else "--runner-" + key.replace("_", "-"), value])
    monkeypatch.setattr("sys.argv", args)
    assert main() == code
    content = output.read_text()
    assert ("工作区 HTTPS 地址与凭据" in content) is (case == "current")
    assert "客户交付：未在本简报核验" in content


@pytest.mark.parametrize("wrapped", [False, True])
@pytest.mark.parametrize("blocked", [False, True])
def test_runner_reports_known_pending_authorization_separately(tmp_path, wrapped, blocked):
    path = tmp_path / "diagnostic.json"
    pending = {"key": "backup_restore_authorization", "required": False, "status": "not_configured",
               "action": "private-action", "reason_code": "private-reason"}
    diagnostic = _static_diagnostic(failed=["backup_controlled_config_source"] if blocked else [], checks=[
        pending, pending, {**pending, "key": "private-unknown-key"},
        {**pending, "key": "workflow_backup_authorization", "status": "passed"},
    ])
    path.write_text(json.dumps(_ci_check(diagnostic) if wrapped else diagnostic))
    brief = build_brief(target="pilot", regression_path=None, preflight_path=None, runner_check_path=path)
    assert ("| 备份恢复配置 | 客户数据库和存储负责人 | 1 |" in brief) is blocked
    assert ("未列必需阻断项" in brief) is not blocked
    assert "### 执行前待确认项" in brief
    assert brief.count("| 恢复目标与本次执行授权 |") == 1
    assert "工作流备份授权" not in brief and "private-" not in brief
    assert "客户交付：未在本简报核验" in brief


@pytest.mark.parametrize(("nested", "field", "value"), [
    (False, "mode", "execute"), (False, "status", "blocked"),
    (False, "safe_for_upload", True), (False, "deployment_performed", None),
    (False, "release_authorized", 0), (False, "adapters_executed", True),
    (True, "external_checks_performed", True), (True, "release_authorized", True),
])
def test_unsafe_workflow_diagnostic_is_not_projected(tmp_path, nested, field, value):
    path = tmp_path / "check.json"
    diagnostic = _static_diagnostic(checks=[
        {"key": "workflow_backup_authorization", "status": "not_configured", "required": False},
    ])
    result = _ci_check(diagnostic)
    (diagnostic if nested else result)[field] = value
    path.write_text(json.dumps(result))
    brief = build_brief(target="production", regression_path=None, preflight_path=None, runner_check_path=path)
    assert "无法读取静态配置诊断" in brief and "执行前待确认项" not in brief


@pytest.mark.parametrize("scenario", ["current", "historical", "expired", "wrong_batch", "wrong_target", "tampered", "inconsistent"])
def test_intake_handoff_labels_scope_and_assigns_only_known_material(tmp_path, scenario):
    from scripts.intake_customer_evidence import _manifest_hash, intake_customer_evidence

    source, output = tmp_path / "source", tmp_path / "evidence"
    source.mkdir()
    (source / "oidc-e2e.payload.json").write_text("private-invalid-json")
    (source / "private-unexpected-name").touch()
    scope = dict(tenant_id="tenant-private", release_batch_id="batch-private",
                 execution_id="execution-private", commit_sha="commit-private")
    manifest = intake_customer_evidence(
        source, output, target="pilot", source="synthetic-private",
        generated_at="2020-01-01T00:00:00Z" if scenario == "expired" else None, **scope,
    )
    path = output / "intake-manifest.json"
    if scenario in {"current", "tampered", "inconsistent"}:
        oidc = next(entry for entry in manifest["entries"] if entry["kind"] == "oidc")
        oidc["errors"] = ["customer_evidence_scope_not_supported", "private-reasons"]
        if scenario == "inconsistent":
            manifest["missing"] = ["backup"]
        if scenario != "tampered":
            manifest["manifest_hash"] = _manifest_hash(manifest)
        path.write_text(json.dumps(manifest))
    if scenario == "wrong_batch":
        scope["release_batch_id"] = "other"
    brief = build_brief(target="production" if scenario == "wrong_target" else "pilot",
                        regression_path=None, preflight_path=None, intake_manifest_path=path,
                        intake_scope=None if scenario == "historical" else scope)
    assert "private" not in brief
    assert "待客户原件" in brief and "客户交付：未在本简报核验" in brief
    if scenario in {"wrong_batch", "wrong_target", "tampered", "inconsistent"}:
        expected = {"wrong_batch": "不匹配", "wrong_target": "目标不匹配"}.get(scenario, "无法读取摄取清单")
        assert expected in brief
        assert "| OIDC |" not in brief
    elif scenario in {"historical", "expired"}:
        assert ("仅作历史排查参考" if scenario == "historical" else "超过 168 小时有效期") in brief
        assert "| OIDC |" not in brief and "| 输入目录 |" not in brief
    else:
        assert "按 168 小时核对清单时间" in brief
        assert "| OIDC | 客户身份管理员 | 须补齐 |" in brief
        assert "| 同源工作区 | 平台实施人 | 须补齐 |" in brief
        assert "| 备份恢复 | 客户数据库和存储负责人 | 试点可选 |" in brief
        assert "| 输入目录 | 平台交付负责人 | 阻断 |" in brief
        assert ("核对证据声明的目标" in brief) is (scenario == "current")


def test_intake_cli_rejects_partial_scope(monkeypatch):
    monkeypatch.setattr("sys.argv", ["pilot_implementation_brief", "--intake-manifest", "manifest.json",
                                    "--intake-release-batch-id", "test-batch"])
    with pytest.raises(SystemExit, match="2"):
        main()


def test_intake_cli_does_not_assign_expired_report_under_configured_release_window(tmp_path, monkeypatch, capsys):
    from datetime import datetime, timedelta, timezone
    from scripts.intake_customer_evidence import intake_customer_evidence

    source, output = tmp_path / "source", tmp_path / "evidence"
    source.mkdir()
    scope = dict(tenant_id="tenant", release_batch_id="batch", execution_id="execution", commit_sha="commit")
    now = datetime.now(timezone.utc)
    intake_customer_evidence(source, output, target="pilot", source="fixture",
                             generated_at=(now - timedelta(hours=2)).isoformat(), **scope)
    args = ["pilot_implementation_brief", "--intake-manifest", str(output / "intake-manifest.json")]
    for key, value in scope.items():
        args.extend(["--intake-" + key.replace("_", "-"), value])
    monkeypatch.setenv("PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS", "1")
    monkeypatch.setattr("sys.argv", args)
    assert main() == 1
    brief = capsys.readouterr().out
    assert "超过 1 小时有效期" in brief and "| OIDC |" not in brief
    assert "| OIDC |" in build_brief(target="pilot", regression_path=None, preflight_path=None,
                                     intake_manifest_path=output / "intake-manifest.json", intake_scope=scope,
                                     max_age_hours=2, now=now)
    monkeypatch.setattr("sys.argv", [*args, "--max-age-hours", "3"])
    assert main() == 0
    assert "| OIDC |" in capsys.readouterr().out
    monkeypatch.setenv("PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS", "invalid-private-value")
    monkeypatch.setattr("sys.argv", args)
    with pytest.raises(SystemExit, match="2"):
        main()
    assert "invalid-private-value" not in capsys.readouterr().err


def test_intake_brief_uses_the_selected_attempt_for_assignments(tmp_path, monkeypatch, capsys):
    import json
    from datetime import datetime, timedelta, timezone

    from scripts.intake_customer_evidence import intake_customer_evidence

    source = tmp_path / "source"
    source.mkdir()
    scope = dict(tenant_id="tenant", release_batch_id="batch", execution_id="execution", commit_sha="commit")
    now = datetime.now(timezone.utc)
    for name, minutes in (("previous", 2), ("selected", 1)):
        intake_customer_evidence(
            source, tmp_path / name, target="pilot", source="fixture",
            generated_at=(now - timedelta(minutes=minutes)).isoformat(), **scope,
        )
    selected = tmp_path / "selected/intake-manifest.json"
    digest = json.loads(selected.read_text())["manifest_hash"]
    scoped_flags = [flag for key, value in scope.items() for flag in ("--intake-" + key.replace("_", "-"), value)]
    for path, expected in ((tmp_path / "previous/intake-manifest.json", 1), (selected, 0)):
        monkeypatch.setattr("sys.argv", ["pilot_implementation_brief", "--intake-manifest", str(path),
                                         "--expected-intake-manifest-hash", digest, *scoped_flags])
        assert main() == expected
        brief = capsys.readouterr().out
        assert ("| OIDC |" in brief) is (expected == 0)
        assert ("清单与选定摘要不一致" in brief) is (expected == 1)
        assert digest not in brief
