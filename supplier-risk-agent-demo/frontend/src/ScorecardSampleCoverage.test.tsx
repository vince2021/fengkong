import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ScorecardSampleCoverage from "./ScorecardSampleCoverage";

describe("scorecard sample coverage evidence",()=>{
  it("discloses omitted mature labels alongside the scored population",()=>{
    const html=renderToStaticMarkup(<ScorecardSampleCoverage metrics={{sample_count:8,eligible_sample_count:16,unscored_sample_count:8,scoring_coverage_rate:0.5}}/>);
    for(const text of ["成熟有标签样本","实际计分 / 未计分","16","8 / 8","50.0%","性能仅基于实际计分部分","当前验证门禁阻断"])expect(html).toContain(text);
  });
  it("does not infer historical coverage or turn empty populations into 100 percent",()=>{
    const old=renderToStaticMarkup(<ScorecardSampleCoverage metrics={{sample_count:8}}/>);
    expect(old).toContain("历史证据未提供计分覆盖");expect(old).not.toContain("100.0%");
    const empty=renderToStaticMarkup(<ScorecardSampleCoverage metrics={{sample_count:0,eligible_sample_count:0,unscored_sample_count:0,scoring_coverage_rate:null}}/>);
    expect(empty).toContain("无成熟标签样本，不可测试");expect(empty).not.toContain("100.0%");
    const missing=renderToStaticMarkup(<ScorecardSampleCoverage metrics={{sample_count:8,eligible_sample_count:8,unscored_sample_count:0,scoring_coverage_rate:1}}/>);
    expect(missing).toContain("100.0%");expect(missing).toContain("不代表资料完整或来源已核验");
  });
});
