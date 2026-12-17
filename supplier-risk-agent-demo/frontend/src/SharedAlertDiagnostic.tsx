import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { FacilityAlert } from "./types";

type Result = Awaited<ReturnType<typeof api.sharedRiskEventAlerts>>;
type State = { status: "idle" | "loading" | "error" } | { status: "done"; result: Result; page: number };

export function SharedAlertDiagnosticView({ state, alerts, onCheck, onNext }: { state: State; alerts: FacilityAlert[]; onCheck: () => void; onNext: () => void }) {
  return <section className="panel shared-alert-diagnostic">
    <div className="post-section-head"><div><h2>历史预警关联核查</h2><small>当前租户可见数据 · 实时查询 · 只读</small></div>
      <button className="secondary" disabled={state.status === "loading"} onClick={onCheck}>{state.status === "loading" ? "检查中…" : "检查关联"}</button>
    </div>
    {state.status === "idle" && <p>尚未检查</p>}
    {state.status === "error" && <p role="alert">检查失败，请确认权限和服务状态后重试。</p>}
    {state.status === "done" && <div aria-live="polite">
      {state.result.items.length === 0 ? <p>{state.page === 1 ? "当前可见范围内未发现共享关联，不能代表全部历史数据已核验。" : "本页暂无结果，数据可能在查询期间发生变化。"}</p> : <>
        <p>第 {state.page} 页 · {state.result.items.length} 组疑似共享关联，需人工核实原因及处置影响。</p>
        <ul>{state.result.items.map((item) => <li key={item.alert_id}>
          <strong>{alerts.find((alert) => alert.id === item.alert_id)?.title ?? "历史预警"}</strong>
          <span>{item.event_count} 条事件 · 预警 ID：{item.alert_id}</span>
        </li>)}</ul>
      </>}
      {state.result.truncated && state.result.next_cursor && <button className="secondary" onClick={onNext}>下一页</button>}
      <p>翻页期间数据可能变化，完整复核应使用受控快照。</p>
    </div>}
  </section>;
}

export default function SharedAlertDiagnostic({ alerts }: { alerts: FacilityAlert[] }) {
  const [state, setState] = useState<State>({ status: "idle" });
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  async function check(after?: string, page = 1) {
    setState({ status: "loading" });
    try {
      const result = await api.sharedRiskEventAlerts(after);
      if (mounted.current) setState({ status: "done", result, page });
    } catch {
      if (mounted.current) setState({ status: "error" });
    }
  }
  return <SharedAlertDiagnosticView state={state} alerts={alerts} onCheck={() => void check()} onNext={() => {
    if (state.status === "done" && state.result.next_cursor) void check(state.result.next_cursor, state.page + 1);
  }} />;
}
