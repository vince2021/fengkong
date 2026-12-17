import type { ScorecardCohortTimeEvidence } from "./types";

export default function ScorecardCohortTime({ evidence }: { evidence?: ScorecardCohortTimeEvidence }) {
  if (!evidence) return <p className="development-warning">历史报告未记录入组日期顺序，新批准须重新运行验证。</p>;
  const labels = { not_configured: "未配置时间外集", verified: "入组日期顺序通过", overlap_or_not_later: "时间重叠或时间外集未晚于基准", unverifiable: "入组日期无法完整核验" };
  return <section className="scorecard-sample-coverage" aria-label="时间外样本入组日期核验">
    <h4>时间外样本入组日期核验 · {labels[evidence.status]}</h4>
    <p>日期字段：{evidence.cohort_date_field || "未指定"}；训练及验证最晚入组日：{evidence.baseline_max_date || "不可确定"}。时间外最早入组日须严格晚于该日期。</p>
    {(["training", "validation", "oot"] as const).map(split => {
      const row = evidence.splits[split];
      return <p key={split}>{({training: "训练集", validation: "验证集", oot: "时间外集"})[split]}：{row ? `${row.min_date || "未知"} 至 ${row.max_date || "未知"}；有效日期 ${row.valid_date_count}/${row.eligible_count}，缺失或无效 ${row.invalid_date_count}` : "未固定快照"}</p>;
    })}
    {evidence.limitations.map((text, index) => <p key={index}>{text}</p>)}
  </section>;
}
