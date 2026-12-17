import type { ReleaseReadiness } from "./types";
import type { MatchedStaticRunnerPreview } from "./staticRunnerReport";
import { expiredIntakeAction, intakeManifestSelectionAction, releaseIntakeGateActions, staticCheckIntakeAction, unrecognizedIntakeAction, unverifiedIntakeTimestampAction } from "./ReleaseIntakeGateIssues";
import { evidenceRemediation, postgresScenarioDeficits, signoffMissingAssignments, signoffRemediation } from "./releaseEvidenceRemediation";

export type PreparationTarget = "pilot" | "production";
export function preparationBatchLabel(readiness: ReleaseReadiness): string {
  const batch = readiness.release_batch_id;
  return batch && /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(batch) ? batch : "未提供";
}
const guidance:Record<string,{owner:string;materials:string;entry:string}> = {
  postgres_schema:{owner:"平台实施 / 数据库负责人",materials:"目标提交、迁移头及真实 PostgreSQL 结构检查报告。",entry:"既有迁移与结构门禁"},
  postgres_business:{owner:"平台测试 / 数据库负责人",materials:"当前固定套件的完整逐项执行原件、源码观测、实际时间与签名封套。",entry:"既有 PostgreSQL 业务执行器及证据摄取"},
  container_smoke:{owner:"平台实施 / 客户运维",materials:"目标镜像摘要、启动记录及实际 API readiness 结果。",entry:"既有容器启动验收"},
  oidc_e2e:{owner:"客户身份管理员 / 测试负责人",materials:"OIDC discovery、HTTPS 同源地址、测试角色矩阵和客户受控浏览器执行结果；账号令牌通过 secret store 注入。",entry:"既有客户 runner 的 OIDC adapter；输入 oidc-e2e.payload.json"},
  workspace_smoke:{owner:"客户实施 / 测试负责人",materials:"租户、批次、目标提交及真实运行工作区只读检查结果。",entry:"既有客户 runner 的 workspace adapter；输入 workspace-smoke.payload.json"},
  backup_restore:{owner:"客户数据库 / 存储负责人及独立复核人",materials:"源库与独立空恢复目标、对象保留策略、RTO/RPO及本次备份授权；真实恢复和回放结果。数据库凭据通过 secret store 注入。",entry:"既有客户 runner 的 backup adapter；输入 backup-restore.payload.json，真实执行前单独授权"},
  deployment_identity:{owner:"客户运维 / 发布负责人",materials:"实际镜像 digest、40位代码提交与迁移头的绑定证据。",entry:"既有部署身份采集与版本绑定检查"},
};
const intakeKind = new Map([["oidc_e2e", "oidc"], ["workspace_smoke", "workspace"], ["backup_restore", "backup"]]);

export function preparationGateLabel(readiness: ReleaseReadiness, target: PreparationTarget) {
  const gate = readiness.current_gate?.[target];
  if (readiness.status === "stale") return "当前报告已过期，不能放行；用有效原件重新生成就绪报告并复验。";
  if (!gate || !["ready", "blocked", "incomplete"].includes(readiness.status)) return "当前报告未能复核";
  return gate.passed ? "当前报告检查通过，尚需发布流程复核" : "当前报告检查阻断，不能放行";
}

export const preparationHandoffSteps = [
  "依赖验收：先在客户受控 runner 做 mode=check；获批后再执行 mode=execute，备份须另行授权。",
  "受控交接：工件模式下载本次成功尝试的候选请求；文件模式从批准记录取得批次及原始签名文件。两种来源不要混填。",
  "独立复核：核对本次租户、批次、部署版本和证据签名，保留准备验收记录及独立复核回执。",
  "最终交付：续办、归档和对账完成后，若此交付要求后置签收，由客户另行签署并提交双来源最终复验。准备阶段的验收记录不能替代后置签收。",
] as const;

