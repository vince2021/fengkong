import { useLayoutEffect, useRef, useState } from "react";
import { api } from "./api";
import DecisionSupplyContractPanel from "./DecisionSupplyContractPanel";
import type { TenantAssetOverride, TenantInputContractConsumers, TenantInputContractPreview } from "./types";

export default function TenantInputContractPreviewPanel({candidate,modelKey,dirty=false}: {
  candidate:TenantAssetOverride;modelKey:string;dirty?:boolean;
}) {
  const [result,setResult]=useState<TenantInputContractPreview|null>(null);
  const [consumers,setConsumers]=useState<TenantInputContractConsumers|null>(null);
  const [detailModel,setDetailModel]=useState(modelKey);
  const [error,setError]=useState("");const [busy,setBusy]=useState(false);const sequence=useRef(0);
  useLayoutEffect(()=>{
    sequence.current++;setResult(null);setConsumers(null);setDetailModel(modelKey);setError("");setBusy(false);
    return ()=>{sequence.current++;};
  },[candidate.tenant_id,candidate.id,candidate.row_version,candidate.config_hash,modelKey,dirty]);
  const visibleResult = !dirty && result?.tenant_id===candidate.tenant_id && result.candidate.override_id===candidate.id
    && result.candidate.row_version===candidate.row_version && result.candidate.config_hash===candidate.config_hash
    && result.selection.model_key===detailModel ? result : null;
  const visibleConsumers = !dirty && consumers?.tenant_id===candidate.tenant_id && consumers.candidate.override_id===candidate.id
    && consumers.candidate.row_version===candidate.row_version && consumers.candidate.config_hash===candidate.config_hash ? consumers : null;
  async function check(selectedModel=modelKey) {
    if (dirty || busy) return;
    setDetailModel(selectedModel);
    const current=++sequence.current;setBusy(true);setError("");setResult(null);
    try {
      const next=await api.previewTenantInputContract(candidate.id,candidate.row_version,selectedModel);
      if (current!==sequence.current) return;
      if(next.tenant_id!==candidate.tenant_id || next.candidate.override_id!==candidate.id || next.candidate.config_hash!==candidate.config_hash
        || next.candidate.row_version!==candidate.row_version || next.selection.model_key!==selectedModel) throw new Error("口径检查响应与当前候选不一致，请重新检查");
      setResult(next);
    } catch(cause) {if(current===sequence.current)setError(cause instanceof Error ? cause.message : "候选口径检查失败");}
    finally {if(current===sequence.current)setBusy(false);}
  }
  async function checkConsumers(offset=0) {
    if (dirty || busy) return;
    const current=++sequence.current;setBusy(true);setError("");setConsumers(null);
    try {
      const next=await api.previewTenantInputConsumers(candidate.id,candidate.row_version,offset);
      if(current!==sequence.current)return;
      if(next.tenant_id!==candidate.tenant_id || next.candidate.override_id!==candidate.id || next.candidate.config_hash!==candidate.config_hash
        || next.candidate.row_version!==candidate.row_version || next.coverage.offset!==offset) throw new Error("消费者检查响应与当前候选不一致，请重新检查");
      setConsumers(next);
    } catch(cause) {if(current===sequence.current)setError(cause instanceof Error ? cause.message : "消费者口径检查失败");}
    finally {if(current===sequence.current)setBusy(false);}
  }
  return <section className="tenant-contract-preview" aria-label="候选供数口径检查">
    <h4>批准前核对供数口径影响</h4>
    <p>检查当前所选模型{modelKey}及其配套管线，比较已保存候选与当前授权版本；不执行评分或发布。</p>
    {dirty && <p>配置有未保存修改，请先保存草稿再检查，避免使用旧候选结果。</p>}
    <button type="button" disabled={dirty || busy || !modelKey} onClick={()=>void check()}>{busy ? "正在比较口径…" : "检查候选供数口径"}</button>
    <button type="button" disabled={dirty || busy} onClick={()=>void checkConsumers()}>检查当前各模型运行链</button>
    <p>各模型检查使用当前默认管线及授权目录。自选管线、灰度固定图、历史快照和在途任务需另行评估。</p>
    {error && <p role="alert">{error}</p>}
    {visibleConsumers && <ConsumerContractImpact result={visibleConsumers} busy={busy} onInspect={key=>void check(key)} onPage={offset=>void checkConsumers(offset)}/>}
    {visibleResult && <div><h4>模型{detailModel}的候选口径明细</h4><p role="status">{visibleResult.status === "not_referenced" ? "该候选未被所选模型引用，不代表没有其他消费者。" : visibleResult.status === "conflicts_detected" ? "候选图存在口径冲突，请核对下方引用。" : "所选模型下未检测到冲突，不代表全平台发布检查通过。"}</p>
      <p>新增冲突{visibleResult.new_conflict_fields.length}项 · 已消除{visibleResult.resolved_conflict_fields.length}项 · 仍存在{visibleResult.remaining_conflict_fields.length}项 · 变化字段{visibleResult.field_changes.length}项</p>
      {visibleResult.resolved_conflict_fields.length>0 && <p>已消除：{visibleResult.resolved_conflict_fields.join("、")}</p>}
      <details><summary>当前版本供数口径</summary><DecisionSupplyContractPanel contract={visibleResult.before} modelKey={detailModel} tenantId={candidate.tenant_id}/></details>
      <details open><summary>候选版本供数口径</summary><DecisionSupplyContractPanel contract={visibleResult.after} modelKey={detailModel} tenantId={candidate.tenant_id}/></details>
      {visibleResult.limitations.map(note=><p key={note}>{note}</p>)}
    </div>}
  </section>;
}

