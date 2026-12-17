import type { ReleaseReadiness } from "./types";

import { evidenceRemediation } from "./releaseEvidenceRemediation";

export function ReleaseWorkspaceEvidence({ evidence }: { evidence: NonNullable<ReleaseReadiness["workspace_observation"]> }) {
  return <section className={`release-postgres-evidence release-workspace-evidence ${evidence.status}`} aria-label="工作区观察证据与恢复说明">
    <header><h3>工作区实际观察证据</h3><strong>{evidence.status === "passed" ? "当前观察条件检查通过" : "当前工作区证据已阻断"}</strong></header>
    <p>原报告记录生成时的结论。实际观察可能更早过期，因此原报告显示 ready 时，当前门禁仍可能阻断。</p>
    {evidence.status === "blocked" && evidenceRemediation("workspace", evidence.reason_codes).map(([title, action]) =>
      <article key={title}><strong>{title}</strong><p>{action}</p></article>
    )}
    <dl><div><dt>实际观察时间</dt><dd>{evidence.observed_at ?? "未提供可安全展示的观察时间，不能推断验收已执行"}</dd></div>
      <div><dt>本次检查时间</dt><dd>{evidence.evaluated_at}</dd></div></dl>
    <small>仅核对报告内的观察条件；原始签名、租户、批次、目标版本及独立批准仍由发布流程验证。本面板不授予发布权限。</small>
  </section>;
}
