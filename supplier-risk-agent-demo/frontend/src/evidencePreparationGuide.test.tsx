import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, it, expect } from "vitest";
import { evidencePreparation, preparationMarkdown, staticRunnerHandoffMarkdown } from "./evidencePreparationGuide";
import { ReleaseEvidencePreparation } from "./ReleaseEvidencePreparation";
import { staticRunnerPreview } from "./staticRunnerReport";
import type { ReleaseReadiness } from "./types";
const requirement=(key:string,pilot=true,production=false)=>({key,label:key,scope:"customer",artifact:`${key}.json`,pilot_required:pilot,production_required:production});
const check=(key:string,status="passed",passed=true)=>({key,status,passed,pilot_required:false,production_required:false});
const report=():ReleaseReadiness=>({status:"blocked",release_batch_id:"run-x",checks:[check("oidc_e2e")],evidence_requirements:[requirement("oidc_e2e"),requirement("workspace_smoke"),requirement("backup_restore",false,true),requirement("optional",false,false)]});
describe("customer evidence preparation",()=>{
  it("exports only approved guidance from a scope-matched static report", async () => {
    const r = report();
    const scope = { target: "pilot", batch: "run-x", execution: "gha-123-2", tenant: "tenant-test", commit: "a".repeat(40) } as const;
    const raw = JSON.stringify({
      mode: "check", status: "blocked", adapters_executed: false, safe_for_upload: false,
      release_authorized: false, deployment_performed: false,
      configuration: {
        purpose: "runner_configuration_diagnostic", status: "blocked", adapters_executed: false,
        release_authorized: false, external_checks_performed: false,
        scope_hash: "ea1d7c1a592922ee2ab0720d4049b5b6c2dd333dbe211fc2e25a300f0afaab05",
        failed: ["oidc_browser_account_scope", "workspace_endpoint", "private_unrecognized_check"],
        checks: [{key: "workflow_backup_authorization", status: "not_configured", required: false, action: "UPSTREAM TEXT"}],
      },
    });
    expect((await staticRunnerPreview(raw, {...scope, execution: "gha-123-1"})).status).toBe("mismatch");
    const result = await staticRunnerPreview(raw, scope);
    expect(result.status).toBe("matched");
    if (result.status !== "matched") throw new Error("Expected matched report");
    expect(result.actions.map(({label, count}) => [label, count])).toEqual([
      ["OIDC 验收账号", 1], ["工作区 HTTPS 地址与凭据", 1], ["其他阻断", 1],
    ]);
    const md = preparationMarkdown(r, "pilot", result);
    expect(md).toContain("OIDC 与同源工作区：2 项");
    expect(md).toContain("准备主租户两个角色和异租户对照账号");
    expect(md).toContain("在受控 Runner 查看本次原始静态诊断");
    expect(md).toContain("工作流执行编号：gha-123-2");
    expect(md).toContain("customer-evidence-static-check-gha-运行编号-尝试次数");
    expect(md).toContain("本节不是正式证据");
    expect(md).toContain("备份授权待确认");
    for (const privateValue of ["private_unrecognized_check", "UPSTREAM TEXT", scope.tenant, scope.commit]) {
      expect(md).not.toContain(privateValue);
    }
    const standalone = staticRunnerHandoffMarkdown(result);
    expect(standalone).toContain("目标：试点");
    expect(standalone).toContain("预检批次：run-x；工作流执行编号：gha-123-2");
    expect(standalone).toContain("准备主租户两个角色和异租户对照账号");
    expect(standalone).not.toMatch(/private_unrecognized_check|UPSTREAM TEXT|tenant-test/);
    expect(preparationMarkdown(r, "production", result)).not.toContain("gha-123-2");
    expect(preparationMarkdown({ ...r, release_batch_id: "run-y" }, "pilot", result)).not.toContain("gha-123-2");
    expect(preparationMarkdown({ ...r, release_batch_id: undefined }, "pilot", result)).toContain("gha-123-2");
  });
  it("identifies backup migration mismatch in the matching checklist", () => {
    const r = report();
    r.intake = {status:"invalid", target:"production", release_batch_id:"run-x",
      accepted:["oidc","workspace","backup"], missing:[], invalid:[], failures:[]};
    r.current_gate = {pilot:{passed:false,failure_count:1}, production:{passed:false,failure_count:2,
      intake_reason_codes:["intake_backup_migration_mismatch"]}};
    expect(evidencePreparation(r, "production").find(row=>row.key==="backup_restore")).toMatchObject({
      needsFollowup:true, state:"备份恢复库的迁移版本与发布目标不一致",
    });
    expect(preparationMarkdown(r, "production")).toContain("核对恢复环境和部署版本");
    r.intake.release_batch_id = "another-batch";
    expect(preparationMarkdown(r, "production")).not.toContain("核对恢复环境和部署版本");
  });
  it("shows a scope rejection for its matching intake only and asks for a customer execution", () => {
    const readiness = report();
    readiness.intake = {
      status: "invalid", target: "pilot", release_batch_id: "run-x",
      accepted: [], missing: ["workspace"], invalid: ["oidc"], scope_rejected: ["oidc"], failures: [],
    };
    expect(evidencePreparation(readiness, "pilot")[0]).toMatchObject({
      needsFollowup: true, state: "证据范围不适用，待客户环境验收",
    });
    const html = renderToStaticMarkup(createElement(ReleaseEvidencePreparation, {readiness}));
    expect(html).toContain("证据范围不适用，待客户环境验收");
    expect(html).toContain("原报告发布批次：run-x");
    expect(preparationMarkdown(readiness, "pilot")).toContain("保留演练或其他不适用范围的原件");
    expect(preparationMarkdown(readiness, "production")).toContain("原报告发布批次：run-x");
    expect(preparationMarkdown(readiness, "production")).not.toContain("证据范围不适用");
    delete readiness.release_batch_id;
    expect(preparationMarkdown(readiness, "pilot")).toContain("原报告发布批次：未提供");
  });
  it("reports rejected optional backup in the matching pilot checklist and export without making it required", () => {
    const r = report();
    r.intake = {status:"warning", target:"pilot", release_batch_id:"run-x", accepted:["oidc","workspace"],
      missing:[], invalid:["backup"], failures:[]};
    const notice = "本批试点的可选备份未被接收";
    expect(renderToStaticMarkup(createElement(ReleaseEvidencePreparation, {readiness:r}))).toContain(notice);
    expect(preparationMarkdown(r, "pilot")).toContain(notice);
    expect(evidencePreparation(r, "pilot").map(row => row.key)).toEqual(["oidc_e2e", "workspace_smoke"]);
    expect(preparationMarkdown(r, "production")).not.toContain(notice);
    r.intake.release_batch_id = "other-batch";
    expect(preparationMarkdown(r, "pilot")).not.toContain(notice);
    expect(preparationMarkdown(r, "pilot")).toContain("尚无法确认本批试点的可选备份状态");
    r.intake.release_batch_id = "run-x";
    r.intake.invalid = [];
    expect(preparationMarkdown(r, "pilot")).toContain("摄取清单未记录可选备份");
    r.intake.accepted.push("backup");
    expect(renderToStaticMarkup(createElement(ReleaseEvidencePreparation, {readiness:r}))).toContain("本批试点的可选备份已摄取接收");
    expect(preparationMarkdown(r, "pilot")).toContain("摄取状态不代表恢复验收通过");
    r.intake.status = "invalid";
    expect(preparationMarkdown(r, "pilot")).toContain("尚无法确认本批试点的可选备份状态");
    expect(preparationMarkdown(r, "pilot")).not.toContain("可选备份已摄取接收");
    r.evidence_requirements![2].pilot_required = true;
    expect(preparationMarkdown(r, "pilot")).not.toContain("备份恢复（试点可选，生产必需）");
  });
  it("takes required scope from the server catalog and keeps missing checks actionable",()=>{
    const r=report();
    expect(evidencePreparation(r,"pilot").map(x=>x.key)).toEqual(["oidc_e2e","workspace_smoke"]);
    expect(evidencePreparation(r,"production").map(x=>x.key)).toEqual(["oidc_e2e","workspace_smoke","backup_restore"]);
    expect(evidencePreparation(r,"pilot")[1]).toMatchObject({recordedPass:false,state:"报告缺少该项记录"});
    r.evidence_requirements![2].pilot_required=true;
    expect(evidencePreparation(r,"pilot")).toHaveLength(3);
  });
  it.each(["stale","invalid","unavailable"] as const)("does not reuse passed rows from a %s report",status=>{
    const r=report();r.status=status;
    expect(evidencePreparation(r,"pilot").every(x=>!x.recordedPass&&x.state==="未取得当前有效报告")).toBe(true);
  });
  it("requires exactly one consistent passing row and one catalog entry",()=>{
    const r=report();r.checks.push(check("oidc_e2e"));
    expect(evidencePreparation(r,"pilot")[0]).toMatchObject({recordedPass:false,state:"记录重复，需复核"});
    r.checks=[check("oidc_e2e","passed",false)];expect(evidencePreparation(r,"pilot")[0].recordedPass).toBe(false);
    r.checks=[check("oidc_e2e","passed_with_degradation")];
    expect(evidencePreparation(r,"pilot")[0]).toMatchObject({recordedPass:false,state:"存在降级，需复核"});
    r.checks=[check("oidc_e2e")];r.evidence_requirements!.push(requirement("oidc_e2e"));
    expect(evidencePreparation(r,"pilot")[0]).toMatchObject({recordedPass:false,state:"验收规范重复，需复核"});
  });
  it("exports preparation guidance without raw failure, provenance or a completion claim",()=>{
    const r=report();r.checks[0].reason="secret-failure-sentinel";r.checks[0].provenance={source:"secret-source-sentinel"};
    const md=preparationMarkdown(r,"production");
    expect(md).toContain("不是验收证据或发布授权");expect(md).toContain("原报告记录通过，本目标摄取尚未确认");
    expect(md).toContain("backup-restore.payload.json");expect(md).toContain("mode=check");expect(md).toContain("mode=execute");
    expect(md).toContain("备份须另行授权");expect(md).not.toContain("sentinel");expect(md).not.toContain("[x]");
    expect(md).toContain("报告缺少该项记录");
  });
  it("separates the report check, independent review and conditional final signoff in the view and export", () => {
    const r = report();
    r.current_gate = {pilot:{passed:true,failure_count:0}, production:{passed:false,failure_count:1}};
    const html = renderToStaticMarkup(createElement(ReleaseEvidencePreparation, {readiness:r}));
    const markdown = preparationMarkdown(r, "pilot");
    for (const output of [html, markdown]) {
      expect(output).toContain("当前报告检查通过，尚需发布流程复核");
      expect(output.indexOf("依赖验收：")).toBeLessThan(output.indexOf("独立复核："));
      expect(output.indexOf("独立复核：")).toBeLessThan(output.indexOf("最终交付："));
      expect(output).toContain("若此交付要求后置签收");
      expect(output).toContain("准备阶段的验收记录不能替代后置签收");
    }
  });
  it("exports a fillable batch record without promoting report checks to customer results", () => {
    const r = report();
    r.current_gate = {pilot:{passed:true,failure_count:0}, production:{passed:false,failure_count:1}};
    const md = preparationMarkdown(r, "pilot");
    expect(md).toContain("原报告发布批次：run-x");
    expect(md).toContain("## 本批实施留档");
    expect(md).toContain("真实依赖验收及摄取清单：未提供");
    expect(md).toContain("备份恢复授权与恢复报告（试点按约定，生产必需）：未提供");
    expect(md).toContain("冻结交接摘要与独立复核回执：未提供");
    expect(md).toContain("后置签收及最终复验（按交付要求）：未提供");
  });
  it("shows a reviewed manifest reference only for the matching current target and batch", () => {
    const r = report();
    const hash = "a".repeat(64);
    r.intake = {status:"passed", target:"pilot", release_batch_id:"run-x", manifest_hash:hash,
      accepted:["oidc","workspace"], missing:[], invalid:[], failures:[]};
    expect(renderToStaticMarkup(createElement(ReleaseEvidencePreparation, {readiness:r}))).toContain(hash);
    expect(preparationMarkdown(r, "pilot")).toContain(hash);
    expect(preparationMarkdown(r, "production")).not.toContain(hash);
    r.intake.release_batch_id = "other-batch";
    expect(preparationMarkdown(r, "pilot")).not.toContain(hash);
    r.intake.release_batch_id = "run-x";
    r.intake.status = "invalid";
    expect(preparationMarkdown(r, "pilot")).not.toContain(hash);
    r.intake.status = "passed";
    r.intake.target = "production";
    expect(preparationMarkdown(r, "production")).not.toContain(hash);
    r.intake.execution_bound = true;
    expect(preparationMarkdown(r, "production")).toContain(hash);
    r.status = "stale";
    expect(preparationMarkdown(r, "production")).not.toContain(hash);
  });
  it("exports target-specific intake blockers and safe remediation even when old rows passed", () => {
    const r = report();
    r.checks = [check("oidc_e2e"), check("workspace_smoke"), check("backup_restore")];
    r.current_gate = { pilot: {passed:true,failure_count:0}, production: {passed:false,failure_count:3} };
    r.intake = {status:"invalid", target:"production", release_batch_id:"run-x", accepted:[], invalid:["backup"], missing:["oidc"],
      failures:["raw-error-with-unshareable-path"]};
    r.workspace_observation = {status:"blocked", evaluated_at:"2026-11-26T00:00:00Z", release_authorized:false,
      reason_codes:["workspace_observation_expired","raw-observation-detail","workspace_observation_expired"]};

    const production = preparationMarkdown(r, "production");
    expect(production).toContain("当前报告检查阻断，不能放行");
    expect(production).toContain("工作区实际观察已过期");
    expect(production).toContain("本目标摄取无效");
    expect(production).toContain("本目标缺少摄取材料");
    expect(production.match(/工作区实际观察已过期/g)).toHaveLength(1);
    expect(production).not.toMatch(/raw-(error|observation)/);
    expect(evidencePreparation(r,"production").every(item=>item.needsFollowup)).toBe(true);
    const pilot = preparationMarkdown(r,"pilot");
    expect(pilot).not.toContain("本目标缺少摄取材料");
    expect(pilot).not.toContain("本目标摄取无效");
    expect(pilot).toContain("当前报告检查通过，尚需发布流程复核");
    r.status = "stale";
    expect(preparationMarkdown(r,"pilot")).toContain("当前报告已过期，不能放行");
    expect(preparationMarkdown(r,"pilot")).not.toContain("工作区实际观察已过期");
  });
  it("does not describe a missing catalog as zero pending work or allow exporting it",()=>{
    const r=report();delete r.evidence_requirements;
    expect(evidencePreparation(r,"pilot")).toEqual([]);
    const html=renderToStaticMarkup(createElement(ReleaseEvidencePreparation,{readiness:r}));
    expect(html).toContain("未取得验收规范");expect(html).toContain('disabled=""');expect(html).not.toContain("0 项待");
    expect(preparationMarkdown(r,"pilot")).toContain("不能推断待补项");
  });
  it("keeps unknown new server requirements visible with generic handoff guidance",()=>{
    const r=report();r.evidence_requirements!.push(requirement("future-check"));
    expect(evidencePreparation(r,"pilot").at(-1)).toMatchObject({key:"future-check",recordedPass:false,owner:"发布负责人",state:"报告缺少该项记录"});
  });
  it("keeps uncollected workspace evidence pending in the checklist and Markdown", () => {
    const readiness = report();
    readiness.checks.push(check("workspace_smoke", "not_run", false));
    readiness.workspace_observation = {
      status: "blocked", release_authorized: false, evaluated_at: "2026-11-10T00:00:00Z",
      reason_codes: ["workspace_observation_not_run"],
    };
    expect(evidencePreparation(readiness, "pilot")[1]).toMatchObject({
      state: "尚未采集工作区验收证据", needsFollowup: true,
    });
    const html = renderToStaticMarkup(createElement(ReleaseEvidencePreparation, {readiness}));
    expect(html).toContain("2 项材料 · 2 项待补证");
    expect(html).toContain("尚未采集工作区验收证据");
    expect(preparationMarkdown(readiness, "pilot")).toContain("尚未采集工作区验收证据");
  });
  it.each(["postgres_business","workspace_smoke"])("keeps historical passes for %s pending when current evidence is blocked",key=>{
    const r=report();
    r.checks=[check(key),check("oidc_e2e")];
    r.evidence_requirements=[requirement(key),requirement("oidc_e2e")];
    const evidence:NonNullable<ReleaseReadiness["postgres_execution"]>={status:"blocked",release_authorized:false,evaluated_at:"2026-11-10T00:00:00Z",reason_codes:["private-reason-sentinel"]};
    if(key==="postgres_business") r.postgres_execution=evidence; else r.workspace_observation=evidence;
    r.intake={status:"passed",target:"pilot",release_batch_id:"run-x",accepted:["oidc","workspace"],missing:[],invalid:[],failures:[]};
    const original=JSON.stringify(r);
    const rows=evidencePreparation(r,"pilot");
    expect(rows[0]).toMatchObject({recordedPass:true,needsFollowup:true,state:"原报告记录通过，当前复核已阻断，需重新验收"});
    expect(rows[1]).toMatchObject({recordedPass:true,needsFollowup:false});
    const html=renderToStaticMarkup(createElement(ReleaseEvidencePreparation,{readiness:r}));
    expect(html).toContain("2 项材料 · 1 项待补证");
    expect(preparationMarkdown(r,"pilot")).toContain("原报告记录通过，当前复核已阻断，需重新验收");
    expect(preparationMarkdown(r,"pilot")).not.toContain("private-reason-sentinel");
    expect(JSON.stringify(r)).toBe(original);
    evidence.status="passed";
    expect(evidencePreparation(r,"pilot")[0]).toMatchObject({recordedPass:true,needsFollowup:false});
  });
  it("hands off PostgreSQL coverage deficits from the current report without changing release status", () => {
    const readiness = report();
    readiness.checks = [check("postgres_business")];
    readiness.evidence_requirements = [requirement("postgres_business")];
    readiness.postgres_execution = {
      status: "blocked", release_authorized: false, evaluated_at: "2026-11-10T00:00:00Z",
      reason_codes: ["postgres_execution_required_scenario_missing"],
      missing_scenarios: [
        {scenario: "test_postgres_competing_final_approvals_deliver_once", observed: 0, required: 1},
        {scenario: "test_[private](https://example.com/private)", observed: 0, required: 1},
        {scenario: "test_no_deficit", observed: 1, required: 1},
      ],
    };
    expect(evidencePreparation(readiness, "pilot")[0]).toMatchObject({ recordedPass: true, needsFollowup: true });
    for (const output of [preparationMarkdown(readiness, "pilot"), preparationMarkdown(readiness, "production"),
      renderToStaticMarkup(createElement(ReleaseEvidencePreparation, {readiness}))]) {
      expect(output).toContain("最终审批并发交付");
      expect(output).toContain("报告记录 0 / 要求 1");
      expect(output).toContain("平台测试 / 数据库负责人");
      expect(output).toContain("重新执行完整验收");
      expect(output).not.toContain("example.com/private");
      expect(output).not.toContain("test_no_deficit");
    }
    for (const reason of ["postgres_execution_scope_invalid", "postgres_execution_scope_missing"]) {
      readiness.postgres_execution.reason_codes = [reason];
      expect(preparationMarkdown(readiness, "pilot")).not.toContain("最终审批并发交付");
    }
    readiness.postgres_execution.reason_codes = ["postgres_execution_required_scenario_missing"];
    readiness.status = "stale";
    expect(preparationMarkdown(readiness, "pilot")).not.toContain("最终审批并发交付");
  });
  it("directs a report with optional PostgreSQL evidence to be regenerated", () => {
    const readiness = report();
    readiness.checks = [check("postgres_business")];
    readiness.evidence_requirements = [requirement("postgres_business")];
    readiness.postgres_execution = {
      status: "blocked", release_authorized: false, evaluated_at: "2026-11-10T00:00:00Z",
      reason_codes: ["postgres_execution_not_required"],
    };
    expect(evidencePreparation(readiness, "pilot")[0]).toMatchObject({ recordedPass: true, needsFollowup: true });
    expect(preparationMarkdown(readiness, "pilot")).toContain("报告未将 PostgreSQL 验收列为必需项，需重新生成报告");
    expect(preparationMarkdown(readiness, "production")).toContain("使用当前发布配置重新生成就绪报告");
  });
});

