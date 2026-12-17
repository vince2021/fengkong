import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { api, ApiRequestError } from "./api";
import { matchesAnalysisMetadata } from "./modelAnalysisMetadata";
import { ratingModelChoices } from "./salesDemoTrialTarget";
import ModelGovernancePanel from "./ModelGovernancePanel";
import TenantAssetCatalogPanel from "./TenantAssetCatalogPanel";
import RiskPolicyResult from "./RiskPolicyResult";
import IndicatorObservationDefinition from "./IndicatorObservationDefinition";
import { RuntimeModelIdentity, RuntimeRuleStages, RuntimeScreeningConfiguration } from "./ModelRuntimeConfiguration";
import { initialObservationValues, numericDraft, observationPayload, type ObservationDraft } from "./modelLabInputs";
import { matchesImpactBaseline, ModelSimulationBaselineNotice } from "./modelImpactBaseline";
import RatingInputDiagnostics from "./RatingInputDiagnostics";
import ModelWorkspaceAccess from "./ModelWorkspaceAccess";
import { ModelPreparationAction, type ModelAnalysisFocus } from "./modelPreparationNavigation";
import type { RatingInputIssue } from "./types";
import type { Counterparty, EditableIndicator, EnterpriseIndicatorObservation, EnterpriseRiskIndicator, IndicatorObservationApplicability, ModelDetail, ModelImpact, ModelSummary, RatingTrace } from "./types";

import type { SupplyAssetTarget } from "./types";
const money = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY", maximumFractionDigits: 0 });

type Notice = { kind: "error" | "success"; text: string };

const modelSections = [
  ["model-overview", "结果概览"],
  ["model-explanation", "评分与模拟"],
  ["model-risk-data", "风险指标"],
  ["model-policy", "决策规则"],
  ["model-governance", "治理发布"],
] as const;

function sectionFromHash() {
  const hash = typeof window === "undefined" ? "" : window.location.hash.slice(1);
  return modelSections.find(([id]) => id === hash)?.[0] ?? "model-overview";
}

