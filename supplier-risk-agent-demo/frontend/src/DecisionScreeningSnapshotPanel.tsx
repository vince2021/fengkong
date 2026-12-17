import type { DecisionExecution } from "./types";

export default function DecisionScreeningSnapshotPanel({ assets }: { assets: DecisionExecution["assets"] }) {
  const indicators = assets.indicators ?? [];
  const frozen = Boolean(assets.screening_snapshot_version && assets.screening_snapshot_hash && indicators.length);
  return <section className="sandbox-readiness" aria-label="筛查指标版本证据">
    <header><div><h3>筛查指标版本证据</h3><p>冻结指标定义与有效权重，使同一任务和回放保持相同计算依据。</p></div><strong>{frozen ? `已冻结 ${indicators.length} 个指标` : "未提供冻结筛查证据"}</strong></header>
    {frozen ? <details><summary>查看固定指标、版本与权重</summary>
      <p>{assets.screening_snapshot_version} · 快照 {assets.screening_snapshot_hash?.slice(0, 16)}…</p>
      <div className="sandbox-readiness-fields">{indicators.map((item) => <article key={item.code}>
        <code>{item.code} · v{item.version}</code><span>相对权重 {item.effective_weight}</span>
        <small>{item.source_scope === "tenant_override" ? "租户覆盖" : "平台目录"} · 定义 {item.config_hash.slice(0, 12)}…</small>
      </article>)}</div>
    </details> : <p>历史结果或无筛查阶段的管线可能没有此证据；无法据此证明指标定义已固定。</p>}
  </section>;
}
