import { useRef, useState, type FormEvent } from "react";
import type { PreparationTarget } from "./evidencePreparationGuide";
import { checkRunnerDraft, runnerDraftHandoff } from "./checkRunnerDraft";
import { downloadText } from "./downloadText";

const maxBytes = 64 * 1024;
export function RunnerDraftCheck({target, includeBackup}: {target: PreparationTarget; includeBackup: boolean}) {
  const [result, setResult] = useState<ReturnType<typeof checkRunnerDraft> | null>(null);
  const generation = useRef(0);
  function clear() {
    generation.current++;
    setResult(null);
  }
  async function check(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    clear();
    const current = generation.current;
    const form = new FormData(event.currentTarget);
    const kinds = ["runner", "oidc", ...(includeBackup ? ["backup"] : [])] as const;
    const files = await Promise.all(kinds.map(async name => {
      const file = form.get(name);
      if (!(file instanceof File) || !file.size || file.size > maxBytes) return [name, undefined] as const;
      try { return [name, await file.text()] as const; } catch { return [name, undefined] as const; }
    }));
    if (current === generation.current) setResult(checkRunnerDraft(Object.fromEntries(files), target, includeBackup, String(form.get("workspaceUrl") ?? "")));
  }
  return <details className="release-evidence-runner-guide">
    <summary>本地核对配置草稿</summary>
    <p>仅检查文件之间的明显差异。每份 JSON 不超过 64 KiB，内容不上传、不保存，也不会作为验收证据。实际路径、凭据、连接和授权由受控工作流核验。</p>
    <form onSubmit={event => void check(event)} onChange={clear}>
      <label>Runner 主配置<input type="file" name="runner" accept=".json,application/json" required /></label>
      <label>OIDC 浏览器配置<input type="file" name="oidc" accept=".json,application/json" /></label>
      {includeBackup && <label>备份恢复配置<input type="file" name="backup" accept=".json,application/json" /></label>}
      <label>工作区 API 地址（可选，仅本地核对）
        <input name="workspaceUrl" type="text" inputMode="url" maxLength={2048} placeholder="https://workspace.example/api/v1" />
      </label>
      <button type="submit">核对配置草稿</button>
    </form>
    {result && <>
      <div role="status">
        <p>{result.issues.length ? "发现需修正的配置项：" : "本地一致性检查未发现已检查项的冲突。仍须运行受控预检。"}</p>
        {result.issues.length > 0 && <ul>{result.issues.map(issue => <li key={issue}>{issue}</li>)}</ul>}
        {result.skipped.length > 0 && <>
          <p>本次未核对：</p>
          <ul>{result.skipped.map(item => <li key={item}>{item}</li>)}</ul>
        </>}
      </div>
      <button type="button" onClick={() => downloadText(`customer-runner-draft-notes-${target}.md`,
        runnerDraftHandoff(target, includeBackup, result), "text/markdown;charset=utf-8")}>
        下载草稿核对记录
      </button>
    </>}
  </details>;
}
