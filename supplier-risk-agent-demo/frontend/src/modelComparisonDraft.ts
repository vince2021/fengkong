import type { ScorecardNumberDraft } from "./scorecardDraft";

export const comparisonNumberFields = [
  { key: "evidence_valid_days", label: "证据有效天数", min: 1, max: 180, step: 1, initial: 30, integer: true, help: "从本次运行起算；到期须重新生成比较证据。" },
  { key: "max_psi", label: "PSI 上限", min: 0, max: 100, step: .01, initial: .25, integer: false, help: "限制两模型评分分布偏移；0表示不接受正的分布偏移。" },
  { key: "max_rating_change_rate", label: "评级变化率", min: 0, max: 1, step: .01, initial: .25, integer: false, help: "填写比例：0.25表示最多25%的配对成功样本改变评级。" },
  { key: "max_admission_change_rate", label: "准入变化率", min: 0, max: 1, step: .01, initial: .15, integer: false, help: "填写比例：0.15表示最多15%的配对成功样本改变准入结果。" },
  { key: "max_absolute_average_score_delta", label: "平均分绝对差", min: 0, max: 100, step: 1, initial: 10, integer: false, help: "限制候选与基线的平均分差，不能替代逐企业变化复核。" },
  { key: "max_segment_absolute_score_delta", label: "分群分差上限", min: 0, max: 100, step: 1, initial: 15, integer: false, help: "限制已配置分群的平均分差，防止整体均值掩盖群体差异。" },
  { key: "max_ks_drop", label: "KS 下降上限", min: 0, max: 1, step: .01, initial: .05, integer: false, help: "限制候选区分度下降；无可用监督标签时不能据此证明区分能力。" },
] as const;
export type ComparisonNumberKey = typeof comparisonNumberFields[number]["key"];
export type ComparisonNumberDraft = Record<ComparisonNumberKey, ScorecardNumberDraft>;
export type ComparisonNumbers = Record<ComparisonNumberKey, number>;
export function comparisonNumberDefaults(): ComparisonNumberDraft {
  return Object.fromEntries(comparisonNumberFields.map(row => [row.key, row.initial])) as ComparisonNumberDraft;
}
export function assessComparisonNumbers(draft: ComparisonNumberDraft): { numbers: ComparisonNumbers | null; errors: Array<{ field: ComparisonNumberKey; message: string }> } {
  const errors: Array<{ field: ComparisonNumberKey; message: string }> = [];
  for (const row of comparisonNumberFields) {
    const value = draft[row.key];
    if (value === "") errors.push({ field: row.key, message: `请填写${row.label}；空白表示尚未完成，不能自动变为0。` });
    else if (typeof value !== "number" || !Number.isFinite(value) || value < row.min || value > row.max || (row.integer && !Number.isInteger(value))) {
      errors.push({ field: row.key, message: `${row.label}须为${row.min}至${row.max}的${row.integer ? "整数" : "有限数值"}。` });
    }
  }
  return { numbers: errors.length ? null : { ...draft } as ComparisonNumbers, errors };
}
