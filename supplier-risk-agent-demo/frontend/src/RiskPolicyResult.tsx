import type { RiskScreeningPolicyHit, RiskScreeningPolicyResult, RiskScreeningStrategySnapshot } from "./types";

const money = new Intl.NumberFormat("zh-CN", {style:"currency",currency:"CNY",maximumFractionDigits:2});
const finite = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value);
const primitive = (value: unknown) => typeof value === "string" || typeof value === "boolean" || finite(value) ? String(value) : "未记录有效值";

function describeAction(type:string,value:unknown):string {
  switch(type) {
    case "limit_multiplier_cap": return finite(value) && value>=0 && value<=1 ? `本阶段进入额度的上限比例 ${Number((value*100).toFixed(4))}%` : "额度上限比例无效，须核对原轨迹";
    case "limit_cap_ratio": return finite(value) && value>=0 && value<=1 ? `申请额度的上限比例 ${Number((value*100).toFixed(4))}%` : "额度上限比例无效，须核对原轨迹";
    case "payment_term_days_cap":
    case "term_cap_days": return finite(value) && Number.isInteger(value) && value>=0 ? `账期上限 ${value} 天` : "账期上限无效，须核对原轨迹";
    case "rating_notch_down": return finite(value) && Number.isInteger(value) && value>=0 ? `评级下调 ${value} 档` : "评级下调值无效，须核对原轨迹";
    case "score_adjustment": return finite(value) && value<0 ? `评分扣减 ${-value} 分` : "评分调整未提供有效负数，须核对原轨迹";
    case "rating_override": return `评级收紧目标 ${primitive(value)}`;
    case "risk_segment_override": return `风险分层收紧目标 ${primitive(value)}`;
    case "access_strategy": return `准入策略 ${primitive(value)}`;
    case "monitoring_frequency": return `监控频率 ${primitive(value)}`;
    case "review_required": return value===true ? "要求人工复核" : value===false ? "此动作不追加人工复核要求" : "人工复核要求无效，须核对原轨迹";
    case "severity": return `风险严重度 ${primitive(value)}`;
    default: return `未识别动作 ${type}：${primitive(value)}，须核对原轨迹`;
  }
}

export function policyActionDescriptions(hit:RiskScreeningPolicyHit):string[] {
  // New traces preserve the ordered action list, including repeated action types.
  // Historical traces only have the mapping; do not invent absent actions.
  const actions = hit.actions ?? Object.entries(hit.action ?? {}).map(([type,value])=>({type,value}));
  return actions.length ? actions.map(action=>describeAction(action.type,action.value)) : ["本次轨迹未记录执行动作"];
}

function Snapshot({label,value}:{label:string;value:Partial<RiskScreeningStrategySnapshot>}) {
  return <span><small>{label}</small><strong>{value.rating ?? "评级未记录"} · {value.access_strategy ?? "准入未记录"}</strong>
    <b>{finite(value.suggested_limit) ? money.format(value.suggested_limit) : "额度未记录"} / {finite(value.suggested_payment_term_days) ? `${value.suggested_payment_term_days} 天` : "账期未记录"}</b>
    {finite(value.total_score) && <small>本阶段评分 {value.total_score} 分</small>}</span>;
}

export default function RiskPolicyResult({policy}:{policy:RiskScreeningPolicyResult}) {
  const effects=policy.stage_effects ?? [];
  return <div className={`risk-policy-result ${policy.changed ? "changed" : "stable"}`} aria-label="企业风险贷策执行结果">
    <header><div><span>POST-SCORE POLICY</span><strong>企业风险贷策收紧</strong></div><b>{policy.hits.length ? `${policy.hits.length} 条命中` : "未命中"}</b></header>
    {policy.execution_source === "decision_pipeline" && <p>本次执行管线：{policy.pipeline_code} @ {policy.pipeline_version}。规则动作采用本次执行轨迹，最终结论以完整管线结果为准。</p>}
    {effects.length>1 ? effects.map(effect=><section key={effect.stage_index} aria-label={`筛查阶段${effect.stage_index+1}`}>
      <p>阶段{effect.stage_index+1} · {effect.rule_set.code} @ {effect.rule_set.version}</p>
      <div className="risk-policy-before-after"><Snapshot label="本阶段调整前" value={effect.before}/><i>→</i><Snapshot label="本阶段调整后" value={effect.after}/></div>
    </section>) : <div className="risk-policy-before-after"><Snapshot label="筛查调整前" value={policy.before}/><i>→</i><Snapshot label="筛查调整后" value={policy.after}/></div>}
    {policy.hits.length>0 && <div className="risk-policy-hits">{policy.hits.map((hit,index)=><article key={`${hit.stage_index ?? "legacy"}-${hit.id}-${index}`}>
      <span>{hit.id}{hit.rule_version != null ? ` @ ${hit.rule_version}` : " · 历史轨迹未提供规则版本"}</span><strong>{hit.name}</strong>
      {hit.rule_set?.code && <small>阶段{(hit.stage_index ?? 0)+1} · {hit.rule_set.code} @ {hit.rule_set.version ?? "未记录"}</small>}
      <code>{hit.expression}</code><ul>{policyActionDescriptions(hit).map((description,actionIndex)=><li key={actionIndex}>{description}</li>)}</ul>
    </article>)}</div>}
    <p>动作声明与实际变化分别展示；多条命中按执行规则收紧。评分扣减不等于固定下调评级档数；未声明动作不补造默认值。</p>
    {policy.formula && <p>{policy.formula}</p>}
  </div>;
}
