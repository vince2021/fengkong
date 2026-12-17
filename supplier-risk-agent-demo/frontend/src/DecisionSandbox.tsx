import { useEffect, useMemo, useState, type FormEvent } from "react";

import { api } from "./api";
import { resolveModelDecisionHandoff, type ModelDecisionHandoff } from "./modelDecisionHandoff";
import DecisionBatchPanel from "./DecisionBatchPanel";
import DecisionIntegrationPanel from "./DecisionIntegrationPanel";
import DecisionInputReadinessPanel from "./DecisionInputReadinessPanel";
import DecisionOutcomeSummary from "./DecisionOutcomeSummary";
import DecisionExplanationPanel from "./DecisionExplanationPanel";
import DecisionRuleReadinessPanel from "./DecisionRuleReadinessPanel";
import DecisionRuleExecutionPanel from "./DecisionRuleExecutionPanel";
import DecisionScreeningSnapshotPanel from "./DecisionScreeningSnapshotPanel";
import DecisionScreeningReadinessPanel from "./DecisionScreeningReadinessPanel";
import DecisionSupplementChecklist from "./DecisionSupplementChecklist";
import ModelImportPreparationPanel from "./ModelImportPreparationPanel";
import ModelDecisionHandoffPanel from "./ModelDecisionHandoffPanel";
import type { ModelImportDraft } from "./modelImportPreparation";
import type { DecisionInputPreflight, DecisionRecoveryDraft } from "./types";
import type { CounterpartyImportDecisionDraft } from "./types";
import type { DecisionContract, DecisionExecution, DecisionRequestPayload, DecisionSandboxPackage, DecisionScenario } from "./types";

type Notice = { kind: "error" | "success"; text: string };
type Props = { analysisDraft?:ModelDecisionHandoff|null; currentTenantId:string; currentSubject:string; onAnalysisDraftConsumed?:()=>void; onReturnToAnalysis?:(counterpartyId:string,modelKey:string)=>void; canView: boolean; canExecute: boolean; canCreateApproval: boolean; onOpenApproval: (caseId: string) => Promise<void>; onNotice: (notice: Notice) => void; importDraft?: CounterpartyImportDecisionDraft | null; onImportDraftConsumed?: () => void;onPrepareImport?:(draft:ModelImportDraft)=>void };
type InputMode = "sample" | "inline";
type WorkspaceTab = "single" | "batch" | "integration";

const stageLabels: Record<string, string> = {
  scoring: "模型评分",
  strong_rules: "强规则",
  risk_screening: "风险筛查",
  strategy_mapping: "策略映射",
  admission: "准入结论",
};

function nextRequestId(): string {
  const now = new Date();
  const stamp = [now.getFullYear(), now.getMonth() + 1, now.getDate(), now.getHours(), now.getMinutes(), now.getSeconds()]
    .map((value) => String(value).padStart(2, "0")).join("");
  return `SANDBOX-DECISION-${stamp}-${crypto.randomUUID()}`;
}

