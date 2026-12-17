import type { DecisionScreeningInputEvidence } from "./types";

const errors: Record<string, string> = {
  INDICATOR_INPUT_MISSING: "输入缺失", INDICATOR_NULL_RESULT: "表达式结果为空",
  INDICATOR_DEPENDENCY_UNAVAILABLE: "依赖指标不可用", INDICATOR_EXPRESSION_INVALID: "表达式无效",
  INDICATOR_ARITHMETIC_ERROR: "算术异常", INDICATOR_NON_FINITE_VALUE: "数值不是有限数",
  INDICATOR_VALUE_OR_SCORING_INVALID: "输入类型或分箱配置无效",
  INDICATOR_INPUT_TYPE_INVALID: "输入类型不符合筛查口径",
};

export default function DecisionScreeningReadinessPanel({ evidence, frozen = false }: {
  evidence: DecisionScreeningInputEvidence; frozen?: boolean;
}) {
  const issues = evidence.indicators.filter((item) => item.evaluation_status !== "evaluated");
  return <section className="sandbox-readiness" aria-label={frozen ? "冻结筛查输入诊断" : "筛查输入预检结果"}>
    <header><div><h3>{frozen ? "筛查实际求值诊断" : "筛查输入预检"}</h3><p>固定指标求值 {evidence.evaluated_count}/{evidence.total_count} · 诊断模式</p></div>
      <strong>{evidence.status === "not_applicable" ? "本管线无筛查阶段" : evidence.status === "evidence_incomplete" ? "筛查证据不完整" : issues.length ? `${issues.length} 个指标降级` : "当前引擎求值完成"}</strong>
    </header>
    <p>{frozen ? "根据本次实际筛查输出留痕。" : "复用冻结指标求值器，只读检查缺失和异常；不执行模型评分或规则动作。"}诊断不改变准入政策，已求值不代表风险不存在。</p>
    {issues.length > 0 && <div className="sandbox-readiness-fields">{issues.map((item) => <article key={item.indicator_code}>
      <code>{item.indicator_code} · v{item.version}</code><span>{item.name} · {errors[item.error_code ?? ""] ?? item.evaluation_status}</span>
      <small>{item.missing_inputs.length ? `补充/检查：${item.missing_inputs.join("、")}；` : "检查输入与指标配置；"}按 missing_score={item.missing_score} 降级</small>
      {item.error_code === "INDICATOR_INPUT_TYPE_INVALID" && <small>按字段合同修正原始类型：数值使用JSON数字，布尔使用true/false；次数型联合指标保留真实次数。字符串和对象不会自动转换为风险信号。</small>}
    </article>)}</div>}
    <details><summary>筛查诊断范围与证据</summary>{evidence.limitations.map((item) => <p key={item}>{item}</p>)}<code>{evidence.readiness_hash}</code></details>
  </section>;
}
