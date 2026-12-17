import type { CounterpartySupplementDraft, DecisionInputPreflight, DecisionModelInputContract } from "./types";

export const MODEL_IMPORT_PREPARATION_SCHEMA = "decision-model-import-preparation-v1";
const MAX_COLUMNS = 200;
const masterTargets = new Set([
  "counterparty_id", "credit_code", "name", "counterparty_type", "industry", "cooperation_status",
  "is_key_counterparty", "requested_limit", "current_limit", "current_payment_term_days",
  "current_rating", "current_segment", "external", "internal", "financial", "extensions",
]);

export type ModelImportColumn = {
  source_field: string; field_path: string; target_field: string; expected_type: string;
  required_for_scoring: boolean; required_for_import: boolean; contract: DecisionModelInputContract;
  scopes?: Array<"scoring"|"screening">;
};
export type ModelImportPreparation = {
  schema_version: typeof MODEL_IMPORT_PREPARATION_SCHEMA;
  model: { key: string; version: string; runtime_config_hash: string };
  input_contract_version: string; fields: ModelImportColumn[];
  field_mapping: Record<string,string>; data_template: Record<string,unknown>[];
  excluded_fields: Array<{ field_path: string; reason: string }>;
  instructions: string[];
  supply_contract_hash?:string;
};
export type ModelImportDraft = { tenant_id: string; preparation: ModelImportPreparation; supplement?:CounterpartySupplementDraft };

function safeTarget(path: string): boolean {
  const parts = path.split(".");
  return path.length <= 256 && parts.every(part => /^[A-Za-z_][A-Za-z0-9_]*$/.test(part)
    && !["__proto__", "prototype", "constructor"].includes(part))
    && (masterTargets.has(path) || parts.length > 1 && ["external","internal","financial","extensions"].includes(parts[0]));
}

function overlaps(left: string, right: string): boolean {
  return left === right || left.startsWith(`${right}.`) || right.startsWith(`${left}.`);
}

export function buildModelImportPreparation(report: DecisionInputPreflight): ModelImportPreparation {
  if (report.readiness.input_contract_version !== "decision-model-input-contract-v1"
    || report.readiness.fields.some(field => !field.field_contract || field.field_contract.contract_version !== report.readiness.input_contract_version)) {
    throw new Error("当前预检缺少完整字段口径，请重新预检后生成模板");
  }
  const columns: ModelImportColumn[] = [];
  const excluded: ModelImportPreparation["excluded_fields"] = [];
  // Import identity is required even when a field is not consumed by scoring.
  const identity = [
    ["counterparty_id","客商编号"], ["credit_code","统一社会信用代码"],
    ["name","企业名称"], ["counterparty_type","客商类型"],
  ];
  for (const [target,label] of identity) {
    const field = report.readiness.fields.find(item => item.field_path === (target === "counterparty_id" ? "id" : target));
    columns.push({source_field:target,field_path:field?.field_path ?? target,target_field:target,
      expected_type:"string",required_for_scoring:field?.required ?? false,required_for_import:true,
      contract:field?.field_contract ?? {contract_version:report.readiness.input_contract_version,label,
        purpose:"客商原子导入必填主体标识",unit:null,value_scale:"text",recognized_values:[],
        import_target:target,definition_status:"documented",source_basis:"客商导入标准合同",note:"填写经过核验的真实主体资料，空白值不能通过导入"}});
  }
  const fields = report.supply_contract?.fields ?? report.readiness.fields;
  for (const field of fields) {
    if ("exclusion_reason" in field && field.exclusion_reason) {
      excluded.push({field_path:field.field_path,reason:field.exclusion_reason});
      continue;
    }
    const contract = field.field_contract;
    if (!contract) {
      excluded.push({field_path:field.field_path,reason:"未声明输入合同，须先明确来源、单位和映射"});
      continue;
    }
    const target = contract.import_target;
    if (!target || !safeTarget(target)) {
      excluded.push({field_path:field.field_path,reason:"未声明可用导入目标，须确认来源或派生方式"});
      continue;
    }
    if (columns.some(column => column.target_field === target)) continue;
    // An object container is constructed by leaf mappings; mapping both would overwrite it.
    if (field.expected_type === "object" && fields.some(child => child.field_contract?.import_target?.startsWith(`${target}.`))) {
      continue;
    }
    if (fields.some(other => other !== field && other.expected_type !== "object"
      && other.field_contract?.import_target && other.field_contract.import_target !== target
      && overlaps(target,other.field_contract.import_target))) {
      excluded.push({field_path:field.field_path,reason:"导入路径存在父子冲突，须由数据团队明确映射"});
      continue;
    }
    if (columns.some(column => overlaps(column.target_field,target))) {
      excluded.push({field_path:field.field_path,reason:"与主体字段的导入路径冲突，须确认映射"});
      continue;
    }
    if (columns.length === MAX_COLUMNS) {
      excluded.push({field_path:field.field_path,reason:"超过现有导入200列上限，请拆分或确认字段范围"});
      continue;
    }
    // Ordinals remain readable with the adjacent dictionary and cannot collide with path syntax.
    columns.push({source_field:`input_${String(columns.length+1).padStart(3,"0")}`,field_path:field.field_path,
      target_field:target,expected_type:contract.input_type ?? field.expected_type,required_for_scoring:field.required,
      required_for_import:false,contract,scopes:"scopes" in field ? field.scopes : ["scoring"]});
  }
  return {
    schema_version:MODEL_IMPORT_PREPARATION_SCHEMA,
    model:{key:report.assets.model.key,version:String(report.assets.model.version),runtime_config_hash:report.readiness.runtime_config_hash},
    input_contract_version:report.readiness.input_contract_version,
    ...(report.supply_contract ? {supply_contract_hash:report.supply_contract.contract_hash} : {}),
    fields:columns,field_mapping:Object.fromEntries(columns.map(column => [column.source_field,column.target_field])),
    data_template:[Object.fromEntries(columns.map(column => [column.source_field,null]))],excluded_fields:excluded,
    instructions:[
      "这是供数准备模板，不是可执行数据。只编辑data_template记录；fields说明各来源列用途及口径。",
      "全部值初始为null，不带入当前客商原值，也不生成默认0、false、金额或比例。",
      "按fields口径填入真实JSON数值、布尔值和文本；未提供的可选列可删除。不得将未知填成0或false。",
      "在客商中心选择此JSON文件，将记录和field_mapping载入导入草稿；不会自动保存映射、预检或提交。",
      report.supply_contract ? "包含可映射的评分输入、已声明原始资料合同的直接筛查输入及主体字段；scopes区分用途。冲突字段不生成映射；规则、派生量和来源证据另行核对。" : "仅包含可映射的评分输入与导入主体字段；规则、筛查、来源证据及额度/账期其他资料另行核对。",
      "模型版本和说明仅作供数参考，不是目录授权或来源凭证；正式决策仍需选择当前授权资产并重新预检。",
      "覆盖更新会替换完整主数据；补数必须保留客户已有资料，默认拒绝重复，不能把空白模板当作局部更新。",
    ],
  };
}

