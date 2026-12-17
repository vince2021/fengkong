import type { ScorecardIndicatorBinding } from "./types";

const scales = { absolute: "按声明单位的原值", fraction: "小数比例：7%填写0.07", percent_points: "百分数值：7%填写7", multiple: "倍数原值", category: "分箱枚举文本", boolean: "JSON true / false" };

export default function ScorecardInputContractSummary({ indicators }: { indicators: ScorecardIndicatorBinding[] }) {
  const declared = indicators.filter((item) => item.input_contract).length;
  return <details className="scorecard-input-contract-summary">
    <summary>查看输入口径 · 已声明{declared}/{indicators.length}项</summary>
    <p>逐项核对来源责任、单位、统计口径和运行字段。声明本身不构成来源已核验、服务已接通或模型有效的证据。</p>
    {indicators.map((item, index) => {
      const contract = item.input_contract;
      return <article key={`${item.indicator_code}-${item.indicator_version}-${index}`}>
        <strong>{item.indicator_name}</strong><code>{item.indicator_code} @ {item.indicator_version}</code><code>运行字段：{item.field_path}</code>
        {contract ? <dl>
          <div><dt>供数责任</dt><dd>{contract.source_kind === "raw" ? "原始资料，可统一导入或补数" : contract.source_kind === "derived" ? "派生计算，由计算链提供" : "外部服务，由接入服务提供"}</dd></div>
          <div><dt>单位与尺度</dt><dd>{contract.unit ?? "不适用"} · {scales[contract.value_scale]}</dd></div>
          <div><dt>业务用途</dt><dd>{contract.purpose}</dd></div>
          <div><dt>依据与统计口径</dt><dd>{contract.source_basis}</dd></div>
          <div><dt>导入目标</dt><dd>{contract.import_target ?? "不生成手工供数映射"}</dd></div>
        </dl> : <p>未声明独立输入口径，保持历史定义；不能据此推断自定义字段可手工供数或来源已验证。</p>}
      </article>;
    })}
  </details>;
}