export default function ModelLab({ focus, assetFocus, onPrepareInputs, onPrepareDecision, counterparties, currentTenantId, currentSubject, currentRoles, canView, canSimulate, canManage, canReview, canManageIndicatorData, canReviewIndicatorData, canViewTenantAssets, canManageTenantAssets, canReviewTenantAssets, onNotice }: {
  onPrepareDecision?:(counterpartyId:string,modelKey:string,trace:RatingTrace)=>void;
  onPrepareInputs?:(counterpartyId:string,modelKey:string)=>void;assetFocus?:(SupplyAssetTarget & {requestId:number})|null; focus?:ModelAnalysisFocus|null; counterparties: Counterparty[]; currentTenantId: string; currentSubject: string; currentRoles: string[]; canView: boolean; canSimulate: boolean; canManage: boolean; canReview: boolean; canManageIndicatorData: boolean; canReviewIndicatorData: boolean; canViewTenantAssets: boolean; canManageTenantAssets: boolean; canReviewTenantAssets: boolean; onNotice: (notice: Notice | null) => void }) {
  const [section, setSection] = useState(sectionFromHash);
  useEffect(() => {
    const syncHash = () => setSection(sectionFromHash());
    window.addEventListener("hashchange", syncHash);
    return () => window.removeEventListener("hashchange", syncHash);
  }, []);
  const [models, setModels] = useState<ModelSummary[]>([]);
  const [tenantAssetsOpened,setTenantAssetsOpened]=useState(Boolean(assetFocus));
  const [modelKey, setModelKey] = useState(focus?.modelKey ?? "general");
  const [counterpartyId, setCounterpartyId] = useState(focus?.counterpartyId ?? counterparties[0]?.id ?? "");
  const [baselineModel, setBaselineModel] = useState<ModelDetail | null>(null);
  const [model, setModel] = useState<ModelDetail | null>(null);
  const [trace, setTrace] = useState<RatingTrace | null>(null);
  const [impact, setImpact] = useState<ModelImpact | null>(null);
  const [indicatorPath, setIndicatorPath] = useState("");
  const [newValue, setNewValue] = useState<number | "">("");
  const [loading, setLoading] = useState(false);
  const [simulating, setSimulating] = useState(false);
  const [simulationStale, setSimulationStale] = useState(false);
  const [analysisError, setAnalysisError] = useState("");
  const [analysisIssues, setAnalysisIssues] = useState<RatingInputIssue[]>([]);
  const [observations, setObservations] = useState<EnterpriseIndicatorObservation[]>([]);
  const [observationIndicatorId, setObservationIndicatorId] = useState("");
  const [observationValues, setObservationValues] = useState<ObservationDraft>({});
  const [evidenceReference, setEvidenceReference] = useState("");
  const [observedAt, setObservedAt] = useState(new Date().toISOString().slice(0, 10));
  const [observationBusy, setObservationBusy] = useState(false);
  const analysisRequestId = useRef(0);
  const simulationRequestId = useRef(0);
  const rolesKey = currentRoles.join("|");

  useLayoutEffect(()=>{if(assetFocus) setTenantAssetsOpened(true);},[assetFocus?.requestId]);

  useLayoutEffect(() => {
    ++analysisRequestId.current;
    ++simulationRequestId.current;
    setModel(null);
    setBaselineModel(null);
    setTrace(null);
    setObservations([]);
    setSimulationStale(false);
    setAnalysisError("");
    setAnalysisIssues([]);
  }, [canView, currentSubject, rolesKey, counterpartyId, modelKey]);

  useEffect(() => {
    if (!counterparties.some((item) => item.id === counterpartyId)) setCounterpartyId(counterparties[0]?.id ?? "");
  }, [counterparties, counterpartyId]);

  useEffect(() => {
    if (!canView) return;
    const controller = new AbortController();
    let active = true;
    void api.ratingModelCatalog(controller.signal).then((catalog) => {
      if (!active) return;
      if (catalog.tenant_id !== currentTenantId) throw new Error("分析模型目录租户不一致，请重新登录核对");
      setModels(ratingModelChoices(catalog, currentTenantId));
    }).catch((error: Error) => { if (active) onNotice({ kind: "error", text: error.message }); });
    return () => { active = false; controller.abort(); };
  }, [canView, currentTenantId, onNotice]);

  useEffect(() => {
    if (focus) setSection(focus.section === "analysis" ? "model-overview" : "model-governance");
    if (focus?.modelKey) setModelKey(focus.modelKey);
    if (focus?.counterpartyId) setCounterpartyId(focus.counterpartyId);
  }, [focus]);

  const loadAnalysis = useCallback(async () => {
    if (!canView || !modelKey || !counterpartyId) return;
    const requestId = ++analysisRequestId.current;
    ++simulationRequestId.current;
    setSimulating(false);
    setLoading(true);
    setImpact(null);
    setModel(null);
    setBaselineModel(null);
    setTrace(null);
    setAnalysisError("");
    setAnalysisIssues([]);
    try {
      const [detail, calculation, observationRows] = await Promise.all([api.analysisModel(modelKey), api.ratingTrace(counterpartyId, modelKey), api.indicatorObservations(counterpartyId)]);
      if (requestId !== analysisRequestId.current) return;
      if (!matchesAnalysisMetadata(currentTenantId, modelKey, detail, calculation)) throw new Error("模型解析版本或租户已变化，请重新加载分析，不能混用不同版本的配置与计算链");
      setModel(detail.model);
      setBaselineModel(detail.platform_baseline);
      setTrace(calculation);
      setSimulationStale(false);
      setObservations(observationRows);
      onNotice(null);
      const editable = calculation.runtime_context?.editable_indicators ?? detail.model.editable_indicators;
      setIndicatorPath((current) => editable.some((item) => item.path === current) ? current : editable[0]?.path ?? "");
      const observations = observationChoices(detail.model, calculation);
      setObservationIndicatorId((current) => observations.some(item=>item.id===current) ? current : observations[0]?.id ?? "");
    } catch (error) {
      if (requestId !== analysisRequestId.current) return;
      const message = error instanceof Error ? error.message : "模型分析加载失败";
      setAnalysisError(message);
      setAnalysisIssues(error instanceof ApiRequestError ? error.inputErrors : []);
      onNotice({ kind: "error", text: message });
    } finally {
      if (requestId === analysisRequestId.current) setLoading(false);
    }
  }, [canView, currentTenantId, currentSubject, rolesKey, counterpartyId, modelKey, onNotice]);

  useEffect(() => {
    void loadAnalysis();
    return () => { ++analysisRequestId.current; ++simulationRequestId.current; };
  }, [loadAnalysis]);
  useEffect(() => {
    if (assetFocus || !focus || focus.modelKey !== modelKey || (focus.counterpartyId && focus.counterpartyId !== counterpartyId)) return;
    if (!model && !analysisError) return;
    const timer = window.setTimeout(() => document.getElementById(focus.section === "analysis" ? "model-analysis-start" : "model-governance")?.scrollIntoView({ behavior: "smooth", block: "start" }), 80);
    return () => window.clearTimeout(timer);
  }, [focus, assetFocus, model, modelKey, counterpartyId, analysisError]);

  const editableIndicators = trace?.runtime_context?.editable_indicators ?? model?.editable_indicators ?? [];
  const selectedIndicator = editableIndicators.find((item) => item.path === indicatorPath);
  const availableObservations = model && trace ? observationChoices(model,trace) : [];
  const observationIndicator = availableObservations.find((item) => item.id === observationIndicatorId);
  const currentValue = trace?.simulation_inputs?.[indicatorPath] ?? null;

  useEffect(() => setNewValue(currentValue ?? ""), [currentValue, indicatorPath, trace]);
  // Invalidate before paint, including permission/identity changes and edits
  // while a request is pending. Late success, error and finally are all ignored.
  useLayoutEffect(() => {
    ++simulationRequestId.current;
    setImpact(null);
    setSimulating(false);
    return () => { ++simulationRequestId.current; };
  }, [counterpartyId, modelKey, indicatorPath, newValue, trace, currentSubject, rolesKey, canView, canSimulate]);
  useEffect(() => {
    setEvidenceReference("");
    if (!observationIndicator) return setObservationValues({});
    setObservationValues(initialObservationValues(observationIndicator, trace));
  }, [observationIndicatorId, model, trace]);

  async function simulate() {
    if (!canSimulate || simulationStale || !trace?.simulation_baseline || !selectedIndicator || newValue === "" || !Number.isFinite(newValue) || newValue < selectedIndicator.min || newValue > selectedIndicator.max) return;
    const requestId = ++simulationRequestId.current;
    setSimulating(true);
    setImpact(null);
    try {
      const result = await api.modelImpact(counterpartyId, modelKey, selectedIndicator.path, newValue, trace.simulation_baseline);
      if (requestId !== simulationRequestId.current) return;
      if (!matchesImpactBaseline(trace.simulation_baseline,result.baseline_check)) {
        setSimulationStale(true);
        onNotice({kind:"error",text:"模拟结果未通过数据与配置一致性校验，请重新加载分析"});
        return;
      }
      setImpact(result);
      onNotice({ kind: "success", text: `${selectedIndicator.label}影响模拟已完成` });
    } catch (error) {
      if (requestId !== simulationRequestId.current) return;
      if(error instanceof ApiRequestError && ["MODEL_IMPACT_BASELINE_CHANGED","MODEL_IMPACT_BASELINE_UNAVAILABLE"].includes(error.code ?? ""))setSimulationStale(true);
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "影响模拟失败" });
    } finally {
      if (requestId === simulationRequestId.current) setSimulating(false);
    }
  }

  async function submitObservation() {
    if (!canManageIndicatorData || observationBusy) return;
    if (!observationIndicator || evidenceReference.trim().length < 5) return onNotice({ kind: "error", text: "请填写不少于 5 个字的证据说明" });
    const values = observationPayload(observationIndicator, observationValues);
    if (!values) return onNotice({ kind: "error", text: "请明确填写全部实际值；空白或待确认不能作为0或未触发提交" });
    const requestId = analysisRequestId.current;
    setObservationBusy(true);
    try {
      await api.createIndicatorObservation({ counterparty_id: counterpartyId, indicator_id: observationIndicator.id, values, evidence_reference: evidenceReference, as_of_date: observedAt });
      if (requestId !== analysisRequestId.current) return;
      await loadAnalysis();
      setEvidenceReference("");
      onNotice({ kind: "success", text: `${observationIndicator.name}数据已提交独立复核` });
    } catch (error) { if (requestId === analysisRequestId.current) onNotice({ kind: "error", text: error instanceof Error ? error.message : "指标数据提交失败" }); }
    finally { setObservationBusy(false); }
  }

  async function reviewObservation(item: EnterpriseIndicatorObservation, decision: "verify" | "reject") {
    if (!canReviewIndicatorData || observationBusy) return;
    const requestId = analysisRequestId.current;
    setObservationBusy(true);
    try {
      await api.reviewIndicatorObservation(item.id, { expected_row_version: item.row_version, decision, comment: decision === "verify" ? "已核对指标口径、截止日期和证据来源" : "指标口径或证据不足，退回重新补充" });
      if (requestId !== analysisRequestId.current) return;
      await loadAnalysis();
      onNotice({ kind: "success", text: decision === "verify" ? `${item.indicator_name}已核验；已重新检查本次计算适用性` : `${item.indicator_name}已驳回` });
    } catch (error) { if (requestId === analysisRequestId.current) onNotice({ kind: "error", text: error instanceof Error ? error.message : "指标数据复核失败" }); }
    finally { setObservationBusy(false); }
  }

  if (!canView) return <div className="panel model-empty"><strong>当前身份无模型查看权限</strong><p>请切换为风控、模型管理、审批或审计角色。</p></div>;
  if (!counterparties.length) return <div className="panel model-empty"><strong>暂无可分析客商</strong><p>当前身份的数据范围内没有可用样本。</p></div>;

  return <div className="model-lab">
    <section id="model-analysis-start" className="panel model-toolbar">
      <div><span>MODEL GOVERNANCE</span><h2>模型运算链与指标影响实验室</h2><p>从原始指标、维度扣分、权重汇总到规则覆盖，完整解释最终授信策略。</p></div>
      <div className="model-selectors"><label><span>模型模板</span><select value={modelKey} onChange={(event) => setModelKey(event.target.value)}>{modelKey && !models.some(item=>item.key===modelKey) && <option value={modelKey}>当前选择不可用 · {modelKey}</option>}{models.map((item) => <option key={item.key} value={item.key}>{item.name} · {item.version}</option>)}</select></label><label><span>模拟客商</span><select value={counterpartyId} onChange={(event) => setCounterpartyId(event.target.value)}>{counterparties.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label></div>
    </section>
    <ModelWorkspaceAccess canSimulate={canSimulate} canManage={canManage} canReview={canReview} />
    <ModelPreparationAction onOpen={onPrepareInputs && counterpartyId && modelKey ? ()=>onPrepareInputs(counterpartyId,modelKey) : undefined}/>
    {canViewTenantAssets && <details className="model-tenant-assets" open={tenantAssetsOpened} onToggle={event=>setTenantAssetsOpened(event.currentTarget.open)}>
      <summary>租户资产目录与覆盖版本 · 展开配置</summary>
      <TenantAssetCatalogPanel focus={assetFocus} modelKey={modelKey} currentSubject={currentSubject} canView={canViewTenantAssets} canManage={canManageTenantAssets} canReview={canReviewTenantAssets} onNotice={onNotice} />
    </details>}

    {analysisError ? <div className="panel model-empty"><strong>当前组合无法生成计算链</strong><p>{analysisError}</p><RatingInputDiagnostics issues={analysisIssues}/><button className="mini-button" onClick={() => void loadAnalysis()}>重新加载</button></div> : loading || !model || !trace ? <div className="panel model-loading">正在生成计算链…</div> : <>
      <nav className="panel model-section-nav" aria-label="模型实验室功能分区">
        <span>功能导航</span>
        {modelSections.map(([id, label], index) => (
          <a key={id} href={`#${id}`} aria-current={section === id ? "location" : undefined}
            onClick={event => {
              if (event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) setSection(id);
            }}>
            <b>0{index + 1}</b>{label}
          </a>
        ))}
      </nav>

      <section id="model-overview" hidden={section !== "model-overview"} className="model-zone overview-zone">
        <ModelZoneHeader index="01" eyebrow="RESULT OVERVIEW" title="当前模型结果概览" description="先看模型版本、综合评分、建议额度与规则命中，再切换到评分与模拟查看计算依据。" tags={["结果", "版本", "授信建议"]} />
        <div className="model-summary-grid">
        <div className="model-title-card"><div><span className="live-dot" /> 当前租户解析</div><h3>{trace.runtime_context?.model.name ?? model.name}</h3><p>{trace.runtime_context?.model.version ?? model.version}</p>{trace.runtime_context?.model.scoring_method && <p title={trace.runtime_context.model.scoring_method.description}>评分方式：{trace.runtime_context.model.scoring_method.label}</p>}<small>{trace.runtime_context?.model.change_reason ?? model.change_reason}</small></div>
        <SummaryCard label="当前综合评分" value={trace.result.total_score.toFixed(1)} suffix="分" detail={`${trace.result.rating} 级 · ${trace.result.risk_segment}${trace.result.data_completeness === undefined ? "" : ` · 完整度 ${(trace.result.data_completeness * 100).toFixed(1)}%`}`} tone="teal" />
        <SummaryCard label="建议授信额度" value={(trace.result.suggested_limit / 10_000).toFixed(0)} suffix="万元" detail={`建议账期 ${trace.result.suggested_payment_term_days} 天`} tone="blue" />
        <SummaryCard label="强规则命中" value={String(trace.result.strong_rule_hits.length)} suffix="条" detail={trace.result.access_strategy} tone={trace.result.strong_rule_hits.length ? "red" : "green"} />
        </div>
        {trace.runtime_context ? <RuntimeModelIdentity context={trace.runtime_context} baselineVersion={baselineModel?.version}/> : <p>此响应未提供租户运行配置上下文，以下模板元数据仅作平台基线参考。</p>}
        {trace.result.scorecard_execution && <ScorecardExecutionEvidence result={trace.result} />}
        {trace.runtime_context && <details className="panel model-decision-handoff">
          <summary>查看本次分析引用</summary>
          <p>模型选项显示目录版本；下方为本次只读分析实际采用的版本。只有在接入沙箱正式执行后，才会生成可引用的决策编号和证据。</p>
          <dl className="sales-run-references">
            <div><dt>分析客商编号</dt><dd><code>{counterpartyId}</code></dd></div>
            <div><dt>实际模型版本</dt><dd>{trace.runtime_context.model.name} · {trace.runtime_context.model.version}</dd></div>
            <div><dt>实际管线</dt><dd>{trace.runtime_context.execution_mode === "resolved_pipeline" && trace.asset_resolution?.pipeline
              ? <code>{trace.asset_resolution.pipeline.code}@{trace.asset_resolution.pipeline.version}</code>
              : "未执行完整管线"}</dd></div>
            <div><dt>有效输入摘要</dt><dd><code>{trace.simulation_baseline?.input_hash ?? "本次响应未提供"}</code></dd></div>
            <div><dt>解析资产摘要</dt><dd><code>{trace.runtime_context.asset_resolution_hash}</code></dd></div>
          </dl>
        </details>}
        <section className="model-decision-handoff" aria-label="从模型分析继续业务办理">
          <h3>从分析结果继续办理</h3>
          <p>以上为模型建议，尚未执行可追溯决策或批准授信。准备请求将带入当前客商及本次分析的模型、管线、规则版本，不复制评分或额度结论。</p>
          {onPrepareDecision && !trace.asset_resolution?.pipeline && <p>本次响应缺少完整决策资产，无法直接准备请求；请重新分析或由模型管理员确认模型管线。</p>}
          {onPrepareDecision && trace.asset_resolution?.pipeline && <button type="button" className="primary-button" onClick={() => onPrepareDecision(counterpartyId, modelKey, trace)}>为此客商准备决策请求</button>}
          <p>{onPrepareDecision ? "进入后先预检当前资料和来源策略，再显式执行；执行成功后，有权限的人员可从结果发起授信申请。资料更新可能改变结果，授信仍须独立审批。" : "当前身份没有决策请求办理权限，可继续核对运算链与证据；请由有权限的业务人员准备决策请求。"}</p>
        </section>
      </section>

      <section id="model-explanation" hidden={section !== "model-explanation"} className="model-zone explanation-zone">
        <ModelZoneHeader index="02" eyebrow="SCORE EXPLAINABILITY" title="评分运算与敏感性分析" description="解释指标如何进入维度、矩阵、规则与最终策略，并模拟局部指标变化带来的全链路影响。" tags={["运算链", "指标明细", "What-if"]} />

      <section className="panel calculation-panel">
        <div className="section-title"><div><span>CALCULATION GRAPH</span><h2>评分运算链</h2></div><code>{trace.formula}</code></div>
        <div className="calculation-flow"><FlowNode index="01" label="原始指标" detail={`${trace.indicator_deductions.length} 项指标`} /><FlowArrow /><FlowNode index="02" label={trace.matrix_inputs ? "分层子模型" : "维度得分"} detail={trace.matrix_inputs ? "组内分箱 × 层级权重" : "100 - Σ 指标扣分"} /><FlowArrow /><FlowNode index="03" label={trace.matrix_inputs ? "业务财务矩阵" : "权重汇总"} detail={trace.matrix_inputs ? `B${trace.result.business_risk_band} × F${trace.result.financial_risk_band}` : "Σ 维度分 × 权重"} /><FlowArrow /><FlowNode index="04" label="强规则调整" detail={`${trace.result.strong_rule_hits.length} 条命中`} alert={trace.result.strong_rule_hits.length > 0} /><FlowArrow /><FlowNode index="05" label="风险贷策收紧" detail={`${trace.result.risk_screening_policy?.hits.length ?? 0} 条命中`} alert={Boolean(trace.result.risk_screening_policy?.hits.length)} /><FlowArrow /><FlowNode index="06" label="最终策略" detail={`${trace.result.rating} / ${trace.result.access_strategy}`} final /></div>
        {trace.matrix_inputs && <div className="matrix-review"><div>{trace.matrix_inputs.map((item) => <span key={item.子模型}><small>{item.子模型}</small><strong>{item.得分.toFixed(1)}</strong><i>{item.档位}</i></span>)}</div>{trace.data_quality && <aside><small>数据完整度</small><strong>{trace.data_quality.整体完整度}</strong><p>财务 {trace.data_quality.财务风险} · 交易 {trace.data_quality.交易行为}</p></aside>}</div>}
        {trace.limit_calculation && <div className="limit-chain"><div><small>LIMIT CONSTRAINTS</small><strong>建议额度约束链</strong><p>{trace.limit_calculation.公式}</p></div>{Object.entries(trace.limit_calculation.候选上限).map(([label, value]) => <span key={label}><small>{label}</small><b>{money.format(value)}</b></span>)}<aside><small>最终约束</small><strong>{trace.limit_calculation.约束项}</strong><b>{money.format(trace.limit_calculation.规则调整后额度)}</b></aside></div>}
        <div className="dimension-grid">{trace.dimension_contributions.map((item) => <div className="dimension-card" key={item.维度}><div><strong>{item.维度}</strong><span>权重 {item.权重}</span></div><div className="score-line"><b>{item.维度得分.toFixed(1)}</b><div><i style={{ width: `${item.维度得分}%` }} /></div></div><code>{item.计算公式}</code><p>贡献最终得分 <strong>{item.加权贡献}</strong></p></div>)}</div>
      </section>

      <section className="model-main-grid">
        <div className="panel deductions-panel"><div className="section-title"><div><span>INDICATOR CALCULATION</span><h2>指标运算明细</h2></div><span className="soft-chip">共 {trace.indicator_deductions.length} 项</span></div><div className="deduction-list">{trace.indicator_deductions.map((item, index) => <div key={`${item.指标}-${index}`}><div className={`deduction-rank ${item.数据状态 === "待补充" ? "missing" : ""}`}>{item.数据状态 === "待补充" ? "待补" : item.标准分 !== undefined ? `${item.标准分 > 0 ? "+" : ""}${item.标准分}` : `-${item.扣分}`}</div><div><strong>{item.指标}</strong><span>{item.维度}{item.指标组 ? ` / ${item.指标组}` : ""} · {item.证据}</span><code>{item.运算}</code></div></div>)}</div></div>

        <div className="panel simulator-panel">
          <div className="section-title"><div><span>WHAT-IF ANALYSIS</span><h2>单指标影响模拟</h2></div></div>
          <p className="simulator-help">当前值取自本次运算的有效输入，包含已生效补数及适用证据。只有实际执行筛查时才比较筛查分。</p>
          <ModelSimulationBaselineNotice available={!!trace.simulation_baseline} stale={simulationStale} busy={loading || simulating} onRefresh={()=>void loadAnalysis()}/>
          <label><span>模拟指标</span><select value={indicatorPath} onChange={(event) => setIndicatorPath(event.target.value)}>{editableIndicators.map(item => <option key={item.path} value={item.path}>{item.label}</option>)}</select></label>
          <div className="value-comparison"><label><span>当前值</span><div>{formatIndicator(currentValue, selectedIndicator)}</div></label><span>→</span>
            <label><span>模拟值</span><input aria-label="模拟值" type="number" step={selectedIndicator?.step ?? 1} min={selectedIndicator?.min} max={selectedIndicator?.max} value={newValue} placeholder="请输入模拟数值" onChange={event => setNewValue(numericDraft(event.target.value))}/><small>{selectedIndicator?.unit}</small></label>
          </div>
          <p className="value-range">允许范围：{selectedIndicator ? `${formatIndicator(selectedIndicator.min, selectedIndicator)} 至 ${formatIndicator(selectedIndicator.max, selectedIndicator)}` : "—"}。缺失不代表0；修改参数后请重新模拟。</p>
          <button className="primary-button full" disabled={!canSimulate || simulationStale || !trace.simulation_baseline || simulating || !selectedIndicator || newValue === "" || !Number.isFinite(newValue) || newValue < selectedIndicator.min || newValue > selectedIndicator.max} onClick={() => void simulate()}>{!canSimulate ? "当前身份无模拟权限" : simulationStale ? "请先重新加载分析" : simulating ? "正在重算全链路…" : "运行影响模拟"}</button>
          {impact ? <ImpactResult impact={impact}/> : <div className="impact-placeholder"><span>↗</span><p>运行后将在此对比基线与模拟结果</p></div>}
        </div>
      </section>
      </section>

      <section id="model-risk-data" hidden={section !== "model-risk-data"} className="model-zone risk-data-zone">
        <ModelZoneHeader index="03" eyebrow="RISK DATA & EVIDENCE" title="企业风险指标与证据数据" description="查看模型选用了哪些企业风险指标、当前得分与数据完整度，并对缺失指标补充可复核证据。" tags={["指标池", "数据完整度", "证据复核"]} />

      {trace.enterprise_risk_screening ? <section className="panel enterprise-risk-screening-panel"><div className="section-title"><div><span>ENTERPRISE RISK SUBMODEL</span><h2>企业风险指标组合计算</h2></div><span className="soft-chip">{trace.enterprise_risk_screening.selected_count} 项已选</span></div><div className="risk-screening-summary"><div><span>风险筛查标准分</span><strong>{trace.enterprise_risk_screening.normalized_score.toFixed(1)}</strong><small>原始加权分 {trace.enterprise_risk_screening.weighted_score.toFixed(2)} / 3</small></div><div><span>数据完整度</span><strong>{(trace.enterprise_risk_screening.completeness * 100).toFixed(1)}%</strong><small>{trace.enterprise_risk_screening.available_count} 已取得 · {trace.enterprise_risk_screening.missing_count} 待补充</small></div><p>{trace.enterprise_risk_screening.formula}</p></div>{trace.result.risk_screening_policy && <RiskPolicyResult policy={trace.result.risk_screening_policy} />}<div className="risk-screening-list">{trace.enterprise_risk_screening.details.map((item) => <article className={item.data_status === "待补充" ? "missing" : item.score <= 1 ? "critical" : item.score < 3 ? "warning" : "pass"} key={item.indicator_id}><div><span>{item.category}</span><strong>{item.name}</strong><small>{item.actual_display} · {item.data_status}</small></div><b>{item.score.toFixed(0)}<small>/3</small></b><code>{item.formula}</code></article>)}</div></section>
      : <section className="panel enterprise-risk-screening-panel"><h2>企业风险指标组合计算</h2><p>本次执行未提供筛查结果，未另外读取活动指标池补算。请核对所选管线是否包含筛查阶段；这不代表风险已排除。</p></section>}

      {trace.runtime_context && <RuntimeScreeningConfiguration context={trace.runtime_context}/>}
      <p>下方旧指标证据入口只列出与本次固定定义一致的可承载指标；租户覆盖、派生及不一致口径请使用统一供数工作区或版本化数据接入。提交前须核对实际值，空缺不代表零风险。</p>
      <IndicatorObservationWorkbench indicators={availableObservations} selected={observationIndicator} selectedId={observationIndicatorId} onSelect={setObservationIndicatorId} values={observationValues} onValue={(path, value) => setObservationValues((current) => ({ ...current, [path]: value }))} evidenceReference={evidenceReference} onEvidenceReference={setEvidenceReference} observedAt={observedAt} onObservedAt={setObservedAt} observations={observations} applicability={trace?.input_readiness?.indicator_observation_applicability} canManage={canManageIndicatorData} canReview={canReviewIndicatorData} busy={observationBusy} onSubmit={() => void submitObservation()} onReview={(item, decision) => void reviewObservation(item, decision)} />
      </section>

      <section id="model-policy" hidden={section !== "model-policy"} className="model-zone policy-zone">
        <ModelZoneHeader index="04" eyebrow="DECISION POLICY" title="决策规则与策略覆盖" description="集中查看硬性禁入、人工复核和策略收紧规则，明确主评分之后还会发生哪些决策覆盖。" tags={["强规则", "准入", "策略覆盖"]} />

      {trace.runtime_context?.execution_mode === "resolved_pipeline" ? <RuntimeRuleStages context={trace.runtime_context}/>
      : <section className="panel rule-panel"><div className="section-title"><div><span>LEGACY RULE REFERENCE</span><h2>当前模型内置规则参考</h2></div></div><p>以下为本次租户模型的内置配置参考，未提供固定管线规则上下文；本次命中以运行结果为准。</p><div className="rule-grid">{model.strong_rules.map((rule) => <div className="rule-card" key={rule.id}><div><span>{rule.id}</span><i>{rule.enabled ? "模板启用" : "模板停用"}</i></div><h3>{rule.name}</h3><p>{rule.conditions.map((condition) => condition.label).join(rule.condition_relation === "all" ? " 且 " : " 或 ")}</p></div>)}</div></section>}
      </section>

      <section id="model-governance" hidden={section !== "model-governance"} className="model-zone governance-zone">
        <ModelZoneHeader index="05" eyebrow="MODEL GOVERNANCE" title="模型配置、验证与发布治理" description="模型管理员在此组合指标、调整配置和提交版本；独立复核角色负责验证、发布、监控与回滚。" tags={["配置", "验证", "发布", "监控"]} />
      {baselineModel ? <><p className="model-governance-baseline-note">平台治理候选基于{baselineModel.version}，并非直接编辑当前租户覆盖或固定版本。租户配置请在上方资产目录中修订并独立复核。</p>
      <ModelGovernancePanel model={baselineModel} modelKey={modelKey} currentSubject={currentSubject} currentRoles={currentRoles} canManage={canManage} canReview={canReview} onPublished={async () => { await loadAnalysis(); const catalog = await api.ratingModelCatalog(); setModels(ratingModelChoices(catalog,currentTenantId)); }} onNotice={onNotice} /></> : <p>当前模型没有可用的平台治理基线，不以租户运行配置创建平台候选。请在租户资产目录维护当前绑定或覆盖。</p>}
      </section>
    </>}
  </div>;
}