function downloadDecisionReference(result: DecisionExecution) {
  const reference = {
    schema_version: "decision-execution-reference-v1",
    scope: "execution_reference_only",
    request_id: result.request_id,
    trace_id: result.trace_id,
    model: { key: result.assets.model.key, version: result.assets.model.version },
    pipeline: { code: result.assets.pipeline.code, version: result.assets.pipeline.version },
    digests: {
      input_hash: result.evidence.input_hash,
      assets_hash: result.evidence.assets_hash,
      result_hash: result.evidence.result_hash,
      evidence_hash: result.evidence.evidence_hash,
    },
  };
  const url = URL.createObjectURL(new Blob([JSON.stringify(reference, null, 2) + "\n"], { type: "application/json" }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = "decision-execution-reference.json";
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function DecisionSandbox({ canView, canExecute, canCreateApproval, onOpenApproval, onNotice, importDraft, onImportDraftConsumed, onPrepareImport, analysisDraft, currentTenantId, currentSubject, onAnalysisDraftConsumed, onReturnToAnalysis }: Props) {
  const [analysisSource] = useState(analysisDraft ?? null);
  const [analysisHandoffError, setAnalysisHandoffError] = useState("");
  const [directoryAttempt, setDirectoryAttempt] = useState(0);
  const [contract, setContract] = useState<DecisionContract | null>(null);
  const [sandbox, setSandbox] = useState<DecisionSandboxPackage | null>(null);
  const [loading, setLoading] = useState(canView);
  const [running, setRunning] = useState(false);
  const [checkingInput, setCheckingInput] = useState(false);
  const [preflight, setPreflight] = useState<{ requestKey: string; report: DecisionInputPreflight } | null>(null);
  const [inputMode, setInputMode] = useState<InputMode>("sample");
  const [requestId, setRequestId] = useState(nextRequestId);
  const [counterpartyId, setCounterpartyId] = useState("");
  const [inputJson, setInputJson] = useState("{}");
  const [modelKey, setModelKey] = useState("general");
  const [modelVersion, setModelVersion] = useState("");
  const [pipelineCode, setPipelineCode] = useState("");
  const [pipelineVersion, setPipelineVersion] = useState("");
  const [ruleSetVersions, setRuleSetVersions] = useState("{}");
  const [ruleVersions, setRuleVersions] = useState("{}");
  const [sourceSystem, setSourceSystem] = useState("ERP-SANDBOX");
  const [scenario, setScenario] = useState("supplier_admission");
  const [qualityBatchId, setQualityBatchId] = useState("");
  const [requireQualityEvidence, setRequireQualityEvidence] = useState(false);
  const [metadataExtras, setMetadataExtras] = useState<Record<string, unknown>>({});
  const [recoverySource, setRecoverySource] = useState<DecisionRecoveryDraft | null>(null);
  const [result, setResult] = useState<DecisionExecution | null>(null);
  const [resultRequestKey, setResultRequestKey] = useState<string | null>(null);
  const [failedExecutionRequestId, setFailedExecutionRequestId] = useState<string | null>(null);
  const [pendingApprovalRequestId, setPendingApprovalRequestId] = useState<string | null>(null);
  const [lookupId, setLookupId] = useState("");
  const [lookingUp, setLookingUp] = useState(false);
  const [creatingApproval, setCreatingApproval] = useState(false);
  const [resultTab, setResultTab] = useState<"summary" | "trace" | "response">("summary");
  const [workspaceTab, setWorkspaceTab] = useState<WorkspaceTab>(importDraft ? "batch" : "single");

  useEffect(() => {
    if (!canView) { setLoading(false); return; }
    let active = true;
    setLoading(true);
    setAnalysisHandoffError("");
    Promise.all([api.decisionContract(), api.decisionSandbox(), analysisSource ? api.counterparties() : Promise.resolve([])]).then(([nextContract, nextSandbox, counterparties]) => {
      if (!active) return;
      setContract(nextContract);
      setSandbox(nextSandbox);
      if (analysisSource) {
        try {
          const draft = resolveModelDecisionHandoff(analysisSource, currentTenantId, currentSubject, nextContract, counterparties);
          setRequestId(draft.request_id); setCounterpartyId(draft.counterparty_id ?? "");
          setInputMode("sample"); setInputJson("{}");
          setModelKey(draft.assets.model_key); setModelVersion(draft.assets.model_version ?? "");
          setPipelineCode(draft.assets.pipeline_code ?? ""); setPipelineVersion(String(draft.assets.pipeline_version));
          setRuleSetVersions(JSON.stringify(draft.assets.rule_set_versions)); setRuleVersions(JSON.stringify(draft.assets.rule_versions));
          setSourceSystem(draft.metadata.source_system); setScenario(draft.metadata.scenario);
          setQualityBatchId(""); setRequireQualityEvidence(false); setMetadataExtras({});
          setPreflight(null); setResult(null); setResultRequestKey(null); setWorkspaceTab("single");
          if (directoryAttempt > 0) onNotice({ kind: "success", text: "目录已重新读取，原分析版本核对通过；尚未执行决策。" });
        } catch (error) { setAnalysisHandoffError(error instanceof Error ? error.message : "无法载入分析请求"); }
        onAnalysisDraftConsumed?.();
        return;
      }
      const selectedModel = nextContract.models.find((item) => item.key === "general") ?? nextContract.models[0];
      const selectedVersion = selectedModel?.versions.find((item) => item.version === selectedModel.active_version) ?? selectedModel?.versions[0];
      const selectedPipeline = nextContract.pipelines.find((item) => item.code === selectedVersion?.pipeline_code && item.is_active)
        ?? nextContract.pipelines.find((item) => item.is_active)
        ?? nextContract.pipelines[0];
      setModelKey(selectedModel?.key ?? "");
      setModelVersion(selectedVersion?.version ?? "");
      setPipelineCode(selectedPipeline?.code ?? "");
      setPipelineVersion(selectedPipeline ? String(selectedPipeline.version) : "");
      setCounterpartyId(nextSandbox.samples[0]?.counterparty_id ?? "");
      setInputJson(JSON.stringify(nextSandbox.samples[0]?.input ?? {}, null, 2));
    }).catch((error: Error) => {
      if (!active) return;
      if (analysisSource) setAnalysisHandoffError("当前目录读取失败，分析请求尚未载入；请返回模型实验室重新准备。");
      onNotice({ kind: "error", text: error.message });
    }).finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [canView, onNotice, analysisSource, currentTenantId, currentSubject, directoryAttempt]);

  const selectedModel = contract?.models.find((item) => item.key === modelKey) ?? null;
  const selectedPipelineVersions = useMemo(
    () => (contract?.pipelines ?? []).filter((item) => item.code === pipelineCode),
    [contract, pipelineCode],
  );
  const resultInputQuality = result?.trace.input.quality_evidence ?? {
    status: "not_bound" as const,
    reason: "HISTORICAL_EVIDENCE_UNAVAILABLE",
    counterparty_import: null,
  };
  const resultInputQualityHash = result?.trace.input.quality_evidence_hash ?? result?.evidence.input_quality_hash ?? "";
  const platformQualityMode = contract?.input_quality_policy.scenario_modes[scenario as DecisionScenario]
    ?? contract?.input_quality_policy.default_mode ?? "observe";
  const effectiveQualityMode = platformQualityMode === "required" || requireQualityEvidence ? "required" : "observe";
  const resultPolicy = result?.trace.input.quality_evidence?.enforcement_policy;

  function applyModel(nextKey: string) {
    setModelKey(nextKey);
    const model = contract?.models.find((item) => item.key === nextKey);
    const version = model?.versions.find((item) => item.version === model.active_version) ?? model?.versions[0];
    setModelVersion(version?.version ?? "");
    const pipeline = contract?.pipelines.find((item) => item.code === version?.pipeline_code && item.is_active)
      ?? contract?.pipelines.find((item) => item.is_active);
    if (pipeline) { setPipelineCode(pipeline.code); setPipelineVersion(String(pipeline.version)); }
  }

  function applyModelVersion(nextVersion: string) {
    setModelVersion(nextVersion);
    const version = selectedModel?.versions.find((item) => item.version === nextVersion);
    const pipeline = contract?.pipelines.find((item) => item.code === version?.pipeline_code && item.is_active);
    if (pipeline) { setPipelineCode(pipeline.code); setPipelineVersion(String(pipeline.version)); }
  }

  function applySample(nextId: string) {
    setCounterpartyId(nextId);
    const sample = sandbox?.samples.find((item) => item.counterparty_id === nextId);
    if (sample) setInputJson(JSON.stringify(sample.input, null, 2));
  }

  function buildPayload(): DecisionRequestPayload {
    if (analysisHandoffError) throw new Error(analysisHandoffError);
    const parsedInput = inputMode === "inline" ? JSON.parse(inputJson) as Record<string, unknown> : null;
    const parsedRuleSets = JSON.parse(ruleSetVersions) as Record<string, number | string>;
    const parsedRules = JSON.parse(ruleVersions) as Record<string, number | string>;
    if (!parsedInput && inputMode === "inline") throw new Error("直接输入必须是 JSON 对象");
    if (Array.isArray(parsedRuleSets) || typeof parsedRuleSets !== "object" || !parsedRuleSets) throw new Error("规则集版本覆盖必须是 JSON 对象");
    if (Array.isArray(parsedRules) || typeof parsedRules !== "object" || !parsedRules) throw new Error("规则版本覆盖必须是 JSON 对象");
    return {
      request_id: requestId.trim(),
      counterparty_id: inputMode === "sample" ? counterpartyId : null,
      input: parsedInput,
      input_evidence: {
        counterparty_import_batch_id: qualityBatchId.trim() || null,
        require_quality_evidence: requireQualityEvidence,
      },
      assets: {
        model_key: modelKey,
        model_version: modelVersion || null,
        pipeline_code: pipelineCode || null,
        pipeline_version: pipelineVersion || null,
        rule_set_versions: parsedRuleSets,
        rule_versions: parsedRules,
      },
      metadata: { ...metadataExtras, source_system: sourceSystem.trim(), scenario: scenario.trim() },
    };
  }

  const requestPreview = useMemo(() => {
    try { return JSON.stringify(buildPayload(), null, 2); }
    catch { return "请求 JSON 尚未通过本地校验"; }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [inputMode, requestId, counterpartyId, inputJson, modelKey, modelVersion, pipelineCode, pipelineVersion, ruleSetVersions, ruleVersions, sourceSystem, scenario, qualityBatchId, requireQualityEvidence, metadataExtras, analysisHandoffError]);

  async function prepareRecovery(source: DecisionRecoveryDraft) {
    const nextContract = await api.decisionContract();
    const draft = source.draft;
    const model = nextContract.models.find((item) => item.key === draft.assets.model_key);
    const version = model?.versions.find((item) => item.version === model.active_version) ?? model?.versions[0];
    const pipeline = nextContract.pipelines.find((item) => item.code === draft.assets.pipeline_code && item.is_active)
      ?? nextContract.pipelines.find((item) => item.code === version?.pipeline_code && item.is_active);
    if (!model || !version || !pipeline) throw new Error("原模型当前不可用，请先恢复目录授权或由模型管理员确认替代方案");
    setContract(nextContract);
    setAnalysisHandoffError("");
    setRequestId(draft.request_id); setCounterpartyId(draft.counterparty_id ?? "");
    setInputMode(draft.input ? "inline" : "sample");
    setInputJson(JSON.stringify(draft.input ?? sandbox?.samples.find((item) => item.counterparty_id === draft.counterparty_id)?.input ?? {}, null, 2));
    setModelKey(model.key); setModelVersion(version.version); setPipelineCode(pipeline.code); setPipelineVersion(String(pipeline.version));
    setRuleSetVersions("{}"); setRuleVersions("{}");
    setSourceSystem(draft.metadata.source_system); setScenario(draft.metadata.scenario);
    setMetadataExtras(draft.metadata); setQualityBatchId(draft.input_evidence?.counterparty_import_batch_id ?? "");
    setRequireQualityEvidence(draft.input_evidence?.require_quality_evidence ?? false);
    setRecoverySource(source); setPreflight(null); setResult(null); setLookupId(""); setWorkspaceTab("single");
    onNotice({kind: "success", text: "已准备新请求；请修正失败资料并重新预检，尚未执行决策"});
  }

  async function checkInput() {
    setCheckingInput(true);
    setPreflight(null);
    const requestKey = requestPreview;
    try {
      const report = await api.decisionInputReadiness(buildPayload());
      setPreflight({ requestKey, report });
    } catch (error) {
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "模型输入预检失败" });
    } finally { setCheckingInput(false); }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!canExecute) { onNotice({ kind: "error", text: "当前身份只有接入证据查看权限" }); return; }
    let payload: DecisionRequestPayload;
    try { payload = buildPayload(); }
    catch (error) {
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "请求尚未通过本地校验" });
      return;
    }
    setRunning(true);
    setResult(null);
    setResultRequestKey(null);
    setFailedExecutionRequestId(null);
    const requestKey = requestPreview;
    try {
      const execution = await api.runDecision(payload);
      setResult(execution);
      setResultRequestKey(requestKey);
      try {
        const stored = await api.decisionExecution(execution.request_id);
        // The lookup response describes stored evidence, not this call's replay status.
        setResult({ ...stored, idempotent: execution.idempotent });
      } catch { /* Execution succeeded; lookup remains available. */ }
      setResultTab("summary");
      onNotice({ kind: "success", text: execution.idempotent ? "命中幂等结果，未新增执行记录" : "固定版本决策执行完成并已固化证据" });
    } catch (error) {
      setFailedExecutionRequestId(payload.request_id);
      setLookupId(payload.request_id);
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "决策执行失败" });
    } finally {
      setRunning(false);
    }
  }

  async function lookup(event: FormEvent) {
    event.preventDefault();
    await lookupRequest(lookupId);
  }

  async function lookupRequest(request: string) {
    const id = request.trim();
    if (!id || lookingUp || running || creatingApproval) return;
    setLookingUp(true);
    try {
      const stored = await api.decisionExecution(id);
      setResult(stored);
      setResultRequestKey(null);
      setFailedExecutionRequestId(current => current === stored.request_id ? null : current);
      if (stored.approval_case_id) setPendingApprovalRequestId(current => current === stored.request_id ? null : current);
      setResultTab("summary");
      onNotice({ kind: "success", text: `已读取历史决策 ${stored.request_id}，未重新执行` });
    } catch (error) {
      setResult(null);
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "决策记录查询失败" });
    } finally { setLookingUp(false); }
  }

  async function createApproval() {
    if (!result?.counterparty_id || creatingApproval) return;
    setCreatingApproval(true);
    try {
      const caseItem = await api.createApprovalCase(result.counterparty_id, result.request_id);
      setResult({ ...result, approval_case_id: caseItem.case_id });
      setPendingApprovalRequestId(current => current === result.request_id ? null : current);
      onNotice({ kind: "success", text: caseItem.idempotent ? `已关联申请 ${caseItem.case_id}` : `已创建授信申请 ${caseItem.case_id}` });
      await navigateToApproval(caseItem.case_id);
    } catch (error) {
      setPendingApprovalRequestId(result.request_id);
      setLookupId(result.request_id);
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "本次未取得成功建单响应" });
    } finally { setCreatingApproval(false); }
  }

  async function navigateToApproval(caseId: string) {
    try {
      await onOpenApproval(caseId);
    } catch {
      onNotice({ kind: "error", text: `已关联申请 ${caseId}，但申请页面读取失败。请点击“查看申请”重试打开；无需重新创建申请。` });
    }
  }

  async function openLinkedApproval() {
    if (!result?.approval_case_id || creatingApproval) return;
    setCreatingApproval(true);
    try { await navigateToApproval(result.approval_case_id); }
    finally { setCreatingApproval(false); }
  }

  if (!canView) return <section className="sandbox-locked"><strong>当前身份无接入沙箱权限</strong><p>请切换为集成管理员、模型管理员、风控经理或审计人员。</p></section>;
  if (loading) return <section className="sandbox-loading"><span /><p>正在加载接口契约与固定版本资产...</p></section>;

  return <div className="decision-sandbox">
    <section className="sandbox-status-band">
      <div><span>接口契约</span><strong>{contract?.contract_version ?? "-"}</strong><small>{contract?.endpoint ?? "POST /api/v1/decisions"}</small></div>
      <div><span>可用模型</span><strong>{contract?.models.length ?? 0}</strong><small>按租户解析版本执行</small></div>
      <div><span>可用管线版本</span><strong>{contract?.pipelines.length ?? 0}</strong><small>规则依赖同步固化</small></div>
      <div><span>环境边界</span><strong>Sandbox</strong><small>不暴露生产密钥</small></div>
    </section>

    <nav className="sandbox-workspace-tabs" aria-label="接入沙箱工作区">
      <button type="button" className={workspaceTab === "single" ? "active" : ""} onClick={() => setWorkspaceTab("single")}><b>单笔试跑</b><span>同步 Decision API</span></button>
      <button type="button" className={workspaceTab === "batch" ? "active" : ""} onClick={() => setWorkspaceTab("batch")}><b>批量任务</b><span>Job、CSV 与回调</span></button>
      <button type="button" className={workspaceTab === "integration" ? "active" : ""} onClick={() => setWorkspaceTab("integration")}><b>接入治理</b><span>配额与字段映射</span></button>
    </nav>

    {workspaceTab === "single" && <form className="sandbox-lookup" onSubmit={(event) => void lookup(event)}><label htmlFor="decision-lookup">查询已执行决策</label><input id="decision-lookup" value={lookupId} onChange={(event) => setLookupId(event.target.value)} placeholder="输入 request_id" /><button type="submit" disabled={lookingUp || running || creatingApproval || !lookupId.trim()}>{lookingUp ? "查询中" : "查询"}</button></form>}
    {workspaceTab === "single" && pendingApprovalRequestId && <section className="sandbox-readiness" aria-label="授信申请关联待核对">
      <h3>本次未取得成功建单响应</h3>
      <p>来源决策 request_id：<code>{pendingApprovalRequestId}</code>。网络中断或服务端异常时，申请可能已创建。先只读核对原决策的申请关联，查到编号后使用“查看申请”。</p>
      <button type="button" disabled={lookingUp || running || creatingApproval} onClick={() => { setLookupId(pendingApprovalRequestId); void lookupRequest(pendingApprovalRequestId); }}>只读核对申请关联</button>
      <p>暂未查到关联或查询失败不证明没有建单。如需重试，请查询并使用原决策结果中的“发起授信申请”，服务端按原决策幂等关联；不要改用另一条决策重复申请。明确校验错误仍需修正。</p>
      <small>本提示不跨刷新保存，离开前请保存来源决策编号。申请关联不表示已批准授信。</small>
    </section>}

    {workspaceTab === "single" && failedExecutionRequestId && <section className="sandbox-readiness" aria-label="本次执行结果待核对">
      <h3>本次请求未取得成功结果</h3>
      <p>待核对 request_id：<code>{failedExecutionRequestId}</code>。网络中断或服务端异常时，请求可能已执行；发出本请求时已移除上一条结果，避免混淆。</p>
      <button type="button" disabled={lookingUp || running || creatingApproval} onClick={() => { setLookupId(failedExecutionRequestId); void lookupRequest(failedExecutionRequestId); }}>只读查询本次请求</button>
      <p>查询不会重发决策。暂未查到记录不能证明服务端从未执行；请保留原请求 JSON 和编号，核对受控日志。待核对提示仅保存在当前页面，刷新或离开前请先保存。原样重试保留原编号；修正输入或资产后使用新编号。明确校验错误仍须先修正，不自动重试。</p>
    </section>}

    {workspaceTab === "single" && <><section className="sandbox-workspace">
      <form className="sandbox-config" onSubmit={submit}>
        <header><div><span>REQUEST BUILDER</span><h2>同步决策请求</h2></div><span className="sandbox-contract-state">契约已加载</span></header>
        {analysisSource && !recoverySource && <ModelDecisionHandoffPanel source={analysisSource} error={analysisHandoffError}
          busy={running || checkingInput || lookingUp || creatingApproval}
          onRetry={() => setDirectoryAttempt(value => value + 1)}
          onReturn={onReturnToAnalysis && analysisSource.tenantId === currentTenantId && analysisSource.subject === currentSubject
            ? () => onReturnToAnalysis(analysisSource.counterpartyId, analysisSource.assets.model.key) : undefined} />}
        {recoverySource && <section className="sandbox-readiness" aria-label="失败修正来源">
          <h3>批量失败项修正</h3><p>来源批次 {recoverySource.source_job_key} · 原请求 {recoverySource.original_request_id}</p>
          <p>已使用新请求号与当前可用资产版本。请修正资料并重新预检；执行时重新核验来源及当前质量门禁，原任务证据保留。</p>
          <button type="button" onClick={() => { setRecoverySource(null); setMetadataExtras({}); setRequestId(nextRequestId()); setPreflight(null); setResult(null); }}>结束修正，开始普通请求</button>
        </section>}
        <div className="sandbox-form-block">
          <div className="sandbox-block-title"><b>01</b><div><strong>请求身份</strong><span>客户系统业务流水与调用场景</span></div></div>
          <div className="sandbox-form-grid">
            <label className="span-2"><span>request_id</span><input value={requestId} onChange={(event) => setRequestId(event.target.value)} required /></label>
            <div className="sandbox-request-action span-2"><button type="button" disabled={running || checkingInput || lookingUp || creatingApproval || !canExecute} onClick={() => { setRequestId(nextRequestId()); setPreflight(null); }}>生成新 request_id</button><p>更换客商、输入或资产版本后，用新 ID 独立执行；原样重试保留原 ID。此按钮保留当前配置，不执行决策，历史证据不会改变。</p></div>
            <label><span>来源系统</span><input value={sourceSystem} onChange={(event) => setSourceSystem(event.target.value)} required /></label>
            <label><span>业务场景</span><select value={scenario} onChange={(event) => setScenario(event.target.value)}><option value="supplier_admission">供应商准入</option><option value="enterprise_rating">企业评级</option><option value="credit_limit">授信额度</option><option value="payment_term">账期决策</option>{!["supplier_admission", "enterprise_rating", "credit_limit", "payment_term"].includes(scenario) && <option value={scenario}>{scenario}（来源场景）</option>}</select></label>
          </div>
        </div>

        <div className="sandbox-form-block">
          <div className="sandbox-block-title"><b>02</b><div><strong>企业输入</strong><span>平台样本或客户规范化 JSON</span></div></div>
          <div className="sandbox-segmented" role="tablist"><button type="button" className={inputMode === "sample" ? "active" : ""} onClick={() => setInputMode("sample")}>内置客商</button><button type="button" className={inputMode === "inline" ? "active" : ""} onClick={() => setInputMode("inline")}>直接 JSON</button></div>
          {inputMode === "sample" ? <label><span>客商样本</span><select value={counterpartyId} onChange={(event) => applySample(event.target.value)}>{counterpartyId && !sandbox?.samples.some((item) => item.counterparty_id === counterpartyId) && <option value={counterpartyId}>来源客商 · {counterpartyId}</option>}{sandbox?.samples.map((item) => <option key={item.counterparty_id} value={item.counterparty_id}>{item.name} · 当前 {item.current_rating ?? "未评级"}</option>)}</select></label>
            : <label><span>规范化企业输入</span><textarea className="sandbox-json-input" value={inputJson} onChange={(event) => setInputJson(event.target.value)} spellCheck={false} /></label>}
          <div className="sandbox-quality-config">
            <label><span>客商导入批次 ID（可选）</span><input value={qualityBatchId} onChange={(event) => setQualityBatchId(event.target.value)} placeholder={inputMode === "sample" ? "留空时自动识别平台客商来源" : "内联输入需显式填写已验证批次"} /></label>
            <label className="sandbox-quality-toggle"><input type="checkbox" checked={requireQualityEvidence} onChange={(event) => setRequireQualityEvidence(event.target.checked)} /><span><b>调用方要求更严格证据</b><small>只能提高严格度，不能放宽租户平台门禁</small></span></label>
            <div className="sandbox-quality-policy"><b>本次有效门禁：{effectiveQualityMode === "required" ? "必须绑定质量证据" : "观察模式（允许未绑定输入）"}</b><span>平台策略 v{contract?.input_quality_policy.policy_version ?? "-"} · {platformQualityMode === "required" ? "强制" : "观察"} / 调用方 · {requireQualityEvidence ? "强制" : "不额外收紧"}</span><small>执行时重新读取平台策略；页面加载后发生策略变更，以后端当次快照为准。</small></div>
          </div>
        </div>

        <div className="sandbox-form-block">
          <div className="sandbox-block-title"><b>03</b><div><strong>资产版本锁定</strong><span>模型、管线及其规则依赖</span></div></div>
          <div className="sandbox-form-grid">
            <label><span>模型</span><select value={modelKey} onChange={(event) => applyModel(event.target.value)}>{contract?.models.map((item) => <option key={item.key} value={item.key}>{item.name}</option>)}</select></label>
            <label><span>模型版本</span><select value={modelVersion} onChange={(event) => applyModelVersion(event.target.value)}>{selectedModel?.versions.map((item) => <option key={item.version} value={item.version}>{item.version}</option>)}</select></label>
            <label><span>决策管线</span><select value={pipelineCode} onChange={(event) => { setPipelineCode(event.target.value); const row = contract?.pipelines.find((item) => item.code === event.target.value && item.is_active) ?? contract?.pipelines.find((item) => item.code === event.target.value); setPipelineVersion(row ? String(row.version) : ""); }}>{Array.from(new Map((contract?.pipelines ?? []).map((item) => [item.code, item])).values()).map((item) => <option key={item.code} value={item.code}>{item.name}</option>)}</select></label>
            <label><span>管线版本</span><select value={pipelineVersion} onChange={(event) => setPipelineVersion(event.target.value)}>{selectedPipelineVersions.map((item) => <option key={item.version} value={item.version}>v{item.version}{item.is_active ? " · 当前" : ""}</option>)}</select></label>
            <label><span>规则集版本覆盖</span><textarea value={ruleSetVersions} onChange={(event) => setRuleSetVersions(event.target.value)} spellCheck={false} /></label>
            <label><span>规则版本覆盖</span><textarea value={ruleVersions} onChange={(event) => setRuleVersions(event.target.value)} spellCheck={false} /></label>
          </div>
        </div>
        <button type="button" className="sandbox-run" disabled={checkingInput || running || !canExecute || Boolean(analysisHandoffError) || !contract?.pipelines.length} onClick={() => void checkInput()}>{checkingInput ? "正在只读预检..." : "只读预检决策输入"}</button>
        {preflight && preflight.requestKey === requestPreview && <DecisionSupplementChecklist tenant={preflight.report.tenant_id} keyLabel={preflight.report.request_id} items={[{request_id:preflight.report.request_id,counterparty_id:preflight.report.quality_gate.evidence?.subject_linkage.counterparty_id ?? (inputMode === "sample" ? counterpartyId : null),report:preflight.report}]} />}
        {preflight && preflight.requestKey === requestPreview && <DecisionInputReadinessPanel readiness={preflight.report.readiness} qualityBlocked={!preflight.report.quality_gate.ready} />}
        {preflight && preflight.requestKey === requestPreview && <ModelImportPreparationPanel report={preflight.report} onPrepareImport={onPrepareImport} />}
        {preflight && preflight.requestKey === requestPreview && preflight.report.rule_readiness && <DecisionRuleReadinessPanel readiness={preflight.report.rule_readiness} />}
        {preflight && preflight.requestKey === requestPreview && preflight.report.screening_readiness && <DecisionScreeningReadinessPanel evidence={preflight.report.screening_readiness} />}
        {preflight && preflight.requestKey !== requestPreview && <p role="status">请求已修改，之前的预检已失效，请重新预检。</p>}
        <button className="sandbox-run" disabled={running || checkingInput || lookingUp || creatingApproval || !canExecute || Boolean(analysisHandoffError) || !contract?.pipelines.length}>{running ? "正在执行并固化证据..." : "执行同步决策"}<span>→</span></button>
      </form>

      <aside className="sandbox-request-preview">
        <header><div><span>REQUEST PREVIEW</span><h2>请求载荷</h2></div><span>JSON</span></header>
        <pre>{requestPreview}</pre>
        <div className="sandbox-idempotency"><b>幂等边界</b><p>{contract?.idempotency}</p></div>
        <div className="sandbox-error-codes"><b>标准错误码</b><div>{contract?.error_codes.map((code) => <code key={code}>{code}</code>)}</div></div>
      </aside>
    </section>

    {result && <section className="sandbox-result">
      <header className="sandbox-result-head">
        <div><span>EXECUTION EVIDENCE</span><h2>{result.decision.counterparty_name ?? result.counterparty_id}</h2><p>{result.request_id} · Trace {result.trace_id}</p></div>
        <div className="sandbox-outcome"><span className={resultRequestKey === null || result.idempotent ? "replayed" : "executed"}>{resultRequestKey === null ? "历史查询" : result.idempotent ? "幂等重放" : "首次执行"}</span><strong>{result.decision.rating}</strong><small>{result.decision.access_strategy} · {result.elapsed_ms} ms</small></div>
      </header>
      <div className="sandbox-result-context" role="status"><strong>{resultRequestKey === null ? "正在查看历史决策" : resultRequestKey !== requestPreview ? "表单已修改，下方仍为上次执行的冻结结果" : "下方为本次请求的冻结执行结果"}</strong><p>结果对应 {result.request_id} · {result.decision.counterparty_name ?? result.counterparty_id}。{resultRequestKey === null ? "查询不会按当前表单重新计算。" : resultRequestKey !== requestPreview ? "当前修改尚未得到执行结果；修改已执行请求的内容需使用新 request_id。" : "原样重试保留 request_id，可复用首次结果。"} 结果区的授信操作仅关联这里显示的决策。</p></div>
      <div className="sandbox-approval-action sandbox-reference-action">
        <div><strong>决策执行引用</strong><span>模型 {result.assets.model.key} · {result.assets.model.version} / 管线 {result.assets.pipeline.code} · v{result.assets.pipeline.version}</span><small>只导出当前冻结结果的编号、版本和摘要，供核对使用。不能作为客户验收凭证或授信批复。</small></div>
        <button type="button" onClick={() => downloadDecisionReference(result)}>下载决策引用</button>
      </div>
      {result.trace.input.model_readiness && <DecisionInputReadinessPanel readiness={result.trace.input.model_readiness} frozen />}
      {result.trace.input.rule_readiness && <DecisionRuleReadinessPanel readiness={result.trace.input.rule_readiness} frozen />}
      <DecisionExplanationPanel execution={result} />
      <DecisionRuleExecutionPanel stages={result.trace.pipeline.stages} />
      {result.trace.input.recovery_origin && <section className="sandbox-readiness" aria-label="已核验修正来源"><h3>修正来源已核验</h3><p>批次 {result.trace.input.recovery_origin.job_id} · 第{result.trace.input.recovery_origin.item_index + 1}笔 · 原请求 {result.trace.input.recovery_origin.request_id}</p><p>本次使用新请求独立执行；原失败项及成功项证据保留。</p></section>}
      <DecisionScreeningSnapshotPanel assets={result.assets} />
      {result.trace.input.screening_readiness && <DecisionScreeningReadinessPanel evidence={result.trace.input.screening_readiness} frozen />}
      <div className="sandbox-approval-action">
        <div><strong>{result.approval_case_id ? `已关联申请 ${result.approval_case_id}` : result.decision.final_admission === "reject" ? "拒绝结论不进入授信申请" : result.trace.input.source === "inline_input" ? "直接 JSON 决策不能关联平台客商审批" : "转入授信审批"}</strong><span>模型 {result.assets.model.version} · 管线 v{result.assets.pipeline.version} · 证据 {result.evidence.evidence_hash.slice(0, 16)}…</span><small>{result.decision.final_admission === "reject" ? "在「规则实际执行证据」查看命中原因；如需验收留档，可下载上方决策引用。" : result.trace.input.source === "inline_input" ? "如需转入授信，请使用平台客商资料重新发起决策。" : "审批将重新核验资料、评分并完成独立会签。"}</small></div>
        {result.approval_case_id ? <button type="button" disabled={creatingApproval || running || lookingUp} onClick={() => void openLinkedApproval()}>{creatingApproval ? "正在打开申请…" : "查看申请"}</button> : canCreateApproval && result.trace.input.source === "platform_counterparty" && ["approve", "manual_review"].includes(result.decision.final_admission ?? "") ? <button type="button" disabled={creatingApproval || running || lookingUp} onClick={() => void createApproval()}>{creatingApproval ? "创建中" : "发起授信申请"}</button> : null}
      </div>
      <div className={`sandbox-input-quality ${resultInputQuality.status}`}>
        <span>{resultInputQuality.status === "verified" ? "输入质量已验证" : "输入质量未绑定"}</span>
        <strong>{resultInputQuality.counterparty_import?.import_key ?? resultInputQuality.reason ?? "未提供导入批次"}</strong>
        <small>{resultInputQuality.counterparty_import ? `${resultInputQuality.counterparty_import.contract_version} · 报告 ${resultInputQuality.counterparty_import.quality_report_hash.slice(0, 12)}…` : "当前结果仅冻结输入内容，不代表客户数据合同已验收"}</small>
        <code title={resultInputQualityHash}>{resultInputQualityHash.slice(0, 16)}</code>
        {resultPolicy && <small className="sandbox-quality-policy-result">已冻结策略 v{resultPolicy.policy_version} · 平台 {resultPolicy.platform_mode === "required" ? "强制" : "观察"} / 调用方 {resultPolicy.caller_mode === "required" ? "强制" : "观察"} → {resultPolicy.effective_mode === "required" ? "必须验证" : "观察"}</small>}
      </div>
      <nav className="sandbox-result-tabs"><button className={resultTab === "summary" ? "active" : ""} onClick={() => setResultTab("summary")}>决策摘要</button><button className={resultTab === "trace" ? "active" : ""} onClick={() => setResultTab("trace")}>执行 Trace</button><button className={resultTab === "response" ? "active" : ""} onClick={() => setResultTab("response")}>完整响应</button></nav>
      {resultTab === "summary" && <div className="sandbox-summary-grid">
        <DecisionOutcomeSummary decision={result.decision} />
        <div className="sandbox-assets"><h3>本次固定资产</h3><div className="sandbox-asset-primary"><span><b>模型</b>{result.assets.model.key}</span><strong>{result.assets.model.version}</strong><code>{result.assets.model.config_hash.slice(0, 16)}</code></div><div className="sandbox-asset-primary"><span><b>管线</b>{result.assets.pipeline.code}</span><strong>v{result.assets.pipeline.version}</strong><code>{result.assets.pipeline.config_hash.slice(0, 16)}</code></div><div className="sandbox-asset-list"><span>规则集 {result.assets.rule_sets.length}</span>{result.assets.rule_sets.map((item) => <code key={item.code}>{item.code}@v{item.version}</code>)}</div><div className="sandbox-asset-list"><span>规则 {result.assets.rules.length}</span>{result.assets.rules.map((item) => <code key={item.code}>{item.code}@v{item.version}</code>)}</div></div>
        <div className="sandbox-hashes"><h3>证据哈希</h3>{Object.entries(result.evidence).map(([key, value]) => <div key={key}><span>{key}</span><code title={value}>{value}</code></div>)}</div>
      </div>}
      {resultTab === "trace" && <div className="sandbox-trace"><div className="sandbox-trace-meta"><span>开始 {new Date(result.trace.started_at).toLocaleString("zh-CN")}</span><span>完成 {new Date(result.trace.completed_at).toLocaleString("zh-CN")}</span><span>输入 {result.trace.input.source === "inline_input" ? "直接 JSON" : "平台客商"}</span></div>{result.trace.pipeline.stages.map((stage) => <article key={`${stage.index}-${stage.stage_type}`}><b>{String(stage.index + 1).padStart(2, "0")}</b><div><strong>{stageLabels[stage.stage_type] ?? stage.stage_type}</strong><span>{stage.rule_set_code ? `规则集 ${stage.rule_set_code}` : "模型配置阶段"}</span></div><em>完成</em><details><summary>查看阶段输出</summary><pre>{JSON.stringify(stage.output, null, 2)}</pre></details></article>)}</div>}
      {resultTab === "response" && <pre className="sandbox-response-json">{JSON.stringify(result, null, 2)}</pre>}
    </section>}</>}
    {workspaceTab === "batch" && contract && sandbox && <DecisionBatchPanel contract={contract} sandbox={sandbox} canExecute={canExecute} onNotice={onNotice} onPrepareRecovery={prepareRecovery} initialImportDraft={importDraft} onImportDraftConsumed={onImportDraftConsumed} onPrepareImport={onPrepareImport} />}
    {workspaceTab === "integration" && <DecisionIntegrationPanel canExecute={canExecute} onNotice={onNotice} />}
  </div>;
}
