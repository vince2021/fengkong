import type { DecisionInputQualityPolicy, DecisionInputPolicyChange } from "./types";

export const decisionPolicyScenarioLabels: Record<string, string> = {
  __default__: "默认及未列出场景", supplier_admission: "供应商准入", enterprise_rating: "企业评级",
  credit_limit: "授信额度", payment_term: "账期决策",
};

export function decisionInputPolicyImpact(before: DecisionInputQualityPolicy, after: DecisionInputQualityPolicy): DecisionInputPolicyChange["impact"] {
  return Object.keys(decisionPolicyScenarioLabels).flatMap((scenario) => {
    const key = scenario as keyof typeof before.scenario_modes;
    const previous = before.scenario_modes[key] ?? before.default_mode;
    const proposed = after.scenario_modes[key] ?? after.default_mode;
    return previous === proposed ? [] : [{scenario, before: previous, after: proposed, direction: proposed === "observe" ? "relax" : "tighten"}];
  });
}
