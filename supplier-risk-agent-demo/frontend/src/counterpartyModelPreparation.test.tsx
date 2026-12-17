import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import CounterpartyModelPreparationPanel from "./CounterpartyModelPreparationPanel";
import { counterpartyPreparationRequest, modelPreparationAssets } from "./counterpartyModelPreparation";
import { ModelPreparationAction, preparationFocusInScope, resolvePreparationFocus, type ModelPreparationFocus } from "./modelPreparationNavigation";
import type { Counterparty, DecisionContract } from "./types";

function catalog():DecisionContract {
  return {
    tenant_id:"tenant-a",contract_version:"r9",endpoint:"/decisions",idempotency:"fixed",version_policy:"authorized",input_modes:["platform_counterparty"],error_codes:[],unavailable_assets:[],
    input_quality_policy:{schema_version:"v1",automatic_platform_lookup:true,inline_input_requires_explicit_batch:true,default_mode:"observe",scenario_modes:{payment_term:"required"},policy_version:3,config_hash:"policy",caller_can_relax:false,strict_flag:"require_quality_evidence"},
    models:[{key:"tech",name:"科创模型",active_version:"TECH-V2",source_scope:"platform_inherited",resolution_hash:"model-resolved",versions:[
      {asset_type:"model",asset_id:"tech-v2",version:"TECH-V2",name:"科创V2",runtime_config_hash:"tech-hash-v2",pipeline_code:"PIPE-TECH",source_scope:"platform_inherited",config_hash:"config",resolution_hash:"version-resolved"},
      {asset_type:"model",asset_id:"tech-v1",version:"TECH-V1",name:"科创V1",runtime_config_hash:"tech-hash-v1",pipeline_code:"PIPE-OLD",source_scope:"platform_inherited",config_hash:"old",resolution_hash:"old-resolved"},
    ]}],
    pipelines:[
      {code:"PIPE-OTHER",name:"其他模型管线",version:99,is_active:true,config_hash:"other",source_scope:"platform_inherited",asset_id:"other",resolution_hash:"other",stages:[],rule_set_codes:[]},
      {code:"PIPE-TECH",name:"科创管线",version:"2026.10-pilot",is_active:true,config_hash:"tech",source_scope:"platform_inherited",asset_id:"tech",resolution_hash:"tech",stages:[],rule_set_codes:[]},
      {code:"PIPE-TECH",name:"科创旧管线",version:1,is_active:false,config_hash:"previous",source_scope:"platform_inherited",asset_id:"previous",resolution_hash:"previous",stages:[],rule_set_codes:[]},
    ],
  };
}

describe("business counterparty model preparation",()=>{
  it("selects only the pipeline declared by the authorized model version",()=>{
    const current=catalog();const assets=modelPreparationAssets(current,"tech","TECH-V2");
    expect(assets.pipeline?.code).toBe("PIPE-TECH");expect(assets.pipeline?.version).toBe("2026.10-pilot");
    expect(assets.pipelines.map(item=>item.code)).toEqual(["PIPE-TECH","PIPE-TECH"]);
    expect(modelPreparationAssets(current,"tech","TECH-V2","1").pipeline?.version).toBe(1);
    expect(modelPreparationAssets(current,"tech","TECH-V2","99").pipeline).toBeUndefined();
  });
  it("does not silently substitute another active pipeline or model version",()=>{
    const current=catalog();
    for (const [model,version,pipe] of [["tech","TECH-V1","99"],["tech","NOT-AUTHORIZED","2026.10-pilot"],["other","TECH-V2","2026.10-pilot"],["tech","TECH-V2","99"]]) {
      expect(()=>counterpartyPreparationRequest(current,"CP-1",model,version,pipe,"enterprise_rating","READONLY-1")).toThrow("授权管线");
    }
    expect(()=>counterpartyPreparationRequest(current,"","tech","TECH-V2","2026.10-pilot","enterprise_rating","READONLY-1")).toThrow("当前租户客商");
  });
  it("uses platform lookup with unchanged string versions and no caller quality bypass",()=>{
    const current=catalog();const before=JSON.stringify(current);
    for(const scenario of ["enterprise_rating","supplier_admission","credit_limit","payment_term"] as const) {
      const payload=counterpartyPreparationRequest(current,"CP-1","tech","TECH-V2","2026.10-pilot",scenario,"CP-PREP-1");
      expect(payload.counterparty_id).toBe("CP-1");expect(payload.input).toBeNull();
      expect(payload.assets).toEqual({model_key:"tech",model_version:"TECH-V2",pipeline_code:"PIPE-TECH",pipeline_version:"2026.10-pilot",rule_set_versions:{},rule_versions:{}});
      expect(payload.input_evidence).toEqual({counterparty_import_batch_id:null,require_quality_evidence:false});
      expect(payload.metadata).toEqual({source_system:"COUNTERPARTY-MODEL-PREPARATION",scenario});
      expect(JSON.stringify(payload)).not.toContain("quality_policy");
    }
    expect(JSON.stringify(current)).toBe(before);
  });
  it("keeps the business workspace opt-in and explains full replacement before entry",()=>{
    const html=renderToStaticMarkup(<CounterpartyModelPreparationPanel tenantId="tenant-a" rows={[]}/>);
    expect(html).toContain("打开模型供数工作区");expect(html).toContain("按模型准备客商资料");
    expect(html).toContain("表单从空白开始");expect(html).toContain("覆盖更新会替换完整主数据");
    expect(html).not.toContain("执行同步决策");expect(html).not.toContain("资料检查客商</label>");
    expect(html).not.toContain("检查模型资料与生成供数表单</button>");
  });
});

