import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ModelInputDraftEditor from "./ModelInputDraftEditor";
import { blankModelInputRow, parseModelInputValue, prepareModelInputDraft, restoreModelInputDraft } from "./modelInputDraft";
import type { ModelImportColumn, ModelImportPreparation } from "./modelImportPreparation";

function column(source:string,type="number",required=false):ModelImportColumn {
  return {source_field:source,field_path:source,target_field:source,expected_type:type,required_for_import:required,required_for_scoring:false,
    contract:{contract_version:"v1",label:source,purpose:"供数用途",unit:type==="number" ? "%" : null,value_scale:type==="number" ? "fraction" : type==="boolean" ? "boolean" : "text",
      recognized_values:type==="string" ? ["supplier","customer"] : [],import_target:source,definition_status:"documented",source_basis:"模型定义",note:"7%填写0.07"}};
}
function preparation():ModelImportPreparation {
  const fields=[column("counterparty_id","string",true),column("credit_code","string",true),column("name","string",true),column("counterparty_type","string",true),column("ratio"),column("flag","boolean")];
  for (const field of fields.filter(field=>!field.required_for_import)) field.target_field=`external.${field.source_field}`;
  return {schema_version:"decision-model-import-preparation-v1",model:{key:"tech",version:"v1",runtime_config_hash:"hash"},input_contract_version:"v1",fields,
    field_mapping:Object.fromEntries(fields.map(field=>[field.source_field,field.target_field])),data_template:[Object.fromEntries(fields.map(field=>[field.source_field,null]))],excluded_fields:[],instructions:[]};
}

describe("structured model input draft",()=>{
  it("keeps governed scalar enums typed through edit, export and restore",()=>{
    const source=preparation();const field=source.fields.find(item=>item.source_field==="ratio")!;
    field.expected_type="scalar";field.contract.value_scale="category";field.contract.recognized_values=["normal","0","false"];
    for(const [text,value] of [['"normal"',"normal"],["0",0],["false",false],['"false"',"false"]] as const) {
      expect(parseModelInputValue(field,text)).toEqual({value,error:null});
      const row=blankModelInputRow(source);row.ratio=text;
      const saved=prepareModelInputDraft(source,[row]).preparation!;
      expect(saved.data_template[0].ratio).toBe(value);
      expect(restoreModelInputDraft(source,JSON.stringify(saved))[0].ratio).toBe(text);
    }
    for(const text of ["{}","[]","[1]","normal","1e309","1e-400"])expect(parseModelInputValue(field,text).error,text).toBeTruthy();
    expect(parseModelInputValue(field,"")).toEqual({value:null,error:null});
    const html=renderToStaticMarkup(createElement(ModelInputDraftEditor,{preparation:source}));
    expect(html).toContain("文本须加双引号");expect(html).toContain("数字和布尔值保留JSON类型");
  });
  it("keeps unknown values distinct from observed zero and false without scaling inputs",()=>{
    const source=preparation();const original=JSON.stringify(source);const row=blankModelInputRow(source);
    expect(prepareModelInputDraft(source,[row])).toMatchObject({missingIdentity:4,provided:0,errors:[]});
    row.ratio="0";row.flag="false";
    let result=prepareModelInputDraft(source,[row]);
    expect(result.provided).toBe(2);expect(result.preparation?.data_template[0]).toMatchObject({ratio:0,flag:false,name:null});
    row.ratio="0.07";result=prepareModelInputDraft(source,[row]);
    expect(result.preparation?.data_template[0].ratio).toBe(0.07);
    row.ratio="70";expect(prepareModelInputDraft(source,[row]).preparation?.data_template[0].ratio).toBe(70);
    row.ratio="";row.flag="";expect(prepareModelInputDraft(source,[row]).provided).toBe(0);
    expect(JSON.stringify(source)).toBe(original);
  });
  it("rejects ambiguous numeric formats, overflow, underflow and unsafe integers without exporting null as a correction",()=>{
    const number=column("ratio");
    for(const value of ["7%","1,000","¥100","NaN","Infinity","1e309","1e-400","9007199254740993","+7","01"]) {
      expect(parseModelInputValue(number,value).error,value).toBeTruthy();
    }
    for(const [text,value] of [["0",0],["0.07",0.07],["-0.12",-0.12],["1.25",1.25],["1e6",1000000]] as const) expect(parseModelInputValue(number,text)).toEqual({value,error:null});
    const source=preparation();const row=blankModelInputRow(source);row.ratio="7%";
    const result=prepareModelInputDraft(source,[row]);
    expect(result.preparation).toBeNull();expect(result.errors[0].source_field).toBe("ratio");
    expect(row.ratio).toBe("7%");
  });
  it("preserves text and recognized categories while validating booleans and object shape",()=>{
    expect(parseModelInputValue(column("category","string"),"custom-other")).toEqual({value:"custom-other",error:null});
    expect(parseModelInputValue(column("category","string"),"  raw text  ").value).toBe("  raw text  ");
    expect(parseModelInputValue(column("flag","boolean"),"true")).toEqual({value:true,error:null});
    expect(parseModelInputValue(column("flag","boolean"),"0").error).toBeTruthy();
    expect(parseModelInputValue(column("details","object"),'{}')).toEqual({value:{},error:null});
    expect(parseModelInputValue(column("details","object"),'[]').error).toBeTruthy();
    const unknown=column("unknown","configured_bin");unknown.contract.value_scale="unspecified";
    expect(parseModelInputValue(unknown,'"category"').value).toBe("category");
    expect(parseModelInputValue(unknown,'{"bad":1e309}').error).toBeTruthy();
  });
  it("keeps enterprise drafts independent and permits incomplete download without implying import readiness",()=>{
    const source=preparation();const first=blankModelInputRow(source);const second=blankModelInputRow(source);
    Object.assign(first,{counterparty_id:"CP-1",credit_code:"CODE",name:"合成企业",counterparty_type:"supplier",ratio:"0.07",flag:"false"});
    const result=prepareModelInputDraft(source,[first,second]);
    expect(result.missingIdentity).toBe(4);expect(result.preparation).not.toBeNull();
    expect(result.preparation?.data_template[0].flag).toBe(false);expect(result.preparation?.data_template[1].flag).toBeNull();
    expect(prepareModelInputDraft(source,[]).preparation).toBeNull();
    expect(prepareModelInputDraft(source,Array(501).fill(second)).preparation).toBeNull();
  });
  it("renders explicit blank boolean choices and permission-dependent draft handoff",()=>{
    const source=preparation();
    let html=renderToStaticMarkup(createElement(ModelInputDraftEditor,{preparation:source}));
    expect(html).toContain("0和false会保留为已填值");expect(html).toContain("主体必填缺口4项");
    expect(html).toContain('value="" selected="">未提供');expect(html).toContain('value="false">否 / false');
    expect(html).toContain("下载填写后的供数草稿");expect(html).not.toContain("带入客商导入草稿</button>");
    html=renderToStaticMarkup(createElement(ModelInputDraftEditor,{preparation:source,onPrepareImport:()=>{}}));
    expect(html).toMatch(/disabled="">带入客商导入草稿/);expect(html).toContain("识别值：supplier / customer");
    expect(html).toContain("覆盖更新替换完整主数据");
    expect(html).toContain("恢复已保存的供数草稿");expect(html).toContain("核对并预览供数草稿");
    expect(html).not.toContain("恢复此草稿并替换当前编辑</button>");
  });
});

