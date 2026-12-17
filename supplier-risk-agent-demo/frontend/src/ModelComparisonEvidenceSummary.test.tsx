import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ModelComparisonEvidenceSummary from "./ModelComparisonEvidenceSummary";
import ModelComparisonSnapshot from "./ModelComparisonSnapshot";
import ModelComparisonParameters from "./ModelComparisonParameters";
import { comparisonNumberDefaults } from "./modelComparisonDraft";
import type { ModelChangeRecord, RuleCenterReplaySnapshot } from "./types";

describe("candidate comparison evidence meaning", () => {
  it("keeps original pass separate from current blocking and does not infer a label level", () => {
    const evidence: ModelChangeRecord["comparison_evidence"] = {
      comparison_run_id: "run-fixed", dataset_snapshot_id: "snapshot-fixed", dataset_snapshot_hash: "full-frozen-hash",
      gate: { passed: true, summary: "原始门禁通过", violations: [], warnings: [] },
      current_gate: { passed: false, summary: "当前门禁阻断", violations: [{ key: "psi", label: "PSI", actual: 1, threshold: .25, direction: "maximum", message: "偏移超限" }], warnings: ["需复核样本适用性"] },
      current_effective_status: "blocked", current_error: "候选已变化",
    };
    const html = renderToStaticMarkup(<ModelComparisonEvidenceSummary evidence={evidence} />);
    for (const text of ["原始门禁通过", "当前门禁阻断", "偏移超限", "实际 1", "门槛 0.25", "full-frozen-hash", "未记录标签证据等级", "候选已变化"]) expect(html).toContain(text);
    expect(html).not.toContain("可发布");
    expect(html).not.toContain("无标签，降级");
  });
  it("shows non supervised limits and explicit snapshot provenance, never inventing missing identity", () => {
    const html = renderToStaticMarkup(<ModelComparisonEvidenceSummary evidence={{ comparison_run_id: "run", evidence_level: "unlabeled", effective_status: "passed" }} />);
    expect(html).toContain("无标签，降级为非监督证据");
    expect(html).toContain("比较门禁通过");
    expect(html).toContain("仍须满足其他验证门禁");
    const missing = renderToStaticMarkup(<ModelComparisonSnapshot id="gone" snapshots={[]} datasets={[]} />);
    expect(missing).toContain("当前不可见");
    const snapshot = { id: "fixed", dataset_id: "dataset-fixed", version: 1, as_of_date: "2026-06-30", sample_count: 8, data_classification: "synthetic", content_hash: "complete-hash", label_field: null, observed_at_field: null } as RuleCenterReplaySnapshot;
    const chosen = renderToStaticMarkup(<ModelComparisonSnapshot id="fixed" snapshots={[snapshot]} datasets={[]} />);
    for (const text of ["dataset-fixed", "complete-hash", "不代表客户验证", "不能提供监督标签证据", "已保存的候选配置"]) expect(chosen).toContain(text);
  });
  it("discloses empty numeric fields and ratio units in configuration", () => {
    const html = renderToStaticMarkup(<ModelComparisonParameters draft={{ ...comparisonNumberDefaults(), max_psi: "" }} onChange={() => {}} disabled={false} />);
    expect(html).toContain('aria-invalid="true"');
    expect(html).toContain("不能自动变为0");
    expect(html).toContain("0.25表示最多25%");
  });
});
