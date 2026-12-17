import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import TenantDecisionInputPolicyPanel from "./TenantDecisionInputPolicyPanel";
import type { TenantSummary } from "./types";

describe("tenant decision input quality controls", () => {
  it("explains the enforcement boundary and renders all supported scenarios", () => {
    const tenant = {
      id: "tenant-demo-hengxin", name: "测试租户", row_version: 3,
      decision_input_policy_version: 2, decision_input_policy_hash: "a".repeat(64),
      decision_input_policy: { schema_version: "decision-input-quality-policy-v1", default_mode: "observe", scenario_modes: { credit_limit: "required" } },
    } as TenantSummary;
    const html = renderToStaticMarkup(createElement(TenantDecisionInputPolicyPanel, {
      tenants: [tenant], currentSubject: "maker", onUpdated: () => {}, onNotice: () => {},
    }));
    for (const label of ["供应商准入", "企业评级", "授信额度", "账期决策", "观察模式", "强制质量证据", "变更依据"]) expect(html).toContain(label);
    expect(html).toContain("调用方只能进一步收紧");
    expect(html).toContain("始终返回原始证据");
    expect(html).toContain("任何场景放宽均需另一名平台人员独立复核");
    expect(html).toContain("质量门禁独立复核记录");
    expect(html).toContain("基线变化须撤回或驳回后重新提交");
    expect(html).toContain('value="required" selected=""');
    expect(html).toContain("保存并立即生效");
    expect(html).toContain("aaaaaaaaaaaaaaaa");
  });

  it("keeps an empty registry disabled without fabricating a policy", () => {
    const html = renderToStaticMarkup(createElement(TenantDecisionInputPolicyPanel, {
      tenants: [], currentSubject: "maker", onUpdated: () => {}, onNotice: () => {},
    }));
    expect(html).toContain("disabled");
    expect(html).not.toContain("当前策略");
  });
});
