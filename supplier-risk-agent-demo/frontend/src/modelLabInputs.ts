import type { EnterpriseRiskIndicator, RatingTrace } from "./types";

export type ObservationDraft = Record<string, number | boolean | "">;

export function initialObservationValues(indicator: EnterpriseRiskIndicator, trace: RatingTrace | null): ObservationDraft {
  const paths = indicator.scoring.input_fields ?? [indicator.field_path];
  const actual = trace?.enterprise_risk_screening?.details.find(item => item.indicator_id === indicator.id)?.actual_value;
  // An aggregate result provides no evidence for its individual inputs.
  return Object.fromEntries(paths.map(path => [path, paths.length !== 1 ? "" :
    indicator.scoring.type === "boolean_hit" ? typeof actual === "boolean" ? actual : "" :
    typeof actual === "number" && Number.isFinite(actual) && actual >= 0 ? actual : ""]));
}

export function observationPayload(indicator: EnterpriseRiskIndicator, draft: ObservationDraft): Record<string, number | boolean> | null {
  const paths = indicator.scoring.input_fields ?? [indicator.field_path];
  const values: Record<string, number | boolean> = {};
  for (const path of paths) {
    const value = draft[path];
    if (indicator.scoring.type === "boolean_hit" ? typeof value !== "boolean" :
      typeof value !== "number" || !Number.isFinite(value) || value < 0) return null;
    values[path] = value as number | boolean;
  }
  return paths.length ? values : null;
}

export function numericDraft(value: string): number | "" {
  if (!value.trim()) return "";
  const number = Number(value);
  return Number.isFinite(number) ? number : "";
}
