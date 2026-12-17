import type { ApprovalCase } from "./types";

const money = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY" });

// Compare the two amounts at the same precision used by the displayed CNY values.
function displayedCents(value: number) {
  return Number(money.formatToParts(value).filter(part => part.type === "integer" || part.type === "fraction")
    .map(part => part.value).join(""));
}

function valid(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0;
}

export default function ApprovalTermsSummary({ data }: { data: ApprovalCase["data"] }) {
  const { requested_limit: amount, requested_term_days: days, business_type: business } = data.approval_submit ?? {};
  const { suggested_limit: limit, suggested_payment_term_days: term } = data.credit_proposal ?? {};
  if (!valid(amount) || !valid(days) || !valid(limit) || !valid(term)
    || !Number.isSafeInteger(days) || !Number.isSafeInteger(term)) return null;

  const rating = data.scoring?.rating;
  const requestedCents = displayedCents(amount);
  const suggestedCents = displayedCents(limit);
  if (!Number.isSafeInteger(requestedCents) || !Number.isSafeInteger(suggestedCents)) return null;
  const cents = requestedCents - suggestedCents;
  const differences = [];
  if (cents) differences.push(`申请额度比建议${cents > 0 ? "高" : "低"} ${money.format(Math.abs(cents) / 100)}`);
  if (days !== term) differences.push(`申请账期比建议${days > term ? "长" : "短"} ${Math.abs(days - term)} 天`);

  return <section className="approval-terms" aria-label="申请与模型建议对比">
    <header><h3>申请与模型建议对比</h3>
      {typeof business === "string" && <span>{business}</span>}
      {typeof rating === "string" && rating.trim() && <strong>本次评级 {rating}</strong>}
    </header>
    <dl>
      <div><dt>申请额度</dt><dd>{money.format(amount)}</dd></div>
      <div><dt>模型建议额度</dt><dd>{money.format(limit)}</dd></div>
      <div><dt>申请账期</dt><dd>{days} 天</dd></div>
      <div><dt>模型建议账期</dt><dd>{term} 天</dd></div>
    </dl>
    <p className={cents > 0 || days > term ? "terms-excess" : undefined}>
      <strong>{differences.length ? differences.join("，") : "申请额度和账期均与模型建议一致"}。</strong>
      实际批准条款以最终审批为准。
    </p>
  </section>;
}
