import type { ReleaseReadiness } from "./types";

const preflightTasks = new Map<string, [string, string]>([
  ["runtime_config", ["运行配置", "核对前后端认证方式和当前部署环境。"]],
  ["database_config", ["数据库配置", "确认业务库地址和预期数据库身份。"]],
  ["database_probe", ["数据库连接", "核对数据库身份和迁移版本，再执行只读检查。"]],
  ["oidc_metadata_probe", ["登录服务", "核对 OIDC 签发方及公钥地址，再读取登录服务元数据。"]],
  ["runtime_identity_probe", ["运行版本", "核对运行实例的镜像、提交和迁移版本。"]],
  ["evidence_intake", ["证据摄取", "核对本批原件和摄取清单。恢复操作可能已执行，重试前请确认恢复目标状态。"]],
  ["trust_directory", ["受信目录", "核对独立摘要和同一公钥各编号的撤销状态。"]],
  ["release_readiness", ["就绪报告", "核对报告与本批证据、租户和执行编号是否一致。"]],
  ["deployment_identity", ["部署标识", "核对交付版本与本批部署记录。"]],
  ["preflight_signing", ["预检签名", "请密钥管理员核对签名密钥、有效期及受信目录。"]],
  ["independent_review", ["独立复核", "请独立复核人核对本批就绪报告并出具回执。"]],
  ["docker_toolchain", ["容器工具", "确认执行环境可使用所需的容器工具。"]],
]);

export function preflightActions(keys: string[]) {
  return [...new Set(keys)].flatMap(key => {
    const task = preflightTasks.get(key);
    return task ? [task] : [];
  });
}

export const envelopeMismatchRecovery = "使用本次已校验的摄取清单及对应封套重新生成就绪报告，再执行预检。";

const postgres = new Map<string, [string, string]>([
  ["postgres_execution_scope_missing", ["缺少可复核的场景覆盖", "保留旧报告，重新执行当前完整验收并生成新的 readiness；通过数量不能证明覆盖了当前必需场景。"]],
  ["postgres_execution_scope_invalid", ["场景覆盖信息无效", "返回原始执行记录核对，使用当前执行器重新生成验收及复核材料，不手工补改覆盖信息。"]],
  ["postgres_execution_required_scenario_missing", ["缺少当前必需验收场景", "保留旧原件，使用当前固定套件重新执行完整验收；更新报告或签名时间不能补足未执行场景。"]],
  ["postgres_execution_source_not_clean", ["执行源码未绑定干净提交", "在目标提交的干净受控环境重新执行验收；本机脏源码通过不能放行发布。"]],
  ["postgres_execution_expired", ["实际执行证据已过期", "重新执行完整验收并生成新复核材料；更新报告时间不能延长执行有效期。"]],
  ["postgres_execution_commit_mismatch", ["执行提交与发布目标不一致", "核对实际 HEAD、原始封套与目标提交，在一致的提交重新验收。"]],
  ["postgres_execution_context_missing", ["缺少完整执行上下文", "保留旧报告作为历史记录，使用当前执行器重新生成原始证据。"]],
  ["postgres_execution_check_count_invalid", ["执行证据项缺失或重复", "重新生成完整 readiness，确保只有一项 PostgreSQL 业务验收。"]],
  ["postgres_execution_not_required", ["PostgreSQL 业务验收未列为必需项", "使用当前发布配置重新生成就绪报告，并核对 PostgreSQL 业务验收已列为试点和生产发布的必需项。"]],
  ["postgres_execution_source_changed", ["执行前后源码发生变化", "固定输入后重新执行验收，保留本次失败记录。"]],
  ["postgres_execution_time_future", ["执行时间来自未来", "核对执行环境时钟与时区，再重新生成证据。"]],
  ["postgres_execution_time_invalid", ["执行时间格式或顺序无效", "使用当前执行器生成带时区的实际开始和结束时间。"]],
  ["postgres_execution_source_invalid", ["源码观测信息无效", "重新采集原始执行证据，不手工补写哈希或源码状态。"]],
  ["postgres_execution_run_id_invalid", ["执行标识无效", "使用当前执行器重新运行，保留唯一执行标识。"]],
  ["postgres_execution_not_accepted", ["完整验收尚未通过", "查看原始执行报告，补齐失败、跳过或未执行的场景后重新验收。"]],
]);

