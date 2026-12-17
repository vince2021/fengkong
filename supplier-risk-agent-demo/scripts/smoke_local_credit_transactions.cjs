"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { randomUUID } = require("node:crypto");
const { chromium } = require("playwright");
let phase = "preflight";

async function main() {
  assert.equal(process.env.CONFIRM_LOCAL_CREDIT_BROWSER, "1");
  const target = new URL(process.env.LOCAL_SMOKE_URL);
  assert.equal(target.protocol, "http:");
  assert.equal(target.hostname, "127.0.0.1");
  assert.equal(target.pathname, "/");
  assert.equal(target.search + target.hash + target.username + target.password, "");
  const fixture = JSON.parse(fs.readFileSync(process.env.LOCAL_CREDIT_FIXTURE, "utf8"));
  assert.match(fixture.facility_id, /^[a-f0-9-]{36}$/);
  const path = `/api/v1/credit-facilities/${fixture.facility_id}`;
  const browser = await chromium.launch({ headless: true, executablePath: process.env.TEST_BROWSER });
  let errors = 0, posts = 0, blocked = 0;
  try {
    const page = await browser.newPage();
    page.on("pageerror", () => { errors++; });
    const headers = { Authorization: "Bearer dev-manager" };
    async function read(suffix) {
      const response = await page.request.get(target.origin + suffix, { headers, maxRedirects: 0 });
      assert.equal(response.status(), 200);
      return response.json();
    }
    const runtime = await read("/api/v1/health/workspace");
    assert.equal(runtime.runtime.environment, "development");
    assert.equal(runtime.runtime.auth_mode, "dev");
    assert.equal(runtime.database.dialect, "postgresql");
    assert.equal(runtime.database.at_head, true);
    const before = await read(path);
    assert.equal(before.case_id, fixture.case_id);
    assert.equal(before.approved_limit, fixture.approved_limit);
    assert.equal(before.payment_term_days, fixture.payment_term_days);
    assert.equal(before.used_limit, 0);
    assert.ok(before.available_limit >= 0.01);
    const refs = { drawdown: `BROWSER-DRAW-${randomUUID()}`, repayment: `BROWSER-REPAY-${randomUUID()}` };
    await page.route("**/*", async route => {
      const request = route.request(), url = new URL(request.url());
      if (url.origin === target.origin && ["GET", "HEAD"].includes(request.method())) return route.continue();
      if (url.origin === target.origin && url.pathname === path + "/transactions" && request.method() === "POST") {
        const body = request.postDataJSON();
        if (body.amount === 0.01 && refs[body.transaction_type] === body.transaction_ref && posts < 2) {
          posts++; return route.continue();
        }
      }
      blocked++; return route.abort();
    });
    await page.goto(target.href);
    await page.getByRole("button", { name: /贷后管理/ }).click();
    await page.getByLabel("额度交易金额").waitFor();
    for (const kind of ["drawdown", "repayment"]) {
      phase = kind + "_edit";
      await page.getByLabel("额度交易类型").selectOption(kind);
      await page.getByLabel("额度交易金额").fill("0.01");
      await page.getByLabel("业务交易号").fill(refs[kind]);
      await page.getByLabel("额度交易原因").fill("合成本机浏览器授信验收");
      const [response] = await Promise.all([
        page.waitForResponse(r => new URL(r.url()).pathname === path + "/transactions" && r.request().method() === "POST"),
        page.getByRole("button", { name: kind === "drawdown" ? "提交额度占用" : "确认回款归还", exact: true }).click(),
      ]);
      phase = kind + "_receipt";
      assert.equal(response.status(), 200);
      const receipt = await response.json();
      assert.equal(receipt.idempotent, false);
      assert.equal(receipt.facility.used_limit, kind === "drawdown" ? 0.01 : 0);
      phase = kind + "_notice";
      await page.locator(".notice.success").filter({ hasText: kind === "drawdown" ? "额度占用成功" : "额度归还成功" }).waitFor();
      await page.reload();
      phase = kind + "_reload";
      await page.getByRole("button", { name: /贷后管理/ }).click();
      await page.getByLabel("额度交易金额").waitFor();
      const observed = await read(path);
      assert.equal(observed.used_limit, kind === "drawdown" ? 0.01 : 0);
      assert.equal(observed.available_limit, before.approved_limit - observed.used_limit);
      assert.equal(observed.payment_term_days, before.payment_term_days);
      const money = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY", minimumFractionDigits: 2, maximumFractionDigits: 2 });
      await page.waitForFunction(expected => {
        const amounts = document.querySelectorAll(".facility-balance strong");
        return amounts[1]?.textContent === expected.used && amounts[2]?.textContent === expected.available;
      }, { used: money.format(observed.used_limit), available: money.format(observed.available_limit) });
    }
    const after = await read(path);
    assert.equal(after.transactions.length, before.transactions.length + 2);
    for (const ref of Object.values(refs)) assert.equal(after.transactions.filter(row => row.transaction_ref === ref).length, 1);
    assert.equal(errors, 0); assert.equal(blocked, 0); assert.equal(posts, 2);
    console.log(JSON.stringify({ status: "passed", evidence_scope: "local-postgres-synthetic-browser",
      checks: ["drawdown_ui", "repayment_ui", "reload_persistence", "approved_terms_preserved", "one_entry_per_reference"],
      transaction_posts: posts, page_errors: errors, blocked_requests: blocked }));
  } finally { await browser.close(); }
}
main().catch(error => { console.error(JSON.stringify({ status: "failed", phase, error_kind: error.name === "TimeoutError" ? "timeout" : "assertion_or_runtime" })); process.exitCode = 1; });
