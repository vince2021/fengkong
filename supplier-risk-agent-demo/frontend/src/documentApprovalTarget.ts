import type { ApprovalCase, Principal } from "./types";

export type DocumentApprovalTarget = { tenantId:string; subject:string; counterpartyId:string; caseId:string };

export function validateDocumentApprovalReturn(target:DocumentApprovalTarget, user:Principal,
  detail:ApprovalCase, rows:ApprovalCase[]):ApprovalCase {
  if (!target.tenantId || !target.subject || user.tenant_id !== target.tenantId || user.subject !== target.subject
    || !user.permissions.some(permission => permission === "*" || permission === "approvals:view")) {
    throw new Error("当前身份或申请查看权限已变化，请重新登录后定位申请。");
  }
  const visible = rows.find(row => row.case_id === target.caseId);
  if (!target.caseId || !target.counterpartyId || !visible || visible.tenant_id !== target.tenantId
    || visible.counterparty_id !== target.counterpartyId || detail.case_id !== target.caseId
    || detail.tenant_id !== target.tenantId || detail.counterparty_id !== target.counterpartyId) {
    throw new Error("关联申请已不可见或归属不一致，已停止返回；请重新选择当前客商的申请。");
  }
  return detail;
}
