import type { ScorecardProbabilityEvidenceSummary } from "./types";

export default function ScorecardProbabilityEvidence({evidence,required}:{evidence?:ScorecardProbabilityEvidenceSummary;required:boolean}) {
  if (!evidence) return <p>历史报告未提供概率类型与覆盖证据，不能从Brier值推断全部样本已校准。</p>;
  const statuses={not_configured:"未配置概率字段",untestable:"没有可计分标签样本",complete:"概率覆盖完整",partial:"概率部分可用",unavailable:"概率均缺失或无效"};
  return <section className="scorecard-sample-coverage" aria-label="预测事件概率证据">
    <strong>{statuses[evidence.status]}</strong>{evidence.field_path && <code>{evidence.field_path}</code>}
    <p>有效{evidence.valid_sample_count} / 计分样本{evidence.evaluated_sample_count} · 缺失{evidence.missing_sample_count} · 无效{evidence.invalid_sample_count}</p>
    <p>预测概率须为0至1的有限JSON数字；0、1均合法，不接受布尔值或数字字符串。Brier与校准曲线只描述有效概率样本，评分不能自动换算为违约概率。</p>
    <p>{required ? evidence.status === "complete" ? "已满足概率覆盖条件，仍须检查其他验证门槛。" : "机构要求概率证据，覆盖不完整将阻断批准。" : "机构未强制概率证据；缺失或部分可用会保留降级说明，不证明整体校准有效。"}</p>
  </section>;
}