it("surfaces a failed batch even when every underlying row showed accepted", () => {
  const r = report();
  r.checks = [check("oidc_e2e"), check("workspace_smoke")];
  expect(preparationMarkdown(r, "pilot")).toContain("未附客户摄取清单");
  r.intake = {status:"invalid", target:"pilot", release_batch_id:"run-x", accepted:["oidc", "workspace"], missing:[], invalid:[], failures:["private-check-info"]};
  expect(evidencePreparation(r, "pilot").every(row => row.recordedPass && row.needsFollowup)).toBe(true);
  const pilot = preparationMarkdown(r, "pilot");
  expect(pilot).toContain("本目标摄取批次未通过，需复核清单");
  expect(pilot).not.toContain("private-check-info");
  expect(preparationMarkdown(r, "production")).toContain("仅附另一目标");
  expect(evidencePreparation(r, "production").find(row => row.key === "oidc_e2e")).toMatchObject({needsFollowup:true,state:"原报告记录通过，本目标摄取尚未确认"});
  expect(renderToStaticMarkup(createElement(ReleaseEvidencePreparation,{readiness:r}))).toContain("无法确认任何条目已接收");
});

it("only clears pending intake when the selected target explicitly accepted the item", () => {
  const r = report();
  r.checks = [check("oidc_e2e"), check("workspace_smoke"), check("backup_restore")];
  r.intake = {status:"passed", target:"production", release_batch_id:"run-x", execution_bound:true, accepted:["oidc","workspace"], missing:[], invalid:[], failures:[]};
  expect(evidencePreparation(r,"pilot").every(item => item.needsFollowup)).toBe(true);
  expect(evidencePreparation(r,"production").map(item => item.needsFollowup)).toEqual([false,false,true]);
  expect(preparationMarkdown(r,"production")).toContain("本目标清单没有确认接收该项");
  r.intake.accepted.push("backup");
  expect(evidencePreparation(r,"production").every(item => !item.needsFollowup)).toBe(true);
  expect(preparationMarkdown(r,"production")).toContain("仍需发布复核");
});

