import type { RatingTrace, TenantModelAnalysisMetadata } from "./types";

export function matchesAnalysisMetadata(tenantId: string, modelKey: string, detail: TenantModelAnalysisMetadata, trace: RatingTrace): boolean {
  const hash = detail.asset_resolution?.resolution_hash;
  return Boolean(tenantId && hash && detail.tenant_id === tenantId && trace.runtime_context?.tenant_id === tenantId
    && detail.model.key === modelKey && detail.asset_resolution.model.key === modelKey
    && trace.runtime_context.model.key === modelKey && trace.asset_resolution?.model.key === modelKey
    && detail.model.version === detail.asset_resolution.model.version
    && detail.model.version === trace.runtime_context.model.version
    && detail.model.version === trace.asset_resolution.model.version
    && hash === trace.asset_resolution.resolution_hash
    && hash === trace.runtime_context.asset_resolution_hash);
}
