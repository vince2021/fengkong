import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ReleaseChainSummary, ReleaseEventLogSummary, ReleaseReadinessPanel } from "./OperationsCenter";
import type { ReleaseReadiness } from "./types";


describe("release operations projection components", () => {
  it("separates failed preflight checks from pending probes without showing raw keys", () => {
    const render = (status: "blocked" | "invalid") => renderToStaticMarkup(<ReleaseChainSummary chain={{
      schema_version: "release-chain-projection-v1", status: "blocked", target: "pilot",
      batch_status: "aligned", failure_codes: [],
      preflight: { status, failed: ["evidence_intake", "private-sentinel", "evidence_intake"], not_run: ["oidc_metadata_probe"] },
      custody: { status: "not_configured", artifact_count: 0, artifact_kinds: [] },
    }} />);
    const html = render("blocked");
    expect(html).toContain("预检失败 · 1 项");
    expect(html).toContain("重试前请确认恢复目标状态");
    expect(html).toContain("尚未执行 · 1 项");
    expect(html).toContain("核对 OIDC 签发方");
    expect(html).not.toContain("private-sentinel");
    expect(render("invalid")).not.toContain("release-preflight-tasks");
  });

  it("renders a pending customer acceptance SLA without exposing raw evidence", () => {
    const chain: NonNullable<ReleaseReadiness["release_chain"]> = {
      schema_version: "release-chain-projection-v1",
      status: "incomplete",
      target: "pilot",
      batch_id: "run-contract-test",
      batch_status: "not_declared",
      failure_codes: [],
      preflight: { status: "not_configured", failed: [], not_run: [] },
      custody: { status: "not_configured", artifact_count: 0, artifact_kinds: [] },
      customer_acceptance: {
        status: "not_configured",
        event_count: 0,
        event_types: [],
        sla: {
          status: "pending",
          submission_status: "pending",
          remediation_status: "not_applicable",
          due_at: "2026-10-07T15:03:40Z",
          submission_hours: 24,
          policy: {
            status: "approved",
            policy_ref: "sla-2026q4",
            policy_hash: "a".repeat(64),
            submission_hours: 24,
            remediation_hours: 48,
          },
        },
      },
    };

    const markup = renderToStaticMarkup(<ReleaseChainSummary chain={chain} />);
    expect(markup).toContain("验收 SLA");
    expect(markup).toContain("待完成");
    expect(markup).toContain("sla-2026q4");
    expect(markup).not.toContain("rationale");
  });

  it("keeps rendering when an older API omits empty event-log arrays", () => {
    const legacyProjection = {
      status: "not_configured",
      event_count: 0,
    } as unknown as NonNullable<ReleaseReadiness["release_event_log"]>;

    expect(() => renderToStaticMarkup(<ReleaseEventLogSummary log={legacyProjection} />)).not.toThrow();
    expect(renderToStaticMarkup(<ReleaseEventLogSummary log={legacyProjection} />)).toContain("未挂载事件日志");
  });

  it("labels a local preflight as diagnostic rather than customer evidence", () => {
    const chain = {
      schema_version: "release-chain-projection-v1",
      status: "blocked",
      target: "pilot",
      batch_status: "not_declared",
      failure_codes: ["preflight_invalid"],
      preflight: { status: "invalid", customer_evidence: false, failed: [], not_run: [] },
      custody: { status: "not_configured", artifact_count: 0, artifact_kinds: [] },
    } as unknown as NonNullable<ReleaseReadiness["release_chain"]>;
    const markup = renderToStaticMarkup(<ReleaseChainSummary chain={chain} />);
    expect(markup).toContain("本机诊断 · 非客户证据");
  });
});

it("shows blocked final preflight instructions separately from the signature", () => {
  const chain: NonNullable<ReleaseReadiness["release_chain"]> = {
    schema_version: "release-chain-projection-v1",
    status: "blocked",
    target: "pilot",
    batch_status: "aligned",
    failure_codes: ["preflight_blocked"],
    preflight: {
      status: "blocked", failed: [], not_run: [],
      signature: { status: "present" },
      final_check_failures: ["preflight 明细未满足最终预检要求；请重新执行并提交完整报告"],
    },
    custody: { status: "not_configured", artifact_count: 0, artifact_kinds: [] },
  };
  const markup = renderToStaticMarkup(<ReleaseChainSummary chain={chain} />);
  expect(markup).toContain("发布链路阻断");
  expect(markup).toContain("已阻断");
  expect(markup).toContain("重新执行并提交完整报告");
  expect(markup).toContain("已签名");
  expect(markup).not.toContain("签名无效");
});

it("shows the production gate blocker even when the preflight passed", () => {
  const chain: NonNullable<ReleaseReadiness["release_chain"]> = {
    schema_version: "release-chain-projection-v1",
    status: "blocked",
    target: "production",
    batch_status: "aligned",
    failure_codes: ["production_readiness_gate_blocked"],
    preflight: { status: "ready", failed: [], not_run: [] },
    custody: { status: "not_configured", artifact_count: 0, artifact_kinds: [] },
  };
  const markup = renderToStaticMarkup(<ReleaseChainSummary chain={chain} />);
  expect(markup).toContain("发布链路阻断");
  expect(markup).toContain("当前生产门禁未通过");
  expect(markup).toContain("已通过");
});

