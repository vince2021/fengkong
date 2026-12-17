import type { DecisionSupplyContract, SupplyAssetTarget } from "./types";

const dimensions:Record<string,string>={input_type:"输入类型",source_kind:"来源责任",value_scale:"数值尺度",unit:"单位",import_target:"导入映射"};
const scales:Record<string,string>={absolute:"按单位原值",fraction:"小数比例：7%=0.07",percent_points:"百分数值：7%=7",multiple:"倍数",boolean:"true / false",category:"枚举文本",text:"文本",object:"结构化对象",unspecified:"待确认"};

export default function DecisionSupplyContractPanel({contract,modelKey,tenantId,onOpenAsset}: {
  contract:DecisionSupplyContract;modelKey:string;tenantId:string;onOpenAsset?:(target:SupplyAssetTarget)=>void;
}) {
  const issues=contract.fields.filter(field=>field.exclusion_reason);
  const conflicts=issues.filter(field=>(field.conflict_dimensions?.length ?? 0)>0);
  return <section className="decision-supply-contract" aria-label="供数口径冲突与责任定位">
    <h4>供数口径与配置定位</h4>
    <p>同一运行字段可能被评分和筛查分别引用。请逐份核对口径；平台不自动换算，也不任意选择冲突声明。</p>
    <p>{contract.fields.length}个运行字段 · {conflicts.length}个口径冲突 · {issues.length-conflicts.length}个其他未映射。未映射不等于资料缺失；派生量与服务输入需由相应团队提供。</p>
    {!issues.length && <p>当前字典未发现冲突或未映射字段，仍须核对客户来源与统计依据。</p>}
    {issues.map(field=><details key={field.field_path} open={!!field.conflict_dimensions?.length}>
      <summary><code>{field.field_path}</code> · {field.conflict_dimensions?.length ? `冲突：${field.conflict_dimensions.map(item=>dimensions[item] ?? item).join("、")}` : "未映射"}</summary>
      <p>{field.exclusion_reason}</p>
      <div className="sandbox-supplement-table"><table><thead><tr><th>引用与固定版本</th><th>类型、单位与尺度</th><th>来源责任与导入目标</th><th>业务用途与统计依据</th></tr></thead><tbody>{field.references.map((ref,index)=>{
        const asset=ref.configuration_asset;const input=ref.field_contract;
        return <tr key={index}><td><strong>{ref.scope === "scoring" ? "模型评分" : "风险筛查"}</strong><code>{ref.indicator_code ?? "模型原生字段"}{ref.indicator_version != null ? ` @ ${ref.indicator_version}` : ""}</code>
          {asset?.asset_code ? <><p>{asset.asset_type === "indicator" ? "筛查指标" : asset.asset_type === "scorecard" ? "评分卡" : "模型"}：{asset.asset_code} @ {asset.version ?? "未提供"}</p>{onOpenAsset && <button type="button" onClick={()=>onOpenAsset({tenantId,modelKey,assetType:asset.asset_type,assetCode:asset.asset_code!})}>前往当前资产目录</button>}</> : <p>此响应未提供可定位资产，请重新检查后联系模型管理员。</p>}</td>
          <td>{ref.input_type ?? input?.input_type ?? "未声明"} · {input?.unit ?? "未声明 / 不适用"}<p>{input ? scales[input.value_scale] ?? input.value_scale : "未声明输入合同"}</p></td>
          <td>{input?.source_kind === "raw" ? "原始资料" : input?.source_kind === "derived" ? "派生计算" : input?.source_kind === "provider" ? "外部服务" : input?.import_target ? "原模型可导入字段" : "未声明供数责任"}<code>{input?.import_target ?? "不生成手工映射"}</code></td>
          <td><p>{input?.purpose ?? "用途待确认"}</p><p>{input?.source_basis ?? "统计依据待确认"}</p></td></tr>;
      })}</tbody></table></div>
      <p>目录入口展示当前授权配置；上表保留本次检查的固定版本。离开工作区会清除未保存的供数编辑，请先下载草稿。修订须保存并独立复核，回到供数工作区后重新检查；导航不会自动修改或批准配置。</p>
    </details>)}
  </section>;
}