const workspace = new Map<string, [string, string]>([
  ["workspace_observation_expired", ["工作区实际观察已过期", "在原受控环境重新执行只读工作区验收，生成新一批证据并重新复核；刷新报告或签名时间不能延长有效期。"]],
  ["workspace_observation_time_future", ["工作区观察时间来自未来", "核对执行环境的时钟和时区，再重新运行只读验收；不要手工修改历史时间。"]],
  ["workspace_observation_time_invalid", ["缺少有效的实际观察时间", "保留旧报告，使用当前执行器重新采集带时区的观察记录，再生成并复核新报告。"]],
  ["workspace_observation_envelope_time_invalid", ["缺少有效的封套生成时间", "核对原始签名封套和采集流程，重新生成完整证据；不要手工补写历史封套。"]],
  ["workspace_observation_after_envelope", ["观察时间晚于封套生成时间", "核对时钟及证据顺序，实际验收完成后再生成新封套，并重新复核整批材料。"]],
  ["workspace_observation_check_count_invalid", ["工作区证据缺失或重复", "核对本批证据目录，重新生成仅含一项工作区验收的完整报告；保留原始失败材料。"]],
  ["readiness_intake_envelope_mismatch", ["就绪报告与摄取封套不一致", envelopeMismatchRecovery]],
  ["workspace_observation_not_run", ["尚未采集工作区验收证据", "在本次客户环境执行只读工作区验收，将结果纳入发布证据后重新运行门禁。"]],
  ["workspace_observation_not_accepted", ["工作区验收尚未通过", "查看原始运行中的失败项，修复后重新执行、生成证据并复核；工作区验收必须保留为必需项。"]],
]);

export function evidenceRemediation(kind: "postgres" | "workspace", codes: readonly string[]) {
  const known = kind === "postgres" ? postgres : workspace;
  const fallback = kind === "postgres"
    ? ["执行证据需要重新核验", "返回原始执行报告检查失败场景和来源，再生成新的复核材料。"]
    : ["工作区证据需要重新核验", "回到原始运行记录核对来源、时间和失败项，再重新采集与复核证据。"];
  const mapped = [...new Set(codes)].map(code => known.get(code));
  const messages = mapped.filter(item => item !== undefined);
  if (!messages.length || mapped.some(item => item === undefined)) {
    return [...messages, fallback];
  }
  return messages;
}

const signoffActions = new Map([
  ["unreadable_signoff_inputs", "签收材料无法核验。请发布负责人检查文件是否可读、JSON 是否有重复字段，并请复核人核对受信目录和独立摘要。请从签发方重新获取有问题的原件。"],
  ["signoff_delivery_summary_unverified", "请核对同一次双来源最终复验的摘要原件及独立确认的 SHA-256；如果摘要过期或与挂载原件不一致，请重新复验。"],
  ["signoff_delivery_summary_digest_mismatch", "请最终复验执行人重新提供原始 JSON，由独立复核人核对另行确认的 SHA-256。不要重新保存 JSON 或从同一下载包补取摘要。"],
  ["signoff_delivery_summary_scope_mismatch", "请发布负责人按本目标、租户、批次、提交及执行编号选取对应的最终复验摘要。"],
  ["signoff_delivery_summary_artifact_mismatch", "请最终复验执行人核对本批归档、签收原件、签名及受信目录是否与复验输入一致。"],
  ["signoff_delivery_summary_time_invalid", "请最终复验执行人核对受控工作流的时间和摘要原件；不要补写时间。"],
  ["signoff_delivery_summary_expired", "最终复验摘要已过期。请最终复验执行人先核对原始证据是否仍有效，再重新复验；原件过期时须重新采集。"],
  ["signoff_summary_intake_mismatch", "最终复验报告的摄取清单摘要与当前发布包不一致。请使用当前发布包对应的摄取证据重新执行双来源复验。"],
  ["signoff_intake_execution_unverified", "生产发布包未绑定客户证据摄取执行。请从已核验的客户执行重新生成摄取清单、就绪报告和发布包，完成对账后再签收。"],
  ["signoff_customer_evidence_mismatch", "发布包与就绪报告的客户证据不一致。请使用同一次摄取的清单和证据重新生成就绪报告与发布包，再重新归档、对账和签收。"],
  ["signoff_intake_not_reconciled", "对账未确认本次摄取清单。请使用当前发布包和对应摄取清单重新对账，再交由签收人复核。"],
]);

