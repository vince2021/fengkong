import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ConsumerContractImpact } from "./TenantInputContractPreviewPanel";
import type { TenantInputContractConsumers } from "./types";

const report:TenantInputContractConsumers={schema_version:"tenant-input-contract-consumers-v1",read_only:true,scope:"current_model_default_routes",tenant_id:"tenant-a",checked_at:"2026-10-11T00:00:00Z",
  candidate:{override_id:"candidate",asset_type:"indicator",asset_code:"I",version:"tenant-v2",row_version:3,config_hash:"candidate-hash"},status:"incomplete",
  coverage:{total_models:4,offset:0,limit:50,returned_models:3,remaining_models:1,coverage_complete:false,checked_models:1,failed_models:1,excluded_models:1,referenced_models:1,conflicting_models:1},
  models:[{model_key:"general",model_name:"通用模型",current_model_version:"model-v2",current_pipeline:{code:"PIPELINE",version:"tenant-v3"},referenced:true,status:"conflicts_detected",
    changed_fields:["external.years"],new_conflict_fields:[],resolved_conflict_fields:[],remaining_conflict_fields:["external.years"],candidate_conflicts:[],error:null},
    {model_key:"failed",model_name:"缺依赖模型",status:"candidate_unavailable",referenced:null,error:{phase:"candidate",code:"ASSET_NOT_FOUND",message:"候选管线缺失"}},
    {model_key:"excluded",model_name:"未授权模型",status:"not_authorized",referenced:null,error:{phase:"current",code:"ASSET_NOT_ENTITLED",message:"当前授权不含该模型"}}],
  limitations:["不覆盖历史快照、灰度固定图或其他租户。","不是强制发布门禁或自动批准凭证。"],preview_hash:"preview"};

describe("current model consumer coverage",()=>{
  it("keeps failed and unprocessed routes unknown and separates unauthorized models",()=>{
    const html=renderToStaticMarkup(<ConsumerContractImpact result={report} busy={false} onInspect={()=>{}} onPage={()=>{}}/>);
    for(const text of ["检查未完成，不能据此判断没有影响","目录及兼容模板4个","本页检查成功1个","失败1个","未授权排除1个","后续待检查1个","候选运行链无法解析","未知，不能推断未引用","ASSET_NOT_FOUND","当前授权不含该模型","继续检查下一页"])expect(html).toContain(text);
    expect(html.match(/disabled="">查看完整口径/g)).toHaveLength(2);
    expect(html).toContain("model-v2");expect(html).toContain("PIPELINE @ tenant-v3");
    expect(html).toContain("新增冲突0项 · 消除0项 · 仍有1项");
    expect(html).not.toContain("全部检查通过");
  });
  it("does not equate an unreferenced default route with global safety",()=>{
    const html=renderToStaticMarkup(<ConsumerContractImpact result={{...report,status:"not_referenced",models:[{model_key:"general",model_name:"通用模型",referenced:false,status:"not_referenced",changed_fields:[],error:null}],coverage:{...report.coverage,remaining_models:0,coverage_complete:true,failed_models:0,excluded_models:0}}} busy={false} onInspect={()=>{}} onPage={()=>{}}/>);
    expect(html).toContain("其他运行方式尚未覆盖");
    expect(html).toContain("本运行链未引用");expect(html).toContain("历史快照");
    expect(html).not.toContain("继续检查下一页");
  });
  it("keeps paging and inspection unavailable during another check",()=>{
    const html=renderToStaticMarkup(<ConsumerContractImpact result={{...report,coverage:{...report.coverage,offset:50}}} busy={true} onInspect={()=>{}} onPage={()=>{}}/>);
    expect(html).toContain('disabled="">上一页');expect(html).toContain('disabled="">继续检查下一页');
    expect(html.match(/disabled="">查看完整口径/g)).toHaveLength(3);
  });
});
