import type { ModelImpact, ModelImpactBaseline } from "./types";

export function matchesImpactBaseline(expected:ModelImpactBaseline, actual:ModelImpact["baseline_check"]):boolean {
  return actual?.status==="matched" && actual.schema_version===expected.schema_version && actual.input_hash===expected.input_hash && actual.asset_resolution_hash===expected.asset_resolution_hash;
}

export function ModelSimulationBaselineNotice({available,stale,busy,onRefresh}:{available:boolean;stale:boolean;busy:boolean;onRefresh:()=>void}) {
  return <div className={`simulation-baseline-notice ${stale || !available ? "attention" : ""}`}>
    <p>{stale ? "分析基线已失效：资料或配置发生变化，或模拟结果无法确认与当前分析一致。请重新加载后核对，再明确运行模拟。" : available ? "模拟前会核对本次分析的数据与配置；一致后才比较单指标变化。" : "当前分析未提供可复验基线，请重新加载；仍不可用时请联系管理员检查服务版本。"}</p>
    <button type="button" disabled={busy} onClick={onRefresh}>重新加载分析</button>
  </div>;
}
