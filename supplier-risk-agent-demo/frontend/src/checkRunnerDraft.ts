import type { PreparationTarget } from "./evidencePreparationGuide";

type Input = "runner" | "oidc" | "backup";
const labels = { runner: "Runner 主配置", oidc: "OIDC 浏览器配置", backup: "备份恢复配置" };
const versions = {
  runner: "customer-evidence-runner-config-v1",
  oidc: "customer-oidc-browser-config-v1",
  backup: "customer-postgres-backup-config-v1",
};

function object(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
}
const ref = (value: unknown) => typeof value === "string" && /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(value);
const sha = (value: unknown) => typeof value === "string" && /^[a-f0-9]{40}$/.test(value);
const pathName = (value: string) => value.split(/[/\\]/).at(-1);
function read(raw: string | undefined, kind: Input, issues: string[]) {
  try {
    const value = object(JSON.parse(raw ?? ""));
    if (value.config_version === versions[kind]) return value;
  } catch { /* Never render raw parser errors or file contents. */ }
  issues.push(`${labels[kind]}未提供、无法读取或版本不符。`);
  return null;
}

const envRef = (value: unknown) => typeof value === "string" && /^[A-Z][A-Z0-9_]{0,127}$/.test(value) &&
  !["EVIDENCE_ED25519_PRIVATE_KEY", "RISK_PLATFORM_SMOKE_TOKEN", "GH_TOKEN"].includes(value);

