import type { ModelThresholdDefinition } from "./types";

export type ModelThresholdDraft = Record<string, number | "">;

export function assessModelThresholdDraft(draft: ModelThresholdDraft, baseline: Record<string, number>, definitions: ModelThresholdDefinition[] = []): {
  valid: boolean;
  thresholds: Record<string, number> | null;
  errors: Array<{ field: string | null; message: string }>;
} {
  const errors: Array<{ field: string | null; message: string }> = [];
  const thresholds: Record<string, number> = {};
  const metadata = new Map(definitions.map(row => [row.key, row]));
  if (Object.keys(draft).length !== Object.keys(baseline).length || Object.keys(baseline).some(key => !(key in draft))) {
    errors.push({ field: null, message: "阈值字段与当前模型基线不一致，请重新加载并核对草稿。" });
  }
  for (const [field, value] of Object.entries(draft)) {
    const definition = metadata.get(field);
    const label = definition?.label ?? field;
    const allowNegative = definition?.allow_negative ?? baseline[field] < 0;
    if (value === "") errors.push({ field, message: `请填写${label}阈值；空白表示尚未完成，填写 0 才表示零阈值。` });
    else if (typeof value !== "number" || !Number.isFinite(value)) errors.push({ field, message: `${label}阈值必须是有限数值。` });
    else if (!allowNegative && value < 0) errors.push({ field, message: `${label}阈值按当前基线须为非负数。` });
    else thresholds[field] = value;
  }
  return { valid: !errors.length, thresholds: errors.length ? null : thresholds, errors };
}
