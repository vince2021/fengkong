"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { validateConfig, main } = require("../scripts/customer_oidc_browser_adapter.cjs");

function fixture() {
  const env = { CUSTOMER_EXECUTION_ID: "run-1", CUSTOMER_EVIDENCE_TENANT_ID: "tenant-a", CUSTOMER_EVIDENCE_TARGET: "pilot" };
  const config = { config_version: "customer-oidc-browser-config-v1", app_url: "https://app.example", issuer: "https://id.example/realm",
    environment: "customer-pilot", client_id: "platform-console", refresh_timeout_seconds: 90,
    selectors: { username: "input[name=username]", password: "input[name=password]", submit: "button[type=submit]" }, accounts: {} };
  for (const [kind, tenant, role] of [["operator", "tenant-a", "risk_manager"], ["limited", "tenant-a", "relationship_manager"], ["other_tenant", "tenant-b", "risk_manager"]]) {
    const prefix = kind.toUpperCase();
    config.accounts[kind] = { subject: "subject-" + kind, tenant_id: tenant, role, username_env: prefix + "_USER", password_env: prefix + "_PASSWORD" };
    env[prefix + "_USER"] = "local-synthetic-" + kind;
    env[prefix + "_PASSWORD"] = "credential-never-in-output";
  }
  return { config, env };
}

test("customer config requires complete identities and HTTPS", () => {
  const { config, env } = fixture();
  assert.equal(validateConfig(config, env).issuer, "https://id.example/realm");
});

test("reject the same credential pair even when accounts reference separate secrets", () => {
  const { config, env } = fixture();
  env.OTHER_TENANT_USER = env.OPERATOR_USER;
  assert.throws(() => validateConfig(config, env), {message: "browser_check_failed"});
  env.OTHER_TENANT_PASSWORD = "different-synthetic-value";
  assert.doesNotThrow(() => validateConfig(config, env));
});

for (const field of ["environment", "client_id", "app_url", "issuer"]) {
  for (const value of [undefined, null, 42, true, [], {}]) {
    test("reject missing or non-string " + field + ":" + String(value), () => {
      const { config, env } = fixture(); config[field] = value;
      assert.throws(() => validateConfig(config, env));
    });
  }
}
for (const field of ["subject", "tenant_id", "username_env", "password_env"]) {
  for (const value of [undefined, null, 42, true, [], {}]) {
    test("reject non-string account " + field + ":" + String(value), () => {
      const { config, env } = fixture(); config.accounts.other_tenant[field] = value;
      assert.throws(() => validateConfig(config, env));
    });
  }
}
for (const [name, mutate] of [
  ["same tenant", c => { c.accounts.other_tenant.tenant_id = "tenant-a"; }],
  ["wrong primary tenant", c => { c.accounts.operator.tenant_id = "tenant-c"; }],
  ["same identity", c => { c.accounts.other_tenant.subject = c.accounts.operator.subject; }],
  ["wrong role", c => { c.accounts.limited.role = "risk_manager"; }],
  ["inline password", c => { c.accounts.operator.password = "never-inline"; }],
  ["extra config", c => { c.token = "never-inline"; }],
  ["bad selector", c => { c.selectors.submit = false; }],
  ["local customer URL", c => { c.app_url = "https://127.0.0.1"; }],
  ["plain HTTP", c => { c.app_url = "http://app.example"; }],
  ["URL credentials", c => { c.app_url = "https://user:password@app.example"; }],
  ["URL query", c => { c.issuer += "?secret=value"; }],
  ["app path", c => { c.app_url += "/app"; }],
  ["same origin", c => { c.issuer = c.app_url + "/oidc"; }],
  ["boolean timeout", c => { c.refresh_timeout_seconds = true; }],
  ["zero timeout", c => { c.refresh_timeout_seconds = 0; }],
  ["unbounded timeout", c => { c.refresh_timeout_seconds = 3601; }],
]) test("reject " + name, () => {
  const { config, env } = fixture(); mutate(config);
  assert.throws(() => validateConfig(config, env));
});

