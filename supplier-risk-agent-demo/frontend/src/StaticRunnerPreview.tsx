import { useEffect, useRef, useState, type FormEvent } from "react";
import { staticRunnerHandoffMarkdown, type PreparationTarget } from "./evidencePreparationGuide";
import { downloadText } from "./downloadText";
import { staticRunnerPreview, type MatchedStaticRunnerPreview } from "./staticRunnerReport";

const messages = {
  scope: "请完整填写获批范围，执行编号格式为 gha-运行编号-尝试次数，提交需为 40 位小写十六进制。",
  invalid: "无法读取静态报告。请选择工作流导出的 runner-static-check.json，大小不超过 256 KiB。",
  unbound: "报告缺少有效范围摘要，不能归入本批。请查看对应受控运行日志。",
  mismatch: "报告与预期目标、租户、批次、执行编号或提交不符，未采用其待办。",
  unavailable: "此浏览器无法核对摘要，请使用 HTTPS 页面或命令行实施简报。",
} as const;

export function StaticRunnerPreview({ target, onMatch }: {
  target: PreparationTarget;
  onMatch: (report: MatchedStaticRunnerPreview | null) => void;
}) {
  const [result, setResult] = useState<Awaited<ReturnType<typeof staticRunnerPreview>> | null>(null);
  const request = useRef(0);
  useEffect(() => () => { request.current++; }, []);
  function clear() {
    request.current++;
    setResult(null);
    onMatch(null);
  }
  async function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    clear();
    const id = request.current;
    const values = new FormData(event.currentTarget);
    const file = values.get("report");
    let next: Awaited<ReturnType<typeof staticRunnerPreview>> = { status: "invalid" };
    try {
      if (file instanceof File && file.size > 0 && file.size <= 256 * 1024) {
        next = await staticRunnerPreview(await file.text(), {
          target, tenant: String(values.get("tenant")), batch: String(values.get("batch")),
          execution: String(values.get("execution")), commit: String(values.get("commit")),
        });
      }
    } catch { /* Unreadable file or browser digest failure. */ }
    if (id === request.current) {
      setResult(next);
      onMatch(next.status === "matched" ? next : null);
    }
  }
  return <details className="release-evidence-runner-guide">
    <summary>本地查看静态预检待办</summary>
    <p>从独立批准记录填写预期范围。文件只在浏览器内读取；范围匹配不代表来源、依赖验收或发布已通过。</p>
    <form onSubmit={event => void preview(event)} onChange={clear}>
      <label>获批租户<input name="tenant" required maxLength={128} /></label>
      <label>获批发布批次<input name="batch" required maxLength={128} /></label>
      <label>静态检查执行编号<input name="execution" required maxLength={48} placeholder="gha-123-1" /></label>
      <label>获批提交<input name="commit" required maxLength={40} /></label>
      <label>静态预检 JSON<input name="report" type="file" accept=".json,application/json" required /></label>
      <button type="submit">核对范围并查看待办</button>
    </form>
    {result && <div role="status">
      {result.status === "matched" ? <>
        <p>报告范围匹配；请在受控运行确认其来源。</p>
        {result.counts.length ? <ul>{result.counts.map(row => <li key={row.label}>{row.label}：{row.count} 项 · {row.owner}</li>)}</ul> : <p>报告未列必需阻断项。</p>}
        {result.actions.length > 0 && <>
          <p><strong>阻断处理清单</strong></p>
          <ul>{result.actions.map(row => <li key={row.label}>
            <strong>{row.label}：{row.count} 项</strong> · {row.owner}。{row.action}
          </li>)}</ul>
        </>}
        {result.pendingBackup && <p>备份授权仍待确认；先批准独立空恢复目标和执行窗口。</p>}
      </> : <p>{messages[result.status]}</p>}
    </div>}
    {result?.status === "matched" && <button type="button" onClick={() => downloadText(
      `customer-static-check-${result.target}-${result.execution}.md`,
      staticRunnerHandoffMarkdown(result), "text/markdown;charset=utf-8",
    )}>单独导出静态预检待办</button>}
  </details>;
}
