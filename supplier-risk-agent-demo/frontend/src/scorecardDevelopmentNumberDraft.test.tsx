import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ScorecardDevelopmentNumberEditor from "./ScorecardDevelopmentNumberEditor";
import { scorecardNumberInput } from "./scorecardDraft";
import { assessDevelopmentNumberDraft, developmentNumberDefaults, developmentNumberFields, type DevelopmentNumberDraft } from "./scorecardDevelopmentNumberDraft";

describe("development sample and classification drafts",()=>{
  it("preserves incomplete edits and enforces integer count and day ranges",()=>{
    for(const {key,min,max,integer} of developmentNumberFields){
      const draft=developmentNumberDefaults();draft[key]=scorecardNumberInput("");
      expect(assessDevelopmentNumberDraft(draft).numbers).toBeNull();
      for(const value of [true,false,"0",null,NaN,Infinity,min-1,max+1,...(integer?[min+.5]:[])]){
        expect(assessDevelopmentNumberDraft({...draft,[key]:value} as DevelopmentNumberDraft).numbers).toBeNull();
      }
      for(const value of [min,max]){draft[key]=value;expect(assessDevelopmentNumberDraft(draft).numbers?.[key]).toBe(value);}
    }
  });
  it("keeps intentional zero maturity and cutoff while refusing zero counts",()=>{
    const draft=developmentNumberDefaults();draft.maturity_days=0;draft.classification_threshold=0;
    const assessed=assessDevelopmentNumberDraft(draft);
    expect(assessed.numbers?.maturity_days).toBe(0);expect(assessed.numbers?.classification_threshold).toBe(0);
    expect(assessDevelopmentNumberDraft({...draft,min_sample_count:0}).numbers).toBeNull();
    const payload=assessDevelopmentNumberDraft({...draft,private_input:"never echo"} as DevelopmentNumberDraft).numbers;
    expect(payload).not.toHaveProperty("private_input");
  });
  it("explains sample scope, maturity and probability classification without inventing labels",()=>{
    const draft=developmentNumberDefaults();draft.maturity_days="";
    const html=renderToStaticMarkup(<ScorecardDevelopmentNumberEditor numbers={draft} onChange={()=>{}}/>);
    expect(html).toContain('aria-label="样本与分类参数"');expect(html).toContain('role="alert"');
    expect(html).toContain('aria-label="成熟期（天）" aria-invalid="true"');
    expect(html).toContain("不自动生成或补齐事件标签");expect(html).toContain("不改变评分或评级");
    expect(html).toContain("各已固定集合");expect(html).toContain("0表示不等待");
    expect(html).not.toContain('aria-describedby="scorecard-number-guidance"');
  });
});
