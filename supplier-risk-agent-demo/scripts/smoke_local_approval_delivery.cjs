"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");
let phase = "preflight";

async function main() {
  assert.equal(process.env.CONFIRM_LOCAL_APPROVAL_BROWSER, "1");
  const target = new URL(process.env.LOCAL_SMOKE_URL);
  assert.equal(target.protocol, "http:"); assert.equal(target.hostname, "127.0.0.1");
  assert.equal(target.pathname, "/");
  assert.equal(target.search + target.hash + target.username + target.password, "");
  const fixture = JSON.parse(fs.readFileSync(process.env.LOCAL_APPROVAL_FIXTURE, "utf8"));
  assert.match(fixture.case_id, /^CR-[A-Z0-9-]+$/);
  const path = `/api/v1/approval-cases/${fixture.case_id}`;
  const browser = await chromium.launch({ headless: true, executablePath: process.env.TEST_BROWSER });
  let posts = 0, blocked = 0, errors = 0;
  try {
    const page = await browser.newPage();
    page.on("pageerror", () => { errors++; });
    async function read(suffix) {
      const response = await page.request.get(target.origin + suffix, { headers: { Authorization: "Bearer dev-risk" }, maxRedirects: 0 });
      assert.equal(response.status(), 200); return response.json();
    }
    const runtime = await read("/api/v1/health/workspace");
    assert.equal(runtime.runtime.environment, "development"); assert.equal(runtime.runtime.auth_mode, "dev");
    assert.equal(runtime.database.dialect, "postgresql"); assert.equal(runtime.database.at_head, true);
    let current = await read(path);
    const applicationEntry = fixture.entry_stage === "approval_submit";
    const originalGates = Object.fromEntries(["document_upload", "supplement"].map(stage =>
      [stage, current.data[stage]?.document_gate_snapshot ?? null]));
    assert.equal(current.current_stage, applicationEntry ? "approval_submit" : "final_strategy");
    assert.notEqual(current.status, "已完成");
    if (!applicationEntry) assert.deepEqual(current.data.credit_proposal, fixture.proposal);
    assert.equal((await read("/api/v1/credit-facilities")).filter(row => row.case_id === fixture.case_id).length, 0);
    await page.route("**/*", async route => {
      const request = route.request(), url = new URL(request.url());
      if (url.origin === target.origin && ["GET", "HEAD"].includes(request.method())) return route.continue();
      if (url.origin === target.origin && request.method() === "POST" &&
          [path + "/signoffs", path + "/advance", ...(applicationEntry ? [path + "/automate"] : [])].includes(url.pathname) && posts < 8) {
        posts++; return route.continue();
      }
      blocked++; return route.abort();
    });
    await page.goto(target.href);
    await page.locator(".sidebar").getByRole("button", { name: /授信审批/ }).click();
    await page.locator(".case-list .case-card").filter({ hasText: fixture.case_id }).click();
    await page.locator(".case-detail-panel").getByText(fixture.case_id, { exact: true }).waitFor();
    if (applicationEntry) {
      phase = "application_submit";
      assert.ok(Number.isFinite(fixture.requested_limit) && fixture.requested_limit > 0);
      assert.ok(Number.isInteger(fixture.requested_term_days) && fixture.requested_term_days > 0);
      await page.getByLabel("业务类型", { exact: true }).fill("供应链赊销");
      await page.getByLabel("申请额度（元）", { exact: true }).fill(String(fixture.requested_limit));
      await page.getByLabel("申请账期（天）", { exact: true }).fill(String(fixture.requested_term_days));
      async function submitStage(button, endpoint) {
        const [response] = await Promise.all([
          page.waitForResponse(r => new URL(r.url()).pathname === path + endpoint && r.request().method() === "POST"),
          page.getByRole("button", { name: button, exact: true }).click(),
        ]);
        assert.equal(response.status(), 200);
        current = await response.json();
        await page.waitForLoadState("networkidle");
      }
      await submitStage("完成发起审批", "/advance");
      assert.equal(current.data.approval_submit.requested_limit, fixture.requested_limit);
      assert.equal(current.data.approval_submit.requested_term_days, fixture.requested_term_days);
      for (const [stage, token, button] of [
        ["model_selection", "dev-risk", "确认模型并进入自动评分"],
        ["scoring", "dev-risk", "运行模型并形成可信评分"],
        ["credit_proposal", "dev-approver", "生成额度与授信期建议"],
      ]) {
        phase = stage;
        assert.equal(current.current_stage, stage);
        await page.getByLabel("切换演示身份").selectOption(token);
        await page.waitForLoadState("networkidle");
        await page.locator(".sidebar").getByRole("button", { name: /授信审批/ }).click();
        if (stage === "model_selection") await page.getByLabel(/^已发布模型版本/).selectOption("general");
        await submitStage(button, "/automate");
      }
      assert.equal(current.current_stage, "final_strategy");
      assert.ok(current.data.scoring.rating_run_id);
      assert.equal(current.data.credit_proposal.rating_run_id, current.data.scoring.rating_run_id);
      assert.ok(current.data.credit_proposal.suggested_limit <= fixture.requested_limit);
      fixture.proposal = current.data.credit_proposal;
    }
    const slots = current.data._workflow.credit_authority.slots;
    assert.ok(slots.length > 0 && slots.length <= 3);
    assert.ok(slots.every(slot => ["pending", "approved"].includes(slot.status)));
    const remaining = slots.filter(slot => slot.status === "pending").length;
    const identities = { risk_manager: "dev-risk", approver: "dev-approver" };
    for (let index = 0; index < remaining; index++) {
      phase = "signoff";
      const slot = current.data._workflow.credit_authority.slots.find(row => row.status === "pending");
      const token = slot.role === "approver" && current.data._workflow.credit_authority.slots.some(row => row.status === "approved" && row.role === "approver")
        ? "dev-approver-peer" : identities[slot.role];
      assert.ok(token);
      await page.getByLabel("切换演示身份").selectOption(token);
      await page.waitForLoadState("networkidle");
      const comment = page.getByLabel("会签意见", { exact: true });
      await comment.fill("合成本机浏览器独立会签核验");
      assert.equal(await page.getByRole("button", { name: "完成最终策略", exact: true }).count(), 0);
      const [response] = await Promise.all([
        page.waitForResponse(r => new URL(r.url()).pathname === path + "/signoffs" && r.request().method() === "POST"),
        page.getByRole("button", { name: "同意并流转至下一席位", exact: true }).click(),
      ]);
      assert.equal(response.status(), 200);
      current = await response.json();
      await page.waitForLoadState("networkidle");
    }
    phase = "final_strategy";
    assert.equal(current.data._workflow.credit_authority.status, "approved");
    assert.equal(new Set(current.data._workflow.credit_authority.slots.map(row => row.signed_by)).size, slots.length);
    assert.equal((await read("/api/v1/credit-facilities")).filter(row => row.case_id === fixture.case_id).length, 0);
    phase = "final_identity";
    await page.getByLabel("切换演示身份").selectOption("dev-approver");
    phase = "final_workspace";
    await page.waitForLoadState("networkidle");
    phase = "final_navigation";
    await page.locator(".sidebar").getByRole("button", { name: /授信审批/ }).click();
    phase = "compare_application_terms";
    const comparison = page.getByRole("region", { name: "申请与模型建议对比" });
    await comparison.getByText(`本次评级 ${current.data.scoring.rating}`, { exact: true }).waitFor();
    const application = current.data.approval_submit;
    const proposal = current.data.credit_proposal;
    const currency = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY" });
    assert.deepEqual(await comparison.locator("dd").allTextContents(), [
      currency.format(application.requested_limit), currency.format(proposal.suggested_limit),
      `${application.requested_term_days} 天`, `${proposal.suggested_payment_term_days} 天`,
    ]);
    const termDifference = application.requested_term_days - proposal.suggested_payment_term_days;
    if (termDifference) assert.ok((await comparison.innerText()).includes(
      `申请账期比建议${termDifference > 0 ? "长" : "短"} ${Math.abs(termDifference)} 天`));
    phase = "final_decision";
    await page.getByLabel(/^审批结论/).selectOption("有条件通过");
    phase = "final_limit";
    const approvedLimit = (Math.round(fixture.proposal.suggested_limit * 100) - 1) / 100;
    assert.ok(approvedLimit > 0);
    const limitInput = page.getByLabel("最终批准额度（元）", { exact: true });
    await limitInput.fill(String(approvedLimit));
    assert.equal(await limitInput.evaluate(input => input.validity.stepMismatch), false);
    await page.getByLabel("最终批准账期（天）", { exact: true }).fill(String(fixture.proposal.suggested_payment_term_days));
    await page.getByLabel(/^偏差原因类别/).selectOption("审慎下调");
    await page.getByLabel(/^具体调整原因/).fill("合成本机验收审慎下调一分钱并核对精度");
    phase = "final_submit";
    const [response] = await Promise.all([
      page.waitForResponse(r => new URL(r.url()).pathname === path + "/advance" && r.request().method() === "POST"),
      page.getByRole("button", { name: "完成最终策略", exact: true }).click(),
    ]);
    assert.equal(response.status(), 200);
    const completed = await response.json();
    assert.equal(completed.status, "已完成");
    const preciseMoney = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY", minimumFractionDigits: 2, maximumFractionDigits: 2 });
    await page.waitForFunction(expected => document.querySelectorAll(".completion-decision-grid strong")[1]?.textContent === expected,
      preciseMoney.format(approvedLimit));
    phase = "delivery";
    await page.getByRole("region", { name: "会签与台账核对" })
      .getByText("当前台账与最终审批条款一致", { exact: true }).waitFor();
    await page.getByRole("button", { name: "前往贷后管理", exact: true }).click();
    await page.getByRole("heading", { name: "贷后优先队列", exact: true }).waitFor();
    const rows = (await read("/api/v1/credit-facilities")).filter(row => row.case_id === fixture.case_id);
    assert.equal(rows.length, 1);
    assert.equal(rows[0].approved_limit, approvedLimit);
    assert.equal(rows[0].payment_term_days, fixture.proposal.suggested_payment_term_days);
    assert.equal(completed.credit_facility.id, rows[0].id);
    assert.deepEqual(completed.data._workflow.decision_origin, current.data._workflow.decision_origin);
    const persisted = await read(path);
    assert.equal(persisted.status, "已完成");
    assert.equal(persisted.data.final_strategy.approved_limit, rows[0].approved_limit);
    assert.equal(persisted.data.final_strategy.approved_payment_term_days, rows[0].payment_term_days);
    assert.deepEqual(persisted.data._workflow.credit_authority, completed.data._workflow.credit_authority);
    for (const [stage, snapshot] of Object.entries(originalGates)) {
      if (snapshot) assert.deepEqual(persisted.data[stage].document_gate_snapshot, snapshot);
    }
    phase = "final_submit_replay";
    const originalRequest = response.request();
    assert.equal(originalRequest.url(), target.origin + path + "/advance");
    const replayBody = originalRequest.postDataBuffer();
    assert.ok(replayBody?.length);
    const replay = await page.request.post(target.origin + path + "/advance", {
      data: replayBody,
      headers: { Authorization: "Bearer dev-approver", "Content-Type": "application/json" },
      maxRedirects: 0,
    });
    assert.equal(replay.status(), 409);
    assert.equal((await replay.json()).detail, "审批流程已经终止");
    const afterReplay = await read(path);
    assert.equal(afterReplay.status, persisted.status);
    assert.equal(afterReplay.row_version, persisted.row_version);
    assert.deepEqual(afterReplay.data, persisted.data);
    const replayRows = (await read("/api/v1/credit-facilities")).filter(row => row.case_id === fixture.case_id);
    assert.deepEqual(replayRows, rows);
    assert.equal(posts, remaining + 1 + (applicationEntry ? 4 : 0)); assert.equal(blocked, 0); assert.equal(errors, 0);
    console.log(JSON.stringify({ status: "passed", evidence_scope: "local-postgres-synthetic-browser",
      signoffs_in_this_run: remaining, total_signoffs: slots.length, facility_count: rows.length, final_submit_replay_status: replay.status(),
      checks: [...(applicationEntry ? ["application_submit_ui", "model_selection_ui", "rating_ui", "credit_proposal_ui", "requested_limit_cap"] : []),
        ...(remaining ? ["final_strategy_hidden_while_signoff_pending"] : []),
        ...(Object.values(originalGates).every(Boolean) ? ["both_document_gate_snapshots_preserved"] : []),
        "application_terms_comparison_ui", "no_facility_before_final_strategy", "final_strategy_ui", "cent_amount_submission", "cent_amount_display", "facility_delivery", "approved_terms", "persisted_signoffs", "decision_origin", "final_submit_replay_conflict_without_state_change"] }));
  } finally { await browser.close(); }
}
main().catch(error => { console.error(JSON.stringify({ status: "failed", phase, error_kind: error.name === "TimeoutError" ? "timeout" : "assertion_or_runtime" })); process.exitCode = 1; });
