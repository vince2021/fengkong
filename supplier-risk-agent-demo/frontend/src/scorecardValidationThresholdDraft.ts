import type { ScorecardValidationPolicy, ScorecardValidationThresholds } from "./types";
import type { ScorecardNumberDraft } from "./scorecardDraft";

export const thresholdFields = [
  { key: "min_auc", label: "最低 AUC", max: 1, step: .01, help: "区分事件与非事件的排序能力，越高越好；0.5约为随机排序。" },
  { key: "min_ks", label: "最低 KS", max: 1, step: .01, help: "两类样本累计分布的最大差，越高表示区分度越强。" },
  { key: "max_brier", label: "最高 Brier", max: 1, step: .01, help: "预测事件概率与实际标签的均方误差，越低越好；需要有效概率。" },
  { key: "max_score_psi", label: "最高分数 PSI", max: 10, step: .01, help: "与训练集比较分数分布漂移，越低越稳定；不是违约概率。" },
  { key: "min_segment_coverage", label: "最低分群覆盖", max: 1, step: .01, help: "达到最小样本数、可以检验的分群占比，越高覆盖越充分。" },
  { key: "max_event_rate_gap", label: "最大事件率差", max: 1, step: .01, help: "群体之间事件率差异的上限，用于识别需要进一步调查的差异。" },
  { key: "max_average_score_gap", label: "最大平均分差", max: 100, step: 1, help: "群体之间归一化平均分的差异上限，单位为0至100尺度的分数。" },
  { key: "max_auc_gap", label: "最大 AUC 差", max: 1, step: .01, help: "群体之间排序能力差异的上限。" },
  { key: "max_ks_gap", label: "最大 KS 差", max: 1, step: .01, help: "群体之间区分度差异的上限。" },
  { key: "max_false_positive_rate_gap", label: "最大 FPR 差", max: 1, step: .01, help: "群体之间将非事件误判为事件的比例差异上限。" },
  { key: "max_false_negative_rate_gap", label: "最大 FNR 差", max: 1, step: .01, help: "群体之间将事件漏判为非事件的比例差异上限。" },
] as const;
export const thresholdSwitches = [
  ["require_validation_snapshot", "必须有验证集"], ["require_oot_snapshot", "必须有时间外集"],
  ["require_probability_evidence", "必须有概率证据"], ["require_sensitive_attribute_evidence", "必须有敏感属性证据"],
] as const;
type NumericKey = typeof thresholdFields[number]["key"];
export type ValidationThresholdDraft = Omit<ScorecardValidationThresholds, NumericKey> & Record<NumericKey, ScorecardNumberDraft>;

export function assessValidationThresholdDraft(draft: ValidationThresholdDraft): {
  thresholds: ScorecardValidationThresholds | null; errors: Array<{ field: string; message: string }>;
} {
  const errors: Array<{ field: string; message: string }> = [];
  const allowed = new Set<string>([...thresholdFields.map(item => item.key), ...thresholdSwitches.map(([key]) => key)]);
  if (Object.keys(draft).some(key => !allowed.has(key))) errors.push({ field: "thresholds", message: "验证门槛含未知字段，请核对配置。" });
  for (const { key, label, max } of thresholdFields) {
    const value = draft[key];
    if (value === "") errors.push({ field: key, message: `请填写${label}；空白表示尚未完成，填写 0 才表示零门槛。` });
    else if (typeof value !== "number" || !Number.isFinite(value) || value < 0 || value > max) errors.push({ field: key, message: `${label}须为0至${max}的有限数值。` });
  }
  for (const [key, label] of thresholdSwitches) if (typeof draft[key] !== "boolean") errors.push({ field: key, message: `${label}须明确勾选或取消勾选。` });
  return { thresholds: errors.length ? null : draft as ScorecardValidationThresholds, errors };
}

export function resolveDevelopmentValidationPolicy(policies: ScorecardValidationPolicy[], scorecardCode: string | undefined, selectedId: string) {
  const policy = selectedId ? policies.find(item => item.id === selectedId)
    : policies.find(item => item.is_active && item.status === "published" && item.is_default);
  if (selectedId && !policy) return { policy: null, error: "所选验证策略已不可用，请刷新并重新选择。" };
  if (policy && (!policy.is_active || policy.status !== "published" || (policy.applicable_scorecard_codes.length > 0 && !policy.applicable_scorecard_codes.includes(scorecardCode ?? "")))) {
    return { policy: null, error: "所选验证策略未生效或不适用于当前评分卡，请重新选择。" };
  }
  return { policy: policy ?? null, error: null };
}
