import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";

import { api } from "./api";
import { parseModelImportPreparation, type ModelImportPreparation, type ModelImportDraft } from "./modelImportPreparation";
import { parseSupplementImport, type SupplementImportFile } from "./modelSupplementImport";
import CounterpartySupplementLineage from "./CounterpartySupplementLineage";
import type { CounterpartyImportBatch, CounterpartyImportContract, CounterpartyImportMappingTemplate, CounterpartyImportQualityReport } from "./types";
import type { CounterpartyImportDecisionDraft } from "./types";


type Notice = { kind: "error" | "success"; text: string };
type Props = { onCommitted: () => Promise<void>; onNotice: (notice: Notice) => void; onPrepareDecisionDraft?: (draft: CounterpartyImportDecisionDraft) => void; initialModelImportDraft?:ModelImportDraft|null;onModelImportDraftConsumed?:()=>void };

const statusLabels: Record<CounterpartyImportBatch["status"], string> = {
  prechecked: "预检通过",
  blocked: "预检阻断",
  committed: "已提交",
};

const actionLabels: Record<string, string> = {
  create: "新增",
  update: "覆盖更新",
  skip: "保留现有",
  reject: "拒绝",
};

function nextImportKey() {
  return `CP-IMPORT-${new Date().toISOString().replace(/[-:TZ.]/g, "").slice(0, 14)}`;
}

function parseMapping(text: string): Record<string, string> {
  const parsed = JSON.parse(text) as unknown;
  if (!parsed || Array.isArray(parsed) || typeof parsed !== "object") throw new Error("字段映射必须是 JSON 对象");
  return Object.fromEntries(Object.entries(parsed).map(([key, value]) => [key, String(value)]));
}

function isQualityReport(report: CounterpartyImportBatch["quality_report"]): report is CounterpartyImportQualityReport {
  return report.schema_version === "counterparty-import-quality-v2";
}

function formatRate(value: number) {
  return `${(value * 100).toFixed(value === 0 || value === 1 ? 0 : 1)}%`;
}

