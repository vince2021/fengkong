import { describe, expect, it } from "vitest";
import { formatWorkflowTime } from "./workflowTime";
describe("workflow timestamps", () => {
  it("renders the same instant identically across explicit offsets", () => {
    const utc = formatWorkflowTime("2026-11-06T02:46:22+00:00");
    expect(utc).toContain("10:46:22");
    expect(utc).toContain("北京时间 UTC+8");
    expect(formatWorkflowTime("2026-11-06T10:46:22+08:00")).toBe(utc);
    expect(formatWorkflowTime("2026-11-06T02:46:22Z")).toBe(utc);
  });
  it("preserves ambiguous historical wall clocks without guessing", () => {
    for (const value of ["2026-11-06 10:46:20", "2026-11-06T02:46:22", "原始未知时间"])
      expect(formatWorkflowTime(value)).toBe(`${value}（历史记录，时区未记录）`);
  });
  it("handles missing and invalid timestamps without throwing", () => {
    expect(formatWorkflowTime(null)).toBe("—");
    expect(formatWorkflowTime("2026-13-06T02:46:22Z")).toContain("时间无效");
  });
});
