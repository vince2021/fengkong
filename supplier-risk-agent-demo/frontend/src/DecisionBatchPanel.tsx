import { useEffect, useMemo, useRef, useState } from "react";

import { api } from "./api";
import DecisionBatchRecoveryPanel from "./DecisionBatchRecoveryPanel";
import DecisionBatchProgressPanel from "./DecisionBatchProgressPanel";
import DecisionBatchEvidencePanel from "./DecisionBatchEvidencePanel";
import DecisionBatchReadinessPanel from "./DecisionBatchReadinessPanel";
import DecisionBatchCounterpartyPicker, { type BatchCounterparty } from "./DecisionBatchCounterpartyPicker";
import type { DecisionBatchInputReadiness, DecisionJobCreatePayload, DecisionScenario } from "./types";
import type { CounterpartyImportDecisionDraft } from "./types";
import type { ModelImportDraft } from "./modelImportPreparation";
import type { DecisionJobItemEvidence, DecisionJobProgress } from "./types";
import type { DecisionContract, DecisionJob, DecisionRecoveryDraft, DecisionRequestPayload, DecisionSandboxPackage, DecisionWebhook } from "./types";

type Notice = { kind: "error" | "success"; text: string };
type Props = { contract: DecisionContract; sandbox: DecisionSandboxPackage; canExecute: boolean; onNotice: (notice: Notice) => void; onPrepareRecovery: (draft: DecisionRecoveryDraft) => Promise<void>; initialImportDraft?: CounterpartyImportDecisionDraft | null; onImportDraftConsumed?: () => void;onPrepareImport?:(draft:ModelImportDraft)=>void };

const statusLabels: Record<string, string> = {
  queued: "等待执行", running: "执行中", completed: "全部成功", completed_with_errors: "部分成功", failed: "执行失败",
  pending: "待投递", retry_scheduled: "等待重试", delivered: "已送达", dead_letter: "死信",
};

function nextJobKey(): string {
  const stamp = new Date().toISOString().replace(/[-:TZ.]/g, "").slice(0, 14);
  return `ERP-BATCH-${stamp}-${crypto.randomUUID()}`;
}

