import type { DocumentCheckResult, DocumentChecklist } from "./types";

type Definitions = DocumentChecklist["review_checks"];
export type DocumentReviewChoices = Record<string, DocumentCheckResult["status"] | "">;
export type DocumentReviewDecision = "verify" | "needs_supplement" | "reject";

export function documentReviewReadiness(definitions: Definitions, choices: DocumentReviewChoices, comment: string) {
  const keys = definitions.map(item => item.key);
  if (keys.length < 5 || keys.length > 10 || keys.some(key => !key) || new Set(keys).size !== keys.length)
    return { ready: false, canVerify: false, reason: "检查项定义不完整，请重新读取资料清单。" };
  if (keys.some(key => !["pass", "fail", "not_applicable"].includes(choices[key])))
    return { ready: false, canVerify: false, reason: "请逐项核对原件并选择结论，未选择不等于通过。" };
  if (comment.trim().length < 5 || comment.trim().length > 1000)
    return { ready: false, canVerify: false, reason: "请填写5至1000字的本次独立检查意见。" };
  const canVerify = keys.every(key => choices[key] === "pass");
  return { ready: true, canVerify, reason: canVerify ? "已填写全部检查项，提交后仍由服务端核验权限、版本及文件指纹。" : "含不通过或不适用项，可要求补充或驳回，不能核验通过。" };
}

export function buildDocumentReviewDraft(definitions: Definitions, choices: DocumentReviewChoices, comment: string, decision: DocumentReviewDecision, expectedRowVersion: number) {
  const state = documentReviewReadiness(definitions, choices, comment);
  if (!state.ready || decision === "verify" && !state.canVerify) throw new Error(state.reason);
  if (!Number.isInteger(expectedRowVersion) || expectedRowVersion < 1) throw new Error("资料版本无效，请重新读取。");
  return { expected_row_version: expectedRowVersion, decision, comment: comment.trim(), checks: definitions.map(item => ({ key: item.key, label: item.label, status: choices[item.key] as DocumentCheckResult["status"], note: "" })) };
}
