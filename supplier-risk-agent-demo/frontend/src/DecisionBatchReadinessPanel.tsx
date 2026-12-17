import DecisionInputReadinessPanel from "./DecisionInputReadinessPanel";
import DecisionRuleReadinessPanel from "./DecisionRuleReadinessPanel";
import DecisionScreeningReadinessPanel from "./DecisionScreeningReadinessPanel";
import DecisionSupplementChecklist from "./DecisionSupplementChecklist";
import ModelImportPreparationPanel from "./ModelImportPreparationPanel";
import type { DecisionBatchInputReadiness } from "./types";
import type { ModelImportDraft } from "./modelImportPreparation";

const labels = { ready: "输入就绪", ready_with_diagnostics: "可计算 · 存在诊断", blocked: "输入阻断", error: "无法预检" };

export default function DecisionBatchReadinessPanel({ report, onPrepareImport }: { report: DecisionBatchInputReadiness;onPrepareImport?:(draft:ModelImportDraft)=>void }) {
  return <section className="sandbox-batch-evidence" aria-label="整批只读输入预检">
    <header><h3>整批只读输入预检</h3><p>共{report.total_count}笔 · 可计算{report.ready_count} · 输入阻断{report.blocked_count} · 无法预检{report.error_count}</p></header>
    <p>可计算项中{report.diagnostic_count}笔存在降级或未验证来源。预检不运行模型评分、不创建任务；正式执行重新检查。</p>
    <DecisionSupplementChecklist items={report.items} tenant={report.tenant_id} keyLabel={report.job_key} />
    {report.items.map((item) => <details key={item.request_id} open={item.status === "blocked" || item.status === "error"}>
      <summary>第{item.index + 1}笔 · {item.counterparty_id ?? item.request_id} · {labels[item.status]}</summary>
      <p>请求 {item.request_id}</p>
      {item.error && <p role="status">{item.error.code} · {item.error.message}</p>}
      {item.report && <>
        {item.report.quality_gate.error && <p role="status">{item.report.quality_gate.error.code} · {item.report.quality_gate.error.message}</p>}
        <DecisionInputReadinessPanel readiness={item.report.readiness} qualityBlocked={!item.report.quality_gate.ready} />
        <ModelImportPreparationPanel report={item.report} onPrepareImport={onPrepareImport} />
        <DecisionRuleReadinessPanel readiness={item.report.rule_readiness} />
        {item.report.screening_readiness && <DecisionScreeningReadinessPanel evidence={item.report.screening_readiness} />}
      </>}
      <details><summary>查看逐笔预检证据</summary><pre className="sandbox-response-json">{JSON.stringify(item, null, 2)}</pre></details>
    </details>)}
    <details><summary>预检范围与限制</summary>{report.limitations.map((text) => <p key={text}>{text}</p>)}<code>{report.readiness_hash}</code></details>
  </section>;
}
