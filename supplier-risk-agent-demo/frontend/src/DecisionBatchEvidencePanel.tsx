import DecisionInputReadinessPanel from "./DecisionInputReadinessPanel";
import DecisionOutcomeSummary from "./DecisionOutcomeSummary";
import DecisionExplanationPanel from "./DecisionExplanationPanel";
import DecisionRuleExecutionPanel from "./DecisionRuleExecutionPanel";
import DecisionScreeningReadinessPanel from "./DecisionScreeningReadinessPanel";
import DecisionScreeningSnapshotPanel from "./DecisionScreeningSnapshotPanel";
import type { DecisionJobItemEvidence } from "./types";

export default function DecisionBatchEvidencePanel({ evidence, onClose }: { evidence: DecisionJobItemEvidence; onClose: () => void }) {
  const { binding, execution } = evidence;
  const quality = execution.trace.input.quality_evidence;
  return <section className="sandbox-batch-evidence" aria-label="批次成功项冻结证据">
    <header className="sandbox-panel-head"><div><span>FROZEN ITEM EVIDENCE</span><h2>第{binding.item_index + 1}笔 · {execution.request_id}</h2><p>批次与单笔存储内容已核对 · 只读查看</p></div><button type="button" onClick={onClose}>关闭详情</button></header>
    <p>{binding.execution_origin === "reused_idempotent_execution" ? "本项命中历史幂等结果，展示首次执行的资产与策略；本批次未重新计算此项。" : "本项按入队冻结资产执行，展示当时输入诊断、策略与结果。"}</p>
    <DecisionOutcomeSummary decision={execution.decision} batch />
    <DecisionExplanationPanel execution={execution} />
    <p>模型 {execution.assets.model.key} · {execution.assets.model.version}；管线 {execution.assets.pipeline.code} · v{execution.assets.pipeline.version}</p>
    <p>{quality?.status === "verified" ? "执行时输入质量已验证" : "执行时输入质量未验证或历史证据缺失"}。评级与建议额度不等同于授信审批通过。</p>
    {quality?.enforcement_policy && <p>冻结门禁 v{quality.enforcement_policy.policy_version} · {quality.enforcement_policy.effective_mode === "required" ? "强制证据" : "观察模式"}</p>}
    {execution.trace.input.model_readiness ? <DecisionInputReadinessPanel readiness={execution.trace.input.model_readiness} frozen /> : <p>历史结果未提供模型输入诊断，不补造就绪结论。</p>}
    <DecisionScreeningSnapshotPanel assets={execution.assets} />
    {execution.trace.input.screening_readiness ? <DecisionScreeningReadinessPanel evidence={execution.trace.input.screening_readiness} frozen /> : <p>历史结果未提供筛查输入诊断。</p>}
    <DecisionRuleExecutionPanel stages={execution.trace.pipeline.stages} />
    <details><summary>查看执行Trace与完整响应</summary><pre className="sandbox-response-json">{JSON.stringify(execution, null, 2)}</pre></details>
    <details><summary>查看批次关联核验范围</summary>{binding.limitations.map((text) => <p key={text}>{text}</p>)}<pre className="sandbox-response-json">{JSON.stringify(binding, null, 2)}</pre></details>
  </section>;
}