it("shows only known missing materials when independently signed signoff is required", () => {
  const chain: NonNullable<ReleaseReadiness["release_chain"]> = {
    schema_version: "release-chain-projection-v1",
    status: "ready",
    target: "pilot",
    batch_status: "aligned",
    failure_codes: [],
    preflight: { status: "ready", failed: [], not_run: [] },
    custody: { status: "not_configured", artifact_count: 0, artifact_kinds: [] },
    final_acceptance: {
      status: "incomplete", policy: "signed", reason_code: "missing_signoff_inputs",
      missing: ["signature", "trust_hash", "private-unrecognized"],
    },
  };
  const markup = renderToStaticMarkup(<ReleaseChainSummary chain={chain} />);
  expect(markup).toContain("要求受信签名");
  expect(markup).toContain("待补：签名封套、独立确认的目录 SHA-256");
  expect(markup).not.toContain("private-unrecognized");
  expect(markup).not.toContain("材料绑定已核验");
});

it("shows the configured evidence window even when a report is stale or unavailable", () => {
  const chain: NonNullable<ReleaseReadiness["release_chain"]> = {
    schema_version: "release-chain-projection-v1",
    status: "blocked", target: "pilot", batch_status: "not_declared", failure_codes: [],
    preflight: { status: "not_configured", failed: [], not_run: [] },
    custody: { status: "not_configured", artifact_count: 0, artifact_kinds: [] },
    evidence_max_age_hours: 24,
  };
  const stale = renderToStaticMarkup(<ReleaseReadinessPanel readiness={{ status: "stale", checks: [], release_chain: chain }} />);
  expect(stale).toContain("超过 24 小时有效期");
  expect(stale).not.toContain("7 天");
  const invalid = renderToStaticMarkup(<ReleaseReadinessPanel readiness={{
    status: "unavailable", checks: [], release_chain: { ...chain, evidence_max_age_hours: null },
  }} />);
  expect(invalid).toContain("证据有效期配置无效");
  expect(invalid).not.toContain("证据有效期：");
});

it("shows the frozen signoff window beside the signoff result", () => {
  const chain: NonNullable<ReleaseReadiness["release_chain"]> = {
    schema_version: "release-chain-projection-v1",
    status: "ready", target: "pilot", batch_status: "aligned", failure_codes: [],
    preflight: { status: "ready", failed: [], not_run: [] },
    custody: { status: "not_configured", artifact_count: 0, artifact_kinds: [] },
    evidence_max_age_hours: 168,
    final_acceptance: { status: "blocked", policy: "signed", evidence_max_age_hours: 1 },
  };
  const markup = renderToStaticMarkup(<ReleaseChainSummary chain={chain} />);
  expect(markup).toContain("核验未通过");
  expect(markup).toContain("签收证据有效期：1 小时");
});

it("shows a backup observation only with a verified dual-source signoff", () => {
  const chain: NonNullable<ReleaseReadiness["release_chain"]> = {
    schema_version: "release-chain-projection-v1",
    status: "ready", target: "pilot", batch_status: "aligned", failure_codes: [],
    preflight: { status: "ready", failed: [], not_run: [] },
    custody: { status: "not_configured", artifact_count: 0, artifact_kinds: [] },
  };
  const signoff = {status: "verified", verification: "pinned_dual_source_summary", restore_verification_elapsed_ms: 2650} as const;
  const render = (value: NonNullable<typeof chain.final_acceptance>) =>
    renderToStaticMarkup(<ReleaseChainSummary chain={{...chain, final_acceptance: value}} />);
  expect(render(signoff)).toContain("2650 毫秒");
  expect(render(signoff)).toContain("不用于判断 RTO、RPO 或发布资格");
  expect(render({...signoff, restore_verification_elapsed_ms: undefined})).toContain("未提供可展示的备份恢复核验耗时");
  expect(render({...signoff, status: "blocked"})).not.toContain("2650 毫秒");
  expect(render({...signoff, verification: "trusted_signature"})).not.toContain("2650 毫秒");
});

it.each([
  ["unreadable_signoff_inputs", "JSON 是否有重复字段"],
  ["signoff_delivery_summary_unverified", "独立确认的 SHA-256"],
  ["signoff_delivery_summary_digest_mismatch", "不要重新保存 JSON"],
  ["signoff_delivery_summary_scope_mismatch", "按本目标、租户、批次"],
  ["signoff_delivery_summary_artifact_mismatch", "与复验输入一致"],
  ["signoff_delivery_summary_time_invalid", "不要补写时间"],
  ["signoff_delivery_summary_expired", "原件过期时须重新采集"],
  ["signoff_customer_evidence_mismatch", "发布包与就绪报告的客户证据不一致"],
  ["signoff_intake_not_reconciled", "对账未确认本次摄取清单"],
  ["signoff_intake_execution_unverified", "生产发布包未绑定客户证据摄取执行"],
  ["private-detail-sentinel", "核验未通过，请检查签收和交付原件"],
])("shows only the fixed signoff action for %s", (reason_code, action) => {
  const markup = renderToStaticMarkup(<ReleaseChainSummary chain={{
    schema_version: "release-chain-projection-v1", status: "blocked", target: "pilot",
    batch_status: "aligned", failure_codes: [],
    preflight: { status: "ready", failed: [], not_run: [] },
    custody: { status: "not_configured", artifact_count: 0, artifact_kinds: [] },
    final_acceptance: { status: "blocked", reason_code },
  }} />);
  expect(markup).toContain(action);
  expect(markup).not.toContain(reason_code);
});
