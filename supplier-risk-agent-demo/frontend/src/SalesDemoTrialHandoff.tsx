import { useState } from "react";
import { api } from "./api";
import { useSalesDemoResource } from "./useSalesDemoResource";
import { ratingModelChoices, salesDemoTrialTarget } from "./salesDemoTrialTarget";
import type { Counterparty } from "./types";

export default function SalesDemoTrialHandoff({ tenantId, rows, onOpenAnalysis }: {
  tenantId: string;
  rows: Counterparty[];
  onOpenAnalysis?: (counterpartyId: string, modelKey: string) => void;
}) {
  const [counterpartyId, setCounterpartyId] = useState("");
  const [modelKey, setModelKey] = useState("");
  const models = useSalesDemoResource(Boolean(onOpenAnalysis), api.ratingModelCatalog);
  const available = rows.filter((row) => row.status !== "archived" && (!row.tenant_id || row.tenant_id === tenantId));
  const choices = ratingModelChoices(models.data, tenantId);
  const mismatch = models.status === "ready" && models.data?.tenant_id !== tenantId;
  const unavailable = models.data?.tenant_id === tenantId ? models.data.items.filter((item) => !item.analysis_available) : [];
  const target = salesDemoTrialTarget(tenantId, rows, choices, counterpartyId, modelKey);
  return <section className="sales-trial-handoff" aria-label="使用当前客商验证">
    <header><span>TRY YOUR WORKSPACE</span><h3>使用当前客商验证</h3></header>
    <p>上方是固定演示。请主动选择当前租户的客商与可见模型，重新读取现有资料和运行版本并生成分析；资料缺失或版本不可用时，仍由现有检查阻断。</p>
    <p>这里只带入客商和模型选择，不复制演示资料、评分、额度或账期，不创建申请或批准授信。分析后可按现有入口补充资料，再准备决策请求及授信申请。</p>
    {!onOpenAnalysis ? <p>当前身份缺少客商查看、模型查看、评级查看或指标数据查看权限，请由具备这些权限的人员验证实际客商。</p> : <>
      <div className="sales-trial-fields">
        <label>当前客商<select aria-label="试点验证客商" value={counterpartyId} onChange={(event) => setCounterpartyId(event.target.value)}><option value="">请选择客商</option>{available.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</select></label>
        <label>验证模型<select aria-label="试点验证模型" value={modelKey} disabled={models.status !== "ready" || mismatch} onChange={(event) => setModelKey(event.target.value)}><option value="">请选择模型</option>{choices.map((model) => <option key={model.key} value={model.key}>{model.name} · {model.version}</option>)}</select></label>
        <button type="button" disabled={!target} onClick={() => { if (target) onOpenAnalysis(target.counterpartyId, target.modelKey); }}>进入所选客商的模型分析</button>
      </div>
      {!available.length && <p role="status">当前工作区没有可用客商。请先在客商中心登记或导入经过核对的企业资料。</p>}
      {models.status === "loading" && <p role="status">正在读取当前可见模型…</p>}
      {(models.status === "error" || mismatch) && <div role="status"><p>模型目录暂时无法读取，不能进入验证。其他演示内容仍可查看。</p><button type="button" onClick={models.retry}>重试验证模型目录</button></div>}
      {models.status === "ready" && !mismatch && !choices.length && <p role="status">当前没有可见模型，请联系模型管理员核对发布状态。</p>}
      <p>分析目录按当前租户模型、评分卡、管线及规则依赖解析；这里只检查资产可解析性，尚未检查所选客商资料，不代表已经通过评级或发布验收。</p>
      {unavailable.length > 0 && <details><summary>{unavailable.length} 项模型当前不可用于分析</summary>{unavailable.map((item) => <p key={item.key}>{item.name} · {item.reason_code}。请联系模型管理员核对授权、固定版本或依赖发布状态。</p>)}</details>}
      {models.data?.tenant_id === tenantId && models.data.items.some((item) => item.status === "degraded") && <p>部分模型使用旧评分路径降级分析；完整决策资产及后续办理资格仍须重新检查。</p>}
    </>}
  </section>;
}
