import oidcStarter from "../../docs/evidence-templates/customer-oidc-browser-config-v1.json";
import backupStarter from "../../docs/evidence-templates/customer-postgres-backup-config-v1.json";
import { useState } from "react";
import type { ReleaseReadiness } from "./types";
import { RunnerDraftCheck } from "./RunnerDraftCheck";
import { StaticRunnerPreview } from "./StaticRunnerPreview";
import type { MatchedStaticRunnerPreview } from "./staticRunnerReport";
import { customerRunnerStarter, evidencePreparation, matchedRunnerForPreparation, preparationBatchLabel, preparationDeliveryNotes, preparationGateLabel, preparationHandoffSteps, preparationIntakeActions, preparationIntakeNotice, preparationIntakeReference, preparationMarkdown, preparationOptionalBackup, preparationRunnerSteps, type PreparationTarget } from "./evidencePreparationGuide";
import { downloadText } from "./downloadText";

function downloadJson(name: string, value: object) {
  downloadText(name, JSON.stringify(value, null, 2) + "\n", "application/json;charset=utf-8");
}

export function ReleaseEvidencePreparation({readiness}:{readiness:ReleaseReadiness}) {
  const [target,setTarget]=useState<PreparationTarget>("pilot");
  const [pilotBackup, setPilotBackup] = useState(false);
  const [staticReport, setStaticReport] = useState<MatchedStaticRunnerPreview | null>(null);
  const includeBackup = target === "production" || pilotBackup;
  const exportableStaticReport = matchedRunnerForPreparation(readiness, target, staticReport);
  const rows=evidencePreparation(readiness,target).sort((a,b)=>Number(b.needsFollowup)-Number(a.needsFollowup));
  const intakeNotice = preparationIntakeNotice(readiness,target);
  const intakeActions = preparationIntakeActions(readiness, target, intakeNotice);
  const intakeReference = preparationIntakeReference(readiness, target);
  const optionalBackup = preparationOptionalBackup(readiness, target);
  function download() {
    downloadText(`customer-evidence-preparation-${target}.md`,
      preparationMarkdown(readiness, target, exportableStaticReport), "text/markdown;charset=utf-8");
  }
  return <details className="release-evidence-preparation"><summary>准备客户接入材料 · {rows.length ? `${rows.length} 项材料 · ${rows.filter(row=>row.needsFollowup).length} 项待补证` : "未取得验收规范"}</summary>
    <p>按当前验收规范列出准备工作。报告记录通过仍须发布复核；本清单不生成证据、不执行备份、不授予批准。</p>
    <label>材料准备目标<select aria-label="材料准备目标" value={target} onChange={event=>{setStaticReport(null);setPilotBackup(false);setTarget(event.target.value as PreparationTarget);}}><option value="pilot">试点</option><option value="production">生产</option></select></label>
    <p>原报告发布批次：{preparationBatchLabel(readiness)}</p>
    <p role="status">{preparationGateLabel(readiness,target)}</p>
    {(readiness.status === "stale" || rows.some(row => row.freshness_issue)) && <p>证据更新后重新生成就绪报告，执行本目标的预检及正式门禁；若交付材料已冻结，按本次有效证据重新复核、归档和签收。</p>}
    {intakeNotice && <p>{intakeNotice}</p>}
    {intakeActions.length > 0 && <div><h4>当前目标的摄取阻断</h4><ul>{intakeActions.map(action => <li key={action}>{action}</li>)}</ul></div>}
    {intakeReference && <p>本目标同批摄取清单 SHA-256（仅供查找原件）：<code>{intakeReference}</code></p>}
    <div className="release-evidence-runner-guide">
      <h4>客户依赖验收入口</h4>
      <ol>{preparationRunnerSteps(target).map(({ title, detail }) => <li key={title}><strong>{title}</strong><p>{detail}</p></li>)}</ol>
    </div>
    <details className="release-evidence-runner-guide">
      <summary>下载客户 Runner 配置起草模板</summary>
      <p>模板包含占位符，须在获批提交中补齐租户、批次、部署版本和实际路径，再在 Customer Evidence 运行静态检查。浏览器不读取客户设置或生成验收结果。</p>
      <p>示例采用内置 OIDC 浏览器和同源工作区适配器。多步登录、MFA 或联邦登录应按客户环境选用能覆盖同等范围的适配器。凭据只从受控存储注入。</p>
      {target === "pilot" ? <label><input type="checkbox" checked={pilotBackup} onChange={event => setPilotBackup(event.target.checked)} /> 试点范围包含备份恢复</label>
        : <p>生产模板必含备份恢复配置。下载模板不授予恢复授权。</p>}
      <ul>
        <li>
          <button type="button" onClick={() => downloadJson(`customer-evidence-runner-starter-${target}.json`,
            customerRunnerStarter(target, includeBackup))}>下载 Runner JSON 模板</button>
          <p>将获批文件的仓库路径配置为 <code>CUSTOMER_EVIDENCE_CONFIG_PATH</code>。</p>
        </li>
        <li>
          <button type="button" onClick={() => downloadJson("customer-oidc-browser-config-v1.json", oidcStarter)}>下载 OIDC 浏览器配置模板</button>
          <p>使用内置适配器时，将获批文件路径配置为 <code>CUSTOMER_OIDC_BROWSER_CONFIG_PATH</code>。填写平台及身份服务地址、主租户的两个角色和异租户对照角色；保留凭据变量名。</p>
        </li>
        {includeBackup && <li>
          <button type="button" onClick={() => downloadJson("customer-postgres-backup-config-v1.json", backupStarter)}>下载 PostgreSQL 备份恢复配置模板</button>
          <p>使用内置适配器时，将获批文件路径配置为 <code>CUSTOMER_POSTGRES_BACKUP_CONFIG_PATH</code>。核对源库、获批的独立空恢复目标及与 Runner 一致的迁移版本；连接串从密钥存储注入。执行恢复须另行授权。</p>
        </li>}
      </ul>
    </details>
    <RunnerDraftCheck key={`${target}:${includeBackup}`} target={target} includeBackup={includeBackup} />
    <StaticRunnerPreview key={target} target={target} onMatch={setStaticReport} />
    {staticReport?.target === target && <p role="status">{exportableStaticReport
      ? "静态预检待办将附在导出清单中，供交接使用。"
      : "所选静态报告与挂载报告的发布批次不同，不会纳入材料准备清单；可单独导出静态预检待办。"}</p>}
    <button type="button" disabled={!rows.length && !exportableStaticReport && !intakeActions.length} onClick={download}>导出材料准备清单</button>
    {!rows.length ? <p>未取得当前验收规范，不能推断待补项；请重新读取发布证据。</p> : rows.map((row,index)=><article key={`${row.key}-${index}`}><h4>{row.label}</h4><strong>{row.state}</strong><p>建议负责方：{row.owner}</p><p>{row.materials}</p>{row.remediation.length > 0 && <ul>{row.remediation.map(action=><li key={action}>{action}</li>)}</ul>}<small>{row.entry} · 验收封套 {row.artifact}</small></article>)}
    {optionalBackup && <article><h4>{optionalBackup.title}</h4><strong>{optionalBackup.status}</strong><p>{optionalBackup.action}</p></article>}
    <p>先确认提交、租户、批次、受控 runner 和公钥目录哈希。本机结果不能补作客户证据。</p>
    <h4>本批交付复核提示</h4>
    <ul>{preparationDeliveryNotes(readiness, target).map(note => <li key={note}>{note}</li>)}</ul>
    <h4>客户交接顺序</h4>
    <ol>{preparationHandoffSteps.map(step => <li key={step}>{step}</li>)}</ol>
  </details>;
}
