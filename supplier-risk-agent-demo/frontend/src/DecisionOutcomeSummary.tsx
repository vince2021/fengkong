import type { DecisionExecution } from "./types";

const money = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY", maximumFractionDigits: 2 });
const admissions: Record<string, string> = { approve: "通过", reject: "拒绝", manual_review: "人工复核" };

function numeric(value: unknown, kind: "score" | "money" | "days") {
  if (value === null || value === undefined) return "未记录";
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0 || kind === "days" && !Number.isInteger(value)) return "记录异常";
  return kind === "money" ? money.format(value) : String(value);
}

function text(value: unknown) {
  return typeof value === "string" && value.trim() ? value : "未记录";
}

export default function DecisionOutcomeSummary({ decision, batch = false }: { decision: DecisionExecution["decision"]; batch?: boolean }) {
  const admission = decision.final_admission;
  const admissionLabel = admission == null ? "未记录" : admissions[admission] ?? "记录异常";
  return <section className="sandbox-outcome-summary" aria-label="决策结果与业务含义">
    <div className={batch ? "sandbox-job-metrics" : "sandbox-decision-metrics"}>
      <article><span>评分 / 评级</span><strong>{numeric(decision.total_score, "score")} / {text(decision.rating)}</strong><small>本次冻结模型与规则计算结果</small></article>
      <article><span>准入结论</span><strong>{admissionLabel}</strong><small>准入策略：{text(decision.access_strategy)}</small></article>
      <article><span>建议额度（元）</span><strong>{numeric(decision.suggested_limit, "money")}</strong><small>最终额度以独立授信审批为准</small></article>
      <article><span>建议账期（天）</span><strong>{numeric(decision.suggested_payment_term_days, "days")}</strong><small>账期不等同于授信有效期</small></article>
    </div>
    <div className="sandbox-outcome-guide">
      <h3>如何理解本次结果</h3>
      <p>{admission === "reject" ? "本次准入拒绝，不能转入授信申请；建议额度和账期即使有值，也不构成可用授信。" : admission === "manual_review" ? "本次准入要求人工复核，需核对资料与命中规则，再按授权流程审批。" : admission === "approve" ? "本次准入通过，可以按权限进入授信申请；尚未代表额度获批或可用信。" : "准入结论未完整记录，请核对冻结执行证据，不能据此认定通过、拒绝或已要求人工复核。"}</p>
      <p>复核标记：{decision.review_required === true ? "要求人工复核" : decision.review_required === false ? "未标记人工复核；仍需授信审批" : "未记录，不能推断无需复核"}。监控频率：{text(decision.monitoring_frequency)}。</p>
      <p>真实的 0 表示该项建议为零；“未记录”和“记录异常”不按零值解释。评分依据请结合冻结输入诊断、规则命中及执行 Trace 查看。</p>
    </div>
  </section>;
}
