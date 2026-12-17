import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DecisionScreeningReadinessPanel from "./DecisionScreeningReadinessPanel";
import type { DecisionScreeningInputEvidence } from "./types";

function evidence(): DecisionScreeningInputEvidence {
  return {
    schema_version: "decision-screening-input-evidence-v1", scope: "frozen_screening_indicators", enforcement: "diagnostic_only",
    input_hash: "i", asset_resolution_hash: "a", screening_snapshot_hash: "s", status: "degraded",
    total_count: 2, evaluated_count: 1, degraded_count: 1, missing_input_names: ["financial.cash"],
    indicators: [{indicator_code: "CASH", name: "现金指标", version: 1, field_path: "financial.cash", dependencies: [], effective_weight: 1,
      evaluation_status: "missing_input", error_code: "INDICATOR_INPUT_MISSING", missing_inputs: ["financial.cash"], missing_score: 2}],
    limitations: ["已求值不证明资料真实性"], readiness_hash: "r",
  };
}

describe("screening diagnostics", () => {
  it("explains required corrections and configured fallback without granting approval", () => {
    const html = renderToStaticMarkup(createElement(DecisionScreeningReadinessPanel, {evidence: evidence()}));
    for (const value of ["1 个指标降级", "输入缺失", "financial.cash", "missing_score=2", "不执行模型评分或规则动作", "不改变准入政策", "不代表风险不存在"]) expect(html).toContain(value);
  });
  it("distinguishes missing runtime evidence from no screening stage", () => {
    const value = evidence();
    value.indicators = []; value.total_count = 0; value.evaluated_count = 0;
    value.status = "evidence_incomplete";
    let html = renderToStaticMarkup(createElement(DecisionScreeningReadinessPanel, {evidence: value, frozen: true}));
    expect(html).toContain("筛查实际求值诊断");
    expect(html).toContain("筛查证据不完整");
    expect(html).not.toContain("当前引擎求值完成");
    value.status = "not_applicable";
    html = renderToStaticMarkup(createElement(DecisionScreeningReadinessPanel, {evidence: value}));
    expect(html).toContain("本管线无筛查阶段");
  });
  it("explains type corrections without treating strings as boolean observations", () => {
    const value = evidence();
    value.indicators[0].error_code = "INDICATOR_INPUT_TYPE_INVALID";
    value.indicators[0].missing_inputs = [];
    const html = renderToStaticMarkup(createElement(DecisionScreeningReadinessPanel, {evidence: value}));
    expect(html).toContain("输入类型不符合筛查口径");
    expect(html).toContain("数值使用JSON数字");
    expect(html).toContain("次数型联合指标保留真实次数");
    expect(html).toContain("字符串和对象不会自动转换为风险信号");
    expect(html).toContain("missing_score=2");
  });
});
