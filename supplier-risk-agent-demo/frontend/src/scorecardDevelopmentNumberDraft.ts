import type { ScorecardNumberDraft } from "./scorecardDraft";

export const developmentNumberFields = [
  {key:"min_segment_sample_count",label:"最低分群样本",min:2,max:5000,step:1,default:30,integer:true,help:"达到此计分样本数的群体才进入差异比较。"},
  {key:"classification_threshold",label:"事件分类阈值",min:0,max:1,step:.01,default:.5,integer:false,help:"有效事件概率达到此值即判为事件；不改变评分或评级，无完整概率证据时不生成误判率。"},
  {key:"performance_window_days",label:"表现窗口（天）",min:1,max:3650,step:1,default:180,integer:true,help:"记录标签表现统计口径，不自动生成或补齐事件标签。"},
  {key:"maturity_days",label:"成熟期（天）",min:0,max:3650,step:1,default:90,integer:true,help:"按快照截面与观察时间排除未成熟样本；0表示不等待，不代表标签已核验。"},
  {key:"min_sample_count",label:"最低实际计分样本",min:1,max:5000,step:1,default:100,integer:true,help:"各已固定集合须达到的实际计分样本数量；未计分标签不能借用此名额。"},
  {key:"min_event_count",label:"最低事件样本",min:1,max:5000,step:1,default:20,integer:true,help:"各已固定集合须达到的已计分事件数量。"},
  {key:"min_non_event_count",label:"最低非事件样本",min:1,max:5000,step:1,default:20,integer:true,help:"各已固定集合须达到的已计分非事件数量。"},
] as const;
export type DevelopmentNumberKey = typeof developmentNumberFields[number]["key"];
export type DevelopmentNumberDraft = Record<DevelopmentNumberKey, ScorecardNumberDraft>;
export type DevelopmentNumbers = Record<DevelopmentNumberKey, number>;

export function developmentNumberDefaults(): DevelopmentNumberDraft {
  return Object.fromEntries(developmentNumberFields.map(item=>[item.key,item.default])) as DevelopmentNumberDraft;
}
export function assessDevelopmentNumberDraft(draft: DevelopmentNumberDraft): {numbers: DevelopmentNumbers | null; errors: Array<{field:string;message:string}>} {
  const errors: Array<{field:string;message:string}>=[];
  for(const {key,label,min,max,integer} of developmentNumberFields){
    const value=draft[key];
    if(value==="") errors.push({field:key,message:`请填写${label}；空白表示尚未完成，不能自动变为0。`});
    else if(typeof value!=="number" || !Number.isFinite(value) || value<min || value>max || (integer && !Number.isInteger(value))) {
      errors.push({field:key,message:`${label}须为${min}至${max}的${integer?"整数":"有限数值"}。`});
    }
  }
  return {numbers:errors.length?null:Object.fromEntries(developmentNumberFields.map(({key})=>[key,draft[key]])) as DevelopmentNumbers,errors};
}
