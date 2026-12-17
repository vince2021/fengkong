import type { DecisionInputPreflight } from "./types";

export default function DecisionPreparationFollowup({ report }: { report: DecisionInputPreflight }) {
  const scoring = report.readiness;
  const scoringIssues = scoring.fields.some(field => ["missing", "invalid"].includes(field.status));
  const rules = report.rule_readiness;
  const screening = report.screening_readiness;
  const rows = [
    {
      name: "评分资料", owner: "客户经理 / 数据负责人",
      status: !scoring.ready_for_scoring ? "须修正阻断项" : scoringIssues ? "可计算，仍有资料缺口" : "当前评分输入可计算",
      action: !scoring.ready_for_scoring || scoringIssues ? "按下方字段口径补充或修正实际资料，重新预检；不要用零值代替未知值。" : "核对所选企业、模型版本及资料截止日期，再准备正式决策。",
    },
    {
      name: "资料来源", owner: "数据负责人 / 风控复核人",
      status: !report.quality_gate.ready ? "来源门禁阻断" : report.quality_gate.evidence?.status === "verified" ? "来源质量门禁通过" : "策略允许继续，来源未验证",
      action: !report.quality_gate.ready ? "按来源门禁提示准备有效导入批次，重新预检。" : report.quality_gate.evidence?.status === "verified" ? "按客户要求继续核验原始资料真实性；质量门禁不代替资料独立核验。" : "确认客户对来源证明的要求；观察模式允许继续，不表示资料真实性已核验。",
    },
    {
      name: "规则依赖", owner: "模型管理员 / 规则管理员",
      status: rules.status === "attention_required" ? "存在静态依赖缺口" : rules.runtime_pending_count > 0 ? "派生输入待运行检查" : "静态依赖已提供",
      action: rules.status === "attention_required" ? "核对规则表达式、原始输入及前置阶段；修正后重新预检。" : rules.runtime_pending_count > 0 ? "正式执行后查看逐规则证据，确认派生输入及条件求值结果。" : "正式执行后核对规则命中、未命中和异常证据；静态预检不证明规则已执行。",
    },
    {
      name: "风险筛查", owner: "数据负责人 / 风控复核人",
      status: !screening ? "缺少筛查诊断" : screening.status === "not_applicable" ? "本管线无筛查阶段" : screening.status === "evidence_incomplete" ? "筛查证据不完整" : screening.status === "degraded" ? "筛查存在降级" : "当前引擎求值完成",
      action: !screening || screening.status === "evidence_incomplete" ? "重新预检以取得完整筛查诊断；不能从缺少证据推断无风险。" : screening.status === "not_applicable" ? "由风控负责人确认本业务是否需要筛查；无筛查阶段不表示风险已排除。" : screening.status === "degraded" ? "按筛查明细核对缺失输入、指标版本或求值异常，再重新检查。" : "复核筛查结果及其来源；已求值不表示企业不存在风险。",
    },
    {
      name: "正式决策与审批", owner: "客户经理 / 有权审批人",
      status: "本次预检未执行",
      action: report.ready_for_execution_inputs ? "核对剩余诊断后，通过既有入口准备决策请求；执行时重新检查资产和输入，再按授权流程办理申请。" : "先解决评分或来源门禁阻断，再准备正式决策；资料预检不会创建或批准授信。",
    },
  ];
  return <section className="decision-preparation-followup" aria-label="预检后的办理建议">
    <h4>预检后的办理建议</h4>
    <p>以下状态只描述本次只读预检，建议负责角色不是已分配的任务。规则和筛查诊断不增加额外门禁；是否可执行仍按当前服务端政策判断。</p>
    <div className="table-wrap"><table><thead><tr><th>检查范围</th><th>本次状态</th><th>建议负责角色</th><th>下一步</th></tr></thead><tbody>{rows.map(row => <tr key={row.name}><th scope="row">{row.name}</th><td>{row.status}</td><td>{row.owner}</td><td>{row.action}</td></tr>)}</tbody></table></div>
    <p>本次预检也未执行客户 OIDC、数据库恢复或发布验收。已有决策、审批及发布记录须分别查看，不能从本表推断其状态。</p>
  </section>;
}
