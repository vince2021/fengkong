"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { randomUUID } = require("node:crypto");
const { chromium } = require("playwright");

const scope = "local-synthetic-facility-alert";
const facilities = "/api/v1/credit-facilities";
const risk = "dev-risk";
const auditor = "dev-auditor";
let phase = "preflight";

async function main() {
  assert.equal(process.env.CONFIRM_LOCAL_FACILITY_ALERT, "1");
  const target = new URL(process.env.LOCAL_SMOKE_URL);
  assert.equal(target.protocol, "http:");
  assert.equal(target.hostname, "127.0.0.1");
  assert.equal(target.pathname, "/");
  assert.equal(target.username + target.password + target.hash + target.search, "");
  const fixture = JSON.parse(fs.readFileSync(process.env.LOCAL_CREDIT_FIXTURE, "utf8"));
  assert.match(fixture.facility_id, /^[a-f0-9-]{36}$/);
  assert.match(fixture.case_id, /^CR-[A-Z0-9-]+$/);
  assert.match(fixture.evidence_hash, /^[a-f0-9]{64}$/);
  const output = process.env.LOCAL_ALERT_OUTPUT_DIR;
  assert.ok(path.isAbsolute(output));
  fs.mkdirSync(output, { mode: 0o700 });
  const facilityPath = `${facilities}/${fixture.facility_id}`;
  const title = `本机验收风险事件 ${randomUUID()}`;
  const description = "合成事件，仅用于验收回款监控";
  const conclusion = "已核对合成资料，持续监控并闭环";
  const source = "本机试点验收";
  let reference;

  const browser = await chromium.launch({ executablePath: process.env.TEST_BROWSER });
  try {
    const context = await browser.newContext({ serviceWorkers: "block", acceptDownloads: true });
    const page = await context.newPage();
    let armed;
    let posts = 0;
    let blocked = 0;
    let errors = 0;
    page.setDefaultTimeout(12000);
    page.on("pageerror", () => errors++);
    await context.route("**/*", route => {
      const req = route.request();
      const url = new URL(req.url());
      if (url.origin === target.origin) {
        if (["GET", "HEAD"].includes(req.method())) return route.continue();
        if (armed && req.method() === "POST" && url.pathname === armed.endpoint && !url.search
            && req.headers().authorization === `Bearer ${risk}` && armed.matches(req.postDataJSON())) {
          armed = null;
          posts++;
          return route.continue();
        }
      }
      blocked++;
      return route.abort();
    });

    async function read(endpoint, token = risk) {
      const response = await context.request.get(new URL(endpoint, target).href, {
        headers: { Authorization: `Bearer ${token}` }, maxRedirects: 0, timeout: 10000,
      });
      assert.equal(response.status(), 200, endpoint);
      return response.json();
    }

    async function submit(endpoint, status, button, matches) {
      armed = { endpoint, matches };
      const [response] = await Promise.all([
        page.waitForResponse(item => item.url() === new URL(endpoint, target).href && item.request().method() === "POST"),
        button.click(),
      ]);
      assert.equal(response.status(), status, endpoint);
      assert.equal(armed, null);
      return response.json();
    }

    const health = await read("/api/v1/health/workspace", auditor);
    assert.deepEqual(health.runtime, { environment: "development", auth_mode: "dev" });
    assert.equal(health.scope.tenant_id, "tenant-demo-hengxin");
    assert.equal(health.status, "ready");
    assert.equal(health.database.at_head, true);
    assert.ok(["sqlite", "postgresql"].includes(health.database.dialect));
    const available = await read(facilities);
    assert.equal(available.length, 1);
    const initial = await read(facilityPath);
    assert.equal(available[0].id, initial.id);
    assert.equal(initial.case_id, fixture.case_id);
    assert.equal(initial.status, "active");
    assert.equal(initial.approved_limit, fixture.approved_limit);
    assert.equal(initial.payment_term_days, fixture.payment_term_days);
    const approval = await read(`/api/v1/approval-cases/${fixture.case_id}`);
    assert.equal(approval.data._workflow.decision_origin.evidence_hash, fixture.evidence_hash);

    const identity = page.getByRole("combobox", { name: "切换演示身份" });
    const openFacilities = () => page.getByRole("button", { name: /贷后管理/ }).click();
    const warning = page.locator(".facility-alert-panel");
    const detail = page.locator(".facility-detail-panel");
    phase = "register";
    await page.goto(target.href);
    await identity.selectOption(risk);
    await openFacilities();
    await detail.getByText(fixture.case_id, { exact: true }).waitFor();
    await page.getByLabel("风险事件类型").selectOption("payment_overdue");
    await page.getByLabel("风险事件来源").fill(source);
    await page.getByLabel("风险事件标题").fill(title);
    await page.getByLabel("风险事实与影响").fill(description);
    const created = await submit(`${facilityPath}/risk-events`, 201, page.getByRole("button", { name: "登记并生成预警" }),
      body => body?.title === title && body.description === description && body.source === source
        && body.event_type === "payment_overdue" && body.severity === "warning"
        && /^MANUAL-\d+$/.test(body.external_event_id) && Object.keys(body.payload ?? {}).length === 0);
    assert.equal(created.idempotent, false);
    assert.equal(created.alert.facility_id, initial.id);
    assert.equal(created.alert.status, "open");
    assert.equal(created.risk_event.linked_alert_id, created.alert.id);
    const alertId = created.alert.id;
    assert.match(alertId, /^[a-f0-9-]{36}$/);
    const alertPath = `${facilities}/alerts/${alertId}`;
    const alertRow = warning.locator(".facility-alert").filter({ hasText: alertId });
    await alertRow.getByRole("button", { name: "查看关联台账" }).click();
    await detail.getByText(fixture.case_id, { exact: true }).waitFor();
    await detail.and(page.locator(":focus")).waitFor();

    phase = "acknowledge";
    const acknowledged = await submit(`${alertPath}/acknowledge`, 200, alertRow.getByRole("button", { name: "确认接收" }),
      body => body === null);
    assert.equal(acknowledged.id, alertId);
    assert.equal(acknowledged.status, "acknowledged");
    assert.ok(acknowledged.row_version > created.alert.row_version);
    await alertRow.locator("small").filter({ hasText: "已确认" }).waitFor();

    phase = "dispose";
    await alertRow.getByRole("button", { name: "处置预警" }).click();
    await page.getByPlaceholder("核查结论、控制依据与后续安排").fill(conclusion);
    const beforeDisposition = await read(facilityPath);
    const disposed = await submit(`${alertPath}/dispose`, 200, page.getByRole("button", { name: "提交处置结论" }),
      body => body?.action === "monitor" && body.conclusion === conclusion && body.target_limit === undefined
        && body.expected_alert_version === acknowledged.row_version && body.expected_facility_version === beforeDisposition.row_version);
    assert.equal(disposed.alert.status, "resolved");
    assert.ok(disposed.alert.row_version > acknowledged.row_version);
    await alertRow.getByText("已闭环", { exact: true }).waitFor();

    phase = "verify_history";
    await page.reload();
    await identity.selectOption(auditor);
    await openFacilities();
    await alertRow.getByText("查看预警与处置记录", { exact: true }).click();
    const restored = (await read(`${facilities}/alerts`, auditor)).find(row => row.id === alertId);
    const { counterparty_id, counterparty_name, ...persistedAlert } = restored;
    assert.equal(counterparty_id, initial.counterparty_id);
    assert.equal(counterparty_name, initial.counterparty_name);
    assert.deepEqual(persistedAlert, disposed.alert);
    const event = (await read(`${facilities}/risk-events`, auditor)).find(row => row.id === created.risk_event.id);
    assert.equal(event.status, "resolved");
    assert.equal(event.linked_alert_id, alertId);
    assert.equal(event.resolved_at, restored.resolved_at);
    assert.ok(restored.acknowledged_at && restored.resolved_at);
    await alertRow.getByText(`关联台账：${initial.id} · 申请 ${fixture.case_id}`, { exact: true }).waitFor();
    await alertRow.getByText(`处置结论：${conclusion}`, { exact: true }).waitFor();
    for (const [label, actor] of [["确认接收", restored.acknowledged_by], ["闭环", restored.resolved_by]]) {
      assert.equal(actor, "风控经理");
      await alertRow.getByText(new RegExp(`^${label}：${actor}`)).waitFor();
    }
    const audit = await read(`/api/v1/audit-events?aggregate_id=${initial.id}`, auditor);
    for (const type of ["risk_event_ingested", "facility_alert_acknowledged", "facility_alert_disposed"]) {
      const entries = audit.filter(row => row.event_type === type && row.payload.alert_id === alertId);
      assert.equal(entries.length, 1);
      assert.equal(entries[0].actor, "风控经理");
    }
    const closed = audit.find(row => row.event_type === "facility_alert_disposed" && row.payload.alert_id === alertId);
    assert.equal(closed.payload.action, "monitor");
    assert.deepEqual(closed.payload.risk_event_ids, [event.id]);

    phase = "download";
    assert.equal(await alertRow.getByRole("button", { name: "处置预警" }).count(), 0);
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      alertRow.getByRole("button", { name: "下载预警引用" }).click(),
    ]);
    const filename = path.join(output, "facility-alert-reference.json");
    await download.saveAs(filename);
    reference = JSON.parse(fs.readFileSync(filename, "utf8"));
    const after = await read(facilityPath, auditor);
    assert.deepEqual(reference, {
      schema_version: "facility-alert-reference-v1", scope: "current_alert_reference_only",
      alert_id: restored.id, alert_type: restored.alert_type, status: restored.status,
      facility_id: after.id, case_id: after.case_id, row_version: restored.row_version,
      created_at: restored.created_at, acknowledged_at: restored.acknowledged_at, resolved_at: restored.resolved_at,
    });
    for (const field of ["case_id", "status", "approved_limit", "used_limit", "available_limit", "payment_term_days", "transactions"]) {
      assert.deepEqual(after[field], initial[field], field);
    }
    assert.equal(posts, 3);
    assert.equal(blocked, 0);
    assert.equal(errors, 0);
  } finally {
    await browser.close();
  }
  const summary = {
    status: "passed", evidence_scope: scope, customer_evidence: false, release_authorized: false,
    checks: ["event_and_alert", "linked_facility", "acknowledgment", "monitor_and_close", "audit_and_history",
      "redacted_download_matches_persisted_state", "unchanged_credit_terms_and_transactions"],
    reference,
  };
  fs.writeFileSync(path.join(output, "summary.json"), JSON.stringify(summary, null, 2) + "\n", { mode: 0o600 });
  console.log(JSON.stringify(summary));
}

main().catch(error => {
  console.error(`Facility alert smoke failed at ${phase}: ${error.message}`);
  process.exitCode = 1;
});