export function customerRunnerStarter(target: PreparationTarget, includePilotBackup = false) {
  return {
    config_version: "customer-evidence-runner-config-v1",
    target,
    tenant_id: "<approved-tenant-id>",
    release_batch_id: "<preallocated-release-batch-id>",
    execution_id: "workflow-execution",
    source: "customer-controlled-ci",
    commit_sha: "workflow-commit",
    deployment_identity: {
      image_digest: "sha256:<approved-image-digest>",
      commit_sha: "workflow-commit",
      migration_head: "<approved-migration-head>",
    },
    adapters: {
      oidc: {argv: ["node", "/absolute/project/scripts/customer_oidc_browser_adapter.cjs"], timeout_seconds: 600},
      workspace: {argv: ["python", "-m", "scripts.customer_workspace_adapter"], timeout_seconds: 120},
      ...(target === "production" || includePilotBackup ? {
        backup: {argv: ["/absolute/project-python", "-m", "scripts.customer_postgres_backup_adapter"], timeout_seconds: 3600},
      } : {}),
    },
  };
}

export function preparationRunnerSteps(target: PreparationTarget) {
  return [
    { title: "在受控工作流检查配置", detail: "打开 Customer Evidence，选择 mode=check。从批准记录填写目标、租户和批次，使用获批提交。此模式不连接客户依赖。" },
    { title: "下载报告并分派待办", detail: "用本次尝试摘要中的下载链接，或选择名称以本次执行编号结尾的静态工件（格式：customer-evidence-static-check-gha-运行编号-尝试次数）。用其中的 runner-static-check.json 生成简报，并核对范围；若本次没有工件，查看本次日志，不使用上次报告。" },
    { title: "获批后执行真实依赖验收", detail: target === "production"
        ? "解决阻断后使用 mode=execute。生产必须验收备份恢复；先批准独立空恢复目标与执行窗口，再勾选 authorize_backup。"
        : "解决阻断后使用 mode=execute。先确认试点是否含备份；配置了备份时，须先批准独立空恢复目标与执行窗口，再勾选 authorize_backup。" },
    { title: "客户执行人员：交付本次成功运行的候选请求", detail: "等整个来源工作流成功结束，再下载 customer-evidence-request-gha-运行编号-尝试次数，解压取得 customer-artifact-request.json。请求指向同次正式证据工件；若运行失败或请求未上传，请查看本次摘要，不使用旧请求或将静态报告当成证据。" },
    { title: "发布负责人：为本次发布选定交接方式", detail: "使用工件时，将解压出的请求作为 JSON 对象填入 release_options.customer_artifact_request，选择 customer_evidence_source=artifact，并从独立批准记录确认来源工作流编号。走受控文件交接时，选择 customer_evidence_source=files，填写批准批次 release_batch_id 和对应文件路径，移除候选请求。两条路径均须通过签名核验与独立发布复核。" },
  ];
}

const productionExecutionNotice = "生产摄取清单未能确认实际执行编号；请按本次执行重新摄取并生成报告，再发起预检。";

function matchingIntake(readiness: ReleaseReadiness, target: PreparationTarget) {
  const intake = readiness.intake;
  const batch = preparationBatchLabel(readiness);
  if (["ready", "blocked", "incomplete"].includes(readiness.status) && batch !== "未提供"
      && intake?.target === target && intake.release_batch_id === batch) return intake;
  return undefined;
}

function intakeTimeIssue(readiness: ReleaseReadiness, target: PreparationTarget) {
  const codes = readiness.current_gate?.[target].intake_reason_codes;
  if (codes?.includes("intake_evidence_expired")) return expiredIntakeAction;
  if (codes?.includes("intake_timestamp_unverified")) return unverifiedIntakeTimestampAction;
  return undefined;
}

export function preparationIntakeActions(readiness: ReleaseReadiness, target: PreparationTarget, notice: string | null) {
  if (readiness.intake && !matchingIntake(readiness, target)) return [];
  // A stale batch can still carry old missing/invalid diagnostics. Those are
  // for the gate history, not work to assign from the preparation checklist.
  if (matchingIntake(readiness, target) && intakeTimeIssue(readiness, target)) return [];
  return releaseIntakeGateActions(readiness, target).filter(action => action !== notice);
}

