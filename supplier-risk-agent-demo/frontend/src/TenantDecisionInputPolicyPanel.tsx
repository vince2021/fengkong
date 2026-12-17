import { useEffect, useState, type FormEvent } from "react";
import { api } from "./api";
import type { DecisionInputQualityMode, DecisionInputPolicyChange, DecisionScenario, TenantSummary } from "./types";
import { decisionInputPolicyImpact, decisionPolicyScenarioLabels } from "./decisionInputPolicyImpact";

const scenarios: Array<[DecisionScenario, string]> = [
  ["supplier_admission", "供应商准入"], ["enterprise_rating", "企业评级"],
  ["credit_limit", "授信额度"], ["payment_term", "账期决策"],
];
type Props = {
  tenants: TenantSummary[];
  currentSubject: string;
  onUpdated: (tenant: TenantSummary) => void;
  onNotice: (notice: { kind: "success" | "error"; text: string }) => void;
};

export default function TenantDecisionInputPolicyPanel({ tenants, currentSubject, onUpdated, onNotice }: Props) {
  const [tenantId, setTenantId] = useState("tenant-demo-hengxin");
  const selected = tenants.find((item) => item.id === tenantId) ?? tenants[0];
  const [defaultMode, setDefaultMode] = useState<DecisionInputQualityMode>(() => selected?.decision_input_policy.default_mode ?? "observe");
  const [modes, setModes] = useState<Partial<Record<DecisionScenario, DecisionInputQualityMode>>>(() => selected?.decision_input_policy.scenario_modes ?? {});
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [changes, setChanges] = useState<DecisionInputPolicyChange[]>([]);
  const [loadingChanges, setLoadingChanges] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [comments, setComments] = useState<Record<string, string>>({});
  const [acting, setActing] = useState<string | null>(null);
  const impact = selected ? decisionInputPolicyImpact(selected.decision_input_policy, {
    schema_version: "decision-input-quality-policy-v1", default_mode: defaultMode, scenario_modes: modes,
  }) : [];
  const relaxing = impact.some((item) => item.direction === "relax");
  const pending = changes.some((item) => item.status === "pending_review");

  useEffect(() => {
    setDefaultMode(selected?.decision_input_policy.default_mode ?? "observe");
    setModes(selected?.decision_input_policy.scenario_modes ?? {});
    setReason("");
  }, [selected]);

  useEffect(() => {
    let active = true;
    setChanges([]); setLoadError(""); setComments({});
    if (!selected) { setLoadingChanges(false); return; }
    setLoadingChanges(true);
    void api.decisionInputPolicyChanges(selected.id).then((rows) => { if (active) setChanges(rows); })
      .catch((error) => { if (active) setLoadError(error instanceof Error ? error.message : "复核记录加载失败"); })
      .finally(() => { if (active) setLoadingChanges(false); });
    return () => { active = false; };
  }, [selected?.id, selected?.row_version, refresh]);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!selected || saving) return;
    setSaving(true);
    try {
      const payload = {
        default_mode: defaultMode, scenario_modes: modes,
        expected_row_version: selected.row_version, reason: reason.trim(),
      };
      if (relaxing) {
        const proposed = await api.proposeDecisionInputPolicyChange(selected.id, payload);
        setChanges((current) => [proposed, ...current]); setReason("");
        onNotice({kind: "success", text: "放宽变更已提交，现有门禁继续生效；须另一名平台人员复核"});
      } else {
        const updated = await api.updateDecisionInputPolicy(selected.id, payload);
        onUpdated(updated);
        onNotice({ kind: "success", text: `输入质量策略 v${updated.decision_input_policy_version} 已生效；新决策按新策略执行，历史幂等结果不重算` });
      }
    } catch (error) {
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "输入质量策略更新失败" });
    } finally { setSaving(false); }
  }

  async function act(row: DecisionInputPolicyChange, action: "approve" | "reject" | "cancel") {
    setActing(row.id);
    try {
      const comment = (comments[row.id] ?? "").trim();
      const updated = action === "cancel"
        ? await api.cancelDecisionInputPolicyChange(row.tenant_id, row.id, row.row_version, comment)
        : await api.reviewDecisionInputPolicyChange(row.tenant_id, row.id, row.row_version, action, comment);
      setChanges((current) => current.map((item) => item.id === row.id ? updated : item));
      onNotice({kind: "success", text: action === "approve" ? "独立复核通过，新策略已生效" : action === "reject" ? "变更已驳回，门禁保持当前策略" : "变更已撤回，门禁保持当前策略"});
      if (action === "approve") {
        try { onUpdated(await api.tenantDetails(row.tenant_id)); }
        catch { onNotice({kind: "error", text: "复核已生效，但页面刷新失败，请刷新租户信息后继续"}); }
      }
    } catch (error) {
      onNotice({kind: "error", text: error instanceof Error ? error.message : "复核操作失败"});
    } finally { setActing(null); }
  }

  return <div className="tenant-product-layout">
    <section className="tenant-product-list">
      <div className="tenant-section-title"><div><span>INPUT QUALITY CONTROL</span><h3>在线决策数据质量门禁</h3></div></div>
      <p>平台管理员确定每个租户的最低证据要求。调用方只能进一步收紧，不能通过关闭请求中的开关绕过平台门禁。</p>
      <p><b>观察模式：</b>允许未绑定来源的沙箱/联调输入，但明确标记未验证，不代表客户验收通过。</p>
      <p><b>强制证据：</b>模型执行前必须绑定已提交、通过当前合同且画像一致的导入批次。适合已完成真实数据接入的客户场景。</p>
      <p>门禁收紧可直接生效；任何场景放宽均需另一名平台人员独立复核，等待复核期间原策略继续生效。已完成的 request_id 始终返回原始证据。</p>
      <p>复核时校验提出时的租户和策略版本；基线变化须撤回或驳回后重新提交，不能覆盖新的治理策略。</p>
      {selected && <div className="package-facts"><span>当前策略 <b>v{selected.decision_input_policy_version}</b></span><code title={selected.decision_input_policy_hash}>{selected.decision_input_policy_hash.slice(0, 16)}</code></div>}
    </section>
    <form className="tenant-product-form" onSubmit={(event) => void save(event)}>
      <label><span>策略目标租户</span><select disabled={saving || Boolean(acting)} value={selected?.id ?? ""} onChange={(event) => setTenantId(event.target.value)}>{tenants.map((tenant) => <option key={tenant.id} value={tenant.id}>{tenant.name} · {tenant.id}</option>)}</select></label>
      <label><span>默认门禁（含未列出的业务场景）</span><select value={defaultMode} onChange={(event) => setDefaultMode(event.target.value as DecisionInputQualityMode)}><option value="observe">观察模式</option><option value="required">强制质量证据</option></select></label>
      {scenarios.map(([key, name]) => <label key={key}><span>{name}</span><select value={modes[key] ?? "inherit"} onChange={(event) => setModes((current) => {
        const next = { ...current };
        if (event.target.value === "inherit") delete next[key];
        else next[key] = event.target.value as DecisionInputQualityMode;
        return next;
      })}><option value="inherit">继承默认门禁</option><option value="observe">观察模式</option><option value="required">强制质量证据</option></select></label>)}
      <label><span>变更依据</span><textarea value={reason} onChange={(event) => setReason(event.target.value)} minLength={5} maxLength={1000} required placeholder="记录数据接入验收依据、变更范围与业务责任" /></label>
      {impact.length > 0 && <section className="sandbox-readiness" aria-label="质量门禁变更影响"><h3>{relaxing ? "包含放宽，整份变更须独立复核" : "有效门禁收紧"}</h3>{impact.map((item) => <p key={item.scenario}>{decisionPolicyScenarioLabels[item.scenario]}：{item.before === "required" ? "强制" : "观察"} → {item.after === "required" ? "强制" : "观察"}</p>)}</section>}
      {pending && <p role="status">已有待复核变更；可继续收紧门禁，但会使原复核基线过期。新放宽须先撤回或驳回待办。</p>}
      <button disabled={saving || Boolean(acting) || !selected || reason.trim().length < 5 || (relaxing && (pending || loadingChanges || Boolean(loadError)))}>{saving ? "保存中…" : relaxing ? "提交放宽变更复核" : "保存并立即生效"}</button>
    </form>
    <section className="tenant-product-list policy-change-history" aria-label="质量门禁独立复核记录">
      <header><h3>质量门禁独立复核记录</h3><button type="button" disabled={saving || Boolean(acting)} onClick={() => setRefresh((value) => value + 1)}>刷新复核记录</button></header>
      {loadingChanges ? <p>正在加载复核记录…</p> : loadError ? <p role="alert">{loadError}</p> : !changes.length ? <p>当前租户暂无门禁放宽复核记录。</p> : changes.map((row) => <article key={row.id} className="sandbox-readiness">
        <header><h3>{row.status === "pending_review" ? "待独立复核" : row.status === "approved" ? `已批准 · 生效v${row.applied_policy_version}` : row.status === "rejected" ? "已驳回" : "已撤回"}</h3><span>提出人 {row.created_by_name} · 基线v{row.base_policy_version}</span></header>
        <p>{row.change_reason}</p>{row.impact.map((item) => <p key={item.scenario}>{decisionPolicyScenarioLabels[item.scenario] ?? item.scenario}：{item.before === "required" ? "强制" : "观察"} → {item.after === "required" ? "强制" : "观察"}</p>)}
        {!row.integrity_valid && <p role="alert">变更完整性异常，禁止批准，请调查或驳回。</p>}
        {row.status === "pending_review" && !row.base_current && <p role="status">复核基线已过期，须撤回或驳回后重新提交。</p>}
        {row.reviewed_by_name && <p>复核人 {row.reviewed_by_name} · {row.review_comment}</p>}
        <details><summary>查看策略前后配置</summary><pre>{JSON.stringify({before: row.base_policy, after: row.candidate_policy}, null, 2)}</pre><code>{row.proposal_hash}</code></details>
        {row.status === "pending_review" && <div className="policy-change-actions">
          <label><span>{row.created_by === currentSubject ? "撤回依据" : "复核意见"}</span><textarea value={comments[row.id] ?? ""} maxLength={1000} onChange={(event) => setComments((current) => ({...current, [row.id]: event.target.value}))} /></label>
          {row.created_by === currentSubject ? <><p>提出人不能复核自己的变更。</p><button type="button" disabled={saving || Boolean(acting) || (comments[row.id] ?? "").trim().length < 5} onClick={() => void act(row, "cancel")}>撤回变更</button></> : <>
            <button type="button" disabled={saving || Boolean(acting) || !row.integrity_valid || !row.base_current || (comments[row.id] ?? "").trim().length < 5} onClick={() => void act(row, "approve")}>批准放宽并生效</button>
            <button type="button" disabled={saving || Boolean(acting) || (comments[row.id] ?? "").trim().length < 5} onClick={() => void act(row, "reject")}>驳回变更</button>
          </>}
        </div>}
      </article>)}
    </section>
  </div>;
}
