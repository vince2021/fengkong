import type { DecisionJobProgress } from "./types";

export default function DecisionBatchProgressPanel({ progress, loading, error }: { progress: DecisionJobProgress | null; loading: boolean; error: string }) {
  if (loading) return <p role="status">正在读取原任务的持久化条目日志…</p>;
  if (error) return <p role="alert" className="sandbox-evidence-error">{error}</p>;
  if (!progress) return null;
  if (!progress.journal_available) return <p>原任务没有可用的逐项日志，可能为历史任务。不能据此认定尚未执行，也不会补造历史条目。</p>;
  return <div>
    <p><strong>已保存结算记录 {progress.settled_count} / {progress.total_count}</strong> · {progress.job_status === "running" ? "任务仍在执行中或等待运维核对，尚无批次完成结论" : "本次读取的条目状态"}</p>
    {progress.items.map(item => <article key={item.item_index}>
      <p><strong>第{item.item_index + 1}笔 · {item.request_id}</strong></p>
      <p>{item.status === "pending" ? "尚无结算记录" : item.status === "succeeded" ? `成功 · ${item.result.rating ?? "未提供评级"} · ${item.result.total_score == null ? "未提供评分" : Number(item.result.total_score).toLocaleString("zh-CN", {maximumFractionDigits: 1})} 分` : `失败 · ${item.failure.code ?? "未提供错误码"} · ${item.failure.message ?? "未提供诊断"}`}</p>
      {item.input_capture && <p>{({ready: "排队时已固定输入与质量证据", blocked: "排队时已记录输入或质量阻断；补齐后需明确准备新任务", reused_execution: "关联排队前的原执行证据，本批次不重算", legacy_unavailable: "原任务没有排队输入快照"})[item.input_capture.mode]}</p>}
      {item.input_capture?.snapshot_hash && <details><summary>查看输入快照摘要</summary><code>{item.input_capture.snapshot_hash}</code></details>}
      {item.outcome_hash && <details><summary>查看条目证据摘要</summary><code>{item.outcome_hash}</code></details>}
    </article>)}
    {progress.limitations.map(text => <p key={text}>{text}</p>)}
  </div>;
}
