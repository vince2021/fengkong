import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ModelWeightConfiguration from "./ModelWeightConfiguration";
import { assessModelWeightDraft, type ModelWeightDraft } from "./modelWeightDraft";

const complete = { external_risk: 1, internal_performance: 0, financial_credit: 0, relationship_stability: 0 };
const method = { code: "generic_weighted" as const, label: "通用维度加权", description: "按维度加权", model_weights_used: true };

describe("unfinished model weight inputs", () => {
  it("keeps blank distinct from explicit zero in display and save payload eligibility", () => {
    const blank: ModelWeightDraft = { ...complete, internal_performance: "" };
    const before = JSON.stringify(blank);
    const assessed = assessModelWeightDraft(blank);
    expect(assessed.valid).toBe(false);
    expect(assessed.total).toBeNull();
    expect(assessed.weights).toBeNull();
    const rendered = renderToStaticMarkup(<ModelWeightConfiguration method={method} scorecardSelected={false} weights={blank} onChange={() => {}} />);
    for (const text of ['value=""', 'aria-invalid="true"', "待完整填写", "空白表示尚未完成", "填写 0 才表示零权重"]) expect(rendered).toContain(text);
    expect(rendered).not.toContain("符合权重要求");
    expect(JSON.stringify(blank)).toBe(before);
    expect(assessModelWeightDraft({ ...blank, internal_performance: 0 }).weights).toEqual(complete);
  });
  it("preserves several unfinished fields without replacing other edits", () => {
    const blank: ModelWeightDraft = { external_risk: "", internal_performance: "", financial_credit: 0.3, relationship_stability: 0.2 };
    const assessed = assessModelWeightDraft(blank);
    expect(assessed.errors.map(error => error.field)).toEqual(["external_risk", "internal_performance"]);
    expect(blank).toEqual({ external_risk: "", internal_performance: "", financial_credit: 0.3, relationship_stability: 0.2 });
    expect(assessModelWeightDraft({ ...blank, external_risk: 0.4, internal_performance: 0.1 }).weights).toEqual({ external_risk: 0.4, internal_performance: 0.1, financial_credit: 0.3, relationship_stability: 0.2 });
  });
  it("rejects invalid shares and total before creating a numeric request payload", () => {
    for (const value of [NaN, Infinity, -0.1, 1.1]) {
      const assessed = assessModelWeightDraft({ ...complete, external_risk: value });
      expect(assessed.valid).toBe(false);
      expect(assessed.weights).toBeNull();
    }
    expect(assessModelWeightDraft({} as ModelWeightDraft).weights).toBeNull();
    expect(assessModelWeightDraft({ ...complete, external_risk: 0.9 }).weights).toBeNull();
    expect(assessModelWeightDraft({ external_risk: 0.7, internal_performance: 0.1, financial_credit: 0.1, relationship_stability: 0.1 }).valid).toBe(true);
  });
  it("does not discard unfinished metadata when binding and then returning to native scoring", () => {
    const blank: ModelWeightDraft = { ...complete, external_risk: "" };
    const selected = renderToStaticMarkup(<ModelWeightConfiguration method={method} scorecardSelected weights={blank} onChange={() => {}} />);
    expect(selected).not.toContain('type="number"');
    expect(selected).toContain("待填写");
    expect(selected).toContain("取消评分卡绑定后补全");
    expect(assessModelWeightDraft(blank).weights).toBeNull();
    const restored = renderToStaticMarkup(<ModelWeightConfiguration method={method} scorecardSelected={false} weights={blank} onChange={() => {}} />);
    expect(restored).toContain('value=""');
    expect(restored).toContain("空白表示尚未完成");
  });
});
