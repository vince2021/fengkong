import { parseModelImportPreparation, type ModelImportColumn, type ModelImportPreparation } from "./modelImportPreparation";

export type ModelInputDraftRow = Record<string,string>;
export type ModelInputKind = "number" | "boolean" | "string" | "object" | "json" | "scalar";
export const MODEL_INPUT_DRAFT_MAX_BYTES = 2 * 1024 * 1024;

export function modelInputKind(column: ModelImportColumn): ModelInputKind {
  if (["number","numeric","integer"].includes(column.expected_type)) return "number";
  if (column.expected_type === "boolean") return "boolean";
  if (column.expected_type === "object") return "object";
  if (column.expected_type === "scalar") return "scalar";
  if (["string","categorical"].includes(column.expected_type)) return "string";
  if (column.contract.value_scale === "boolean") return "boolean";
  if (column.contract.value_scale === "category" || column.contract.value_scale === "text") return "string";
  if (["absolute","fraction","percent_points","multiple"].includes(column.contract.value_scale)) return "number";
  return "json";
}

export function blankModelInputRow(preparation: ModelImportPreparation): ModelInputDraftRow {
  return Object.fromEntries(preparation.fields.map(field => [field.source_field,""]));
}

function checkNumbers(value: unknown): void {
  if (typeof value === "number" && (!Number.isFinite(value) || Number.isInteger(value) && !Number.isSafeInteger(value))) {
    throw new Error("数值超出可精确处理范围，请按字段合同确认单位和供数方式");
  }
  if (value && typeof value === "object") Object.values(value).forEach(checkNumbers);
}

/** Form typing only; scoring bins, identity validity and quality remain server checks. */
export function parseModelInputValue(column: ModelImportColumn, text: string): { value:unknown; error:string|null } {
  const trimmed=text.trim();
  if (!trimmed) return {value:null,error:null};
  try {
    const kind=modelInputKind(column);
    if (kind === "string") return {value:text,error:null};
    if (kind === "boolean") {
      if (trimmed !== "true" && trimmed !== "false") throw new Error("请选择true或false，未提供请保持空白");
      return {value:trimmed === "true",error:null};
    }
    if (kind === "number") {
      if (!/^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$/.test(trimmed)) throw new Error("请输入原口径数值，不带百分号、千分位或币种符号");
      const value=Number(trimmed);
      checkNumbers(value);
      if (value === 0 && /[1-9]/.test(trimmed.split(/[eE]/)[0])) throw new Error("数值过小无法保留，请确认供数精度");
      return {value,error:null};
    }
    const value:unknown=JSON.parse(trimmed);
    checkNumbers(value);
    if (kind === "scalar" && value !== null && !["string","number","boolean"].includes(typeof value)) throw new Error("离散枚举仅接受JSON文本、有限数值或布尔值，不接受对象或列表");
    if (kind === "scalar" && typeof value === "number" && value === 0 && /[1-9]/.test(trimmed.split(/[eE]/)[0])) throw new Error("数值过小无法保留，请确认供数精度");
    if (kind === "object" && (!value || typeof value !== "object" || Array.isArray(value))) throw new Error("请提供JSON对象；未提供请保持空白");
    return {value,error:null};
  } catch(error) {
    return {value:null,error:error instanceof SyntaxError ? "请输入有效JSON值；未提供请保持空白" : error instanceof Error ? error.message : "输入格式无效"};
  }
}

