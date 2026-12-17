import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import DecisionPreparationDiagnostics from "./DecisionPreparationDiagnostics";
import ModelImportPreparationPanel from "./ModelImportPreparationPanel";
import ModelInputComparisonPanel from "./ModelInputComparisonPanel";
import { counterpartyPreparationRequest, modelPreparationAssets } from "./counterpartyModelPreparation";
import type { ModelImportDraft, ModelImportPreparation } from "./modelImportPreparation";
import { downloadSupplementDraft, modelSupplementValues } from "./modelSupplement";
import { resolvePreparationFocus, type ModelPreparationFocus } from "./modelPreparationNavigation";
import type { Counterparty, CounterpartySupplementDraft, DecisionContract, DecisionInputPreflight, DecisionScenario, SupplyAssetTarget } from "./types";

export default function CounterpartyModelPreparationPanel({tenantId,rows,focus,onReturnToAnalysis,onPrepareImport,onOpenAsset}: {
  tenantId:string;rows:Counterparty[];focus?:ModelPreparationFocus|null;onReturnToAnalysis?:(target:ModelPreparationFocus)=>void;onPrepareImport?:(draft:ModelImportDraft)=>void;onOpenAsset?:(target:SupplyAssetTarget)=>void;
}) {
  const activeFocus=focus?.tenantId===tenantId ? focus : null;
  const [opened,setOpened]=useState(Boolean(activeFocus));
  const workspaceView=useRef<HTMLElement|null>(null);
  useEffect(()=>{
    if (!activeFocus) return;
    setOpened(true);
    workspaceView.current?.scrollIntoView({behavior:"smooth",block:"start"});
  },[activeFocus?.requestId]);
  return <section className="panel counterparty-model-preparation" ref={workspaceView} aria-label="客商模型供数工作区">
    <header><div><span>MODEL DATA PREPARATION</span><h2>按模型准备客商资料</h2><p>选择企业、业务场景和授权模型，先检查资料缺口，再按字段口径填写或恢复供数草稿。</p></div><button className="primary-button" type="button" onClick={()=>setOpened(value=>!value)}>{opened ? "关闭模型供数工作区" : "打开模型供数工作区"}</button></header>
    <p>仅检查当前资料，未提供值不当作0或false；本工作区不执行评级或授信。表单从空白开始。存量补数可只填变化项，先预览合并差异；普通覆盖更新会替换完整主数据，仍须保留原资料。</p>
    <p>关闭工作区或切换企业、模型、场景会清除当前供数编辑，请先下载保存草稿；之后可按同一模型合同恢复继续。</p>
    {activeFocus && <aside className="model-preparation-origin" aria-label="模型实验室资料定位">
      <strong>来自模型实验室 · {rows.find(row=>row.id===activeFocus.counterpartyId)?.name ?? activeFocus.counterpartyId}</strong>
      <p>目标模型：{activeFocus.modelKey}。已带入客商与模型，版本按最新授权目录读取；请主动检查，再填写真实资料。供数检查与评级分别执行，完成后返回重新分析。</p>
      {onReturnToAnalysis && <><button className="secondary" type="button" onClick={()=>onReturnToAnalysis(activeFocus)}>返回原客商的模型实验室重新分析</button><p>返回会离开此工作区，请先下载未保存的供数草稿；本操作不会自动提交资料或执行正式评级。</p></>}
    </aside>}
    {opened && <PreparationWorkspace key={activeFocus?.requestId ?? "manual"} tenantId={tenantId} rows={rows} focus={activeFocus} onPrepareImport={onPrepareImport} onOpenAsset={onOpenAsset}/>}
  </section>;
}

