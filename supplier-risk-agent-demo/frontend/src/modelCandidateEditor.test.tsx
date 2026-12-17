import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { candidateEditorDirty, type ModelCandidateEditorValues } from "./modelCandidateEditor";
import ModelCandidateEditorStatus from "./ModelCandidateEditorStatus";

const values = (): ModelCandidateEditorValues => ({
  candidate_version: "synthetic-v2", change_reason: "合成验证治理一致性",
  weights: { a: .6, b: .4 }, thresholds: { threshold: 10 }, strong_rules: [],
  indicator_selection: [{ indicator_id: "a", weight: 1, enabled: true }, { indicator_id: "b", weight: 0, enabled: false }],
  risk_screening_policy: { enabled: true, aggregation: "most_restrictive", rules: [] }, scorecard_id: "asset", scorecard_validation_run_id: "run",
});

describe("candidate editor saved configuration", () => {
  it("ignores object and indicator map ordering while preserving numeric meaning and input objects", () => {
    const saved = values(); const before = JSON.stringify(saved);
    const current = { ...values(), weights: { b: .4, a: .6 }, indicator_selection: [...saved.indicator_selection].reverse() };
    expect(candidateEditorDirty(current, saved)).toBe(false);
    expect(JSON.stringify(saved)).toBe(before);
    expect(candidateEditorDirty({ ...current, weights: { a: "", b: .4 } }, saved)).toBe(true);
    expect(candidateEditorDirty({ ...current, weights: { a: 0, b: .4 } }, saved)).toBe(true);
  });
  it("detects every editable business field including validation binding and reason", () => {
    const saved = values();
    const variations: Partial<ModelCandidateEditorValues>[] = [
      { candidate_version: "other" }, { change_reason: "修改原因" }, { thresholds: { threshold: 0 } },
      { strong_rules: [{ id: "changed" } as ModelCandidateEditorValues["strong_rules"][number]] },
      { indicator_selection: [{ indicator_id: "a", weight: 2, enabled: true }] },
      { risk_screening_policy: { ...saved.risk_screening_policy, enabled: false } },
      { scorecard_id: "other" }, { scorecard_validation_run_id: "other" },
    ];
    for (const variation of variations) expect(candidateEditorDirty({ ...saved, ...variation }, saved)).toBe(true);
  });
  it("explains dirty, saved, stale and read only states without claiming approval", () => {
    const html = (selected: boolean, dirty = false, stale = false, status = "draft") => renderToStaticMarkup(<ModelCandidateEditorStatus selected={selected} dirty={dirty} stale={stale} status={status} />);
    expect(html(false)).toContain("正在设计新候选");
    expect(html(true)).toContain("草稿已保存，尚未送审");
    expect(html(true)).toContain("无需重复保存");
    expect(html(true, true)).toContain("不会把旧配置当作当前修改提交");
    expect(html(true, true, true)).toContain("记录已更新");
    for (const status of ["pending_review", "published", "rejected"]) expect(html(true, true, false, status)).toContain("配置只读");
  });
});
