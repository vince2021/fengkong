import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DecisionBatchEvidencePanel from "./DecisionBatchEvidencePanel";
import type { DecisionJobItemEvidence } from "./types";

function render(origin: DecisionJobItemEvidence["binding"]["execution_origin"]) {
  const evidence = {
    binding: { item_index: 0, job_key: "BATCH-171", request_id: "REQUEST-171", execution_origin: origin,
      limitations: ["仅核验存储内容，不等同于来源真实性验收"] },
    execution: {
      request_id: "REQUEST-171", decision: { total_score: 0, rating: "D", final_admission: "reject", suggested_limit: 0, suggested_payment_term_days: 0 },
      assets: { model: { key: "general", version: "frozen-v1" }, pipeline: { code: "PIPELINE-GENERAL", version: 1 } },
      trace: { input: {}, pipeline: { stages: [] } },
    },
  } as unknown as DecisionJobItemEvidence;
  return renderToStaticMarkup(createElement(DecisionBatchEvidencePanel, { evidence, onClose: () => {} }));
}

describe("batch item evidence view", () => {
  it("renders zero-valued conclusions, frozen versions, and explicit missing evidence", () => {
    const html = render("executed_from_batch_snapshot");
    for (const text of ["REQUEST-171", "只读查看", "0 / D", "拒绝", "frozen-v1", "PIPELINE-GENERAL", "未提供模型输入诊断", "不等同于授信审批通过"]) expect(html).toContain(text);
    expect(html).not.toContain("执行时输入质量已验证");
    expect(html).not.toContain("发起授信申请");
  });
  it("makes idempotent reuse distinct from execution using the new queue snapshot", () => {
    const html = render("reused_idempotent_execution");
    expect(html).toContain("首次执行的资产与策略");
    expect(html).toContain("本批次未重新计算此项");
    expect(html).toContain("仅核验存储内容，不等同于来源真实性验收");
    expect(html).toContain("关闭详情");
  });
});
