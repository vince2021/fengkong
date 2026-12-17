import type { CreditFacility, FacilityAlert } from "./types";

export function buildFacilityAlertReference(alert: FacilityAlert, facility?: Pick<CreditFacility, "id" | "case_id">) {
  return {
    schema_version: "facility-alert-reference-v1",
    scope: "current_alert_reference_only",
    alert_id: alert.id,
    facility_id: alert.facility_id,
    case_id: facility?.id === alert.facility_id ? facility.case_id : null,
    alert_type: alert.alert_type,
    status: alert.status,
    row_version: alert.row_version,
    created_at: alert.created_at,
    acknowledged_at: alert.acknowledged_at,
    resolved_at: alert.resolved_at,
  };
}

export function downloadFacilityAlertReference(alert: FacilityAlert, facility?: Pick<CreditFacility, "id" | "case_id">) {
  const reference = buildFacilityAlertReference(alert, facility);
  const url = URL.createObjectURL(new Blob([JSON.stringify(reference, null, 2) + "\n"], { type: "application/json" }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = "facility-alert-reference.json";
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
