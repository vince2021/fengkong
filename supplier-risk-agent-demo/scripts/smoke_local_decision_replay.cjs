"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { randomUUID } = require("node:crypto");
const { isDeepStrictEqual } = require("node:util");
const { chromium } = require("playwright");

const root = "/api/v1";
const decisionPath = root + "/decisions";
let phase = "setup";

async function main() {
  const scenario = process.argv[2] ?? "approve";
  assert.ok(["approve", "reject"].includes(scenario));
  const reject = scenario === "reject";
  const sample = reject ? "cp_supplier_reject_001" : "cp_manufacturing_supplier_001";
  const token = reject ? "dev-manager" : "dev-risk";
  const url = new URL(process.env.LOCAL_SMOKE_URL);
  assert.equal(url.protocol, "http:");
  assert.equal(url.hostname, "127.0.0.1");
  assert.equal(url.pathname, "/");
  assert.equal(url.username + url.password + url.search + url.hash, "");
  const fixture = JSON.parse(fs.readFileSync(process.env.LOCAL_DEMO_BOOTSTRAP_REPORT, "utf8"));
  assert.equal(fixture.target, "isolated_development_demo");
  assert.equal(fixture.status, "passed");
  const { tenant_id: tenant, model, pipeline, approval_demo: approval } = fixture.tenant_api;
  assert.equal(approval.evidence_scope, "local-synthetic-sales-demo");
  assert.equal(tenant, "tenant-demo-hengxin");
  assert.equal(model.key, "general");
  assert.equal(model.version, "MCR-20260711-001");
  assert.equal(pipeline.code, "PIPELINE-GENERAL");
  assert.equal(pipeline.version, 1);
  const assets = {
    model_key: model.key, model_version: model.version, pipeline_code: pipeline.code, pipeline_version: String(pipeline.version),
    rule_set_versions: { "STRONG-RULES-GENERAL": 1, "RISK-SCREENING-DEFAULT": 1 },
    rule_versions: {
      "RSP-CRITICAL": 1, "RSP-DATA-GAP": 1, "RSP-ELEVATED": 1, "RSP-SEVERE": 1,
      "SR-001": 1, "SR-002": 1, "SR-003": 1, "SR-004": 1,
    },
  };
  let rejection;
  assert.ok(path.isAbsolute(process.env.LOCAL_REPLAY_OUTPUT_DIR));
  const output = process.env.LOCAL_REPLAY_OUTPUT_DIR;
  fs.mkdirSync(output, { mode: 0o700 });

  const browser = await chromium.launch({ executablePath: process.env.TEST_BROWSER });
  try {
    const context = await browser.newContext({ serviceWorkers: "block", acceptDownloads: true });
    const page = await context.newPage();
    page.setDefaultTimeout(15000);
    let armed = null;
    let blocked = 0;
    let pageErrors = 0;
    page.on("pageerror", () => pageErrors++);
    await context.route("**/*", async route => {
      const request = route.request();
      const target = new URL(request.url());
      if (target.origin === url.origin) {
        if (["GET", "HEAD"].includes(request.method())) return route.continue();
        if (!reject && phase === "sandbox" && request.method() === "POST" && target.pathname === root + "/ratings/trace"
            && !target.search) return route.continue();
        if (armed && request.method() === "POST" && target.pathname === armed.path && !target.search) {
          const payload = request.postDataJSON();
          if (request.headers().authorization === `Bearer ${token}`
              && payload?.request_id === armed.id && payload.counterparty_id === sample && payload.input === null
              && isDeepStrictEqual(payload.assets, assets)) {
            armed = null;
            return route.continue();
          }
        }
      }
      blocked++;
      return route.abort();
    });

    async function read(endpoint, token) {
      const response = await context.request.get(new URL(root + endpoint, url).href, {
        headers: { Authorization: `Bearer ${token}` }, maxRedirects: 0, timeout: 10000,
      });
      assert.equal(response.status(), 200, endpoint);
      return response.json();
    }

    const health = await read("/health/workspace", "dev-model-admin");
    assert.deepEqual(health.runtime, { environment: "development", auth_mode: "dev" });
    assert.equal(health.scope.tenant_id, tenant);
    assert.equal(health.status, "ready");
    assert.equal(health.database.dialect, "sqlite");
    const seededCase = await read("/approval-cases/" + encodeURIComponent(approval.case_id), "dev-approver");
    assert.equal(seededCase.case_id, approval.case_id);
    assert.equal(seededCase.counterparty_id, approval.counterparty_id);
    assert.equal(seededCase.current_stage, approval.current_stage);
    async function creditState() {
      const cases = await read("/approval-cases", "dev-risk");
      const facilities = await read("/credit-facilities", "dev-risk");
      assert.ok(cases.some(row => row.case_id === approval.case_id));
      assert.equal(cases.filter(row => row.counterparty_id === sample).length, 0);
      assert.equal(facilities.filter(row => row.counterparty_id === sample).length, 0);
      return { cases: cases.map(row => row.case_id).sort(), facilities: facilities.map(row => row.id).sort() };
    }
    const before = await creditState();

    phase = "sandbox";
    await page.goto(url.href);
    await page.getByRole("combobox", { name: "切换演示身份" }).selectOption(token);
    if (reject) {
      const manager = await read("/auth/me", token);
      assert.ok(manager.permissions.includes("approvals:create"));
      await page.getByRole("button", { name: /接入沙箱/ }).click();
      await page.getByLabel("客商样本").selectOption(sample);
      const assetSelect = label => page.locator(".sandbox-form-grid label")
        .filter({ has: page.getByText(label, { exact: true }) }).locator("select");
      await assetSelect("模型").selectOption(model.key);
      await assetSelect("模型版本").selectOption(model.version);
      await assetSelect("决策管线").selectOption(pipeline.code);
      await assetSelect("管线版本").selectOption(String(pipeline.version));
      await page.getByLabel("规则集版本覆盖").fill(JSON.stringify(assets.rule_set_versions));
      await page.getByLabel("规则版本覆盖").fill(JSON.stringify(assets.rule_versions));
    } else {
      await page.getByRole("button", { name: /模型实验室/ }).click();
      await page.getByLabel("模型模板").selectOption(model.key);
      await page.getByLabel("模拟客商").selectOption(sample);
      await page.getByRole("button", { name: "为此客商准备决策请求" }).click();
    }
    await page.getByLabel("客商样本").locator(`option[value="${sample}"]`).waitFor({ state: "attached" });
    assert.equal(await page.getByLabel("客商样本").inputValue(), sample);
    const handoff = JSON.parse(await page.locator(".sandbox-request-preview pre").innerText());
    assert.equal(handoff.counterparty_id, sample);
    assert.equal(handoff.input, null);
    assert.deepEqual(handoff.assets, assets);
    const requestId = page.getByLabel("request_id", { exact: true });
    const firstId = (reject ? "LOCAL-UAT-03-" : "LOCAL-UAT-01-") + randomUUID();
    await requestId.fill(firstId);

    async function observe(endpoint, method, action, id) {
      if (method === "POST") armed = { path: endpoint, id };
      const [response] = await Promise.all([
        page.waitForResponse(item => {
          const target = new URL(item.url());
          return target.origin === url.origin && target.pathname === endpoint && item.request().method() === method;
        }),
        action(),
      ]);
      assert.equal(response.status(), 200, endpoint);
      assert.equal(armed, null);
      return { body: await response.json(), payload: response.request().postDataJSON() };
    }

    const result = page.locator(".sandbox-result");
    async function execute(id, preflight, label) {
      if (preflight) {
        const ready = await observe(decisionPath + "/input-readiness", "POST",
          () => page.getByRole("button", { name: "只读预检决策输入" }).click(), id);
        assert.equal(ready.body.request_id, id);
        assert.equal(ready.body.quality_gate.ready, true);
      }
      const execution = await observe(decisionPath, "POST",
        () => page.getByRole("button", { name: /执行同步决策/ }).click(), id);
      assert.equal(execution.body.request_id, id);
      assert.equal(execution.body.tenant_id, tenant);
      await result.getByText(label, { exact: true }).waitFor();
      await result.getByText(`${id} · Trace ${execution.body.trace_id}`, { exact: true }).waitFor();
      return execution;
    }

    async function download(name, execution) {
      const [file] = await Promise.all([
        page.waitForEvent("download"),
        result.getByRole("button", { name: "下载决策引用" }).click(),
      ]);
      const filename = path.join(output, name + ".json");
      await file.saveAs(filename);
      const reference = JSON.parse(fs.readFileSync(filename, "utf8"));
      const keys = ["input_hash", "assets_hash", "result_hash", "evidence_hash"];
      for (const key of keys) assert.match(execution.evidence[key], /^[a-f0-9]{64}$/);
      assert.deepEqual(reference, {
        schema_version: "decision-execution-reference-v1", scope: "execution_reference_only",
        request_id: execution.request_id, trace_id: execution.trace_id,
        model: { key: model.key, version: model.version },
        pipeline: { code: pipeline.code, version: pipeline.version },
        digests: Object.fromEntries(keys.map(key => [key, execution.evidence[key]])),
      });
      return reference;
    }

    phase = "first_execution";
    const first = await execute(firstId, true, "首次执行");
    assert.deepEqual(first.payload, { ...handoff, request_id: firstId });
    assert.equal(first.body.idempotent, false);
    assert.equal(first.body.status, "completed");
    assert.equal(first.body.decision.final_admission, scenario);
    const firstReference = await download("first-reference", first.body);

    if (reject) {
      phase = "rejection_explanation";
      assert.equal(first.body.decision.suggested_limit, 0);
      assert.equal(first.body.decision.suggested_payment_term_days, 0);
      assert.equal(first.body.approval_case_id ?? null, null);
      const stages = first.body.trace.pipeline.stages;
      const stage = stages.find(row => row.rule_set_code === "STRONG-RULES-GENERAL");
      const rule = stage?.output.evaluation_evidence.rules.find(row => row.code === "SR-002");
      assert.equal(rule?.version, assets.rule_versions["SR-002"]);
      assert.equal(rule.evaluation_status, "evaluated");
      assert.equal(rule.triggered, true);
      const condition = rule.conditions.find(row => row.label === "失信被执行记录大于阈值");
      assert.equal(condition?.matched, true);
      const ruleSet = result.getByRole("region", { name: "规则实际执行证据" }).locator("details")
        .filter({ has: page.locator("summary").filter({ hasText: "STRONG-RULES-GENERAL" }) });
      const article = ruleSet.locator("article").filter({ hasText: "SR-002 · v1" });
      if (!(await article.isVisible())) await ruleSet.locator("summary").click();
      await article.getByText("已求值 · 命中", { exact: true }).waitFor();
      await article.getByText("失信被执行记录大于阈值：条件命中", { exact: true }).waitFor();
      await result.getByText("拒绝结论不进入授信申请", { exact: true }).waitFor();
      assert.equal(await page.getByRole("button", { name: "发起授信申请", exact: true }).count(), 0);
      rejection = {
        reference: firstReference, rule_set: stage.rule_set_code, rule: rule.code, rule_version: rule.version,
        matched_condition: condition.label, suggested_limit: first.body.decision.suggested_limit,
        suggested_payment_term_days: first.body.decision.suggested_payment_term_days,
      };
    } else {
      phase = "idempotent_retry";
      const retry = await execute(firstId, false, "幂等重放");
      assert.equal(retry.body.idempotent, true);
      assert.deepEqual(retry.payload, first.payload);
      assert.equal(retry.body.trace_id, first.body.trace_id);
      assert.deepEqual(retry.body.evidence, first.body.evidence);

      phase = "independent_replay";
      await page.getByRole("button", { name: "生成新 request_id" }).click();
      const nextId = await requestId.inputValue();
      assert.match(nextId, /^SANDBOX-DECISION-/);
      assert.notEqual(nextId, firstId);
      const next = await execute(nextId, true, "首次执行");
      assert.equal(next.body.idempotent, false);
      assert.deepEqual(next.payload, { ...first.payload, request_id: nextId });
      assert.deepEqual(next.body.decision, first.body.decision);
      const nextReference = await download("independent-reference", next.body);
      assert.notEqual(nextReference.trace_id, firstReference.trace_id);
      assert.notEqual(nextReference.digests.evidence_hash, firstReference.digests.evidence_hash);
      for (const key of ["input_hash", "assets_hash", "result_hash"]) {
        assert.equal(nextReference.digests[key], firstReference.digests[key]);
      }
    }

    phase = "historical_reference";
    await page.getByLabel("查询已执行决策").fill(firstId);
    const historical = await observe(decisionPath + "/" + encodeURIComponent(firstId), "GET",
      () => page.getByRole("button", { name: "查询", exact: true }).click());
    await result.getByText("历史查询", { exact: true }).waitFor();
    assert.deepEqual(historical.body.decision, first.body.decision);
    assert.deepEqual(historical.body.evidence, first.body.evidence);
    if (reject) assert.equal(historical.body.approval_case_id, null);
    assert.deepEqual(await download("historical-reference", historical.body), firstReference);
    assert.deepEqual(await creditState(), before);
    assert.equal(blocked, 0);
    assert.equal(pageErrors, 0);
  } finally {
    await browser.close();
  }
  const summary = {
    status: "passed", scope: "local-synthetic-sales-demo", customer_evidence: false, release_authorized: false,
    ...(reject ? { rejection } : {}),
    checks: [
      ...(reject ? ["fixed_rejection_execution", "matched_rule_evidence", "zero_limit_and_term", "approval_creation_unavailable"]
        : ["model_analysis_handoff", "automatic_admission", "idempotent_retry", "independent_replay"]),
      "downloaded_references", "historical_reference", "unchanged_approvals_and_facilities",
    ],
  };
  fs.writeFileSync(path.join(output, "summary.json"), JSON.stringify(summary, null, 2) + "\n", { mode: 0o600 });
  console.log(JSON.stringify(summary));
}

main().catch(error => {
  console.error(`Decision replay smoke failed at ${phase}: ${error.message}`);
  process.exitCode = 1;
});
