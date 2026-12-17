import { describe, expect, it } from "vitest";
import { modelSupplementValues } from "./modelSupplement";
import type { ModelImportPreparation } from "./modelImportPreparation";

function preparation(): ModelImportPreparation {
  const targets={counterparty_id:"counterparty_id", ratio:"extensions.tech_enterprise.rd_staff_ratio", flag:"extensions.tech_enterprise.audited_financial_report", unknown:"external.unknown"};
  return {
    schema_version:"decision-model-import-preparation-v1", model:{key:"tech",version:"v1",runtime_config_hash:"hash"}, input_contract_version:"v1",
    fields:Object.entries(targets).map(([source,target])=>({source_field:source,field_path:target,target_field:target,expected_type:"number",required_for_import:false,required_for_scoring:false,
      contract:{contract_version:"v1",label:source,purpose:"评分供数",unit:null,value_scale:"unspecified",recognized_values:[],import_target:target,definition_status:"documented",source_basis:"模型合同",note:""}})),
    field_mapping:targets, data_template:[{counterparty_id:null,ratio:0,flag:false,unknown:null}], excluded_fields:[],instructions:[],
  };
}

describe("model supplementation values",()=>{
  it("maps only provided values and preserves zero, false and the source draft",()=>{
    const draft=preparation();const before=JSON.stringify(draft);
    expect(modelSupplementValues(draft)).toEqual({"extensions.tech_enterprise.rd_staff_ratio":0,"extensions.tech_enterprise.audited_financial_report":false});
    draft.data_template[0].counterparty_id="CP-1";
    expect(modelSupplementValues(draft).counterparty_id).toBe("CP-1");
    draft.data_template[0].counterparty_id=null;
    expect(JSON.stringify(draft)).toBe(before);
  });
  it("refuses multiple subjects, empty inputs and changed or duplicate targets",()=>{
    const draft=preparation();
    expect(()=>modelSupplementValues({...draft,data_template:[]})).toThrow("单户");
    expect(()=>modelSupplementValues({...draft,data_template:[{},{}]})).toThrow("单户");
    expect(()=>modelSupplementValues({...draft,data_template:[{ratio:null}]})).toThrow("至少填写");
    expect(()=>modelSupplementValues({...draft,field_mapping:{...draft.field_mapping,ratio:"financial.other"}})).toThrow("字段映射不一致");
    expect(()=>modelSupplementValues({...draft,fields:[...draft.fields,draft.fields[1]]})).toThrow("字段映射不一致");
  });
});