export function observationChoices(model:ModelDetail,trace:RatingTrace):EnterpriseRiskIndicator[] {
  const context=trace.runtime_context;
  if (!context) return [];
  const supported=new Set(context.screening_indicators.filter(item=>item.observation_supported).map(item=>item.id));
  return model.indicator_selection.filter(item=>item.enabled !== false && supported.has(item.id));
}

export function IndicatorObservationWorkbench({ indicators, selected, selectedId, onSelect, values, onValue, evidenceReference, onEvidenceReference, observedAt, onObservedAt, observations, applicability, canManage, canReview, busy, onSubmit, onReview }: { indicators: EnterpriseRiskIndicator[]; selected?: EnterpriseRiskIndicator; selectedId: string; onSelect: (value: string) => void; values: ObservationDraft; onValue: (path: string, value: number | boolean | "") => void; evidenceReference: string; onEvidenceReference: (value: string) => void; observedAt: string; onObservedAt: (value: string) => void; observations: EnterpriseIndicatorObservation[]; applicability?:IndicatorObservationApplicability; canManage: boolean; canReview: boolean; busy: boolean; onSubmit: () => void; onReview: (item: EnterpriseIndicatorObservation, decision: "verify" | "reject") => void }) {
  const paths = selected?.scoring.input_fields ?? (selected ? [selected.field_path] : []);
  const complete = selected ? observationPayload(selected, values) !== null : false;
  return <section className="panel indicator-observation-panel">
    <div className="section-title"><div><span>INDICATOR EVIDENCE</span><h2>指标数据补充与复核</h2></div><span className="soft-chip">{observations.filter(item => item.status === "verified").length} 项已核验</span></div>
    <p className="indicator-observation-help">录入实际值与证据，经独立复核且适用本次固定口径后参与计算。空白、待确认表示尚未取得；只有确认无记录或未触发时才填写0或选择“未触发”。联合指标须逐项核对，汇总结果不能代替各字段。</p>
    {applicability && <p className="indicator-observation-help">本次使用{applicability.applied_count}项，排除{applicability.excluded_count}项已核验证据。排除不改变审核历史，也不回退更旧证据或自动补0；请核对下方原因，必要时使用统一供数。</p>}
    <div className="indicator-observation-layout">{canManage ? <div className="indicator-observation-form">
      <label><span>待补充指标</span><select value={selectedId} onChange={event => onSelect(event.target.value)}>{indicators.map(item => <option value={item.id} key={item.id}>{item.category} · {item.name}</option>)}</select></label>
      {selected && paths.map(path => <label key={path}><span>{paths.length > 1 ? fieldLabel(path) : "实际值"}</span>
        {selected.scoring.type === "boolean_hit" ? <select aria-label={`实际值 ${fieldLabel(path)}`} value={typeof values[path] === "boolean" ? String(values[path]) : ""} onChange={event => onValue(path, event.target.value === "" ? "" : event.target.value === "true")}>
          <option value="">待确认 / 未取得</option><option value="false">未触发</option><option value="true">已触发</option>
        </select> : <input aria-label={`实际值 ${fieldLabel(path)}`} type="number" min="0" step="any" value={typeof values[path] === "number" ? values[path] as number : ""} placeholder="未提供" onChange={event => onValue(path, numericDraft(event.target.value))}/>}
      </label>)}
      <label><span>数据截止日期</span><input type="date" max={new Date().toISOString().slice(0, 10)} value={observedAt} onChange={event => onObservedAt(event.target.value)}/></label>
      <label className="wide"><span>证据来源与定位</span><textarea value={evidenceReference} onChange={event => onEvidenceReference(event.target.value)} placeholder="填写已核验材料名称及页码，或来源系统及记录定位"/></label>
      <button disabled={busy || !complete || !observedAt || evidenceReference.trim().length < 5} onClick={onSubmit}>{busy ? "正在处理…" : "提交独立复核"}</button>
      {selected && <small className="observation-formula">评分逻辑：{selected.scoring.formula}{!complete && "；请明确填写全部实际值后再提交。"}</small>}
    </div> : <div className="indicator-observation-readonly">当前身份仅可查看指标证据台账</div>}
    <div className="indicator-observation-history"><header><strong>证据与版本记录</strong><span>{observations.length} 条</span></header>
      {observations.length ? observations.map(item => <article key={item.id} className={item.status}>
        <div><span>{observationStatus(item.status)}</span><strong>{item.indicator_name}</strong><small>{Object.entries(item.values).map(([path, value]) => `${fieldLabel(path)}=${typeof value === "boolean" ? value ? "是" : "否" : value}`).join("；")}</small><p>{item.evidence_reference}</p><code>{item.observed_at.slice(0, 10)} · {item.created_by_name}{item.reviewed_by_name ? ` → ${item.reviewed_by_name}` : ""}</code></div>
        <IndicatorObservationDefinition observation={item} applicability={applicability}/>
        {canReview && item.status === "pending_review" && <footer><button className="reject" disabled={busy} onClick={() => onReview(item, "reject")}>驳回</button><button disabled={busy} onClick={() => onReview(item, "verify")}>独立核验</button></footer>}
      </article>) : <div className="indicator-observation-empty">尚无补充记录；缺失值按本次固定指标定义处理，请在上方配置明细核对。</div>}
    </div></div>
  </section>;
}

