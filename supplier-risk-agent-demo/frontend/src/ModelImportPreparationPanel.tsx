import { buildModelImportPreparation, downloadModelImportPreparation, type ModelImportPreparation } from "./modelImportPreparation";
import type { DecisionInputPreflight, SupplyAssetTarget } from "./types";
import DecisionSupplyContractPanel from "./DecisionSupplyContractPanel";
import ModelInputDraftEditor from "./ModelInputDraftEditor";
import type { ModelImportDraft } from "./modelImportPreparation";

export default function ModelImportPreparationPanel({report,onPrepareImport,onPrepareSupplement,onDraftChanged,onOpenAsset}: {report:DecisionInputPreflight;onPrepareImport?:(draft:ModelImportDraft)=>void;onPrepareSupplement?:(preparation:ModelImportPreparation)=>void;onDraftChanged?:()=>void;onOpenAsset?:(target:SupplyAssetTarget)=>void}) {
  let preparation;
  try { preparation=buildModelImportPreparation(report); }
  catch { return <p>此预检尚未提供完整字段口径，重新预检后可下载模型供数模板。</p>; }
  const needsConfirmation=preparation.fields.filter(field => field.contract.definition_status === "needs_confirmation").length;
  return <section className="sandbox-supplement-checklist" aria-label="模型供数空白模板">
    <header><h3>按模型准备导入资料</h3><button type="button" onClick={() => downloadModelImportPreparation(preparation)}>下载模型供数模板 JSON</button></header>
    <p>{preparation.model.key} · {preparation.model.version} · {preparation.fields.length}列，含4个导入主体必填字段。待确认口径{needsConfirmation}列，未映射{preparation.excluded_fields.length}项。</p>
    <p>模板包含空白记录、字段字典和映射，所有值均为null。填写真实JSON资料后，在客商中心选择此文件载入草稿；不会自动提交、评分或审批。</p>
    <p>{report.supply_contract ? "包含评分与已声明原始资料合同的筛查输入，逐列标注用途；冲突字段不生成映射，规则与派生资料需另核对。" : "仅准备评分输入，规则与筛查资料需另核对。"}默认拒绝重复；覆盖更新会替换完整主数据，补数时须保留已有资料。</p>
    {report.supply_contract && <DecisionSupplyContractPanel contract={report.supply_contract} modelKey={report.assets.model.key} tenantId={report.tenant_id} onOpenAsset={onOpenAsset}/>}
    <details><summary>在线填写模型供数资料</summary><ModelInputDraftEditor key={report.readiness.readiness_hash} preparation={preparation} onPrepareImport={onPrepareImport ? prepared=>onPrepareImport({tenant_id:report.tenant_id,preparation:prepared}) : undefined} onPrepareSupplement={onPrepareSupplement} onDraftChanged={onDraftChanged}/></details>
    <details><summary>预览模板来源列与填写口径</summary><div className="sandbox-supplement-table"><table><thead><tr><th>模板来源列</th><th>字段与用途</th><th>类型与填写口径</th></tr></thead><tbody>{preparation.fields.map(field => <tr key={field.source_field}><td><code>{field.source_field}</code>{field.required_for_import && <p>导入主体必填</p>}{field.required_for_scoring && <p>评分必填</p>}</td><td><strong>{field.contract.label}</strong><code>{field.field_path}</code><p>{field.contract.purpose}</p></td><td>{field.expected_type} · {field.contract.unit ?? "未声明 / 不适用"}<p>{field.contract.note}</p>{field.contract.recognized_values.length > 0 && <p>识别值：{field.contract.recognized_values.join(" / ")}</p>}{field.contract.definition_status === "needs_confirmation" && <p>待客户与模型团队确认</p>}</td></tr>)}</tbody></table></div></details>
    {preparation.excluded_fields.length > 0 && <details><summary>未映射字段及处理说明</summary>{preparation.excluded_fields.map((field,index) => <p key={index}><code>{field.field_path}</code>：{field.reason}</p>)}</details>}
  </section>;
}
