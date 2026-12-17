import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DecisionExplanationPanel from "./DecisionExplanationPanel";
import type { DecisionExecution } from "./types";

const assets = { model: { key: "frozen-model", version: "old-v7" } };
function render(decision: Record<string, unknown>) {
  return renderToStaticMarkup(<DecisionExplanationPanel execution={{ assets, decision } as unknown as DecisionExecution} />);
}

describe("frozen decision explanation", () => {
  it("distinguishes missing historical evidence from an empty list", () => {
    const missing = render({});
    expect(missing).toContain("未提供评分卡逐指标执行明细");
    expect(missing).toContain("历史结果未记录主要扣分说明");
    expect(missing).toContain("不能据此认定未命中贷策");
    expect(render({ main_deductions: [] })).toContain("主要扣分列表为空");
    expect(missing).toContain("frozen-model · old-v7");
    expect(missing).not.toContain("无风险");
  });

  it("shows executed bins and contributions verbatim without recomputation", () => {
    const html = render({ scorecard_execution: { code: "CARD-FROZEN", version: 3, raw_score: 222, normalized_score: 74,
      scaled_score: 620, missing_count: 1, score_scale: { min: 300, max: 900, higher_is_better: false }, details: [
        { indicator_code: "IND-TYPE", indicator_name: "企业类型", indicator_version: "frozen-v2", field_path: "profile.type",
          actual_value: "制造业", bin_kind: "category", bin_label: "生产制造", score: 8, weight: 25, weighted_score: 123.45, missing: false },
        { indicator_code: "IND-DEBT", indicator_name: "负债率", indicator_version: "frozen-v4", field_path: "financial.debt",
          actual_value: null, bin_kind: "missing", bin_label: "缺失待核验", score: 0, weight: 0, weighted_score: 0, missing: true },
      ] } });
    for (const value of ["CARD-FROZEN", "frozen-v2", "制造业", "生产制造", "123.45", "缺失待核验", "输入缺失", "低分表示更优", "离散枚举将行业", "不等同于违约概率"]) expect(html).toContain(value);
    expect(html).toContain("<td>0</td><td>0</td><td>0</td>");
    expect(html).not.toContain("<td>200</td>");
    expect(html).toContain('role="region"');
  });

  it("preserves historical deduction text and avoids stringifying objects or invalid numbers", () => {
    const html = render({ main_deductions: ["历史说明原文", { indicator: "经营波动", points: 0, reason: "本次原因", evidence: "来源编号" },
      { indicator: "未取得分值", points: NaN, reason: "需复核" }] });
    for (const value of ["历史说明原文", "记录分值 0", "本次原因", "来源编号", "未记录有效值"]) expect(html).toContain(value);
    expect(html).not.toContain("NaN");
    expect(html).not.toContain("[object Object]");
  });

  it("reuses the stored policy effect and rule version", () => {
    const before = { rating: "AA", access_strategy: "人工复核", suggested_limit: 1000000.25, suggested_payment_term_days: 60 };
    const html = render({ risk_screening_policy: { changed: true, hits: [{ id: "FROZEN-RULE", name: "高风险贷策", rule_version: "tenant-v8",
      expression: "risk > 0", actions: [{ type: "payment_term_days_cap", value: 30 }] }], before, after: { ...before, suggested_payment_term_days: 30 } } });
    for (const value of ["FROZEN-RULE", "tenant-v8", "账期上限 30 天", "筛查调整前", "筛查调整后", "¥1,000,000.25"]) expect(html).toContain(value);
    expect(html).not.toContain("当前版本");
  });
});