export function ConsumerContractImpact({result,busy,onInspect,onPage}:{result:TenantInputContractConsumers;busy:boolean;onInspect:(model:string)=>void;onPage:(offset:number)=>void}) {
  const c=result.coverage;
  const labels={not_referenced:"本运行链未引用",conflicts_detected:"引用且存在冲突",no_detected_conflicts:"引用，未检测到冲突",not_authorized:"不在模型授权范围",current_unavailable:"当前运行链无法解析",candidate_unavailable:"候选运行链无法解析",comparison_unavailable:"口径比较未完成"};
  return <div className="consumer-contract-impact">
    <h4>当前各模型的候选影响</h4>
    <p role="status">{result.status==="incomplete" ? "检查未完成，不能据此判断没有影响。" : result.status==="conflicts_detected" ? "已检查的默认运行链存在供数口径冲突。" : result.status==="not_referenced" ? "已检查的默认运行链未引用该候选；其他运行方式尚未覆盖。" : "已检查的默认运行链未检测到冲突，仍须独立复核。"}</p>
    <p>目录及兼容模板{c.total_models}个 · 本页检查成功{c.checked_models}个 · 引用{c.referenced_models}个 · 冲突{c.conflicting_models}个 · 失败{c.failed_models}个 · 未授权排除{c.excluded_models}个 · 后续待检查{c.remaining_models}个</p>
    <div className="table-scroll"><table><thead><tr><th>模型 / 当前版本</th><th>当前默认管线</th><th>检查结果</th><th>字段变化及冲突</th><th>操作</th></tr></thead><tbody>
      {result.models.map(row=><tr key={row.model_key}>
        <td><strong>{row.model_name}</strong><code>{row.model_key} @ {row.current_model_version ?? "未解析"}</code></td>
        <td>{row.current_pipeline ? `${row.current_pipeline.code} @ ${row.current_pipeline.version}` : row.error ? "未解析" : "旧版评级链"}</td>
        <td>{labels[row.status]}{row.error && <p role="alert">{row.error.code}：{row.error.message}</p>}</td>
        <td>{row.error ? "未知，不能推断未引用" : <><p>变化{row.changed_fields?.length ?? 0}项 · 新增冲突{row.new_conflict_fields?.length ?? 0}项 · 消除{row.resolved_conflict_fields?.length ?? 0}项 · 仍有{row.remaining_conflict_fields?.length ?? 0}项</p>
          {!!row.changed_fields?.length && <details><summary>变化字段</summary>{row.changed_fields.map(path=><code key={path}>{path}</code>)}</details>}
          {!!row.candidate_conflicts?.length && <details><summary>候选冲突字段（含既有冲突）</summary>{row.candidate_conflicts.map(field=><p key={field.field_path}><code>{field.field_path}</code>{field.exclusion_reason}</p>)}</details>}
        </>}</td>
        <td><button type="button" className="mini-button" disabled={busy || !!row.error} onClick={()=>onInspect(row.model_key)}>查看完整口径</button></td>
      </tr>)}
    </tbody></table></div>
    {c.offset>0 && <button type="button" disabled={busy} onClick={()=>onPage(Math.max(0,c.offset-c.limit))}>上一页</button>}
    {c.remaining_models>0 && <button type="button" disabled={busy} onClick={()=>onPage(c.offset+c.returned_models)}>继续检查下一页</button>}
    {result.limitations.map(note=><p key={note}>{note}</p>)}
  </div>;
}
