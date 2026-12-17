import { formatWorkflowTime } from "./workflowTime";
import type { ApprovalCase, DocumentChecklist } from "./types";

export type ApprovalDocumentGateView = {status:"loading"} | {status:"failed"} | {status:"loaded";checklist:DocumentChecklist};
export type ApprovalDocumentGateState = ApprovalDocumentGateView & {scope:string};

/** Scope changes invalidate before effects run, including an in-flight refresh. */
export function currentDocumentGate(state:ApprovalDocumentGateState|null, scope:string):ApprovalDocumentGateView {
  return state?.scope === scope ? state : {status:"loading"};
}

export type DocumentGateDiagnosis = { ready: boolean; missing: string[]; pending: string[]; exceptions: string[] };

export function DocumentStageGate({ state, onRetry, checklist, diagnosis, disabled, ownerLabel, onOpen }: {
  state: ApprovalDocumentGateView; onRetry:()=>void; checklist: DocumentChecklist | null;
  diagnosis: DocumentGateDiagnosis | null; disabled: boolean; ownerLabel: string; onOpen: () => void;
}) {
  const ready = state.status === "loaded" && diagnosis?.ready === true;
  return <section aria-label="审批资料门禁" className={`document-stage-gate ${ready ? "ready" : "blocked"}`}>
    <header><div><span>DOCUMENT GATE</span><strong>{state.status === "failed" ? "资料门禁读取失败" : state.status === "loading" ? "正在读取当前申请的资料门禁" : ready ? "资料状态条件已满足" : "资料门禁尚未通过"}</strong></div><button type="button" onClick={onOpen}>前往资料中心</button></header>
    {state.status === "failed" && <p role="alert">未取得当前申请的资料清单，不能确认已满足条件；请检查连接并重新读取；如申请已由他人更新，请刷新网页以取得当前版本。不会沿用其他申请或上次读取的结果。</p>}
    {state.status !== "loading" && <button type="button" onClick={onRetry}>{state.status === "failed" ? "重试读取资料门禁" : "刷新当前资料门禁"}</button>}
    {checklist && <div><p><b>{checklist.summary.uploaded_count}</b><span>已上传</span></p><p><b>{checklist.summary.verified_count}</b><span>已核验</span></p><p><b>{checklist.summary.pending_count}</b><span>待风控核验</span></p><p><b>{checklist.summary.missing_required_count}</b><span>模板清单必需项缺口</span></p></div>}
    {diagnosis && !ready && <div className="document-gate-blockers"><strong>当前阻断原因</strong>{diagnosis.missing.length > 0 && <p className="missing">缺少资料：{diagnosis.missing.join("、")}</p>}{diagnosis.pending.length > 0 && <p className="pending">等待独立核验：{diagnosis.pending.join("、")}</p>}{diagnosis.exceptions.length > 0 && <p className="exception">检查有问题：{diagnosis.exceptions.join("、")}</p>}</div>}
    <p>模板清单用于资料完整度管理；本环节按服务端审批政策判断最低资料条件，二者数量可能不同。</p>
    <p>资料条件满足不代表模型输入就绪或授信获批；后续仍需模型输入校验、评分及独立授权。本次预览未检查存储对象完整性。</p>
    <small>{ready ? disabled ? `资料条件已满足；请切换为${ownerLabel}执行本环节。` : "资料条件已满足，可以执行门禁检查并进入下一环节。" : "请先取得当前清单并按具体原因处理；上传人与核验人必须分离。"}提交时服务端仍会重新核验资料归属、状态和文件指纹。</small>
  </section>;
}

type GateCase = Pick<ApprovalCase,"case_id"|"counterparty_id"|"current_stage"|"row_version">;
export function documentGateInScope(caseItem: GateCase, checklist: DocumentChecklist): boolean {
  const gate = checklist.approval_gate;
  return Boolean(gate && gate.case_id === caseItem.case_id && gate.counterparty_id === caseItem.counterparty_id && gate.stage === caseItem.current_stage && gate.row_version === caseItem.row_version && gate.authorization_granted === false && gate.object_integrity_checked === false);
}
export function diagnoseDocumentGate(caseItem: Pick<ApprovalCase,"case_id"|"counterparty_id"|"current_stage"|"row_version">, checklist: DocumentChecklist): DocumentGateDiagnosis {
  const gate = checklist.approval_gate;
  if (!gate || !documentGateInScope(caseItem, checklist))
    return { ready: false, missing: ["未取得当前申请版本的服务端资料诊断，请刷新"], pending: [], exceptions: [] };
  return { ready: gate.ready && [gate.required_missing, gate.missing, gate.pending, gate.exceptions].every(items => items.length === 0), missing: gate.missing, pending: gate.pending, exceptions: gate.exceptions };
}

type GateSnapshot = {
  stage: string;
  case_id: string;
  case_row_version: number;
  checked_at: string;
  snapshot_hash: string;
  verified_documents: Array<{ id: string; document_type: string; reviewed_by_name: string | null; reviewed_at: string | null }>;
};

export function documentGateReference(caseId: string, stage: string, snapshot: GateSnapshot) {
  if (snapshot.case_id !== caseId || snapshot.stage !== stage || !/^[a-f0-9]{64}$/.test(snapshot.snapshot_hash)
      || !Number.isInteger(snapshot.case_row_version) || snapshot.case_row_version < 1
      || typeof snapshot.checked_at !== "string" || !Number.isFinite(Date.parse(snapshot.checked_at))) return null;
  return {
    schema_version: "approval-document-gate-reference-v1",
    scope: "completed_gate_reference_only",
    case_id: caseId,
    stage,
    case_row_version: snapshot.case_row_version,
    checked_at: snapshot.checked_at,
    snapshot_hash: snapshot.snapshot_hash,
  };
}

function downloadGateReference(reference: NonNullable<ReturnType<typeof documentGateReference>>) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(reference, null, 2) + "\n"], { type: "application/json" }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `approval-${reference.stage}-gate-reference.json`;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function CompletedDocumentGateEvidence({ caseItem }: { caseItem: ApprovalCase }) {
  const stages = (["document_upload", "supplement"] as const).filter(stage => caseItem.completed_stages.includes(stage));
  if (!stages.length) return null;
  return <section className="completion-evidence" aria-label="已通过的资料门禁">
    <h4>已通过的资料门禁</h4>
    {stages.map(stage => {
      const snapshot = caseItem.data[stage]?.document_gate_snapshot as GateSnapshot | undefined;
      const reference = snapshot ? documentGateReference(caseItem.case_id, stage, snapshot) : null;
      return <details key={stage}>
        <summary>{stage === "document_upload" ? "初始资料" : "补件"} · {snapshot ? "查看通过时的核验记录" : "历史申请未保存资料快照"}</summary>
        {snapshot ? <>
          <p>服务端通过检查时间：{formatWorkflowTime(snapshot.checked_at)}</p>
          <ul>{snapshot.verified_documents.map(row => <li key={row.id}>{row.document_type} · {row.reviewed_by_name ?? "未记录核验人"} · {row.reviewed_at ? formatWorkflowTime(row.reviewed_at) : "未记录核验时间"}</li>)}</ul>
          <p>快照摘要 <code>{snapshot.snapshot_hash}</code></p>
          {reference && <button type="button" className="secondary" onClick={() => downloadGateReference(reference)}>下载资料门禁引用</button>}
        </> : <p>请查看处理时间线和资料中心的核验记录。</p>}
      </details>;
    })}
    <p>此处快照记录通过时已核对文件指纹的资料；下载件只用于查找通过记录，不包含资料明细。资料门禁通过不代表授信获批。</p>
  </section>;
}
