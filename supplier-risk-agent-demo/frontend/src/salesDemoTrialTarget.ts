import type { Counterparty, ModelSummary, RatingModelCatalog } from "./types";

/** Only identities selected from the current workspace may cross this boundary.
 * Demo result/input/model hashes and credit recommendations are never copied. */
export function salesDemoTrialTarget(
  tenantId: string,
  rows: Counterparty[],
  models: ModelSummary[],
  counterpartyId: string,
  modelKey: string,
): { counterpartyId: string; modelKey: string } | null {
  if (!tenantId || !counterpartyId || !modelKey) return null;
  const party = rows.find((item) => item.id === counterpartyId && item.status !== "archived"
    && (!item.tenant_id || item.tenant_id === tenantId));
  const model = models.find((item) => item.key === modelKey);
  return party && model ? { counterpartyId: party.id, modelKey: model.key } : null;
}

export function ratingModelChoices(catalog: RatingModelCatalog | null, tenantId: string): ModelSummary[] {
  if (!tenantId || catalog?.tenant_id !== tenantId) return [];
  return catalog.items.filter((item) => item.analysis_available === true
    && ["available", "degraded"].includes(item.status) && Boolean(item.version))
    .map((item) => ({key:item.key,name:item.name,version:item.version!}));
}
