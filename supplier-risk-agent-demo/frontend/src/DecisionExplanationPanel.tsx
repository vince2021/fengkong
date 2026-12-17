import RiskPolicyResult from "./RiskPolicyResult";
import type { DecisionExecution } from "./types";

const number = (value: unknown) => typeof value === "number" && Number.isFinite(value) ? String(value) : "未记录有效值";
const text = (value: unknown, fallback = "未记录") => typeof value === "string" && value.trim() ? value : fallback;
const actual = (value: unknown) => value == null ? "缺失" : typeof value === "string" || typeof value === "boolean" ? String(value) : typeof value === "number" ? number(value) : "复杂值请查看完整响应";

export default function DecisionExplanationPanel({ execution }: { execution: DecisionExecution }) {
  const { decision, assets } = execution;
  const scorecard = decision.scorecard_execution;
  const deductions = decision.main_deductions;
  return <section className="sandbox-readiness sandbox-explanation" aria-label="冻结决策解释依据">
    <header><div><h3>本次评级与额度的解释依据</h3><p>引用本次存储结果，模型 {assets.model.key} · {assets.model.version}；不使用当前配置重算历史结果。</p></div></header>
    <p>先查看指标分箱和权重，再核对主要扣分说明及风险贷策变化。各模型的分值口径可能不同，下列贡献值不能直接相加推导最终额度或评级；最终结果还受管线规则与准入策略影响。</p>
    {scorecard ? <details open>
      <summary>评分卡 {scorecard.code} · v{scorecard.version} · {scorecard.details.length} 项指标</summary>
      <p>原始分 {number(scorecard.raw_score)} · 归一化分 {number(scorecard.normalized_score)} · 刻度分 {number(scorecard.scaled_score)} · 缺失指标 {number(scorecard.missing_count)} 项</p>
      <p>评分刻度 {number(scorecard.score_scale.min)}—{number(scorecard.score_scale.max)}，{scorecard.score_scale.higher_is_better === true ? "高分表示更优" : scorecard.score_scale.higher_is_better === false ? "低分表示更优" : "方向未记录"}。该刻度不等同于违约概率。</p>
      <p>指标表可横向滚动，查看分箱分、权重及记录贡献值。</p>
      <div className="sandbox-explanation-table" tabIndex={0} role="region" aria-label="冻结评分卡指标明细（可横向滚动）"><table><thead><tr><th scope="col">指标与冻结版本</th><th scope="col">实际输入</th><th scope="col">命中分箱</th><th scope="col">分箱分</th><th scope="col">权重（%）</th><th scope="col">记录贡献值</th></tr></thead><tbody>{scorecard.details.map((item, index) => <tr key={`${item.indicator_code}-${index}`}><td><strong>{text(item.indicator_name)}</strong><small>{text(item.indicator_code)} @ {text(item.indicator_version)}</small><code>{text(item.field_path)}</code></td><td>{actual(item.actual_value)}<small>{item.missing === true ? "输入缺失" : item.missing === false ? "已有输入" : "缺失状态未记录"}</small></td><td>{text(item.bin_label)}<small>{item.bin_kind === "missing" ? "缺失分箱" : item.bin_kind === "category" ? "离散枚举" : item.bin_kind === "range" ? "数值区间" : "分箱类型未记录"}</small></td><td>{number(item.score)}</td><td>{number(item.weight)}</td><td>{number(item.weighted_score)}</td></tr>)}</tbody></table></div>
      <p>离散枚举将行业、企业类型、是/否等类别值归入预先配置的分箱；数值区间按边界分箱；缺失分箱记录没有取得输入时采用的处理。这里展示当时实际命中的分箱，不代表数据已通过客户真实性验收。</p>
    </details> : <p>本次结果未提供评分卡逐指标执行明细；可能使用其他模型或历史证据，不能推断未配置指标或没有扣分。请结合执行 Trace 核对。</p>}
    <details><summary>主要扣分说明 · {Array.isArray(deductions) ? `${deductions.length} 项记录` : "未记录"}</summary>
      {Array.isArray(deductions) && deductions.length ? <ul>{deductions.map((item, index) => <li key={index}>{typeof item === "string" ? item : <><strong>{text(item.indicator, "指标名称未记录")}</strong><span>记录分值 {number(item.points)} · {text(item.reason, "原因未记录")}</span><small>{text(item.evidence, "未记录独立证据说明")}</small></>}</li>)}</ul> : <p>{Array.isArray(deductions) ? "本次主要扣分列表为空，不代表所有风险或数据缺口均不存在。" : "历史结果未记录主要扣分说明，不补造原因。"}</p>}
    </details>
    {decision.risk_screening_policy ? <RiskPolicyResult policy={decision.risk_screening_policy} /> : <p>本次结果未记录风险贷策前后对比，不能据此认定未命中贷策；请核对规则实际执行证据和完整 Trace。</p>}
  </section>;
}
