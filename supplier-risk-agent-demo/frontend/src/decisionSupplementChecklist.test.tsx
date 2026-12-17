import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DecisionSupplementChecklist from "./DecisionSupplementChecklist";
import DecisionInputReadinessPanel from "./DecisionInputReadinessPanel";
import { buildSupplementRows, supplementChecklistCsv } from "./decisionSupplementExport";
import type { DecisionInputPreflight } from "./types";

function readyReport(): DecisionInputPreflight {
  return {
    assets:{model:{key:"tenant-model",version:"tenant-v2"}},
    readiness:{model_kind:"governed_scorecard",fields:[]},
    rule_readiness:{conditions:[]},
    quality_gate:{ready:true,evidence:{status:"verified"},error:null},
  } as unknown as DecisionInputPreflight;
}

describe("preflight supplement checklist", () => {
  it("preserves per-model blocking and degradation without inventing replacement values", () => {
    const report = readyReport();
    report.readiness.fields = [
      {field_path:"financial.zero",status:"available",blocking:false,expected_type:"number",required:true,missing_policy:"required",reason:null},
      {field_path:"financial.false",status:"available",blocking:false,expected_type:"boolean",required:true,missing_policy:"required",reason:null},
      {field_path:"tech_enterprise",status:"missing",blocking:true,expected_type:"object",required:true,missing_policy:"required",reason:"FIELD_REQUIRED"},
      {field_path:"corporate_profile.revenue",status:"missing",blocking:false,expected_type:"number",required:false,missing_policy:"neutral_50_and_completeness_review",reason:null},
    ];
    const rows = buildSupplementRows([{request_id:"R-001",counterparty_id:"CP-001",report}],"TENANT-A");
    expect(rows).toHaveLength(2);
    expect(rows.map((row) => row.priority)).toEqual(["执行输入阻断","诊断提醒"]);
    expect(rows[0]).toMatchObject({model:"tenant-model",modelVersion:"tenant-v2",counterparty:"CP-001",expectedType:"object"});
    expect(rows[1].action).toContain("中性50分降级");
    expect(rows.some((row) => ["financial.zero","financial.false"].includes(row.field))).toBe(false);
  });
  it("keeps observed source, runtime dependencies and screening issues diagnostic", () => {
    const report = readyReport();
    report.quality_gate.evidence = {status:"not_bound",reason:"NO_BATCH"} as never;
    report.rule_readiness.conditions = [{
      rule_set_code:"SET-A",rule_code:"RULE-A",stage_index:2,status:"runtime_pending",label:"规则用途说明",
      dependencies:[
        {input_name:"derived_score",source:"runtime",field_paths:[],status:"deferred",provider:"scoring"},
        {input_name:"external_count",source:"input",field_paths:["external.count"],status:"missing",provider:null},
      ],
    }] as never;
    report.screening_readiness = {status:"degraded",indicators:[{indicator_code:"RISK-A",version:2,name:"司法信号",missing_inputs:["external.count","external.count"],field_path:"external.count",evaluation_status:"degraded",error_code:"INDICATOR_INPUT_MISSING",missing_score:0}]} as never;
    const rows = buildSupplementRows([{request_id:"R-002",counterparty_id:"CP-002",report}],"TENANT-A");
    expect(rows.map((row) => row.priority)).toEqual(["诊断提醒","运行阶段检查","诊断提醒","诊断提醒"]);
    expect(rows[1].action).toContain("不能用补数伪造");
    expect(rows[2].purpose).toBe("规则用途说明");
    expect(rows[3].field).toBe("external.count");
    expect(rows[3].action).toContain("missing_score=0");
    report.quality_gate.ready=false;
    expect(buildSupplementRows([{request_id:"R-002",counterparty_id:"CP-002",report}],"TENANT-A")[0].priority).toBe("执行输入阻断");
  });
  it("keeps failed requests and configuration errors explicit instead of implying full coverage", () => {
    const report = readyReport();
    report.rule_readiness.conditions = [{rule_set_code:"SET-A",rule_code:"BROKEN",stage_index:0,status:"expression_invalid",dependencies:[]}] as never;
    const rows = buildSupplementRows([
      {request_id:"FAIL",counterparty_id:null,report:null,error:{code:"NOT_FOUND",message:"客商不存在"}},
      {request_id:"CONFIG",counterparty_id:"CP-003",report},
    ],"TENANT-A");
    expect(rows[0].priority).toBe("无法预检");
    expect(rows[0].action).toContain("无法列全字段缺口");
    expect(rows[1].priority).toBe("配置检查");
  });
  it("exports actionable screening type corrections with the existing diagnostic policy", () => {
    const report = readyReport();
    report.screening_readiness = {status:"degraded",indicators:[{indicator_code:"BOOL",version:1,name:"风险标记",missing_inputs:[],field_path:"external.flag",evaluation_status:"value_or_scoring_invalid",error_code:"INDICATOR_INPUT_TYPE_INVALID",missing_score:2}]} as never;
    const rows = buildSupplementRows([{request_id:"TYPE",counterparty_id:"CP",report}],"TENANT");
    expect(rows).toHaveLength(1);
    expect(rows[0].field).toBe("external.flag");
    expect(rows[0].priority).toBe("诊断提醒");
    expect(rows[0].action).toContain("数值使用JSON数字、布尔使用true/false");
    expect(rows[0].action).toContain("次数型联合指标保留真实次数");
    expect(rows[0].action).toContain("不新增业务阻断");
    expect(supplementChecklistCsv(rows)).toContain("字符串和对象不会自动转换为风险信号");
  });
  it("quotes spreadsheet cells, neutralizes formulas and exports no original input values", () => {
    const rows = buildSupplementRows([{request_id:' =HYPERLINK("bad")',counterparty_id:"@SUM(1)",report:null,error:{code:"BAD",message:'多行\n带"引号",内容'}}],"TENANT-A");
    const csv = supplementChecklistCsv(rows);
    expect(csv.startsWith("\uFEFF")).toBe(true);
    expect(csv).toContain('"\' =HYPERLINK(""bad"")"');
    expect(csv).toContain('"\'@SUM(1)"');
    expect(csv).toContain('"多行\n带""引号"",内容"');
    expect(csv).toContain("不含原始值");
    expect(csv).toContain("模型版本");
  });
  it("renders a no-issue report without an actionable empty download", () => {
    const html = renderToStaticMarkup(createElement(DecisionSupplementChecklist,{
      items:[{request_id:"READY",counterparty_id:"CP-READY",report:readyReport()}],tenant:"TENANT-A",keyLabel:"READY",
    }));
    expect(html).toContain("共0条");
    expect(html).toMatch(/disabled="">下载补数清单 CSV/);
    expect(html).toContain("字段单位及业务口径按客户合同确认");
  });
  it("exports model-specific scale and mapping without fabricating historical metadata", () => {
    const report = readyReport();
    report.readiness.fields = [{field_path:"tech_enterprise.rd_staff_ratio",status:"missing",blocking:false,expected_type:"number",required:false,missing_policy:"engine_default_not_observed",reason:null,
      field_contract:{contract_version:"v1",label:"核心研发人员占比",purpose:"科创企业支持条件",unit:"%",value_scale:"fraction",recognized_values:[],import_target:"extensions.tech_enterprise.rd_staff_ratio",definition_status:"documented",source_basis:"科创评分引擎",note:"7%填写0.07"}}];
    const items = [{request_id:"R-CONTRACT",counterparty_id:"CP",report}];
    const rows = buildSupplementRows(items,"TENANT");
    expect(rows[0]).toMatchObject({fieldLabel:"核心研发人员占比",unit:"%",valueScale:"7%填写0.07",importTarget:"extensions.tech_enterprise.rd_staff_ratio",purpose:"科创企业支持条件"});
    const csv = supplementChecklistCsv(rows);
    expect(csv.split("\r\n")[0].split(",")).toHaveLength(20);
    expect(csv).toContain("7%填写0.07");
    expect(csv).toContain("extensions.tech_enterprise.rd_staff_ratio");
    expect(csv).toContain("CSV叶子不自动转数值/布尔");
    const html = renderToStaticMarkup(createElement(DecisionSupplementChecklist,{items,tenant:"TENANT",keyLabel:"R-CONTRACT"}));
    expect(html).toContain("核心研发人员占比");
    expect(html).toContain("7%填写0.07");
    delete report.readiness.fields[0].field_contract;
    const historical = buildSupplementRows(items,"TENANT")[0];
    expect(historical.definitionStatus).toBe("此证据未提供合同");
    expect(historical.unit).toBe("未声明 / 不适用");
    expect(historical.valueScale).not.toContain("0.07");
  });
  it("explains all model fields including observed values and preserves historical evidence", () => {
    const readiness = readyReport().readiness;
    Object.assign(readiness,{total_count:1,available_count:1,coverage_rate:1,limitations:[],ready_for_scoring:true,readiness_hash:"hash",input_contract_version:"v1"});
    readiness.fields = [{field_path:"corporate_profile.business.revenue_yi",status:"available",blocking:false,expected_type:"number",required:false,missing_policy:"neutral_50_and_completeness_review",reason:null,
      field_contract:{contract_version:"v1",label:"营业收入",purpose:"经营规模评分",unit:"亿元",value_scale:"absolute",recognized_values:[],import_target:"extensions.corporate_profile.business.revenue_yi",definition_status:"documented",source_basis:"固定模型",note:"1亿元填写1"}}];
    let html = renderToStaticMarkup(createElement(DecisionInputReadinessPanel,{readiness,frozen:true}));
    expect(html).toContain("字段用途与导入口径（1项）");
    expect(html).toContain("1亿元填写1");
    expect(html).toContain("extensions.corporate_profile.business.revenue_yi");
    expect(html).toContain("已提供");
    expect(html).toContain("CSV叶子字段不会自动转");
    readiness.fields[0].field_contract!.definition_status="needs_confirmation";
    html = renderToStaticMarkup(createElement(DecisionInputReadinessPanel,{readiness}));
    expect(html).toContain("待客户与模型团队确认");
    delete readiness.fields[0].field_contract;
    html = renderToStaticMarkup(createElement(DecisionInputReadinessPanel,{readiness,frozen:true}));
    expect(html).toContain("历史证据未提供合同");
    expect(html).toContain("不能用当前说明补造历史合同");
    expect(html).not.toContain("1亿元填写1");
  });
});
