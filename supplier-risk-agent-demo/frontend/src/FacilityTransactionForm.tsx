import type { CreditFacility } from "./types";

type TransactionType = "drawdown" | "repayment";
type TransactionFacility = Pick<CreditFacility, "status" | "expires_at" | "used_limit" | "available_limit">;
const amountFormat = new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function facilityTransactionAvailability(facility: TransactionFacility, now = Date.now()) {
  return {
    drawdown: facility.status === "active" && Date.parse(facility.expires_at ?? "") > now && facility.available_limit > 0,
    repayment: ["active", "frozen", "expired"].includes(facility.status) && facility.used_limit > 0,
  };
}

export default function FacilityTransactionForm({ facility, transactionType, amount, transactionRef, reason, busy, pendingConfirmation = false, recoveryError = "", onTypeChange, onAmountChange, onRefChange, onReasonChange, onSubmit }: {
  facility: TransactionFacility; transactionType: TransactionType; amount: number; transactionRef: string; reason: string; busy: boolean;
  pendingConfirmation?: boolean; recoveryError?: string;
  onTypeChange: (value: TransactionType) => void; onAmountChange: (value: number) => void;
  onRefChange: (value: string) => void; onReasonChange: (value: string) => void; onSubmit: () => void;
}) {
  const availability = facilityTransactionAvailability(facility);
  const maximum = transactionType === "repayment" ? facility.used_limit : facility.available_limit;
  const allowed = availability[transactionType];
  const editingLocked = busy || pendingConfirmation || Boolean(recoveryError);
  return <div className="facility-action-module transaction">
    <header><i>01</i><div><h3>额度交易</h3><p>处理额度占用与存量回款</p></div></header>
    <p className="muted">{pendingConfirmation ? "此交易结果尚待核对，重试沿用原交易号、金额和版本；已入账的交易不会重复记账。切换页面或刷新后可继续核对。" : facility.status === "closed" ? "授信已关闭，仅可查看历史流水。" : !availability.drawdown ? "当前不可新增占用，存量余额仍可归还；回款不会解冻或延长有效期。" : "新增占用不得超过可用额度；归还不得超过已用余额。"}</p>
    {recoveryError && <p role="alert">{recoveryError}</p>}
    <div className="action-form-grid">
      <select aria-label="额度交易类型" value={transactionType} disabled={editingLocked} onChange={(event) => onTypeChange(event.target.value as TransactionType)}>
        <option value="drawdown" disabled={!availability.drawdown}>额度占用</option>
        <option value="repayment" disabled={!availability.repayment}>额度归还</option>
      </select>
      <input aria-label="额度交易金额" type="number" min="0.01" max={Math.max(0, maximum)} step="0.01" value={amount} disabled={editingLocked || !allowed} onChange={(event) => onAmountChange(Number(event.target.value))} placeholder="金额" />
      <input aria-label="业务交易号" value={transactionRef} disabled={editingLocked || !allowed} onChange={(event) => onRefChange(event.target.value)} placeholder="业务交易号（留空自动生成）" />
      <input aria-label="额度交易原因" value={reason} disabled={editingLocked || !allowed} onChange={(event) => onReasonChange(event.target.value)} placeholder="交易原因" />
    </div>
    {!pendingConfirmation && allowed && <p className="muted">本次最多可{transactionType === "repayment" ? "归还" : "占用"} {amountFormat.format(maximum)} 元，以提交时的服务端余额为准。</p>}
    {!pendingConfirmation && transactionType === "repayment" && facility.used_limit === 0 && <p className="muted">当前没有已用余额可归还。</p>}
    <button disabled={busy || Boolean(recoveryError) || (!pendingConfirmation && (!allowed || !Number.isFinite(amount) || amount < 0.01 || amount > maximum || reason.trim().length < 2))} onClick={onSubmit}>{busy ? "处理中…" : pendingConfirmation ? "使用原交易号核对结果" : transactionType === "repayment" ? "确认回款归还" : "提交额度占用"}</button>
  </div>;
}
