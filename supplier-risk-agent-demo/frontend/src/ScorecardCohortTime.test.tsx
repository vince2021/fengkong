import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ScorecardCohortTime from "./ScorecardCohortTime";
import type { ScorecardCohortTimeEvidence } from "./types";

describe("declared cohort ordering evidence", () => {
  it("does not infer temporal independence from historical evidence", () => {
    const html = renderToStaticMarkup(<ScorecardCohortTime />);
    expect(html).toContain("历史报告未记录入组日期顺序");
    expect(html).not.toContain("顺序通过");
  });
  it("shows overlap, missing values and limits separately from snapshot dates", () => {
    const evidence: ScorecardCohortTimeEvidence = {
      schema_version: "scorecard-cohort-time-v1", cohort_date_field: "cohort.day", status: "overlap_or_not_later", passed: false,
      baseline_max_date: "2025-12-01", rule: "oot_min_strictly_after_training_and_validation_max",
      scope: "eligible_labeled_samples_declared_calendar_dates", limitations: ["不证明来源真实性"],
      splits: { training: { eligible_count: 8, valid_date_count: 7, invalid_date_count: 1, min_date: "2025-10-01", max_date: "2025-12-01" },
        validation: null, oot: { eligible_count: 8, valid_date_count: 8, invalid_date_count: 0, min_date: "2025-11-01", max_date: "2025-12-01" } },
    };
    const html = renderToStaticMarkup(<ScorecardCohortTime evidence={evidence} />);
    for (const text of ["时间重叠", "cohort.day", "2025-12-01", "7/8", "缺失或无效 1", "未固定快照", "不证明来源真实性"]) expect(html).toContain(text);
    expect(html).not.toContain("顺序通过");
  });
});