export function preparationIntakeNotice(readiness: ReleaseReadiness, target: PreparationTarget) {
  if (!["ready", "blocked", "incomplete"].includes(readiness.status)) return null;
  const intake = readiness.intake;
  if (!intake) return "当前报告未附客户摄取清单；请先确认本目标是否已执行摄取。";
  if (!intake.target) return "现有摄取清单无法确定目标；请核对原始清单及预检目标。";
  if (intake.target !== target) return "当前报告仅附另一目标的摄取清单；请取得本目标的清单。";
  if (readiness.current_gate?.[target].intake_reason_codes?.includes("intake_manifest_selection_mismatch")) {
    return intakeManifestSelectionAction;
  }
  if (!matchingIntake(readiness, target)) return "无法确认摄取清单与当前报告属于同一批次；请核对原始清单与报告的发布批次。";
  const timeIssue = intakeTimeIssue(readiness, target);
  if (timeIssue) return timeIssue;
  if (intake.status === "invalid") {
    if (readiness.current_gate?.[target].intake_reason_codes?.includes("intake_static_check_input")) return staticCheckIntakeAction;
    if (readiness.current_gate?.[target].intake_reason_codes?.includes("intake_unrecognized_input")) return unrecognizedIntakeAction;
    return "本目标摄取批次未通过，无法确认任何条目已接收，不能据此进入发布复核。";
  }
  if (target === "production" && intake.execution_bound !== true) return productionExecutionNotice;
  return null;
}

export function preparationIntakeReference(readiness: ReleaseReadiness, target: PreparationTarget): string | undefined {
  const intake = matchingIntake(readiness, target);
  if (intakeTimeIssue(readiness, target) || !intake || (intake.status !== "passed" && intake.status !== "warning")
      || (target === "production" && intake.execution_bound !== true)) return undefined;
  const hash = intake.manifest_hash;
  return hash && /^[a-f0-9]{64}$/.test(hash) ? hash : undefined;
}

export function preparationOptionalBackup(readiness: ReleaseReadiness, target: PreparationTarget) {
  const specs = readiness.evidence_requirements?.filter(item => item.key === "backup_restore") ?? [];
  if (target !== "pilot" || specs.length !== 1 || specs[0].pilot_required || !specs[0].production_required) return null;
  const intake = matchingIntake(readiness, target);
  let status = "尚无法确认本批试点的可选备份状态，请核对同批试点摄取清单。";
  if (intake && intakeTimeIssue(readiness, target)) {
    status = "当前摄取清单的时效未通过检查，请用有效原件复验。";
  } else if (intake && (intake.status === "passed" || intake.status === "warning")) {
    const accepted = intake.accepted.filter(kind => kind === "backup").length;
    const missing = intake.missing.includes("backup");
    const invalid = intake.invalid.includes("backup");
    const backupRows = readiness.checks.filter(row => row.key === "backup_restore");
    if (backupRows.length === 1 && backupRows[0].freshness_issue) {
      status = "可选备份证据已过期或时间无法核验；若试点约定需要此项，请核对原件并安排重新验收。";
    } else if (accepted === 1 && !missing && !invalid) {
      status = "本批试点的可选备份已摄取接收；回到原件核验恢复结果和批准记录。";
    } else if (!accepted && invalid && !missing) {
      status = "本批试点的可选备份未被接收；如试点约定需要此项，请核对原件后重新摄取。";
    } else if (!accepted && !invalid) {
      status = "本批试点的摄取清单未记录可选备份；如试点约定需要此项，请安排受控验收。";
    }
  }
  return {
    title: "备份恢复（试点可选，生产必需）",
    status,
    action: "如需执行，由客户数据库或存储负责人确认独立空恢复目标，另行取得本次恢复授权。摄取状态不代表恢复验收通过。",
  };
}