function ModelZoneHeader({ index, eyebrow, title, description, tags }: { index: string; eyebrow: string; title: string; description: string; tags: string[] }) {
  return <header className="model-zone-header"><span>{index}</span><div><small>{eyebrow}</small><h2>{title}</h2><p>{description}</p></div><aside>{tags.map((item) => <i key={item}>{item}</i>)}</aside></header>;
}

function SummaryCard({ label, value, suffix, detail, tone }: { label: string; value: string; suffix: string; detail: string; tone: string }) { return <div className={`model-summary-card ${tone}`}><span>{label}</span><strong>{value}<small>{suffix}</small></strong><p>{detail}</p></div>; }
function ScorecardExecutionEvidence({ result }: { result: RatingTrace["result"] }) {
  const execution = result.scorecard_execution;
  if (!execution) return null;
  return <div className="scorecard-runtime-evidence">
    <header><div><span>GOVERNED SCORECARD</span><strong>{execution.code} @ v{execution.version}</strong></div><small>固定资产 {execution.scorecard_asset_id}</small></header>
    <div>
      <span><small>业务刻度分</small><strong>{execution.scaled_score.toFixed(2)}</strong><b>{execution.score_scale.min} - {execution.score_scale.max}</b></span>
      <span><small>标准分</small><strong>{execution.normalized_score.toFixed(1)}</strong><b>用于评级与策略映射</b></span>
      <span><small>分箱原始分</small><strong>{execution.raw_score.toFixed(2)}</strong><b>{execution.details.length} 项指标</b></span>
      <span><small>缺失指标</small><strong>{execution.missing_count}</strong><b>明确命中缺失箱</b></span>
      <span className="scorecard-runtime-hash"><small>评分卡配置哈希</small><code>{execution.config_hash}</code></span>
    </div>
  </div>;
}
function FlowNode({ index, label, detail, alert, final }: { index: string; label: string; detail: string; alert?: boolean; final?: boolean }) { return <div className={`flow-node ${alert ? "alert" : ""} ${final ? "final" : ""}`}><span>{index}</span><strong>{label}</strong><small>{detail}</small></div>; }
function FlowArrow() { return <div className="flow-arrow">→</div>; }

