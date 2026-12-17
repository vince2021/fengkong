import type { ScorecardDevelopmentExclusionRule } from "./types";

export type ExclusionValueType = "text" | "number" | "boolean" | "null" | "json";
export type ScorecardExclusionDraft = Omit<ScorecardDevelopmentExclusionRule, "value"> & { value_type: ExclusionValueType; value_text: string };
export const emptyExclusionDraft = (): ScorecardExclusionDraft => ({field_path:"",operator:"equals",value_type:"text",value_text:"",reason:""});

function checkJson(value: unknown, depth=0): void {
  if(depth>16)throw new Error("比较值嵌套不能超过16层。");
  if(typeof value==="number" && (!Number.isFinite(value) || Number.isInteger(value) && !Number.isSafeInteger(value)))throw new Error("比较数值超出页面可精确处理范围，请核对口径。");
  if(value && typeof value==="object"){
    const values=Object.values(value);if(values.length>200)throw new Error("每个列表或对象最多200项。");
    values.forEach(item=>checkJson(item,depth+1));
  }
}
function parseJson(text: string): unknown {
  const value:unknown=JSON.parse(text);
  // Avoid silently rounding tiny nonzero values or unsafe integer literals.
  for(const token of text.matchAll(/"(?:[^"\\]|\\.)*"|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/g)){
    if(token[0].startsWith('"'))continue;
    const number=Number(token[0]);checkJson(number);
    if(number===0 && /[1-9]/.test(token[0].split(/[eE]/)[0]))throw new Error("比较数值过小，不能自动改为0。");
  }
  checkJson(value);return value;
}

export function assessExclusionDrafts(drafts: ScorecardExclusionDraft[]): {
  rules: ScorecardDevelopmentExclusionRule[] | null; errors: Array<{index:number;message:string}>;
} {
  const errors: Array<{index:number;message:string}>=[];
  const rules: ScorecardDevelopmentExclusionRule[]=[];
  if(drafts.length>50)errors.push({index:-1,message:"样本排除规则最多50项。"});
  for(const [index,draft] of drafts.entries()){
    try{
      if(!draft.field_path.trim() || draft.field_path.trim().length>512)throw new Error("请填写有效字段路径。");
      if(draft.reason.trim().length<2 || draft.reason.trim().length>256)throw new Error("排除原因须为2至256个字，便于复核样本取舍。");
      if(!["equals","not_equals","in","is_missing","not_missing"].includes(draft.operator))throw new Error("运算符无效。");
      let value:unknown=null;
      if(!["is_missing","not_missing"].includes(draft.operator)){
        if(draft.value_type==="null")value=null;
        else{
          if(!draft.value_text.trim())throw new Error("请明确填写比较值；空白表示未完成，空文本可用JSON值\"\"明确填写。");
          if(draft.value_type==="text")value=draft.value_text;
          else if(draft.value_type==="number"){
            value=parseJson(draft.value_text);if(typeof value!=="number")throw new Error("请选择并填写实际数字，不能使用引号或布尔值。");
          }else if(draft.value_type==="boolean"){
            if(!["true","false"].includes(draft.value_text))throw new Error("请明确选择true或false。");
            value=draft.value_text==="true";
          }else if(draft.value_type==="json")value=parseJson(draft.value_text);
          else throw new Error("比较值类型无效。");
        }
        if(draft.operator==="in" && (!Array.isArray(value) || !value.length))throw new Error("属于条件须填写非空JSON列表，例如[\"注销\",\"吊销\"]。");
      }
      rules.push({field_path:draft.field_path.trim(),operator:draft.operator,value,reason:draft.reason.trim()});
    }catch(error){errors.push({index,message:error instanceof SyntaxError ? "请输入有效JSON；列表须使用方括号，不能只填写逗号分隔文字。" : (error as Error).message});}
  }
  return {rules:errors.length?null:rules,errors};
}
