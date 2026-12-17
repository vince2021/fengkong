import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ScorecardValidationRecovery from "./ScorecardValidationRecovery";
import type { ScorecardDevelopmentRun } from "./types";

type Report = ScorecardDevelopmentRun["report"];
const report = (selection: Record<string, unknown> = {}): Report => ({
  validation_gate: { passed: false },
  sample_selection_evidence: { splits: { training: selection, validation: null, oot: null } },
} as Report);
const render = (value: Report) => renderToStaticMarkup(<ScorecardValidationRecovery report={value}/>);

describe("validation recovery uses observed causes without weakening approval", () => {
  it("distinguishes unlabeled from immature samples and never proposes inferred labels", () => {
    const html = render(report({ unlabeled_count: 10, immature_count: 3 }));
    expect(html).toContain("训练集 10 条"); expect(html).toContain("训练集 3 条");
    expect(html).toContain("评分、评级或预测概率不能代替实际标签");
    expect(html).toContain("不要仅为通过门禁缩短成熟期");
    expect(html).toContain("由另一人复核");
  });
  it("does not call immature-only samples unlabeled", () => {
    const html = render(report({ immature_count: 200, unlabeled_count: 0 }));
    expect(html).toContain("准备已成熟的标签样本");
    expect(html).not.toContain("补齐真实表现标签");
  });
  it("offers time and coverage corrections separately", () => {
    const value=report({ time_unverifiable_count: 2 });
    value.performance={ training: { unscored_sample_count: 4 }, validation: null, oot: null } as Report["performance"];
    const html=render(value);
    expect(html).toContain("补齐可核验时间");expect(html).toContain("修复未计分输入");
    expect(html).toContain("不要通过排除失败样本掩盖计分缺口");
  });
  it("keeps missing or invalid observations unknown", () => {
    const html=render(report({ unlabeled_count: "200", immature_count: -1 }));
    expect(html).toContain("不推断具体缺失数量");expect(html).not.toContain("训练集");
  });
  it("does not present recovery as permission or add failure guidance to a pass", () => {
    const value=report({ unlabeled_count: 10 });value.validation_gate!.passed=true;
    expect(render(value)).toBe("");
    delete value.validation_gate;expect(render(value)).toBe("");
  });
});