function ImpactResult({ impact }: { impact: ModelImpact }) {
  const rows = [
    ["综合评分", impact.before.total_score.toFixed(1), impact.after.total_score.toFixed(1), signed(impact.impact.总分变化)],
    ["信用等级", impact.before.rating, impact.after.rating, impact.impact.评级变化],
    ["建议额度", money.format(impact.before.suggested_limit), money.format(impact.after.suggested_limit), signedMoney(impact.impact.额度变化)],
    ["建议账期", `${impact.before.suggested_payment_term_days} 天`, `${impact.after.suggested_payment_term_days} 天`, `${signed(impact.impact.账期变化)} 天`],
    ["强规则", String(impact.before.strong_rule_hits.length), String(impact.after.strong_rule_hits.length), impact.impact.强规则变化],
    ["风险筛查分", impact.before_enterprise_risk_screening?.normalized_score.toFixed(1) ?? "未执行", impact.after_enterprise_risk_screening?.normalized_score.toFixed(1) ?? "未执行", impact.impact.企业风险筛查分变化 == null ? "无筛查执行证据" : signed(impact.impact.企业风险筛查分变化)],
    ["贷策命中", String(impact.before.risk_screening_policy?.hits.length ?? 0), String(impact.after.risk_screening_policy?.hits.length ?? 0), impact.impact.企业风险贷策命中变化],
  ];
  return <div className="impact-result"><div className="impact-head"><span>指标变动</span><strong>{formatRaw(impact.old_value)} → {formatRaw(impact.new_value)}</strong></div>{rows.map(([label, before, after, delta]) => <div className="impact-row" key={label}><span>{label}</span><b>{before}</b><i>→</i><strong>{after}</strong><small className={String(delta).startsWith("-") ? "negative" : String(delta).startsWith("+") ? "positive" : ""}>{delta}</small></div>)}<div className="strategy-change"><span>最终策略</span><strong>{impact.impact.策略变化}</strong></div></div>;
}

