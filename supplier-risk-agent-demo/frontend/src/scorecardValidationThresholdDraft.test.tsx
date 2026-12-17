import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ScorecardValidationThresholdEditor from "./ScorecardValidationThresholdEditor";
import { scorecardNumberInput } from "./scorecardDraft";
import { assessValidationThresholdDraft, resolveDevelopmentValidationPolicy, thresholdFields, thresholdSwitches, type ValidationThresholdDraft } from "./scorecardValidationThresholdDraft";
import type { ScorecardValidationPolicy } from "./types";

const defaults = (): ValidationThresholdDraft => ({ require_validation_snapshot: true, require_oot_snapshot: true,
  require_probability_evidence: false, require_sensitive_attribute_evidence: false,
  min_auc:.6,min_ks:.2,max_brier:.25,max_score_psi:.25,min_segment_coverage:.8,max_event_rate_gap:.2,
  max_average_score_gap:15,max_auc_gap:.15,max_ks_gap:.15,max_false_positive_rate_gap:.15,max_false_negative_rate_gap:.15 });
const published: ScorecardValidationPolicy = { id:"default", code:"TEST_POLICY", name:"合成策略", description:"仅用于测试", version:1,
  status:"published",is_active:true,is_default:true,applicable_scorecard_codes:[],thresholds:assessValidationThresholdDraft(defaults()).thresholds!,
  config_hash:"synthetic",change_reason:"合成验证",created_by:"maker",created_by_name:"制作者",reviewed_by_name:"复核人",
  review_comment:"合成独立复核",row_version:1,created_at:null,submitted_at:null,published_at:null };

describe("validation threshold drafts",()=>{
  it("keeps cleared thresholds incomplete and permits intentional zero",()=>{
    for(const {key,max} of thresholdFields){
      const draft=defaults();draft[key]=scorecardNumberInput(" ");
      expect(assessValidationThresholdDraft(draft).thresholds).toBeNull();
      expect(assessValidationThresholdDraft(draft).errors[0].field).toBe(key);
      draft[key]=scorecardNumberInput("0");
      expect(assessValidationThresholdDraft(draft).thresholds?.[key]).toBe(0);
      draft[key]=max;expect(assessValidationThresholdDraft(draft).errors).toEqual([]);
    }
  });
  it("rejects every numeric coercion, finite/range error, boolean coercion and unknown key",()=>{
    for(const {key,max} of thresholdFields)for(const invalid of [true,false,"0",null,undefined,NaN,Infinity,-.01,max+.01]){
      const draft={...defaults(),[key]:invalid} as ValidationThresholdDraft;
      expect(assessValidationThresholdDraft(draft).thresholds).toBeNull();
    }
    for(const [key] of thresholdSwitches)for(const invalid of [0,1,"false",null,undefined]){
      expect(assessValidationThresholdDraft({...defaults(),[key]:invalid} as ValidationThresholdDraft).thresholds).toBeNull();
    }
    expect(assessValidationThresholdDraft({...defaults(),extra:0} as ValidationThresholdDraft).thresholds).toBeNull();
  });
  it("renders incomplete state, accessible explanation and exact input ranges",()=>{
    const draft=defaults();draft.min_auc="";
    const html=renderToStaticMarkup(<ScorecardValidationThresholdEditor thresholds={draft} onChange={()=>{}}/>);
    expect(html).toContain('aria-label="最低 AUC" aria-invalid="true"');
    expect(html).toContain('value=""');expect(html).toContain('role="alert"');
    expect(html).toContain("填写 0 才表示零门槛");expect(html).toContain("需要有效概率");
    expect(html).toContain('max="10"');expect(html).toContain('max="100"');
    expect(html).not.toContain('aria-describedby="scorecard-number-guidance"');
    expect(html).toContain("数值合法不等于适合客户上线");
  });
  it("resolves automatic default as readonly governed policy and blocks stale or inapplicable selections",()=>{
    expect(resolveDevelopmentValidationPolicy([published],"SCORE","").policy).toBe(published);
    expect(resolveDevelopmentValidationPolicy([],"SCORE","")).toEqual({policy:null,error:null});
    expect(resolveDevelopmentValidationPolicy([published],"SCORE","missing").error).toBeTruthy();
    expect(resolveDevelopmentValidationPolicy([{...published,is_active:false}],"SCORE","default").error).toBeTruthy();
    expect(resolveDevelopmentValidationPolicy([{...published,applicable_scorecard_codes:["OTHER"]}],"SCORE","default").error).toBeTruthy();
    expect(resolveDevelopmentValidationPolicy([{...published,status:"submitted"}],"SCORE","default").error).toBeTruthy();
  });
});
