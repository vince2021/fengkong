import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ModelImportPreparationPanel from "./ModelImportPreparationPanel";
import { buildModelImportPreparation, parseModelImportPreparation } from "./modelImportPreparation";
import type { DecisionInputPreflight, DecisionModelInputReadiness } from "./types";

function field(path:string,target:string|null,expectedType="number"):DecisionModelInputReadiness["fields"][number] {
  return {field_path:path,expected_type:expectedType,required:false,status:"available",missing_policy:"default_zero",blocking:false,reason:null,
    field_contract:{contract_version:"decision-model-input-contract-v1",label:`字段 ${path}`,purpose:"当前模型输入",unit:"%",value_scale:"fraction",recognized_values:[],
      import_target:target,definition_status:"documented",source_basis:"固定版本",note:"7%填写0.07"}};
}
function report():DecisionInputPreflight {
  return {tenant_id:"SECRET-TENANT",input:{secret:"DO-NOT-EXPORT"},assets:{model:{key:"tech",version:"v2",config:{secret:"DO-NOT-EXPORT"}}},
    readiness:{input_contract_version:"decision-model-input-contract-v1",runtime_config_hash:"config-hash",input_hash:"SECRET-INPUT-HASH",fields:[
      field("id","counterparty_id","string"),field("name","name","string"),field("counterparty_type","counterparty_type","string"),
      field("tech_enterprise","extensions.tech_enterprise","object"),
      field("tech_enterprise.rd_staff_ratio","extensions.tech_enterprise.rd_staff_ratio"),
      field("tech_enterprise.audited_financial_report","extensions.tech_enterprise.audited_financial_report","boolean"),
      field("provider.score",null),
    ]}} as unknown as DecisionInputPreflight;
}

