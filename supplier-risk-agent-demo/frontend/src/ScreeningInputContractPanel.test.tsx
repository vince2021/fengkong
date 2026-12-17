import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ScreeningInputContractPanel from "./ScreeningInputContractPanel";

const definition={code:"CHANGES",name:"控制权变化",layer:"atomic",data_type:"count",field_path:"external.changes",
  scoring_json:{type:"numeric_bands",bands:[],input_contracts:[{field_path:"external.changes",data_type:"numeric",
    input_contract:{source_kind:"raw",value_scale:"absolute",unit:"次",purpose:"控制权稳定性风险筛查",
      source_basis:"近十二个月工商变更登记",import_target:"external.changes"}}]}};

describe("screening input contract governance",()=>{
  it("lets reviewers read the frozen supply responsibility without editable controls",()=>{
    const html=renderToStaticMarkup(<ScreeningInputContractPanel definition={definition}/>);
    expect(html).toContain("近十二个月工商变更登记");
    expect(html).toContain("external.changes");
    expect(html).toContain("scoring_json.input_contracts");
    expect(html).not.toContain("<input");expect(html).not.toContain("<button");
    const editable=renderToStaticMarkup(<ScreeningInputContractPanel definition={definition} editable onChange={()=>{}}/>);
    expect(editable).toContain("口径随筛查指标版本独立复核");
    expect(editable).toContain("移除本草稿输入口径");
  });
  it("keeps undeclared, composite and derived field responsibilities distinct",()=>{
    const legacy={...definition,scoring_json:{type:"numeric_bands",bands:[]}};
    expect(renderToStaticMarkup(<ScreeningInputContractPanel definition={legacy}/>)).toContain("已声明0/1项");
    const derived={...definition,layer:"derived",expression:"flat_name"};
    const html=renderToStaticMarkup(<ScreeningInputContractPanel definition={derived} editable onChange={()=>{}}/>);
    expect(html).toContain("不从表达式名称推断手工供数路径");expect(html).not.toContain("配置输入口径</button>");
    const composite={...definition,scoring_json:{type:"composite_boolean",input_fields:["external.one","external.two"]}};
    const view=renderToStaticMarkup(<ScreeningInputContractPanel definition={composite} editable onChange={()=>{}}/>);
    expect(view).toContain("external.one输入类型");expect(view).toContain("external.two输入类型");
    expect(view).toContain("数值次数或金额");expect(view).toContain("真实JSON true / false");
  });
});