it("does not reuse an accepted list from a different batch of the same target", () => {
  const r = report();
  r.intake = { status:"passed", target:"pilot", release_batch_id:"run-y", accepted:["oidc"], missing:[], invalid:[], failures:[] };
  expect(evidencePreparation(r,"pilot")[0]).toMatchObject({recordedPass:true,needsFollowup:true});
  expect(preparationMarkdown(r,"pilot")).toContain("无法确认摄取清单与当前报告属于同一批次");
  r.intake.release_batch_id = "run-x";
  expect(evidencePreparation(r,"pilot")[0].needsFollowup).toBe(false);
});

it.each([undefined, false])("keeps accepted production evidence pending without confirmed execution (%s)", execution_bound => {
  const r = report();
  r.checks = [check("oidc_e2e"), check("workspace_smoke"), check("backup_restore")];
  r.intake = {status:"passed", target:"production", release_batch_id:"run-x", execution_bound,
    accepted:["oidc","workspace","backup"], missing:[], invalid:[], failures:[]};
  expect(evidencePreparation(r,"production").every(item => item.needsFollowup && item.recordedPass)).toBe(true);
  expect(preparationMarkdown(r,"production")).toContain("生产摄取清单未能确认实际执行编号");
  expect(preparationMarkdown(r,"production")).toContain("原报告记录通过，生产执行编号未确认");
  r.intake.target = "pilot";
  expect(evidencePreparation(r,"pilot").every(item => !item.needsFollowup)).toBe(true);
  expect(preparationMarkdown(r,"pilot")).not.toContain("实际执行编号");
});

