import type { EnterpriseIndicatorObservation, IndicatorObservationApplicability } from "./types";

export default function IndicatorObservationDefinition({observation,applicability}:{observation:EnterpriseIndicatorObservation;applicability?:IndicatorObservationApplicability}) {
  const snapshot=observation.definition_snapshot;
  const applied=applicability?.applied.find(item=>item.id===observation.id);
  const excluded=applicability?.excluded.find(item=>item.id===observation.id);
  return <div className="observation-definition">
    {observation.status==="verified" && <p className={applied ? "observation-applied" : "observation-excluded"}>{applied ? "已用于本次计算：提交口径与本次固定定义一致。" : excluded ? `已核验但未用于本次计算：${excluded.reason}` : applicability ? "本次未使用此记录，请核对当前有效证据及模型引用。" : "尚未取得本次计算的适用性结果，请重新加载分析。"}</p>}
    {excluded && <small>诊断：{excluded.reason_code}{excluded.conflicting_fields.length ? ` · ${excluded.conflicting_fields.join("、")}` : ""}</small>}
    {!snapshot || !observation.definition_snapshot_hash ? <p>历史记录未固定指标口径，不能据此确认适用当前模型；请重新核对并提交证据。</p> : <details><summary>提交时固定的指标口径 · {snapshot.version === null ? "旧版静态池" : snapshot.version}</summary>
    <p>指标{snapshot.indicator_id}。该版本用于核对提交与复核时的定义，已核验不代表适用任意后续模型。</p>
    <pre>{JSON.stringify(snapshot.entry_contract,null,2)}</pre>
  </details>}
  </div>;
}
