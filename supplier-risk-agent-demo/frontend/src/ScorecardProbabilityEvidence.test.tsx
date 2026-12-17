import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ScorecardProbabilityEvidence from "./ScorecardProbabilityEvidence";

describe("prediction probability evidence",()=>{
  it("explains partial calibration and distinguishes optional from required evidence",()=>{
    const evidence={schema_version:"scorecard-probability-input-v1",field_path:"predicted_pd",status:"partial",evaluated_sample_count:8,valid_sample_count:1,missing_sample_count:6,invalid_sample_count:1} as const;
    const required=renderToStaticMarkup(<ScorecardProbabilityEvidence evidence={evidence} required/>);
    for(const text of ["概率部分可用","有效1 / 计分样本8","缺失6","无效1","0、1均合法","不接受布尔值或数字字符串","只描述有效概率样本","覆盖不完整将阻断批准"])expect(required).toContain(text);
    const optional=renderToStaticMarkup(<ScorecardProbabilityEvidence evidence={evidence} required={false}/>);
    expect(optional).toContain("机构未强制概率证据");expect(optional).toContain("不证明整体校准有效");
  });
  it("does not invent coverage for historic reports or calibration from scores",()=>{
    const old=renderToStaticMarkup(<ScorecardProbabilityEvidence required={false}/>);
    expect(old).toContain("历史报告未提供概率类型与覆盖证据");
    const html=renderToStaticMarkup(<ScorecardProbabilityEvidence required={false} evidence={{schema_version:"scorecard-probability-input-v1",field_path:null,status:"not_configured",evaluated_sample_count:8,valid_sample_count:0,missing_sample_count:0,invalid_sample_count:0}}/>);
    expect(html).toContain("未配置概率字段");expect(html).toContain("评分不能自动换算为违约概率");
  });
});
