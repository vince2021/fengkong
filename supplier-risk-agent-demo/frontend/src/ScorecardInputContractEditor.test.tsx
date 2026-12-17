import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ScorecardInputContractEditor, { changeInputSource } from "./ScorecardInputContractEditor";
import ScorecardInputContractSummary from "./ScorecardInputContractSummary";
import type { ScorecardIndicatorBinding, ScorecardInputContract } from "./types";

const contract: ScorecardInputContract = { source_kind: "raw", value_scale: "absolute", unit: "次", purpose: "用于控制权稳定性评分", source_basis: "近十二个月工商变更登记", import_target: "extensions.enterprise_risk.shareholder_change" };
const binding: ScorecardIndicatorBinding = { indicator_code: "change", indicator_name: "股东变更", indicator_version: "1", field_path: "enterprise_risk.shareholder_change", data_type: "numeric", weight: 100, bins: [] };

describe("scorecard input responsibility", () => {
  it("lets independent reviewers read the declared contract without editing controls", () => {
    const html = renderToStaticMarkup(<ScorecardInputContractSummary indicators={[binding, { ...binding, input_contract: contract }]} />);
    expect(html).toContain("已声明1/2项");
    expect(html).toContain(contract.source_basis);
    expect(html).toContain(contract.import_target);
    expect(html).toContain("未声明独立输入口径");
    expect(html).not.toContain("<input");
    expect(html).not.toContain("<button");
  });
  it("explains legacy definitions and freezes source declarations in a reviewed version", () => {
    const html = renderToStaticMarkup(<ScorecardInputContractEditor binding={binding} editable={true} onChange={() => {}} />);
    expect(html).toContain("尚未声明独立输入口径");
    expect(html).toContain("配置输入口径");
    expect(html).toContain("不会自动换算数值或建立数据接入");
    const disabled = renderToStaticMarkup(<ScorecardInputContractEditor binding={{ ...binding, input_contract: contract }} editable={false} onChange={() => {}} />);
    expect(disabled).toContain("extensions.enterprise_risk.shareholder_change");
    expect(disabled).toContain("7%填写0.07");
    expect(disabled).toContain("disabled");
  });
  it("clears hand-entry mappings when responsibility moves to providers or calculations", () => {
    for (const source of ["derived", "provider"] as const) {
      const next = changeInputSource(contract, source, binding.field_path);
      expect(next.import_target).toBeNull();
      const html = renderToStaticMarkup(<ScorecardInputContractEditor binding={{ ...binding, input_contract: next }} editable={true} onChange={() => {}} />);
      expect(html).toContain("不提供手工补数入口");
    }
    expect(changeInputSource(contract, "raw", "financial.cash").import_target).toBe("financial.cash");
    for (const path of ["current_limit", "row_version.value", "a.constructor.b", "extensions.a", "custom..value"]) {
      expect(changeInputSource(contract, "raw", path).import_target).toBeNull();
    }
  });
});
