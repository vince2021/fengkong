import { describe, expect, it } from "vitest";
import { assessComparisonNumbers, comparisonNumberDefaults, comparisonNumberFields } from "./modelComparisonDraft";
import { scorecardNumberInput } from "./scorecardDraft";

describe("candidate comparison numeric intent", () => {
  it("retains explicit zero and fractional thresholds but never treats blank as zero", () => {
    const defaults = comparisonNumberDefaults();
    expect(assessComparisonNumbers(defaults).numbers).toEqual(defaults);
    const draft = { ...defaults, max_psi: scorecardNumberInput("") };
    expect(draft.max_psi).toBe("");
    expect(assessComparisonNumbers(draft).numbers).toBeNull();
    expect(assessComparisonNumbers(draft).errors[0].message).toContain("不能自动变为0");
    expect(assessComparisonNumbers({ ...defaults, max_psi: 0, max_rating_change_rate: .125 }).numbers?.max_psi).toBe(0);
    expect(defaults.max_psi).toBe(.25);
  });
  it("rejects nonfinite, coerced and out of contract values while accepting boundaries", () => {
    for (const row of comparisonNumberFields) {
      for (const value of ["", NaN, Infinity, -Infinity, row.min - .01, row.max + .01, true, "0"]) {
        const draft = { ...comparisonNumberDefaults(), [row.key]: value } as ReturnType<typeof comparisonNumberDefaults>;
        expect(assessComparisonNumbers(draft).numbers, `${row.key}:${value}`).toBeNull();
      }
      for (const value of [row.min, row.max]) expect(assessComparisonNumbers({ ...comparisonNumberDefaults(), [row.key]: value }).numbers).not.toBeNull();
    }
    expect(assessComparisonNumbers({ ...comparisonNumberDefaults(), evidence_valid_days: 1.5 }).numbers).toBeNull();
  });
});
