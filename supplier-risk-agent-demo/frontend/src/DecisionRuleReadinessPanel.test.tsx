import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DecisionRuleReadinessPanel from "./DecisionRuleReadinessPanel";
import type { DecisionRuleInputReadiness } from "./types";

function report(): DecisionRuleInputReadiness {
  return {
    schema_version: "decision-rule-input-readiness-v1", scope: "static_rule_dependencies", read_only: true,
    enforcement: "diagnostic_only", input_hash: "i", asset_resolution_hash: "a", readiness_hash: "r".repeat(64),
    status: "attention_required", condition_count: 2, skipped_disabled_count: 1, static_dependency_count: 1,
    static_available_count: 0, static_coverage_rate: 0, missing_input_names: ["external_legal_count"],
    issue_input_names: ["external_legal_count"], runtime_pending_count: 1,
    conditions: [
      { stage_index: 1, stage_type: "strong_rules", rule_set_code: "SET", rule_code: "RULE", condition_index: 0, status: "attention_required", dependencies: [{input_name: "external_legal_count", source: "input", field_paths: [], status: "missing", provider: null}] },
      { stage_index: 2, stage_type: "risk_screening", rule_set_code: "SET2", rule_code: "RSP", condition_index: 0, status: "runtime_pending", dependencies: [{input_name: "indicator_screening_completeness", source: "runtime", field_paths: [], status: "deferred", provider: "indicator_screening"}] },
    ], limitations: ["静态依赖不代表规则执行通过"],
  };
}

describe("rule input diagnostics", () => {
  it("separates missing raw dependencies from deferred derived inputs", () => {
    const html = renderToStaticMarkup(createElement(DecisionRuleReadinessPanel, {readiness: report()}));
    for (const text of ["存在未覆盖依赖", "external_legal_count：缺失", "等待运行阶段产生", "评分输入100%", "不能证明风险不存在", "不新增业务阻断", "停用规则已排除"]) expect(html).toContain(text);
  });
  it("shows frozen evidence and avoids inventing full risk coverage", () => {
    const value = report();
    value.status = "runtime_pending";
    const html = renderToStaticMarkup(createElement(DecisionRuleReadinessPanel, {readiness: value, frozen: true}));
    expect(html).toContain("冻结规则输入诊断");
    expect(html).toContain("派生输入待运行检查");
    expect(html).toContain("静态依赖不代表规则执行通过");
  });
});
