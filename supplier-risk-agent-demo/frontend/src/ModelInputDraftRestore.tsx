import { useEffect, useMemo, useRef, useState } from "react";
import type { ModelImportPreparation } from "./modelImportPreparation";
import { MODEL_INPUT_DRAFT_MAX_BYTES, prepareModelInputDraft, restoreModelInputDraft, type ModelInputDraftRow } from "./modelInputDraft";

export default function ModelInputDraftRestore({preparation,currentCount,onRestore}: {
  preparation:ModelImportPreparation;currentCount:number;onRestore:(rows:ModelInputDraftRow[])=>void;
}) {
  const [text,setText]=useState("");
  const [pending,setPending]=useState<ModelInputDraftRow[]|null>(null);
  const [error,setError]=useState("");
  const [reading,setReading]=useState(false);
  const [notice,setNotice]=useState("");
  const sequence=useRef(0);
  useEffect(()=>()=>{sequence.current++;},[]);
  const preview=useMemo(()=>pending ? prepareModelInputDraft(preparation,pending) : null,[preparation,pending]);
  function reset() { sequence.current++;setPending(null);setError("");setNotice("");setReading(false); }
  function inspect(value:string) {
    try { setPending(restoreModelInputDraft(preparation,value));setError(""); }
    catch(cause) { setPending(null);setError(cause instanceof SyntaxError ? "草稿不是有效JSON，请检查文件或粘贴内容" : cause instanceof Error ? cause.message : "草稿读取失败"); }
  }
  async function readFile(file:File) {
    reset();setText("");const request=sequence.current;
    if (file.size>MODEL_INPUT_DRAFT_MAX_BYTES) { setError("草稿文件不能超过2MB，请拆分企业记录");return; }
    setReading(true);
    try {
      const value=await file.text();
      if (request !== sequence.current) return;
      inspect(value);
    } catch { if (request===sequence.current) setError("无法读取草稿文件，请重新选择或粘贴内容"); }
    finally { if (request===sequence.current) setReading(false); }
  }
  return <details className="model-input-restore">
    <summary>恢复已保存的供数草稿</summary>
    <p>用于离开页面后继续填写已下载草稿。只接受当前模型版本、运行配置、字段合同版本及完整映射一致的JSON；字段说明和单位始终采用当前预检，不使用文件字典替换。</p>
    <label>选择供数草稿JSON文件（最大2MB）<input type="file" accept=".json,application/json" onChange={event=>{const file=event.target.files?.[0];event.target.value="";if(file) void readFile(file);else reset();}} /></label>
    <label>粘贴已保存的供数草稿JSON<textarea value={text} onChange={event=>{reset();setText(event.target.value);}} rows={5} placeholder="粘贴整个model-import-*-draft.json文件内容" /></label>
    <button type="button" disabled={reading || !text.trim()} onClick={()=>{reset();inspect(text);}}>核对并预览供数草稿</button>
    {reading && <p role="status">正在读取草稿文件…</p>}
    {error && <p role="alert">{error}。当前编辑内容未被替换。</p>}
    {pending && preview && <section aria-label="待恢复供数草稿预览">
      <p role="status">核对通过：{pending.length}户 · 已填{preview.provided}项 · 主体必填缺口{preview.missingIdentity}项。未提供值保持空白，0和false保持原类型。</p>
      <div className="model-input-restore-list"><ol>{pending.map((row,index)=><li key={index}>{index+1}. {row.name || "未填写企业名称"} · {row.counterparty_id || "未填写客商编号"}</li>)}</ol></div>
      <p>恢复将替换当前全部{currentCount}户编辑草稿；如需保留当前内容，请先下载。主体资料未齐也可继续编辑，不代表已通过导入或模型预检。</p>
      <footer><button type="button" onClick={()=>{onRestore(pending);reset();setText("");setNotice("供数草稿已恢复到表单，可继续编辑；尚未执行导入预检或提交。");}}>恢复此草稿并替换当前编辑</button><button type="button" onClick={()=>{reset();setText("");}}>取消恢复，保留当前编辑</button></footer>
    </section>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
