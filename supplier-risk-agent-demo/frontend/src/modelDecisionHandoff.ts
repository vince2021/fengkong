import type { Counterparty, DecisionContract, DecisionRequestPayload, RatingTrace } from "./types";

export type ModelDecisionHandoff = {
  tenantId: string; subject: string; counterpartyId: string; requestId: string;
  assets: NonNullable<RatingTrace["asset_resolution"]>;
};

export function createModelDecisionHandoff(tenantId: string, subject: string, counterpartyId: string,
  modelKey: string, trace: RatingTrace, requestId: string): ModelDecisionHandoff {
  const assets = trace.asset_resolution;
  if (!tenantId || !subject || !counterpartyId || !requestId || !trace.ok
    || trace.runtime_context?.tenant_id !== tenantId || !assets?.pipeline
    || assets.model.key !== modelKey || assets.model.version !== trace.runtime_context.model.version
    || assets.resolution_hash !== trace.runtime_context.asset_resolution_hash) {
    throw new Error("当前分析缺少一致的客商与版本上下文，请重新加载分析后准备请求。");
  }
  return { tenantId, subject, counterpartyId, requestId, assets: structuredClone(assets) };
}

function pins(rows: ModelDecisionHandoff["assets"]["rules"]): Record<string, string | number> {
  const entries = new Map<string, string | number>();
  for (const row of rows) {
    if (!row.code || row.version === "" || row.version == null || entries.has(row.code)) {
      throw new Error("分析中的规则版本缺失或重复，请重新分析并核对配置。");
    }
    entries.set(row.code, row.version);
  }
  return Object.fromEntries(entries);
}

/** Prepare only. Never substitute the active/latest version or copy a prior result. */
export function resolveModelDecisionHandoff(source: ModelDecisionHandoff, tenantId: string, subject: string,
  contract: DecisionContract, rows: Counterparty[]): DecisionRequestPayload {
  if (source.tenantId !== tenantId || source.subject !== subject || contract.tenant_id !== tenantId) {
    throw new Error("分析来源与当前租户或身份不一致，请返回模型实验室重新准备。");
  }
  if (!rows.some(row => row.id === source.counterpartyId && row.status !== "archived" && (!row.tenant_id || row.tenant_id === tenantId))) {
    throw new Error("原分析客商已不在当前可用目录，请返回重新选择。");
  }
  const assets = source.assets;
  const model = contract.models.find(row => row.key === assets.model.key);
  const version = model?.versions.find(row => row.version === assets.model.version);
  const pipeline = contract.pipelines.find(row => row.code === assets.pipeline.code
    && String(row.version) === String(assets.pipeline.version));
  if (!version || !pipeline || version.pipeline_code !== pipeline.code
    || version.runtime_config_hash !== assets.model.runtime_config_hash
    || !version.runtime_config_hash || pipeline.config_hash !== assets.pipeline.config_hash) {
    throw new Error("原分析的模型或管线版本已不可用或配置发生变化；不会自动换用最新版本，请返回重新分析。");
  }
  return {
    request_id: source.requestId, counterparty_id: source.counterpartyId, input: null,
    input_evidence: { counterparty_import_batch_id: null, require_quality_evidence: false },
    assets: { model_key: model!.key, model_version: version.version,
      pipeline_code: pipeline.code, pipeline_version: pipeline.version,
      rule_set_versions: pins(assets.rule_sets), rule_versions: pins(assets.rules) },
    metadata: { source_system: "MODEL-LAB", scenario: "enterprise_rating" },
  };
}
