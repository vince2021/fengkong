import type { FacilitySummary } from "./types";

const money = new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const wan = (value: number) => (value / 10000).toFixed(2);

export default function FacilityExposureSummary({ summary }: { summary: FacilitySummary }) {
  return <section aria-label="授信余额与风险敞口">
    <div className="facility-metric-grid">
      <Metric label="可用授信账户" value={String(summary.active_facilities)} suffix="笔" />
      <Metric label="生效批准额度" value={wan(summary.approved_limit)} suffix="万元" />
      <Metric label="全部待回款余额" value={wan(summary.used_limit)} suffix="万元" tone="amber" />
      <Metric label="可新增占用额度" value={wan(summary.available_limit)} suffix="万元" tone="teal" />
      <Metric label="未闭环预警" value={String(summary.unresolved_alerts)} suffix="条" tone={summary.critical_alerts ? "red" : "blue"} />
    </div>
    <p className="muted">待回款余额包含全部台账的未结余额；批准额度和可新增占用额度仅统计实际未到期的生效账户。</p>
    <p className="muted">生效未结 {money.format(summary.active_used_limit)} 元 · 冻结未结 {money.format(summary.frozen_used_limit)} 元 · 到期未结 {money.format(summary.expired_used_limit)} 元 · 受限未结合计 {money.format(summary.restricted_used_limit)} 元。冻结后已到期的余额归入到期项，避免重复计算。</p>
    {(summary.closed_used_limit > 0 || summary.other_used_limit > 0) && <p role="alert">存在需核对的异常余额：关闭台账 {money.format(summary.closed_used_limit)} 元，其他状态 {money.format(summary.other_used_limit)} 元；已计入全部待回款余额。</p>}
  </section>;
}

function Metric({ label, value, suffix, tone = "blue" }: { label: string; value: string; suffix: string; tone?: string }) {
  return <div className={`facility-metric ${tone}`}><span>{label}</span><strong>{value}<small>{suffix}</small></strong><i /></div>;
}