export function evidencePreparation(readiness: ReleaseReadiness, target: PreparationTarget) {
  const usable=["ready","blocked","incomplete"].includes(readiness.status);
  const requirements=readiness.evidence_requirements ?? [];
  const matchedIntake = matchingIntake(readiness, target);
  const intakeTimeBlock = matchedIntake && intakeTimeIssue(readiness, target);
  const intake = intakeTimeBlock ? undefined : matchedIntake;
  return requirements.filter(item=>item.pilot_required || target==="production" && item.production_required).map(item=>{
    const rows=readiness.checks.filter(check=>check.key===item.key);
    const row=rows.length===1 ? rows[0] : undefined;
    const freshnessIssue = row?.freshness_issue === "missing_timestamp"
      && target === "pilot" && !row.provenance?.signature ? undefined : row?.freshness_issue;
    const repeatedRequirement=requirements.filter(other=>other.key===item.key).length!==1;
    const recordedPass=!repeatedRequirement && usable && !freshnessIssue && row?.status==="passed" && row.passed===true;
    const currentEvidence = item.key === "postgres_business" ? readiness.postgres_execution
      : item.key === "workspace_smoke" ? readiness.workspace_observation : undefined;
    const currentBlocked = currentEvidence?.status === "blocked";
    const postgresOptional = item.key === "postgres_business" && currentBlocked
      && currentEvidence.reason_codes.length === 1 && currentEvidence.reason_codes[0] === "postgres_execution_not_required";
    const workspaceNotCollected = item.key === "workspace_smoke" && row?.status === "not_run"
      && row.passed === false && currentBlocked
      && currentEvidence.reason_codes.includes("workspace_observation_not_run");
    const kind = intakeKind.get(item.key);
    const intakeInvalid = Boolean(kind && intake?.invalid.includes(kind));
    const scopeRejected = kind && ((intakeInvalid && intake?.scope_rejected?.includes(kind))
      || (row?.status === "invalid" && row.passed === false && row.reason === "customer_evidence_scope_not_supported"));
    const intakeMissing = Boolean(kind && intake?.missing.includes(kind));
    const timeIssue = kind ? intakeTimeBlock : undefined;
    const intakeBatchBlocked = Boolean(kind && intake?.status === "invalid");
    const backupMigrationMismatch = kind === "backup" && intakeBatchBlocked
      && readiness.current_gate?.[target].intake_reason_codes?.includes("intake_backup_migration_mismatch");
    const intakeUnconfirmed = Boolean(kind && !intake?.accepted.includes(kind));
    const intakeExecutionUnconfirmed = Boolean(kind && intake && target === "production" && intake.execution_bound !== true);
    const needsFollowup = !recordedPass || currentBlocked || intakeInvalid || intakeMissing || intakeBatchBlocked || intakeUnconfirmed || intakeExecutionUnconfirmed || Boolean(timeIssue);
    const remediation: string[] = [];
    if (freshnessIssue === "expired") {
      remediation.push("从下方验收入口重新采集有效证据；客户证据须从受控环境重新摄取。保留既有原件，不修改时间或重签旧结果。");
    } else if (freshnessIssue === "invalid_timestamp") {
      remediation.push("核对原件时间、时区与执行主机时钟，取得有效原件后重新摄取和复验。");
    } else if (freshnessIssue === "missing_timestamp") {
      remediation.push("从受控来源取回包含生成时间和时区的原始封套并重新生成就绪报告；原件无法核验时重新采集，不补写时间。");
    } else if (readiness.status === "stale") {
      remediation.push("先核对这项原件是否仍在有效期内；有效原件可在同一发布范围内复用，无法核验时重新采集。");
    }
    if (usable && currentEvidence?.status === "blocked") {
      remediation.push(...evidenceRemediation(item.key === "postgres_business" ? "postgres" : "workspace",
        currentEvidence.reason_codes).map(([title, action]) => `${title}：${action}`));
      if (item.key === "postgres_business" && row && !repeatedRequirement) {
        remediation.push(...postgresScenarioDeficits(readiness.postgres_execution).map(({scenario, label, count}) =>
          `必验缺项：${label}${scenario}（${count}）`));
      }
    }
    if (timeIssue) remediation.push(timeIssue);
    else if (usable && scopeRejected) remediation.push("保留演练或其他不适用范围的原件，请由客户负责方在受控环境实际执行并重新摄取。");
    else if (backupMigrationMismatch) remediation.push("核对恢复环境和部署版本，并按实际验收结果重新摄取备份证据。");
    else if (intakeInvalid) remediation.push("本目标摄取拒绝了该项：核对原始执行、目标范围与签名；修正后按受控入口重新摄取，再复核整批材料。");
    else if (intakeMissing) remediation.push("本目标摄取缺少该项：由负责方提供实际执行原件并重新摄取，不沿用旧通过记录。");
    else if (intakeBatchBlocked) remediation.push("本批清单未通过校验：核对来源、执行编号和明细摘要；重新验证整批，未必需要重跑本项。");
    else if (usable && intakeUnconfirmed) remediation.push(intake
      ? "本目标清单没有确认接收该项：核对摄取明细及原件，再复核本批材料。"
      : "尚无本目标的摄取清单：先取得同目标、同批次的实际摄取结果，再判断是否需要重跑。");
    else if (intakeExecutionUnconfirmed) remediation.push(productionExecutionNotice);
    let state: string;
    if (repeatedRequirement) state = "验收规范重复，需复核";
    else if (freshnessIssue === "expired") state = "证据已过期，需重新采集";
    else if (freshnessIssue === "invalid_timestamp") state = "证据时间无效，需核对原件";
    else if (freshnessIssue === "missing_timestamp") state = "缺少原证据生成时间，需核对原件";
    else if (!usable) state = "未取得当前有效报告";
    else if (timeIssue) state = "本目标摄取时效未通过，需复验";
    else if (scopeRejected) state = "证据范围不适用，待客户环境验收";
    else if (backupMigrationMismatch) state = "备份恢复库的迁移版本与发布目标不一致";
    else if (rows.length === 0) state = "报告缺少该项记录";
    else if (rows.length > 1) state = "记录重复，需复核";
    else if (workspaceNotCollected) state = "尚未采集工作区验收证据";
    else if (postgresOptional) state = "报告未将 PostgreSQL 验收列为必需项，需重新生成报告";
    else if (currentBlocked) state = recordedPass
      ? "原报告记录通过，当前复核已阻断，需重新验收"
      : "当前复核已阻断，需重新验收";
    else if (intakeInvalid) state = "本目标摄取无效，需复核";
    else if (intakeMissing) state = "本目标缺少摄取材料";
    else if (intakeBatchBlocked) state = "本目标摄取批次未通过，需复核清单";
    else if (recordedPass && intakeUnconfirmed) state = "原报告记录通过，本目标摄取尚未确认";
    else if (recordedPass && intakeExecutionUnconfirmed) state = "原报告记录通过，生产执行编号未确认";
    else if (recordedPass) state = "报告记录通过，仍需发布复核";
    else if (row?.status === "passed_with_degradation") state = "存在降级，需复核";
    else if (row?.status === "not_run") state = "尚未执行";
    else state = "未通过或证据无效";
    return {...item,...(guidance[item.key] ?? {owner:"发布负责人",materials:"核对当前验收规范并补充材料要求。",entry:"既有受控证据摄取入口"}),recordedPass,needsFollowup,state,remediation,freshness_issue: freshnessIssue};
  });
}
export function preparationDeliveryNotes(readiness: ReleaseReadiness, target: PreparationTarget): string[] {
  const chain = readiness.release_chain;
  if (!chain || !["ready", "blocked", "incomplete"].includes(readiness.status)
      || chain.target !== target || chain.batch_status !== "aligned"
      || preparationBatchLabel(readiness) === "未提供" || chain.batch_id !== readiness.release_batch_id) {
    return ["未能确认本目标同批次的交付复核状态，请在受控流程核对原件。"];
  }
  const notes = [];
  const preflight = chain.preflight;
  const preflightAligned = preflight.target === target && preflight.release_batch_id === chain.batch_id;
  if (preflight.status === "ready" && preflightAligned && preflight.customer_evidence !== false) {
    if (target === "production" && (preflight.signature?.trust_status !== "verified"
        || preflight.trust_directory?.status !== "verified")) {
      notes.push("本批预检有就绪记录，但尚未确认生产要求的受信签名及信任目录。发布负责人应核对原件与独立批准的目录摘要。");
    } else {
      notes.push("本批预检记录已就绪；仍须核对独立复核回执和最终发布门禁。");
    }
  } else {
    notes.push("本批客户预检尚未通过或未确认；先核对客户证据、受信目录及预检报告。");
    if (preflight.status === "ready" && !preflightAligned) {
      notes.push("预检记录未明确绑定本目标和本批次；请用本批就绪报告重新执行预检。");
    }
  }
  const chainHours = chain.evidence_max_age_hours;
  if (typeof chainHours === "number" && Number.isInteger(chainHours) && chainHours >= 1 && chainHours <= 168) {
    notes.push(`当前交付链复核采用 ${chainHours} 小时的证据有效期；原始证据时间不会因重新导出而刷新。`);
  }
  const signoff = chain.final_acceptance;
  if (signoff?.status === "verified") {
    notes.push(signoff.verification === "pinned_dual_source_summary"
      ? "本批后置签收的受信签名已核验，固定的双来源摘要与原件一致；仍须独立确认发布授权。"
      : signoff.verification === "trusted_signature"
      ? "本批后置签收的材料与受信签名已核验；请留存原件引用，仍须独立确认发布授权。"
      : "本批后置签收仅核验材料绑定，未确认受信签名。");
  } else if (signoff?.policy === "dual_source") {
    notes.push("本批要求双来源最终复验。请核对受信签收原件和独立确认的复验摘要 SHA-256。");
  } else if (signoff?.policy === "signed" || signoff?.policy === "required") {
    notes.push("本批要求后置签收，当前尚未核验通过；先核对原始对账、签收记录及签名要求。");
  } else if (signoff?.status === "blocked" || signoff?.status === "incomplete") {
    notes.push("本批已配置后置签收但尚未核验通过；请核对原始对账和签收材料。");
  } else {
    notes.push("本批未确认后置签收结果；按交付约定确认是否需要独立签收。");
  }
  if (signoff?.status === "incomplete" && signoff.reason_code === "missing_signoff_inputs") {
    const assignments = signoffMissingAssignments(signoff.missing);
    notes.push(...(assignments.length ? assignments : ["发布负责人请核对本批签收原件及挂载清单，确认待补项。"]));
  }
  if (signoff?.status === "blocked") {
    const action = signoffRemediation(signoff.reason_code);
    if (action) notes.push(action);
  }
  const hours = signoff?.evidence_max_age_hours;
  if (typeof hours === "number" && Number.isInteger(hours) && hours >= 1 && hours <= 168) {
    notes.push(`后置签收核验采用 ${hours} 小时的证据有效期。`);
  }
  return notes;
}

