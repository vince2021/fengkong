import type { DecisionInputPreflight } from "./types";

export type SupplementItem = {
  request_id: string;
  counterparty_id: string | null;
  report: DecisionInputPreflight | null;
  error?: {code: string; message: string} | null;
};
export type SupplementRow = {
  tenant: string; request: string; counterparty: string; model: string; modelVersion: string;
  area: string; priority: "执行输入阻断" | "诊断提醒" | "运行阶段检查" | "配置检查" | "无法预检";
  field: string; reference: string; expectedType: string; status: string; purpose: string; action: string;
  fieldLabel?: string; unit?: string; valueScale?: string; recognizedValues?: string;
  importTarget?: string; definitionStatus?: string;
};

const policies: Record<string,string> = {
  required:"补齐或修正后重新预检", configured_missing_bin:"当前使用已配置缺失分箱；核对字段资料和分箱适用性",
  neutral_50_and_completeness_review:"当前按中性50分降级并降低完整度；补充可靠资料后重新预检",
  default_zero:"当前使用默认0；补充真实观察值，不能把默认值当作已提供",
  engine_default_not_observed:"当前使用引擎默认值；补充真实观察值后重新预检",
  transaction_indicators_unavailable:"检查交易资料完整性标记和交易指标的适用条件",
};

export function buildSupplementRows(items: SupplementItem[], tenant: string): SupplementRow[] {
  const rows: SupplementRow[] = [];
  for (const item of items) {
    const report = item.report;
    const base = {tenant,request:item.request_id,counterparty:item.counterparty_id ?? "",model:report?.assets?.model?.key ?? "",modelVersion:String(report?.assets?.model?.version ?? "")};
    const add = (row: Omit<SupplementRow,keyof typeof base>) => rows.push({...base,...row});
    if (item.error || !report) {
      add({area:"请求预检",priority:"无法预检",field:"",reference:item.error?.code ?? "REPORT_UNAVAILABLE",expectedType:"",status:item.error?.message ?? "缺少逐笔预检报告",purpose:"先恢复可检查的请求和客商输入",action:"检查客商归属、状态、输入及资产目录后重新预检；本项无法列全字段缺口"});
      continue;
    }
    for (const field of report.readiness.fields) {
      if (field.status === "available") continue;
      const contract = field.field_contract;
      add({area:"模型评分",priority:field.blocking ? "执行输入阻断" : "诊断提醒",field:field.field_path,reference:field.indicator_code ?? report.readiness.model_kind,expectedType:field.expected_type,status:field.status,purpose:contract?.purpose ?? (field.status === "unavailable" ? "判断当前模型是否使用该交易/评分字段" : "支持该版本模型的评分输入与完整度判断"),action:policies[field.missing_policy] ?? `核对缺失策略 ${field.missing_policy} 后补齐/修正并重新预检`,fieldLabel:contract?.label,unit:contract?.unit ?? "未声明 / 不适用",valueScale:contract?.note ?? "此证据未提供口径，按该版本模型与客户合同确认",recognizedValues:contract?.recognized_values.join(" / ") ?? "",importTarget:contract?.import_target ?? "未声明，需确认来源映射",definitionStatus:contract ? contract.definition_status === "documented" ? "已有模型定义，仍需核对客户合同" : "待客户与模型团队确认" : "此证据未提供合同"});
    }
    const quality = report.quality_gate;
    if (!quality.ready || quality.evidence?.status !== "verified") {
      add({area:"来源证据",priority:quality.ready ? "诊断提醒" : "执行输入阻断",field:"input_evidence.counterparty_import_batch_id",reference:quality.error?.code ?? quality.evidence?.reason ?? "SOURCE_UNVERIFIED",expectedType:"已提交且通过合同门禁的导入批次",status:quality.ready ? "来源未验证（观察模式）" : "来源门禁阻断",purpose:"绑定客商主体、当前画像与通过质量门禁的导入来源",action:quality.ready ? "当前观察模式可继续；需要来源保证时先按字段合同导入并提交一致画像" : "检查批次归属、提交状态、质量报告及画像一致性；修正后重新预检"});
    }
    for (const condition of report.rule_readiness?.conditions ?? []) {
      if (condition.status === "inputs_available") continue;
      const reference = `${condition.rule_set_code}/${condition.rule_code}/阶段${condition.stage_index+1}`;
      if (["expression_invalid","definition_missing"].includes(condition.status)) {
        add({area:"规则依赖",priority:"配置检查",field:"",reference,expectedType:"",status:condition.status,purpose:condition.label ?? "规则定义及表达式可用性",action:"由模型/规则管理员检查定义、表达式与固定版本，再重新预检；本区不新增业务阻断"});
      }
      for (const dependency of condition.dependencies) {
        if (dependency.status === "available") continue;
        const runtime = dependency.source === "runtime";
        add({area:"规则依赖",priority:runtime ? "运行阶段检查" : dependency.source === "config" ? "配置检查" : "诊断提醒",field:dependency.field_paths.join(" / ") || dependency.input_name,reference,expectedType:"以规则定义与来源合同为准",status:dependency.status,purpose:condition.label ?? "提供规则条件所依赖的输入",action:runtime ? "检查前置阶段与产出顺序；派生量须运行时核验，不能用补数伪造" : dependency.source === "config" ? "检查运行配置与参数，重新预检；本区不新增业务阻断" : "检查缺失、类型或扁平名称冲突，按字段口径补齐后重新预检；本区不新增业务阻断"});
      }
    }
    const screening = report.screening_readiness;
    if (screening?.status === "evidence_incomplete") {
      add({area:"风险筛查",priority:"配置检查",field:"",reference:"SCREENING_EVIDENCE_INCOMPLETE",expectedType:"",status:screening.status,purpose:"确保当前筛查指标可诊断",action:"检查筛查阶段、冻结指标定义和版本，再重新预检"});
    }
    for (const indicator of screening?.indicators ?? []) {
      if (indicator.evaluation_status === "evaluated") continue;
      const correction = indicator.error_code === "INDICATOR_INPUT_TYPE_INVALID"
        ? "按字段合同修正原始类型：数值使用JSON数字、布尔使用true/false，次数型联合指标保留真实次数；字符串和对象不会自动转换为风险信号"
        : "检查输入或表达式依赖及分箱";
      add({area:"风险筛查",priority:"诊断提醒",field:[...new Set(indicator.missing_inputs)].join(" / ") || indicator.field_path,reference:`${indicator.indicator_code}@${indicator.version}`,expectedType:"以指标定义、分箱及来源合同为准",status:indicator.error_code ?? indicator.evaluation_status,purpose:indicator.name,action:`${correction}；当前按missing_score=${indicator.missing_score}降级，补齐后重新预检；不新增业务阻断`});
    }
  }
  return rows;
}

