import { useEffect, useId, useMemo, useRef, useState } from "react";
import { downloadModelImportPreparation, type ModelImportPreparation } from "./modelImportPreparation";
import { blankModelInputRow, modelInputKind, parseModelInputValue, prepareModelInputDraft } from "./modelInputDraft";
import ModelInputDraftRestore from "./ModelInputDraftRestore";

export default function ModelInputDraftEditor({preparation,onPrepareImport,onPrepareSupplement,onDraftChanged}: {
  preparation:ModelImportPreparation;onPrepareImport?:(preparation:ModelImportPreparation)=>void;
  onPrepareSupplement?:(preparation:ModelImportPreparation)=>void;onDraftChanged?:()=>void;
}) {
  const [rows,setRows]=useState(() => [blankModelInputRow(preparation)]);
  const [active,setActive]=useState(0);
  const [search,setSearch]=useState("");
  const id=useId();
  const changeListener=useRef(onDraftChanged);changeListener.current=onDraftChanged;
  useEffect(()=>{changeListener.current?.();},[rows]);
  const draft=useMemo(()=>prepareModelInputDraft(preparation,rows),[preparation,rows]);
  const fields=preparation.fields.filter(field => !search.trim() || `${field.contract.label} ${field.field_path} ${field.source_field}`.toLowerCase().includes(search.trim().toLowerCase()));
  function change(source:string,value:string) {
    setRows(current=>current.map((row,index)=>index===active ? {...row,[source]:value} : row));
  }
  return <section className="model-input-editor" aria-label="结构化模型供数编辑">
    <p>逐项填写真实资料。空白表示未提供，0和false会保留为已填值；直接按提示单位输入，不自动换算。可下载未补齐的草稿，普通导入前须补齐每户4项主体资料。</p>
    <ModelInputDraftRestore preparation={preparation} currentCount={rows.length} onRestore={restored=>{setRows(restored);setActive(0);setSearch("");}} />
    <div className="model-input-toolbar">
      <label>当前企业草稿<select value={active} onChange={event=>setActive(Number(event.target.value))}>{rows.map((row,index)=><option key={index} value={index}>{index+1}. {row.name || "未填写企业名称"}</option>)}</select></label>
      <button type="button" disabled={rows.length>=500} onClick={()=>{setRows(current=>[...current,blankModelInputRow(preparation)]);setActive(rows.length);}}>添加空白企业</button>
      <button type="button" disabled={rows.length===1} onClick={()=>{setRows(current=>current.filter((_,index)=>index!==active));setActive(Math.max(0,active-1));}}>删除当前企业草稿</button>
      <label>查找供数字段<input value={search} onChange={event=>setSearch(event.target.value)} placeholder="中文名称或字段路径" /></label>
    </div>
    <p role="status">共{rows.length}户 · 已填{draft.provided}项 · 主体必填缺口{draft.missingIdentity}项 · 格式错误{draft.errors.length}项</p>
    {draft.errors.some(error=>error.row!==active) && <p role="alert">其他企业草稿也有格式错误，请切换检查后下载或带入。</p>}
    <div className="model-input-fields">{fields.map(field=>{
      const kind=modelInputKind(field);const value=rows[active][field.source_field] ?? "";
      const error=parseModelInputValue(field,value).error;
      const fieldId=`${id}-${field.source_field}`;
      const hintsId=`${fieldId}-hints`;
      return <article key={field.source_field}>
        <label htmlFor={fieldId}><strong>{field.contract.label}</strong>{field.required_for_import && <span>导入必填</span>}{field.required_for_scoring && <span>评分必填</span>}</label>
        {field.scopes?.includes("screening") && <p>用于{field.scopes.includes("scoring") ? "评分与风险筛查" : "风险筛查；不计入评分覆盖率"}</p>}
        <code>{field.field_path}</code><p id={hintsId}>{field.contract.purpose} · {field.contract.unit ?? "无声明单位 / 不适用"}<br/>{field.contract.note}</p>
        {field.contract.definition_status === "needs_confirmation" && <p>当前口径待客户与模型团队确认。</p>}
        {kind === "boolean" ? <select id={fieldId} value={value} aria-describedby={hintsId} onChange={event=>change(field.source_field,event.target.value)}><option value="">未提供</option><option value="true">是 / true</option><option value="false">否 / false</option></select>
          : kind === "object" || kind === "json" || kind === "scalar" ? <><textarea id={fieldId} value={value} aria-describedby={hintsId} aria-invalid={!!error} onChange={event=>change(field.source_field,event.target.value)} placeholder={kind === "object" ? "未提供；填写时须为JSON对象" : kind === "scalar" ? '填写JSON枚举，如 "normal"、1、false；空白表示未提供' : "未提供；填写时按该字段定义提供JSON值"} />{kind === "scalar" && field.contract.recognized_values.length > 0 && <small>识别值：{field.contract.recognized_values.join(" / ")}；文本须加双引号，数字和布尔值保留JSON类型。</small>}</>
          : <><input id={fieldId} value={value} inputMode={kind === "number" ? "decimal" : undefined} list={kind === "string" && field.contract.recognized_values.length ? `${fieldId}-values` : undefined} aria-describedby={hintsId} aria-invalid={!!error} onChange={event=>change(field.source_field,event.target.value)} placeholder={kind === "number" ? "未提供；按原单位填写数值" : "未提供"} />{kind === "string" && field.contract.recognized_values.length > 0 && <><datalist id={`${fieldId}-values`}>{field.contract.recognized_values.map(item=><option key={item} value={item}/>)}</datalist><small>识别值：{field.contract.recognized_values.join(" / ")}；其他值仍由模型及导入合同判定。</small></>}</>}
        {error && <p role="alert">{error}</p>}
      </article>;
    })}</div>
    {!fields.length && <p>没有匹配字段；搜索不会删除已填资料。</p>}
    <footer><button type="button" disabled={!draft.preparation} onClick={()=>draft.preparation && downloadModelImportPreparation(draft.preparation,"draft")}>下载填写后的供数草稿</button>{onPrepareImport && <button type="button" disabled={!draft.preparation || !!draft.missingIdentity} onClick={()=>draft.preparation && onPrepareImport(draft.preparation)}>带入客商导入草稿</button>}{onPrepareSupplement && <button type="button" disabled={!draft.preparation || rows.length!==1 || draft.provided===0} onClick={()=>draft.preparation && onPrepareSupplement(draft.preparation)}>预览所选客商的补数差异</button>}</footer>
    {onPrepareSupplement && <p>给当前所选客商补数时，仅填写要补入的模型字段并点击“预览所选客商的补数差异”。可不填写4项主体资料；已填写主体须与所选企业一致。只支持单户，未提供值保留原资料，不支持清空字段。</p>}
    <p>当前是浏览器内草稿，不自动保存。带入后使用新批次、默认拒绝重复；还须执行导入预检并显式提交。覆盖更新替换完整主数据，不是局部补丁。</p>
  </section>;
}
