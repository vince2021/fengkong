import { useEffect, useRef, useState } from "react";
import { api } from "./api";

type Origin = { input_hash: string; assets_hash: string; result_hash: string; evidence_hash: string };

export default function ApprovalDecisionReference({ caseId, origin }: { caseId: string; origin: Origin }) {
  const activeRequest = useRef<AbortController | null>(null);
  const [state, setState] = useState<"idle" | "loading" | "verified" | "unavailable" | "mismatch">("idle");
  useEffect(() => () => activeRequest.current?.abort(), []);

  async function verify() {
    activeRequest.current?.abort();
    const controller = new AbortController();
    activeRequest.current = controller;
    setState("loading");
    try {
      const result = await api.verifyApprovalDecisionOrigin(caseId, controller.signal);
      if (!controller.signal.aborted) setState(result.status);
    } catch {
      if (!controller.signal.aborted) setState("unavailable");
    }
  }

  return <section className="approval-decision-reference" aria-label="来源决策核对">
    <button type="button" disabled={state === "loading"} onClick={() => void verify()}>
      {state === "loading" ? "正在核对…" : state === "idle" ? "核对来源决策" : "重新核对来源决策"}
    </button>
    <div role="status">
      {state === "verified" && "已核对：请求编号、追踪编号、版本、准入结论及四项摘要与本申请的冻结引用一致。"}
      {state === "mismatch" && "存档决策与本申请的冻结引用不一致，请交由复核人员处理。"}
      {state === "unavailable" && "暂时无法读取来源决策，请检查权限或稍后重试。"}
    </div>
    {state === "verified" && <dl>
      <dt>输入摘要</dt><dd>{origin.input_hash}</dd>
      <dt>资产摘要</dt><dd>{origin.assets_hash}</dd>
      <dt>结果摘要</dt><dd>{origin.result_hash}</dd>
      <dt>整体证据摘要</dt><dd>{origin.evidence_hash}</dd>
    </dl>}
  </section>;
}
