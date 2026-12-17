import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { validateDocumentApprovalReturn, type DocumentApprovalTarget } from "./documentApprovalTarget";
import type { ApprovalCase } from "./types";

export default function DocumentApprovalReturn({target,caseItem,onReturn}: {
  target:DocumentApprovalTarget; caseItem?:ApprovalCase;
  onReturn?:(detail:ApprovalCase,rows:ApprovalCase[])=>void;
}) {
  const [loading,setLoading]=useState(false);
  const [error,setError]=useState("");
  const generation=useRef(0);
  useEffect(()=>()=>{generation.current++;},[]);
  async function returnToApproval() {
    if (!onReturn || !caseItem || loading) return;
    const request=++generation.current;
    setLoading(true);setError("");
    try {
      const [user,detail,rows]=await Promise.all([api.me(),api.approvalCase(target.caseId),api.approvalCases()]);
      if(request!==generation.current) return;
      const verified=validateDocumentApprovalReturn(target,user,detail,rows);
      onReturn(verified,rows);
    } catch {
      if(request===generation.current) setError("暂时无法核对关联申请或当前授权，请重试；不会切换到其他申请。");
    } finally { if(request===generation.current) setLoading(false); }
  }
  return <section className="panel document-approval-return" aria-label="资料与授信申请衔接">
    <header><div><span>APPROVAL HANDOFF</span><h2>{target.caseId ? "当前关联的授信申请" : "当前未关联授信申请"}</h2></div>
      {onReturn && caseItem && <button className="primary-button" type="button" disabled={loading} onClick={()=>void returnToApproval()}>{loading ? "正在核对申请与权限…" : "返回此申请检查资料门禁"}</button>}
    </header>
    {target.caseId ? <><strong>{caseItem?.counterparty_name ?? target.counterpartyId} · {target.caseId}</strong>
      <p>{caseItem ? `申请状态：${caseItem.status}。` : "当前申请不在可见目录内，请核对关联关系。"}返回前重新核对申请归属与权限；审批页重新读取资料条件，不自动推进流程。</p></>
      : <p>未关联申请的资料不会自动计入某笔审批。先在上传区选择关联审批单，或从授信申请的资料门禁进入本页。</p>}
    {!onReturn && target.caseId && <p>当前身份没有授信申请查看权限，请由有权限的办理人员在审批页核对。</p>}
    <p>返回会离开当前资料编辑，请先处理尚未上传的文件和未提交的核验意见。上传和独立核验是两个步骤，资料通过也不代表授信已批准。</p>
    {error && <p role="alert">{error}</p>}
  </section>;
}
