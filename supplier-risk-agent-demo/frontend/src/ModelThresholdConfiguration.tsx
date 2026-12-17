import type { ModelThresholdDefinition, StrongRule } from "./types";
import { assessModelThresholdDraft, type ModelThresholdDraft } from "./modelThresholdDraft";

export default function ModelThresholdConfiguration({ definitions, baseline, thresholds, rules, scorecardSelected, onChange }: {
  definitions?: ModelThresholdDefinition[];
  baseline: Record<string, number>;
  thresholds: ModelThresholdDraft;
  rules: StrongRule[];
  scorecardSelected: boolean;
  onChange: (thresholds: ModelThresholdDraft) => void;
}) {
  const metadata = new Map((definitions ?? []).map(row => [row.key, row]));
  const assessment = assessModelThresholdDraft(thresholds, baseline, definitions);
  const rows = Object.entries(thresholds).map(([key, value]) => {
    const definition = metadata.get(key);
    const references = rules.filter(rule => rule.conditions.some(condition => condition.value_ref === `thresholds.${key}`));
    const scoringUsed = Boolean(definition?.native_scoring_used) && !scorecardSelected;
    return { key, value, definition, references, scoringUsed };
  });
  const editable = rows.filter(row => row.scoringUsed || row.references.length || !definitions);
  const retained = rows.filter(row => !editable.includes(row));

  return <section className="model-threshold-configuration" aria-label="模型阈值与引用范围">
    <h3>模型阈值与引用范围</h3>
    <p className="model-threshold-help">按字段单位配置评分或原生强规则的比较阈值。管线规则由独立版本管理，本页修改不会自动改写规则中的固定比较值；请在实际运行规则中核对条件及版本。</p>
    <div className="model-threshold-fields">{editable.map(row => {
      const label = row.definition?.label ?? row.key;
      const invalid = assessment.errors.some(error => error.field === row.key);
      const allowNegative = row.definition?.allow_negative ?? baseline[row.key] < 0;
      return <div className="model-threshold-field" key={row.key}>
        <label><span>{label}</span><small>{row.definition?.unit ?? "单位未声明，请核对模型定义"}</small>
          <input aria-label={`${label}阈值`} aria-invalid={invalid} type="number" min={allowNegative ? undefined : 0} step="any" value={row.value}
            onChange={event => onChange({ ...thresholds, [row.key]: event.target.value === "" || !Number.isFinite(event.target.valueAsNumber) ? "" : event.target.valueAsNumber })} />
        </label>
        <p>{row.scoringUsed ? "参与原生主评分" : "原生主评分不读取此项"}{row.references.length > 0 && `；原生规则 ${row.references.map(rule => `${rule.id}（${rule.enabled === false ? "已停用" : "已启用"}）`).join("、")}`}</p>
        {row.definition && <p className="model-threshold-purpose">{row.definition.purpose}</p>}
      </div>;
    })}</div>
    {retained.length > 0 && <details className="model-threshold-retained"><summary>查看保留参数 · 当前原生评分及强规则未引用 {retained.length} 项</summary>
      <p>保留用于兼容当前模型配置，不作为实际评分贡献。管线中的独立引用须在运行链中另行核对。</p>
      <dl>{retained.map(row => <div key={row.key}><dt>{row.definition?.label ?? row.key}</dt><dd>{row.value === "" ? "待填写" : row.value} · {row.definition?.unit ?? "单位未声明"}</dd></div>)}</dl>
    </details>}
    {assessment.errors.length > 0 && <div className="model-weight-errors" role="status">{assessment.errors.map(error => <p key={error.field ?? "fields"}>{error.message}</p>)}{retained.some(row => row.value === "") && <p>保留参数中有未完成输入，请恢复原评分方式或规则引用后补全再保存。</p>}</div>}
  </section>;
}
