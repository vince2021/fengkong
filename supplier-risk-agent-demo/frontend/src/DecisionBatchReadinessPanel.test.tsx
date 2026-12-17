import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DecisionBatchReadinessPanel from "./DecisionBatchReadinessPanel";
import type { DecisionBatchInputReadiness } from "./types";

describe("batch preflight diagnostics", () => {
  it("distinguishes calculable, blocked and unresolved entries without presenting approval", () => {
    const report = {
      total_count: 3, ready_count: 1, blocked_count: 1, error_count: 1, diagnostic_count: 1,
      readiness_hash: "evidence-hash", limitations: ["不预留请求号或冻结当前资产"],
      items: [
        { index: 0, request_id: "READY", counterparty_id: "CP-READY", status: "ready_with_diagnostics", report: null, error: null },
        { index: 1, request_id: "BLOCKED", counterparty_id: "CP-BLOCKED", status: "blocked", report: null, error: null },
        { index: 2, request_id: "ERROR", counterparty_id: "CP-MISSING", status: "error", report: null, error: {code:"DECISION_INPUT_INVALID", message:"客商不可用"} },
      ],
    } as DecisionBatchInputReadiness;
    const html = renderToStaticMarkup(createElement(DecisionBatchReadinessPanel, {report}));
    for (const text of ["可计算1", "输入阻断1", "无法预检1", "可计算 · 存在诊断", "DECISION_INPUT_INVALID", "不运行模型评分", "正式执行重新检查", "不预留请求号", "evidence-hash"]) expect(html).toContain(text);
    expect(html).not.toContain("授信批准");
    expect(html.match(/<details open="">/g)).toHaveLength(2);
  });
});
