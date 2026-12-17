import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import FacilityTransactionForm, { facilityTransactionAvailability } from "./FacilityTransactionForm";

const callbacks = { onTypeChange() {}, onAmountChange() {}, onRefChange() {}, onReasonChange() {}, onSubmit() {} };
const active = { status: "active" as const, expires_at: "2099-01-01T00:00:00Z", used_limit: 200, available_limit: 800 };
const input = { transactionType: "repayment" as const, amount: 100, transactionRef: "RECEIPT-001", reason: "回款归还", busy: false };

describe("facility repayment controls", () => {
  it.each(["frozen", "expired"] as const)("offers repayment but blocks new usage for %s facilities", (status) => {
    const html = renderToStaticMarkup(<FacilityTransactionForm facility={{ ...active, status }} {...input} {...callbacks} />);
    expect(html).toContain('<option value="drawdown" disabled="">');
    expect(html).toContain('<option value="repayment" selected="">');
    expect(html).toContain('<button>确认回款归还</button>');
    expect(html).toContain('max="200"');
    expect(html).toContain("200.00");
    expect(html).toContain("回款不会解冻或延长有效期");
  });

  it("blocks new usage at the actual expiry time before the scan changes status", () => {
    const expires_at = "2026-10-27T00:00:00Z";
    expect(facilityTransactionAvailability({ ...active, expires_at }, Date.parse(expires_at))).toEqual({ drawdown: false, repayment: true });
    const html = renderToStaticMarkup(<FacilityTransactionForm facility={{ ...active, expires_at: "2000-01-01T00:00:00Z" }} {...input} {...callbacks} />);
    expect(html).toContain('<button>确认回款归还</button>');
  });

  it("prevents repayment beyond the balance and on closed or settled facilities", () => {
    for (const facility of [{ ...active, status: "closed" as const }, { ...active, used_limit: 0 }, active]) {
      const html = renderToStaticMarkup(<FacilityTransactionForm facility={facility} {...input} amount={201} {...callbacks} />);
      expect(html).toContain('<button disabled="">确认回款归还</button>');
    }
  });

  it("allows an unchanged pending command to be checked even after settlement or closure", () => {
    const html = renderToStaticMarkup(<FacilityTransactionForm facility={{ ...active, status: "closed", used_limit: 0 }} {...input} pendingConfirmation {...callbacks} />);
    expect(html).toContain('<button>使用原交易号核对结果</button>');
    expect(html).toContain("沿用原交易号、金额和版本");
    expect(html).toMatch(/aria-label="业务交易号" disabled=""/);
  });

  it("blocks both new and pending requests when recovery cannot be read", () => {
    const html = renderToStaticMarkup(<FacilityTransactionForm facility={active} {...input} pendingConfirmation recoveryError="待核对记录无效" {...callbacks} />);
    expect(html).toContain('<button disabled="">使用原交易号核对结果</button>');
    expect(html).toContain('role="alert"');
  });
});
