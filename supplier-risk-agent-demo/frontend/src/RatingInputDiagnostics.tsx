import type { RatingInputIssue } from "./types";

export function parseRatingInputIssues(value:unknown):RatingInputIssue[] {
  if(!Array.isArray(value))return [];
  return value.slice(0,100).filter((row):row is RatingInputIssue=>!!row && typeof row==="object" && typeof row.field_path==="string" && !!row.field_path && ["number","boolean","string","scalar"].includes(row.expected_type) && ["FIELD_REQUIRED","FIELD_TYPE_INVALID","NO_MATCHING_BIN"].includes(row.reason));
}

export default function RatingInputDiagnostics({issues}:{issues:RatingInputIssue[]}) {
  if(!issues.length)return null;
  const labels={number:"有限数值（JSON数值，不接受数字字符串或布尔值）",boolean:"真实布尔值 true/false",string:"非空文本",scalar:"文本、有限JSON数值或布尔枚举"};
  const reasons={FIELD_REQUIRED:"缺少必需值",FIELD_TYPE_INVALID:"实际值类型或有限性不正确",NO_MATCHING_BIN:"未命中已配置分箱，需核对资料及模型分箱定义"};
  return <section className="rating-input-diagnostics" aria-label="主评分输入修正清单">
    <h3>请修正主评分资料 · {issues.length}项</h3>
    <p>本次输入未通过主评分校验。请在客商资料或统一供数工作区核对来源、补齐或纠正类型，再重新加载；不要将未知值改填0或false。</p>
    <ul>{issues.map((row,index)=><li key={`${row.field_path}-${index}`}><code>{row.field_path}</code><span>{reasons[row.reason]}；要求{labels[row.expected_type]}</span></li>)}</ul>
  </section>;
}
