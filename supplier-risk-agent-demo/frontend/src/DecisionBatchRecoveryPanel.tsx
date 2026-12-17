import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { DecisionJob, DecisionJobRecoveryReadiness } from "./types";

const blockers: Record<string, string> = {
  DECISION_JOB_NOT_RUNNING: "任务已不是执行中状态，请重新查询原任务。",
  DECISION_JOB_OWNERSHIP_HISTORY_MISSING: "历史任务没有完整执行所有权记录，不能自动恢复。",
  DECISION_JOB_LEASE_ACTIVE: "原执行租约仍有效，请先等待并只读核对进度。",
  DECISION_JOB_INPUT_SNAPSHOT_MISSING: "原任务没有固定排队输入，不能恢复时采用新画像。",
  DECISION_JOB_JOURNAL_MISSING: "原任务没有逐项日志，请保留原记录联系运维核对。",
  DECISION_JOB_INPUT_POLICY_CHANGED: "输入质量策略已变化，请保留原任务并按当前策略重新准备。",
};

export default function DecisionBatchRecoveryPanel({jobId, disabled, onRecovered}: {jobId: string; disabled: boolean; onRecovered: (job: DecisionJob) => void}) {
  const [report, setReport] = useState<DecisionJobRecoveryReadiness | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const epoch = useRef(0);
  const running = useRef(false);
  useEffect(() => { epoch.current += 1; setReport(null); setError(""); setReason(""); setConfirmed(false); setBusy(false); return () => { epoch.current += 1; }; }, [jobId]);
  async function inspect() {
    if (disabled || running.current) return;
    const request = ++epoch.current; running.current = true;
    setBusy(true); setReport(null); setConfirmed(false); setError("");
    try {
      const next = await api.decisionJobRecoveryReadiness(jobId);
      if (next.job_id !== jobId || next.schema_version !== "decision-job-recovery-readiness-v1" || next.read_only !== true) throw Error("恢复检查响应不匹配");
      if (epoch.current === request) setReport(next);
    } catch { if (epoch.current === request) setError("未能核对恢复条件，请只读查询原任务；不会自动执行或重试。"); }
    finally { running.current = false; if (epoch.current === request) setBusy(false); }
  }
  async function recover() {
    if (disabled || running.current || !report?.eligible || !report.can_recover || !confirmed || reason.trim().length < 10) return;
    const request = ++epoch.current; running.current = true;
    const generation = report.execution_generation;
    setBusy(true); setReport(null); setConfirmed(false); setError("");
    try {
      const job = await api.recoverDecisionJob(jobId, generation, reason.trim());
      if (job.id !== jobId || !["completed", "completed_with_errors", "failed"].includes(job.status)) throw Error("恢复响应未确认完成");
      if (epoch.current === request) onRecovered(job);
    } catch { if (epoch.current === request) setError("恢复结果尚未确认，可能已保存部分条目。请先只读查询原任务与逐项进度；不得据此创建新批次或盲目重试。"); }
    finally { running.current = false; if (epoch.current === request) setBusy(false); }
  }
  return <section className="sandbox-readiness sandbox-job-recovery" aria-label="中断任务受控恢复">
    <header><div><h3>中断任务受控恢复</h3><p>先核对逐项进度，再检查是否可恢复。仅处理未结算项；原成功、失败及其证据均保留。恢复不会重新计算已结算项。</p></div><button type="button" className="secondary-button" disabled={disabled || busy} onClick={() => void inspect()}>只读检查恢复条件</button></header>
    {busy && <p role="status">正在处理，请保留原任务 ID…</p>}
    {error && <p role="alert">{error}</p>}
    {report && <div>
      <p>执行代际 {report.execution_generation} · 已结算 {report.settled_count} 笔 · 未结算 {report.pending_count} 笔</p>
      <p>检查时间：{new Date(report.observed_at).toLocaleString("zh-CN")}；租约截止：{report.lease_expires_at ? new Date(report.lease_expires_at).toLocaleString("zh-CN") : "无记录"}</p>
      {report.blockers.map(code => <p key={code}>{blockers[code] ?? `恢复被阻断：${code}`}</p>)}
      {!report.can_recover && <p>当前身份仅可核对。恢复须由原租户具备批量恢复和决策执行权限的人员办理。</p>}
      {report.eligible && report.can_recover && <form onSubmit={event => {event.preventDefault(); void recover();}}>
        <p>{report.pending_count === 0 ? "全部条目已有结算记录，本次只恢复批次收尾及沙箱模拟回调。" : "恢复时重新检查当前输入策略和执行所有权；条件变化会阻断。"}</p>
        <label className="sandbox-recovery-reason">恢复原因（10–500 字）<textarea rows={3} placeholder="说明中断排查结论、已核对的证据和恢复目的" value={reason} minLength={10} maxLength={500} onChange={event => setReason(event.target.value)} /></label>
        <label className="sandbox-recovery-confirm"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />我已核对原任务与逐项证据，确认保留已结算项并继续原任务</label>
        <button type="submit" className="primary-button" disabled={disabled || busy || !confirmed || reason.trim().length < 10}>恢复原任务未结算部分</button>
      </form>}
      {report.limitations.map(text => <p key={text}>{text}</p>)}
    </div>}
  </section>;
}
