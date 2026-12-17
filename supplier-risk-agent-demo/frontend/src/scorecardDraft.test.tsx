import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ScorecardNumberInput from "./ScorecardNumberInput";
import { assessScorecardDraft, scorecardDraftPreview, scorecardNumberInput, type ScorecardDefinitionDraft } from "./scorecardDraft";

const complete = (): ScorecardDefinitionDraft => ({ code: "SYNTHETIC_SCORE", name: "合成评分卡", description: "数字编辑回归样本",
  score_scale: { min: 300, max: 900, higher_is_better: true }, indicators: [{ indicator_code: "changes", indicator_version: "1",
    indicator_name: "股东变更", field_path: "enterprise_risk.shareholder_change", data_type: "numeric", weight: 100,
    bins: [{ kind: "range", label: "无变更", lower: null, upper: 1, score: 80, woe: null },
      { kind: "range", label: "有变更", lower: 1, upper: null, score: 20, woe: -0.7 },
      { kind: "missing", label: "缺失", score: 0, woe: null }] }] });

describe("scorecard unfinished numeric editing", () => {
  it("distinguishes unfinished text from explicit zero and negative numbers", () => {
    expect(scorecardNumberInput("")).toBe("");
    expect(scorecardNumberInput("  ")).toBe("");
    expect(scorecardNumberInput("0")).toBe(0);
    expect(scorecardNumberInput("-2.5")).toBe(-2.5);
    expect(scorecardNumberInput("0.001")).toBe(0.001);
  });
  it("blocks incomplete score, weight and scale together without losing other edits", () => {
    const draft = complete();
    draft.score_scale.min = "";
    draft.indicators[0].weight = "";
    draft.indicators[0].bins[0].score = "";
    const before = JSON.stringify(draft);
    const assessed = assessScorecardDraft(draft);
    expect(assessed.definition).toBeNull();
    expect(assessed.errors.map(error => error.field)).toEqual(["score_scale.min", "indicators.0.weight", "indicators.0.bins.0.score"]);
    expect(scorecardDraftPreview(draft)).toEqual({ totalWeight: null, rawMinimum: null, rawMaximum: null });
    expect(JSON.stringify(draft)).toBe(before);
    expect(draft.indicators[0].bins[1].woe).toBe(-0.7);
  });
  it("keeps explicit zero score, empty optional bounds and WOE in a numeric payload", () => {
    const draft = complete();
    draft.score_scale.min = 0;
    draft.indicators[0].bins[0].score = 0;
    const assessed = assessScorecardDraft(draft);
    expect(assessed.errors).toEqual([]);
    expect(assessed.definition).toEqual(draft);
    expect(assessed.definition?.indicators[0].bins[0]).toMatchObject({ score: 0, lower: null, upper: 1, woe: null });
  });
  it("rejects invalid values and scale without generating a request payload", () => {
    for (const value of [NaN, Infinity, -Infinity, 0, -1, 1001]) {
      const draft = complete();
      draft.indicators[0].weight = value;
      expect(assessScorecardDraft(draft).definition).toBeNull();
    }
    for (const field of ["score", "lower", "upper", "woe"] as const) {
      const draft = complete();
      draft.indicators[0].bins[0][field] = NaN;
      expect(assessScorecardDraft(draft).definition).toBeNull();
    }
    for (const maximum of [300, 100, Infinity]) {
      const draft = complete();
      draft.score_scale.max = maximum;
      expect(assessScorecardDraft(draft).definition).toBeNull();
    }
  });
  it("preserves valid relative weights and negative scores without requiring total 100", () => {
    const draft = complete();
    draft.indicators[0].weight = 0.001;
    draft.indicators[0].bins[2].score = -10;
    expect(assessScorecardDraft(draft).errors).toEqual([]);
    expect(scorecardDraftPreview(draft)).toEqual({ totalWeight: 0.001, rawMinimum: -10, rawMaximum: 80 });
    draft.indicators[0].bins[0].score = 1e308;
    draft.indicators[0].weight = 100;
    expect(scorecardDraftPreview(draft).rawMaximum).toBeNull();
  });
  it("shows an accessible incomplete field, while explicit zero remains valid", () => {
    const blank = renderToStaticMarkup(<ScorecardNumberInput label="股东变更分箱1分数" value="" onChange={() => {}} />);
    expect(blank).toContain('value=""');
    expect(blank).toContain('aria-invalid="true"');
    expect(blank).toContain('aria-label="股东变更分箱1分数"');
    expect(blank).toContain('aria-describedby="scorecard-number-guidance"');
    const zero = renderToStaticMarkup(<ScorecardNumberInput label="股东变更分箱1分数" value={0} onChange={() => {}} />);
    expect(zero).toContain('value="0"');
    expect(zero).toContain('aria-invalid="false"');
  });
});
