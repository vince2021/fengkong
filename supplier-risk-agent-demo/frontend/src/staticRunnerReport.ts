import type { PreparationTarget } from "./evidencePreparationGuide";

import actionCatalog from "./staticRunnerActions.json";

type Scope = { target: PreparationTarget; tenant: string; batch: string; execution: string; commit: string };
const reference = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/;
const digest = /^[a-f0-9]{64}$/;
const groups = [
  { label: "配置与执行范围", owner: "客户环境管理员", prefix: /^(config_|workflow_binding_|runner_controlled_config_)/, keys: ["workflow_output_directory", "target", "tenant_id", "release_batch_id", "execution_id", "source", "commit_sha", "deployment_identity", "deployment_commit", "adapters"] },
  { label: "签名与信任目录", owner: "交付负责人、客户信任管理员", prefix: /^(signing_|trust_|ci_signing$)/ },
  { label: "OIDC 与同源工作区", owner: "客户身份管理员、平台实施人", prefix: /^(oidc_|workspace_)/ },
  { label: "备份恢复配置", owner: "客户数据库和存储负责人", prefix: /^backup_/ },
  { label: "其他检查", owner: "Runner 管理员" },
];

function object(value: unknown): Record<string, unknown> | undefined {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : undefined;
}

export async function staticRunnerPreview(raw: string, scope: Scope) {
  if (![scope.tenant, scope.batch].every(value => reference.test(value)) ||
      !/^gha-[1-9][0-9]{0,19}-[1-9][0-9]{0,19}$/.test(scope.execution) || !/^[a-f0-9]{40}$/.test(scope.commit)) {
    return { status: "scope" } as const;
  }
  let wrapper;
  try { wrapper = object(JSON.parse(raw)); } catch { return { status: "invalid" } as const; }
  const report = object(wrapper?.configuration);
  if (wrapper?.mode !== "check" || !report || report.purpose !== "runner_configuration_diagnostic" ||
      wrapper.adapters_executed !== false || wrapper.release_authorized !== false || wrapper.safe_for_upload !== false ||
      wrapper.deployment_performed !== false || report.adapters_executed !== false || report.release_authorized !== false ||
      report.external_checks_performed !== false || !Array.isArray(report.failed) ||
      !report.failed.every(key => typeof key === "string" && /^[a-z0-9_]{1,128}$/.test(key)) ||
      !Array.isArray(report.checks) || new Set(report.failed).size !== report.failed.length ||
      wrapper.status !== report.status || report.status !== (report.failed.length ? "blocked" : "configured")) {
    return { status: "invalid" } as const;
  }
  if (typeof report.scope_hash !== "string" || !digest.test(report.scope_hash)) return { status: "unbound" } as const;
  if (!globalThis.crypto?.subtle) return { status: "unavailable" } as const;
  // Same ASCII field validation and sorted key order as the Python canonical form.
  const input = JSON.stringify({
    commit_sha: scope.commit, execution_id: scope.execution, purpose: "runner-diagnostic-scope-v1",
    release_batch_id: scope.batch, target: scope.target, tenant_id: scope.tenant,
  });
  const hash = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(input))),
    byte => byte.toString(16).padStart(2, "0")).join("");
  if (hash !== report.scope_hash) return { status: "mismatch" } as const;
  const counts = groups.map(({label, owner}) => ({label, owner, count: 0}));
  for (const key of report.failed) {
    const index = groups.findIndex(group => group.keys?.includes(key) || group.prefix?.test(key));
    counts[index < 0 ? counts.length - 1 : index].count++;
  }
  const remaining = new Set<string>(report.failed);
  const actions = actionCatalog.actions.flatMap(({keys, label, owner, action}) => {
    const count = keys.filter(key => remaining.delete(key)).length;
    return count ? [{label, owner, action, count}] : [];
  });
  if (remaining.size) actions.push({ ...actionCatalog.fallback, count: remaining.size });
  const pendingBackup = ["workflow_backup_authorization", "backup_restore_authorization"].some(
    key => !(report.failed as unknown[]).includes(key) && (report.checks as unknown[]).some(value => {
      const row = object(value);
      return row?.key === key && row.status === "not_configured" && row.required === false;
    }),
  );
  return { status: "matched", target: scope.target, batch: scope.batch, execution: scope.execution,
    counts: counts.filter(row => row.count), actions, pendingBackup } as const;
}

export type MatchedStaticRunnerPreview = Extract<Awaited<ReturnType<typeof staticRunnerPreview>>, { status: "matched" }>;