function csvCell(value: string): string {
  // Spreadsheet text cells must not execute user-controlled identifiers or labels.
  const safe = /^[\s\uFEFF]*[=+\-@]/u.test(value) || /^[\t\r\n]/u.test(value) ? `'${value}` : value;
  return `"${safe.replaceAll('"','""')}"`;
}

export function supplementChecklistCsv(rows: SupplementRow[]): string {
  const headers = ["租户","请求号","客商编号","模型","模型版本","用途分区","处理类型","字段或依赖名","指标/规则引用","预期类型/口径","诊断状态","业务用途","处理建议","中文字段名","单位","填写口径","识别值","导入映射目标","口径确认状态","清单边界"];
  const body = rows.map((row) => [row.tenant,row.request,row.counterparty,row.model,row.modelVersion,row.area,row.priority,row.field,row.reference,row.expectedType,row.status,row.purpose,row.action,row.fieldLabel ?? "",row.unit ?? "以定义与合同为准",row.valueScale ?? "以定义与合同为准",row.recognizedValues ?? "",row.importTarget ?? "需确认来源映射",row.definitionStatus ?? "以定义与合同为准","基于当前只读预检；需重新预检；不含原始值、不代表授信批准，字段业务口径需按客户合同确认；JSON保留类型，CSV叶子不自动转数值/布尔"]);
  return "\uFEFF"+[headers,...body].map((line) => line.map(csvCell).join(",")).join("\r\n")+"\r\n";
}

export function downloadSupplementChecklist(rows: SupplementRow[], key: string): void {
  const url = URL.createObjectURL(new Blob([supplementChecklistCsv(rows)],{type:"text/csv;charset=utf-8"}));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `decision-supplement-${key.replace(/[^A-Za-z0-9_.-]/g,"_").slice(0,80) || "preflight"}.csv`;
  document.body.appendChild(anchor); anchor.click(); anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url),0);
}
