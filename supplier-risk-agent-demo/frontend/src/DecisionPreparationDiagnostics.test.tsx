import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DecisionPreparationDiagnostics from "./DecisionPreparationDiagnostics";
import type { DecisionInputPreflight } from "./types";

function report(): DecisionInputPreflight {
  return {
    tenant_id: "tenant-a", request_id: "PREP-001", read_only: true, ready_for_execution_inputs: true,
    assets: { model: { key: "general", version: "v1" } },
    readiness: { model_kind: "governed_scorecard", ready_for_scoring: true, available_count: 4, total_count: 4, coverage_rate: 1, fields: [], limitations: [], readiness_hash: "scoring" },
    quality_gate: { ready: true, evidence: { status: "not_bound", reason: "OBSERVE_MODE" }, error: null },
    rule_readiness: { status: "attention_required", condition_count: 2, static_available_count: 0, static_dependency_count: 1, runtime_pending_count: 1,
      conditions: [
        { stage_index: 1, rule_set_code: "SET", rule_code: "RULE-MISSING", status: "attention_required", dependencies: [{ input_name: "custom_signal", field_paths: ["external.custom_signal"], source: "input", status: "missing", provider: null }] },
        { stage_index: 2, rule_set_code: "SET", rule_code: "RULE-RUNTIME", status: "runtime_pending", dependencies: [{ input_name: "total_score", field_paths: [], source: "runtime", status: "deferred", provider: "current_result" }] },
      ], limitations: [], readiness_hash: "rules" },
    screening_readiness: { status: "degraded", total_count: 1, evaluated_count: 0, degraded_count: 1,
      indicators: [{ indicator_code: "SIGNAL", version: 1, name: "外部信号", field_path: "external.signal", missing_inputs: ["external.signal"], evaluation_status: "degraded", error_code: "INDICATOR_INPUT_MISSING", missing_score: 0 }], limitations: [], readiness_hash: "screening" },
  } as unknown as DecisionInputPreflight;
}

describe("counterparty preparation diagnostic scope", () => {
  it("assigns suggested follow-up roles without treating allowed inputs as completed acceptance", () => {
    const value = report(); const before = JSON.stringify(value);
    const html = renderToStaticMarkup(<DecisionPreparationDiagnostics report={value} counterpartyId="CP-1" />);
    expect(html).toContain("预检后的办理建议");
    expect(html).toContain("建议负责角色不是已分配的任务");
    expect(html).toContain("模型管理员 / 规则管理员");
    expect(html).toContain("核对规则表达式、原始输入及前置阶段");
    expect(html).toContain("策略允许继续，来源未验证");
    expect(html).toContain("正式决策与审批");
    expect(html).toContain("本次预检未执行");
    expect(html).toContain("已有决策、审批及发布记录须分别查看");
    expect(JSON.stringify(value)).toBe(before);
  });
  it("directs blocked inputs to repair before formal execution", () => {
    const value = report();
    value.ready_for_execution_inputs = false;
    value.readiness.ready_for_scoring = false;
    value.quality_gate.ready = false;
    const html = renderToStaticMarkup(<DecisionPreparationDiagnostics report={value} counterpartyId="CP-1" />);
    expect(html).toContain("须修正阻断项");
    expect(html).toContain("先解决评分或来源门禁阻断");
    expect(html).not.toContain("核对剩余诊断后");
  });
  it("keeps runtime rule checks pending even after static dependencies are available", () => {
    const value = report();
    value.rule_readiness.status = "runtime_pending";
    value.quality_gate.evidence = { status: "verified" } as typeof value.quality_gate.evidence;
    const html = renderToStaticMarkup(<DecisionPreparationDiagnostics report={value} counterpartyId="CP-1" />);
    expect(html).toContain("正式执行后查看逐规则证据");
    expect(html).toContain("质量门禁不代替资料独立核验");
  });
  it("does not substitute absent screening evidence with a claim that screening is unnecessary", () => {
    const value = report();
    delete value.screening_readiness;
    let html = renderToStaticMarkup(<DecisionPreparationDiagnostics report={value} counterpartyId="CP-1" />);
    expect(html).toContain("重新预检以取得完整筛查诊断");
    expect(html).not.toContain("由风控负责人确认本业务是否需要筛查");
    value.screening_readiness = { ...report().screening_readiness!, status: "not_applicable" };
    html = renderToStaticMarkup(<DecisionPreparationDiagnostics report={value} counterpartyId="CP-1" />);
    expect(html).toContain("由风控负责人确认本业务是否需要筛查");
    expect(html).not.toContain("重新预检以取得完整筛查诊断");
  });
  it("keeps rule and screening gaps visible when scoring coverage is 100% and execution policy permits proceeding", () => {
    const value = report(); const before = JSON.stringify(value);
    const html = renderToStaticMarkup(<DecisionPreparationDiagnostics report={value} counterpartyId="CP-1" />);
    expect(html).toContain("评分与来源门禁通过");
    expect(html).toContain("覆盖率100%");
    expect(html).toContain("存在规则依赖缺口");
    expect(html).toContain("1个条件需检查，1个条件待运行阶段提供");
    expect(html).toContain("筛查存在降级");
    expect(html).toContain("RULE-MISSING");
    expect(html).toContain("external.custom_signal");
    expect(html).toContain("等待运行阶段产生");
    expect(html).toContain("不新增业务阻断");
    expect(html).toContain("仅承接评分合同中已声明导入目标的字段");
    expect(html).not.toContain("全部检查通过");
    expect(html).not.toContain("执行同步决策");
    expect(JSON.stringify(value)).toBe(before);
  });
  it("separates observed source permission from verified source and preserves blocking errors", () => {
    const value = report();
    let html = renderToStaticMarkup(<DecisionPreparationDiagnostics report={value} counterpartyId="CP-1" />);
    expect(html).toContain("当前来源策略允许继续");
    expect(html).toContain("来源未验证（观察模式）");
    value.ready_for_execution_inputs = false;
    value.quality_gate = { ...value.quality_gate, ready: false, error: { code: "SOURCE_REQUIRED", message: "当前场景必须提供有效导入批次", details: {} } };
    html = renderToStaticMarkup(<DecisionPreparationDiagnostics report={value} counterpartyId="CP-1" />);
    expect(html).toContain("评分或来源门禁仍有阻断");
    expect(html).toContain("当前场景必须提供有效导入批次");
    expect(html).toContain('role="alert"');
    expect(html).not.toContain("评分与来源门禁通过");
  });
  it("never treats absent or incomplete screening evidence as a pipeline without screening", () => {
    const value = report();
    delete value.screening_readiness;
    let html = renderToStaticMarkup(<DecisionPreparationDiagnostics report={value} counterpartyId="CP-1" />);
    expect(html).toContain("未提供筛查证据");
    expect(html).not.toContain("本管线无筛查阶段");
    value.screening_readiness = { ...report().screening_readiness!, status: "evidence_incomplete", indicators: [] };
    html = renderToStaticMarkup(<DecisionPreparationDiagnostics report={value} counterpartyId="CP-1" />);
    expect(html).toContain("筛查证据不完整");
    expect(html).not.toContain("本管线无筛查阶段");
    value.screening_readiness.status = "not_applicable";
    html = renderToStaticMarkup(<DecisionPreparationDiagnostics report={value} counterpartyId="CP-1" />);
    expect(html).toContain("本管线无筛查阶段");
  });
});