const handoffRecordFields = [
  "客户租户与批准提交",
  "部署镜像摘要与迁移版本",
  "静态预检运行及尝试次数",
  "真实依赖验收及摄取清单",
  "备份恢复授权与恢复报告（试点按约定，生产必需）",
  "冻结交接摘要与独立复核回执",
  "续办工件、发布 ID 与原始对账",
  "后置签收及最终复验（按交付要求）",
] as const;

export function matchedRunnerForPreparation(readiness: ReleaseReadiness, target: PreparationTarget,
  report?: MatchedStaticRunnerPreview | null) {
  const batch = preparationBatchLabel(readiness);
  return report?.target === target && (batch === "未提供" || batch === report.batch) ? report : null;
}

function staticRunnerHandoffLines(runnerSummary: MatchedStaticRunnerPreview): string[] {
  return [
    `目标：${runnerSummary.target === "pilot" ? "试点" : "生产"}`,
    `预检批次：${runnerSummary.batch}；工作流执行编号：${runnerSummary.execution}`,
    "报告范围与填写的预期值匹配；请回到受控运行核实来源。本节不是正式证据。",
    ...runnerSummary.counts.map(row => `- ${row.label}：${row.count} 项 · 建议负责方：${row.owner}`),
    ...(runnerSummary.counts.length ? [] : ["- 报告未列必需阻断项。"]),
    ...(runnerSummary.actions.length ? [
      "", "### 阻断处理清单", "",
      ...runnerSummary.actions.map(row => `- ${row.label}：${row.count} 项 · 建议负责方：${row.owner}。下一步：${row.action}`),
    ] : []),
    ...(runnerSummary.pendingBackup ? ["- 备份授权待确认：先批准独立空恢复目标和执行窗口。"] : []),
  ];
}

