import { describe, expect, it } from "vitest";
import { validateDocumentApprovalReturn, type DocumentApprovalTarget } from "./documentApprovalTarget";
import type { ApprovalCase, Principal } from "./types";

function fixture(){
 const target:DocumentApprovalTarget={tenantId:"tenant-a",subject:"subject-a",counterpartyId:"cp-a",caseId:"case-a"};
 const user:Principal={tenant_id:"tenant-a",subject:"subject-a",name:"合成身份",roles:["auditor"],permissions:["approvals:view"],client_id:"console",counterparty_id:null};
 const detail:ApprovalCase={tenant_id:"tenant-a",case_id:"case-a",counterparty_id:"cp-a",counterparty_name:"合成客商",application_type:"new_credit",source_facility_id:null,current_stage:"document_upload",status:"处理中",completed_stages:["registration"],data:{},timeline:[],row_version:2,stage_started_at:null,stage_due_at:null,assigned_to:null,assigned_to_name:null,assigned_at:null,assignment_expires_at:null,sla_status:"正常",remaining_seconds:null,created_at:null,updated_at:null};
 return {target,user,detail,rows:[{...detail}]};
}

describe("return from documents to the exact visible approval",()=>{
 it("accepts a read-only viewer without needing approval action permissions and preserves inputs",()=>{
  const {target,user,detail,rows}=fixture();const before=JSON.stringify({target,user,detail,rows});
  expect(validateDocumentApprovalReturn(target,user,detail,rows)).toBe(detail);
  expect(JSON.stringify({target,user,detail,rows})).toBe(before);
 });
 it.each(["tenant","subject","permission"])("rejects changed authorization: %s",change=>{
  const {target,user,detail,rows}=fixture();if(change==="tenant")user.tenant_id="tenant-b";if(change==="subject")user.subject="other";if(change==="permission")user.permissions=[];
  expect(()=>validateDocumentApprovalReturn(target,user,detail,rows)).toThrow(/身份或申请查看权限已变化/);
 });
 it.each(["missing","list_tenant","list_party","detail_id","detail_tenant","detail_party","missing_tenant"])("does not select another or unverified case: %s",change=>{
  const {target,user,detail,rows}=fixture();if(change==="missing")rows.length=0;if(change==="list_tenant")rows[0].tenant_id="tenant-b";if(change==="list_party")rows[0].counterparty_id="cp-b";if(change==="detail_id")detail.case_id="case-b";if(change==="detail_tenant")detail.tenant_id="tenant-b";if(change==="detail_party")detail.counterparty_id="cp-b";if(change==="missing_tenant")delete detail.tenant_id;
  expect(()=>validateDocumentApprovalReturn(target,user,detail,rows)).toThrow(/归属不一致/);
 });
 it("allows viewing a completed case and admin wildcard without asserting readiness",()=>{
  const {target,user,detail,rows}=fixture();user.permissions=["*"];detail.status="已完成";
  expect(validateDocumentApprovalReturn(target,user,detail,rows).status).toBe("已完成");
 });
});
