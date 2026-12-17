"use strict";
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

async function main() {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.TEST_BROWSER });
  try {
    const page = await browser.newPage();
    let failRefresh = false, reviewCount = 0;
    const facility = {
      id: "facility-test", case_id: "case-test", counterparty_id: "party-test", counterparty_name: "合成测试企业",
      approved_limit: 100000, used_limit: 10000, opening_balance: 0, available_limit: 90000, utilization_rate: 0.1,
      payment_term_days: 30, rating: "A", access_strategy: "正常", monitoring_frequency: "monthly", status: "active",
      effective_at: null, expires_at: null, last_review_at: null, next_review_at: null, control_condition_count: 0,
      pending_control_count: 0, overdue_control_count: 0, critical_control_count: 0, row_version: 1,
      transactions: [], control_conditions: [], renewal_case: null,
    };
    const summary = { active_facilities: 1, approved_limit: 100000, used_limit: 10000, available_limit: 90000,
      active_used_limit: 10000, frozen_used_limit: 0, expired_used_limit: 0, restricted_used_limit: 0,
      closed_used_limit: 0, other_used_limit: 0, unresolved_alerts: 0, critical_alerts: 0 };
    await page.route("**/api/v1/**", async route => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      let status = 200, body = [];
      if (path === "/api/v1/auth/me") body = { subject: "test-risk", name: "合成风控", roles: ["risk_manager"], permissions: ["*"], tenant_id: "test-tenant", client_id: "test-client", counterparty_id: null };
      else if (path === "/api/v1/credit-facilities/facility-test/reviews" && request.method() === "POST") {
        reviewCount++; failRefresh = true; body = {};
      } else if (path === "/api/v1/credit-facilities/summary") {
        if (failRefresh && process.env.TEST_REFRESH_FAILURE === "summary") { status = 503; body = { detail: "合成刷新失败" }; } else body = summary;
      } else if (path === "/api/v1/credit-facilities") body = [facility];
      else if (path === "/api/v1/credit-facilities/facility-test") {
        if (failRefresh && process.env.TEST_REFRESH_FAILURE === "detail") { status = 503; body = { detail: "合成详情失败" }; } else body = facility;
      }
      else if (path === "/api/v1/health/workspace") { status = 503; body = {}; }
      else if (request.method() !== "GET") { status = 403; body = {}; }
      await route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    });
    await page.goto(process.env.TEST_APP_URL);
    await page.getByRole("button", { name: /贷后管理/ }).click();
    await page.getByLabel("复评结论").fill("合成测试复评结论");
    await page.getByRole("button", { name: "完成贷后复评" }).click();
    await page.getByText("贷后复评已完成；台账刷新未完成，请重新加载后核对，勿重复提交。").waitFor();
    const warning = page.getByRole("alert").filter({ hasText: "台账刷新失败" });
    await warning.waitFor();
    assert.equal(await page.getByLabel("复评结论").isDisabled(), true);
    const scanButton = page.getByRole("button", { name: "运行贷后扫描" });
    assert.equal(await scanButton.isDisabled(), true);
    assert.equal(await warning.getByRole("button", { name: "重新加载" }).isEnabled(), true);
    assert.equal(reviewCount, 1);
    failRefresh = false;
    await warning.getByRole("button", { name: "重新加载" }).click();
    await warning.waitFor({ state: "hidden" });
    assert.equal(await page.getByLabel("复评结论").isEnabled(), true);
    assert.equal(await scanButton.isEnabled(), true);
    assert.equal(reviewCount, 1);
  } finally {
    await browser.close();
  }
}

main().catch(() => { process.stderr.write("post_credit_refresh_browser_failed\n"); process.exitCode = 1; });
