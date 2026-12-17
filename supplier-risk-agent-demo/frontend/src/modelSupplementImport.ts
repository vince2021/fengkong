export const SUPPLEMENT_IMPORT_SCHEMA = "counterparty-supplement-import-v1";
export type SupplementImportFile = {
  content:string; tenant_id:string;
  subjects:Array<{counterparty_id:string;row_version:number;profile_hash:string;patch_count:number}>;
};

function object(value:unknown):value is Record<string,unknown> {
  return !!value && typeof value==="object" && !Array.isArray(value);
}
function safePath(value:string):boolean {
  return value.length<=256 && value.split(".").every(part=>/^[A-Za-z_][A-Za-z0-9_]*$/.test(part) && !["__proto__","prototype","constructor"].includes(part));
}

/** Inspect the envelope only. Keep the complete original JSON for server validation. */
export function parseSupplementImport(text:string):SupplementImportFile|null {
  const content=text.replace(/^\uFEFF/,"");
  const doc:unknown=JSON.parse(content);
  if(!object(doc) || !(typeof doc.schema_version==="string" && doc.schema_version.startsWith("counterparty-supplement-import-") || "baselines" in doc || "patches" in doc)) return null;
  if(new TextEncoder().encode(content).length>2*1024*1024) throw new Error("补数文件不能超过2MB");
  if(doc.schema_version!==SUPPLEMENT_IMPORT_SCHEMA) throw new Error("补数文件版本不受支持，请重新生成差异预览");
  if(Object.keys(doc).length!==5 || typeof doc.tenant_id!=="string" || !doc.tenant_id.trim()
    || !Array.isArray(doc.records) || !doc.records.length || doc.records.length>500
    || !object(doc.baselines) || !object(doc.patches)) throw new Error("补数文件须完整保留企业记录、租户、基线和补数字段");
  const ids=new Set<string>();
  const subjects=doc.records.map(row=>{
    if(!object(row) || typeof row.counterparty_id!=="string" || !row.counterparty_id.trim() || ids.has(row.counterparty_id)) throw new Error("补数企业编号无效或重复");
    const id=row.counterparty_id;ids.add(id);
    const baseline=Object.hasOwn(doc.baselines as object,id) ? (doc.baselines as Record<string,unknown>)[id] : null;
    const patch=Object.hasOwn(doc.patches as object,id) ? (doc.patches as Record<string,unknown>)[id] : null;
    if(!object(baseline) || Object.keys(baseline).length!==2 || !Number.isSafeInteger(baseline.row_version) || (baseline.row_version as number)<1
      || typeof baseline.profile_hash!=="string" || !/^[0-9a-f]{64}$/.test(baseline.profile_hash)
      || !object(patch) || !Object.keys(patch).length || Object.keys(patch).length>200 || Object.keys(patch).some(path=>!safePath(path))) throw new Error("补数基线或字段不完整，不能作为普通覆盖更新载入");
    return {counterparty_id:id,row_version:baseline.row_version as number,profile_hash:baseline.profile_hash,patch_count:Object.keys(patch).length};
  });
  if(Object.keys(doc.baselines).length!==ids.size || Object.keys(doc.patches).length!==ids.size) throw new Error("补数记录、基线和补数字段必须逐户对应");
  return {content,tenant_id:doc.tenant_id,subjects};
}
