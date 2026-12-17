import ScorecardValidationRecovery from "./ScorecardValidationRecovery";
import ScorecardCohortTime from "./ScorecardCohortTime";
import type { ScorecardDevelopmentPreflight } from "./types";
import ScorecardExclusionEvidence from "./ScorecardExclusionEvidence";
import ScorecardSampleCoverage from "./ScorecardSampleCoverage";
import ScorecardSampleSelection from "./ScorecardSampleSelection";

export default function ScorecardDevelopmentPreflightPanel({preflight}: {preflight: ScorecardDevelopmentPreflight}) {
  const report = preflight.report;
  const gate = report.validation_gate;
  return <section className="development-preflight" aria-label="开发验证只读预检" aria-live="polite">
    <header><h4>样本与排除影响预检 · {preflight.scorecard_code} v{preflight.scorecard_version}</h4>
      <span>{gate?.passed ? "验证门禁通过" : "存在阻断"}</span></header>
    <p>预检在内存计算，不保存验证运行，不是独立批准证据。修改配置后须重新预检；正式固化将重新核对固定版本和口径。门禁未通过也可保存诊断证据，但不能批准或绑定模型。</p>
    <ScorecardValidationRecovery report={report}/>
    <ScorecardExclusionEvidence evidence={report.exclusion_evidence}/>
    <ScorecardSampleSelection evidence={report.sample_selection_evidence}/>
    <ScorecardCohortTime evidence={report.cohort_time_evidence}/>
    {(["training", "validation", "oot"] as const).map(split => {
      const metrics = report.performance?.[split];
      const snapshot = report.split_evidence?.snapshots[split];
      return <article key={split}><h5>{({training:"训练集", validation:"验证集", oot:"时间外集"})[split]}</h5>
        {metrics ? <><ScorecardSampleCoverage metrics={metrics}/><p>实际计分事件 / 非事件：{metrics.event_count} / {metrics.non_event_count}</p></> : <p>未固定快照，该集合不可测试。</p>}
        {snapshot && <details><summary>固定快照与内容哈希</summary><p>{snapshot.id} · {snapshot.as_of_date}</p><code>{snapshot.content_hash}</code></details>}
      </article>;
    })}
    {gate && <div><strong>{gate.summary}</strong>{gate.violations.length > 0 && <ul>{gate.violations.map(row => <li key={row.key}>{row.detail} · {row.testable ? `${row.actual} ${row.operator} ${row.threshold}` : "不可测试"}</li>)}</ul>}</div>}
    {report.warnings.length > 0 && <details><summary>查看预检说明与降级原因（{report.warnings.length}）</summary><ul>{report.warnings.map((message,index) => <li key={index}>{message}</li>)}</ul></details>}
    <details><summary>固定评分卡与验证口径</summary><p>评分卡哈希 <code>{preflight.scorecard_config_hash}</code></p>
      <p>{preflight.validation_policy_id ? `策略 ${preflight.validation_policy_id}` : "兼容内置门槛"}</p>
      {preflight.validation_policy_hash && <code>{preflight.validation_policy_hash}</code>}
      <p>标签窗口 {preflight.label_policy.performance_window_days} 天；成熟期 {preflight.label_policy.maturity_days} 天；事件标签 {preflight.label_policy.positive_labels.join("、")}</p>
    </details>
  </section>;
}
