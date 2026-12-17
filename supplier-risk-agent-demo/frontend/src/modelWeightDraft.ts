export type ModelWeightDraft = Record<string, number | "">;

export const dimensionLabels: Record<string, string> = {
  external_risk: "外部风险", internal_performance: "内部履约",
  financial_credit: "财务信用", relationship_stability: "关联稳定",
  business_financial_anchor: "经营与财务锚定", external_credit: "外部信用",
  transaction_behavior: "交易行为",
};

export function assessModelWeightDraft(draft: ModelWeightDraft): {
  valid: boolean;
  weights: Record<string, number> | null;
  total: number | null;
  errors: Array<{ field: string | null; message: string }>;
} {
  const errors: Array<{ field: string | null; message: string }> = [];
  const weights: Record<string, number> = {};
  if (!Object.keys(draft).length) errors.push({ field: null, message: "缺少模型维度权重，请重新加载当前基线。" });
  for (const [field, value] of Object.entries(draft)) {
    const label = dimensionLabels[field] ?? field;
    if (value === "") errors.push({ field, message: `请填写${label}权重；空白表示尚未完成，填写 0 才表示零权重。` });
    else if (typeof value !== "number" || !Number.isFinite(value) || value < 0 || value > 1) {
      errors.push({ field, message: `${label}权重必须是 0 至 1 的有限数值。` });
    } else weights[field] = value;
  }
  if (errors.length) return { valid: false, weights: null, total: null, errors };
  const total = Object.values(weights).reduce((sum, value) => sum + value, 0);
  if (Math.abs(total - 1) > 0.0001) errors.push({ field: null, message: `权重合计必须为 100%，当前为 ${(total * 100).toFixed(1)}%。` });
  return { valid: !errors.length, weights: errors.length ? null : weights, total, errors };
}