function object(value: unknown): value is Record<string,unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

/** Decode preparation files only. Ordinary JSON remains on the existing import path. */
export function parseModelImportPreparation(text: string): Pick<ModelImportPreparation,"model"|"field_mapping"|"data_template"> | null {
  const doc: unknown = JSON.parse(text.replace(/^\uFEFF/,""));
  if (!object(doc) || typeof doc.schema_version !== "string" || !doc.schema_version.startsWith("decision-model-import-preparation-")) return null;
  if (doc.schema_version !== MODEL_IMPORT_PREPARATION_SCHEMA) throw new Error("不支持此模型供数模板版本，请重新下载");
  if (!object(doc.model) || typeof doc.model.key !== "string" || !doc.model.key.trim() || doc.model.key.length > 128
    || typeof doc.model.version !== "string" || !doc.model.version.trim() || doc.model.version.length > 128) {
    throw new Error("模型供数模板缺少有效模型版本说明");
  }
  if (!object(doc.field_mapping) || !Object.keys(doc.field_mapping).length || Object.keys(doc.field_mapping).length > MAX_COLUMNS) {
    throw new Error("模型供数模板须提供1至200列映射");
  }
  const entries = Object.entries(doc.field_mapping);
  for (const [source,target] of entries) {
    if (!/^[A-Za-z_][A-Za-z0-9_]{0,127}$/.test(source) || ["__proto__","prototype","constructor"].includes(source)
      || typeof target !== "string" || !safeTarget(target)) throw new Error("模型供数模板包含不支持的来源列或导入目标");
  }
  const targets = entries.map(([,target]) => target as string);
  if (targets.some((target,index) => targets.slice(0,index).some(previous => overlaps(previous,target)))) {
    throw new Error("模型供数模板存在重复或父子冲突映射");
  }
  if (!["counterparty_id","credit_code","name","counterparty_type"].every(target => targets.includes(target))) {
    throw new Error("模型供数模板缺少导入主体字段映射");
  }
  if (!Array.isArray(doc.data_template) || !doc.data_template.length || doc.data_template.length > 500
    || doc.data_template.some(row => !object(row) || Object.keys(row).some(key => !Object.hasOwn(doc.field_mapping as object,key)))) {
    throw new Error("模型供数模板须包含1至500条记录，且记录列须在映射中声明");
  }
  return {model:{key:doc.model.key,version:doc.model.version,runtime_config_hash:typeof doc.model.runtime_config_hash === "string" ? doc.model.runtime_config_hash : ""},
    field_mapping:Object.fromEntries(entries) as Record<string,string>,data_template:doc.data_template as Record<string,unknown>[]};
}

export function downloadModelImportPreparation(preparation: ModelImportPreparation, variant: "blank" | "draft" = "blank"): void {
  const url = URL.createObjectURL(new Blob([JSON.stringify(preparation,null,2)+"\n"],{type:"application/json;charset=utf-8"}));
  const anchor = document.createElement("a");
  anchor.href=url;
  anchor.download=`model-import-${preparation.model.key.replace(/[^A-Za-z0-9_.-]/g,"_").slice(0,64)}${variant === "draft" ? "-draft" : ""}.json`;
  document.body.appendChild(anchor); anchor.click(); anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url),0);
}
