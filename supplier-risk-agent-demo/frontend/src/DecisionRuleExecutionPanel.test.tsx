import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DecisionRuleExecutionPanel from "./DecisionRuleExecutionPanel";
import type { DecisionExecution } from "./types";

describe("runtime rule evidence", () => {
  it("preserves historical absence as missing evidence", () => {
    const stages: DecisionExecution["trace"]["pipeline"]["stages"] = [{index: 0, stage_type: "strong_rules", rule_set_code: "SET", output: {}}];
    const html = renderToStaticMarkup(createElement(DecisionRuleExecutionPanel, {stages}));
    expect(html).toContain("历史证据不完整");
    expect(html).toContain("历史记录未提供逐规则求值证据");
    expect(html).not.toContain("已记录命中与未命中");
  });
  it("explains errors and first-hit skipping without claiming risk clearance", () => {
    const stages: DecisionExecution["trace"]["pipeline"]["stages"] = [{index: 1, stage_type: "strong_rules", rule_set_code: "SET", output: {evaluation_evidence: {
      schema_version: "rule-runtime-evaluation-v1", referenced_count: 3, evaluated_count: 2, degraded_count: 1, triggered_count: 1,
      skipped_disabled_count: 0, skipped_first_hit_count: 1, skipped_invalid_strategy_count: 0,
      rules: [
        {code: "MISSING", name: "缺失", version: 1, evaluation_status: "degraded", triggered: false,
          conditions: [{expression: "external_count > 0", actual_value: null, threshold: null, operator: "bool", matched: false, label: "失信", evaluation_status: "missing_input", error_code: "RULE_INPUT_MISSING", missing_inputs: ["external_count"]}]},
        {code: "HIT", name: "命中", version: 1, evaluation_status: "evaluated", triggered: true, conditions: []},
        {code: "LATER", name: "跳过", version: 1, evaluation_status: "skipped_first_hit", triggered: null, conditions: []},
      ],
    }}}];
    const html = renderToStaticMarkup(createElement(DecisionRuleExecutionPanel, {stages}));
    for (const text of ["1 条规则求值异常/降级", "求值降级", "输入缺失（external_count）", "首条命中后跳过", "不能证明风险不存在"]) expect(html).toContain(text);
    expect(html).not.toContain("首条命中后跳过 · 未命中");
  });
  it("distinguishes a scoring-only pipeline from missing legacy evidence", () => {
    const html = renderToStaticMarkup(createElement(DecisionRuleExecutionPanel, {stages: [{index: 0, stage_type: "scoring", output: {}}]}));
    expect(html).toContain("本管线无规则阶段");
    expect(html).not.toContain("历史证据不完整");
  });
});
