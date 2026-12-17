import { useId } from "react";
import ScorecardNumberInput from "./ScorecardNumberInput";
import { assessValidationThresholdDraft, thresholdFields, thresholdSwitches, type ValidationThresholdDraft } from "./scorecardValidationThresholdDraft";

export default function ScorecardValidationThresholdEditor({ thresholds, onChange }: {
  thresholds: ValidationThresholdDraft; onChange: (value: ValidationThresholdDraft) => void;
}) {
  const id = useId();
  const assessment = assessValidationThresholdDraft(thresholds);
  return <details className="validation-thresholds" open>
    <summary><div><strong>机构验证门槛</strong><span>AUC、KS、Brier、PSI、覆盖率和群体差异</span></div><b>配置模板</b></summary>
    <p id={`${id}-guidance`}>最低门槛用于要求能力下限，最高门槛用于限制误差或漂移。清空表示尚未完成，填写 0 才表示零门槛；机构发布策略须独立复核，数值合法不等于适合客户上线。</p>
    <div className="threshold-switches">{thresholdSwitches.map(([key, label]) => <label key={key}><input type="checkbox" checked={thresholds[key] === true} onChange={event => onChange({ ...thresholds, [key]: event.target.checked })} />{label}</label>)}</div>
    <div className="threshold-fields">{thresholdFields.map(({ key, label, step, max, help }) => <label key={key}>
      <span>{label}</span><ScorecardNumberInput label={label} min={0} max={max} step={step} value={thresholds[key]}
        invalid={assessment.errors.some(error => error.field === key)} describedBy={`${id}-guidance ${id}-${key}`}
        onChange={value => onChange({ ...thresholds, [key]: value })} /><small id={`${id}-${key}`}>{help}</small>
    </label>)}</div>
    {assessment.errors.length > 0 && <p role="alert" className="development-warning">{assessment.errors[0].message}</p>}
  </details>;
}