export default function DecisionBatchPanel({ contract, sandbox, canExecute, onNotice, onPrepareRecovery, initialImportDraft, onImportDraftConsumed, onPrepareImport }: Props) {
  const [importOrigin] = useState(initialImportDraft);
  useEffect(() => { if (initialImportDraft) onImportDraftConsumed?.(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const [jobs, setJobs] = useState<DecisionJob[]>([]);
  const [selectedCounterparties, setSelectedCounterparties] = useState<BatchCounterparty[]>(() => initialImportDraft?.items ?? sandbox.samples.slice(0, 3).map((item) => ({...item,id:item.counterparty_id})));
  const selectedIds = useMemo(() => selectedCounterparties.map((item) => item.id), [selectedCounterparties]);
  const [jobKey, setJobKey] = useState(() => initialImportDraft?.suggested_job_key ?? nextJobKey());
  const [callbackEnabled, setCallbackEnabled] = useState(!initialImportDraft);
  const [working, setWorking] = useState(false);
  const [jobLookupId, setJobLookupId] = useState("");
  const [readingJobs, setReadingJobs] = useState(false);
  const jobsReadEpoch = useRef(0);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [webhooks, setWebhooks] = useState<DecisionWebhook[]>([]);
  const [recovering, setRecovering] = useState(false);
  const [itemEvidence, setItemEvidence] = useState<DecisionJobItemEvidence | null>(null);
  const [evidenceLoading, setEvidenceLoading] = useState(false);
  const [evidenceError, setEvidenceError] = useState("");
  const evidenceRequest = useRef(0);
  const [jobProgress, setJobProgress] = useState<DecisionJobProgress | null>(null);
  const [progressLoading, setProgressLoading] = useState(false);
  const [progressError, setProgressError] = useState("");
  const progressRequest = useRef(0);
  const [checkingBatch, setCheckingBatch] = useState(false);
  const [batchPreflight, setBatchPreflight] = useState<{key: string; report: DecisionBatchInputReadiness} | null>(null);
  const preflightRequest = useRef(0);
  const initialModel = contract.models.find((item) => item.key === "general") ?? contract.models[0];
  const initialVersion = initialModel?.versions.find((item) => item.version === initialModel.active_version) ?? initialModel?.versions[0];
  const initialPipeline = contract.pipelines.find((item) => item.code === initialVersion?.pipeline_code && item.is_active)
    ?? contract.pipelines.find((item) => item.is_active) ?? contract.pipelines[0];
  const [selection, setSelection] = useState(() => ({modelKey: initialModel?.key ?? "", modelVersion: initialVersion?.version ?? "",
    pipelineCode: initialPipeline?.code ?? "", pipelineVersion: String(initialPipeline?.version ?? "")}));
  const [scenario, setScenario] = useState<DecisionScenario>(initialImportDraft ? "enterprise_rating" : "supplier_admission");
  const [sourceSystem, setSourceSystem] = useState(initialImportDraft ? "COUNTERPARTY-IMPORT" : "ERP-SANDBOX");
  const [qualityBatchId, setQualityBatchId] = useState(initialImportDraft?.source_batch_id ?? "");
  const [requireQuality, setRequireQuality] = useState(Boolean(initialImportDraft));

  const selectedJob = jobs.find((job) => job.id === selectedJobId) ?? jobs[0] ?? null;
  useEffect(() => {
    evidenceRequest.current += 1;
    setItemEvidence(null); setEvidenceError(""); setEvidenceLoading(false);
    return () => { evidenceRequest.current += 1; };
  }, [selectedJob?.id, selectedJob?.evidence.evidence_hash, selectedJob?.row_version]);
  useEffect(() => {
    progressRequest.current += 1;
    setJobProgress(null); setProgressError(""); setProgressLoading(false);
    return () => { progressRequest.current += 1; };
  }, [selectedJob?.id, selectedJob?.row_version]);
  const model = contract.models.find((item) => item.key === selection.modelKey);
  const modelVersion = model?.versions.find((item) => item.version === selection.modelVersion);
  const pipelineVersions = contract.pipelines.filter((item) => item.code === selection.pipelineCode);
  const pipeline = pipelineVersions.find((item) => String(item.version) === selection.pipelineVersion);
  const selectionValid = Boolean(model && modelVersion && pipeline);
  const keyValid = /^[A-Za-z0-9][A-Za-z0-9_.:-]{3,118}$/.test(jobKey.trim());
  const platformQuality = contract.input_quality_policy.scenario_modes[scenario] ?? contract.input_quality_policy.default_mode;

  function selectModel(key: string, versionId?: string) {
    const nextModel = contract.models.find((item) => item.key === key);
    const version = nextModel?.versions.find((item) => item.version === (versionId ?? nextModel.active_version)) ?? nextModel?.versions[0];
    const nextPipeline = contract.pipelines.find((item) => item.code === version?.pipeline_code && item.is_active)
      ?? contract.pipelines.find((item) => item.code === version?.pipeline_code)
      ?? contract.pipelines.find((item) => item.is_active) ?? contract.pipelines[0];
    setSelection({modelKey:key, modelVersion:version?.version ?? "", pipelineCode:nextPipeline?.code ?? "", pipelineVersion:String(nextPipeline?.version ?? "")});
  }

  async function loadJobs(preferredId?: string, reportError = true) {
    const epoch = ++jobsReadEpoch.current;
    setReadingJobs(true);
    try {
      const rows = await api.decisionJobs();
      if (epoch !== jobsReadEpoch.current) return false;
      setJobs(rows);
      if (preferredId) setSelectedJobId(preferredId);
      return true;
    } catch (error) {
      if (reportError && epoch === jobsReadEpoch.current) onNotice({ kind: "error", text: error instanceof Error ? error.message : "批量任务加载失败" });
      return false;
    } finally { if (epoch === jobsReadEpoch.current) setReadingJobs(false); }
  }

  useEffect(() => { void loadJobs(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => { jobsReadEpoch.current += 1; }, []);

  async function lookupJob() {
    const id = jobLookupId.trim();
    if (!id || working || readingJobs) return;
    const epoch = ++jobsReadEpoch.current;
    setReadingJobs(true);
    try {
      const job = await api.decisionJob(id);
      if (epoch !== jobsReadEpoch.current) return;
      setJobs(current => [job, ...current.filter(item => item.id !== job.id)]);
      setSelectedJobId(job.id);
      onNotice({kind:"success",text:`已只读查询任务 ${job.job_key}；未重新创建或执行。`});
    } catch {
      if (epoch === jobsReadEpoch.current) onNotice({kind:"error",text:`未能读取任务 ${id}，请核对任务 ID、当前租户与权限后重试。下方若有结果，仍为先前读取的任务。`});
    } finally { if (epoch === jobsReadEpoch.current) setReadingJobs(false); }
  }

  useEffect(() => {
    if (!selectedJob) { setWebhooks([]); return; }
    void api.decisionJobWebhooks(selectedJob.id).then(setWebhooks).catch(() => setWebhooks([]));
  }, [selectedJob?.id, selectedJob?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  const requests = useMemo<DecisionRequestPayload[]>(() => selectedIds.map((id, index) => ({
    request_id: `${jobKey.trim()}-ITEM-${String(index + 1).padStart(3, "0")}`,
    counterparty_id: id,
    input: null,
    input_evidence: { counterparty_import_batch_id: qualityBatchId.trim() || null, require_quality_evidence: requireQuality },
    assets: {
      model_key: model?.key ?? "", model_version: modelVersion?.version ?? null,
      pipeline_code: pipeline?.code ?? null, pipeline_version: pipeline?.version ?? null,
      rule_set_versions: {}, rule_versions: {},
    },
    metadata: { source_system: sourceSystem.trim(), scenario },
  })), [jobKey, model?.key, modelVersion?.version, pipeline?.code, pipeline?.version, selectedIds, scenario, sourceSystem, qualityBatchId, requireQuality]);
  const jobPayload = useMemo<DecisionJobCreatePayload>(() => ({
    job_key: jobKey.trim(), requests,
    callback: callbackEnabled
      ? { mode: "sandbox", endpoint_url: "sandbox://customer-it/decision-callback", secret_reference: "sandbox-webhook-v1", simulate_status_sequence: [503, 200], max_attempts: 3 }
      : { mode: "none", endpoint_url: "", secret_reference: "", simulate_status_sequence: [200], max_attempts: 3 },
  }), [jobKey, requests, callbackEnabled]);
  const preflightKey = JSON.stringify(jobPayload);
  useEffect(() => () => { preflightRequest.current += 1; }, []);

  async function checkBatch() {
    const request = ++preflightRequest.current;
    const key = preflightKey;
    setCheckingBatch(true); setBatchPreflight(null);
    try {
      const report = await api.decisionBatchInputReadiness(jobPayload);
      if (request === preflightRequest.current) setBatchPreflight({key, report});
    } catch (error) {
      if (request === preflightRequest.current) onNotice({kind:"error",text:error instanceof Error ? error.message : "批量输入预检失败"});
    } finally {
      if (request === preflightRequest.current) setCheckingBatch(false);
    }
  }

  async function createAndRun() {
    if (!canExecute) { onNotice({ kind: "error", text: "当前身份没有批量决策执行权限" }); return; }
    if (!requests.length) { onNotice({ kind: "error", text: "至少选择一个客商" }); return; }
    setWorking(true);
    try {
      const created = await api.createDecisionJob(jobPayload);
      setJobs((current) => [created, ...current.filter((item) => item.id !== created.id)]);
      setSelectedJobId(created.id);
      const completed = await api.runDecisionJob(created.id);
      setJobs((current) => [completed, ...current.filter((item) => item.id !== completed.id)]);
      const refreshed = await loadJobs(completed.id, false);
      setJobKey(nextJobKey());
      const outcome = completed.failed_count ? `批量任务 ${completed.job_key} 完成：成功 ${completed.succeeded_count}，失败 ${completed.failed_count}` : `批量任务 ${completed.job_key} 全部执行成功`;
      onNotice({ kind: refreshed ? "success" : "error", text: refreshed ? outcome : `${outcome}；任务列表读取失败，已保留本次执行结果。请使用台账“刷新任务列表”只读核对，无需重新创建或执行。` });
    } catch (error) {
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "批量任务执行失败" });
    } finally {
      setWorking(false);
    }
  }

  async function actOnWebhook(delivery: DecisionWebhook, action: "retry" | "redeliver") {
    try {
      const updated = action === "retry" ? await api.retryDecisionWebhook(delivery.id) : await api.redeliverDecisionWebhook(delivery.id);
      setWebhooks((current) => current.map((item) => item.id === updated.id ? updated : item));
      onNotice({ kind: "success", text: updated.status === "delivered" ? "Webhook 已送达，投递证据已更新" : "Webhook 操作已记录" });
    } catch (error) {
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "Webhook 操作失败" });
    }
  }

  async function prepareRecovery(jobId: string, index: number) {
    setRecovering(true);
    try {
      await onPrepareRecovery(await api.decisionRecoveryDraft(jobId, index));
    } catch (error) {
      onNotice({kind: "error", text: error instanceof Error ? error.message : "修正请求加载失败"});
    } finally { setRecovering(false); }
  }

  async function inspectProgress(jobId: string) {
    const epoch = ++progressRequest.current;
    setJobProgress(null); setProgressError(""); setProgressLoading(true);
    try {
      const report = await api.decisionJobProgress(jobId);
      if (report.job_id !== jobId || report.schema_version !== "decision-job-progress-v1" || report.read_only !== true) throw new Error("逐项进度响应与原任务不匹配");
      if (epoch === progressRequest.current) setJobProgress(report);
    } catch {
      if (epoch === progressRequest.current) setProgressError("未能核对逐项日志；可能是权限、服务版本或记录完整性问题。请保留原任务 ID 并联系运维，不要据此重新执行。");
    } finally { if (epoch === progressRequest.current) setProgressLoading(false); }
  }

  async function inspectEvidence(jobId: string, index: number) {
    const request = ++evidenceRequest.current;
    setItemEvidence(null); setEvidenceError(""); setEvidenceLoading(true);
    try {
      const evidence = await api.decisionJobItemEvidence(jobId, index);
      if (request === evidenceRequest.current) setItemEvidence(evidence);
    } catch (error) {
      if (request === evidenceRequest.current) setEvidenceError(error instanceof Error ? error.message : "成功项证据核验失败");
    } finally {
      if (request === evidenceRequest.current) setEvidenceLoading(false);
    }
  }

  return <div className="sandbox-batch-layout">
    <section className="sandbox-batch-builder">
      <header className="sandbox-panel-head"><div><span>BATCH ORCHESTRATION</span><h2>批量决策任务</h2><p>排队时固定资产版本、输入与质量证据，逐笔保留成功和失败记录。</p></div><strong>{selectedIds.length} / 100</strong></header>
      {importOrigin && <section className="sandbox-import-origin" aria-label="导入批次草稿来源"><strong>来自导入批次 {importOrigin.source_import_key}</strong><p>已带入本组{importOrigin.items.length}户（当前可用共{importOrigin.total}户），排除{importOrigin.excluded.length}行。请选择合适模型、重新预检后明确执行。</p><p>当前为可编辑草稿，未创建决策任务；客商或来源配置变化后仍按最终请求检查，不承诺重现原导入快照。</p>{importOrigin.excluded.length > 0 && <details><summary>查看排除客商与原因</summary><ul>{importOrigin.excluded.map((row,index) => <li key={`${row.counterparty_id}-${index}`}>{row.counterparty_id} · {({not_written_by_batch:"本批次未写入（跳过/拒绝）",duplicate_subject:"重复主体",counterparty_missing:"客商已不存在",counterparty_archived:"客商已归档",profile_changed:"当前画像已变化"})[row.reason]}</li>)}</ul></details>}</section>}
      <div className="sandbox-batch-controls">
        <label><span>job_key</span><input disabled={working || checkingBatch} maxLength={119} value={jobKey} onChange={(event) => setJobKey(event.target.value)} /></label>
        <label className="sandbox-toggle"><input disabled={working || checkingBatch} type="checkbox" checked={callbackEnabled} onChange={(event) => setCallbackEnabled(event.target.checked)} /><span><b>模拟 Webhook 回调</b><small>首次返回 503，重试后 200</small></span></label>
      </div>
      <fieldset className="sandbox-batch-config" disabled={working || checkingBatch}>
        <legend>本批次决策配置</legend>
        <label><span>批量业务场景</span><select value={scenario} onChange={(event) => setScenario(event.target.value as DecisionScenario)}><option value="supplier_admission">供应商准入</option><option value="enterprise_rating">企业评级</option><option value="credit_limit">授信额度</option><option value="payment_term">账期决策</option></select></label>
        <label><span>批量来源系统</span><input value={sourceSystem} maxLength={128} onChange={(event) => setSourceSystem(event.target.value)} /></label>
        <label><span>批量模型</span><select value={selection.modelKey} onChange={(event) => selectModel(event.target.value)}>{contract.models.map((item) => <option key={item.key} value={item.key}>{item.name}</option>)}</select></label>
        <label><span>批量模型版本</span><select value={selection.modelVersion} onChange={(event) => selectModel(selection.modelKey, event.target.value)}>{model?.versions.map((item) => <option key={item.version} value={item.version}>{item.version}</option>)}</select></label>
        <label><span>批量决策管线</span><select value={selection.pipelineCode} onChange={(event) => {
          const next = contract.pipelines.find((item) => item.code === event.target.value && item.is_active) ?? contract.pipelines.find((item) => item.code === event.target.value);
          setSelection((current) => ({...current, pipelineCode:event.target.value, pipelineVersion:String(next?.version ?? "")}));
        }}>{Array.from(new Map(contract.pipelines.map((item) => [item.code,item])).values()).map((item) => <option key={item.code} value={item.code}>{item.name}</option>)}</select></label>
        <label><span>批量管线版本</span><select value={selection.pipelineVersion} onChange={(event) => setSelection((current) => ({...current,pipelineVersion:event.target.value}))}>{pipelineVersions.map((item) => <option key={item.version} value={String(item.version)}>v{item.version}{item.is_active ? " · 当前" : ""}</option>)}</select></label>
        <label className="span-2"><span>统一导入批次 ID（可选）</span><input value={qualityBatchId} maxLength={64} onChange={(event) => setQualityBatchId(event.target.value)} placeholder="留空逐户自动识别来源；填写时各户须属于该已提交批次" /></label>
        <label className="sandbox-toggle span-2"><input type="checkbox" checked={requireQuality} onChange={(event) => setRequireQuality(event.target.checked)} /><span><b>本批次要求更严格来源证据</b><small>只能收紧，不能放宽平台门禁</small></span></label>
        <p className="span-2">当前场景平台策略v{contract.input_quality_policy.policy_version}：{platformQuality === "required" ? "强制证据" : "观察模式"}；本批次有效要求：{platformQuality === "required" || requireQuality ? "强制证据" : "观察模式"}。实际执行重新读取策略。</p>
        <p className="span-2">同一批次使用同一组模型与管线选择；切换模型会带入对应管线。规则版本由租户目录解析，输入适配性请先预检。</p>
        {!selectionValid && <p className="span-2" role="alert">所选资产当前不可用，请重新选择已授权的模型与管线。</p>}
        {!keyValid && <p className="span-2" role="status">批次号需为4—119位字母、数字或_.:-，以字母或数字开头。</p>}
      </fieldset>
      <DecisionBatchCounterpartyPicker samples={sandbox.samples} selected={selectedCounterparties} onChange={setSelectedCounterparties} disabled={working || checkingBatch} initialMode={importOrigin ? "tenant" : "sample"} />
      <div className="sandbox-fixed-version"><span>固定执行资产</span><strong>{model?.name} / {modelVersion?.version}</strong><code>{pipeline?.code}@v{pipeline?.version}</code></div>
      <button className="sandbox-preflight" type="button" disabled={working || checkingBatch || !canExecute || !selectedIds.length || !selectionValid || !sourceSystem.trim() || !keyValid} onClick={() => void checkBatch()}>{checkingBatch ? "正在逐笔只读预检…" : "预检所选客商输入"}</button>
      {batchPreflight && batchPreflight.key === preflightKey && <DecisionBatchReadinessPanel report={batchPreflight.report} onPrepareImport={onPrepareImport} />}
      {batchPreflight && batchPreflight.key !== preflightKey && <p role="status">请求或选择已变化，原整批预检已失效，请重新检查。</p>}
      <button className="sandbox-run" type="button" disabled={working || readingJobs || checkingBatch || !canExecute || !selectedIds.length || !selectionValid || !sourceSystem.trim() || !keyValid} onClick={createAndRun}>{working ? "正在创建并执行批次..." : "创建并执行批量任务"}<span>→</span></button>
    </section>

    <section className="sandbox-job-history">
      <header className="sandbox-panel-head"><div><span>JOB LEDGER</span><h2>任务台账</h2><p>最近 50 条任务；历史任务可按任务 ID 只读查询。</p></div><button type="button" title="刷新任务列表" aria-label="刷新任务列表" disabled={working || readingJobs} onClick={() => void loadJobs()}>↻</button></header>
      <form className="sandbox-lookup" onSubmit={event => { event.preventDefault(); void lookupJob(); }}>
        <label htmlFor="decision-job-lookup">按任务 ID 查询</label><input id="decision-job-lookup" value={jobLookupId} onChange={event => setJobLookupId(event.target.value)} placeholder="输入 job_id（非 job_key）" />
        <button type="submit" disabled={working || readingJobs || !jobLookupId.trim()}>只读查询任务</button>
      </form>
      <p>查询不创建或执行任务。列表刷新可能不含较早任务，请保存任务 ID 后按原编号查询。</p>
      {!jobs.length ? <div className="sandbox-empty">尚无批量任务</div> : <div className="sandbox-job-list">{jobs.map((job) => <button type="button" key={job.id} className={selectedJob?.id === job.id ? "active" : ""} onClick={() => setSelectedJobId(job.id)}><span><strong>{job.job_key}</strong><small>{job.total_count} 笔 · {job.created_at ? new Date(job.created_at).toLocaleString("zh-CN") : "-"}</small></span><b className={job.status}>{statusLabels[job.status]}</b></button>)}</div>}
    </section>

    {selectedJob && <section className="sandbox-job-detail">
      <header className="sandbox-panel-head"><div><span>EXECUTION SUMMARY</span><h2>{selectedJob.job_key}</h2><p>{selectedJob.tenant_id} · {selectedJob.client_id}</p><p>任务 ID：<code>{selectedJob.id}</code></p></div><button type="button" onClick={() => void api.downloadDecisionJobResults(selectedJob.id, selectedJob.job_key)}>↓ CSV</button></header>
      <div className="sandbox-job-metrics"><article><span>批次状态</span><strong>{statusLabels[selectedJob.status]}</strong></article><article><span>总笔数</span><strong>{selectedJob.total_count}</strong></article><article><span>成功</span><strong>{selectedJob.succeeded_count}</strong></article><article><span>失败</span><strong>{selectedJob.failed_count}</strong></article></div>
      <section className="sandbox-readiness" aria-label="批量逐项进度核对">
        <header><div><h3>逐项持久化进度</h3><p>批次未完成时，汇总计数可能仍为零；可只读核对已保存的条目日志。此操作不执行或接管任务。</p></div><button type="button" disabled={working || progressLoading} onClick={() => void inspectProgress(selectedJob.id)}>{progressLoading ? "正在核对逐项进度…" : "只读核对逐项进度"}</button></header>
        <DecisionBatchProgressPanel progress={jobProgress} loading={progressLoading} error={progressError} />
        {selectedJob.status === "running" && <DecisionBatchRecoveryPanel key={`${selectedJob.id}:${selectedJob.row_version}`} jobId={selectedJob.id} disabled={working || readingJobs} onRecovered={job => { setJobs(current => current.map(item => item.id === job.id ? job : item)); onNotice({kind: "success", text: "原任务受控恢复已完成，原结算证据保持；请重新只读核对逐项进度。"}); }} />}
      </section>
      <div className="sandbox-job-table"><div className="head"><span>序号 / 请求</span><span>企业</span><span>评分 / 评级</span><span>结论</span><span>证据</span></div>{[...selectedJob.results.map((item) => ({ ...item, ok: true as const })), ...selectedJob.failures.map((item) => ({ ...item, ok: false as const }))].sort((a, b) => a.index - b.index).map((item) => <div key={item.request_id}><span><b>{String(item.index + 1).padStart(2, "0")}</b><small>{item.request_id}</small></span>{item.ok ? <><span>{item.counterparty_id}</span><span>{item.total_score == null ? "-" : Number(item.total_score).toFixed(1)} / {item.rating ?? "-"}</span><span>{item.final_admission ?? "-"}</span><span className="sandbox-item-evidence-link"><code title={item.evidence_hash}>{item.evidence_hash.slice(0, 12)}</code><button type="button" disabled={evidenceLoading} aria-label={`查看第${item.index + 1}笔成功项证据`} onClick={() => void inspectEvidence(selectedJob.id, item.index)}>查看证据{item.idempotent ? " · 幂等" : ""}</button></span></> : <><span className="span-3 error">{item.code} · {item.message}</span><code>未生成</code></>}</div>)}</div>
      {evidenceLoading && <p role="status">正在核对批次与单笔证据…</p>}
      {evidenceError && <p className="sandbox-evidence-error" role="alert">{evidenceError}。未展示未核验的成功项详情，请检查原批次与执行记录。</p>}
      {itemEvidence && <DecisionBatchEvidencePanel evidence={itemEvidence} onClose={() => setItemEvidence(null)} />}
      {selectedJob.evidence.evidence_hash && <div className="sandbox-job-proof"><span>批次证据哈希</span><code title={selectedJob.evidence.evidence_hash}>{selectedJob.evidence.evidence_hash}</code></div>}
      {selectedJob.failures.length > 0 && <section className="sandbox-readiness" aria-label="失败项诊断与修正">
        <header><div><h3>失败项诊断与修正</h3><p>保留原任务与成功项；生成新请求后补资料、重新预检，再明确执行。</p></div></header>
        {selectedJob.failures.map((item) => <article key={item.request_id}>
          <p><strong>第{item.index + 1}笔 · {item.request_id}</strong></p><p>{item.code} · {item.message}</p>
          <details><summary>查看字段诊断与失败详情</summary><pre className="sandbox-response-json">{JSON.stringify(item.details, null, 2)}</pre></details>
          <button type="button" disabled={!canExecute || recovering || working} onClick={() => void prepareRecovery(selectedJob.id, item.index)}>{recovering ? "正在准备修正请求…" : "生成新请求并修正"}</button>
        </article>)}
      </section>}
    </section>}

    {selectedJob?.callback.mode === "sandbox" && <section className="sandbox-webhook-panel">
      <header className="sandbox-panel-head"><div><span>WEBHOOK EVIDENCE</span><h2>回调投递</h2><p>签名、状态码、退避时间与人工补发均可审计。</p></div></header>
      {!webhooks.length ? <div className="sandbox-empty">尚未读取到回调记录。任务未完成或收尾中断时可能尚未保存，请先只读核对原任务状态。</div> : webhooks.map((delivery) => <article key={delivery.id}>
        <div className="sandbox-webhook-summary"><span className={delivery.status}>{statusLabels[delivery.status]}</span><strong>{delivery.event_type}</strong><small>{delivery.endpoint_url}</small><b>HTTP {delivery.last_status_code ?? "-"}</b></div>
        <div className="sandbox-webhook-proof"><span>签名</span><code title={delivery.signature}>sha256={delivery.signature.slice(0, 24)}...</code><span>尝试</span><b>{delivery.attempt_count} / {delivery.max_attempts}</b></div>
        <div className="sandbox-webhook-history">{delivery.history.map((attempt, index) => <span key={`${attempt.attempted_at}-${index}`} className={attempt.outcome}><b>{attempt.manual ? "人工" : `#${index + 1}`}</b> HTTP {attempt.status_code}</span>)}</div>
        {delivery.status === "retry_scheduled" && <button type="button" onClick={() => void actOnWebhook(delivery, "retry")}>立即重试</button>}
        {delivery.status === "dead_letter" && <button type="button" onClick={() => void actOnWebhook(delivery, "redeliver")}>人工补发</button>}
      </article>)}
    </section>}
  </div>;
}