test("rehearsal requires a separate target and loopback URLs", () => {
  const { config, env } = fixture();
  config.app_url = "http://127.0.0.1:61001"; config.issuer = "http://127.0.0.1:61002";
  assert.throws(() => validateConfig(config, env, true));
  env.CUSTOMER_EVIDENCE_TARGET = "rehearsal";
  assert.equal(validateConfig(config, env, true).app_url, config.app_url);
  assert.throws(() => validateConfig(config, env));
  config.issuer = "https://id.example";
  assert.throws(() => validateConfig(config, env, true));
});

for (const host of ["127.0.0.2", "127.9.8.7", "0.0.0.0", "localhost", "localhost.", "login.localhost", "[::1]", "[::ffff:127.0.0.1]"]) {
  test("reject customer loopback host " + host, () => {
    const { config, env } = fixture(); config.app_url = "https://" + host;
    assert.throws(() => validateConfig(config, env));
  });
}

test("opaque references cannot end with a newline", () => {
  const { config, env } = fixture(); config.client_id += "\n";
  assert.throws(() => validateConfig(config, env));
});

for (const key of ["CUSTOMER_EXECUTION_ID", "CUSTOMER_EVIDENCE_TENANT_ID", "OPERATOR_PASSWORD"]) test("reject missing " + key, () => {
  const { config, env } = fixture(); delete env[key];
  assert.throws(() => validateConfig(config, env));
});

for (const name of ["EVIDENCE_ED25519_PRIVATE_KEY", "RISK_PLATFORM_SMOKE_TOKEN", "GH_TOKEN"]) {
  for (const field of ["username_env", "password_env"]) {
    test("reject reserved secret as " + field + ": " + name, () => {
      const { config, env } = fixture();
      config.accounts.operator[field] = name;
      Object.defineProperty(env, name, { get() { assert.fail("reserved secret read"); } });
      assert.throws(() => validateConfig(config, env), { message: "browser_check_failed" });
    });
  }
}

test("CLI refuses existing output and does not leak configuration", async () => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), "oidc-adapter-contract-"));
  try {
    const { config, env } = fixture();
    env.CUSTOMER_OIDC_BROWSER_CONFIG = path.join(temp, "config.json");
    env.CUSTOMER_EVIDENCE_OUTPUT = path.join(temp, "result.json");
    fs.writeFileSync(env.CUSTOMER_OIDC_BROWSER_CONFIG, JSON.stringify(config));
    fs.writeFileSync(env.CUSTOMER_EVIDENCE_OUTPUT, "original-evidence");
    let output = "";
    const original = process.stdout.write;
    process.stdout.write = value => { output += value; return true; };
    try { assert.equal(await main(env, []), 2); } finally { process.stdout.write = original; }
    assert.equal(fs.readFileSync(env.CUSTOMER_EVIDENCE_OUTPUT, "utf8"), "original-evidence");
    assert.deepEqual(JSON.parse(output), { adapter: "blocked", reason_code: "oidc_browser_configuration_or_output_invalid" });
    assert.ok(!output.includes(temp) && !output.includes("credential-never-in-output"));
  } finally { fs.rmSync(temp, { recursive: true }); }
});

test("CLI rejects symlink config before launching a browser", async () => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), "oidc-adapter-contract-"));
  try {
    const { config, env } = fixture();
    fs.writeFileSync(path.join(temp, "config.json"), JSON.stringify(config));
    fs.symlinkSync(path.join(temp, "config.json"), path.join(temp, "link.json"));
    env.CUSTOMER_OIDC_BROWSER_CONFIG = path.join(temp, "link.json");
    env.CUSTOMER_EVIDENCE_OUTPUT = path.join(temp, "result.json");
    assert.equal(await main(env, []), 2);
    assert.equal(fs.existsSync(env.CUSTOMER_EVIDENCE_OUTPUT), false);
  } finally { fs.rmSync(temp, { recursive: true }); }
});