describe("model import preparation",() => {
  it("uses the server supply dictionary for screening fields and excludes cross-scope conflicts",()=>{
    const source=report();
    const screening=field("external.change_count","external.change_count");
    screening.field_contract={...screening.field_contract!,unit:"次",value_scale:"absolute",source_kind:"raw",input_type:"number"};
    source.supply_contract={schema_version:"decision-supply-contract-v1",read_only:true,asset_resolution_hash:"assets",contract_hash:"supply-hash",limitations:[],fields:[
      {field_path:screening.field_path,expected_type:"number",required:false,field_contract:screening.field_contract,scopes:["screening"],references:[],exclusion_reason:null},
      {field_path:"tech_enterprise.rd_staff_ratio",expected_type:"number",required:false,field_contract:source.readiness.fields[4].field_contract!,scopes:["scoring","screening"],references:[],exclusion_reason:"单位冲突，须修订配置"},
      {field_path:"external.provider",expected_type:"number",required:false,field_contract:null,scopes:["screening"],references:[],exclusion_reason:"外部服务由接入链提供"},
    ]};
    const preparation=buildModelImportPreparation(source);
    expect(preparation.supply_contract_hash).toBe("supply-hash");
    const input=preparation.fields.find(item=>item.field_path===screening.field_path)!;
    expect(input.scopes).toEqual(["screening"]);
    expect(input.required_for_scoring).toBe(false);
    expect(preparation.fields.some(item=>item.field_path==="tech_enterprise.rd_staff_ratio")).toBe(false);
    expect(preparation.excluded_fields.map(item=>item.reason)).toContain("单位冲突，须修订配置");
    expect(Object.values(preparation.data_template[0])).toEqual(Array(5).fill(null));
    const html=renderToStaticMarkup(createElement(ModelImportPreparationPanel,{report:source}));
    expect(html).toContain("不计入评分覆盖率");
    expect(html).toContain("冲突字段不生成映射");
  });
  it("carries an explicit governed custom input into typed supply fields and excludes provider inputs", () => {
    const source = report();
    const custom = field("enterprise_risk.shareholder_change", "extensions.enterprise_risk.shareholder_change", "configured_bin");
    custom.field_contract = { ...custom.field_contract!, input_type: "number", unit: "次", value_scale: "absolute", source_kind: "raw", purpose: "近一年控制权稳定性评分", source_basis: "近十二个月工商变更登记", note: "按次填写，不自动换算" };
    source.readiness.fields.push(custom);
    const preparation = buildModelImportPreparation(source);
    const column = preparation.fields.find((item) => item.field_path === custom.field_path)!;
    expect(column.expected_type).toBe("number");
    expect(column.target_field).toBe("extensions.enterprise_risk.shareholder_change");
    expect(column.contract.source_kind).toBe("raw");
    expect(preparation.fields.some((item) => item.field_path === "provider.score")).toBe(false);
    expect(preparation.data_template[0][column.source_field]).toBeNull();
  });
  it("exports blank values and explicit semantics without subject data or implicit defaults",() => {
    const source=report(); const before=JSON.stringify(source);
    const preparation=buildModelImportPreparation(source);
    expect(JSON.stringify(source)).toBe(before);
    expect(preparation.fields).toHaveLength(6);
    expect(Object.values(preparation.data_template[0])).toEqual(Array(6).fill(null));
    expect(preparation.fields.find(column=>column.target_field==="extensions.tech_enterprise.rd_staff_ratio")?.contract.note).toBe("7%填写0.07");
    expect(preparation.field_mapping).not.toHaveProperty("tech_enterprise");
    expect(preparation.excluded_fields).toEqual([{field_path:"provider.score",reason:"未声明可用导入目标，须确认来源或派生方式"}]);
    expect(preparation.fields.filter(column=>column.required_for_import).map(column=>column.target_field)).toEqual(["counterparty_id","credit_code","name","counterparty_type"]);
    const text=JSON.stringify(preparation);
    expect(text).not.toContain("SECRET"); expect(text).not.toContain("DO-NOT-EXPORT");
    expect(text).not.toContain('"records"');
    expect(preparation.instructions.join(" ")).toContain("不能把空白模板当作局部更新");
  });
  it("loads edited typed JSON records and mapping separately without sending dictionary metadata",() => {
    const preparation=buildModelImportPreparation(report());
    const row=preparation.data_template[0];
    row.counterparty_id="CP-TYPED";row.credit_code="91440300CONTRACT01";row.name="合成资料";row.counterparty_type="supplier";
    for(const column of preparation.fields) {
      if(column.target_field.endsWith("rd_staff_ratio")) row[column.source_field]=0.07;
      if(column.target_field.endsWith("audited_financial_report")) row[column.source_field]=false;
    }
    const parsed=parseModelImportPreparation("\uFEFF"+JSON.stringify(preparation))!;
    expect(parsed.field_mapping).toEqual(preparation.field_mapping);
    expect(parsed.data_template[0]).toEqual(row);
    expect(Object.values(parsed.data_template[0])).toContain(0.07);
    expect(Object.values(parsed.data_template[0])).toContain(false);
    expect(Object.keys(parsed).sort()).toEqual(["data_template","field_mapping","model"]);
    expect(parsed).not.toHaveProperty("fields");
    expect(parseModelImportPreparation('[{"id":"CP"}]')).toBeNull();
    expect(parseModelImportPreparation('{"records":[{}]}')).toBeNull();
  });
  it("rejects unsupported schema, bad mapping and malformed packages before replacing an import draft",() => {
    const source=buildModelImportPreparation(report());
    const check=(mutate:(doc:typeof source)=>void) => {
      const doc=structuredClone(source);mutate(doc);expect(()=>parseModelImportPreparation(JSON.stringify(doc))).toThrow();
    };
    check(doc=>{doc.schema_version="decision-model-import-preparation-v999" as typeof doc.schema_version;});
    check(doc=>{doc.model.version="";});
    check(doc=>{doc.field_mapping.input_005="provider.score";});
    check(doc=>{doc.field_mapping.input_005="extensions.__proto__.polluted";});
    check(doc=>{doc.field_mapping.extra="name";});
    check(doc=>{doc.field_mapping.extra="extensions.tech_enterprise";});
    check(doc=>{delete doc.field_mapping.credit_code;});
    check(doc=>{doc.data_template=[];});
    check(doc=>{doc.data_template=Array(501).fill({});});
    check(doc=>{doc.data_template[0].unknown="unexpected";});
    check(doc=>{doc.field_mapping=Object.fromEntries(Array.from({length:201},(_,index)=>[`column_${index}`,`external.value_${index}`]));});
  });
  it("deduplicates field uses and excludes conflicting paths and columns above existing limits",() => {
    const source=report();
    source.readiness.fields.push(field("duplicate","extensions.tech_enterprise.rd_staff_ratio"));
    expect(buildModelImportPreparation(source).fields).toHaveLength(6);
    source.readiness.fields=[field("one","financial.a"),field("two","financial.a.b")];
    let preparation=buildModelImportPreparation(source);
    expect(preparation.fields).toHaveLength(4);
    expect(preparation.excluded_fields).toHaveLength(2);
    source.readiness.fields=Array.from({length:200},(_,index)=>field(`value_${index}`,`external.value_${index}`));
    preparation=buildModelImportPreparation(source);
    expect(preparation.fields).toHaveLength(200);
    expect(preparation.excluded_fields).toHaveLength(4);
  });
  it("does not invent contracts for old reports, and clearly separates preparation from execution",() => {
    const source=report();
    let html=renderToStaticMarkup(createElement(ModelImportPreparationPanel,{report:source}));
    expect(html).toContain("下载模型供数模板 JSON");expect(html).toContain("所有值均为null");
    expect(html).toContain("不会自动提交、评分或审批");expect(html).toContain("规则与筛查资料需另核对");
    delete source.readiness.fields[0].field_contract;
    expect(()=>buildModelImportPreparation(source)).toThrow("缺少完整字段口径");
    html=renderToStaticMarkup(createElement(ModelImportPreparationPanel,{report:source}));
    expect(html).not.toContain("下载模型供数模板 JSON");expect(html).toContain("重新预检");
  });
});
