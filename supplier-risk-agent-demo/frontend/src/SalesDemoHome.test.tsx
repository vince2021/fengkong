import { describe, expect, it } from "vitest";

import { buildOperatingOverview } from "./SalesDemoHome";
import type { ApprovalCase, Counterparty, DocumentRecord, SalesDemoValueDashboard } from "./types";


const fixedDashboard = {
  metrics: {
    source_counterparty_count: 14,
    total_suggested_limit: 84_000_000,
    fixed_case_count: 42,
    manual_review_rate: 8 / 21,
  },
  distributions: {
    rating: [
      { label: "AAA", count: 10, rate: 10 / 42 },
      { label: "B", count: 7, rate: 7 / 42 },
      { label: "D", count: 18, rate: 18 / 42 },
    ],
  },
} as unknown as SalesDemoValueDashboard;


describe("sales demo operating overview", () => {
  it("uses clearly scoped fixed replay values when the live workspace is empty", () => {
    const overview = buildOperatingOverview([], [], [], fixedDashboard);

    expect(overview).toEqual({
      mode: "fixed_demo",
      managed: 14,
      exposure: 84_000_000,
      highRisk: 25,
      processing: 16,
      overdue: 0,
      documents: 0,
    });
  });

  it("prefers live business data as soon as the tenant has operational records", () => {
    const counterparties = [{ current_limit: 1_200_000, current_rating: "B" }] as Counterparty[];
    const cases = [{ status: "处理中", sla_status: "已超时" }] as ApprovalCase[];
    const documents = [{}] as DocumentRecord[];

    const overview = buildOperatingOverview(counterparties, cases, documents, fixedDashboard);

    expect(overview).toEqual({
      mode: "live",
      managed: 1,
      exposure: 1_200_000,
      highRisk: 1,
      processing: 1,
      overdue: 1,
      documents: 1,
    });
  });
});
