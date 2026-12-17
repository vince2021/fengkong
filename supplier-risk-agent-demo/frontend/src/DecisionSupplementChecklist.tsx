import { buildSupplementRows, downloadSupplementChecklist, type SupplementItem } from "./decisionSupplementExport";

export default function DecisionSupplementChecklist({items,tenant,keyLabel}: {items:SupplementItem[];tenant:string;keyLabel:string}) {
  const rows = buildSupplementRows(items,tenant);
  const blocking = rows.filter((row) => row.priority === "执行输入阻断").length;
  const runtime = rows.filter((row) => row.priority === "运行阶段检查").length;
  const config = rows.filter((row) => row.priority === "配置检查").length;
  return <section className="sandbox-supplement-checklist" aria-label="预检补数与配置清单">
    <header><h3>补数与配置清单</h3><button type="button" disabled={!rows.length} onClick={() => downloadSupplementChecklist(rows,keyLabel)}>下载补数清单 CSV</button></header>
    <p>共{rows.length}条 · 执行输入阻断{blocking} · 运行阶段检查{runtime} · 配置检查{config}。每条保留客商、模型版本、字段用途和处理建议，可交由数据与模型团队协作。</p>
    <p>评分缺口和来源门禁按原预检标记；规则与筛查诊断不新增业务阻断。派生量由运行阶段产生，不能用补数替代。字段单位及业务口径按客户合同确认，清单不提供建议填充值。</p>
    {rows.length ? <details><summary>预览前{Math.min(10,rows.length)}条清单（完整内容见下载）</summary><div className="sandbox-supplement-table"><table><thead><tr><th>客商 / 请求</th><th>处理类型</th><th>字段或依赖</th><th>用途与处理建议</th></tr></thead><tbody>{rows.slice(0,10).map((row,index) => <tr key={index}><td>{row.counterparty || row.request}</td><td>{row.priority}</td><td>{row.fieldLabel && <strong>{row.fieldLabel}</strong>}<p>{row.field || row.reference}</p>{row.valueScale && <p>{row.valueScale}</p>}{row.importTarget && <p>导入：{row.importTarget}</p>}</td><td><strong>{row.purpose}</strong><p>{row.action}</p></td></tr>)}</tbody></table></div></details> : <p>当前预检未列出补数或配置项；正式执行仍会重新检查。</p>}
  </section>;
}
