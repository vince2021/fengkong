import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ModelInputComparisonPanel from "./ModelInputComparisonPanel";
import type { DecisionModelInputComparison } from "./types";

function comparison():DecisionModelInputComparison {
  const before={status:"blocked",total_count:50,available_count:9,coverage_rate:0.18,ready_for_scoring:false,blocking_count:1,degraded_count:40,input_hash:"before",readiness_hash:"before-check"};
  return {schema_version:"decision-model-input-comparison-v1",scope:"scoring_inputs_only",read_only:true,input_contract_version:"v1",runtime_config_hash:"runtime",asset_resolution_hash:"assets",model_kind:"tech",comparison_hash:"comparison",
    before,after:{...before,status:"ready_with_degradation",available_count:10,coverage_rate:0.2,ready_for_scoring:true,blocking_count:0},available_delta:1,coverage_delta_percentage_points:2,resolved_blocking_fields:["tech_enterprise.bank_credit_count"],new_blocking_fields:[],
    field_changes:[{field_path:"tech_enterprise.bank_credit_count",field_index:1,indicator_code:null,label:"合作授信银行数量",before:{status:"invalid",blocking:true,reason:"FIELD_TYPE_INVALID"},after:{status:"available",blocking:false,reason:null}}],
    limitations:["覆盖提升不等于评分提高、模型有效性通过或授信批准。"]};
}

describe("model input comparison explanation",()=>{
  it("shows coverage in percentage points and separates input computability from approval",()=>{
    const html=renderToStaticMarkup(<ModelInputComparisonPanel comparison={comparison()}/>);
    expect(html).toContain("18.0%");expect(html).toContain("20.0%");expect(html).toContain("覆盖+2个百分点");
    expect(html).toContain("解除阻断1项");expect(html).toContain("草稿评分输入可计算");expect(html).toContain("来源、规则和筛查仍须分别核对");
    expect(html).toContain("合作授信银行数量");expect(html).toContain("不等于评分提高");expect(html).not.toContain("<button");
  });
  it("shows new blockers and does not describe unchanged coverage as a stable decision",()=>{
    const base=comparison();
    const blocked=renderToStaticMarkup(<ModelInputComparisonPanel comparison={{...base,new_blocking_fields:["financial.cash"],after:{...base.after,ready_for_scoring:false,blocking_count:1}}}/>);
    expect(blocked).toContain('role="alert"');expect(blocked).toContain("新增评分输入阻断");expect(blocked).toContain("草稿评分输入仍有阻断");
    const unchanged=renderToStaticMarkup(<ModelInputComparisonPanel comparison={{...base,after:base.before,available_delta:0,coverage_delta_percentage_points:0,field_changes:[],resolved_blocking_fields:[]}}/>);
    expect(unchanged).toContain("覆盖0个百分点");expect(unchanged).toContain("不能据此推断评分或业务结论不变");
  });
});
