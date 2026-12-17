import type { ScorecardDevelopmentRun } from "./types";

type Report = ScorecardDevelopmentRun["report"];
const splits = [["training", "训练集"], ["validation", "验证集"], ["oot", "时间外集"]] as const;
const causes = [
  { key: "time_unverifiable_count", title: "补齐可核验时间", action: "核对来源中的实际观察时间及字段映射，重新导入固定快照后预检；不要用快照截面或入组日期替代标签观察时间。" },
  { key: "outside_window_count", title: "核对观察窗口与样本范围", action: "核对已确认的观察窗口和样本日期，选择符合本次验证范围的快照；不要仅为通过门禁扩大窗口。" },
  { key: "immature_count", title: "准备已成熟的标签样本", action: "等待样本满足已确认的成熟期，或选择已成熟的历史快照，再重新预检；不要仅为通过门禁缩短成熟期。" },
  { key: "unlabeled_count", title: "补齐真实表现标签", action: "核对标签字段映射与实际表现数据，重新导入有标签快照后预检；评分、评级或预测概率不能代替实际标签。" },
] as const;

export default function ScorecardValidationRecovery({ report }: { report: Report }) {
  if (!report.validation_gate || report.validation_gate.passed) return null;
  const positive = (value: unknown): value is number => typeof value === "number" && Number.isInteger(value) && value > 0;
  const actions: Array<{ key: string; title: string; action: string; counts: string[] }> = causes.flatMap(cause => {
    const counts = splits.flatMap(([split, label]) => {
      const count = report.sample_selection_evidence?.splits[split]?.[cause.key];
      return positive(count) ? [`${label} ${count} 条`] : [];
    });
    return counts.length ? [{ ...cause, counts }] : [];
  });
  const unscored = splits.flatMap(([split, label]) => {
    const count = report.performance?.[split]?.unscored_sample_count;
    return positive(count) ? [`${label} ${count} 条`] : [];
  });
  if (unscored.length) actions.push({ key: "unscored", title: "修复未计分输入", action: "检查原始值类型、分箱覆盖与计算口径，修复后另建快照并重新预检；不要通过排除失败样本掩盖计分缺口。", counts: unscored });
  return <section className="scorecard-validation-recovery" aria-label="验证阻断恢复指引">
    <strong>下一步如何恢复验证</strong>
    {actions.length ? <ol>{actions.map(item => <li key={item.key}><b>{item.title}</b><span>{item.counts.join("；")}</span><p>{item.action}</p></li>)}</ol> : <p>按本次门禁明细核对固定版本、样本及验证口径。报告未提供足够的样本取舍信息时，不推断具体缺失数量。</p>}
    <p>保留当前诊断证据。修复后须重新预检、固化并由另一人复核；本指引不会修改样本、门槛或批准状态。</p>
  </section>;
}
