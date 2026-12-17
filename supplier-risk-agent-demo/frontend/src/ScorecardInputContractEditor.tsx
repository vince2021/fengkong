import type { ScorecardIndicatorBinding, ScorecardInputContract } from "./types";

// Editing hint only: the backend validates the exact canonical mapping.
export function suggestedRawTarget(path: string): string | null {
  if (!path.split(".").every((part) => /^[A-Za-z_][A-Za-z0-9_]*$/.test(part) && !["__proto__", "prototype", "constructor"].includes(part))) return null;
  const [root, ...tail] = path.split(".");
  const reserved = new Set(["id", "tenant_id", "counterparty_id", "credit_code", "name", "counterparty_type", "industry", "cooperation_status", "is_key_counterparty", "requested_limit", "current_limit", "current_payment_term_days", "current_rating", "current_segment", "status", "source_type", "profile_hash", "row_version", "created_at", "updated_at", "archived_at", "archived_by", "archive_reason", "extensions"]);
  const target = path === "requested_limit" ? path : tail.length && ["external", "internal", "financial"].includes(root) ? path : tail.length && !reserved.has(root) ? `extensions.${path}` : null;
  return target && target.length <= 256 ? target : null;
}

export function changeInputSource(contract: ScorecardInputContract, source: ScorecardInputContract["source_kind"], path: string): ScorecardInputContract {
  return { ...contract, source_kind: source, import_target: source === "raw" ? suggestedRawTarget(path) : null };
}

type InputContractBinding = Pick<ScorecardIndicatorBinding, "indicator_name" | "field_path" | "data_type" | "input_contract">;

export default function ScorecardInputContractEditor<T extends InputContractBinding>({ binding, editable, onChange, assetLabel = "评分卡" }: {
  binding: T; editable: boolean; onChange: (binding: T) => void; assetLabel?:string;
}) {
  const contract = binding.input_contract;
  const patch = (value: Partial<ScorecardInputContract>) => contract && onChange({ ...binding, input_contract: { ...contract, ...value } });
  return <section className="scorecard-input-contract" aria-label={`${binding.indicator_name}输入口径`}>
    <div className="scorecard-input-contract-heading"><strong>输入口径与供数责任</strong><code>{binding.field_path}</code></div>
    <p>说明指标从哪里来、按什么单位填写，以及导入后送到哪个运行字段。口径随{assetLabel}版本独立复核并固定，不会自动换算数值或建立数据接入。</p>
    {!contract ? <><p>尚未声明独立输入口径。历史评分与已有映射保持原定义；自定义字段须明确声明原始资料后才能进入供数表单。</p>
      <button type="button" disabled={!editable} onClick={() => onChange({ ...binding, input_contract: { source_kind: "derived", value_scale: binding.data_type === "numeric" ? "absolute" : binding.data_type === "boolean" ? "boolean" : "category", unit: null, purpose: "", source_basis: "", import_target: null } })}>配置输入口径</button></> : <>
      <div className="scorecard-input-contract-grid">
        <label>供数来源<select disabled={!editable} value={contract.source_kind} onChange={(event) => onChange({ ...binding, input_contract: changeInputSource(contract, event.target.value as ScorecardInputContract["source_kind"], binding.field_path) })}>
          <option value="raw">原始资料，可统一导入或补数</option><option value="derived">派生计算，由计算链提供</option><option value="provider">外部服务，由接入服务提供</option>
        </select></label>
        <label>数值尺度<select disabled={!editable || binding.data_type !== "numeric"} value={contract.value_scale} onChange={(event) => patch({ value_scale: event.target.value as ScorecardInputContract["value_scale"] })}>
          {binding.data_type === "numeric" ? <><option value="absolute">按声明单位的原值</option><option value="fraction">小数比例：7%填写0.07</option><option value="percent_points">百分数值：7%填写7</option><option value="multiple">倍数：1.5倍填写1.5</option></> : <option value={binding.data_type === "boolean" ? "boolean" : "category"}>{binding.data_type === "boolean" ? "JSON true / false" : "按分箱枚举提供文本"}</option>}
        </select></label>
        <label>单位{binding.data_type === "numeric" ? "（必填）" : "（可选）"}<input disabled={!editable} maxLength={64} placeholder="例如：次、元、%、倍、无量纲" value={contract.unit ?? ""} onChange={(event) => patch({ unit: event.target.value.trim() || null })} /></label>
        <label>导入目标（与运行字段固定对应）<input readOnly value={contract.import_target ?? ""} placeholder={contract.source_kind === "raw" ? "该运行路径不支持补数，请调整指标定义" : "此来源不生成手工供数映射"} /></label>
        <label>业务用途（至少5个字）<textarea disabled={!editable} maxLength={1000} value={contract.purpose} placeholder="例如：近一年股东变更次数，用于控制权稳定性评分" onChange={(event) => patch({ purpose: event.target.value })} /></label>
        <label>数据依据与统计口径（至少5个字）<textarea disabled={!editable} maxLength={1000} value={contract.source_basis} placeholder="填写来源、观察窗口和计算口径；此声明本身不构成已核验来源证据" onChange={(event) => patch({ source_basis: event.target.value })} /></label>
      </div>
      <p>{contract.source_kind === "raw" ? "原始资料声明允许生成供数字段；实际来源与有效期仍须在导入、决策时核验。" : contract.source_kind === "derived" ? "派生输入不提供手工补数入口。须另行建立并验证计算链；仅填写说明不会生成计算任务。" : "外部服务输入不提供手工补数入口。须另行接入并验证服务；仅填写说明不代表已接通。"}</p>
      <button type="button" disabled={!editable} onClick={() => onChange({ ...binding, input_contract: undefined })}>移除本草稿输入口径</button>
    </>}
  </section>;
}
