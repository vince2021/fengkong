import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import CounterpartySupplementLineage from "./CounterpartySupplementLineage";
import { parseSupplementImport } from "./modelSupplementImport";

function document() {
  return {schema_version:"counterparty-supplement-import-v1",tenant_id:"tenant-a",
    records:[{counterparty_id:"CP-1",extensions:{flag:false,count:0,unknown:null,opaque:"原资料"}}],
    baselines:{"CP-1":{row_version:2,profile_hash:"a".repeat(64)}},
    patches:{"CP-1":{"extensions.flag":false,"extensions.count":0}}};
}

describe("saved controlled supplementation envelope",()=>{
  it("keeps full original content including nulls, false, zero and unknown data without parse/reserialize",()=>{
    const raw=JSON.stringify(document(),null,2)+"\n";
    const parsed=parseSupplementImport("\uFEFF"+raw)!;
    expect(parsed.content).toBe(raw);
    expect(parsed.tenant_id).toBe("tenant-a");
    expect(parsed.subjects).toEqual([{counterparty_id:"CP-1",row_version:2,profile_hash:"a".repeat(64),patch_count:2}]);
    const exact=raw.replace('"count": 0','"count": 9007199254740993');
    expect(parseSupplementImport(exact)?.content).toBe(exact); // Inspection must never round inherited JSON literals.
    expect(parseSupplementImport('[]')).toBeNull();expect(parseSupplementImport('{"records":[{}]}')).toBeNull();
    expect(parseSupplementImport('{"schema_version":"decision-model-import-preparation-v1"}')).toBeNull();
  });
  it("rejects missing, unknown and unsupported envelopes rather than silently extracting records",()=>{
    const source=document();
    for(const altered of [{...source,baselines:undefined},{...source,patches:undefined},{...source,tenant_id:""},
      {...source,schema_version:"counterparty-supplement-import-v99"},{...source,schema_version:undefined},
      {...source,extra:"ignored"},{...source,records:[]},{...source,records:[{},...source.records]}]) {
      expect(()=>parseSupplementImport(JSON.stringify(altered))).toThrow();
    }
    expect(()=>parseSupplementImport(JSON.stringify({...source,records:[...source.records,...source.records]}))).toThrow("重复");
    expect(()=>parseSupplementImport(JSON.stringify({...source,baselines:{...source.baselines,other:source.baselines["CP-1"]}}))).toThrow("逐户对应");
    expect(()=>parseSupplementImport(JSON.stringify({...source,patches:{other:{"external.count":1}}}))).toThrow("基线或字段");
  });
  it("rejects invalid versions, hashes, patch paths and oversized files without changing input",()=>{
    const source=document();const original=JSON.stringify(source);
    for(const baseline of [{row_version:0,profile_hash:"a".repeat(64)},{row_version:"2",profile_hash:"a".repeat(64)},
      {row_version:1.5,profile_hash:"a".repeat(64)},{row_version:2,profile_hash:"forged"}]) {
      expect(()=>parseSupplementImport(JSON.stringify({...source,baselines:{"CP-1":baseline}}))).toThrow("基线或字段");
    }
    for(const patch of [{},{"extensions.__proto__.x":1},{"extensions.constructor":1}]) {
      expect(()=>parseSupplementImport(JSON.stringify({...source,patches:{"CP-1":patch}}))).toThrow("基线或字段");
    }
    expect(()=>parseSupplementImport(JSON.stringify({...source,records:[{counterparty_id:"CP-1",note:"x".repeat(2*1024*1024)}]}))).toThrow("2MB");
    expect(JSON.stringify(source)).toBe(original);
  });
  it("explains inherited facts and distinguishes frozen baseline checks from current status",()=>{
    const lineage={schema_version:"counterparty-supplement-import-v1",merge_policy:"preserve_existing_apply_non_null",inherited_fields_are_new_source_evidence:false,
      subjects:[{counterparty_id:"CP-1",baseline:{row_version:2,profile_hash:"a".repeat(64)},changed_paths:["extensions.flag"],baseline_matched:true}]} as const;
    const valid=renderToStaticMarkup(<CounterpartySupplementLineage lineage={{...lineage,subjects:lineage.subjects.map(s=>({...s,changed_paths:[...s.changed_paths]}))}}/>);
    expect(valid).toContain("继承资料不代表本次新验证的来源事实");expect(valid).toContain("预检时基线匹配且行校验通过");
    expect(valid).toContain("当前画像可能已变化");expect(valid).toContain("extensions.flag");expect(valid).toContain("读取基线v2");
    const stale=renderToStaticMarkup(<CounterpartySupplementLineage lineage={{...lineage,subjects:[{...lineage.subjects[0],changed_paths:[],baseline_matched:false}]}}/>);
    expect(stale).toContain("基线不匹配或行校验未通过");expect(stale).toContain("不能据此推断没有资料缺口");
  });
});
