import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import FacilityExposureSummary from "./FacilityExposureSummary";
import type { FacilitySummary } from "./types";

const summary: FacilitySummary = { as_of: "2026-10-27T00:00:00Z", total_facilities: 3, active_facilities: 1,
  approved_limit: 1000, available_limit: 900, used_limit: 600, active_used_limit: 100, frozen_used_limit: 200,
  expired_used_limit: 300, restricted_used_limit: 500, closed_used_limit: 0, other_used_limit: 0,
  high_utilization_facilities: 0, unresolved_alerts: 0, critical_alerts: 0,
  pending_control_conditions: 0, overdue_control_conditions: 0, critical_control_conditions: 0 };

it("distinguishes all outstanding balances from credit that can still be used", () => {
  const html = renderToStaticMarkup(<FacilityExposureSummary summary={summary} />);
  for (const text of ["全部待回款余额", "可新增占用额度", "200.00", "300.00", "500.00", "避免重复计算"]) expect(html).toContain(text);
});

it("keeps abnormal closed balances visible", () => {
  const html = renderToStaticMarkup(<FacilityExposureSummary summary={{ ...summary, closed_used_limit: 10.25 }} />);
  expect(html).toContain('role="alert"'); expect(html).toContain("10.25");
  expect(html).toContain("已计入全部待回款余额");
});
