import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ModelThresholdConfiguration from "./ModelThresholdConfiguration";
import { assessModelThresholdDraft, type ModelThresholdDraft } from "./modelThresholdDraft";
import type { ModelThresholdDefinition, StrongRule } from "./types";

const baseline = { overdue_rate: 0.1, revenue_decline_pct: -30, retained: 3 };
const definitions: ModelThresholdDefinition[] = [
  { key: "overdue_rate", label: "逾期率", unit: "比例（0.1 表示 10%）", value_scale: "ratio", allow_negative: false, native_scoring_used: true, purpose: "逾期率超过阈值时扣分" },
  { key: "revenue_decline_pct", label: "营业收入变动", unit: "百分数（-30 表示 -30%）", value_scale: "percentage", allow_negative: true, native_scoring_used: false, purpose: "收入同比变动比较" },
  { key: "retained", label: "保留参数", unit: "未声明", value_scale: "unspecified", allow_negative: false, native_scoring_used: false, purpose: "核对定义" },
];
const rule: StrongRule = { id: "CR-101", name: "收入下降", enabled: true, condition_relation: "all",
  conditions: [{ field: "financial.revenue_change", operator: "<", value_ref: "thresholds.revenue_decline_pct", label: "收入变动" }], action: {} };
const render = (thresholds: ModelThresholdDraft = baseline, scorecardSelected = false, rules = [rule]) => renderToStaticMarkup(
  <ModelThresholdConfiguration definitions={definitions} baseline={baseline} thresholds={thresholds} rules={rules} scorecardSelected={scorecardSelected} onChange={() => { throw new Error("render must not mutate configuration"); }} />,
);

describe("model threshold purpose and unfinished drafts", () => {
  it("shows ratios and signed percentage points without changing values", () => {
    const before = JSON.stringify(baseline);
    const html = render();
    for (const text of ["0.1 表示 10%", "-30 表示 -30%", 'value="0.1"', 'value="-30"', "参与原生主评分", "CR-101（已启用）", "独立版本管理", "不会自动改写规则中的固定比较值"]) expect(html).toContain(text);
    expect(html.match(/type="number"/g)).toHaveLength(2);
    expect(html).toContain("当前原生评分及强规则未引用 1 项");
    expect(JSON.stringify(baseline)).toBe(before);
  });
  it("recomputes native rule references without claiming pipeline rules changed", () => {
    const disabled = render(baseline, false, [{ ...rule, enabled: false }]);
    expect(disabled).toContain("CR-101（已停用）");
    expect(disabled.match(/type="number"/g)).toHaveLength(2);
    const removed = render(baseline, false, []);
    expect(removed.match(/type="number"/g)).toHaveLength(1);
    expect(removed).toContain("当前原生评分及强规则未引用 2 项");
    expect(removed).not.toContain("CR-101（已启用）");
  });
  it("changes binding scope while preserving all metadata and rule references", () => {
    const html = render(baseline, true);
    expect(html.match(/type="number"/g)).toHaveLength(1);
    expect(html).not.toContain("参与原生主评分");
    expect(html).toContain("CR-101（已启用）");
    expect(html).toContain("当前原生评分及强规则未引用 2 项");
    expect(html).toContain("0.1");
    expect(assessModelThresholdDraft(baseline, baseline, definitions).thresholds).toEqual(baseline);
  });
  it("keeps blanks separate from zero and reports the exact unfinished field", () => {
    const draft: ModelThresholdDraft = { ...baseline, overdue_rate: "" };
    const assessed = assessModelThresholdDraft(draft, baseline, definitions);
    expect(assessed.thresholds).toBeNull();
    expect(assessed.errors[0].field).toBe("overdue_rate");
    for (const text of ['value=""', 'aria-invalid="true"', "空白表示尚未完成", "填写 0 才表示零阈值"]) expect(render(draft)).toContain(text);
    expect(assessModelThresholdDraft({ ...draft, overdue_rate: 0 }, baseline, definitions).thresholds).toEqual({ ...baseline, overdue_rate: 0 });
  });
  it("rejects nonfinite values, wrong fields and nonnegative policy violations before payload creation", () => {
    for (const value of [NaN, Infinity, -0.1]) expect(assessModelThresholdDraft({ ...baseline, overdue_rate: value }, baseline, definitions).thresholds).toBeNull();
    expect(assessModelThresholdDraft({ overdue_rate: 0.1 }, baseline, definitions).thresholds).toBeNull();
    expect(assessModelThresholdDraft({ ...baseline, added: 4 }, baseline, definitions).thresholds).toBeNull();
    expect(assessModelThresholdDraft({ ...baseline, revenue_decline_pct: -40 }, baseline, definitions).thresholds?.revenue_decline_pct).toBe(-40);
  });
  it("keeps older services usable without inventing missing units or references", () => {
    const html = renderToStaticMarkup(<ModelThresholdConfiguration baseline={baseline} thresholds={baseline} rules={[]} scorecardSelected={false} onChange={() => {}} />);
    expect(html.match(/type="number"/g)).toHaveLength(3);
    expect(html).toContain("单位未声明，请核对模型定义");
    expect(html).not.toContain("参与原生主评分");
    expect(assessModelThresholdDraft(baseline, baseline).valid).toBe(true);
    expect(assessModelThresholdDraft({}, {}).thresholds).toEqual({});
  });
});
