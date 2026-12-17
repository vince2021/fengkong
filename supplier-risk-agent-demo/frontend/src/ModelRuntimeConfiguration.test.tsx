import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { RuntimeModelIdentity, RuntimeRuleStages, RuntimeScreeningConfiguration } from "./ModelRuntimeConfiguration";
import { observationChoices } from "./ModelLab";
import type { ModelDetail, ModelLabRuntimeContext, RatingTrace } from "./types";

const context:ModelLabRuntimeContext={schema_version:"model-lab-runtime-context-v1",read_only:true,tenant_id:"tenant-a",asset_resolution_hash:"resolved",
  execution_mode:"resolved_pipeline",model:{key:"general",name:"租户模型",version:"tenant-v3",source_scope:"tenant_override",config_hash:"m",weights:{a:1},thresholds:{},change_reason:"租户修订"},editable_indicators:[],
  screening_indicators:[{id:"X",name:"当前注册年限",version:"tenant-v2",source_scope:"tenant_override",category:"basic",layer:"atomic",field_path:"external.custom_years",data_type:"years",model_weight:2,enabled:true,observation_supported:false,observation_note:"请使用统一供数工作区",scoring:{type:"numeric_bands",formula:"当前固定分箱",missing_score:1}}],
  rule_stages:[{stage_index:2,stage_type:"risk_screening",rule_set_code:"SET",rule_set_version:"tenant-v4",evaluation_strategy:"first_hit",rules:[{
    code:"R",name:"租户规则",version:"tenant-v5",source_scope:"tenant_override",config_hash:"r",enabled:true,condition_relation:"all",
    conditions:[{expression:"risk > 1",label:"风险检查",operator:"bool"}],actions:[{type:"limit_multiplier_cap",value:0.2}]}]}]};

describe("resolved model configuration",()=>{
  it("distinguishes the actual tenant version from the platform governance baseline",()=>{
    const html=renderToStaticMarkup(<RuntimeModelIdentity context={context} baselineVersion="platform-v7"/>);
    for(const text of ["当前租户运行版本：tenant-v3","平台治理基线：platform-v7","租户资产目录","灰度路由另按业务执行入口处理"]) expect(html).toContain(text);
  });
  it("does not call a tenant-only runtime version a platform governance baseline",()=>{
    const html=renderToStaticMarkup(<RuntimeModelIdentity context={context}/>);
    expect(html).toContain("当前没有可用的平台治理基线");expect(html).not.toContain("平台治理基线：tenant-v3");
  });
  it("renders fixed stage rules without claiming configuration means a hit",()=>{
    const html=renderToStaticMarkup(<RuntimeRuleStages context={context}/>);
    for(const text of ["tenant-v4","首条命中后停止","R @ tenant-v5","租户私有覆盖","配置启用","启用不等于实际命中","risk &gt; 1","上限比例 20%"]) expect(html).toContain(text);
    expect(html).not.toContain("NaN");
  });
  it("shows the resolved indicator path and missing score instead of the static pool defaults",()=>{
    const html=renderToStaticMarkup(<RuntimeScreeningConfiguration context={context}/>);
    for(const text of ["当前注册年限","tenant-v2","external.custom_years","相对权重2","缺失分：1","当前固定分箱"]) expect(html).toContain(text);
    const empty=renderToStaticMarkup(<RuntimeRuleStages context={{...context,rule_stages:[]}}/>);
    expect(empty).toContain("不会将平台模板规则显示为本次使用的规则");
  });
  it("limits the old observation form to definitions the runtime explicitly supports",()=>{
    const baseline={indicator_selection:[{id:"X",enabled:true},{id:"Y",enabled:true}]} as ModelDetail;
    const trace={runtime_context:context} as RatingTrace;
    expect(observationChoices(baseline,trace)).toEqual([]);
    expect(observationChoices(baseline,{...trace,runtime_context:{...context,screening_indicators:[{...context.screening_indicators[0],observation_supported:true}]}}).map(item=>item.id)).toEqual(["X"]);
    expect(observationChoices(baseline,{} as RatingTrace)).toEqual([]);
  });
});
