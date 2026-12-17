import type { DecisionModelInputReadiness } from "./types";

const policies: Record<string, string> = {
  required: "必须补齐", configured_missing_bin: "按已配置缺失分箱计分",
  neutral_50_and_completeness_review: "中性50分，降低完整度并进入模型复核判断",
  default_zero: "缺失默认0，不计为已提供",
  engine_default_not_observed: "使用引擎默认值，不计为已提供",
  transaction_indicators_unavailable: "交易指标按不可用处理",
};
const statusLabels = { available: "已提供", missing: "缺失", invalid: "无效/未命中分箱", unavailable: "模型暂不使用" };
const reasons:Record<string,string> = {FIELD_TYPE_INVALID:"实际值类型或有限性不正确",NO_MATCHING_BIN:"类型可用，但未命中已配置分箱",FIELD_REQUIRED:"缺少必需资料"};

export default function DecisionInputReadinessPanel({ readiness, frozen = false, qualityBlocked = false }: {
  readiness: DecisionModelInputReadiness; frozen?: boolean; qualityBlocked?: boolean;
}) {
  const issues = readiness.fields.filter((field) => field.status !== "available");
  return <section className="sandbox-readiness" aria-label={frozen ? "冻结模型输入诊断" : "模型输入预检结果"}>
    <header><div><h3>{frozen ? "冻结模型输入诊断" : "模型输入预检"}</h3><p>{readiness.model_kind} · 评分输入覆盖 {readiness.available_count}/{readiness.total_count}（{(readiness.coverage_rate * 100).toFixed(0)}%）</p></div><strong>{!readiness.ready_for_scoring ? "评分输入阻断" : qualityBlocked ? "来源质量门禁阻断" : issues.length ? "可计算 · 存在降级" : "评分输入就绪"}</strong></header>
    <p>{frozen ? "根据执行当时的输入与资产生成诊断；本次查看不重新计算或创建审批。可计算不等于授信已批准。" : "预检只读，不产生决策、灰度路由或审批。可计算不等于授信已批准；实际执行会重新检查最终路由资产。"}</p>
    {qualityBlocked && <p role="status">平台要求的输入质量证据尚未通过，请补充有效导入批次。</p>}
    {issues.length > 0 && <div className="sandbox-readiness-fields">{issues.map((field, index) => <article key={`${field.field_path}-${index}`}><div>{field.field_contract && <strong>{field.field_contract.label}</strong>}<code>{field.field_path}</code></div><span>{statusLabels[field.status]}{field.blocking ? " · 阻断" : ""}</span><small>{field.blocking ? reasons[field.reason ?? ""] ? `${reasons[field.reason ?? ""]}，修正后重新预检` : "补齐或修正后重新预检" : policies[field.missing_policy] ?? field.missing_policy}</small>{field.field_contract && <small>{field.field_contract.note}</small>}</article>)}</div>}
    <details className="sandbox-input-contract"><summary>字段用途与导入口径（{readiness.total_count}项）</summary>
      <p>按当前模型版本说明输入口径；同一字段可被多处评分使用。这里只说明，不自动换算或填值。JSON保留数值与布尔类型，CSV叶子字段不会自动转为数值或布尔值；导入后应重新预检。</p>
      {readiness.input_contract_version && <p>说明版本：{readiness.input_contract_version}</p>}
      <div className="sandbox-supplement-table"><table><thead><tr><th>字段 / 用途</th><th>类型 / 单位 / 填写口径</th><th>识别值 / 导入目标</th><th>依据与确认状态</th></tr></thead><tbody>{readiness.fields.map((field,index) => {
        const contract = field.field_contract;
        return <tr key={`${field.field_path}-${index}`}><td><strong>{contract?.label ?? field.field_path}</strong><code>{field.field_path}</code><p>{contract?.purpose ?? "此证据未提供字段用途说明"}</p><small>{statusLabels[field.status]}</small></td><td>{field.expected_type} · {contract?.unit ?? "未声明单位 / 不适用"}<p>{contract?.note ?? "此证据未提供口径；请按该版本模型及客户合同确认"}</p></td><td><p>{contract?.recognized_values.length ? `识别值：${contract.recognized_values.join("、")}` : "未列出枚举值 / 不适用"}</p><code>{contract?.import_target ?? "未声明导入目标，需确认来源映射"}</code></td><td>{contract ? contract.definition_status === "documented" ? "已有模型定义" : "待客户与模型团队确认" : "历史证据未提供合同"}<p>{contract?.source_basis ?? "不能用当前说明补造历史合同"}</p></td></tr>;
      })}</tbody></table></div>
    </details>
    <details><summary>诊断范围与证据</summary>{readiness.limitations.map((item) => <p key={item}>{item}</p>)}<code>{readiness.readiness_hash}</code><pre>{JSON.stringify(readiness.fields, null, 2)}</pre></details>
  </section>;
}
