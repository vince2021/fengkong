import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { currentDocumentGate, diagnoseDocumentGate, documentGateInScope, documentGateReference, DocumentStageGate, type ApprovalDocumentGateState } from "./ApprovalDocumentGate";
import type { DocumentChecklist } from "./types";
const caseItem={case_id:"CASE-A",counterparty_id:"PARTY-A",current_stage:"document_upload",row_version:3};
function complete():DocumentChecklist {
  return {template_key:"general",items:[],review_checks:[],type_equivalents:{},summary:{total_count:14,required_count:9,uploaded_count:2,verified_count:2,pending_count:0,missing_required_count:7,exception_count:0},approval_gate:{tenant_id:"TENANT",...caseItem,stage:caseItem.current_stage,ready:true,missing:[],pending:[],exceptions:[],required_missing:[],object_integrity_checked:false,authorization_granted:false}};
}
describe("server-owned approval document preview",()=>{
  it("invalidates passed evidence synchronously when request scope changes",()=>{
    const state:ApprovalDocumentGateState={status:"loaded",scope:"current",checklist:complete()};
    expect(currentDocumentGate(state,"current")).toBe(state);
    expect(currentDocumentGate(state,"new-case-or-identity-or-version")).toEqual({status:"loading"});
    expect(currentDocumentGate(null,"initial")).toEqual({status:"loading"});
  });
  it("fails closed for missing evidence or mismatched case, party, stage or version",()=>{
    const source=complete();
    for(const patch of [{case_id:"OTHER"},{counterparty_id:"OTHER"},{stage:"supplement"},{row_version:4}]) {
      const changed={...source,approval_gate:{...source.approval_gate!,...patch}};
      expect(documentGateInScope(caseItem,changed)).toBe(false);
      expect(diagnoseDocumentGate(caseItem,changed).ready).toBe(false);
    }
    expect(diagnoseDocumentGate(caseItem,{...source,approval_gate:undefined}).ready).toBe(false);
  });
  it("uses server metadata rather than inferring approval from catalog completion",()=>{
    const source=complete();expect(diagnoseDocumentGate(caseItem,source).ready).toBe(true);
    source.approval_gate={...source.approval_gate!,ready:false,required_missing:["营业执照"],pending:["营业执照"]};
    expect(diagnoseDocumentGate(caseItem,source)).toMatchObject({ready:false,pending:["营业执照"]});
    source.approval_gate.ready=true;
    expect(diagnoseDocumentGate(caseItem,source).ready).toBe(false);
  });
  it("keeps failure explicit and provides retry without old ready text",()=>{
    for(const status of ["loading","failed"] as const) {
      const html=renderToStaticMarkup(createElement(DocumentStageGate,{state:{status},checklist:null,diagnosis:diagnoseDocumentGate(caseItem,complete()),disabled:false,ownerLabel:"客户经理",onOpen:()=>{},onRetry:()=>{}}));
      expect(html).not.toContain("资料核验门禁已通过");expect(html).not.toContain("资料条件已满足");
      if(status==="failed")expect(html).toContain("重试读取资料门禁");
    }
  });
  it("explains metadata preview, catalog differences and later independent gates",()=>{
    const checklist=complete();const html=renderToStaticMarkup(createElement(DocumentStageGate,{state:{status:"loaded",checklist},checklist,diagnosis:diagnoseDocumentGate(caseItem,checklist),disabled:false,ownerLabel:"客户经理",onOpen:()=>{},onRetry:()=>{}}));
    expect(html).toContain("数量可能不同");expect(html).toContain("不代表模型输入就绪或授信获批");expect(html).toContain("未检查存储对象完整性");
  });
});

it("rejects a snapshot from another case or stage and keeps historical row version", () => {
  const snapshot = { stage: "document_upload", case_id: "CASE-A", case_row_version: 2, snapshot_hash: "b".repeat(64),
    checked_at: "2026-11-01T09:30:00Z", verified_documents: [] };
  expect(documentGateReference("CASE-B", "document_upload", snapshot)).toBeNull();
  expect(documentGateReference("CASE-A", "supplement", snapshot)).toBeNull();
  expect(documentGateReference("CASE-A", "document_upload", { ...snapshot, snapshot_hash: "" })).toBeNull();
  expect(documentGateReference("CASE-A", "document_upload", snapshot)).toMatchObject({
    case_id: "CASE-A", stage: "document_upload", case_row_version: 2, snapshot_hash: snapshot.snapshot_hash,
  });
});