describe("saved model draft restoration",()=>{
  it("rejects changed screening contracts even if the model and mappings are identical",()=>{
    const current=preparation();current.supply_contract_hash="new-screening-contract";
    const saved={...current,supply_contract_hash:"old-screening-contract",data_template:[{ratio:0,flag:false}]};
    expect(()=>restoreModelInputDraft(current,JSON.stringify(saved))).toThrow("字段合同");
    expect(restoreModelInputDraft(current,JSON.stringify({...saved,supply_contract_hash:current.supply_contract_hash}))[0].flag).toBe("false");
  });
  it("roundtrips multiple enterprises, zero, false, null, categories and original numeric units",()=>{
    const current=preparation();const first=blankModelInputRow(current);const second=blankModelInputRow(current);
    Object.assign(first,{counterparty_id:"CP-1",name:"合成企业",counterparty_type:"customer",ratio:"0.07",flag:"false"});
    Object.assign(second,{name:"  第二户  ",ratio:"0",flag:"true"});
    const saved=prepareModelInputDraft(current,[first,second]).preparation!;
    const before=JSON.stringify(current);
    const restored=restoreModelInputDraft(current,JSON.stringify(saved));
    expect(restored).toEqual([first,second]);expect(JSON.stringify(current)).toBe(before);
    const result=prepareModelInputDraft(current,restored);
    expect(result.preparation?.data_template).toEqual(saved.data_template);
    expect(result.missingIdentity).toBe(4);expect(result.provided).toBe(8);
    restored[0].ratio="1234567.89";
    expect(restored[1].ratio).toBe("0");expect(saved.data_template[0].ratio).toBe(0.07);
    expect(restoreModelInputDraft(current,JSON.stringify(prepareModelInputDraft(current,restored).preparation))[0].ratio).toBe("1234567.89");
  });
  it("allows omitted optional values and incomplete identity without inventing inputs",()=>{
    const current=preparation();const saved={...current,data_template:[{ratio:0,flag:false}]};
    expect(restoreModelInputDraft(current,"\uFEFF"+JSON.stringify(saved))).toEqual([{...blankModelInputRow(current),ratio:"0",flag:"false"}]);
    expect(prepareModelInputDraft(current,restoreModelInputDraft(current,JSON.stringify(saved))).missingIdentity).toBe(4);
  });
  it("uses current authoritative fields and ignores forged labels, units, required flags and instructions",()=>{
    const current=preparation();const forged={...current,fields:[{source_field:"ratio",expected_type:"string",contract:{unit:"亿元",label:"伪造字段"}}],instructions:["自动提交"],data_template:[{ratio:0.07,flag:false}]};
    const restored=restoreModelInputDraft(current,JSON.stringify(forged));
    const next=prepareModelInputDraft(current,restored).preparation!;
    expect(next.fields).toEqual(current.fields);expect(next.instructions).not.toContain("自动提交");expect(next.data_template[0].ratio).toBe(0.07);
    const reordered={...forged,field_mapping:Object.fromEntries(Object.entries(current.field_mapping).reverse())};
    expect(restoreModelInputDraft(current,JSON.stringify(reordered))).toEqual(restored);
  });
  it("rejects other models, old versions, absent or changed hashes and contract mismatches",()=>{
    const current=preparation();
    for(const model of [{...current.model,key:"other"},{...current.model,version:"v0"},{...current.model,runtime_config_hash:"new"},{key:"tech",version:"v1"}]) {
      expect(()=>restoreModelInputDraft(current,JSON.stringify({...current,model}))).toThrow("模型版本、运行配置或字段合同");
    }
    for(const input_contract_version of ["v0",undefined]) expect(()=>restoreModelInputDraft(current,JSON.stringify({...current,input_contract_version}))).toThrow("字段合同");
    expect(()=>restoreModelInputDraft(current,'{"records":[]}')).toThrow("不支持普通导入数据");
    expect(()=>restoreModelInputDraft(current,JSON.stringify({...current,schema_version:"decision-model-import-preparation-v99"}))).toThrow("不支持此模型供数模板版本");
  });
  it("rejects added, removed, renamed or redirected mappings and unrecognized record columns",()=>{
    const current=preparation();
    const {ratio,...remaining}=current.field_mapping;
    for(const field_mapping of [{...current.field_mapping,ratio:"financial.other"},remaining,{...remaining,renamed:ratio},{...current.field_mapping,extra:"external.extra"}]) {
      expect(()=>restoreModelInputDraft(current,JSON.stringify({...current,field_mapping,data_template:[{}]}))).toThrow("字段映射与当前模板不一致");
    }
    expect(()=>restoreModelInputDraft(current,JSON.stringify({...current,data_template:[{extra:1}]}))).toThrow("记录列须在映射中声明");
  });
  it("rejects type coercion and ambiguous blank text atomically without mutating existing rows",()=>{
    const current=preparation();const row=blankModelInputRow(current);row.name="现有编辑";const before=JSON.stringify(row);
    for(const record of [{ratio:"0.07"},{flag:"false"},{name:123},{name:""},{name:"  "},{ratio:true},{flag:0}]) {
      expect(()=>restoreModelInputDraft(current,JSON.stringify({...current,data_template:[{ratio:0.07},record]}))).toThrow("第2户");
      expect(JSON.stringify(row)).toBe(before);
    }
  });
  it("checks JSON object kinds, unsafe numbers and raw underflow before values can be lost",()=>{
    const current=preparation();const details=column("details","object");details.target_field="external.details";
    current.fields.push(details);current.field_mapping.details=details.target_field;
    const saved={...current,data_template:[{details:{nested:[0,false,null,"1e-999"]}}]};
    const restored=restoreModelInputDraft(current,JSON.stringify(saved));
    expect(prepareModelInputDraft(current,restored).preparation?.data_template[0].details).toEqual(saved.data_template[0].details);
    expect(()=>restoreModelInputDraft(current,JSON.stringify({...current,data_template:[{details:[]}]}))).toThrow("details");
    for(const literal of ["1e309","9007199254740993","1e-400"]) {
      const raw=JSON.stringify({...current,data_template:[{ratio:"REPLACE"}]}).replace('"REPLACE"',literal);
      expect(()=>restoreModelInputDraft(current,raw)).toThrow(/数值|精度/);
    }
    expect(restoreModelInputDraft(current,JSON.stringify({...current,data_template:[{name:"1e-400"}]}))[0].name).toBe("1e-400");
    expect(()=>restoreModelInputDraft(current," ".repeat(2*1024*1024+1))).toThrow("不能超过2MB");
    expect(()=>restoreModelInputDraft(current,"{" )).toThrow(SyntaxError);
  });
});