it("explains that an unexpected entry prevented envelopes from being published only for the matching target and batch", () => {
  const r = report();
  r.intake = {status:"invalid", target:"pilot", release_batch_id:"run-x", accepted:[], missing:[], invalid:[], failures:["private-entry-name"]};
  r.current_gate = {
    pilot:{passed:false, failure_count:1, intake_reason_codes:["intake_unrecognized_input"]},
    production:{passed:false, failure_count:1},
  };
  const instructions = "只用约定证据文件重新摄取";
  const markdown = preparationMarkdown(r, "pilot");
  expect(markdown).toContain("本批未发布证据封套");
  expect(markdown).toContain(instructions);
  expect(markdown).not.toContain("private-entry-name");
  expect(renderToStaticMarkup(createElement(ReleaseEvidencePreparation,{readiness:r}))).toContain(instructions);
  expect(preparationMarkdown(r, "production")).not.toContain(instructions);
  r.intake.release_batch_id = "old-run";
  expect(preparationMarkdown(r, "pilot")).not.toContain(instructions);
});

it("identifies an expired envelope and gives the same recovery steps in the page and export", () => {
  const r = report();
  r.checks[0].freshness_issue = "expired";
  expect(evidencePreparation(r, "pilot")[0]).toMatchObject({
    state: "证据已过期，需重新采集", recordedPass: false, needsFollowup: true,
  });
  const html = renderToStaticMarkup(createElement(ReleaseEvidencePreparation, { readiness: r }));
  const markdown = preparationMarkdown(r, "pilot");
  for (const output of [html, markdown]) {
    expect(output).toContain("不修改时间或重签旧结果");
    expect(output).toContain("执行本目标的预检及正式门禁");
  }
  r.status = "stale";
  expect(preparationMarkdown(r, "pilot")).toContain("有效原件可在同一发布范围内复用");
});

