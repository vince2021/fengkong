import ScorecardInputContractEditor from "./ScorecardInputContractEditor";
import ScorecardInputContractSummary from "./ScorecardInputContractSummary";
import type { ScorecardIndicatorBinding, ScorecardInputContract } from "./types";

type Binding = {field_path:string;data_type:"numeric"|"boolean";input_contract:ScorecardInputContract};
function object(value:unknown):value is Record<string,unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

/** Edits only explicit direct-field contracts, leaving bins and other JSON intact. */
export default function ScreeningInputContractPanel({definition,editable=false,onChange}: {
  definition:Record<string,unknown>;editable?:boolean;onChange?:(value:Record<string,unknown>)=>void;
}) {
  const scoring=definition.scoring_json;
  if (!object(scoring)) return <p>请先在JSON中提供有效的筛查分箱配置，再配置输入口径。</p>;
  if (definition.layer !== "atomic") return <p>派生与复合层由表达式及依赖计算，不从表达式名称推断手工供数路径。请在相应原子指标中声明原始资料合同。</p>;
  const composite=scoring.type === "composite_boolean" && Array.isArray(scoring.input_fields);
  const paths=composite ? scoring.input_fields as unknown[] : [definition.field_path];
  if (paths.some(path=>typeof path !== "string" || !path)) return <p>原始输入路径无效，请先修订指标JSON。</p>;
  const entries=scoring.input_contracts ?? [];
  if (!Array.isArray(entries) || entries.some(item=>!object(item) || typeof item.field_path !== "string"
    || !["numeric","boolean"].includes(String(item.data_type)) || !object(item.input_contract))) {
    return <p role="alert">输入合同JSON结构无效，请在JSON中修订；保存和发布仍以服务器完整校验为准。</p>;
  }
  const contracts=entries as Binding[];
  const update=(path:string,next:ScorecardIndicatorBinding) => {
    const other=contracts.filter(item=>item.field_path !== path);
    onChange?.({...definition,scoring_json:{...scoring,input_contracts:next.input_contract
      ? [...other,{field_path:path,data_type:next.data_type,input_contract:next.input_contract}] : other}});
  };
  const bindings=paths.map(path=>{
    const item=contracts.find(entry=>entry.field_path === path);
    return {indicator_code:String(definition.code ?? ""),indicator_name:String(definition.name ?? "筛查指标"),
      indicator_version:"当前配置",field_path:path as string,
      data_type:item?.data_type ?? (definition.data_type === "boolean" && !composite ? "boolean" : "numeric"),
      weight:1,bins:[],input_contract:item?.input_contract} satisfies ScorecardIndicatorBinding;
  });
  return <section className="screening-input-contract" aria-label="筛查原始输入口径">
    <h4>{editable ? "配置筛查资料口径" : "筛查资料口径明细"}</h4>
    <p>逐字段声明真实来源、单位、观察窗口和精确映射。合同保存在scoring_json.input_contracts，随指标版本复核和冻结；未声明的筛查专用字段不生成手工供数映射。</p>
    {editable ? bindings.map(binding=><div key={binding.field_path}>
      {composite && <label>{binding.field_path}输入类型<select value={binding.data_type} onChange={event=>{
        const data_type=event.target.value as "numeric"|"boolean";
        if (!binding.input_contract) return;
        update(binding.field_path,{...binding,data_type,input_contract:{...binding.input_contract,
          value_scale:data_type === "boolean" ? "boolean" : "absolute",unit:null}});
      }} disabled={!binding.input_contract}><option value="numeric">数值次数或金额（须声明单位）</option><option value="boolean">真实JSON true / false</option></select></label>}
      <ScorecardInputContractEditor assetLabel="筛查指标" binding={binding} editable onChange={next=>update(binding.field_path,next)}/>
    </div>) : <ScorecardInputContractSummary indicators={bindings}/>}
  </section>;
}
