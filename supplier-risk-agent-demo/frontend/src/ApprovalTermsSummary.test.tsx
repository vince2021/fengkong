import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import ApprovalTermsSummary from "./ApprovalTermsSummary";

function render(amount: unknown, limit: unknown, days = 45, term = 15) {
  return renderToStaticMarkup(<ApprovalTermsSummary data={{
    approval_submit: { requested_limit: amount, requested_term_days: days },
    credit_proposal: { suggested_limit: limit, suggested_payment_term_days: term },
    scoring: { rating: "BB" },
  }} />);
}

it("flags a longer term even when the application requests less money", () => {
  const html = render(100.01, 100.02);
  expect(html).toContain("本次评级 BB");
  expect(html).toContain("申请额度比建议低 ¥0.01，申请账期比建议长 30 天");
  expect(html).toContain("terms-excess");
});

it("compares displayed cents and handles a zero recommendation", () => {
  expect(render(1.005, 1, 0, 0)).toContain("申请额度比建议高 ¥0.01");
  expect(render(500, 0, 0, 30)).toContain("申请额度比建议高 ¥500.00，申请账期比建议短 30 天");
  expect(render(0.1 + 0.2, 0.3, 30, 30)).toContain("均与模型建议一致");
});

it("does not claim a match for incomplete or invalid terms", () => {
  expect(render(null, 0)).toBe("");
  expect(render(0, NaN)).toBe("");
  expect(render(0, 0, 1.5)).toBe("");
});
