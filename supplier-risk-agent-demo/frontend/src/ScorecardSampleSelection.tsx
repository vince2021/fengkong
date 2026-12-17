import type { ScorecardDevelopmentRun } from "./types";

export default function ScorecardSampleSelection({evidence}: {evidence: ScorecardDevelopmentRun["report"]["sample_selection_evidence"]}) {
  if (!evidence) return <p className="development-warning">历史报告没有逐集合时间核验与样本取舍明细，新批准须重新运行验证。</p>;
  return <section className="scorecard-sample-selection" aria-label="逐集合样本取舍">
    <strong>样本如何进入验证</strong>
    <p>按顺序筛选，以下各类取舍不重复计数：规则排除 → 时间无法核验 → 窗口外 → 未成熟 → 无标签 → 可用标签。性能还须从可用标签中剔除无法计分的样本。</p>
    {(["training","validation","oot"] as const).map(split => {
      const row=evidence.splits[split];
      return <details key={split}><summary>{({training:"训练集",validation:"验证集",oot:"时间外集"})[split]} · {row ? `原始 ${row.snapshot_sample_count} / 可用标签 ${row.eligible_sample_count}` : "未固定快照"}</summary>
        {row && <><dl>
          <div><dt>规则排除</dt><dd>{row.excluded_count}</dd></div>
          <div><dt>时间无法核验</dt><dd>{row.time_unverifiable_count}</dd></div>
          <div><dt>窗口外 / 未成熟</dt><dd>{row.outside_window_count} / {row.immature_count}</dd></div>
          <div><dt>无标签 / 可用标签</dt><dd>{row.unlabeled_count} / {row.eligible_sample_count}</dd></div>
        </dl><p>{row.observation_time_required ? `当前要求时间核验；其中 ${row.labeled_time_unverifiable_count} 条有标签但无法验证时间，存在时阻断批准，不能仅丢弃后过关。` : "当前成熟期为0且没有观察窗口，未要求时间核验；可用标签不代表时间或来源已核实。"}</p></>}
      </details>;
    })}
  </section>;
}