it("points production and signed evidence to the original envelope if its timestamp is missing", () => {
  const r = report();
  r.checks[0].freshness_issue = "missing_timestamp";
  expect(preparationMarkdown(r, "production")).toContain("缺少原证据生成时间");
  expect(preparationMarkdown(r, "pilot")).not.toContain("缺少原证据生成时间");
  r.checks[0].provenance = { signature: { algorithm: "Ed25519" } };
  expect(preparationMarkdown(r, "pilot")).toContain("原件无法核验时重新采集，不补写时间");
});

it("includes current delivery blockers and the applied window only for the matching target and batch", () => {
  const r = report();
  r.release_chain = {
    schema_version: "release-chain-projection-v1", target: "pilot", batch_id: "run-x",
    batch_status: "aligned", status: "blocked", failure_codes: [],
    preflight: {status: "blocked", failed: [], not_run: [], verification_failures: ["private-detail-sentinel"]},
    custody: {status: "not_configured", artifact_count: 0, artifact_kinds: []},
    final_acceptance: {status: "blocked", policy: "signed", evidence_max_age_hours: 1, reason_code: "signoff_intake_not_reconciled"},
  };
  const outputs = [preparationMarkdown(r, "pilot"), renderToStaticMarkup(createElement(ReleaseEvidencePreparation, {readiness:r}))];
  for (const output of outputs) {
    expect(output).toContain("本批客户预检尚未通过或未确认");
    expect(output).toContain("本批要求后置签收，当前尚未核验通过");
    expect(output).toContain("后置签收核验采用 1 小时");
    expect(output).toContain("对账未确认本次摄取清单");
    expect(output).not.toContain("private-detail-sentinel");
  }
  expect(preparationMarkdown(r, "pilot")).toContain("后置签收及最终复验（按交付要求）：未提供");
  expect(preparationMarkdown(r, "production")).not.toContain("后置签收核验采用");
  expect(preparationMarkdown(r, "production")).not.toContain("对账未确认本次摄取清单");
  r.release_chain.batch_id = "other-batch";
  expect(preparationMarkdown(r, "pilot")).toContain("未能确认本目标同批次的交付复核状态");
  expect(preparationMarkdown(r, "pilot")).not.toContain("后置签收核验采用");
});