export function signoffRemediation(code?: string): string | undefined {
  return code ? signoffActions.get(code) : undefined;
}

const signoffInputGroups = [
  {
    owner: "发布负责人", inputs: [
      ["readiness", "就绪报告"], ["archive", "交付归档"], ["tenant", "租户范围"],
      ["bundle", "发布包"], ["reconciliation", "对账报告"],
    ],
    action: "补齐本目标、同批次的交付原件与租户范围。",
  },
  {
    owner: "签收人", inputs: [["record", "签收记录"], ["signature", "签名封套"]],
    action: "按当前归档和原始对账签收，提供对应原件。",
  },
  {
    owner: "签名信任配置负责人", inputs: [["trust_directory", "受信目录"], ["trust_hash", "独立确认的目录 SHA-256"]],
    action: "提供批准的受信目录；其摘要须通过独立渠道确认。",
  },
  {
    owner: "最终复验执行人", inputs: [["delivery_summary", "双来源最终复验摘要"]],
    action: "提供本批受控复验成功运行的原始 JSON。",
  },
  {
    owner: "独立复核人", inputs: [["delivery_summary_hash", "独立确认的摘要 SHA-256"]],
    action: "通过独立渠道确认本次原始 JSON 的字节摘要。",
  },
] as const;

const signoffInputLabels = new Map<string, string>();
for (const group of signoffInputGroups) {
  for (const [key, label] of group.inputs) signoffInputLabels.set(key, label);
}

export function signoffMissingLabels(keys: readonly string[] = []): string[] {
  return [...new Set(keys)].flatMap(key => signoffInputLabels.get(key) ?? []);
}

export function signoffMissingAssignments(keys: readonly string[] = []): string[] {
  const missing = new Set(keys);
  return signoffInputGroups.flatMap(({owner, inputs, action}) => {
    const labels = inputs.flatMap(([key, label]) => missing.has(key) ? [label] : []);
    return labels.length ? [`${owner}待补：${labels.join("、")}。${action}`] : [];
  });
}

export function postgresScenarioDeficits(evidence: ReleaseReadiness["postgres_execution"]) {
  if (evidence?.status !== "blocked" ||
      !evidence.reason_codes.includes("postgres_execution_required_scenario_missing")) return [];
  return (evidence.missing_scenarios ?? []).filter(row =>
    /^(?:[A-Za-z][A-Za-z0-9_]*::)?test_[A-Za-z0-9_]+$/.test(row.scenario) &&
    Number.isSafeInteger(row.observed) && Number.isSafeInteger(row.required) &&
    row.observed >= 0 && row.observed < row.required
  ).map(({scenario, observed, required}) => ({
    scenario,
    label: scenario === "test_postgres_competing_final_approvals_deliver_once" ? "最终审批并发交付：" : "",
    count: `报告记录 ${observed} / 要求 ${required}`,
  }));
}
