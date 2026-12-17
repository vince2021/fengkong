import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ModelWeightConfiguration from "./ModelWeightConfiguration";
import type { ModelScoringMethod } from "./types";

const generic: ModelScoringMethod = { code: "generic_weighted", label: "通用维度加权", model_weights_used: true, description: "四个维度按权重汇总" };
const weights = { external_risk: 1, internal_performance: 0, financial_credit: 0, relationship_stability: 0 };
const html = (method: ModelScoringMethod | undefined, selected = false, values: Record<string, number> = weights) => renderToStaticMarkup(
  <ModelWeightConfiguration method={method} scorecardSelected={selected} weights={values} onChange={() => { throw new Error("render must not mutate configuration"); }} />,
);

describe("scoring method and effective weight configuration", () => {
  it("explains normalized shares and preserves valid zero weights", () => {
    const rendered = html(generic);
    expect(rendered.match(/type="number"/g)).toHaveLength(4);
    for (const text of ["通用维度加权", "0.4 表示 40%", "100.0%", "符合权重要求", "资料与规则检查", "独立审核及发布才生效"]) expect(rendered).toContain(text);
    expect(rendered).toContain('aria-label="外部风险权重"');
    expect(rendered).toContain('value="0"');
  });
  it("labels corporate anchor dimensions in business language", () => {
    const rendered = html({ ...generic, code: "corporate_anchor_weighted", label: "企业信用锚定加权", description: "经营和财务通过矩阵形成锚定分" }, false,
      { business_financial_anchor: 0.65, external_credit: 0.2, transaction_behavior: 0.15 });
    for (const text of ["经营与财务锚定", "外部信用", "交易行为", "65.0%", "符合权重要求"]) expect(rendered).toContain(text);
    expect(rendered.match(/type="number"/g)).toHaveLength(3);
  });
  it("uses additive tech rules and keeps legacy shares read only", () => {
    const rendered = html({ code: "tech_additive", label: "科创模块加减分", model_weights_used: false, description: "基础分、加分和扣分汇总" });
    for (const text of ["科创模块加减分", "基础分、加分和扣分", "查看保留的模型权重元数据", "不作为当前评分贡献展示"]) expect(rendered).toContain(text);
    expect(rendered).not.toContain('type="number"');
    expect(rendered).not.toContain("符合权重要求");
  });
  it("changes binding guidance without changing or discarding the native weight values", () => {
    const before = JSON.stringify(weights);
    const selected = html(generic, true);
    expect(selected).toContain("绑定评分卡");
    expect(selected).toContain("分箱和相对权重");
    expect(selected).not.toContain('type="number"');
    expect(selected).toContain("100.0%");
    expect(html(generic, false).match(/type="number"/g)).toHaveLength(4);
    expect(JSON.stringify(weights)).toBe(before);
  });
  it("does not claim valid weights for invalid sums or missing method information", () => {
    expect(html(generic, false, { ...weights, external_risk: 0.4 })).toContain("请检查范围与合计");
    expect(html(generic, false, { ...weights, external_risk: 0.4 })).not.toContain("符合权重要求");
    expect(html(undefined)).not.toContain('type="number"');
    expect(html(undefined)).toContain("尚未提供评分方式");
  });
});