function formatIndicator(value: number | null, indicator?: EditableIndicator): string { return value === null ? "未取得有效数值" : indicator?.unit === "%" ? `${(indicator.value_scale === "whole" ? value : value * 100).toFixed(1)}%` : `${value.toLocaleString("zh-CN")} ${indicator?.unit ?? ""}`; }
function formatRaw(value: number | null): string { return value === null ? "待补充" : Number.isInteger(value) ? String(value) : value.toFixed(2); }
function signed(value: number): string { return value > 0 ? `+${value}` : String(value); }
function signedMoney(value: number): string { return `${value > 0 ? "+" : ""}${money.format(value)}`; }
function observationStatus(value: EnterpriseIndicatorObservation["status"]): string { return ({ pending_review: "待复核", verified: "已核验", rejected: "已驳回", superseded: "历史版本" } as const)[value]; }
function fieldLabel(path: string): string { const labels: Record<string, string> = { "external.established_years": "注册年限", "external.dishonesty_count": "失信记录次数", "external.operating_abnormal_count": "经营异常次数", "external.legal_cases_count": "重大纠纷次数", "external.shareholder_change_count_1y": "近一年股东变更次数", "external.legal_representative_change_count_12m": "近一年法人变更次数", "external.key_personnel_change_count_12m": "近一年主要人员变更次数", "external.admin_penalty_count": "行政处罚次数", "external.environmental_penalty_count": "环保处罚次数", "external.negative_news_count_3y": "近三年负面新闻次数" }; return labels[path] ?? path.split(".").pop()?.replaceAll("_", " ") ?? path; }
