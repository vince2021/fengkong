import type { ReleaseReadiness } from "./types";

import { evidenceRemediation, postgresScenarioDeficits } from "./releaseEvidenceRemediation";

export function ReleasePostgresEvidence({ evidence }: { evidence: NonNullable<ReleaseReadiness["postgres_execution"]> }) {
  const execution = evidence.execution;
  const missing = postgresScenarioDeficits(evidence);
  return <section className={`release-postgres-evidence ${evidence.status}`} aria-label="PostgreSQL 执行证据与修复说明">
    <header><h3>PostgreSQL 实际执行证据</h3><strong>{evidence.status === "passed" ? "执行上下文检查通过" : "发布条件未满足"}</strong></header>
    <p>这里只复核报告内的执行条件。原始签名封套、受控环境预检与独立批准仍须由发布流程验证。</p>
    {evidence.status === "blocked" && evidenceRemediation("postgres", evidence.reason_codes).map(([title, action]) =>
      <article key={title}><strong>{title}</strong><p>{action}</p></article>
    )}
    {missing.length > 0 && <details open>
      <summary>缺少的 PostgreSQL 验收场景（{missing.length} 项）</summary>
      <ul>{missing.map(({ scenario, label, count }) =>
        <li key={scenario}>{label}<code>{scenario}</code>（{count}）</li>
      )}</ul>
    </details>}
    {execution ? <dl>
      <div><dt>实际开始</dt><dd>{execution.started_at}</dd></div><div><dt>实际结束</dt><dd>{execution.completed_at}</dd></div>
      <div><dt>源码状态</dt><dd>{execution.tracked_inputs_clean === true ? "干净提交" : execution.tracked_inputs_clean === false ? "有未提交或未跟踪输入" : "未能观测"}</dd></div>
      <div><dt>输入文件</dt><dd>{execution.file_count} 项</dd></div>
      <div><dt>执行标识</dt><dd>{execution.run_id}</dd></div><div><dt>观测提交</dt><dd>{execution.observed_commit_sha ?? "未能观测"}</dd></div>
      <div className="release-postgres-hash"><dt>源码摘要</dt><dd>{execution.source_tree_hash}</dd></div>
    </dl> : <p>报告未提供可安全展示的完整执行上下文，不能推断执行时间或源码状态。</p>}
    <small>本次检查时间：{evidence.evaluated_at} · 本面板不授予发布权限</small>
  </section>;
}
