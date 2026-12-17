import type { DecisionExecution } from "./types";

type Props = { stages: DecisionExecution["trace"]["pipeline"]["stages"] };
const labels = {evaluated: "已求值", degraded: "求值降级", skipped_disabled: "已停用", skipped_first_hit: "首条命中后跳过", skipped_invalid_strategy: "规则集策略无效"};
const errors: Record<string, string> = {
  RULE_INPUT_MISSING: "输入缺失", RULE_NULL_RESULT: "表达式结果为空", RULE_EXPRESSION_INVALID: "表达式无效",
  RULE_ARITHMETIC_ERROR: "算术异常", RULE_INPUT_INVALID: "输入类型无效", RULE_COMPARISON_INVALID: "比较类型无效",
  RULE_OPERATOR_INVALID: "比较运算符无效", RULE_NON_FINITE_RESULT: "结果不是有限数值",
};

export default function DecisionRuleExecutionPanel({ stages }: Props) {
  const ruleStages = stages.filter((stage) => stage.rule_set_code);
  const checked = ruleStages.filter((stage) => stage.output.evaluation_evidence);
  const degraded = checked.reduce((sum, stage) => sum + stage.output.evaluation_evidence!.degraded_count, 0);
  const skippedInvalid = checked.reduce((sum, stage) => sum + stage.output.evaluation_evidence!.skipped_invalid_strategy_count, 0);
  return <section className="sandbox-readiness" aria-label="规则实际执行证据">
    <header><div><h3>规则实际执行证据</h3><p>{checked.length}/{ruleStages.length} 个规则阶段有完整求值轨迹</p></div><strong>{degraded || skippedInvalid ? `${degraded + skippedInvalid} 条规则求值异常/降级` : checked.length !== ruleStages.length ? "历史证据不完整" : ruleStages.length ? "已记录命中与未命中" : "本管线无规则阶段"}</strong></header>
    <p>正常未命中、缺失输入、求值异常和策略跳过分别留痕。异常仍沿用规则降级处理；未命中或跳过不能证明风险不存在。</p>
    {ruleStages.map((stage) => {
      const evidence = stage.output.evaluation_evidence;
      return <details key={`${stage.index}-${stage.rule_set_code}`} open={Boolean(evidence && (evidence.degraded_count || evidence.skipped_invalid_strategy_count))}>
        <summary>阶段{stage.index + 1} · {stage.rule_set_code} · {evidence ? `已求值 ${evidence.evaluated_count} / 命中 ${evidence.triggered_count} / 降级 ${evidence.degraded_count} / 跳过 ${evidence.skipped_disabled_count + evidence.skipped_first_hit_count + evidence.skipped_invalid_strategy_count}` : "历史记录未提供逐规则求值证据"}</summary>
        {evidence && <div className="sandbox-readiness-fields">{evidence.rules.map((rule, index) => <article key={`${rule.code}-${index}`}>
          <code>{rule.code} · v{rule.version}</code><span>{labels[rule.evaluation_status]}{rule.triggered === null ? "" : rule.triggered ? " · 命中" : " · 未命中"}</span>
          {rule.conditions.map((condition, conditionIndex) => <small key={conditionIndex}>{condition.label || condition.expression}：{condition.error_code ? `${errors[condition.error_code] ?? condition.error_code}${condition.missing_inputs.length ? `（${condition.missing_inputs.join("、")}）` : ""}` : condition.matched ? "条件命中" : "条件未命中"}</small>)}
        </article>)}</div>}
      </details>;
    })}
  </section>;
}
