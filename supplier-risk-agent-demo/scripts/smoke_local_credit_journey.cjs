"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawnSync } = require("node:child_process");

const scope = "local-postgres-synthetic-browser";
let phase = "preflight";
const stages = {};
let activeFailure;

function runStage(script, env, requiredChecks) {
  const result = spawnSync(process.execPath, [path.join(__dirname, script)], {
    env, encoding: "utf8", maxBuffer: 128 * 1024,
  });
  if (result.status !== 0) {
    try {
      const failure = JSON.parse(result.stderr);
      if (failure.status === "failed" && /^[a-z_]{1,64}$/.test(failure.phase) &&
          ["timeout", "assertion_or_runtime"].includes(failure.error_kind)) activeFailure = failure.phase;
    } catch {}
    throw new Error("stage_failed");
  }
  const report = JSON.parse(result.stdout);
  assert.equal(report.status, "passed");
  assert.equal(report.evidence_scope, scope);
  assert.ok(Array.isArray(report.checks) && requiredChecks.every(check => report.checks.includes(check)));
  return report;
}

function main() {
  assert.equal(process.env.CONFIRM_LOCAL_CREDIT_JOURNEY, "1");
  const target = new URL(process.env.LOCAL_SMOKE_URL);
  assert.equal(target.protocol, "http:");
  assert.equal(target.hostname, "127.0.0.1");
  assert.equal(target.pathname, "/");
  assert.equal(target.username + target.password + target.hash + target.search, "");
  const fixture = JSON.parse(fs.readFileSync(process.env.LOCAL_CREDIT_JOURNEY_FIXTURE, "utf8"));
  assert.match(fixture.case_id, /^CR-[A-Z0-9-]+$/);
  assert.equal(fixture.entry_stage, "approval_submit");
  assert.ok(Number.isFinite(fixture.requested_limit) && fixture.requested_limit > 0);
  assert.ok(Number.isInteger(fixture.requested_term_days) && fixture.requested_term_days > 0);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "local-credit-journey-"));
  try {
    const sharedFixture = path.join(dir, "fixture.json");
    fs.writeFileSync(sharedFixture, JSON.stringify(fixture), { flag: "wx", mode: 0o600 });
    const env = { ...process.env, LOCAL_SMOKE_URL: target.href };
    phase = "documents";
    const documents = runStage("smoke_local_document_gate.cjs", {
      ...env, CONFIRM_LOCAL_DOCUMENT_BROWSER: "1", LOCAL_DOCUMENT_REQUIRE_REGISTRATION: "1", LOCAL_DOCUMENT_FIXTURE: sharedFixture,
    }, ["missing_gate_disabled", "unverified_gate_disabled", "independent_review_ui", "gate_references_match_persisted_snapshots"]);
    assert.equal(documents.initial_stage, "registration");
    stages.documents = { verified: documents.documents_verified, checks: documents.checks };
    phase = "approval";
    const approval = runStage("smoke_local_approval_delivery.cjs", {
      ...env, CONFIRM_LOCAL_APPROVAL_BROWSER: "1", LOCAL_APPROVAL_FIXTURE: sharedFixture,
    }, ["rating_ui", "application_terms_comparison_ui", "both_document_gate_snapshots_preserved", "no_facility_before_final_strategy",
      "final_strategy_hidden_while_signoff_pending", "persisted_signoffs", "approved_terms", "decision_origin"]);
    assert.ok(approval.total_signoffs >= 2);
    assert.equal(approval.signoffs_in_this_run, approval.total_signoffs);
    assert.equal(approval.facility_count, 1);
    stages.approval = { signoffs: approval.total_signoffs, facilities: approval.facility_count, checks: approval.checks };
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
  console.log(JSON.stringify({ status: "passed", evidence_scope: scope, release_authorized: false, stages }));
}

try { main(); } catch {
  console.error(JSON.stringify({ status: "failed", evidence_scope: scope, release_authorized: false,
    phase, ...(activeFailure ? { stage_phase: activeFailure } : {}), completed_stages: Object.keys(stages) }));
  process.exitCode = 1;
}
