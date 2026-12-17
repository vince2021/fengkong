"use strict";

// Local development smoke only; never emits page content or credentials.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");

async function verifyRoadshowDownload(page, expectedComparisonHash) {
  const [download, response] = await Promise.all([
    page.waitForEvent("download"),
    page.waitForResponse(response => new URL(response.url()).pathname === "/api/v1/sales-demo/pilot-package"),
    page.getByRole("button", { name: "下载路演与试点资料包", exact: true }).click(),
  ]);
  assert.equal(response.status(), 200, "roadshow package API");
  assert.equal(download.suggestedFilename(), "enterprise-credit-platform-roadshow-pilot-package.zip");
  const headers = response.headers();
  const receipt = page.getByRole("region", { name: "本次资料包下载摘要" });
  await receipt.getByText(download.suggestedFilename(), { exact: true }).waitFor();
  for (const name of ["x-package-hash", "x-evidence-hash"]) {
    assert.match(headers[name], /^[a-f0-9]{64}$/);
    await receipt.getByText(headers[name], { exact: true }).waitFor();
  }
  const [receiptDownload] = await Promise.all([
    page.waitForEvent("download"),
    receipt.getByRole("button", { name: "下载校验摘要" }).click(),
  ]);
  assert.equal(receiptDownload.suggestedFilename(), "roadshow-package-download.json");
  execFileSync(process.env.LOCAL_SMOKE_PYTHON || "python3", [
    "-I", require("node:path").join(__dirname, "verify_roadshow_package.py"), await download.path(),
    "--download-receipt", await receiptDownload.path(),
    "--expected-package-hash", headers["x-package-hash"],
    "--expected-manifest-hash", headers["x-evidence-hash"],
    "--expected-comparison-hash", expectedComparisonHash,
  ], { stdio: "ignore", timeout: 10000 });
}

