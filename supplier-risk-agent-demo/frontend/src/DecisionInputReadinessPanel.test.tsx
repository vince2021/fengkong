import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DecisionInputReadinessPanel from "./DecisionInputReadinessPanel";
import type { DecisionModelInputReadiness } from "./types";

function report(): DecisionModelInputReadiness {
  return {
    schema_version: "decision-model-input-readiness-v1", scope: "scoring_inputs_only", read_only: true,
    model_kind: "corporate_credit_v2", input_hash: "i", asset_resolution_hash: "a", runtime_config_hash: "c",
    readiness_hash: "r".repeat(64), status: "ready_with_degradation", ready_for_scoring: true,
    total_count: 2, available_count: 1, coverage_rate: 0.5, blocking_fields: [], degraded_fields: ["financial.cash"],
    fields: [{ field_path: "financial.cash", expected_type: "number", required: false, status: "missing", missing_policy: "neutral_50_and_completeness_review", blocking: false, reason: "MISSING_POLICY_APPLIES" }],
    limitations: ["仅检查评分输入，不替代规则覆盖"],
  };
}

describe("decision input readiness", () => {
  it("explains neutral degradation and never labels scoring as approval", () => {
    const html = renderToStaticMarkup(createElement(DecisionInputReadinessPanel, { readiness: report() }));
    expect(html).toContain("可计算 · 存在降级");
    expect(html).toContain("中性50分");
    expect(html).toContain("不等于授信已批准");
    expect(html).toContain("不产生决策、灰度路由或审批");
    expect(html).toContain("financial.cash");
    expect(html).toContain("50%");
  });
  it("separates source gates and missing hard inputs", () => {
    const ready = report();
    const quality = renderToStaticMarkup(createElement(DecisionInputReadinessPanel, { readiness: ready, qualityBlocked: true }));
    expect(quality).toContain("来源质量门禁阻断");
    ready.ready_for_scoring = false;
    ready.fields[0].blocking = true;
    const html = renderToStaticMarkup(createElement(DecisionInputReadinessPanel, { readiness: ready, frozen: true }));
    expect(html).toContain("冻结模型输入诊断");
    expect(html).toContain("评分输入阻断");
    expect(html).toContain("补齐或修正后重新预检");
  });
  it("distinguishes input type correction from model bin coverage",()=>{
    const ready=report();ready.ready_for_scoring=false;
    ready.fields[0]={...ready.fields[0],status:"invalid",blocking:true,reason:"FIELD_TYPE_INVALID"};
    let html=renderToStaticMarkup(createElement(DecisionInputReadinessPanel,{readiness:ready}));
    expect(html).toContain("实际值类型或有限性不正确，修正后重新预检");
    ready.fields[0].reason="NO_MATCHING_BIN";
    html=renderToStaticMarkup(createElement(DecisionInputReadinessPanel,{readiness:ready}));
    expect(html).toContain("类型可用，但未命中已配置分箱");
  });
});
