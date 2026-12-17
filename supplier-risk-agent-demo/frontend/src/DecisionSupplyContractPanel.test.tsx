import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DecisionSupplyContractPanel from "./DecisionSupplyContractPanel";
import type { DecisionSupplyContract } from "./types";

function contract():DecisionSupplyContract {
  const source={contract_version:"decision-model-input-contract-v1",label:"经营年限",purpose:"主体持续经营风险判断",unit:"年",input_type:"number",source_kind:"raw" as const,
    value_scale:"absolute",recognized_values:[],import_target:"external.established_years",definition_status:"documented" as const,source_basis:"客户工商登记成立日期",note:"按年填写"};
  return {schema_version:"decision-supply-contract-v1",read_only:true,asset_resolution_hash:"assets",contract_hash:"contract",limitations:[],fields:[{
    field_path:"external.established_years",expected_type:"number",required:false,field_contract:source,scopes:["scoring","screening"],exclusion_reason:"单位冲突，须修订后检查",conflict_dimensions:["unit"],references:[
      {scope:"scoring",indicator_code:null,indicator_version:null,input_type:"number",field_contract:source,configuration_asset:{asset_type:"model",asset_code:"general",version:"model-v2",config_hash:"model-hash",source_scope:"platform_inherited"}},
      {scope:"screening",indicator_code:"SCREEN-YEARS",indicator_version:"tenant-v3",input_type:"number",field_contract:{...source,unit:"月"},configuration_asset:{asset_type:"indicator",asset_code:"SCREEN-YEARS",version:"tenant-v3",config_hash:"screen-hash",source_scope:"tenant_override"}},
    ]}]};
}

describe("supply conflict ownership",()=>{
  it("compares exact units, consumers and frozen versions and only offers navigation when authorized",()=>{
    const props={contract:contract(),modelKey:"general",tenantId:"tenant-a"};
    const readonly=renderToStaticMarkup(<DecisionSupplyContractPanel {...props}/>);
    expect(readonly).toContain("冲突：单位");
    expect(readonly).toContain("model-v2");expect(readonly).toContain("tenant-v3");
    expect(readonly).toContain("number · 年");expect(readonly).toContain("number · 月");
    expect(readonly).toContain("客户工商登记成立日期");
    expect(readonly).not.toContain("前往当前资产目录</button>");
    const navigable=renderToStaticMarkup(<DecisionSupplyContractPanel {...props} onOpenAsset={()=>{}}/>);
    expect(navigable.match(/前往当前资产目录<\/button>/g)).toHaveLength(2);
    expect(navigable).toContain("请先下载草稿");
    expect(navigable).toContain("导航不会自动修改或批准配置");
  });
  it("does not present missing provenance or provider inputs as verified or hand-mappable",()=>{
    const doc=contract();const field=doc.fields[0];field.conflict_dimensions=[];field.references[0].configuration_asset=null;
    field.references[0].field_contract={...field.field_contract!,source_kind:"provider",import_target:null};
    const html=renderToStaticMarkup(<DecisionSupplyContractPanel contract={doc} modelKey="general" tenantId="tenant-a"/>);
    expect(html).toContain("此响应未提供可定位资产");expect(html).toContain("外部服务");
    expect(html).toContain("不生成手工映射");expect(html).toContain("未映射不等于资料缺失");
  });
});
