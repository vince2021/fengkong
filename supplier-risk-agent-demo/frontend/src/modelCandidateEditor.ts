import type { ModelChangeRecord, ModelDetail, RiskScreeningPolicy, StrongRule } from "./types";
import type { ModelWeightDraft } from "./modelWeightDraft";
import type { ModelThresholdDraft } from "./modelThresholdDraft";

export type ModelCandidateEditorValues = {
  candidate_version: string; change_reason: string; weights: ModelWeightDraft; thresholds: ModelThresholdDraft;
  strong_rules: StrongRule[]; indicator_selection: Array<{indicator_id: string; weight: number; enabled: boolean}>;
  risk_screening_policy: RiskScreeningPolicy; scorecard_id: string; scorecard_validation_run_id: string;
};

export function candidateEditorValues(change: ModelChangeRecord, model: ModelDetail): ModelCandidateEditorValues {
  return {
    candidate_version: change.candidate_version, change_reason: change.change_reason,
    weights: change.config.weights, thresholds: change.config.thresholds, strong_rules: change.config.strong_rules,
    indicator_selection: change.config.indicator_selection ?? model.indicator_selection.map(item => ({ indicator_id: item.id, weight: item.model_weight, enabled: item.enabled })),
    risk_screening_policy: change.config.risk_screening_policy ?? model.risk_screening_policy,
    scorecard_id: change.config.scorecard_binding?.scorecard_asset_id ?? "",
    scorecard_validation_run_id: change.scorecard_validation_evidence.validation_run_id ?? "",
  };
}

function canonical(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(canonical);
  if (value !== null && typeof value === "object") return Object.fromEntries(Object.entries(value).sort(([a], [b]) => a.localeCompare(b)).map(([key, item]) => [key, canonical(item)]));
  return value;
}

export function candidateEditorDirty(current: ModelCandidateEditorValues, saved: ModelCandidateEditorValues): boolean {
  const normalize = (value: ModelCandidateEditorValues) => canonical({ ...value,
    indicator_selection: [...value.indicator_selection].sort((a,b) => a.indicator_id.localeCompare(b.indicator_id)),
  });
  return JSON.stringify(normalize(current)) !== JSON.stringify(normalize(saved));
}
