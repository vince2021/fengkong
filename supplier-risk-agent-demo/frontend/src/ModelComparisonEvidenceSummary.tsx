import type { ModelChangeRecord } from "./types";

export default function ModelComparisonEvidenceSummary({ evidence }: { evidence: ModelChangeRecord["comparison_evidence"] }) {
  if (!evidence.comparison_run_id) return <div className="comparison-evidence-summary missing"><strong>候选比较证据待生成</strong><span>提交前必须固定基线、候选配置、快照与管线版本。</span></div>;
  const status = evidence.current_effective_status ?? evidence.effective_status;
  const currentGate = evidence.current_gate ?? evidence.gate;
  const labels = { passed: "比较门禁通过", blocked: "比较门禁阻断", exception_pending: "例外待复核", exception_approved: "限期例外有效", invalid: "证据失效" };
  return <div className={`comparison-evidence-summary ${status ?? "invalid"}`}>
    <div><span>原始比较门禁</span><strong>{evidence.gate ? evidence.gate.passed ? "通过" : "失败" : "未记录"}</strong><small>{evidence.gate?.summary}</small></div>
    <div><span>当前处置状态</span><strong>{status ? labels[status] : "未记录"}</strong><small>{evidence.latest_exception?.reviewed_by_name ? `独立复核：${evidence.latest_exception.reviewed_by_name}` : "未使用治理例外"}</small></div>
    <div><span>固定版本</span><strong>{evidence.champion_model_version || "未记录"} → {evidence.challenger_model_version || "未记录"}</strong><small>{evidence.evidence_level === "labeled" ? "有标签比较证据，标签适用性仍须独立核验" : evidence.evidence_level === "unlabeled" ? "无标签，降级为非监督证据" : "未记录标签证据等级"}</small></div>
    <div><span>有效期 / 证据哈希</span><strong>{evidence.valid_until || "未记录"}</strong><code>{evidence.comparison_evidence_hash?.slice(0, 12)}</code></div>
    {evidence.current_error && <p>{evidence.current_error}</p>}
    {currentGate && <div className="comparison-current-checks"><strong>当前比较检查：{currentGate.summary}</strong>
      {currentGate.violations.length > 0 && <ul>{currentGate.violations.map((row, index) => <li key={`${row.key}-${index}`}>{row.label}：{row.message}（实际 {row.actual}，门槛 {row.threshold}）</li>)}</ul>}
      {currentGate.warnings.length > 0 && <ul>{currentGate.warnings.map((text, index) => <li key={index}>{text}</li>)}</ul>}
    </div>}
    <p>比较通过或限期例外仅满足比较环节；模型发布仍须满足其他验证门禁并由独立复核人审批。门槛应按机构验证策略设定，阻断后先复核样本与模型差异。</p>
    <details><summary>比较运行与固定快照身份</summary><p>运行 <code>{evidence.comparison_run_id}</code></p><p>快照 <code>{evidence.dataset_snapshot_id || "未记录"}</code></p><p>快照哈希 <code>{evidence.dataset_snapshot_hash || "未记录"}</code></p><p>比较证据哈希 <code>{evidence.comparison_evidence_hash || "未记录"}</code></p></details>
  </div>;
}
