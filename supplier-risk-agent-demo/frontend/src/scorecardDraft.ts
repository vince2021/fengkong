import type { ScorecardBin, ScorecardDefinitionPayload, ScorecardIndicatorBinding } from "./types";

export type ScorecardNumberDraft = number | "";
export type ScorecardBinDraft = Omit<ScorecardBin, "score"> & { score: ScorecardNumberDraft };
export type ScorecardBindingDraft = Omit<ScorecardIndicatorBinding, "weight" | "bins"> & {
  weight: ScorecardNumberDraft; bins: ScorecardBinDraft[];
};
export type ScorecardDefinitionDraft = Omit<ScorecardDefinitionPayload, "score_scale" | "indicators"> & {
  score_scale: { min: ScorecardNumberDraft; max: ScorecardNumberDraft; higher_is_better: boolean };
  indicators: ScorecardBindingDraft[];
};

export function scorecardNumberInput(value: string): ScorecardNumberDraft {
  return value.trim() === "" ? "" : Number(value);
}

export function assessScorecardDraft(draft: ScorecardDefinitionDraft): {
  definition: ScorecardDefinitionPayload | null;
  errors: Array<{ field: string; message: string }>;
} {
  const errors: Array<{ field: string; message: string }> = [];
  const requiredNumber = (value: ScorecardNumberDraft, field: string, label: string, zeroAllowed = true): number | null => {
    if (value === "") errors.push({ field, message: `请填写${label}；空白表示尚未完成，${zeroAllowed ? "填写 0 才表示零值" : "指标权重须大于0"}。` });
    else if (typeof value !== "number" || !Number.isFinite(value)) errors.push({ field, message: `${label}须为有限数值。` });
    else return value;
    return null;
  };
  const minimum = requiredNumber(draft.score_scale.min, "score_scale.min", "最低总分");
  const maximum = requiredNumber(draft.score_scale.max, "score_scale.max", "最高总分");
  if (minimum !== null && maximum !== null && (maximum <= minimum || !Number.isFinite(maximum - minimum))) {
    errors.push({ field: "score_scale.max", message: "最高总分须大于最低总分，且刻度跨度须为有限数值。" });
  }
  if (!draft.indicators.length) errors.push({ field: "indicators", message: "请至少选择一个评分卡指标。" });
  const indicators: ScorecardIndicatorBinding[] = [];
  for (const [index, item] of draft.indicators.entries()) {
    const path = `indicators.${index}`;
    const weight = requiredNumber(item.weight, `${path}.weight`, `${item.indicator_name}权重`, false);
    if (weight !== null && (weight <= 0 || weight > 1000)) errors.push({ field: `${path}.weight`, message: `${item.indicator_name}权重须大于0且不超过1000；按相对权重归一化。` });
    const bins: ScorecardBin[] = [];
    for (const [binIndex, bin] of item.bins.entries()) {
      const label = `${item.indicator_name}“${bin.label || `分箱${binIndex + 1}`}”`;
      const score = requiredNumber(bin.score, `${path}.bins.${binIndex}.score`, `${label}分数`);
      for (const key of ["lower", "upper", "woe"] as const) {
        const value = bin[key];
        if (value !== undefined && value !== null && (typeof value !== "number" || !Number.isFinite(value))) {
          errors.push({ field: `${path}.bins.${binIndex}.${key}`, message: `${label}${key === "woe" ? "WOE" : key === "lower" ? "下边界" : "上边界"}须为有限数值或留空。` });
        }
      }
      if (bin.kind === "range" && typeof bin.lower === "number" && typeof bin.upper === "number" && bin.lower >= bin.upper) {
        errors.push({ field: `${path}.bins.${binIndex}.upper`, message: `${label}上边界须大于下边界。` });
      }
      if (score !== null) bins.push({ ...bin, score });
    }
    if (weight !== null) indicators.push({ ...item, weight, bins });
  }
  return { errors, definition: errors.length || minimum === null || maximum === null ? null : {
    ...draft, score_scale: { ...draft.score_scale, min: minimum, max: maximum }, indicators,
  } };
}

export function scorecardDraftPreview(draft: ScorecardDefinitionDraft) {
  const weights = draft.indicators.map(item => item.weight);
  const total = weights.every(value => typeof value === "number" && Number.isFinite(value))
    ? (weights as number[]).reduce((sum, value) => sum + value, 0) : null;
  if (total === null || !Number.isFinite(total) || total <= 0 || draft.indicators.some(item =>
    typeof item.weight !== "number" || item.weight <= 0 || !item.bins.length || item.bins.some(bin => typeof bin.score !== "number" || !Number.isFinite(bin.score)))) {
    return { totalWeight: total !== null && Number.isFinite(total) ? total : null, rawMinimum: null, rawMaximum: null };
  }
  const edge = (kind: "min" | "max") => {
    const result = draft.indicators.reduce((sum, item) => sum + Math[kind](...item.bins.map(bin => bin.score as number)) * (item.weight as number) / total, 0);
    return Number.isFinite(result) ? result : null;
  };
  return { totalWeight: total, rawMinimum: edge("min"), rawMaximum: edge("max") };
}
