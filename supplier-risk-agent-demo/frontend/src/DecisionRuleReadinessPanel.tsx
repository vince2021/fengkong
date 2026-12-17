import type { DecisionRuleInputReadiness } from "./types";

const labels = {
  available: "已提供", missing: "缺失", invalid: "无效数值", ambiguous: "扁平名称冲突",
  provider_missing: "缺少前置运行阶段", deferred: "等待运行阶段产生",
};

export default function DecisionRuleReadinessPanel({ readiness, frozen = false }: {
  readiness: DecisionRuleInputReadiness; frozen?: boolean;
}) {
  const issues = readiness.conditions.filter((item) => item.status !== "inputs_available");
  return <section className="sandbox-readiness" aria-label={frozen ? "冻结规则输入诊断" : "规则输入依赖诊断"}>
    <header><div><h3>{frozen ? "冻结规则输入诊断" : "规则输入依赖诊断"}</h3><p>{readiness.condition_count} 个条件 · 静态输入 {readiness.static_available_count}/{readiness.static_dependency_count}{readiness.skipped_disabled_count ? ` · ${readiness.skipped_disabled_count} 条停用规则已排除` : ""}</p></div><strong>{readiness.status === "attention_required" ? "存在未覆盖依赖" : readiness.status === "runtime_pending" ? "派生输入待运行检查" : "静态依赖已提供"}</strong></header>
    <p>本区只检查依赖，不执行规则，也不新增业务阻断。评分输入100%仍可能缺少规则资料；未命中规则不能证明风险不存在。</p>
    {issues.length > 0 && <div className="sandbox-readiness-fields">{issues.map((condition, index) => <article key={`${condition.stage_index}-${condition.rule_code}-${index}`}>
      <code>{condition.rule_code} · 阶段{condition.stage_index + 1}</code><span>{condition.status === "expression_invalid" ? "表达式无效" : condition.status === "definition_missing" ? "规则定义缺失" : condition.status === "runtime_pending" ? "待运行检查" : "需补充/检查"}</span>
      <small>{condition.dependencies.filter((dependency) => dependency.status !== "available").map((dependency) => `${dependency.field_paths.join(" / ") || dependency.input_name}：${labels[dependency.status]}`).join("；")}</small>
    </article>)}</div>}
    <details><summary>规则依赖范围与明细</summary>{readiness.limitations.map((item) => <p key={item}>{item}</p>)}<code>{readiness.readiness_hash}</code><pre>{JSON.stringify(readiness.conditions, null, 2)}</pre></details>
  </section>;
}
