import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import RiskPolicyResult, { policyActionDescriptions } from "./RiskPolicyResult";
import type { RiskScreeningPolicyHit, RiskScreeningPolicyResult } from "./types";

const snapshot={rating:"AA",risk_segment:"优质客商",access_strategy:"人工复核",suggested_limit:1000000,suggested_payment_term_days:30,monitoring_frequency:"月度",review_required:true};
function policy(hit:RiskScreeningPolicyHit):RiskScreeningPolicyResult {
  return {enabled:true,aggregation:"pipeline_stage_policies",metrics:{normalized_score:50,completeness:1,critical_indicator_count:1,missing_count:0},hits:[hit],before:snapshot,after:{...snapshot,suggested_limit:500000},changed:true};
}
const hit:RiskScreeningPolicyHit={id:"RSP",name:"固定筛查规则",expression:"risk > 0",action:{limit_multiplier_cap:0.5,score_adjustment:-5,payment_term_days_cap:30}};

describe("executed policy action display",()=>{
  it("renders modern historical action keys without inventing rating notches",()=>{
    const html=renderToStaticMarkup(<RiskPolicyResult policy={policy(hit)}/>);
    for(const text of ["上限比例 50%","评分扣减 5 分","账期上限 30 天","历史轨迹未提供规则版本"]) expect(html).toContain(text);
    expect(html).not.toContain("评级下调 1 档");expect(html).not.toContain("NaN");expect(html).not.toContain("undefined");
  });
  it("preserves ordered duplicate actions and fixed version provenance",()=>{
    const row={...hit,rule_version:"tenant-v2",stage_index:2,rule_set:{code:"RISK-SET",version:"tenant-v3"},actions:[
      {type:"score_adjustment",value:-2},{type:"score_adjustment",value:-3},{type:"limit_multiplier_cap",value:0},
      {type:"review_required",value:true},
    ]};
    const doc={...policy(row),execution_source:"decision_pipeline" as const,pipeline_code:"PIPELINE",pipeline_version:"tenant-v4"};
    const html=renderToStaticMarkup(<RiskPolicyResult policy={doc}/>);
    for(const text of ["评分扣减 2 分","评分扣减 3 分","上限比例 0%","要求人工复核","tenant-v2","tenant-v3","tenant-v4"]) expect(html).toContain(text);
    expect(html).not.toContain("评分扣减 5 分");
  });
  it("keeps legacy notch semantics and flags invalid or unknown evidence",()=>{
    const descriptions=policyActionDescriptions({...hit,action:{rating_notch_down:1,limit_cap_ratio:0.6,term_cap_days:0,monitoring_frequency:"月度"}});
    expect(descriptions).toEqual(["评级下调 1 档","申请额度的上限比例 60%","账期上限 0 天","监控频率 月度"]);
    const html=renderToStaticMarkup(<RiskPolicyResult policy={policy({...hit,action:{},actions:[{type:"limit_multiplier_cap",value:"0.5"},{type:"future",value:true}]})}/>);
    expect(html).toContain("额度上限比例无效");expect(html).toContain("未识别动作 future");expect(html).not.toContain("上限比例 50%");
    expect(policyActionDescriptions({...hit,actions:[]})).toEqual(["本次轨迹未记录执行动作"]);
  });
  it("shows separate stage effects when a pipeline has multiple screenings",()=>{
    const doc=policy(hit);doc.stage_effects=[{stage_index:1,rule_set:{code:"S1",version:1},before:snapshot,after:{...snapshot,total_score:90},changed:true},
      {stage_index:3,rule_set:{code:"S2",version:2},before:{...snapshot,total_score:90},after:{...snapshot,total_score:85},changed:true}];
    const html=renderToStaticMarkup(<RiskPolicyResult policy={doc}/>);
    expect(html).toContain('aria-label="筛查阶段2"');expect(html).toContain('aria-label="筛查阶段4"');
    expect(html).toContain("本阶段评分 85 分");
  });
});
