import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { api } from "./api";
import type { ScorecardAsset, ScorecardTrialResult } from "./types";

const examples = [
  { label: "稳健供应商", values: ["0.99", "0", "11"] },
  { label: "关注供应商", values: ["0.91", "0.15", "4"] },
];
const exampleCodes = ["eri_tx_delivery_fulfillment_rate", "eri_exp_overdue_rate", "eri_registration_years"];
const issueLabels: Record<string, string> = {
  FIELD_REQUIRED: "未配置缺失箱",
  FIELD_TYPE_INVALID: "取值类型不符合指标定义",
  NO_MATCHING_BIN: "未命中任何分箱",
};
const numberFormat = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 4 });

export default function PublishedScorecardTrial({ asset }: { asset: ScorecardAsset }) {
  const [values, setValues] = useState<Record<number, string>>({});
  const [missing, setMissing] = useState<Record<number, boolean>>({});
  const [result, setResult] = useState<ScorecardTrialResult>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);
  const indicators = asset.config.indicators;
  const hasExamples = asset.code === "DEMO-SUPPLIER-SCORECARD" && asset.version === 1 &&
    indicators.length === exampleCodes.length &&
    indicators.every((item, index) => item.indicator_code === exampleCodes[index] && item.data_type === "numeric");

  async function run(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const payload: (string | number | boolean | null)[] = [];
    for (const [index, item] of indicators.entries()) {
      const value = values[index]?.trim();
      if (missing[index]) payload.push(null);
      else if (!value || (item.data_type === "numeric" && !Number.isFinite(Number(value)))) {
        setError(`请填写「${item.indicator_name}」的有效取值，或选择缺失。`);
        return;
      } else if (item.data_type === "numeric") payload.push(Number(value));
      else if (item.data_type === "boolean") payload.push(value === "true");
      else payload.push(value);
    }
    const controller = new AbortController();
    pending.current?.abort();
    pending.current = controller;
    setBusy(true);
    setResult(undefined);
    setError("");
    try {
      const response = await api.trialScorecard(asset.id, payload, controller.signal);
      if (!controller.signal.aborted) setResult(response);
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "评分卡试算失败");
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  function clearResult() {
    setResult(undefined);
    setError("");
  }

  return <details className="scorecard-asset-next published-scorecard-trial">
    <summary>试算此版本</summary>
    <p>填写已加工的指标值，查看命中分箱、相对权重和评分卡总分。试算仅计算评分，不生成评级、额度或账期。</p>
    <form onSubmit={run}>
      <fieldset disabled={busy}>
        {hasExamples && <div className="scorecard-trial-examples">
          <span>载入合成样本</span>
          {examples.map(example => <button key={example.label} type="button" className="secondary-button"
            onClick={() => {
              setValues(Object.fromEntries(example.values.entries()));
              setMissing({});
              clearResult();
            }}>{example.label}</button>)}
        </div>}
        <div className="scorecard-trial-fields">
          {indicators.map((item, index) => {
            const code = item.indicator_code;
            const options = item.data_type === "boolean" ? ["true", "false"] :
              [...new Set(item.bins.flatMap(bin => bin.kind === "category" ? bin.values ?? [] : []))];
            const valueProps = {
              value: values[index] ?? "", disabled: Boolean(missing[index]),
              onChange: (event: ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
                setValues(current => ({ ...current, [index]: event.target.value }));
                clearResult();
              },
            };
            return <div key={index}>
              <label>
                <span>{item.indicator_name}</span>
                {item.data_type === "numeric" ?
                  <input type="number" step="any" {...valueProps} /> :
                  <select {...valueProps}><option value="">请选择取值</option>
                    {options.map(option => <option key={option} value={option}>{option}</option>)}
                  </select>}
              </label>
              <small>{item.field_path} · v{item.indicator_version}
                {item.input_contract?.unit ? ` · ${item.input_contract.unit}` : hasExamples && code !== exampleCodes[2] ? " · 比例（0–1）" : ""}</small>
              <label className="scorecard-trial-missing">
                <input type="checkbox" checked={Boolean(missing[index])}
                  onChange={event => { setMissing(current => ({ ...current, [index]: event.target.checked })); clearResult(); }} />
                设为缺失
              </label>
            </div>;
          })}
        </div>
        <button className="primary-button" type="submit">{busy ? "正在试算…" : "运行试算"}</button>
      </fieldset>
    </form>
    {error && <p role="alert">{error}</p>}
    {result?.status === "invalid_inputs" && <ul role="alert">
      {result.issues.map(issue => <li key={issue.indicator_index}>
        {indicators[issue.indicator_index]?.indicator_name} · {issueLabels[issue.reason] ?? "取值无法计分"}
      </li>)}
    </ul>}
    {result?.status === "calculated" && <div className="scorecard-trial-result">
      <p role="status"><strong>试算总分 {numberFormat.format(result.score)}</strong> · 刻度 {result.score_scale.min}–{result.score_scale.max} · 加权原分 {numberFormat.format(result.raw_score)} · v{result.version}</p>
      <div className="scorecard-trial-table"><table>
        <thead><tr><th>指标</th><th>实际值</th><th>命中分箱</th><th>分箱得分</th><th>归一化权重</th><th>原分贡献</th></tr></thead>
        <tbody>{result.details.map(item => <tr key={JSON.stringify([item.indicator_code, item.indicator_version])}>
          <th scope="row">{item.indicator_name} <small>v{item.indicator_version}</small></th><td>{item.actual_value === null ? "缺失" : String(item.actual_value)}</td>
          <td>{item.bin_label}</td><td>{numberFormat.format(item.score)}</td>
          <td>{numberFormat.format(item.weight_share * 100)}%</td><td>{numberFormat.format(item.raw_contribution)}</td>
        </tr>)}</tbody>
      </table></div>
    </div>}
  </details>;
}
