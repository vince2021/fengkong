import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DecisionBatchPanel from "./DecisionBatchPanel";
import type { CounterpartyImportDecisionDraft, DecisionContract, DecisionSandboxPackage } from "./types";

function render(empty = false, canExecute = true, initialImportDraft?: CounterpartyImportDecisionDraft) {
  const contract = {
    models: empty ? [] : [{ key:"general", name:"通用评分卡", active_version:"MODEL-v2", versions:[{version:"MODEL-v2",pipeline_code:"PIPELINE-A"}] }],
    pipelines: empty ? [] : [{code:"PIPELINE-A",name:"企业决策管线",version:"tenant-v2",is_active:true}],
    input_quality_policy:{ default_mode:"observe", scenario_modes:{payment_term:"required"},policy_version:3 },
  } as unknown as DecisionContract;
  const sandbox = {samples:[{counterparty_id:"CP-001",name:"合成测试企业",counterparty_type:"supplier",input:{}}]} as DecisionSandboxPackage;
  return renderToStaticMarkup(createElement(DecisionBatchPanel, {
    contract,sandbox,canExecute,onNotice:()=>{},onPrepareRecovery:async()=>{},initialImportDraft,
  }));
}

describe("configurable batch request builder", () => {
  it("exposes all four scenarios and preserves tenant version strings", () => {
    const html = render();
    for (const text of ["批量业务场景", "供应商准入", "企业评级", "授信额度", "账期决策", "批量模型版本", "MODEL-v2", "tenant-v2", "统一导入批次 ID", "不能放宽平台门禁", "输入适配性请先预检"]) expect(html).toContain(text);
    expect(html).not.toContain("所选资产当前不可用");
  });
  it("disables actions for an empty asset catalog or a read-only identity", () => {
    const empty = render(true);
    expect(empty).toContain("所选资产当前不可用");
    expect(empty).toMatch(/disabled="">预检所选客商输入/);
    expect(empty).toMatch(/disabled="">创建并执行批量任务/);
    const readOnly = render(false,false);
    expect(readOnly).toMatch(/disabled="">预检所选客商输入/);
    expect(readOnly).toMatch(/disabled="">创建并执行批量任务/);
  });
  it("opens a committed import as an editable tenant draft with explicit strict evidence", () => {
    const html = render(false,true,{
      source_batch_id:"IMPORT-BATCH-001",source_import_key:"CUSTOMER-IMPORT",suggested_job_key:"IMPORT-DECISION-TEST",
      items:[{id:"IMPORTED-CP-001",name:"导入客户企业",counterparty_type:"customer",current_rating:null,source_type:"batch_import"}],
      total:1,excluded:[{counterparty_id:"ARCHIVED-CP",reason:"counterparty_archived"}],
    } as CounterpartyImportDecisionDraft);
    expect(html).toContain("来自导入批次 CUSTOMER-IMPORT");
    expect(html).toContain("导入客户企业"); expect(html).toContain("客商已归档");
    expect(html).toContain('value="tenant" selected=""');
    expect(html).toContain('value="enterprise_rating" selected=""');
    expect(html).toContain('value="IMPORT-BATCH-001"');
    expect(html).toContain('value="IMPORT-DECISION-TEST"');
    expect(html).not.toContain("合成测试企业</strong>");
  });
});
