"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

const scope = "local-synthetic-sales-demo";
const apiRoot = "/api/v1";
const checks = [];
let phase = "preflight";

async function main() {
  const target = new URL(process.env.LOCAL_SMOKE_URL);
  assert.equal(target.protocol, "http:");
  assert.equal(target.hostname, "127.0.0.1");
  assert.equal(target.pathname, "/");
  assert.equal(target.username + target.password + target.search + target.hash, "");
  const bootstrap = JSON.parse(fs.readFileSync(process.env.LOCAL_DEMO_BOOTSTRAP_REPORT, "utf8"));
  const output = process.env.LOCAL_SCORECARD_OUTPUT_DIR;
  assert.ok(path.isAbsolute(output));
  assert.equal(bootstrap.target, "isolated_development_demo");
  assert.equal(bootstrap.status, "passed");
  const { scorecard_demo: scorecard, challenger_demo: challenger, approval_demo: approval } = bootstrap.tenant_api;
  assert.equal(scorecard.scope, scope);
  assert.equal(challenger.scope, scope);
  assert.equal(approval.evidence_scope, scope);
  assert.equal(scorecard.code, "DEMO-SUPPLIER-SCORECARD");
  assert.equal(challenger.candidate_status, "draft");
  assert.equal(approval.counterparty_id, "cp_supplier_mid_001");
  assert.match(approval.case_id, /^CR-[A-Z0-9-]+$/);
  for (const digest of [scorecard.config_hash, challenger.evidence_hash, approval.source_evidence_hash]) {
    assert.match(digest, /^[a-f0-9]{64}$/);
  }
  fs.mkdirSync(output, { mode: 0o700 });
  let downloadedReference;

  const browser = await chromium.launch({ executablePath: process.env.TEST_BROWSER });
  try {
    const context = await browser.newContext({ serviceWorkers: "block", acceptDownloads: true });
    const page = await context.newPage();
    page.setDefaultTimeout(10000);
    const runtimeErrors = [];
    const unsafeRequests = [];
    const origin = target.origin;
    const casePath = `${apiRoot}/approval-cases/${approval.case_id}`;
    let trialPath;
    let trialArmed = false;
    let trialRequests = 0;
    page.on("pageerror", () => runtimeErrors.push(1));
    await context.route("**/*", async route => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.origin === origin) {
        if (["GET", "HEAD"].includes(request.method())) return route.continue();
        if (trialArmed && request.method() === "POST" && url.pathname === trialPath && !url.search) {
          trialArmed = false;
          trialRequests++;
          return route.continue();
        }
      }
      unsafeRequests.push(1);
      return route.abort();
    });

    async function getJson(path, token) {
      const response = await context.request.get(new URL(path, target).href, {
        headers: { Authorization: `Bearer ${token}` }, maxRedirects: 0, timeout: 10000,
      });
      assert.equal(response.status(), 200);
      return response.json();
    }

    async function observeJson(path, action) {
      const [response] = await Promise.all([
        page.waitForResponse(item => {
          const url = new URL(item.url());
          return url.origin === origin && url.pathname === path;
        }),
        action(),
      ]);
      assert.equal(response.status(), 200);
      return response.json();
    }

    const health = await getJson(`${apiRoot}/health/workspace`, "dev-model-admin");
    assert.deepEqual(health.runtime, { environment: "development", auth_mode: "dev" });
    assert.equal(health.scope.tenant_id, "tenant-demo-hengxin");
    assert.equal(health.status, "ready");
    assert.equal(health.database.dialect, "sqlite");
    const assets = await getJson(`${apiRoot}/indicator-center/scorecards`, "dev-model-admin");
    const asset = assets.find(item => item.code === scorecard.code && item.version === scorecard.version && item.is_active);
    assert.equal(asset?.config_hash, scorecard.config_hash);
    trialPath = `${apiRoot}/indicator-center/scorecards/${encodeURIComponent(asset.id)}/trial`;
    const before = await getJson(casePath, "dev-approver");
    assert.equal(before.current_stage, "final_strategy");
    assert.equal(before.counterparty_id, approval.counterparty_id);
    checks.push("isolated_demo_fixture");

    phase = "scorecard_trial";
    await page.goto(target.href, { timeout: 15000 });
    await page.getByRole("button", { name: /指标配置/ }).click();
    await page.getByRole("button", { name: "已发布资产" }).click();
    const card = page.locator(".scorecard-assets article").filter({
      has: page.getByRole("heading", { name: "制造业供应商准入评分卡（合成演示）" }),
    });
    await card.getByText("试算此版本", { exact: true }).click();
    const trials = {};
    for (const [key, label, input, expectedScore] of [
      ["stable", "稳健供应商", [0.99, 0, 11], 900],
      ["review", "关注供应商", [0.91, 0.15, 4], 446.67],
    ]) {
      await card.getByRole("button", { name: label, exact: true }).click();
      trialArmed = true;
      const result = await observeJson(trialPath, () => card.getByRole("button", { name: "运行试算" }).click());
      assert.equal(result.status, "calculated");
      assert.equal(result.config_hash, scorecard.config_hash);
      assert.equal(result.score, expectedScore);
      assert.equal(result.score, scorecard.examples[key].score);
      assert.deepEqual(result.details.map(item => item.actual_value), input);
      assert.deepEqual(result.details.map(item => item.bin_label), scorecard.examples[key].bins);
      assert.deepEqual(result.details.map(item => item.weight_share), [0.45, 0.35, 0.2]);
      await card.getByText(`试算总分 ${expectedScore}`, { exact: true }).waitFor();
      for (const item of result.details) {
        const row = card.getByRole("row").filter({ hasText: item.indicator_name });
        await row.getByRole("cell", { name: item.bin_label, exact: true }).waitFor();
      }
      trials[key] = result;
    }
    assert.equal(trialRequests, 2);
    checks.push("published_scorecard_bins_weights_and_scores");

    phase = "replay";
    const comparisons = await observeJson(`${apiRoot}/rule-center/governance/replay-comparisons`,
      () => page.getByRole("button", { name: /决策规则/ }).click());
    const comparison = comparisons.find(item => item.evidence_hash === challenger.evidence_hash);
    assert.equal(comparison?.evidence_level, "unlabeled");
    assert.equal(comparison.gate.passed, false);
    assert.equal(comparison.effective_status, "blocked");
    assert.equal(comparison.challenger_model_version, challenger.candidate_version);
    assert.equal(comparison.champion_model_version, challenger.champion_version);
    assert.equal(comparison.champion_pipeline_code, challenger.pipeline_code);
    assert.equal(comparison.champion_pipeline_code, comparison.challenger_pipeline_code);
    assert.equal(String(comparison.champion_pipeline_version), String(challenger.pipeline_version));
    assert.equal(comparison.champion_pipeline_version, comparison.challenger_pipeline_version);
    const replay = page.locator(".comparison-evidence").filter({ has: page.getByText(challenger.evidence_hash.slice(0, 12), { exact: true }) });
    await replay.getByText("查看逐笔回放：评级、准入和评分卡分箱", { exact: true }).click();
    for (const [key, id] of [["stable", "cp_manufacturing_supplier_001"], ["review", approval.counterparty_id]]) {
      const sample = comparison.details.find(item => item.sample_id === id);
      assert.equal(sample?.challenger.business_score, trials[key].score);
      assert.deepEqual(sample.challenger.scorecard_bins.map(item => [item.bin_label, item.score]),
        trials[key].details.map(item => [item.bin_label, item.score]));
      if (key === "review") {
        assert.equal(sample.champion.admission, "人工复核");
        assert.equal(sample.challenger.admission, "禁入");
        assert.equal(sample.challenger.suggested_limit, 0);
        assert.equal(sample.challenger.suggested_term_days, 0);
      }
      const row = replay.getByRole("row").filter({ has: page.getByRole("rowheader", { name: id, exact: true }) });
      await row.getByText(`评分 ${trials[key].score}`, { exact: false }).waitFor();
    }
    checks.push("fixed_unlabeled_replay_and_release_block");

    phase = "historical_comparison_reference";
    const historyPath = `${apiRoot}/rule-center/governance/replay-comparisons`;
    await page.reload();
    const restored = await observeJson(historyPath,
      () => page.getByRole("button", { name: /决策规则/ }).click());
    const saved = restored.find(item => item.id === comparison.id);
    assert.deepEqual(saved, comparison);
    const snapshots = await getJson(`${apiRoot}/rule-center/governance/replay-datasets/snapshots`, "dev-manager");
    const snapshot = snapshots.find(item => item.id === saved.dataset_snapshot_id);
    assert.equal(snapshot?.content_hash, saved.dataset_snapshot_hash);
    assert.equal(snapshot.data_classification, "synthetic");
    assert.equal(saved.metrics.sample_count, snapshot.sample_count);
    assert.equal(saved.metrics.sample_count, challenger.sample_count);
    assert.equal(saved.metrics.labeled_sample_count, 0);
    for (const side of ["champion", "challenger"]) {
      assert.equal(saved.metrics[side].ks, null);
      assert.equal(saved.metrics[side].confusion_matrix, null);
    }
    await page.getByLabel("已固化比较记录").selectOption(saved.id);
    await replay.getByText("非监督稳定性证据", { exact: true }).waitFor();
    await replay.getByText("门禁阻断", { exact: true }).waitFor();
    assert.equal(await replay.locator(".comparison-sides").getByText("混淆矩阵", { exact: true }).count(), 0);
    assert.equal(await replay.locator(".comparison-sides span").filter({ hasText: /^KS\s*—$/ }).count(), 2);
    await replay.getByText("查看固定快照与比较引用", { exact: true }).click();
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      replay.getByRole("button", { name: "下载比较引用" }).click(),
    ]);
    const referencePath = path.join(output, "replay-comparison-reference.json");
    await download.saveAs(referencePath);
    downloadedReference = JSON.parse(fs.readFileSync(referencePath, "utf8"));
    const side = key => ({
      model: { key: saved[`${key}_model_key`], version: saved[`${key}_model_version`] },
      pipeline: { code: saved[`${key}_pipeline_code`], version: saved[`${key}_pipeline_version`] },
    });
    for (const digest of [snapshot.content_hash, saved.assets_hash, saved.evidence_hash]) {
      assert.match(digest, /^[a-f0-9]{64}$/);
    }
    assert.deepEqual(downloadedReference, {
      schema_version: "replay-comparison-reference-v1", scope: "comparison_reference_only",
      comparison_id: saved.id, evidence_level: "unlabeled",
      snapshot: { id: snapshot.id, sha256: snapshot.content_hash },
      champion: side("champion"), challenger: side("challenger"),
      digests: { assets_hash: saved.assets_hash, evidence_hash: saved.evidence_hash },
    });
    checks.push("historical_comparison_reference_and_supervision_boundary");

    phase = "approval_origin";
    const originRecord = before.data._workflow.decision_origin;
    assert.equal(originRecord.model_version, comparison.champion_model_version);
    assert.equal(originRecord.final_admission, "manual_review");
    assert.equal(originRecord.evidence_hash, approval.source_evidence_hash);
    assert.equal(originRecord.request_id, approval.source_request_id);
    assert.equal(originRecord.pipeline_code, comparison.champion_pipeline_code);
    assert.equal(String(originRecord.pipeline_version), String(comparison.champion_pipeline_version));
    await page.getByRole("combobox", { name: "切换演示身份" }).selectOption({ label: "授信审批人" });
    await page.getByRole("button", { name: /授信审批/ }).first().click();
    await page.getByRole("button", { name: new RegExp(approval.case_id) }).click();
    const verified = await observeJson(`${casePath}/decision-origin-verification`,
      () => page.getByRole("button", { name: "核对来源决策", exact: true }).click());
    assert.equal(verified.status, "verified");
    const reference = page.getByRole("region", { name: "来源决策核对" });
    await reference.getByRole("status").filter({ hasText: "与本申请的冻结引用一致" }).waitFor();
    for (const field of ["input_hash", "assets_hash", "result_hash", "evidence_hash"]) {
      await reference.getByText(originRecord[field], { exact: true }).waitFor();
    }
    const after = await getJson(casePath, "dev-approver");
    assert.equal(after.row_version, before.row_version);
    assert.equal(after.current_stage, "final_strategy");
    assert.equal(after.data._workflow.credit_authority.slots.filter(slot => slot.status === "pending").length,
      approval.pending_signoffs);
    const facilities = await getJson(`${apiRoot}/credit-facilities`, "dev-approver");
    assert.ok(!facilities.some(item => item.case_id === approval.case_id));
    assert.equal(unsafeRequests.length, 0);
    assert.equal(runtimeErrors.length, 0);
    checks.push("champion_approval_origin_no_signoff_or_facility");
  } finally {
    await browser.close();
  }
  const summary = { status: "passed", evidence_scope: scope, customer_evidence: false,
    release_authorized: false, trial_posts: 2, checks, comparison_reference: downloadedReference };
  fs.writeFileSync(path.join(output, "summary.json"), JSON.stringify(summary, null, 2) + "\n", { mode: 0o600 });
  console.log(JSON.stringify(summary));
}

main().catch(error => {
  console.error(JSON.stringify({ status: "failed", evidence_scope: scope, customer_evidence: false,
    release_authorized: false, phase, error_kind: error.name === "TimeoutError" ? "timeout" : "assertion_or_runtime", checks }));
  process.exitCode = 1;
});
