import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ScorecardExclusionEditor from "./ScorecardExclusionEditor";
import ScorecardExclusionEvidence from "./ScorecardExclusionEvidence";
import { assessExclusionDrafts, emptyExclusionDraft, type ScorecardExclusionDraft } from "./scorecardExclusionDraft";

const draft=(value_type:ScorecardExclusionDraft["value_type"],value_text:string,operator:ScorecardExclusionDraft["operator"]="equals"):ScorecardExclusionDraft=>({field_path:"enterprise.status",reason:"排除不属于样本范围",value_type,value_text,operator});

describe("typed sample exclusions",()=>{
  it("preserves numeric zero, false, text false, null, nested JSON and explicit lists",()=>{
    for(const [kind,text,value] of [["number","0",0],["boolean","false",false],["text","false","false"],
      ["null","",null],["json",'""',""],["json",'{"flag":false,"count":0}',{flag:false,count:0}]] as const){
      expect(assessExclusionDrafts([draft(kind,text)]).rules?.[0].value).toEqual(value);
    }
    expect(assessExclusionDrafts([draft("json",'[0,false,"false",null]',"in")]).rules?.[0].value).toEqual([0,false,"false",null]);
    const value=assessExclusionDrafts([draft("text"," a ")]).rules?.[0].value;
    expect(value).toBe(" a ");
  });
  it("rejects unfinished or mismatched values and prevents silent rounding",()=>{
    for(const item of [emptyExclusionDraft(),draft("number",""),draft("number","false"),draft("number",'"0"'),
      draft("number","1e309"),draft("number","1e-9999"),draft("number","9007199254740993"),draft("boolean",""),
      draft("boolean","0"),draft("json","a,b","in"),draft("json","[]","in"),draft("json",'"a,b"',"in"),
      draft("json","[1e-9999]","in"),draft("text","   "),draft("text","x","unknown" as ScorecardExclusionDraft["operator"])]){
      expect(assessExclusionDrafts([item]).rules).toBeNull();
    }
    expect(assessExclusionDrafts(Array.from({length:51},()=>draft("number","0"))).rules).toBeNull();
    expect(assessExclusionDrafts([draft("json",'["1e-9999"]',"in")]).rules?.[0].value).toEqual(["1e-9999"]);
  });
  it("missing checks use no comparison value and incomplete rows block the payload",()=>{
    expect(assessExclusionDrafts([draft("number","bad","is_missing")]).rules?.[0].value).toBeNull();
    expect(assessExclusionDrafts([draft("boolean","","not_missing")]).rules?.[0].value).toBeNull();
    const input=[draft("number","0"),emptyExclusionDraft()];const before=JSON.stringify(input);
    expect(assessExclusionDrafts(input).rules).toBeNull();expect(JSON.stringify(input)).toBe(before);
    expect(assessExclusionDrafts([]).rules).toEqual([]);
  });
  it("explains scope and renders boolean selection, JSON lists and no-value checks",()=>{
    const html=renderToStaticMarkup(<ScorecardExclusionEditor rules={[draft("boolean","false"),draft("json",'["注销"]',"in"),draft("text","","is_missing")]} onChange={()=>{}}/>);
    expect(html).toContain('aria-label="样本排除规则"');expect(html).toContain('aria-label="排除值类型 1"');
    expect(html).toContain('value="false" selected');expect(html).toContain("JSON列表");
    expect(html).toContain("不需要比较值");expect(html).toContain("首次命中即排除");
    expect(html).toContain("不修改企业资料或正式准入规则");expect(html).toContain("数字0、布尔false和文本false分别比较");
    const blank=renderToStaticMarkup(<ScorecardExclusionEditor rules={[emptyExclusionDraft()]} onChange={()=>{}}/>);
    expect(blank).toContain('role="alert"');
  });
  it("reports split exclusions without confusing post-exclusion rows with scored samples",()=>{
    const evidence={schema_version:"scorecard-exclusion-policy-v1" as const,comparison:"json_type_aware" as const,rule_count:1,
      splits:{training:{snapshot_sample_count:8,excluded_count:2,included_before_label_window_filter_count:6,
        rules:[{rule_index:1,field_path:"x",operator:"equals" as const,reason:"合成范围排除",excluded_count:2}]},validation:null,oot:null}};
    const html=renderToStaticMarkup(<ScorecardExclusionEvidence evidence={evidence}/>);
    expect(html).toContain("原始 8 / 排除 2 / 排除后保留 6");expect(html).toContain("保留数不等于实际计分数");
    expect(html).toContain("合成范围排除");expect(html).toContain("未固定快照");
    expect(renderToStaticMarkup(<ScorecardExclusionEvidence evidence={undefined}/>)).toContain("历史报告未记录");
  });
});