async function main() {
  const target = new URL(process.env.LOCAL_SMOKE_URL || "http://127.0.0.1:5173/");
  assert.equal(target.protocol, "http:");
  assert.equal(target.hostname, "127.0.0.1");
  assert.equal(target.pathname, "/");
  assert.equal(target.search + target.hash + target.username + target.password, "");
  const browser = await chromium.launch({ headless: true, executablePath: process.env.TEST_BROWSER });
  const failures = [];
  let pageErrors = 0, blockedWrites = 0;
  const seen = new Set();
  try {
    const page = await browser.newPage();
    page.on("pageerror", () => { pageErrors++; });
    await page.route("**/*", async route => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.origin !== target.origin || !["GET", "HEAD"].includes(request.method())) {
        blockedWrites++;
        return route.abort();
      }
      return route.continue();
    });
    page.on("response", response => {
      const path = new URL(response.url()).pathname;
      if (!path.startsWith("/api/v1/")) return;
      if (response.status() >= 400) failures.push(response.status());
      else seen.add(path);
    });
    await page.goto(target.href);
    await Promise.all([
      page.waitForResponse(r => new URL(r.url()).pathname === "/api/v1/counterparties" && r.status() === 200),
      page.getByRole("button", { name: /客商中心/ }).click(),
    ]);
    await page.getByRole("button", { name: /贷后管理/ }).click();
    await page.getByRole("heading", { name: "贷后优先队列", exact: true }).waitFor();
    await page.waitForLoadState("networkidle");
    for (const endpoint of ["/auth/me", "/counterparties", "/credit-facilities", "/credit-facilities/summary"]) {
      assert.ok(seen.has(`/api/v1${endpoint}`), "required API response missing");
    }
    const comparisonResponse = page.waitForResponse(r =>
      new URL(r.url()).pathname === "/api/v1/sales-demo/showcases/champion-challenger");
    await page.getByRole("button", { name: /风险总览/ }).click();
    const comparison = await comparisonResponse;
    assert.equal(comparison.status(), 200, "roadshow comparison API");
    const comparisonBody = await comparison.json();
    assert.equal(comparisonBody.supervised_metrics.status, "degraded_to_unsupervised");
    assert.equal(comparisonBody.supervised_metrics.champion_ks, null);
    assert.equal(comparisonBody.supervised_metrics.champion_confusion_matrix, null);
    const comparisonNotice = page.locator(".sales-degraded-proof");
    await comparisonNotice.getByText("已降级为非监督证据", { exact: true }).waitFor();
    assert.match(comparisonBody.evidence.comparison_hash, /^[a-f0-9]{64}$/);
    await comparisonNotice.getByText(comparisonBody.evidence.comparison_hash, { exact: true }).waitFor();
    const roadshowEntry = page.getByRole("button", { name: "开始 5 分钟演示", exact: true });
    assert.match(await page.locator("#sales-roadshow-scope").textContent(), /制造业供应商准入.*合成样本/);
    const [entryResponse] = await Promise.all([
      page.waitForResponse(r => new URL(r.url()).pathname === "/api/v1/sales-demo/scenarios/manufacturing_supplier"),
      roadshowEntry.press("Enter"),
    ]);
    assert.equal(entryResponse.status(), 200, "keyboard roadshow entry API");
    await page.locator("#sales-theater-heading:focus").waitFor();
    const card = page.locator(".sales-scenario-card").filter({ has: page.getByRole("heading", { name: "制造业供应商准入" }) });
    const theater = page.locator("#sales-demo-theater");
    const endpoint = "/api/v1/sales-demo/scenarios/manufacturing_supplier";
    const observed = [];
    for (const story of [
      { key: null, action: card.getByRole("button", { name: /进入场景演示/ }), strategy: /^(自动准入|准入|优先准入|正常准入)$/ },
      { key: "review", action: theater.getByRole("button", { name: "关注供应商" }), strategy: /复核/ },
      { key: "reject", action: theater.getByRole("button", { name: "高风险替代商" }), strategy: /^(禁入|拒绝)$/ },
      { key: "stable", action: theater.getByRole("button", { name: "稳健供应商" }), strategy: /^(自动准入|准入|优先准入|正常准入)$/ },
    ]) {
      const [response] = await Promise.all([
        page.waitForResponse(response => {
          const url = new URL(response.url());
          return url.pathname === endpoint && url.searchParams.get("story") === story.key;
        }),
        story.action.click(),
      ]);
      assert.equal(response.status(), 200, "roadshow scenario API");
      const run = await response.json();
      assert.match(run.result.access_strategy, story.strategy);
      assert.match(run.evidence.evidence_hash, /^[a-f0-9]{64}$/);
      await theater.locator(".sales-decision-output").getByText(run.result.access_strategy, { exact: true }).waitFor();
      const { suggested_limit: limit, suggested_payment_term_days: term } = run.result;
      assert.ok(Number.isFinite(limit) && limit >= 0);
      assert.ok(Number.isInteger(term) && term >= 0);
      if (story.key === "reject") {
        assert.equal(limit, 0, "rejected sample limit");
        assert.equal(term, 0, "rejected sample term");
      }
      const metric = label => theater.locator(".sales-decision-output > div")
        .filter({ has: page.getByText(label, { exact: true }) }).locator("strong");
      await metric("建议额度").getByText(`${(limit / 10_000).toFixed(0)} 万`, { exact: true }).waitFor();
      await metric("建议账期").getByText(`${term} 天`, { exact: true }).waitFor();
      observed.push(run.evidence.evidence_hash);
    }
    assert.equal(new Set(observed).size, 3, "each story should have distinct evidence");
    assert.equal(observed[0], observed[3], "fixed sample evidence should be reproducible");
    await theater.getByText("查看本次演示的样本、版本与结果引用", { exact: true }).click();
    await theater.getByText(observed[3], { exact: true }).waitFor();
    await page.waitForLoadState("networkidle");
    await verifyRoadshowDownload(page, comparisonBody.evidence.comparison_hash);
    assert.equal(pageErrors, 0, "browser runtime errors");
    assert.deepEqual(failures, [], "API error responses");
    assert.equal(blockedWrites, 0, "unexpected write or external request attempted");
    console.log(JSON.stringify({ status: "passed", target: "local_development", read_only: true,
      api_error_count: failures.length, page_error_count: pageErrors, blocked_request_count: blockedWrites,
      checks: ["counterparty_page", "post_credit_page", "real_api_responses", "keyboard_roadshow_entry", "roadshow_three_outcomes", "roadshow_evidence_replay",
        "roadshow_credit_terms", "roadshow_unsupervised_comparison", "roadshow_pilot_package"] }));
  } finally { await browser.close(); }
}

main().catch(() => { console.error("Local browser smoke failed; no page content captured."); process.exitCode = 1; });