function httpsEndpoint(value: unknown, path?: string) {
  if (typeof value !== "string" || !/^https:\/\//.test(value) || /[\s\\?#<>]/.test(value)) return null;
  try {
    const url = new URL(value);
    const host = url.hostname.toLowerCase();
    const normalized = host.replace(/\.$/, "");
    if (url.username || url.password || !normalized || normalized === "localhost" ||
        normalized.endsWith(".localhost") || /^(127|0)\./.test(normalized) ||
        /^\[(?:::|::1|::ffff:(?:7f[0-9a-f]{2}|0):[0-9a-f]+)\]$/.test(normalized) ||
        (path !== undefined && url.pathname !== path)) return null;
    return url;
  } catch { return null; }
}

// Compare declared paths only. Symlinks, mounts, and existence belong to the Runner.
function declaredPath(value: unknown): string[] | null {
  if (typeof value !== "string" || !value || /[\u0000<>]/.test(value)) return null;
  const drive = /^[a-z]:[/\\]/i.test(value);
  if (!drive && !value.startsWith("/")) return null;
  const parts: string[] = [];
  const tail = drive ? value.slice(3) : value;
  for (const segment of (drive ? tail.split(/[/\\]/) : tail.split("/"))) {
    if (!segment || segment === ".") continue;
    if (segment === "..") parts.pop();
    else parts.push(drive ? segment.toLowerCase() : segment);
  }
  return parts.length ? [drive ? value.slice(0, 2).toLowerCase() : "/", ...parts] : null;
}

function checkBackupDeclarations(backup: Record<string, unknown>, issues: string[]) {
  const source = object(backup.source_identity), restore = object(backup.restore_identity);
  const identifier = (value: unknown) => typeof value === "string" && /^[A-Za-z_][A-Za-z0-9_-]{0,62}$/.test(value);
  const cluster = (value: unknown) => typeof value === "string" && /^[0-9]{1,20}$/.test(value) && /[1-9]/.test(value);
  if (![source, restore].every(row => cluster(row.cluster_id) && identifier(row.database) && identifier(row.role))) {
    issues.push("请填写源库和隔离恢复库的实际集群编号、数据库名和操作角色。");
  } else if (BigInt(source.cluster_id as string) === BigInt(restore.cluster_id as string) && source.database === restore.database) {
    issues.push("源库和恢复库不能声明为同一集群的同一数据库；更换角色不会隔离数据库。");
  }
  if (!envRef(backup.source_url_env) || !envRef(backup.restore_url_env) || backup.source_url_env === backup.restore_url_env) {
    issues.push("源库和恢复库须分别引用两个专用连接变量，请勿填写连接串。");
  }
  const target = object(backup.restore_target);
  if (!ref(target.host) || !ref(target.database) || target.schema !== "public") {
    issues.push("请填写隔离恢复目标引用，恢复 schema 须为 public。");
  }
  const paths = [backup.source_objects_path, backup.restore_objects_path, backup.archive_path].map(declaredPath);
  const overlap = (left: string[], right: string[]) => left.every((part, index) => part === right[index]);
  if (paths.some(path => path === null)) {
    issues.push("源附件、恢复附件和归档须使用非根目录的绝对路径。");
  } else if (paths.some((left, i) => left && paths.slice(i + 1).some(right =>
    right && (overlap(left, right) || overlap(right, left))))) {
    issues.push("源附件、恢复附件和归档路径不能相同或相互嵌套。");
  }
}

export function checkRunnerDraft(raw: Partial<Record<Input, string>>, target: PreparationTarget, includeBackup: boolean, workspaceUrl = "") {
  const issues: string[] = [];
  const skipped: string[] = [];
  const runner = read(raw.runner, "runner", issues);
  if (!runner) return { issues, skipped };
  const needsBackup = target === "production" || includeBackup;
  const identity = object(runner.deployment_identity);
  if (runner.target !== target) issues.push("Runner 目标与当前选择不一致。");
  if (!ref(runner.tenant_id) || !ref(runner.release_batch_id)) issues.push("请填写已批准的租户和预分配的发布批次。");
  if ((runner.commit_sha !== "workflow-commit" && !sha(runner.commit_sha)) || identity.commit_sha !== runner.commit_sha) {
    issues.push("Runner 与部署声明须使用相同的提交绑定。");
  }
  if (runner.execution_id !== "workflow-execution" &&
      !(typeof runner.execution_id === "string" && /^gha-[1-9][0-9]{0,19}-[1-9][0-9]{0,19}$/.test(runner.execution_id))) {
    issues.push("请填写工作流执行标记或有效的运行尝试编号。");
  }
  if (!ref(identity.migration_head) || typeof identity.image_digest !== "string" || !/^sha256:[a-f0-9]{64}$/.test(identity.image_digest)) {
    issues.push("请填写实际部署的镜像摘要和迁移版本。");
  }
  const adapters = object(runner.adapters);
  const hasBackup = Object.hasOwn(adapters, "backup");
  if (hasBackup !== needsBackup) issues.push("Runner 的备份配置与本次选择的验收范围不一致。");
  for (const kind of ["oidc", "workspace", "backup"] as const) {
    if (kind === "backup" && !needsBackup) continue;
    const argv = object(adapters[kind]).argv;
    if (!Array.isArray(argv) || !argv.length || argv.some(arg => typeof arg !== "string" || !arg.trim())) {
      issues.push(`${{ oidc: "OIDC", workspace: "同源工作区", backup: "备份恢复" }[kind]}适配器缺少有效调用配置。`);
    }
  }
  const oidcAdapter = object(adapters.oidc);
  const oidcArgs = oidcAdapter.argv;
  if (Array.isArray(oidcArgs) && oidcArgs.slice(1).some(arg => typeof arg === "string" && pathName(arg) === "customer_oidc_browser_adapter.cjs")) {
    const oidc = read(raw.oidc, "oidc", issues);
    if (oidc) {
      const app = httpsEndpoint(oidc.app_url, "/");
      const issuer = httpsEndpoint(oidc.issuer);
      if (!app || !issuer || app.hostname.replace(/\.$/, "") === issuer.hostname.replace(/\.$/, "") && app.port === issuer.port) {
        issues.push("OIDC 平台须使用有效 HTTPS 根地址，身份服务须使用不同源的 HTTPS 地址。");
      }
      if (!ref(oidc.client_id) || !ref(oidc.environment)) issues.push("请填写 OIDC 客户端和环境引用。");
      const workspaceArgs = object(adapters.workspace).argv;
      if (Array.isArray(workspaceArgs) && workspaceArgs.slice(1).some(arg => typeof arg === "string" &&
          (arg === "scripts.customer_workspace_adapter" || pathName(arg) === "customer_workspace_adapter.py"))) {
        if (!workspaceUrl) skipped.push("未填写工作区 API 地址，未检查其与 OIDC 平台是否同源。");
        else {
          const workspace = httpsEndpoint(workspaceUrl, "/api/v1");
          if (!app || !workspace || app.hostname.endsWith(".") ||
              app.hostname !== workspace.hostname.replace(/\.$/, "") || app.port !== workspace.port) {
            issues.push("工作区 API 须使用与 OIDC 平台同源的 HTTPS 地址，路径为 /api/v1。");
          }
        }
      }
      const selectors = object(oidc.selectors);
      if (Object.keys(selectors).length !== 3 || !["username", "password", "submit"].every(key => {
        const value = selectors[key];
        return typeof value === "string" && value.length > 0 && value.length <= 256;
      })) issues.push("请填写账号、密码和提交按钮的三个选择器。");
      const accounts = object(oidc.accounts);
      const specs = [["operator", "risk_manager"], ["limited", "relationship_manager"], ["other_tenant", "risk_manager"]];
      if (!specs.every(([key]) => {
        const account = object(accounts[key]);
        return envRef(account.username_env) && envRef(account.password_env);
      })) issues.push("OIDC 账号配置须引用专用环境变量；不要填写凭据或复用签名、探针和 GitHub 变量。");
      const subjects = new Set();
      if (!specs.every(([key, role]) => {
        const account = object(accounts[key]);
        if (!ref(account.subject) || subjects.has(account.subject) || !ref(account.tenant_id) || account.role !== role) return false;
        subjects.add(account.subject);
        return key === "other_tenant" ? account.tenant_id !== runner.tenant_id : account.tenant_id === runner.tenant_id;
      })) issues.push("OIDC 须匹配 Runner 租户、两个主租户角色和一个异租户角色，三个账号的主体须不同。");
      const timeout = oidcAdapter.timeout_seconds ?? 300;
      const refresh = oidc.refresh_timeout_seconds;
      if (typeof timeout !== "number" || !Number.isInteger(timeout) || timeout > 3600 ||
          typeof refresh !== "number" || !Number.isInteger(refresh) || refresh < 1 || refresh >= timeout) {
        issues.push("OIDC 刷新等待窗口须小于 Runner 的总超时。");
      }
    }
  } else if (Array.isArray(oidcArgs)) skipped.push("自定义 OIDC 适配器的配置请在受控 Runner 核验。");
  if (needsBackup && hasBackup) {
    const adapter = object(adapters.backup);
    const args = adapter.argv;
    if (Array.isArray(args) && args.some(arg => typeof arg === "string" &&
        (arg === "scripts.customer_postgres_backup_adapter" || pathName(arg) === "customer_postgres_backup_adapter.py"))) {
      const backup = read(raw.backup, "backup", issues);
      if (backup) {
        checkBackupDeclarations(backup, issues);
        if (!ref(backup.migration_head) || backup.migration_head !== identity.migration_head) {
          issues.push("备份配置的迁移版本须与 Runner 部署声明一致。");
        }
        const outer = adapter.timeout_seconds ?? 300, inner = backup.timeout_seconds;
        if (typeof outer !== "number" || !Number.isInteger(outer) || outer > 3600 ||
            typeof inner !== "number" || !Number.isInteger(inner) || inner < 1 || outer < 2 * inner) {
          issues.push("Runner 备份总超时至少要覆盖两次数据库工具超时。");
        }
      }
    } else if (Array.isArray(args)) skipped.push("自定义备份适配器的配置请在受控 Runner 核验。");
  }
  return { issues, skipped };
}

export function runnerDraftHandoff(target: PreparationTarget, includeBackup: boolean,
  result: ReturnType<typeof checkRunnerDraft>) {
  return [
    "# 客户 Runner 草稿核对记录",
    "",
    `选择范围：${target === "production" ? "生产" : "试点"}；${target === "production" || includeBackup ? "含备份恢复" : "不含备份恢复"}。`,
    "本记录仅供修订交接，未绑定发布批次，不是静态预检报告、验收证据或发布授权。",
    "",
    "## 需修正",
    ...(result.issues.length ? result.issues.map(issue => `- ${issue}`) : ["- 已检查项未发现冲突。"]),
    "",
    "## 仍须核对",
    ...result.skipped.map(item => `- ${item}`),
    "- 在批准提交和受控 Runner 上执行 Customer Evidence 的 mode=check，核对实际路径、工具、凭据注入和部署版本。",
    "- 按批准范围另行执行真实依赖验收；备份恢复须事先批准隔离空目标和执行窗口。",
    "",
  ].join("\n");
}