it("assigns missing final signoff materials between the runner and the independent reviewer", () => {
  const r = report();
  r.release_chain = {
    schema_version: "release-chain-projection-v1", target: "pilot", batch_id: "run-x",
    batch_status: "aligned", status: "blocked", failure_codes: [],
    preflight: {status: "ready", failed: [], not_run: []},
    custody: {status: "not_configured", artifact_count: 0, artifact_kinds: []},
    final_acceptance: {status: "incomplete", policy: "dual_source", reason_code: "missing_signoff_inputs",
      missing: ["delivery_summary", "delivery_summary_hash", "signature", "private-sentinel", "delivery_summary"]},
  };
  for (const output of [preparationMarkdown(r, "pilot"), renderToStaticMarkup(createElement(ReleaseEvidencePreparation, {readiness:r}))]) {
    expect(output).toContain("签收人待补：签名封套");
    expect(output.match(/最终复验执行人待补：双来源最终复验摘要/g)).toHaveLength(1);
    expect(output).toContain("独立复核人待补：独立确认的摘要 SHA-256");
    expect(output).not.toContain("private-sentinel");
  }
  expect(preparationMarkdown(r, "production")).not.toContain("最终复验执行人待补");
  r.release_chain.final_acceptance!.missing = ["private-sentinel"];
  expect(preparationMarkdown(r, "pilot")).toContain("发布负责人请核对本批签收原件及挂载清单");
});

