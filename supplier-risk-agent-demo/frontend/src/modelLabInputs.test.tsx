import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { IndicatorObservationWorkbench } from "./ModelLab";
import { initialObservationValues, numericDraft, observationPayload } from "./modelLabInputs";
import type { EnterpriseRiskIndicator, RatingTrace } from "./types";

const indicator = (type = "numeric_bands", paths = ["external.count"]) => ({
  id: "I", name: "测试指标", category: "基础", field_path: paths[0],
  scoring: { type, input_fields: paths, formula: "固定口径" },
}) as EnterpriseRiskIndicator;
const trace = (value: unknown) => ({enterprise_risk_screening:{details:[{indicator_id:"I",actual_value:value}]}}) as RatingTrace;

describe("model lab evidence input integrity", () => {
  it("keeps absent, invalid, zero and false distinct when opening the form", () => {
    for (const value of [null, undefined, "0", false, NaN, Infinity, -1]) {
      expect(initialObservationValues(indicator(), trace(value))).toEqual({"external.count":""});
    }
    expect(initialObservationValues(indicator(), trace(0))).toEqual({"external.count":0});
    expect(initialObservationValues(indicator("boolean_hit"), trace(false))).toEqual({"external.count":false});
    for (const value of [null, "false", 0, 1]) {
      expect(initialObservationValues(indicator("boolean_hit"), trace(value))).toEqual({"external.count":""});
    }
  });
  it("requires each joint input and never reconstructs them from an aggregate", () => {
    const joint = indicator("composite_boolean", ["external.count", "external.other"]);
    expect(initialObservationValues(joint, trace(3))).toEqual({"external.count":"","external.other":""});
    expect(observationPayload(joint, {"external.count":0})).toBeNull();
    expect(observationPayload(joint, {"external.count":0,"external.other":""})).toBeNull();
    expect(observationPayload(joint, {"external.count":0,"external.other":2,unrelated:3})).toEqual({"external.count":0,"external.other":2});
  });
  it("permits explicit safe values while blocking incomplete or coerced evidence", () => {
    for (const value of ["", false, -1, Infinity, NaN] as const) expect(observationPayload(indicator(), {"external.count":value})).toBeNull();
    expect(observationPayload(indicator(), {"external.count":0})).toEqual({"external.count":0});
    expect(observationPayload(indicator("boolean_hit"), {"external.count":false})).toEqual({"external.count":false});
    expect(observationPayload(indicator("boolean_hit"), {"external.count":0})).toBeNull();
    expect(numericDraft("")).toBe(""); expect(numericDraft(" ")).toBe("");
    expect(numericDraft("0")).toBe(0); expect(numericDraft("1.5")).toBe(1.5);
    expect(numericDraft("Infinity")).toBe("");
  });
  it("renders missing inputs as blank or unconfirmed and blocks submission until complete", () => {
    const props = {indicators:[indicator()],selected:indicator(),selectedId:"I",onSelect:()=>{},values:{"external.count":"" as const},onValue:()=>{},evidenceReference:"核验资料第1页",onEvidenceReference:()=>{},observedAt:"2026-10-11",onObservedAt:()=>{},observations:[],canManage:true,canReview:false,busy:false,onSubmit:()=>{},onReview:()=>{}};
    const numeric = renderToStaticMarkup(<IndicatorObservationWorkbench {...props}/>);
    expect(numeric).toContain('placeholder="未提供" value=""');
    expect(numeric).toContain('disabled="">提交独立复核');
    expect(numeric).not.toContain("缺失项按 2 分处理");
    const boolean = renderToStaticMarkup(<IndicatorObservationWorkbench {...props} selected={indicator("boolean_hit")}/>);
    expect(boolean).toContain('<option value="" selected="">待确认 / 未取得</option>');
    const zero = renderToStaticMarkup(<IndicatorObservationWorkbench {...props} values={{"external.count":0}}/>);
    expect(zero).not.toContain('disabled="">提交独立复核');
    const clear = renderToStaticMarkup(<IndicatorObservationWorkbench {...props} selected={indicator("boolean_hit")} values={{"external.count":false}}/>);
    expect(clear).toContain('<option value="false" selected="">未触发</option>');
    expect(clear).not.toContain('disabled="">提交独立复核');
  });
});