export function staticRunnerHandoffMarkdown(report: MatchedStaticRunnerPreview): string {
  return ["# 客户静态预检待办", "", ...staticRunnerHandoffLines(report), ""].join("\n");
}

export function preparationMarkdown(readiness:ReleaseReadiness,target:PreparationTarget, staticReport?: MatchedStaticRunnerPreview | null):string {
  const items=evidencePreparation(readiness,target).sort((a,b)=>Number(b.needsFollowup)-Number(a.needsFollowup));
  const intakeNotice = preparationIntakeNotice(readiness,target);
  const intakeReference = preparationIntakeReference(readiness, target);
  const optionalBackup = preparationOptionalBackup(readiness, target);
  const runnerSummary = matchedRunnerForPreparation(readiness, target, staticReport);
  const intakeActions = preparationIntakeActions(readiness, target, intakeNotice);
  return [
    "# 客户接入材料准备清单",
    "",
    `目标：${target === "pilot" ? "试点" : "生产"}`,
    `原报告发布批次：${preparationBatchLabel(readiness)}`,
    `原报告时间：${readiness.generated_at ?? "未提供"}`,
    `报告检查：${preparationGateLabel(readiness, target)}`,
    ...(readiness.status === "stale" || items.some(row => row.freshness_issue) ? ["证据更新后重新生成就绪报告，执行本目标的预检及正式门禁；若交付材料已冻结，按本次有效证据重新复核、归档和签收。"] : []),
    ...(intakeNotice ? [intakeNotice] : []),
    ...(intakeActions.length ? ["", "## 当前目标的摄取阻断", ...intakeActions.map(action => `- ${action}`)] : []),
    ...(intakeReference ? [`本目标同批摄取清单 SHA-256（仅供查找原件）：${intakeReference}`] : []),
    "",
    "本清单仅用于准备与交接，不是验收证据或发布授权。报告记录通过仍须当前完整门禁、签名来源和独立批准复核。",
    "",
    "先明确目标提交、租户、发布批次、受控 runner、公钥目录及独立批准渠道传递的目录哈希。凭据只通过 secret store 注入，不写入清单。",
    "",
    "## 客户依赖验收入口",
    ...preparationRunnerSteps(target).map(({ title, detail }, index) => `${index + 1}. ${title}：${detail}`),
    "",
    ...(runnerSummary ? [
      "## 本地核对的静态预检待办",
      "",
      ...staticRunnerHandoffLines(runnerSummary),
      "",
    ] : []),
    ...(items.length ? [] : ["未取得当前验收规范，不能推断待补项。", ""]),
    ...items.flatMap(item => [
      `## ${item.label}`,
      `- 当前记录：${item.state}`,
      `- 建议负责方：${item.owner}`,
      `- 需准备：${item.materials}`,
      `- 验收入口：${item.entry}`,
      `- 验收封套：${item.artifact}`,
      ...item.remediation.map(action => `- 处理建议：${action}`),
      "",
    ]),
    ...(optionalBackup ? [`## ${optionalBackup.title}`, "", optionalBackup.status, optionalBackup.action, ""] : []),
    "## 本批交付复核提示",
    ...preparationDeliveryNotes(readiness, target).map(note => `- ${note}`),
    "",
    "## 本批实施留档",
    "",
    "在客户受控工单补齐下列引用。按实填写未提供、未执行或对应工件；报告记录不会自动填作客户结果。",
    "",
    ...handoffRecordFields.map(field => `- ${field}：未提供`),
    "",
    "## 执行与独立批准",
    ...preparationHandoffSteps.map((step, index) => `${index + 1}. ${step}`),
    "",
    "静态配置通过不代表依赖连接成功；本机结果不能补作客户证据。",
    "",
  ].join("\n");
}
