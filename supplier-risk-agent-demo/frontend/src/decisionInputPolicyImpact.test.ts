import { describe, expect, it } from "vitest";
import { decisionInputPolicyImpact } from "./decisionInputPolicyImpact";
import type { DecisionInputQualityPolicy } from "./types";

const policy = (default_mode: "required" | "observe", scenario_modes: DecisionInputQualityPolicy["scenario_modes"] = {}): DecisionInputQualityPolicy => ({
  schema_version: "decision-input-quality-policy-v1", default_mode, scenario_modes,
});

describe("effective quality policy impact preview", () => {
  it("does not call removal of an equivalent override a relaxation", () => {
    expect(decisionInputPolicyImpact(policy("required", { credit_limit: "required" }), policy("required"))).toEqual([]);
  });
  it("includes the default even when all known scenarios remain required", () => {
    expect(decisionInputPolicyImpact(policy("required"), policy("observe", {
      supplier_admission: "required", enterprise_rating: "required", credit_limit: "required", payment_term: "required",
    }))).toEqual([{ scenario: "__default__", before: "required", after: "observe", direction: "relax" }]);
  });
  it("marks mixed changes and removed required overrides as needing review", () => {
    const changes = decisionInputPolicyImpact(policy("observe", { credit_limit: "required" }), policy("observe", { payment_term: "required" }));
    expect(changes).toEqual([
      { scenario: "credit_limit", before: "required", after: "observe", direction: "relax" },
      { scenario: "payment_term", before: "observe", after: "required", direction: "tighten" },
    ]);
  });
});
