import type { ModelDecisionHandoff } from "./modelDecisionHandoff";

export default function ModelDecisionHandoffPanel({ source, error, busy, onRetry, onReturn }: {
  source: ModelDecisionHandoff; error: string; busy: boolean; onRetry: () => void; onReturn?: () => void;
}) {
  return <section className="sandbox-readiness" aria-label="模型实验室请求来源">
    <h3>来自模型实验室 · {source.counterpartyId}</h3>
    {error ? <>
      <p role="alert">{error}</p>
      <button type="button" disabled={busy} onClick={onRetry}>重新读取目录并核对原分析</button>
      <p>重试保留原分析的固定版本，不自动换用最新版本；版本确已不可用时，请返回重新分析。</p>
    </> : <p>已带入分析时的客商和模型、管线、规则版本；本入口只准备请求，不自动执行决策。下方字段可继续修改，以当前请求预览为准。</p>}
    {onReturn ? <><button type="button" disabled={busy} onClick={onReturn}>返回原客商和模型重新分析</button><p>返回会离开当前请求编辑，请先保存需要的请求 JSON；只带入客商和模型选择，不复制决策结论或创建申请。</p></> : <p>如需重新分析，请由具备客商、模型、评级及指标数据查看权限的人员在模型实验室重新选择。</p>}
    <p>本请求重新读取当前客商资料及来源策略，不携带原分析结果或旧输入快照。请先预检，再执行；执行成功后可按权限发起授信申请，模型建议不等于批准额度。</p>
  </section>;
}
