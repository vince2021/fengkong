import { expect, it } from "vitest";
import { checkRunnerDraft, runnerDraftHandoff } from "./checkRunnerDraft";
import { customerRunnerStarter } from "./evidencePreparationGuide";

it("checks matching production drafts and reports mismatched companion files without copying their values", () => {
  const runner = customerRunnerStarter("production");
  runner.tenant_id = "test-tenant";
  runner.release_batch_id = "test-batch";
  runner.deployment_identity.image_digest = "sha256:" + "a".repeat(64);
  runner.deployment_identity.migration_head = "test-head";
  const oidc = {
    config_version: "customer-oidc-browser-config-v1", refresh_timeout_seconds: 180,
    app_url: "https://workspace.example", issuer: "https://identity.example/realms/test",
    client_id: "test-web", environment: "test-env",
    selectors: {username: "#login", password: "#pass", submit: "#go"},
    accounts: {
      operator: {username_env: "TEST_OPERATOR_USER", password_env: "TEST_OPERATOR_PASSWORD", subject: "test-operator", tenant_id: "test-tenant", role: "risk_manager"},
      limited: {username_env: "TEST_LIMITED_USER", password_env: "TEST_LIMITED_PASSWORD", subject: "test-limited", tenant_id: "test-tenant", role: "relationship_manager"},
      other_tenant: {username_env: "TEST_OTHER_USER", password_env: "TEST_OTHER_PASSWORD", subject: "test-other", tenant_id: "test-isolated", role: "risk_manager"},
    },
  };
  const backup = {
    config_version: "customer-postgres-backup-config-v1", migration_head: "test-head", timeout_seconds: 120,
    source_url_env: "TEST_SOURCE_DSN", restore_url_env: "TEST_RESTORE_DSN",
    source_identity: {cluster_id: "100", database: "private-source", role: "test-reader"},
    restore_identity: {cluster_id: "100", database: "test-restore", role: "test-restore-role"},
    restore_target: {host: "test-host", database: "test-restore", schema: "public"},
    source_objects_path: "/test/private-source", restore_objects_path: "/test/restore", archive_path: "/test/archive",
  };
  const files = {runner: JSON.stringify(runner), oidc: JSON.stringify(oidc), backup: JSON.stringify(backup)};
  expect(checkRunnerDraft(files, "production", false, "https://workspace.example/api/v1")).toEqual({issues: [], skipped: []});
  expect(checkRunnerDraft(files, "production", false).skipped.join()).toContain("未检查");
  const wrongOrigin = checkRunnerDraft(files, "production", false, "https://different.example/api/v1");
  expect(wrongOrigin.issues).toEqual(["工作区 API 须使用与 OIDC 平台同源的 HTTPS 地址，路径为 /api/v1。"]);
  const unsafe = checkRunnerDraft({...files, oidc: JSON.stringify({...oidc, app_url: "https://127.0.0.1",
    accounts: {...oidc.accounts, operator: {...oidc.accounts.operator, password_env: "GH_TOKEN"}}})}, "production", false);
  expect(unsafe.issues).toEqual([
    "OIDC 平台须使用有效 HTTPS 根地址，身份服务须使用不同源的 HTTPS 地址。",
    "OIDC 账号配置须引用专用环境变量；不要填写凭据或复用签名、探针和 GitHub 变量。",
  ]);
  const backupIssues = checkRunnerDraft({...files, backup: JSON.stringify({...backup,
    restore_url_env: backup.source_url_env,
    restore_identity: {...backup.restore_identity, cluster_id: "0100", database: backup.source_identity.database},
    archive_path: "/test/restore/../private-source/nested",
  })}, "production", false).issues;
  expect(backupIssues).toEqual([
    "源库和恢复库不能声明为同一集群的同一数据库；更换角色不会隔离数据库。",
    "源库和恢复库须分别引用两个专用连接变量，请勿填写连接串。",
    "源附件、恢复附件和归档路径不能相同或相互嵌套。",
  ]);
  expect(backupIssues.join()).not.toContain("private-source");
  const notes = runnerDraftHandoff("production", false, {issues: backupIssues, skipped: wrongOrigin.skipped});
  expect(notes).toContain("生产；含备份恢复");
  expect(notes).toContain("未绑定发布批次");
  expect(notes).toContain("mode=check");
  expect(notes).toContain("不能相同或相互嵌套");
  for (const privateValue of ["private-source", "test-batch", "TEST_SOURCE_DSN", "different.example"]) {
    expect(notes).not.toContain(privateValue);
  }
  oidc.accounts.other_tenant.tenant_id = runner.tenant_id;
  backup.migration_head = "private-other-head";
  const mismatched = checkRunnerDraft({...files, oidc: JSON.stringify(oidc), backup: JSON.stringify(backup)}, "production", false);
  expect(mismatched.issues).toHaveLength(2);
  expect(mismatched.issues.join()).toContain("异租户");
  expect(mismatched.issues.join()).toContain("迁移版本");
  expect(mismatched.issues.join()).not.toContain("private-other-head");
  expect(checkRunnerDraft({...files, backup: undefined}, "production", false).issues.join()).toContain("备份恢复配置未提供");
  expect(checkRunnerDraft(files, "pilot", false).issues.join()).toContain("备份配置与本次选择");
});
