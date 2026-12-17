import type { ModelScoringMethod } from "./types";
import { assessModelWeightDraft, dimensionLabels, type ModelWeightDraft } from "./modelWeightDraft";

export default function ModelWeightConfiguration({ method, scorecardSelected, weights, onChange }: {
  method?: ModelScoringMethod;
  scorecardSelected: boolean;
  weights: ModelWeightDraft;
  onChange: (weights: ModelWeightDraft) => void;
}) {
  const usage = scorecardSelected ? {
    label: "绑定评分卡", model_weights_used: false,
    description: "本次候选使用所选评分卡中的指标分箱和相对权重计算，模型层维度权重不参与评分。请在评分卡资产中调整指标权重，并重新完成开发验证。",
  } : method;
  const assessment = assessModelWeightDraft(weights);

  return <section className="model-weight-configuration" aria-label="评分方式与维度权重">
    <h3>评分方式与维度权重</h3>
    {usage ? <>
      <p className="model-scoring-method"><strong>{usage.label}</strong><span>{usage.description}</span></p>
      {usage.model_weights_used ? <>
        <div className="config-field-grid">{Object.entries(weights).map(([key, value]) => <label key={key}>
          <span>{dimensionLabels[key] ?? key}</span><div>
            <input aria-label={`${dimensionLabels[key] ?? key}权重`} aria-invalid={assessment.errors.some(error => error.field === key)} type="number" min="0" max="1" step="0.01" value={value}
              onChange={(event) => onChange({ ...weights, [key]: event.target.value === "" || !Number.isFinite(event.target.valueAsNumber) ? "" : event.target.valueAsNumber })} />
            <small>{value === "" ? "待填写" : `${(value * 100).toFixed(1)}%`}</small>
          </div>
        </label>)}</div>
        <p className={assessment.valid ? "model-weight-total valid" : "model-weight-total invalid"}>当前合计：{assessment.total === null ? "待完整填写" : `${(assessment.total * 100).toFixed(1)}%`} · {assessment.valid ? "符合权重要求" : "请检查范围与合计"}</p>
        <p className="model-weight-help">以小数配置，例如 0.4 表示 40%；单项为 0 至 1，合计必须为 100%。0 表示该维度不参与总分加权，仍保留模型原有资料与规则检查。保存草稿后须验证、独立审核及发布才生效。</p>
      </> : <>
        <p className="model-weight-help">{scorecardSelected ? "请在评分卡资产中配置指标权重，计算时按相对权重归一化。" : "请在模型资产的科创评分规则中查看基础、加分及扣分参数；修改后仍须完成验证及受控发布。"}</p>
        <details className="model-weight-metadata"><summary>查看保留的模型权重元数据</summary>
          <dl>{Object.entries(weights).map(([key, value]) => <div key={key}><dt>{dimensionLabels[key] ?? key}</dt><dd>{value === "" ? "待填写" : `${(value * 100).toFixed(1)}%`}</dd></div>)}</dl>
          <p>保留用于兼容既有模型配置；不作为当前评分贡献展示。</p>
        </details>
      </>}
      {assessment.errors.length > 0 && <div className="model-weight-errors" role="status">{assessment.errors.map(error => <p key={error.field ?? "total"}>{error.message}</p>)}{!usage.model_weights_used && <p>{scorecardSelected ? "保存仍须保留完整权重元数据；可取消评分卡绑定后补全尚未完成的维度输入。" : "当前基线权重元数据未完成，请重新加载或通过版本治理修正后再保存。"}</p>}</div>}
    </> : <p className="model-weight-help">当前服务尚未提供评分方式，请重新加载模型后确认实际评分参数。</p>}
  </section>;
}
