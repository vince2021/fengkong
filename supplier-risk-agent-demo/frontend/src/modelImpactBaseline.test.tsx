import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { matchesImpactBaseline, ModelSimulationBaselineNotice } from "./modelImpactBaseline";
import type { ModelImpactBaseline } from "./types";

const baseline:ModelImpactBaseline={schema_version:"model-impact-baseline-v1",input_hash:"input",asset_resolution_hash:"assets"};

describe("model simulation baseline consistency",()=>{
  it("requires an explicit match of the full baseline, never just a success or one fingerprint",()=>{
    expect(matchesImpactBaseline(baseline,{...baseline,status:"matched"})).toBe(true);
    expect(matchesImpactBaseline(baseline,undefined)).toBe(false);
    expect(matchesImpactBaseline(baseline,{...baseline,status:"not_requested"})).toBe(false);
    expect(matchesImpactBaseline(baseline,{...baseline,status:"matched",input_hash:"new"})).toBe(false);
    expect(matchesImpactBaseline(baseline,{...baseline,status:"matched",asset_resolution_hash:"new"})).toBe(false);
  });
  it("explains refresh requirements without claiming a frozen historic snapshot",()=>{
    const stale=renderToStaticMarkup(<ModelSimulationBaselineNotice available stale busy={false} onRefresh={()=>{}}/>);
    expect(stale).toContain("分析基线已失效");expect(stale).toContain("再明确运行模拟");expect(stale).toContain("重新加载分析");
    const unavailable=renderToStaticMarkup(<ModelSimulationBaselineNotice available={false} stale={false} busy onRefresh={()=>{}}/>);
    expect(unavailable).toContain("未提供可复验基线");expect(unavailable).toContain('disabled=""');
    const ready=renderToStaticMarkup(<ModelSimulationBaselineNotice available stale={false} busy={false} onRefresh={()=>{}}/>);
    expect(ready).toContain("一致后才比较单指标变化");expect(ready).not.toContain("分析基线已失效");
  });
});
