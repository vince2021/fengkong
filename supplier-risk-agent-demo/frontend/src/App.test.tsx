import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { approvalDecisionForStrategy, DecisionVariancePreview, RuntimeConnectionStatus, StageActionForm } from "./App";
import type { ApprovalCase, WorkspaceRuntimeDiagnostic } from "./types";


const diagnostic: WorkspaceRuntimeDiagnostic = {
  schema_version: "workspace-runtime-diagnostic-v1",
  status: "ready",
  service: "supplier-risk-api",
  api_version: "v1",
  runtime: { environment: "development", auth_mode: "dev" },
  scope: { tenant_id: "tenant-demo-hengxin", client_id: "platform-console" },
  database: { state: "ready", connected: true, dialect: "sqlite", at_head: true },
};


describe("runtime connection status", () => {
  it("renders the active non-secret workspace wiring", () => {
    const markup = renderToStaticMarkup(<RuntimeConnectionStatus connected diagnostic={diagnostic} />);
    expect(markup).toContain("API 已连接");
    expect(markup).toContain("开发 · DEV · SQLITE");
    expect(markup).toContain("tenant-demo-hengxin");
    expect(markup).not.toContain("DATABASE_URL");
  });

  it("distinguishes an unreachable API from missing diagnostics", () => {
    const markup = renderToStaticMarkup(<RuntimeConnectionStatus connected={false} diagnostic={null} />);
    expect(markup).toContain("API 连接中断");
    expect(markup).toContain("检查前端代理与后端进程");
  });
});

it("keeps known admission aliases and rejected advice consistent with approval defaults", () => {
  expect(approvalDecisionForStrategy("不建议准入")).toBe("拒绝");
  expect(approvalDecisionForStrategy("正常准入")).toBe("通过");
  expect(approvalDecisionForStrategy("优先准入")).toBe("通过");
  expect(approvalDecisionForStrategy("标准准入")).toBe("通过");
  expect(approvalDecisionForStrategy("人工复核")).toBe("有条件通过");
});

it("does not present unfinished approval numbers as an aligned zero decision", () => {
  const proposal = { suggested_limit: 0, suggested_payment_term_days: 0 };
  for (const change of [{ approved_limit: "" }, { approved_payment_term_days: "" }, { approved_limit: "Infinity" }]) {
    const values = { approved_limit: "0", approved_payment_term_days: "0", ...change };
    const markup = renderToStaticMarkup(<DecisionVariancePreview values={values} proposal={proposal} adjusted={false} />);
    expect(markup).toContain("空白不代表零额度或零天账期");
    expect(markup).not.toContain("与模型建议一致");
    expect(markup).not.toContain("无需填写偏差原因");
  }
  const markup = renderToStaticMarkup(<DecisionVariancePreview values={{ approved_limit: "0", approved_payment_term_days: "0" }} proposal={proposal} adjusted={false} />);
  expect(markup).toContain("与模型建议一致");
});

it("blocks a legacy final approval above the application amount while leaving refusal available", () => {
  function renderFinalStrategy(requestedLimit: number | undefined, suggestedLimit: number, strategy: string) {
    const caseItem: ApprovalCase = {
      case_id: "CR-TEST",
      counterparty_id: "test-counterparty",
      counterparty_name: "测试企业",
      application_type: "new_credit",
      source_facility_id: null,
      current_stage: "final_strategy",
      status: "处理中",
      completed_stages: [],
      timeline: [],
      row_version: 1,
      stage_started_at: null,
      stage_due_at: null,
      assigned_to: null,
      assigned_to_name: null,
      assigned_at: null,
      assignment_expires_at: null,
      sla_status: "未设置",
      remaining_seconds: null,
      created_at: null,
      updated_at: null,
      data: {
        approval_submit: { requested_limit: requestedLimit },
        credit_proposal: {
          suggested_limit: suggestedLimit, suggested_payment_term_days: 30, access_strategy: strategy,
        },
      },
    };
    return renderToStaticMarkup(<StageActionForm caseItem={caseItem} principal={null} disabled={false}
      canViewDocuments={false} onOpenDocuments={() => {}} onDone={async () => {}} onError={() => {}} />);
  }
  const legacy = renderFinalStrategy(123456.78, 640000, "人工复核");
  expect(legacy).toContain('max="123456.78"');
  expect(legacy).toContain("请下调额度并填写调整原因");
  expect(legacy).toMatch(/<button[^>]+disabled[^>]*>完成最终策略/);
  const allowed = renderFinalStrategy(123456.78, 100000, "人工复核");
  expect(allowed).toContain('max="100000"');
  expect(allowed).not.toMatch(/<button[^>]+disabled[^>]*>完成最终策略/);
  const missing = renderFinalStrategy(undefined, 640000, "人工复核");
  expect(missing).toContain("缺少有效的申请额度");
  expect(missing).toMatch(/<button[^>]+disabled[^>]*>完成最终策略/);
  const refused = renderFinalStrategy(undefined, 0, "禁入");
  expect(refused).not.toContain("approval-issue-limit");
  expect(refused).not.toMatch(/<button[^>]+disabled[^>]*>完成最终策略/);
});
