"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");
let phase = "preflight";
async function main() {
  assert.equal(process.env.CONFIRM_LOCAL_DOCUMENT_BROWSER, "1");
  const target = new URL(process.env.LOCAL_SMOKE_URL);
  assert.equal(target.protocol, "http:"); assert.equal(target.hostname, "127.0.0.1");
  assert.equal(target.pathname, "/"); assert.equal(target.search + target.hash + target.username + target.password, "");
  const fixture = JSON.parse(fs.readFileSync(process.env.LOCAL_DOCUMENT_FIXTURE, "utf8"));
  assert.match(fixture.case_id, /^CR-[A-Z0-9-]+$/);
  const path = `/api/v1/approval-cases/${fixture.case_id}`;
  const browser = await chromium.launch({ headless: true, executablePath: process.env.TEST_BROWSER });
  let blocked = 0, errors = 0;
  const documents = [];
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
    const initialStage = (await read(path)).current_stage;
    assert.ok(["registration", "document_upload"].includes(initialStage));
    if (process.env.LOCAL_DOCUMENT_REQUIRE_REGISTRATION === "1") assert.equal(initialStage, "registration");
    await page.route("**/*", async route => {
      const r = route.request(), url = new URL(r.url());
      if (url.origin === target.origin && (["GET", "HEAD"].includes(r.method()) || r.method() === "POST" &&
          ([path + "/advance", path + "/automate", "/api/v1/documents"].includes(url.pathname) ||
           documents.some(d => url.pathname === `/api/v1/documents/${d.id}/review`)))) return route.continue();
      blocked++; return route.abort();
    });
    const nav = name => page.locator(".sidebar").getByRole("button", { name: new RegExp(name) }).click();
    async function openCase() {
      await nav("授信审批");
      await page.locator(".case-list .case-card").filter({ hasText: fixture.case_id }).click();
      await page.locator(".case-detail-panel").getByText(fixture.case_id, { exact: true }).waitFor();
    }
    async function submit(button, endpoint) {
      const [response] = await Promise.all([
        page.waitForResponse(r => new URL(r.url()).pathname === endpoint && r.request().method() === "POST"),
        page.getByRole("button", { name: button, exact: true }).click(),
      ]);
      assert.ok([200, 201].includes(response.status())); const result = await response.json();
      await page.waitForLoadState("networkidle"); return result;
    }
    await page.goto(target.href);
    await openCase();
    phase = "registration";
    if (initialStage === "registration") {
      await page.getByLabel("业务联系人", { exact: true }).fill("合成浏览器联系人");
      const registered = await submit("完成客户注册", path + "/advance");
      assert.equal(registered.current_stage, "document_upload");
    }
    phase = "missing_gate";
    if (initialStage === "registration") {
      assert.equal(await page.getByRole("button", { name: "检查资料门禁并进入补件", exact: true }).isDisabled(), true);
    }
    phase = "upload";
    await page.getByRole("button", { name: "前往资料中心", exact: true }).click();
    const existing = (await read("/api/v1/documents")).filter(d => d.case_id === fixture.case_id);
    for (const type of ["营业执照", "近三年审计报告", "征信授权书"]) {
      const saved = existing.find(d => d.document_type === type);
      if (saved) { assert.equal(saved.review_status, "pending_review"); documents.push(saved); continue; }
      phase = "upload_select";
      await page.getByLabel(/^资料类型/).selectOption(type);
      phase = "upload_file";
      await page.locator('input[type="file"]').setInputFiles({ name: "synthetic.txt", mimeType: "text/plain", buffer: Buffer.from("合成浏览器验收资料，仅用于本机测试 " + type) });
      phase = "upload_submit";
      const document = await submit(`上传「${type}」`, "/api/v1/documents");
      assert.equal(document.case_id, fixture.case_id); assert.equal(document.review_status, "pending_review");
      documents.push(document);
      phase = "upload_complete";
      await page.waitForFunction(() => document.querySelector('input[type="file"]') &&
        [...document.querySelectorAll('button')].some(button => button.textContent?.startsWith('上传「') && button.disabled));
    }
    phase = "unverified_gate";
    await openCase();
    assert.equal(await page.getByRole("button", { name: "检查资料门禁并进入补件", exact: true }).isDisabled(), true);
    await page.getByLabel("切换演示身份").selectOption("dev-risk");
    await page.waitForLoadState("networkidle");
    await openCase();
    await page.getByRole("button", { name: "前往资料中心", exact: true }).click();
    phase = "independent_review";
    for (const document of documents) {
      phase = "review_open";
      const item = page.locator(".document-checklist-list article").filter({ has: page.locator("header strong", { hasText: document.document_type }) });
      await item.getByRole("button", { name: "逐项检查", exact: true }).click();
      phase = "review_checks";
      const checks = item.locator(".document-review-form select");
      assert.equal(await checks.count(), 5);
      for (const check of await checks.all()) await check.selectOption("pass");
      await item.getByLabel("本次独立检查意见", { exact: true }).fill("合成资料五项独立核验，仅作本机演练");
      phase = "review_submit";
      const reviewed = await submit("核验通过", `/api/v1/documents/${document.id}/review`);
      assert.equal(reviewed.review_status, "verified"); assert.notEqual(reviewed.reviewed_by, reviewed.uploaded_by);
    }
    phase = "gate_progression";
    await page.getByLabel("切换演示身份").selectOption("dev-manager");
    await page.waitForLoadState("networkidle");
    await openCase();
    assert.equal((await submit("检查资料门禁并进入补件", path + "/automate")).current_stage, "supplement");
    assert.equal((await submit("检查补件门禁并发起审批", path + "/automate")).current_stage, "approval_submit");
    phase = "snapshot_reference";
    const persisted = await read(path);
    for (const [stage, label] of [["document_upload", "初始资料"], ["supplement", "补件"]]) {
      const snapshot = persisted.data[stage].document_gate_snapshot;
      assert.match(snapshot.snapshot_hash, /^[a-f0-9]{64}$/);
      const details = page.getByRole("region", { name: "已通过的资料门禁" }).locator("details")
        .filter({ hasText: label + " · 查看通过时的核验记录" });
      await details.locator("summary").click();
      const [download] = await Promise.all([page.waitForEvent("download"),
        details.getByRole("button", { name: "下载资料门禁引用" }).click()]);
      assert.equal(download.suggestedFilename(), `approval-${stage}-gate-reference.json`);
      const ref = JSON.parse(fs.readFileSync(await download.path(), "utf8"));
      assert.deepEqual(ref, { schema_version: "approval-document-gate-reference-v1", scope: "completed_gate_reference_only",
        case_id: fixture.case_id, stage, case_row_version: snapshot.case_row_version,
        checked_at: snapshot.checked_at, snapshot_hash: snapshot.snapshot_hash });
    }
    assert.equal(blocked, 0); assert.equal(errors, 0);
    console.log(JSON.stringify({ status: "passed", evidence_scope: "local-postgres-synthetic-browser", initial_stage: initialStage, documents_verified: documents.length,
      checks: [...(initialStage === "registration" ? ["registration_ui", "missing_gate_disabled"] : []), "upload_ui", "unverified_gate_disabled", "independent_review_ui", "document_gates_ui", "gate_references_match_persisted_snapshots"] }));
  } finally { await browser.close(); }
}
main().catch(error => { console.error(JSON.stringify({ status: "failed", phase, error_kind: error.name === "TimeoutError" ? "timeout" : "assertion_or_runtime" })); process.exitCode = 1; });