function PreparationWorkspace({tenantId,rows,focus,onPrepareImport,onOpenAsset}: {tenantId:string;rows:Counterparty[];focus?:ModelPreparationFocus|null;onPrepareImport?:(draft:ModelImportDraft)=>void;onOpenAsset?:(target:SupplyAssetTarget)=>void}) {
  const [contract,setContract]=useState<DecisionContract|null>(null);
  const [loading,setLoading]=useState(false);
  const [checking,setChecking]=useState(false);
  const [error,setError]=useState("");
  const [query,setQuery]=useState("");
  const [counterpartyId,setCounterpartyId]=useState(focus?.counterpartyId ?? "");
  const [modelKey,setModelKey]=useState(focus?.modelKey ?? "");
  const [modelVersion,setModelVersion]=useState("");
  const [pipelineVersion,setPipelineVersion]=useState("");
  const [scenario,setScenario]=useState<DecisionScenario>("enterprise_rating");
  const [result,setResult]=useState<{key:string;report:DecisionInputPreflight}|null>(null);
  const [supplement,setSupplement]=useState<{draft:CounterpartySupplementDraft;preparation:ModelImportPreparation}|null>(null);
  const [preparingSupplement,setPreparingSupplement]=useState(false);
  const supplementSequence=useRef(0);const supplementView=useRef<HTMLElement|null>(null);
  const directorySequence=useRef(0);const preflightSequence=useRef(0);
  const available=rows.filter(item=>item.status!=="archived" && (!item.tenant_id || item.tenant_id===tenantId));
  const selected=available.find(item=>item.id===counterpartyId);
  const filtered=available.filter(item=>`${item.name} ${item.id} ${item.credit_code}`.toLowerCase().includes(query.trim().toLowerCase()));
  const options=selected && !filtered.some(item=>item.id===selected.id) ? [selected,...filtered] : filtered;
  const assets=useMemo(()=>contract ? modelPreparationAssets(contract,modelKey,modelVersion,pipelineVersion) : null,[contract,modelKey,modelVersion,pipelineVersion]);
  const selectionKey=JSON.stringify([tenantId,counterpartyId,selected?.profile_hash,selected?.row_version,selected?.updated_at,modelKey,modelVersion,pipelineVersion,scenario]);
  useEffect(()=>{preflightSequence.current++;setResult(null);setChecking(false);setError("");invalidateSupplement();},[selectionKey]);
  useEffect(()=>{void loadDirectory();return ()=>{directorySequence.current++;preflightSequence.current++;supplementSequence.current++;};},[tenantId]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(()=>{if(supplement) supplementView.current?.scrollIntoView({behavior:"smooth",block:"start"});},[supplement]);

  function invalidateSupplement() {supplementSequence.current++;setSupplement(null);setPreparingSupplement(false);}
  async function previewSupplement(preparation:ModelImportPreparation) {
    if(!contract || !selected || !report || !onPrepareImport) return;
    const sequence=++supplementSequence.current;setPreparingSupplement(true);setSupplement(null);setError("");
    try {
      const request=counterpartyPreparationRequest(contract,selected.id,modelKey,modelVersion,pipelineVersion,scenario,"CP-SUPPLEMENT-PREVIEW");
      const draft=await api.counterpartySupplementDraft(selected.id,{assets:request.assets,readiness_hash:report.readiness.readiness_hash,values:modelSupplementValues(preparation)});
      if(sequence!==supplementSequence.current) return;
      if(draft.tenant_id!==tenantId || draft.counterparty_id!==selected.id) throw new Error("补数预览与当前租户或客商不一致，请重新检查");
      setSupplement({draft,preparation});
    } catch(cause) {if(sequence===supplementSequence.current) setError(cause instanceof Error ? cause.message : "补数差异准备失败");}
    finally {if(sequence===supplementSequence.current) setPreparingSupplement(false);}
  }

  function chooseVersion(next:DecisionContract,key:string,version:string) {
    setModelKey(key);setModelVersion(version);
    const resolved=modelPreparationAssets(next,key,version);
    setPipelineVersion(resolved.pipeline ? String(resolved.pipeline.version) : "");
  }
  async function loadDirectory() {
    const sequence=++directorySequence.current;preflightSequence.current++;
    invalidateSupplement();
    setContract(null);setModelVersion("");setPipelineVersion("");setResult(null);setChecking(false);setLoading(true);setError("");
    try {
      const next=await api.decisionContract();
      if(sequence!==directorySequence.current) return;
      if(next.tenant_id!==tenantId) throw new Error("模型目录租户与当前身份不一致，请重新登录核对");
      setContract(next);
      if(focus) {
        const target=resolvePreparationFocus({...focus,counterpartyId,modelKey},tenantId,rows,next);
        setCounterpartyId(target.counterpartyId);setModelKey(target.modelKey);
        setModelVersion(target.modelVersion);setPipelineVersion(target.pipelineVersion);
        return;
      }
      const model=next.models.find(item=>item.key===modelKey) ?? next.models.find(item=>item.key==="general") ?? next.models[0];
      const version=model?.versions.find(item=>item.version===model.active_version) ?? model?.versions[0];
      chooseVersion(next,model?.key ?? "",version?.version ?? "");
    } catch(cause) {if(sequence===directorySequence.current) setError(cause instanceof Error ? cause.message : "模型目录加载失败");}
    finally {if(sequence===directorySequence.current) setLoading(false);}
  }
  async function check() {
    if(!contract || !selected || !assets?.pipeline || checking) return;
    const sequence=++preflightSequence.current;const key=selectionKey;
    invalidateSupplement();
    setChecking(true);setResult(null);setError("");
    try {
      const request=counterpartyPreparationRequest(contract,selected.id,modelKey,modelVersion,pipelineVersion,scenario,`CP-PREP-${crypto.randomUUID()}`);
      const report=await api.decisionInputReadiness(request);
      if(sequence!==preflightSequence.current) return;
      if(report.tenant_id!==tenantId || report.request_id!==request.request_id) throw new Error("资料检查响应与当前请求不一致，请重新检查");
      setResult({key,report});
    } catch(cause) {if(sequence===preflightSequence.current) setError(cause instanceof Error ? cause.message : "模型资料检查失败");}
    finally {if(sequence===preflightSequence.current) setChecking(false);}
  }
  const report=result?.key===selectionKey ? result.report : null;
  const qualityMode=contract?.input_quality_policy.scenario_modes[scenario] ?? contract?.input_quality_policy.default_mode;
  return <div>
    <div className="counterparty-model-controls">
      <label>查找准备资料的客商<input value={query} onChange={event=>setQuery(event.target.value)} placeholder="名称、编号或信用代码"/></label>
      <label>资料检查客商<select value={counterpartyId} onChange={event=>setCounterpartyId(event.target.value)}><option value="">请选择当前租户客商</option>{options.map(item=><option key={item.id} value={item.id}>{item.name} · {item.id}</option>)}</select></label>
      <label>资料用途<select value={scenario} onChange={event=>setScenario(event.target.value as DecisionScenario)}><option value="enterprise_rating">企业评级</option><option value="supplier_admission">供应商准入</option><option value="credit_limit">授信额度</option><option value="payment_term">账期决策</option></select></label>
      <label>供数目标模型<select value={modelKey} disabled={!contract} onChange={event=>{const key=event.target.value;const model=contract?.models.find(item=>item.key===key);if(contract) chooseVersion(contract,key,model?.active_version ?? model?.versions[0]?.version ?? "");}}><option value="">请选择授权模型</option>{contract?.models.map(model=><option key={model.key} value={model.key}>{model.name}</option>)}</select></label>
      <label>供数模型版本<select value={modelVersion} disabled={!assets?.model} onChange={event=>contract && chooseVersion(contract,modelKey,event.target.value)}><option value="">请选择授权模型版本</option>{assets?.model?.versions.map(version=><option key={version.version} value={version.version}>{version.version}</option>)}</select></label>
      <label>配套决策管线版本<select value={pipelineVersion} disabled={!assets?.pipelines.length} onChange={event=>setPipelineVersion(event.target.value)}><option value="">请选择配套管线版本</option>{assets?.pipelines.map(pipeline=><option key={String(pipeline.version)} value={String(pipeline.version)}>{pipeline.name} · {pipeline.version}{pipeline.is_active ? " · 当前" : ""}</option>)}</select></label>
    </div>
    <p>{loading ? "正在读取当前租户授权模型目录…" : contract ? `当前场景来源要求：${qualityMode==="required" ? "必须提供可核验导入来源" : "观察来源并保留诊断"} · 平台策略v${contract.input_quality_policy.policy_version}；服务器检查时重新读取。` : "尚未取得授权目录，不能检查或准备资料。"}</p>
    {contract && !assets?.pipeline && <p role="alert">当前模型版本没有可用的配套管线，请刷新目录或联系模型管理员。</p>}
    {!available.length && <p>当前没有可用客商，请先维护主体资料或完成首次导入。</p>}
    <footer><button className="primary-button" type="button" disabled={loading || checking || !selected || !assets?.pipeline} onClick={()=>void check()}>{checking ? "正在检查模型资料…" : "检查模型资料与生成供数表单"}</button><button className="secondary" type="button" disabled={loading} onClick={()=>void loadDirectory()}>刷新授权模型目录</button></footer>
    {error && <p role="alert">{error}</p>}
    {report && <section aria-label="客商模型资料检查结果">
      <h3>{selected?.name} · 当前模型资料检查</h3>
      <DecisionPreparationDiagnostics report={report} counterpartyId={counterpartyId}/>
      <ModelImportPreparationPanel report={report} onPrepareImport={onPrepareImport} onPrepareSupplement={onPrepareImport ? prepared=>void previewSupplement(prepared) : undefined} onDraftChanged={invalidateSupplement} onOpenAsset={onOpenAsset ? target=>onOpenAsset({...target,counterpartyId}) : undefined}/>
      {preparingSupplement && <p role="status">正在核对读取基线并合并当前存量资料…</p>}
      {supplement && <section className="counterparty-supplement-preview" ref={supplementView} aria-label="存量补数差异预览">
        <h3>存量补数差异预览</h3><p>{selected?.name} · 基线v{supplement.draft.baseline.row_version} · 共{supplement.draft.changes.length}项变化。其他字段保留原资料；修改表单后须重新预览。</p>
        <div className="sandbox-supplement-table"><table><thead><tr><th>补数字段</th><th>原资料</th><th>合并后</th></tr></thead><tbody>{supplement.draft.changes.map(change=><tr key={change.field_path}><td><strong>{supplement.preparation.fields.find(field=>field.target_field===change.field_path)?.contract.label ?? "模型输入资料"}</strong><code>{change.field_path}</code></td><td>{change.before_present ? JSON.stringify(change.before) : "未提供"}</td><td>{JSON.stringify(change.after)}</td></tr>)}</tbody></table></div>
        {supplement.draft.input_comparison && <ModelInputComparisonPanel comparison={supplement.draft.input_comparison}/>}
        {supplement.draft.screening_comparison && <section aria-label="补数前后筛查诊断"><h4>风险筛查输入变化</h4><p>已求值{supplement.draft.screening_comparison.before.evaluated_count}/{supplement.draft.screening_comparison.before.total_count}项 → {supplement.draft.screening_comparison.after.evaluated_count}/{supplement.draft.screening_comparison.after.total_count}项；仍有{supplement.draft.screening_comparison.after.degraded_count}项降级。</p>{supplement.draft.screening_comparison.limitations.map(note=><p key={note}>{note}</p>)}</section>}
        {supplement.draft.limitations.map(note=><p key={note}>{note}</p>)}
        <p>下载文件含所选企业的完整合并资料，请按客户数据要求保存。客商导入区可识别补数包并载入JSON、覆盖更新及空映射；基线不一致会阻断，请重新检查后生成，不要删除基线。</p>
        <footer><button className="secondary" type="button" onClick={()=>downloadSupplementDraft(supplement.draft)}>下载完整补数导入 JSON</button><button className="primary-button" type="button" onClick={()=>onPrepareImport?.({tenant_id:tenantId,preparation:supplement.preparation,supplement:supplement.draft})}>按此差异准备受控补数导入</button><button className="secondary" type="button" onClick={invalidateSupplement}>取消补数预览</button></footer>
      </section>}
    </section>}
  </div>;
}
