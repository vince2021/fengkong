import type { DecisionContract, DecisionRequestPayload, DecisionScenario } from "./types";

/** Select only a pipeline declared by the chosen authorized model version. */
export function modelPreparationAssets(contract:DecisionContract, modelKey:string, modelVersion:string, pipelineVersion?:string) {
  const model=contract.models.find(item=>item.key===modelKey);
  const version=model?.versions.find(item=>item.version===modelVersion);
  const pipelines=contract.pipelines.filter(item=>!!version?.pipeline_code && item.code===version.pipeline_code);
  const pipeline=pipelineVersion !== undefined ? pipelines.find(item=>String(item.version)===pipelineVersion)
    : pipelines.find(item=>item.is_active) ?? pipelines[0];
  return {model,version,pipelines,pipeline};
}

export function counterpartyPreparationRequest(contract:DecisionContract, counterpartyId:string, modelKey:string, modelVersion:string, pipelineVersion:string, scenario:DecisionScenario, requestId:string):DecisionRequestPayload {
  const {model,version,pipeline}=modelPreparationAssets(contract,modelKey,modelVersion,pipelineVersion);
  if (!counterpartyId.trim()) throw new Error("请先选择当前租户客商");
  if (!model || !version || !pipeline) throw new Error("当前模型版本缺少可用的授权管线，请刷新目录或联系模型管理员");
  return {
    request_id:requestId,counterparty_id:counterpartyId,input:null,
    input_evidence:{counterparty_import_batch_id:null,require_quality_evidence:false},
    assets:{model_key:model.key,model_version:version.version,pipeline_code:pipeline.code,pipeline_version:String(pipeline.version),rule_set_versions:{},rule_versions:{}},
    metadata:{source_system:"COUNTERPARTY-MODEL-PREPARATION",scenario},
  };
}
