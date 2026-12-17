import DecisionInputReadinessPanel from "./DecisionInputReadinessPanel";
import DecisionRuleReadinessPanel from "./DecisionRuleReadinessPanel";
import DecisionScreeningReadinessPanel from "./DecisionScreeningReadinessPanel";
import DecisionSupplementChecklist from "./DecisionSupplementChecklist";
import DecisionPreparationFollowup from "./DecisionPreparationFollowup";
import type { DecisionInputPreflight } from "./types";

/** A business view of existing diagnostics, without changing execution policy. */
export default function DecisionPreparationDiagnostics({ report, counterpartyId }: {
  report: DecisionInputPreflight; counterpartyId: string;
}) {
  const rules = report.rule_readiness;
  const screening = report.screening_readiness;
  const ruleIssues = rules.conditions.filter((item) => !["inputs_available", "runtime_pending"].includes(item.status)).length;
  const sourceNote = report.quality_gate.evidence?.status === "verified"
    ? "已绑定通过质量门禁的导入来源，不代表每项原始资料的真实性均已核验。"
    : report.quality_gate.evidence?.status === "not_bound"
      ? "来源未验证（观察模式）；当前策略允许继续，不代表原始资料真实性已核验。"
      : "未提供来源验证证据；仅按当前场景策略判断，不代表资料真实性已核验。";
  return <section className="decision-preparation-diagnostics" aria-label="客商资料四类检查">
    <p>{report.ready_for_execution_inputs ? "评分与来源门禁通过" : "评分或来源门禁仍有阻断"}。只读结果不代表已评级、已批准授信或模型有效性验证。</p>
    <div className="decision-preparation-checks">
      <article><h4>评分输入</h4><strong>{report.readiness.ready_for_scoring ? "当前输入可计算" : "评分输入阻断"}</strong><p>已提供{report.readiness.available_count}/{report.readiness.total_count}项；覆盖率{(report.readiness.coverage_rate * 100).toFixed(0)}%。缺失可能按模型配置降级。</p></article>
      <article role={report.quality_gate.ready ? undefined : "alert"}><h4>来源门禁</h4><strong>{report.quality_gate.ready ? "当前来源策略允许继续" : "来源门禁阻断"}</strong><p>{report.quality_gate.ready ? sourceNote : report.quality_gate.error?.message ?? "请核对已提交导入来源。"}</p></article>
      <article><h4>规则依赖</h4><strong>{rules.status === "attention_required" ? "存在规则依赖缺口" : rules.status === "runtime_pending" ? "派生输入待运行检查" : "静态依赖已提供"}</strong><p>静态输入{rules.static_available_count}/{rules.static_dependency_count}项；{ruleIssues}个条件需检查，{rules.runtime_pending_count}个条件待运行阶段提供。</p></article>
      <article><h4>筛查输入</h4><strong>{!screening ? "未提供筛查证据" : screening.status === "not_applicable" ? "本管线无筛查阶段" : screening.status === "evidence_incomplete" ? "筛查证据不完整" : screening.status === "degraded" ? "筛查存在降级" : "当前引擎求值完成"}</strong><p>{screening ? `固定指标求值${screening.evaluated_count}/${screening.total_count}项；已求值不代表风险不存在。` : "此响应未提供筛查诊断，不能据此判断筛查资料已齐全，请重新检查。"}</p></article>
    </div>
    <p>规则和筛查当前用于诊断，不新增业务阻断；当前政策允许执行时仍可能存在资料缺口。派生量由运行阶段产生，缺少前置阶段或表达式错误应交模型与规则团队检查。</p>
    <DecisionPreparationFollowup report={report} />
    <DecisionSupplementChecklist tenant={report.tenant_id} keyLabel={report.request_id} items={[{ request_id: report.request_id, counterparty_id: counterpartyId, report }]} />
    <DecisionInputReadinessPanel readiness={report.readiness} qualityBlocked={!report.quality_gate.ready} />
    <details className="decision-preparation-details"><summary>查看规则依赖明细 · {ruleIssues}个条件需检查 / {rules.runtime_pending_count}个待运行</summary><DecisionRuleReadinessPanel readiness={rules} /></details>
    <details className="decision-preparation-details"><summary>查看筛查输入明细{screening ? ` · ${screening.evaluated_count}/${screening.total_count}项已求值` : " · 缺少证据"}</summary>{screening ? <DecisionScreeningReadinessPanel evidence={screening} /> : <p>当前响应未包含筛查证据，请重新预检；不能用当前模型说明补造历史诊断。</p>}</details>
    <p>{report.supply_contract ? "下方供数表单承接评分和已声明原始资料合同的直接筛查字段；同字段口径冲突时排除映射并列出原因。" : "下方供数表单仅承接评分合同中已声明导入目标的字段。"}规则或筛查专用资料未出现在表单时，请使用补数清单与数据团队确认来源、单位和映射；不要把未知值填为0或false。修正资料或配置后重新检查。</p>
  </section>;
}
