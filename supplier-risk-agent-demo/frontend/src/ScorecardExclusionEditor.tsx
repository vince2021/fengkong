import { useId } from "react";
import { assessExclusionDrafts, emptyExclusionDraft, type ExclusionValueType, type ScorecardExclusionDraft } from "./scorecardExclusionDraft";

export default function ScorecardExclusionEditor({rules,onChange}: {rules:ScorecardExclusionDraft[];onChange:(rules:ScorecardExclusionDraft[])=>void}) {
  const id=useId();const assessment=assessExclusionDrafts(rules);
  const change=(index:number,next:ScorecardExclusionDraft)=>onChange(rules.map((rule,i)=>i===index?next:rule));
  return <section className="development-exclusions" aria-label="样本排除规则">
    <header><strong>样本排除规则</strong><button className="secondary-button" disabled={rules.length>=50} onClick={()=>onChange([...rules,emptyExclusionDraft()])}>新增规则</button></header>
    <p id={`${id}-guidance`}>用于剔除不属于本次验证范围的样本，不修改企业资料或正式准入规则。各集合在标签、成熟期和观察窗口过滤前执行；多规则首次命中即排除，统计不会重复计数。数字0、布尔false和文本false分别比较；文本区分大小写和空格。</p>
    <p>缺失包含字段未提供或null；不等于条件也会排除缺失值与其他类型。请独立确认样本取舍，避免仅保留表现好的企业。</p>
    {rules.map((rule,index)=>{
      const missing=["is_missing","not_missing"].includes(rule.operator);
      const error=assessment.errors.find(item=>item.index===index);
      return <fieldset className="exclusion-rule-editor" key={index}><legend>排除规则 {index+1}</legend><div className="exclusion-rule-fields">
        <label><span>字段路径</span><input aria-label={`排除字段 ${index+1}`} value={rule.field_path} onChange={event=>change(index,{...rule,field_path:event.target.value})}/></label>
        <label><span>运算符</span><select aria-label={`排除运算符 ${index+1}`} value={rule.operator} onChange={event=>change(index,{...rule,operator:event.target.value as ScorecardExclusionDraft["operator"],...(event.target.value==="in"?{value_type:"json" as const,value_text:""}:{})})}>
          <option value="equals">等于</option><option value="not_equals">不等于</option><option value="in">属于列表</option><option value="is_missing">缺失</option><option value="not_missing">非缺失</option></select></label>
        <label><span>比较值类型</span><select aria-label={`排除值类型 ${index+1}`} disabled={missing || rule.operator==="in"} value={rule.value_type} onChange={event=>change(index,{...rule,value_type:event.target.value as ExclusionValueType,value_text:""})}>
          <option value="text">文本</option><option value="number">数字</option><option value="boolean">布尔</option><option value="null">明确null</option><option value="json">JSON值或列表</option></select></label>
        <label className="exclusion-value"><span>{rule.operator==="in"?"JSON列表":"比较值"}</span>{missing || rule.value_type==="null" ? <span>{missing?"不需要比较值":"明确比较null，不自动作为false或0"}</span> : rule.value_type==="boolean" ? <select aria-label={`排除值 ${index+1}`} aria-describedby={`${id}-guidance`} value={rule.value_text} onChange={event=>change(index,{...rule,value_text:event.target.value})}><option value="">请选择布尔值</option><option value="true">true</option><option value="false">false</option></select> : <input aria-label={`排除值 ${index+1}`} aria-describedby={`${id}-guidance`} aria-invalid={Boolean(error)} value={rule.value_text} placeholder={rule.value_type==="json"?'例如 ["注销", "吊销"]':rule.value_type==="number"?"例如 0":"按实际文本填写"} onChange={event=>change(index,{...rule,value_text:event.target.value})}/>}</label>
        <label className="exclusion-reason"><span>排除原因</span><input aria-label={`排除原因 ${index+1}`} value={rule.reason} onChange={event=>change(index,{...rule,reason:event.target.value})}/></label>
        <button className="secondary-button" aria-label={`删除排除规则 ${index+1}`} onClick={()=>onChange(rules.filter((_,i)=>i!==index))}>删除</button>
      </div>{error && <p role="alert" className="development-warning">{error.message}</p>}</fieldset>;
    })}
  </section>;
}
