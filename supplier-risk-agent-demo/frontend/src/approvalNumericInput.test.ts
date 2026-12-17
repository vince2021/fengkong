import { describe, expect, it } from "vitest";
import { approvalNumericInput } from "./approvalNumericInput";

describe("approval numeric input", () => {
  it("rejects unfinished amounts and terms instead of submitting zero", () => {
    for (const label of ["申请额度（元）", "申请账期（天）", "批准额度（元）", "批准账期（天）", "授信有效期（天）"]) {
      for (const value of [undefined, "", "   "]) {
        expect(() => approvalNumericInput(value, label)).toThrow(`请填写${label}`);
      }
    }
  });
  it("preserves explicit zero, money precision and whole days", () => {
    expect(approvalNumericInput("0", "额度")).toBe(0);
    expect(approvalNumericInput("0.00", "额度")).toBe(0);
    expect(approvalNumericInput("125000.25", "额度")).toBe(125000.25);
    expect(approvalNumericInput("30", "账期")).toBe(30);
  });
  it("does not send invalid or nonfinite values", () => {
    for (const value of ["NaN", "Infinity", "-Infinity", "1e999", "无效"]) {
      expect(() => approvalNumericInput(value, "申请额度")).toThrow("申请额度须为有效数字");
    }
  });
});
