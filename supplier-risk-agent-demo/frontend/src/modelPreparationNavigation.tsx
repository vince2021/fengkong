import { modelPreparationAssets } from "./counterpartyModelPreparation";
import type { Counterparty, DecisionContract } from "./types";

export type ModelPreparationFocus = {
  tenantId: string;
  subject: string;
  counterpartyId: string;
  modelKey: string;
  requestId: string;
};

export type ModelAnalysisFocus = {
  modelKey: string;
  counterpartyId?: string;
  section?: "analysis" | "governance";
  requestId: number;
};

export function preparationFocusInScope(focus: ModelPreparationFocus | null | undefined, tenantId: string, subject: string): focus is ModelPreparationFocus {
  return Boolean(focus && focus.tenantId === tenantId && focus.subject === subject
    && focus.counterpartyId && focus.modelKey && focus.requestId);
}

/** Read the current authorized directory; never carry an old execution baseline. */
export function resolvePreparationFocus(focus: ModelPreparationFocus, tenantId: string, rows: Counterparty[], contract: DecisionContract) {
  if (focus.tenantId !== tenantId || contract.tenant_id !== tenantId) {
    throw new Error("资料定位租户与当前目录不一致，请返回实验室重新打开");
  }
  const counterparty = rows.find(row => row.id === focus.counterpartyId && row.status !== "archived"
    && (!row.tenant_id || row.tenant_id === tenantId));
  if (!counterparty) throw new Error("原客商已不可用或不在当前数据范围，请返回实验室重新选择");
  const model = contract.models.find(row => row.key === focus.modelKey);
  const version = model?.versions.find(row => row.version === model.active_version);
  if (!model || !version) throw new Error("原模型当前授权版本不可用，请刷新目录或返回实验室重新选择");
  const assets = modelPreparationAssets(contract, model.key, version.version);
  if (!assets.pipeline) throw new Error("原模型当前版本缺少可用的配套管线，请联系模型管理员");
  return { counterpartyId: counterparty.id, modelKey: model.key, modelVersion: version.version,
    pipelineVersion: String(assets.pipeline.version) };
}

export function ModelPreparationAction({onOpen}: {onOpen?: () => void}) {
  if (!onOpen) return null;
  return <div className="model-preparation-action">
    <button className="secondary" type="button" onClick={onOpen}>检查与准备此客商的模型资料</button>
    <p>将带入当前客商和模型，按最新授权目录重新检查。资料检查与本页评级入口分别计算，已核验证据及历史基线需回到本页重新确认。</p>
  </div>;
}
