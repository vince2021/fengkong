import type { ScorecardDevelopmentRun } from "./types";

export default function ScorecardExclusionEvidence({evidence}: {evidence:ScorecardDevelopmentRun["report"]["exclusion_evidence"]}) {
  if(!evidence)return <p className="development-warning">历史报告未记录类型明确的逐集合排除证据，请重新验证后再申请新的批准。</p>;
  return <section className="scorecard-exclusion-evidence" aria-label="样本排除证据"><strong>样本排除证据 · {evidence.rule_count} 条规则</strong>
    <p>先执行样本排除，再筛选标签、观察窗口和成熟期；首次命中计数，下列保留数不等于实际计分数。</p>
    {(["training","validation","oot"] as const).map(split=>{const rows=evidence.splits[split];return <details key={split}>
      <summary>{({training:"训练集",validation:"验证集",oot:"时间外集"})[split]} · {rows?`原始 ${rows.snapshot_sample_count} / 排除 ${rows.excluded_count} / 排除后保留 ${rows.included_before_label_window_filter_count}`:"未固定快照"}</summary>
      {rows && (rows.rules.length?rows.rules.map(rule=><p key={rule.rule_index}>规则{rule.rule_index} · {rule.field_path} · {rule.reason}：排除 {rule.excluded_count} 条</p>):<p>未配置排除规则，全部样本继续进入标签与窗口筛选。</p>)}
    </details>;})}
  </section>;
}
