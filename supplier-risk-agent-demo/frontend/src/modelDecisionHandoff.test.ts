import { describe, expect, it } from "vitest";
import { createModelDecisionHandoff, resolveModelDecisionHandoff } from "./modelDecisionHandoff";
import type { Counterparty, DecisionContract, RatingTrace } from "./types";

function fixture() {
  const trace = { ok:true, runtime_context:{tenant_id:"t1",model:{version:"old"},asset_resolution_hash:"graph"},
    asset_resolution:{model:{key:"general",version:"old",runtime_config_hash:"model-hash"},
      pipeline:{code:"P",version:2,config_hash:"pipeline-hash"},
      rule_sets:[{code:"RS",version:3}],rules:[{code:"R",version:4}],resolution_hash:"graph"} } as RatingTrace;
  const contract = {tenant_id:"t1",models:[{key:"general",active_version:"new",versions:[
    {version:"old",runtime_config_hash:"model-hash",pipeline_code:"P"},
    {version:"new",runtime_config_hash:"new-hash",pipeline_code:"P"}]}],
    pipelines:[{code:"P",version:2,config_hash:"pipeline-hash",is_active:false},
      {code:"P",version:5,config_hash:"new-pipeline",is_active:true}]} as DecisionContract;
  const rows = [{id:"cp1",tenant_id:"t1",status:"active"}] as Counterparty[];
  const source = createModelDecisionHandoff("t1","s1","cp1","general",trace,"NEW-REQUEST");
  return {trace,contract,rows,source};
}

describe("model analysis to decision request",()=>{
  it("keeps analyzed versions even when newer active versions exist, without copying results or inputs",()=>{
    const {source,contract,rows}=fixture();const before=JSON.stringify({source,contract,rows});
    const draft=resolveModelDecisionHandoff(source,"t1","s1",contract,rows);
    expect(draft.assets).toEqual({model_key:"general",model_version:"old",pipeline_code:"P",pipeline_version:2,rule_set_versions:{RS:3},rule_versions:{R:4}});
    expect(draft.counterparty_id).toBe("cp1");expect(draft.request_id).toBe("NEW-REQUEST");expect(draft.input).toBeNull();
    expect(draft.input_evidence).toEqual({counterparty_import_batch_id:null,require_quality_evidence:false});
    expect(draft.metadata).toEqual({source_system:"MODEL-LAB",scenario:"enterprise_rating"});
    expect(JSON.stringify({source,contract,rows})).toBe(before);
  });
  it("rejects a different identity, tenant, directory tenant or unavailable counterparty",()=>{
    const {source,contract,rows}=fixture();
    expect(()=>resolveModelDecisionHandoff(source,"t2","s1",contract,rows)).toThrow(/身份不一致/);
    expect(()=>resolveModelDecisionHandoff(source,"t1","s2",contract,rows)).toThrow(/身份不一致/);
    expect(()=>resolveModelDecisionHandoff(source,"t1","s1",{...contract,tenant_id:"other"},rows)).toThrow(/身份不一致/);
    expect(()=>resolveModelDecisionHandoff(source,"t1","s1",contract,[])).toThrow(/客商已不在/);
    expect(()=>resolveModelDecisionHandoff(source,"t1","s1",contract,[{...rows[0],status:"archived"}])).toThrow(/客商已不在/);
    expect(()=>resolveModelDecisionHandoff(source,"t1","s1",contract,[{...rows[0],tenant_id:"other"}])).toThrow(/客商已不在/);
  });
  it.each(["model_missing","model_hash","pipeline_missing","pipeline_hash","pipeline_pair"])("does not silently replace changed or missing assets: %s",change=>{
    const {source,contract,rows}=fixture();
    if(change==="model_missing")contract.models[0].versions.shift();
    if(change==="model_hash")contract.models[0].versions[0].runtime_config_hash="changed";
    if(change==="pipeline_missing")contract.pipelines.shift();
    if(change==="pipeline_hash")contract.pipelines[0].config_hash="changed";
    if(change==="pipeline_pair")contract.models[0].versions[0].pipeline_code="other";
    expect(()=>resolveModelDecisionHandoff(source,"t1","s1",contract,rows)).toThrow(/不会自动换用最新版本/);
  });
  it("rejects missing or duplicated rule pins",()=>{
    const {source,contract,rows}=fixture();source.assets.rules.push({...source.assets.rules[0]});
    expect(()=>resolveModelDecisionHandoff(source,"t1","s1",contract,rows)).toThrow(/缺失或重复/);
    source.assets.rules=[{...source.assets.rules[0],code:""}];
    expect(()=>resolveModelDecisionHandoff(source,"t1","s1",contract,rows)).toThrow(/缺失或重复/);
  });
  it("requires consistent runtime evidence and detaches the handed-off graph",()=>{
    const {trace,source}=fixture();trace.asset_resolution!.model.version="mutated";
    expect(source.assets.model.version).toBe("old");
    expect(()=>createModelDecisionHandoff("t1","s1","cp1","general",trace,"r2")).toThrow(/重新加载/);
    delete trace.asset_resolution;
    expect(()=>createModelDecisionHandoff("t1","s1","cp1","general",trace,"r3")).toThrow(/重新加载/);
  });
});
