import { describe, expect, it } from "vitest";
import { buildLabelEvidence, type LabelEvidenceForm } from "./TenantRolloutPanel";

const form = (patch: Partial<LabelEvidenceForm> = {}): LabelEvidenceForm => ({
  provenance: "missing",
  sourceReference: "",
  generatedAt: "2026-06-20",
  eventDefinitionReference: "",
  confirmedAt: "",
  confirmedBy: "",
  ...patch,
});

describe("tenant outcome label evidence form contract", () => {
  it("keeps an omitted provenance as the explicit legacy/non-supervised path", () => {
    expect(buildLabelEvidence(form())).toBeUndefined();
  });

  it("requires source and event definition references for declared provenance", () => {
    expect(() => buildLabelEvidence(form({ provenance: "customer_system" }))).toThrow("来源引用");
    expect(buildLabelEvidence(form({
      provenance: "customer_system",
      sourceReference: "customer://outcomes/q2",
      eventDefinitionReference: "label-definition://90d",
    }))).toMatchObject({ provenance: "customer_system", source_reference: "customer://outcomes/q2" });
  });

  it("requires the confirmer fields only for customer-confirmed evidence", () => {
    expect(() => buildLabelEvidence(form({
      provenance: "customer_confirmed",
      sourceReference: "customer://outcomes/q2",
      eventDefinitionReference: "label-definition://90d",
    }))).toThrow("确认日期");
    expect(buildLabelEvidence(form({
      provenance: "customer_confirmed",
      sourceReference: "customer://outcomes/q2",
      eventDefinitionReference: "label-definition://90d",
      confirmedAt: "2026-06-21",
      confirmedBy: "客户数据负责人",
    }))).toMatchObject({ provenance: "customer_confirmed", confirmed_by: "客户数据负责人" });
  });
});