export function prepareModelInputDraft(preparation: ModelImportPreparation, rows: ModelInputDraftRow[]) {
  const errors:Array<{row:number;source_field:string;message:string}>=[];
  let missingIdentity=0;
  let provided=0;
  const records=rows.map((row,index) => Object.fromEntries(preparation.fields.map(field => {
    const result=parseModelInputValue(field,row[field.source_field] ?? "");
    if (result.error) errors.push({row:index,source_field:field.source_field,message:result.error});
    else if (result.value !== null) provided++;
    if (field.required_for_import && (result.value === null || result.error)) missingIdentity++;
    return [field.source_field,result.value];
  })));
  if (!rows.length || rows.length > 500) errors.push({row:0,source_field:"",message:"供数草稿须包含1至500条企业记录"});
  return {errors,missingIdentity,provided,preparation:errors.length ? null : {
    ...preparation,data_template:records,
    instructions:[...preparation.instructions,"此文件为用户填写后的供数草稿；已填值由填写人提供，null仍表示未提供。尚未完成导入、来源验证或模型执行。"],
  }};
}

function sameValue(left: unknown, right: unknown): boolean {
  if (Object.is(left,right)) return true;
  if (!left || !right || typeof left !== "object" || typeof right !== "object" || Array.isArray(left) !== Array.isArray(right)) return false;
  const a=Object.entries(left);const b=Object.entries(right);
  return a.length===b.length && a.every(([key,value])=>Object.hasOwn(right,key) && sameValue(value,(right as Record<string,unknown>)[key]));
}

/** Restore values only. The current preflight owns every field definition and unit. */
export function restoreModelInputDraft(preparation: ModelImportPreparation, text: string): ModelInputDraftRow[] {
  if (new TextEncoder().encode(text).length > MODEL_INPUT_DRAFT_MAX_BYTES) throw new Error("草稿文件不能超过2MB，请拆分企业记录");
  const decoded=parseModelImportPreparation(text);
  if (!decoded) throw new Error("请选择已下载的模型供数JSON草稿，不支持普通导入数据");
  const doc=JSON.parse(text.replace(/^\uFEFF/,""));
  if (decoded.model.key !== preparation.model.key || decoded.model.version !== preparation.model.version
    || !decoded.model.runtime_config_hash || decoded.model.runtime_config_hash !== preparation.model.runtime_config_hash
    || doc.input_contract_version !== preparation.input_contract_version
    || preparation.supply_contract_hash && doc.supply_contract_hash !== preparation.supply_contract_hash) {
    throw new Error("草稿的模型版本、运行配置或字段合同与当前预检不一致，请按当前模板重新核对供数资料");
  }
  const mapping=Object.entries(preparation.field_mapping);
  if (mapping.length !== Object.keys(decoded.field_mapping).length
    || mapping.some(([source,target])=>decoded.field_mapping[source] !== target)) {
    throw new Error("草稿字段映射与当前模板不一致，不能直接恢复；请按当前模板核对来源列和导入目标");
  }
  // JSON.parse can turn an underflowing literal into zero before type checks run.
  // Skip quoted strings so text such as credit codes and notes is never coerced.
  for (const token of text.matchAll(/"(?:[^"\\]|\\.)*"|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/g)) {
    if (token[0].startsWith('"')) continue;
    const value=Number(token[0]);checkNumbers(value);
    if (value === 0 && /[1-9]/.test(token[0].split(/[eE]/)[0])) throw new Error("草稿含过小数值，无法保留原精度，请确认供数方式");
  }
  return decoded.data_template.map((record,index)=>Object.fromEntries(preparation.fields.map(field=>{
    const value=record[field.source_field];
    if (value == null) return [field.source_field,""];
    const kind=modelInputKind(field);
    const textValue=typeof value === "number" && Object.is(value,-0) ? "-0"
      : kind === "string" ? typeof value === "string" ? value : ""
      : kind === "number" || kind === "boolean" ? String(value) : JSON.stringify(value);
    const parsed=parseModelInputValue(field,textValue);
    if (parsed.error || !sameValue(parsed.value,value)) {
      throw new Error(`第${index+1}户「${field.contract.label}」不能按当前类型恢复：${parsed.error ?? "值类型不一致或空白文本无法区分未提供；不自动转换"}`);
    }
    return [field.source_field,textValue];
  })));
}