it("gives a reacquisition action for the current expired intake in the export and page", () => {
  const r = report();
  r.intake = {status:"passed", target:"pilot", release_batch_id:"run-x", accepted:["oidc", "workspace"], manifest_hash:"a".repeat(64), missing:[], invalid:[], failures:[]};
  r.current_gate = {
    pilot:{passed:false, failure_count:2, intake_reason_codes:["intake_validation_failed", "intake_evidence_expired"]},
    production:{passed:false, failure_count:1},
  };
  const action = "在客户受控环境重新取得有效证据";
  expect(preparationMarkdown(r, "pilot")).toContain(action);
  expect(preparationMarkdown(r, "pilot")).not.toContain("a".repeat(64));
  expect(renderToStaticMarkup(createElement(ReleaseEvidencePreparation, { readiness:r }))).toContain(action);
  expect(preparationMarkdown(r, "production")).not.toContain(action);
});

it("shows the selected manifest recovery action only for the affected target", () => {
  const r = report();
  r.intake = {status:"invalid", target:"pilot", release_batch_id:"run-x", accepted:[], missing:[], invalid:[], failures:[]};
  r.current_gate = {
    pilot:{passed:false, failure_count:2, intake_reason_codes:["intake_validation_failed", "intake_manifest_selection_mismatch"]},
    production:{passed:false, failure_count:1},
  };
  const action = "请使用本次摄取输出的清单和摘要重新检查";
  expect(preparationMarkdown(r, "pilot")).toContain(action);
  expect(renderToStaticMarkup(createElement(ReleaseEvidencePreparation, { readiness:r }))).toContain(action);
  expect(preparationMarkdown(r, "production")).not.toContain(action);
});

