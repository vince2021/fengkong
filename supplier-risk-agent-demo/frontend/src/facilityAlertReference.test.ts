import { expect, it } from "vitest";
import { buildFacilityAlertReference } from "./facilityAlertReference";
import type { FacilityAlert } from "./types";

it("keeps only the current row reference and never invents an approval link", () => {
  const alert: FacilityAlert = {
    id: "alert-1", facility_id: "facility-1", counterparty_id: "private-party", counterparty_name: "private-name",
    alert_type: "control_condition_overdue", severity: "warning", title: "private-title", message: "private-message",
    status: "resolved", row_version: 4, created_at: "2026-11-01T01:00:00Z", acknowledged_at: "2026-11-02T01:00:00Z",
    acknowledged_by: "private-actor", resolved_at: "2026-11-03T01:00:00Z", resolved_by: "private-reviewer",
    disposition_action: "monitor", disposition_note: "private-note",
  };
  expect(buildFacilityAlertReference(alert, { id: "facility-1", case_id: "case-1" })).toEqual({
    schema_version: "facility-alert-reference-v1", scope: "current_alert_reference_only",
    alert_id: "alert-1", facility_id: "facility-1", case_id: "case-1", alert_type: "control_condition_overdue",
    status: "resolved", row_version: 4, created_at: alert.created_at, acknowledged_at: alert.acknowledged_at,
    resolved_at: alert.resolved_at,
  });
  expect(buildFacilityAlertReference(alert, { id: "another-facility", case_id: "another-case" }).case_id).toBeNull();
  expect(buildFacilityAlertReference({ ...alert, status: "open", row_version: 5, acknowledged_at: null, resolved_at: null }))
    .toMatchObject({ status: "open", row_version: 5, case_id: null, acknowledged_at: null, resolved_at: null });
});