export default function CounterpartyImportPanel({ onCommitted, onNotice, onPrepareDecisionDraft, initialModelImportDraft, onModelImportDraftConsumed }: Props) {
  const [draftOffset, setDraftOffset] = useState(0);
  const [preparingDecision, setPreparingDecision] = useState(false);
  const draftRequest = useRef(0);
  const [history, setHistory] = useState<CounterpartyImportBatch[]>([]);
  const [historyStatus, setHistoryStatus] = useState<"all" | CounterpartyImportBatch["status"]>("all");
  const [batch, setBatch] = useState<CounterpartyImportBatch | null>(null);
  useEffect(() => { setDraftOffset(0); draftRequest.current += 1; setPreparingDecision(false); return () => { draftRequest.current += 1; }; }, [batch?.id]);

  async function prepareDecisionDraft() {
    if (!batch || !onPrepareDecisionDraft) return;
    const sequence = ++draftRequest.current;
    setPreparingDecision(true);
    try {
      const draft = await api.counterpartyImportDecisionDraft(batch.id,draftOffset);
      if (sequence !== draftRequest.current) return;
      if (!draft.items.length) { onNotice({kind:"error",text:`当前组没有可用客商（共${draft.total}户可用、${draft.excluded.length}行排除），请检查归档、画像变化或调整分组。`}); return; }
      onPrepareDecisionDraft(draft);
    } catch (error) {
      if (sequence === draftRequest.current) onNotice({kind:"error",text:error instanceof Error ? error.message : "批量决策草稿准备失败"});
    } finally { if (sequence === draftRequest.current) setPreparingDecision(false); }
  }
  const [contract, setContract] = useState<CounterpartyImportContract | null>(null);
  const [templates, setTemplates] = useState<CounterpartyImportMappingTemplate[]>([]);
  const [templateId, setTemplateId] = useState("");
  const [templateKey, setTemplateKey] = useState("ERP-SUPPLIER-V1");
  const [templateName, setTemplateName] = useState("ERP 供应商字段映射");
  const [templateDescription, setTemplateDescription] = useState("用于已核验的 ERP 客商主数据迁移");
  const [templateReason, setTemplateReason] = useState("建立可复用的客商迁移字段映射");
  const [importKey, setImportKey] = useState(nextImportKey);
  const [fileName, setFileName] = useState("counterparties.json");
  const [fileFormat, setFileFormat] = useState<"json" | "csv">("json");
  const [content, setContent] = useState("");
  const [duplicateStrategy, setDuplicateStrategy] = useState<"reject" | "skip" | "update">("reject");
  const [mappingText, setMappingText] = useState("{}");
  const fileReadRequest = useRef(0);
  useEffect(() => () => { fileReadRequest.current += 1; }, []);
  const [preparedModel, setPreparedModel] = useState<string | null>(null);
  const [loadedSupplement,setLoadedSupplement]=useState<SupplementImportFile|null>(null);
  const [pendingModelDraft,setPendingModelDraft]=useState<ModelImportDraft|null>(null);
  const [precheckReason, setPrecheckReason] = useState("客户首批客商主数据迁移预检");
  const [commitReason, setCommitReason] = useState("确认逐行预检结果并提交客商迁移批次");
  const [busy, setBusy] = useState<"load" | "file" | "precheck" | "commit" | "draft" | "receipt" | "template" | null>(null);
  const problemRows = useMemo(() => batch?.row_receipts.filter((item) => item.errors.length || item.warnings.length) ?? [], [batch]);
  const qualityReport = batch && isQualityReport(batch.quality_report) ? batch.quality_report : null;
  useEffect(()=>{
    if (initialModelImportDraft) {
      setPendingModelDraft(initialModelImportDraft);
      onModelImportDraftConsumed?.();
    }
  },[initialModelImportDraft]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { void loadHistory(); }, [historyStatus]);

  useEffect(() => {
    void api.counterpartyImportMappingTemplates().then(setTemplates).catch((error: Error) => {
      onNotice({ kind: "error", text: error.message });
    });
    void api.counterpartyImportContract().then(setContract).catch((error: Error) => {
      onNotice({ kind: "error", text: `数据合同加载失败：${error.message}` });
    });
  }, []);

  async function loadHistory(selectId?: string) {
    setBusy((current) => current ?? "load");
    try {
      const result = await api.counterpartyImports(historyStatus === "all" ? undefined : historyStatus);
      setHistory(result.items);
      if (selectId) setBatch((current) => result.items.find((item) => item.id === selectId) ?? current);
    } catch (error) {
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "导入批次加载失败" });
    } finally {
      setBusy((current) => current === "load" ? null : current);
    }
  }

  async function chooseFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    const sequence = ++fileReadRequest.current;
    if (file.size > 2 * 1024 * 1024) {
      onNotice({ kind: "error", text: "导入文件不能超过 2MB" });
      event.target.value = "";
      return;
    }
    const format = file.name.toLowerCase().endsWith(".csv") ? "csv" : file.name.toLowerCase().endsWith(".json") ? "json" : null;
    if (!format) {
      onNotice({ kind: "error", text: "只支持 UTF-8 JSON 或 CSV 文件" });
      event.target.value = "";
      return;
    }
    setBusy("file");
    try {
      const text = await file.text();
      if (sequence !== fileReadRequest.current) return;
      const supplement = format === "json" ? parseSupplementImport(text) : null;
      const preparation = format === "json" && !supplement ? parseModelImportPreparation(text) : null;
      if(supplement) {
        applySupplement(supplement,file.name);
      } else if (preparation) {
        applyPreparation(preparation,file.name);
      } else {
        setFileName(file.name); setFileFormat(format); setBatch(null); setImportKey(nextImportKey());
        setContent(text); setPreparedModel(null);setLoadedSupplement(null);
      }
    } catch (error) {
      if (sequence === fileReadRequest.current) onNotice({kind:"error",text:error instanceof Error ? error.message : "文件读取失败"});
    } finally {
      if (sequence === fileReadRequest.current) setBusy(current => current === "file" ? null : current);
    }
  }

  function applyPreparation(preparation: Pick<ModelImportPreparation,"model"|"field_mapping"|"data_template">, name: string) {
    setLoadedSupplement(null);
    setFileName(name); setFileFormat("json"); setBatch(null); setImportKey(nextImportKey());
    setContent(JSON.stringify(preparation.data_template,null,2));
    setMappingText(JSON.stringify(preparation.field_mapping,null,2));
    setTemplateId(""); setTemplateKey(`MODEL-${nextImportKey()}`);
    setTemplateName(`模型供数映射 ${preparation.model.key}`);
    setTemplateDescription(`供数参考 ${preparation.model.key} @ ${preparation.model.version}，需按当前模型及客户合同重新核对`);
    setDuplicateStrategy("reject"); setPreparedModel(`${preparation.model.key} @ ${preparation.model.version}`);
    onNotice({kind:"success",text:"模型模板已载入记录和映射草稿；空白值需真实补齐，尚未保存模板、预检或提交"});
  }

  function applySupplement(supplement:SupplementImportFile,name:string) {
    setFileName(name);setFileFormat("json");setContent(supplement.content);setBatch(null);setImportKey(nextImportKey());
    setMappingText("{}");setTemplateId("");setDuplicateStrategy("update");setPreparedModel(null);setLoadedSupplement(supplement);
    setPrecheckReason("核对存量补数读取基线、完整合并记录及变化字段");
    onNotice({kind:"success",text:"补数包已完整载入，已设置覆盖更新及空映射；基线是否仍有效由服务端预检，尚未预检或提交。"});
  }

  function loadPreparationFromPreview() {
    try {
      const supplement=parseSupplementImport(content);
      if(supplement) {applySupplement(supplement,"counterparty-supplement.json");return;}
      const preparation=parseModelImportPreparation(content);
      if (!preparation) throw new Error("当前预览不是模型供数模板；普通记录请直接按原导入流程预检");
      applyPreparation(preparation,"model-import-preparation.json");
    } catch (error) {
      onNotice({kind:"error",text:error instanceof Error ? error.message : "模型模板解析失败"});
    }
  }

  async function precheck() {
    let mapping: Record<string, string>;
    try {
      mapping = parseMapping(mappingText);
    } catch (error) {
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "字段映射格式不正确" });
      return;
    }
    setBusy("precheck");
    try {
      const result = await api.precheckCounterpartyImport({
        import_key: importKey, file_name: fileName, file_format: fileFormat, content,
        duplicate_strategy: duplicateStrategy, field_mapping: mapping, reason: precheckReason,
      });
      setBatch(result);
      await loadHistory(result.id);
      onNotice({
        kind: result.status === "blocked" ? "error" : "success",
        text: result.status === "blocked"
          ? `预检已阻断：${result.invalid_count} 行错误，未写入任何客商`
          : `预检通过：新增 ${result.create_count}、更新 ${result.update_count}、跳过 ${result.skip_count}`,
      });
    } catch (error) {
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "客商导入预检失败" });
    } finally { setBusy(null); }
  }

  async function commit() {
    if (!batch) return;
    setBusy("commit");
    try {
      const result = await api.commitCounterpartyImport(batch.id, {
        expected_row_version: batch.row_version, preview_hash: batch.preview_hash, reason: commitReason,
      });
      setBatch(result);
      await Promise.all([loadHistory(result.id), onCommitted()]);
      onNotice({ kind: "success", text: `${result.import_key} 已原子提交，共写入 ${result.committed_count} 户客商` });
      setImportKey(nextImportKey());
    } catch (error) {
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "客商导入提交失败" });
    } finally { setBusy(null); }
  }

  function selectTemplate(id: string) {
    setPreparedModel(null);
    setTemplateId(id);
    const template = templates.find((item) => item.id === id);
    if (!template) return;
    setTemplateKey(template.template_key);
    setTemplateName(template.name);
    setTemplateDescription(template.description);
    setMappingText(JSON.stringify(template.mapping, null, 2));
    setFileFormat(template.file_format);
    setBatch(null);
    onNotice({ kind: "success", text: `${template.name} 已应用到当前导入草稿` });
  }

  function newTemplate() {
    setTemplateId("");
    setTemplateKey(`MAPPING-${new Date().toISOString().slice(0, 10).replaceAll("-", "")}`);
    setTemplateName("新字段映射模板");
    setTemplateDescription("用于已核验来源系统的客商主数据迁移");
  }

  async function saveTemplate() {
    let mapping: Record<string, string>;
    try { mapping = parseMapping(mappingText); }
    catch (error) { onNotice({ kind: "error", text: error instanceof Error ? error.message : "字段映射格式不正确" }); return; }
    setBusy("template");
    try {
      const current = templates.find((item) => item.id === templateId);
      const saved = current
        ? await api.updateCounterpartyImportMappingTemplate(current.id, {
          name: templateName, file_format: fileFormat, mapping, description: templateDescription,
          expected_row_version: current.row_version, reason: templateReason,
        })
        : await api.createCounterpartyImportMappingTemplate({
          template_key: templateKey, name: templateName, file_format: fileFormat, mapping,
          description: templateDescription, reason: templateReason,
        });
      const next = await api.counterpartyImportMappingTemplates();
      setTemplates(next); setTemplateId(saved.id);
      onNotice({ kind: "success", text: `${saved.name} 已保存为 v${saved.row_version} 可复用模板` });
    } catch (error) {
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "字段映射模板保存失败" });
    } finally { setBusy(null); }
  }

  async function archiveTemplate() {
    const current = templates.find((item) => item.id === templateId);
    if (!current) return;
    setBusy("template");
    try {
      await api.archiveCounterpartyImportMappingTemplate(current.id, {
        expected_row_version: current.row_version, reason: templateReason,
      });
      setTemplates(await api.counterpartyImportMappingTemplates());
      newTemplate();
      onNotice({ kind: "success", text: `${current.name} 已归档，不再出现在活动模板中` });
    } catch (error) {
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "字段映射模板归档失败" });
    } finally { setBusy(null); }
  }

  async function copyCorrectionDraft() {
    if (!batch) return;
    setBusy("draft");
    try {
      const draft = await api.counterpartyImportCorrectionDraft(batch.id);
      setImportKey(draft.suggested_import_key); setFileName(draft.file_name); setFileFormat(draft.file_format);
      setContent(draft.content); setDuplicateStrategy(draft.duplicate_strategy);
      setMappingText(JSON.stringify(draft.field_mapping, null, 2)); setBatch(null);setLoadedSupplement(null);
      setPreparedModel(null);
      document.getElementById("counterparty-import-builder")?.scrollIntoView({ behavior: "smooth", block: "start" });
      onNotice({ kind: "success", text: `${draft.source_import_key} 已复制为新草稿，请修正后使用新批次编号重新预检` });
    } catch (error) {
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "修正草稿加载失败" });
    } finally { setBusy(null); }
  }

  async function downloadReceipt() {
    if (!batch) return;
    setBusy("receipt");
    try {
      await api.downloadCounterpartyImportReceipt(batch.id, batch.import_key);
      onNotice({ kind: "success", text: `${batch.import_key} 行级回执已下载` });
    } catch (error) {
      onNotice({ kind: "error", text: error instanceof Error ? error.message : "导入回执下载失败" });
    } finally { setBusy(null); }
  }

  return <section className="panel counterparty-import-panel">
    <header className="counterparty-import-head">
      <div><span>MASTER DATA ONBOARDING</span><h2>客商主数据批量导入</h2><p>先冻结文件、映射和逐行预检结果，再显式提交；有错误时整批不落库。</p></div>
      <details className="function-note"><summary>功能说明</summary><p><b>拒绝重复</b>适合首次迁移，发现存量即阻断；<b>跳过存量</b>只新增不存在的主体；<b>覆盖更新</b>按客商编号更新完整主数据。提交前若存量发生变化，整批回滚并要求重新预检。</p></details>
    </header>
    {pendingModelDraft && <section className="counterparty-model-handoff" aria-label="待载入模型供数草稿">
      <h3>收到模型供数草稿，等待确认载入</h3><p>{pendingModelDraft.preparation.model.key} · {pendingModelDraft.preparation.model.version} · {pendingModelDraft.preparation.data_template.length}户。载入会替换本区当前记录、映射和预检结果，{pendingModelDraft.supplement ? "使用携带基线的受控覆盖更新" : "恢复默认拒绝重复"}；如需保留当前内容，请先复制保存。</p>
      <p>{pendingModelDraft.supplement ? `这是受控存量补数，载入完整合并资料、基线v${pendingModelDraft.supplement.baseline.row_version}、空映射和覆盖更新；预检与提交均须通过版本核对。` : "此操作只修改浏览器内导入草稿。覆盖更新会替换完整主数据，不能仅填写缺口后覆盖存量客商。"}</p>
      <button className="primary-button" type="button" disabled={busy!==null} onClick={()=>{try {if(pendingModelDraft.supplement){const supplement=parseSupplementImport(pendingModelDraft.supplement.content);if(!supplement) throw new Error("补数包合同缺失，请重新生成差异预览");applySupplement(supplement,pendingModelDraft.supplement.file_name);}else {applyPreparation(pendingModelDraft.preparation,"model-input-form-draft.json");}setPendingModelDraft(null);}catch(cause){onNotice({kind:"error",text:cause instanceof Error ? cause.message : "草稿载入失败"});}}}>确认载入模型供数草稿</button><button className="secondary" type="button" onClick={()=>setPendingModelDraft(null)}>取消载入，保留当前导入内容</button>
    </section>}
    <div className="counterparty-import-layout">
      <div className="counterparty-import-builder" id="counterparty-import-builder">
        <div className="counterparty-import-fields">
          <label><span>选择 UTF-8 文件</span><input type="file" disabled={busy !== null} accept=".json,.csv,application/json,text/csv" onChange={(event) => void chooseFile(event)} /></label>
          <label><span>批次编号</span><input value={importKey} onChange={(event) => { setImportKey(event.target.value); setBatch(null); }} /></label>
          <label><span>文件格式</span><select value={fileFormat} onChange={(event) => setFileFormat(event.target.value as "json" | "csv")}><option value="json">JSON</option><option value="csv">CSV</option></select></label>
          <label><span>重复策略</span><select value={duplicateStrategy} onChange={(event) => { setDuplicateStrategy(event.target.value as typeof duplicateStrategy); setBatch(null); }}><option value="reject">拒绝重复</option><option value="skip">跳过存量</option><option value="update">覆盖更新</option></select></label>
        </div>
        <p className="counterparty-contract-unit-note">支持普通JSON/CSV、模型供数模板及保存的受控补数包。模型模板分离记录与字段说明；补数包完整保留记录和读取基线，载入后使用覆盖更新及空映射。普通覆盖更新替换完整主数据，不是局部补丁。</p>
        {loadedSupplement && <section className="counterparty-supplement-file" aria-label="已载入受控补数包"><strong>已载入受控补数包 · {loadedSupplement.subjects.length}户</strong><p>文件声明租户：{loadedSupplement.tenant_id}。载入仅检查文件结构，不表示租户授权、基线有效或来源真实；服务端预检重新核对。</p><p>完整记录、基线和补数字段保留在原文中。保持JSON、覆盖更新及空映射，不能将过期包转成普通覆盖记录。</p></section>}
        {preparedModel && <p role="status">模型供数参考：{preparedModel}。此版本说明不是当前目录授权或来源凭证；草稿可继续编辑，正式决策须重新选择授权模型并预检。</p>}
        {contract && <details className="counterparty-contract-catalog">
          <summary><span>标准字段合同</span><small>{contract.contract_version} · {contract.fields.length} 个字段 · 单批最多 {contract.max_rows.toLocaleString()} 行</small></summary>
          <div className="counterparty-contract-policy"><span>门禁：必填值完整率 100%，错误率 0%</span><span>未知字段：保留至扩展字段</span><code title={contract.contract_hash}>合同 {contract.contract_hash.slice(0, 12)}</code></div>
          <p className="counterparty-contract-unit-note">金额字段以人民币元（CNY_yuan）接收，账期以自然日（day）接收；平台不会推断或自动换算来源单位。</p>
          <div className="counterparty-contract-table" role="table" aria-label="客商导入标准字段合同">
            <div className="head" role="row"><span>标准字段</span><span>类型 / 口径</span><span>业务用途</span></div>
            {contract.fields.map((field) => <div role="row" key={field.target_field}>
              <span><b>{field.label}</b><code>{field.target_field}</code>{field.required && <em>必填</em>}</span>
              <span>{field.data_type}{field.unit ? ` · ${field.unit}` : ""}{field.enum_values.length ? <small>{field.enum_values.join(" / ")}</small> : null}</span>
              <span>{field.purpose}</span>
            </div>)}
          </div>
        </details>}
        <section className="counterparty-mapping-workbench">
          <header><div><strong>字段映射模板</strong><p>将来源系统列名转换为平台标准字段，避免每批重复录入；模板变更保留版本与审计证据。</p></div><button className="secondary" onClick={newTemplate}>＋ 新模板</button></header>
          <div className="counterparty-mapping-selector"><label><span>应用已有模板</span><select aria-label="字段映射模板" value={templateId} onChange={(event) => selectTemplate(event.target.value)}><option value="">不使用已有模板</option>{templates.map((item) => <option key={item.id} value={item.id}>{item.name} · v{item.row_version}</option>)}</select></label>{templateId && <code title={templates.find((item) => item.id === templateId)?.mapping_hash}>{templates.find((item) => item.id === templateId)?.mapping_hash.slice(0, 12)}</code>}</div>
          <div className="counterparty-mapping-fields">
            <label><span>模板编号</span><input value={templateKey} disabled={Boolean(templateId)} onChange={(event) => setTemplateKey(event.target.value)} /></label>
            <label><span>模板名称</span><input value={templateName} onChange={(event) => setTemplateName(event.target.value)} /></label>
            <label className="wide"><span>适用说明</span><input value={templateDescription} onChange={(event) => setTemplateDescription(event.target.value)} /></label>
            <label className="wide"><span>模板维护原因</span><input value={templateReason} onChange={(event) => setTemplateReason(event.target.value)} /></label>
          </div>
          <footer><small>保存时会校验目标字段、重复映射和当前模板版本。</small><div>{templateId && <button className="danger-outline" disabled={busy !== null || templateReason.trim().length < 5} onClick={() => void archiveTemplate()}>归档模板</button>}<button className="secondary" disabled={busy !== null || templateKey.trim().length < 3 || templateName.trim().length < 2 || templateDescription.trim().length < 5 || templateReason.trim().length < 5} onClick={() => void saveTemplate()}>{busy === "template" ? "保存中…" : templateId ? "校验版本并更新" : "保存新模板"}</button></div></footer>
        </section>
        <label className="counterparty-import-content"><span>文件内容预览</span><textarea value={content} onChange={(event) => { setContent(event.target.value); setBatch(null);setLoadedSupplement(null); }} placeholder={'JSON 示例：[ { "id": "cp_001", "credit_code": "...", "name": "...", "counterparty_type": "supplier" } ]'} /></label>
        <details className="counterparty-contract-catalog"><summary>从粘贴内容加载模型模板或补数包</summary><p>将整个模型供数模板或补数包JSON粘贴到“文件内容预览”，再解析载入。模型模板提取记录与映射；补数包保留完整原文并设置覆盖更新及空映射。此操作替换当前编辑草稿，不保存模板、不预检、不提交。</p><button className="secondary" disabled={busy !== null || !content.trim()} onClick={loadPreparationFromPreview}>解析预览并载入模型模板或补数包</button></details>
        <div className="counterparty-import-config">
          <label><span>字段映射 JSON</span><textarea value={mappingText} onChange={(event) => { setMappingText(event.target.value); setBatch(null); }} placeholder={'{"供应商编码":"counterparty_id","企业名称":"name"}'} /></label>
          <label><span>预检业务原因</span><textarea value={precheckReason} onChange={(event) => setPrecheckReason(event.target.value)} /></label>
        </div>
        <button className="primary-button" disabled={busy !== null || content.trim().length < 2 || importKey.trim().length < 4 || precheckReason.trim().length < 5} onClick={() => void precheck()}>{busy === "precheck" ? "逐行预检中…" : "执行预检并冻结证据"}</button>
      </div>
      <aside className="counterparty-import-history">
        <div className="counterparty-import-history-filter"><label><span>批次状态</span><select value={historyStatus} onChange={(event) => { setHistoryStatus(event.target.value as typeof historyStatus); setBatch(null); }}><option value="all">全部状态</option><option value="blocked">预检阻断</option><option value="prechecked">预检通过</option><option value="committed">已提交</option></select></label><label className="batch"><span>最近导入批次</span><select value={batch?.id ?? ""} onChange={(event) => setBatch(history.find((item) => item.id === event.target.value) ?? null)}><option value="">选择批次查看证据</option>{history.map((item) => <option key={item.id} value={item.id}>{item.import_key} · {statusLabels[item.status]}</option>)}</select></label></div>
        {batch ? <>
          <div className={`counterparty-import-status ${batch.status}`}><strong>{statusLabels[batch.status]}</strong><code>{batch.preview_hash.slice(0, 12)}</code><small>{batch.file_name} · v{batch.row_version}</small></div>
          <div className="counterparty-import-metrics"><div><span>总行数</span><b>{batch.total_count}</b></div><div><span>新增</span><b>{batch.create_count}</b></div><div><span>更新</span><b>{batch.update_count}</b></div><div><span>跳过</span><b>{batch.skip_count}</b></div><div className={batch.invalid_count ? "danger" : ""}><span>错误</span><b>{batch.invalid_count}</b></div></div>
          {qualityReport ? <section className={`counterparty-quality-report ${qualityReport.gate.passed ? "passed" : "blocked"}`}>
            <header><div><strong>批次数据质量</strong><small>{qualityReport.contract_version}</small></div><b>{qualityReport.gate.passed ? "门禁通过" : "门禁阻断"}</b></header>
            <div className="counterparty-quality-metrics">
              <div><span>必填映射</span><b>{formatRate(qualityReport.required_mapping_coverage_rate)}</b><small>{qualityReport.mapped_required_count}/{qualityReport.required_field_count}</small></div>
              <div><span>必填值完整</span><b>{formatRate(qualityReport.required_value_coverage_rate)}</b><small>要求 100%</small></div>
              <div className={qualityReport.invalid_rate ? "danger" : ""}><span>无效率</span><b>{formatRate(qualityReport.invalid_rate)}</b><small>{qualityReport.invalid_rows}/{qualityReport.total_rows} 行</small></div>
            </div>
            {qualityReport.unmapped_source_fields.length > 0 && <div className="counterparty-quality-unmapped"><span>未映射但已保留</span><div>{qualityReport.unmapped_source_fields.map((field) => <code key={field}>{field}</code>)}</div></div>}
            {qualityReport.issues.length > 0 && <div className="counterparty-quality-issues"><span>聚合问题</span>{qualityReport.issues.map((issue) => <p className={issue.severity} key={`${issue.severity}-${issue.field}-${issue.code}`}><b>{issue.count}×</b><code>{issue.field}</code>{issue.message}</p>)}</div>}
            <footer><span>质量报告 SHA-256</span><code title={qualityReport.report_hash}>{qualityReport.report_hash}</code></footer>
          </section> : <div className="counterparty-quality-legacy"><strong>历史批次未生成当前 V2 质量报告</strong><span>旧口径证据继续保留，但需重新预检后才能进入严格模型验证。</span></div>}
          {qualityReport?.supplement_lineage && <CounterpartySupplementLineage lineage={qualityReport.supplement_lineage}/>}
          <div className="counterparty-import-hashes"><span>原文 SHA-256</span><code>{batch.source_hash}</code><span>预检证据</span><code>{batch.preview_hash}</code></div>
          <div className="counterparty-import-evidence-actions"><button disabled={busy !== null} onClick={() => void downloadReceipt()}>{busy === "receipt" ? "生成回执中…" : "下载行级 CSV 回执"}</button>{batch.status === "blocked" && <button className="warning" disabled={busy !== null} onClick={() => void copyCorrectionDraft()}>{busy === "draft" ? "复制中…" : "复制为修正草稿"}</button>}</div>
          {batch.status === "committed" && onPrepareDecisionDraft && <section className="sandbox-import-origin" aria-label="导入后批量决策"><strong>继续配置模型并批量验证</strong><p>只带入本批次实际新增/更新、未归档且画像仍一致的客商。跳过行和已变化画像会排除；进入后先选择模型并预检，最多100户一组。</p><label><span>决策草稿分组</span><select aria-label="决策草稿分组" disabled={preparingDecision} value={draftOffset} onChange={(event) => setDraftOffset(Number(event.target.value))}>{Array.from({length:Math.max(1,Math.ceil((batch.create_count+batch.update_count)/100))},(_,index) => <option key={index} value={index*100}>第{index+1}组（当前可用客商按顺序分组）</option>)}</select></label><button type="button" disabled={busy !== null || preparingDecision} onClick={() => void prepareDecisionDraft()}>{preparingDecision ? "正在核对来源与当前画像…" : "准备批量决策草稿"}</button></section>}
          {problemRows.length > 0 && <div className="counterparty-import-receipts"><strong>异常与提示（{problemRows.length} 行）</strong>{problemRows.map((item) => <article className={item.errors.length ? "error" : "warning"} key={item.row_number}><header><span>第 {item.row_number} 行</span><b>{actionLabels[item.action]}</b><code>{item.counterparty_id ?? "未识别主体"}</code></header>{item.errors.map((error) => <p key={`${error.field}-${error.code}`}>{error.field}：{error.message}</p>)}{item.warnings.map((warning) => <p key={warning.code}>{warning.message}</p>)}</article>)}</div>}
          {batch.status === "prechecked" && <div className="counterparty-import-commit"><label><span>提交业务原因</span><textarea value={commitReason} onChange={(event) => setCommitReason(event.target.value)} /></label><button className="primary-button" disabled={busy !== null || commitReason.trim().length < 5} onClick={() => void commit()}>{busy === "commit" ? "原子提交中…" : "确认哈希并提交整批"}</button><small>提交将再次核验原文、预检证据及存量客商版本。</small></div>}
        </> : <div className="counterparty-import-empty"><strong>尚未选择预检批次</strong><p>上传文件并执行预检后，逐行错误和提交门禁会显示在这里。</p></div>}
      </aside>
    </div>
  </section>;
}