it.each([
  ["intake_evidence_expired", "客户证据摄取清单或封套已过期"],
  ["intake_timestamp_unverified", "无法核验摄取清单的生成时间"],
])("does not assign historical intake items when the matching batch reports %s", (code, action) => {
  const r = report();
  r.checks = [check("oidc_e2e"), check("workspace_smoke"), check("backup_restore")];
  r.intake = {status:"invalid", target:"pilot", release_batch_id:"run-x", accepted:[],
    invalid:["oidc", "backup"], missing:["workspace"], scope_rejected:["oidc"], failures:[]};
  r.current_gate = {
    pilot:{passed:false, failure_count:3, intake_reason_codes:[
      "intake_validation_failed", code, "intake_static_check_input",
    ]},
    production:{passed:false, failure_count:1},
  };
  for (const output of [preparationMarkdown(r, "pilot"),
    renderToStaticMarkup(createElement(ReleaseEvidencePreparation, { readiness:r }))]) {
    expect(output).toContain(action);
    expect(output).toContain("本目标摄取时效未通过，需复验");
    expect(output).not.toMatch(/本目标缺少摄取材料|证据范围不适用|摄取目录混入了静态预检报告/);
  }
  r.current_gate.pilot.intake_reason_codes = ["intake_validation_failed", "intake_static_check_input"];
  expect(preparationMarkdown(r, "pilot")).toContain("摄取目录混入了静态预检报告");
});

it("requires an aligned, trusted production preflight before the checklist describes it as ready", () => {
  const r = report();
  r.release_chain = {
    schema_version: "release-chain-projection-v1", target: "production", batch_id: "run-x",
    batch_status: "aligned", status: "blocked", failure_codes: [], evidence_max_age_hours: 24,
    preflight: {status: "ready", target: "production", release_batch_id: "other-batch", failed: [], not_run: []},
    custody: {status: "not_configured", artifact_count: 0, artifact_kinds: []},
  };
  const exportProduction = () => preparationMarkdown(r, "production");
  expect(exportProduction()).toContain("预检记录未明确绑定本目标和本批次");
  r.release_chain.preflight.release_batch_id = "run-x";
  expect(exportProduction()).toContain("尚未确认生产要求的受信签名及信任目录");
  expect(exportProduction()).not.toContain("本批预检记录已就绪");
  r.release_chain.preflight.signature = {status: "present", trust_status: "verified"};
  r.release_chain.preflight.trust_directory = {status: "verified"};
  expect(exportProduction()).toContain("本批预检记录已就绪；仍须核对独立复核回执");
  expect(exportProduction()).toContain("当前交付链复核采用 24 小时");
  expect(preparationMarkdown(r, "pilot")).not.toContain("当前交付链复核采用 24 小时");
});

it("shows approved intake actions for the current blocked target even without an intake manifest", () => {
  const r = report();
  r.current_gate = {
    pilot: {passed: false, failure_count: 4, intake_reason_codes: [
      "intake_target_mismatch", "intake_target_mismatch", "private-sentinel", "private-other",
    ]},
    production: {passed: false, failure_count: 1, intake_reason_codes: ["intake_execution_unverified"]},
  };
  const pilot = preparationMarkdown(r, "pilot");
  const production = preparationMarkdown(r, "production");
  const html = renderToStaticMarkup(createElement(ReleaseEvidencePreparation, { readiness:r }));
  for (const output of [pilot, html]) {
    expect(output).toContain("当前目标的摄取阻断");
    expect(output.match(/摄取目标不匹配/g)).toHaveLength(1);
    expect(output.match(/摄取检查存在未识别的问题/g)).toHaveLength(1);
    expect(output).not.toContain("private-");
    expect(output).not.toContain("未确认实际执行编号");
  }
  expect(production).toContain("未确认实际执行编号");
  expect(production).not.toContain("摄取目标不匹配");
  r.status = "stale";
  expect(preparationMarkdown(r, "pilot")).not.toContain("摄取目标不匹配");
});

it("uses the same envelope mismatch recovery in the preparation screen and handoff", () => {
  const r = report();
  r.intake = {status:"invalid", target:"pilot", release_batch_id:"run-x",
    accepted:[], missing:[], invalid:[], failures:[]};
  r.current_gate = {
    pilot: {passed:false, failure_count:2, intake_reason_codes:["intake_validation_failed", "readiness_intake_envelope_mismatch"]},
    production: {passed:false, failure_count:1, intake_reason_codes:["intake_not_accepted"]},
  };
  const action = "使用本次已校验的摄取清单及对应封套重新生成就绪报告，再执行预检";
  const html = renderToStaticMarkup(createElement(ReleaseEvidencePreparation, {readiness:r}));
  expect(html).toContain(action);
  expect(preparationMarkdown(r, "pilot")).toContain(action);
  expect(preparationMarkdown(r, "production")).not.toContain(action);
  r.intake.release_batch_id = "other-batch";
  expect(preparationMarkdown(r, "pilot")).not.toContain(action);
});
