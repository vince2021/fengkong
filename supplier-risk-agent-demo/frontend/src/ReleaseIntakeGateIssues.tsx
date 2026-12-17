import type { ReleaseReadiness } from "./types";
import { envelopeMismatchRecovery } from "./releaseEvidenceRemediation";

export const intakeManifestSelectionAction = "摄取清单与选定摘要不一致。请使用本次摄取输出的清单和摘要重新检查。";
export const expiredIntakeAction = "客户证据摄取清单或封套已过期。请在客户受控环境重新取得有效证据，重新摄取并生成就绪报告。";
export const unverifiedIntakeTimestampAction = "无法核验摄取清单的生成时间。请核对受控环境的时钟和时区，用本批次原件重新摄取，再生成就绪报告。";
export const unrecognizedIntakeAction = "摄取目录含非约定条目，本批未发布证据封套。请将静态预检报告等其他文件另存，只用约定证据文件重新摄取。";
export const staticCheckIntakeAction = "摄取目录混入了静态预检报告，本批未发布证据封套。请将报告留在实施简报中，只用本次获批实际执行生成的证据重新摄取。";

const guidance = new Map([
  ["intake_manifest_selection_mismatch", intakeManifestSelectionAction],
  ["intake_evidence_expired", expiredIntakeAction],
  ["intake_timestamp_unverified", unverifiedIntakeTimestampAction],
  ["intake_unrecognized_input", unrecognizedIntakeAction],
  ["intake_static_check_input", staticCheckIntakeAction],
  ["readiness_intake_envelope_mismatch", `就绪报告与摄取封套不一致。${envelopeMismatchRecovery}`],
  ["intake_backup_migration_mismatch", "备份恢复库的迁移版本与发布目标不一致。请核对恢复环境和部署版本，并按实际验收结果重新摄取。"],
  ["intake_not_accepted", "未取得本目标已通过的摄取清单。请在受控环境核对摄取结果，补齐失败项后重新生成报告。"],
  ["intake_target_mismatch", "摄取目标不匹配。请选用本次发布目标的清单。"],
  ["intake_entries_invalid", "接收条目无效或重复。请核对原始清单及条目来源。"],
  ["intake_entries_missing", "摄取清单未接收全部必需材料。请按接入准备清单补齐。"],
  ["intake_entries_conflict", "接收状态与缺失或无效条目矛盾。请重新复核整批摄取结果。"],
  ["intake_execution_unverified", "未确认实际执行编号。请按当次执行重新摄取，再生成报告并重跑预检。"],
  ["intake_validation_failed", "摄取清单未通过校验。请在受控环境核对原件及签名。"],
  ["intake_batch_mismatch", "摄取批次与报告不一致或缺失。请用同一有效发布批次重新生成报告。"],
]);

export function releaseIntakeGateActions(readiness: ReleaseReadiness, target: "pilot" | "production"): string[] {
  if (!["ready", "blocked", "incomplete"].includes(readiness.status)) return [];
  const gate = readiness.current_gate?.[target];
  if (!gate || gate.passed) return [];
  return [...new Set((gate.intake_reason_codes ?? []).map(code =>
    guidance.get(code) ?? "摄取检查存在未识别的问题，请核对受控环境的门禁输出。"))];
}

export function ReleaseIntakeGateIssues({ readiness }: { readiness: ReleaseReadiness }) {
  const groups = (["pilot", "production"] as const).flatMap(target => {
    const items = releaseIntakeGateActions(readiness, target);
    return items.length ? [{ target, items }] : [];
  });
  if (!groups.length) return null;
  return <section className="release-intake-gate-issues" aria-label="本次摄取检查阻断原因">
    {groups.map(({ target, items }) => <div key={target}>
      <h3>{target === "pilot" ? "试点" : "生产"}摄取检查阻断</h3>
      <ul>{items.map(item => <li key={item}>{item}</li>)}</ul>
    </div>)}
  </section>;
}
