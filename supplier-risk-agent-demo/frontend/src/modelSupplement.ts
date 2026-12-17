import type { ModelImportPreparation } from "./modelImportPreparation";
import type { CounterpartySupplementDraft } from "./types";

export function modelSupplementValues(preparation:ModelImportPreparation):Record<string,unknown> {
  if(preparation.data_template.length!==1) throw new Error("存量补数只支持当前所选单户企业");
  const record=preparation.data_template[0];const values:Record<string,unknown>={};const seen=new Set<string>();
  for(const field of preparation.fields) {
    if(preparation.field_mapping[field.source_field]!==field.target_field || seen.has(field.target_field)) throw new Error("字段映射不一致，请重新生成供数表单");
    seen.add(field.target_field);
    const value=record[field.source_field];
    if(value!==null && value!==undefined) values[field.target_field]=value;
  }
  if(!Object.keys(values).length) throw new Error("请至少填写一项需要补入的真实资料");
  return values;
}

export function downloadSupplementDraft(draft:CounterpartySupplementDraft):void {
  const url=URL.createObjectURL(new Blob([draft.content],{type:"application/json;charset=utf-8"}));
  const anchor=document.createElement("a");anchor.href=url;anchor.download=draft.file_name;
  document.body.appendChild(anchor);anchor.click();anchor.remove();setTimeout(()=>URL.revokeObjectURL(url),0);
}
