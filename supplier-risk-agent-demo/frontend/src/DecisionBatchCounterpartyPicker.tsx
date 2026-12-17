import { useEffect, useRef, useState } from "react";

import { api } from "./api";
import type { CounterpartyPage, DecisionSandboxPackage } from "./types";

export type BatchCounterparty = {
  id: string;
  name: string;
  counterparty_type: "supplier" | "customer";
  current_rating?: string | null;
  source_type?: string;
};

export const MAX_BATCH_COUNTERPARTIES = 100;

// Keep selection order stable across searches/pages: it determines request_id suffixes.
export function addBatchCounterparties(selected: BatchCounterparty[], incoming: BatchCounterparty[]): BatchCounterparty[] {
  const unique = new Map(selected.map((item) => [item.id, item]));
  for (const item of incoming) {
    if (unique.size >= MAX_BATCH_COUNTERPARTIES) break;
    if (!unique.has(item.id)) unique.set(item.id, item);
  }
  return [...unique.values()];
}

type Props = {
  samples: DecisionSandboxPackage["samples"];
  selected: BatchCounterparty[];
  onChange: (selected: BatchCounterparty[]) => void;
  disabled: boolean;
  initialMode?: "sample" | "tenant";
};

const PAGE_SIZE = 20;

export default function DecisionBatchCounterpartyPicker({ samples, selected, onChange, disabled, initialMode = "sample" }: Props) {
  const [mode, setMode] = useState<"sample" | "tenant">(initialMode);
  const [query, setQuery] = useState("");
  const [filters, setFilters] = useState<{q: string; counterparty_type: "" | "supplier" | "customer"; offset: number}>({q:"",counterparty_type:"",offset:0});
  const [page, setPage] = useState<{key: string; data: CounterpartyPage} | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const requestSequence = useRef(0);
  const pageKey = JSON.stringify(filters);

  useEffect(() => {
    const sequence = ++requestSequence.current;
    if (mode !== "tenant") { setLoading(false); setPage(null); setError(""); return; }
    setLoading(true); setError(""); setPage(null);
    void api.counterpartyPage({q:filters.q || undefined,counterparty_type:filters.counterparty_type || undefined,status:"active",limit:PAGE_SIZE,offset:filters.offset})
      .then((data) => { if (requestSequence.current === sequence) setPage({key:pageKey,data}); })
      .catch((cause: unknown) => { if (requestSequence.current === sequence) setError(cause instanceof Error ? cause.message : "租户客商加载失败"); })
      .finally(() => { if (requestSequence.current === sequence) setLoading(false); });
    return () => { requestSequence.current += 1; };
  }, [mode, pageKey, refresh]); // eslint-disable-line react-hooks/exhaustive-deps

  const currentPage = page?.key === pageKey ? page.data : null;
  const rows: BatchCounterparty[] = mode === "sample"
    ? samples.map((sample) => ({...sample,id:sample.counterparty_id}))
    : currentPage?.items ?? [];
  const selectedIds = new Set(selected.map((item) => item.id));
  const atLimit = selected.length >= MAX_BATCH_COUNTERPARTIES;
  const additions = rows.filter((row) => !selectedIds.has(row.id));

  function toggle(row: BatchCounterparty) {
    onChange(selectedIds.has(row.id) ? selected.filter((item) => item.id !== row.id) : addBatchCounterparties(selected,[row]));
  }

  function sourceLabel(row: BatchCounterparty) {
    if (mode === "sample") return "";
    if (row.source_type === "batch_import") return " · 批量导入";
    if (row.source_type === "manual") return " · 手工维护";
    if (row.source_type === "demo_seed" || samples.some((sample) => sample.counterparty_id === row.id)) return " · 演示初始化";
    return "";
  }

  return <section className="sandbox-counterparty-picker" aria-label="批量客商选择">
    <div className="sandbox-picker-toolbar">
      <label><span>客商来源</span><select disabled={disabled} value={mode} onChange={(event) => {
        setMode(event.target.value as "sample" | "tenant"); onChange([]);
      }}><option value="sample">内置演示样本</option><option value="tenant">当前租户客商</option></select></label>
      <p>切换来源会清空已选；搜索与翻页保留已选，最多100户。</p>
    </div>
    {mode === "tenant" && <>
      <form className="sandbox-picker-toolbar" onSubmit={(event) => { event.preventDefault(); setFilters((current) => ({...current,q:query.trim(),offset:0})); setRefresh((current) => current+1); }}>
        <label className="sandbox-picker-query"><span>搜索租户客商</span><input disabled={disabled} value={query} maxLength={255} placeholder="企业名称、客商编号或信用代码" onChange={(event) => setQuery(event.target.value)} /></label>
        <label><span>客商类型筛选</span><select disabled={disabled} value={filters.counterparty_type} onChange={(event) => setFilters((current) => ({...current,counterparty_type:event.target.value as typeof current.counterparty_type,offset:0}))}><option value="">全部类型</option><option value="supplier">供应商</option><option value="customer">客户</option></select></label>
        <button type="submit" disabled={disabled}>搜索</button>
      </form>
      <p className="sandbox-picker-help">只列出当前租户未归档客商，包括已提交导入和手工维护记录。选择只生成请求草稿，不导入数据、不执行模型；预检及执行会重新读取客商画像与来源证据。</p>
      {loading && <p role="status">正在加载租户客商…</p>}
      {error && <p role="alert">{error}。未使用演示样本代替租户数据。<button type="button" disabled={disabled} onClick={() => setRefresh((current) => current+1)}>重试加载客商</button></p>}
      {!loading && !error && currentPage && !rows.length && <p role="status">没有符合条件的未归档客商。可调整搜索，或在客商中心完成创建/导入后重新搜索。</p>}
    </>}
    <div className="sandbox-sample-list">
      {rows.map((row) => <label key={row.id} className={selectedIds.has(row.id) ? "selected" : ""}>
        <input type="checkbox" disabled={disabled || (atLimit && !selectedIds.has(row.id))} checked={selectedIds.has(row.id)} onChange={() => toggle(row)} />
        <span><strong title={row.name}>{row.name}</strong><small title={row.id}>{row.id} · {row.counterparty_type === "supplier" ? "供应商" : "客户"}{sourceLabel(row)}</small></span>
        <b>{row.current_rating ?? "未评"}</b>
      </label>)}
    </div>
    <div className="sandbox-picker-toolbar">
      <button type="button" disabled={disabled || atLimit || !additions.length} onClick={() => onChange(addBatchCounterparties(selected,rows))}>添加本页客商{additions.length > MAX_BATCH_COUNTERPARTIES-selected.length ? "（至100户）" : ""}</button>
      {mode === "tenant" && currentPage && <nav aria-label="租户客商分页">
        <button type="button" disabled={disabled || loading || !filters.offset} onClick={() => setFilters((current) => ({...current,offset:Math.max(0,current.offset-PAGE_SIZE)}))}>上一页客商</button>
        <span>第{Math.floor(filters.offset/PAGE_SIZE)+1}页 · 共{currentPage.total}户</span>
        <button type="button" disabled={disabled || loading || filters.offset+PAGE_SIZE >= currentPage.total} onClick={() => setFilters((current) => ({...current,offset:current.offset+PAGE_SIZE}))}>下一页客商</button>
      </nav>}
    </div>
    <div className="sandbox-picker-selection" aria-label="已选批量客商">
      <div className="sandbox-picker-toolbar"><strong>已选{selected.length}/100户</strong><button type="button" disabled={disabled || !selected.length} onClick={() => onChange([])}>清空已选客商</button></div>
      {atLimit && <p role="status">已达100户上限，请移除部分客商后再添加。</p>}
      {selected.length > 0 ? <ul>{selected.map((row,index) => <li key={row.id}><span><strong>{index+1}. {row.name}</strong><small>{row.id}</small></span><button type="button" disabled={disabled} aria-label={`移除已选客商 ${row.name}`} onClick={() => onChange(selected.filter((item) => item.id !== row.id))}>移除</button></li>)}</ul> : <p>尚未选择客商。</p>}
    </div>
  </section>;
}
