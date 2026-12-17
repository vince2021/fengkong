import { useId, useState } from "react";

const cashBins = [
  { id: "low", label: "低于 0.8 倍", points: 0 },
  { id: "middle", label: "[0.8, 1.2) 倍", points: 70 },
  { id: "high", label: "1.2 倍及以上", points: 100 },
] as const;
const deliveryBins = [
  { id: "normal", label: "正常", points: 100 },
  { id: "late", label: "发生延迟", points: 40 },
  { id: "persistent", label: "持续违约", points: 0 },
] as const;

export default function ScorecardWorkedExample() {
  const id = useId();
  const [cash, setCash] = useState<string>("middle");
  const [delivery, setDelivery] = useState<string>("normal");
  const cashPoints = cashBins.find(bin => bin.id === cash)?.points ?? 0;
  const deliveryPoints = deliveryBins.find(bin => bin.id === delivery)?.points ?? 0;
  // Both example indicators span 0–100, so the weighted raw score has the same range.
  const weighted = (cashPoints * 3 + deliveryPoints * 2) / 5;
  const result = 300 + weighted / 100 * 600;

  return <details className="scorecard-worked-example">
    <summary>查看示例：供应商评分如何算出</summary>
    <p>教学示例，取值与分值均为合成。切换命中项可观察得分变化；不会保存草稿、发布评分卡或影响任何授信决策。</p>
    <div className="scorecard-example-bins">
      <div>
        <label htmlFor={id + "-cash"}>现金流偿债覆盖 · 权重 3（60%）</label>
        <small>连续数值按区间归类；[0.8, 1.2) 含 0.8，不含 1.2。</small>
        <select id={id + "-cash"} value={cash} onChange={event => setCash(event.target.value)}>
          {cashBins.map(bin => <option key={bin.id} value={bin.id}>{bin.label} · {bin.points} 分</option>)}
        </select>
      </div>
      <div>
        <label htmlFor={id + "-delivery"}>历史履约状态 · 权重 2（40%）</label>
        <small>离散枚举把固定类别映射为分值，例如「正常」和「发生延迟」分别计分；类别之间不做插值。</small>
        <select id={id + "-delivery"} value={delivery} onChange={event => setDelivery(event.target.value)}>
          {deliveryBins.map(bin => <option key={bin.id} value={bin.id}>{bin.label} · {bin.points} 分</option>)}
        </select>
      </div>
    </div>
    <output aria-live="polite">加权原分：{cashPoints} × 60% + {deliveryPoints} × 40% = {weighted}。映射到 300–900 分：<strong>{result} 分</strong>。</output>
  </details>;
}
