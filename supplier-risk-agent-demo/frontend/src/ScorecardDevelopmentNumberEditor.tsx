import { useId } from "react";
import ScorecardNumberInput from "./ScorecardNumberInput";
import { assessDevelopmentNumberDraft, developmentNumberFields, type DevelopmentNumberDraft } from "./scorecardDevelopmentNumberDraft";

export default function ScorecardDevelopmentNumberEditor({numbers,onChange}: {numbers:DevelopmentNumberDraft;onChange:(value:DevelopmentNumberDraft)=>void}) {
  const id=useId();
  const assessment=assessDevelopmentNumberDraft(numbers);
  return <section className="development-number-editor" aria-label="样本与分类参数">
    <p id={`${id}-guidance`}>样本数及天数须填写整数。清空表示尚未完成；明确填写0仅适用于成熟期或分类阈值。样本范围与分类规则固定到证据中，不能用默认数值代替客户口径确认。</p>
    <div className="development-fields">{developmentNumberFields.map(({key,label,min,max,step,help})=><label key={key}>
      <span>{label}</span><ScorecardNumberInput label={label} value={numbers[key]} min={min} max={max} step={step}
        describedBy={`${id}-guidance ${id}-${key}`} invalid={assessment.errors.some(error=>error.field===key)}
        onChange={value=>onChange({...numbers,[key]:value})}/><small id={`${id}-${key}`}>{help}</small>
    </label>)}</div>
    {assessment.errors.length>0 && <p role="alert" className="development-warning">{assessment.errors[0].message}</p>}
  </section>;
}
