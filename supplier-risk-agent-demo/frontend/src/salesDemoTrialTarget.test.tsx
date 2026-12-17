import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import SalesDemoTrialHandoff from "./SalesDemoTrialHandoff";
import { salesDemoTrialTarget } from "./salesDemoTrialTarget";
import type { Counterparty, ModelSummary } from "./types";
const rows = [
  {id:"selected",name:"当前客商",tenant_id:"tenant-a",status:"active"},
  {id:"archived",name:"归档客商",tenant_id:"tenant-a",status:"archived"},
  {id:"foreign",name:"其他租户",tenant_id:"tenant-b",status:"active"},
] as Counterparty[];
const models:ModelSummary[]=[{key:"general",name:"当前模型",version:"live-v2"}];
describe("fixed demo to current workspace analysis",()=>{
  it("requires explicit choices even when a demo sample ID also exists locally",()=>{
    expect(salesDemoTrialTarget("tenant-a",rows,models,"","general")).toBeNull();
    expect(salesDemoTrialTarget("tenant-a",rows,models,"selected","")).toBeNull();
    const html=renderToStaticMarkup(createElement(SalesDemoTrialHandoff,{tenantId:"tenant-a",rows,onOpenAnalysis:()=>{}}));
    expect(html).toContain("请选择客商");expect(html).toContain("请选择模型");
    expect(html).toContain('value="selected"');expect(html).not.toContain('value="foreign"');expect(html).not.toContain('value="archived"');
    expect(html).toMatch(/disabled=""[^>]*>进入所选客商的模型分析/);
  });
  it.each(["archived","foreign","missing"])("rejects %s targets",id=>{
    expect(salesDemoTrialTarget("tenant-a",rows,models,id,"general")).toBeNull();
  });
  it("revalidates membership after a party or model disappears",()=>{
    expect(salesDemoTrialTarget("tenant-a",[],models,"selected","general")).toBeNull();
    expect(salesDemoTrialTarget("tenant-a",rows,[],"selected","general")).toBeNull();
    expect(salesDemoTrialTarget("",rows,models,"selected","general")).toBeNull();
  });
  it("carries only selected identities, leaving scores, limits and versions to runtime resolution",()=>{
    const enriched=rows.map(row=>({...row,total_score:99,suggested_limit:9000000,suggested_payment_term_days:90}));
    expect(salesDemoTrialTarget("tenant-a",enriched,models,"selected","general")).toEqual({counterpartyId:"selected",modelKey:"general"});
  });
  it("explains an empty current workspace without offering a default demo target",()=>{
    const html=renderToStaticMarkup(createElement(SalesDemoTrialHandoff,{tenantId:"tenant-a",rows:[],onOpenAnalysis:()=>{}}));
    expect(html).toContain("当前工作区没有可用客商");
    expect(html).toMatch(/disabled=""[^>]*>进入所选客商的模型分析/);
  });
  it("keeps the permission boundary visible without showing selectors or an action",()=>{
    const html=renderToStaticMarkup(createElement(SalesDemoTrialHandoff,{tenantId:"tenant-a",rows}));
    expect(html).toContain("当前身份缺少");expect(html).not.toContain("试点验证客商");expect(html).not.toContain("进入所选客商的模型分析");
    expect(html).toContain("不复制演示资料、评分、额度或账期");expect(html).toContain("不创建申请或批准授信");
  });
});
