import { describe, expect, it } from "vitest";
import { matchesAnalysisMetadata } from "./modelAnalysisMetadata";
import { ratingModelChoices } from "./salesDemoTrialTarget";
import type { RatingTrace, TenantModelAnalysisMetadata, RatingModelCatalog } from "./types";
const detail = ():TenantModelAnalysisMetadata=>({tenant_id:"tenant-a",model:{key:"custom",version:"tenant-v3"},platform_baseline:{key:"custom",version:"platform-v1"},asset_resolution:{model:{key:"custom",version:"tenant-v3"},resolution_hash:"graph-a"}} as TenantModelAnalysisMetadata);
const trace = ():RatingTrace=>({runtime_context:{tenant_id:"tenant-a",asset_resolution_hash:"graph-a",model:{key:"custom",version:"tenant-v3"}},asset_resolution:{model:{key:"custom",version:"tenant-v3"},resolution_hash:"graph-a"}} as RatingTrace);
describe("tenant runtime model metadata",()=>{
  it("compares runtime identities while retaining a distinct optional governance baseline",()=>{
    expect(matchesAnalysisMetadata("tenant-a","custom",detail(),trace())).toBe(true);
    const d=detail();d.platform_baseline=null;
    expect(matchesAnalysisMetadata("tenant-a","custom",d,trace())).toBe(true);
  });
  it("rejects another tenant's metadata or trace",()=>{
    const d=detail();d.tenant_id="tenant-b";
    expect(matchesAnalysisMetadata("tenant-a","custom",d,trace())).toBe(false);
    const t=trace();t.runtime_context!.tenant_id="tenant-b";
    expect(matchesAnalysisMetadata("tenant-a","custom",detail(),t)).toBe(false);
  });
  it("rejects a graph that changed between metadata and trace calls",()=>{
    const t=trace();t.asset_resolution!.resolution_hash="graph-b";
    expect(matchesAnalysisMetadata("tenant-a","custom",detail(),t)).toBe(false);
    t.asset_resolution!.resolution_hash="graph-a";t.runtime_context!.asset_resolution_hash="graph-b";
    expect(matchesAnalysisMetadata("tenant-a","custom",detail(),t)).toBe(false);
  });
  it("rejects model key/version mismatches even if a graph hash is repeated",()=>{
    const t=trace();t.asset_resolution!.model.version="tenant-v2";
    expect(matchesAnalysisMetadata("tenant-a","custom",detail(),t)).toBe(false);
    expect(matchesAnalysisMetadata("tenant-a","other",detail(),trace())).toBe(false);
    const d=detail();d.asset_resolution.model.key="different";
    expect(matchesAnalysisMetadata("tenant-a","custom",d,trace())).toBe(false);
    const context=trace();context.runtime_context!.model.key="different";
    expect(matchesAnalysisMetadata("tenant-a","custom",detail(),context)).toBe(false);
  });
  it("does not infer compatibility when scope or graph observations are missing",()=>{
    const t=trace();delete t.asset_resolution;
    expect(matchesAnalysisMetadata("tenant-a","custom",detail(),t)).toBe(false);
    expect(matchesAnalysisMetadata("","custom",detail(),trace())).toBe(false);
  });
});
describe("tenant analysis choices",()=>{
  const catalog:RatingModelCatalog={tenant_id:"tenant-a",input_checked:false,items:[
    {key:"available",name:"可用",version:"tenant-v3",source_scope:"tenant_override",status:"available",reason_code:null,analysis_available:true},
    {key:"suspended",name:"暂停",version:null,source_scope:null,status:"unavailable",reason_code:"ASSET_BINDING_SUSPENDED",analysis_available:false},
    {key:"legacy",name:"降级",version:"v1",source_scope:"implicit_platform_default",status:"degraded",reason_code:"legacy_runtime_assets_unavailable",analysis_available:true},
  ]};
  it("only offers currently resolvable analysis choices and preserves tenant versions",()=>{
    expect(ratingModelChoices(catalog,"tenant-a")).toEqual([{key:"available",name:"可用",version:"tenant-v3"},{key:"legacy",name:"降级",version:"v1"}]);
  });
  it("never offers another tenant's or missing catalog as a fallback",()=>{
    expect(ratingModelChoices(catalog,"tenant-b")).toEqual([]);
    expect(ratingModelChoices(null,"tenant-a")).toEqual([]);
  });
});
