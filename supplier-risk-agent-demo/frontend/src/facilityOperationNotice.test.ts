import { describe, expect, it } from "vitest";
import { facilityOperationNotice } from "./facilityOperationNotice";

describe("facility operation refresh result", () => {
  it("reports success when the refreshed workspace is available", () => {
    expect(facilityOperationNotice(true, "贷后复评已完成")).toEqual({ kind: "success", text: "贷后复评已完成" });
  });

  it("distinguishes a committed operation from an incomplete refresh", () => {
    expect(facilityOperationNotice(false, "贷后复评已完成")).toEqual({
      kind: "error", text: "贷后复评已完成；台账刷新未完成，请重新加载后核对，勿重复提交。",
    });
  });
});