describe("model lab to data preparation navigation",()=>{
  const focus:ModelPreparationFocus={tenantId:"tenant-a",subject:"model-user",counterpartyId:"CP-2",modelKey:"tech",requestId:"open-2"};
  const party:Counterparty={id:"CP-2",tenant_id:"tenant-a",name:"原分析企业",credit_code:"TEST-2",counterparty_type:"supplier",
    industry:"manufacturing",cooperation_status:"active",is_key_counterparty:false,requested_limit:0,current_limit:0,
    current_payment_term_days:0,current_rating:null,current_segment:null,external:{},internal:{},financial:{},status:"active"};

  it("keeps navigation within the same tenant and subject",()=>{
    expect(preparationFocusInScope(focus,"tenant-a","model-user")).toBe(true);
    expect(preparationFocusInScope(focus,"tenant-b","model-user")).toBe(false);
    expect(preparationFocusInScope(focus,"tenant-a","reviewer")).toBe(false);
    expect(preparationFocusInScope(null,"tenant-a","model-user")).toBe(false);
    expect(preparationFocusInScope({...focus,requestId:""},"tenant-a","model-user")).toBe(false);
  });
  it("preserves the exact counterparty and model but reads the current authorized version",()=>{
    const current=catalog();
    const firstParty={...party,id:"CP-1",name:"不能误选第一家"};
    const before=JSON.stringify([focus,party,current]);
    expect(resolvePreparationFocus(focus,"tenant-a",[firstParty,party],current)).toEqual({
      counterpartyId:"CP-2",modelKey:"tech",modelVersion:"TECH-V2",pipelineVersion:"2026.10-pilot"});
    current.models[0].active_version="TECH-V1";
    current.models[0].versions[1].pipeline_code="PIPE-TECH";
    expect(resolvePreparationFocus(focus,"tenant-a",[party],current).modelVersion).toBe("TECH-V1");
    expect(JSON.stringify([focus,party,catalog()])).toBe(before);
  });
  it("does not replace an unavailable target with the first party, model, old version or unrelated pipeline",()=>{
    for(const rows of [[],[{...party,status:"archived" as const}],[{...party,tenant_id:"tenant-b"}]]) {
      expect(()=>resolvePreparationFocus(focus,"tenant-a",rows,catalog())).toThrow("原客商");
    }
    expect(()=>resolvePreparationFocus(focus,"tenant-b",[party],catalog())).toThrow("租户");
    expect(()=>resolvePreparationFocus(focus,"tenant-a",[party],{...catalog(),tenant_id:"tenant-b"})).toThrow("租户");
    expect(()=>resolvePreparationFocus({...focus,modelKey:"absent"},"tenant-a",[party],catalog())).toThrow("原模型");
    const inactive=catalog();inactive.models[0].active_version="UNAVAILABLE";
    expect(()=>resolvePreparationFocus(focus,"tenant-a",[party],inactive)).toThrow("原模型");
    const noPipeline=catalog();noPipeline.pipelines=noPipeline.pipelines.filter(row=>row.code==="PIPE-OTHER");
    expect(()=>resolvePreparationFocus(focus,"tenant-a",[party],noPipeline)).toThrow("配套管线");
  });
  it("offers an explicit read-only handoff and safe return without fabricating a passed check",()=>{
    expect(renderToStaticMarkup(<ModelPreparationAction/>)).toBe("");
    const action=renderToStaticMarkup(<ModelPreparationAction onOpen={()=>{}}/>);
    expect(action).toContain("检查与准备此客商的模型资料");expect(action).toContain("最新授权目录");
    const html=renderToStaticMarkup(<CounterpartyModelPreparationPanel tenantId="tenant-a" rows={[party]} focus={focus} onReturnToAnalysis={()=>{}}/>);
    for(const text of ["来自模型实验室","原分析企业","目标模型：tech","关闭模型供数工作区","返回原客商的模型实验室重新分析","请先下载未保存的供数草稿","不会自动提交资料或执行正式评级"])expect(html).toContain(text);
    expect(html).not.toContain("客商模型资料检查结果");
    const otherTenant=renderToStaticMarkup(<CounterpartyModelPreparationPanel tenantId="tenant-b" rows={[]} focus={focus}/>);
    expect(otherTenant).not.toContain("原分析企业");expect(otherTenant).toContain("打开模型供数工作区");
  });
});
