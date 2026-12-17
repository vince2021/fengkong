import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DecisionOutcomeSummary from "./DecisionOutcomeSummary";
import type { DecisionExecution } from "./types";

function render(decision: Record<string, unknown>, batch = false) {
  return renderToStaticMarkup(<DecisionOutcomeSummary decision={decision as DecisionExecution["decision"]} batch={batch} />);
}

describe("frozen decision business interpretation", () => {
  it("preserves real zero and explains a rejected decision without implying usable credit", () => {
    const html = render({ total_score: 0, rating: "D", final_admission: "reject", suggested_limit: 0, suggested_payment_term_days: 0 });
    expect(html).toContain("0 / D");
    expect(html).toContain("<strong>¥0.00</strong>");
    expect(html).toContain("<strong>0</strong>");
    expect(html).toContain("不能转入授信申请");
    expect(html).toContain("不构成可用授信");
    expect(html).toContain("未记录，不能推断无需复核");
  });

  it.each([false, true])("never replaces missing outcomes with zero or manual review (batch=%s)", (batch) => {
    const html = render({}, batch);
    expect(html.match(/<strong>未记录/g)).toHaveLength(4);
    expect(html).not.toContain("<strong>0</strong>");
    expect(html).not.toContain("¥0.00");
    expect(html).not.toContain("<strong>人工复核</strong>");
    expect(html).toContain("不能据此认定通过、拒绝或已要求人工复核");
  });

  it.each([NaN, Infinity, -1, "100", true])("flags invalid numeric outcomes: %s", (value) => {
    const html = render({ total_score: value, suggested_limit: value, suggested_payment_term_days: value, final_admission: "future" });
    expect(html.match(/<strong>记录异常/g)).toHaveLength(4);
    expect(html).not.toContain("NaN");
    expect(html).not.toContain("Infinity");
  });

  it("shows exact amounts, integer terms, and independent review markers", () => {
    const html = render({ total_score: 85.5, rating: "AA", suggested_limit: 1234567.89, suggested_payment_term_days: 30,
      final_admission: "approve", review_required: true, monitoring_frequency: "月度", access_strategy: "有条件准入" });
    expect(html).toContain("¥1,234,567.89");
    expect(html).toContain("要求人工复核");
    expect(html).toContain("月度");
    expect(html).toContain("尚未代表额度获批或可用信");
    expect(html).toContain("账期不等同于授信有效期");
    expect(render({ suggested_payment_term_days: 1.5 })).toContain("<strong>记录异常</strong>");
    expect(render({ final_admission: "manual_review", review_required: false })).toContain("本次准入要求人工复核");
  });
});
