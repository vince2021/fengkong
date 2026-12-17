import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DecisionBatchProgressPanel from "./DecisionBatchProgressPanel";
import type { DecisionJobProgress } from "./types";

const progress = {
  schema_version: "decision-job-progress-v1", read_only: true, job_id: "JOB-494", job_status: "running",
  journal_available: true, total_count: 3, settled_count: 2,
  items: [
    {item_index: 0, request_id: "ITEM-1", status: "succeeded", result: {rating: "D", total_score: 0}, failure: {}, outcome_hash: "hash-1"},
    {item_index: 1, request_id: "ITEM-2", status: "failed", result: {}, failure: {code: "INPUT_INVALID", message: "缺少资料"}, outcome_hash: "hash-2"},
    {item_index: 2, request_id: "ITEM-3", status: "pending", result: {}, failure: {}, outcome_hash: null},
  ], limitations: ["running任务仍不可重跑或接管"],
} as DecisionJobProgress;
const render = (report: DecisionJobProgress | null, loading = false, error = "") => renderToStaticMarkup(createElement(DecisionBatchProgressPanel, {progress: report, loading, error}));
describe("durable batch item progress", () => {
  it("distinguishes durable outcomes from unconfirmed batch completion and preserves zero scores", () => {
    const html = render(progress);
    for (const text of ["2 / 3", "尚无批次完成结论", "D · 0 分", "INPUT_INVALID", "缺少资料", "尚无结算记录", "不可重跑或接管"]) expect(html).toContain(text);
    expect(html).not.toContain("全部成功");
  });
  it("formats stored floating-point scores without exposing calculation precision", () => {
    const report = {...progress, items: [{...progress.items[0], result: {rating: "D", total_score: 31.200000000000003}}]};
    const html = render(report);
    expect(html).toContain("D · 31.2 分");
    expect(html).not.toContain("31.200000000000003");
  });
  it("does not show old evidence during a read or after an error", () => {
    expect(render(progress, true)).not.toContain("ITEM-1");
    expect(render(progress, false, "完整性核对失败")).not.toContain("ITEM-1");
    expect(render(progress, false, "完整性核对失败")).toContain('role="alert"');
  });
  it("distinguishes frozen inputs, original blocks and previously executed requests", () => {
    const report = {...progress, items: progress.items.map((item, index) => ({...item, input_capture: {mode: (["ready", "blocked", "reused_execution"] as const)[index], snapshot_hash: "snapshot-hash"}}))};
    const html = render(report);
    for (const text of ["排队时已固定输入与质量证据", "排队时已记录输入或质量阻断", "本批次不重算", "查看输入快照摘要"]) expect(html).toContain(text);
    expect(html).not.toContain("原任务没有排队输入快照");
  });
  it("does not invent pending entries for a legacy job without a journal", () => {
    const html = render({...progress, journal_available: false, items: []});
    expect(html).toContain("不能据此认定尚未执行");
    expect(html).not.toContain("0 / 3");
  });
});
