import type { DecisionModelInputComparison } from "./types";

const states:Record<string,string>={available:"可用",missing:"缺失",invalid:"格式或分箱不匹配",unavailable:"不可用"};
function signed(value:number):string {return `${value>0 ? "+" : ""}${value}`;}

export default function ModelInputComparisonPanel({comparison}:{comparison:DecisionModelInputComparison}) {
  return <section className="model-input-comparison" aria-label="补数前后评分输入诊断">
    <h4>本次补数解决了什么</h4><p>同一固定模型与字段合同下，只读对比当前画像和未提交的合并草稿。</p>
    <div className="sandbox-supplement-table"><table><thead><tr><th>输入诊断</th><th>当前画像</th><th>合并草稿</th></tr></thead><tbody>
      <tr><th>可用输入</th><td>{comparison.before.available_count}/{comparison.before.total_count}</td><td>{comparison.after.available_count}/{comparison.after.total_count}</td></tr>
      <tr><th>输入覆盖</th><td>{(comparison.before.coverage_rate*100).toFixed(1)}%</td><td>{(comparison.after.coverage_rate*100).toFixed(1)}%</td></tr>
      <tr><th>阻断字段</th><td>{comparison.before.blocking_count}</td><td>{comparison.after.blocking_count}</td></tr>
      <tr><th>降级字段</th><td>{comparison.before.degraded_count}</td><td>{comparison.after.degraded_count}</td></tr>
    </tbody></table></div>
    <p>可用输入{signed(comparison.available_delta)}项 · 覆盖{signed(comparison.coverage_delta_percentage_points)}个百分点 · 解除阻断{comparison.resolved_blocking_fields.length}项 · 新增阻断{comparison.new_blocking_fields.length}项。</p>
    <p>{comparison.after.ready_for_scoring ? "草稿评分输入可计算" : "草稿评分输入仍有阻断"}；来源、规则和筛查仍须分别核对。</p>
    {comparison.new_blocking_fields.length>0 && <p role="alert">本次填写新增评分输入阻断，请核对下方字段口径或分箱匹配后再准备导入。</p>}
    {comparison.field_changes.length ? <details><summary>查看{comparison.field_changes.length}项输入状态变化</summary><div className="model-input-comparison-fields">{comparison.field_changes.map(change=><article key={`${change.field_path}:${change.field_index}`}>
      <strong>{change.label}</strong><code>{change.field_path}</code><p>当前：{states[change.before.status] ?? change.before.status}{change.before.blocking ? " · 阻断" : ""} → 草稿：{states[change.after.status] ?? change.after.status}{change.after.blocking ? " · 阻断" : ""}</p>
    </article>)}</div></details> : <p>本次修改没有改变评分输入的可用或阻断状态；具体值差异见上方。不能据此推断评分或业务结论不变。</p>}
    {comparison.limitations.map(note=><p key={note}>{note}</p>)}
    <details><summary>固定资产及诊断校验信息</summary><p>运行配置</p><code>{comparison.runtime_config_hash}</code><p>资产图</p><code>{comparison.asset_resolution_hash}</code><p>字段合同：{comparison.input_contract_version}</p><p>对比 SHA-256</p><code>{comparison.comparison_hash}</code></details>
  </section>;
}
