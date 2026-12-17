/* Real browser adapter for customer_evidence_runner; never creates approval. */
"use strict";
const fs = require("node:fs");
const crypto = require("node:crypto");

const CHECKS = ["login", "pkce_callback", "token_refresh", "logout", "role_matrix", "tenant_isolation"];
const reference = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/;
const envName = /^[A-Z][A-Z0-9_]{0,127}$/;
const nonLoginSecrets = new Set(["EVIDENCE_ED25519_PRIVATE_KEY", "RISK_PLATFORM_SMOKE_TOKEN", "GH_TOKEN"]);
function ensure(value) { if (!value) throw new Error("browser_check_failed"); }
function opaque(value) { return typeof value === "string" && value.trim() === value && reference.test(value); }
function object(value) { return value !== null && typeof value === "object" && !Array.isArray(value); }

function endpoint(value, rehearsal, root = false) {
  ensure(typeof value === "string" && value.length > 0 && value.trim() === value);
  const url = new URL(value);
  ensure(!url.username && !url.password && !url.search && !url.hash);
  const host = url.hostname.replace(/\.$/, "");
  const local = ["localhost", "[::1]", "[::]"].includes(host) || host.endsWith(".localhost") ||
    /^(127|0)\./.test(host) || /^\[::ffff:(7f[0-9a-f]{2}:|0:)/i.test(host);
  ensure(rehearsal ? url.protocol === "http:" && url.hostname === "127.0.0.1" : url.protocol === "https:" && !local);
  if (root) ensure(url.pathname === "/");
  return url.href.replace(/\/$/, "");
}

function validateConfig(config, env, rehearsal = false) {
  ensure(object(config) && config.config_version === "customer-oidc-browser-config-v1");
  ensure(!Object.keys(config).some(key => !["config_version", "app_url", "issuer", "client_id", "environment", "accounts", "selectors", "refresh_timeout_seconds"].includes(key)));
  ensure(opaque(config.environment) && opaque(config.client_id));
  ensure(opaque(env.CUSTOMER_EXECUTION_ID) && opaque(env.CUSTOMER_EVIDENCE_TENANT_ID));
  ensure(rehearsal ? env.CUSTOMER_EVIDENCE_TARGET === "rehearsal" : ["pilot", "production"].includes(env.CUSTOMER_EVIDENCE_TARGET));
  const app = endpoint(config.app_url, rehearsal, true), issuer = endpoint(config.issuer, rehearsal);
  ensure(app !== issuer && new URL(app).origin !== new URL(issuer).origin);
  ensure(Number.isInteger(config.refresh_timeout_seconds) && config.refresh_timeout_seconds >= 1 && config.refresh_timeout_seconds <= 3600);
  ensure(object(config.selectors) && Object.keys(config.selectors).sort().join(",") === "password,submit,username");
  ensure(Object.values(config.selectors).every(value => typeof value === "string" && value.length > 0 && value.length <= 256));
  ensure(object(config.accounts) && Object.keys(config.accounts).sort().join(",") === "limited,operator,other_tenant");
  const loginPairs = [];
  for (const [kind, role] of [["operator", "risk_manager"], ["limited", "relationship_manager"], ["other_tenant", "risk_manager"]]) {
    const account = config.accounts[kind];
    ensure(object(account) && Object.keys(account).sort().join(",") === "password_env,role,subject,tenant_id,username_env");
    ensure(account.role === role && opaque(account.subject) && opaque(account.tenant_id));
    for (const key of ["username_env", "password_env"]) {
      const name = account[key];
      ensure(typeof name === "string" && name.trim() === name && envName.test(name) && !nonLoginSecrets.has(name));
      ensure(typeof env[name] === "string" && env[name].trim());
    }
    const username = env[account.username_env], password = env[account.password_env];
    ensure(!loginPairs.some(pair => pair[0] === username && pair[1] === password));
    loginPairs.push([username, password]);
  }
  ensure(config.accounts.operator.tenant_id === env.CUSTOMER_EVIDENCE_TENANT_ID && config.accounts.limited.tenant_id === env.CUSTOMER_EVIDENCE_TENANT_ID);
  ensure(config.accounts.other_tenant.tenant_id !== env.CUSTOMER_EVIDENCE_TENANT_ID);
  ensure(new Set(Object.values(config.accounts).map(account => account.subject)).size === 3);
  return { ...config, app_url: app, issuer };
}

// A page changing origin may temporarily have no evaluable document. Use a
// Node timer for best-effort diagnostics, independent of that page lifecycle.
async function withDeadline(operation, ms) {
  let timer;
  try {
    return await Promise.race([
      Promise.resolve().then(operation),
      new Promise((_, reject) => { timer = setTimeout(() => reject(new Error("operation_timeout")), ms); }),
    ]);
  } finally {
    clearTimeout(timer);
  }
}

async function runBrowser(config, env, rehearsal = false) {
  config = validateConfig(config, env, rehearsal);
  const checks = Object.fromEntries(CHECKS.map(name => [name, "not_run"]));
  const payload = { schema_version: rehearsal ? "oidc-browser-rehearsal-v1" : "oidc-e2e-evidence-v1",
    passed: false, environment: config.environment, test_run_id: env.CUSTOMER_EXECUTION_ID,
    tenant_id: env.CUSTOMER_EVIDENCE_TENANT_ID, checks };
  if (rehearsal) payload.evidence_scope = "local-synthetic-rehearsal";
  let browser, active = "login", logoutStep = "not_started", logoutPage, operatorPage;
  try {
    const { chromium } = require("playwright");
    browser = await chromium.launch({ headless: true, ...(env.CUSTOMER_OIDC_BROWSER_EXECUTABLE ? { executablePath: env.CUSTOMER_OIDC_BROWSER_EXECUTABLE } : {}) });
    const first = await browser.newContext();
    const discovery = await first.request.get(config.issuer + "/.well-known/openid-configuration", { timeout: 15000, maxRedirects: 0 });
    ensure(discovery.status() === 200);
    const metadata = await discovery.json();
    ensure(metadata.issuer === config.issuer);
    for (const name of ["authorization_endpoint", "token_endpoint", "end_session_endpoint"]) {
      ensure(endpoint(metadata[name], rehearsal) && new URL(metadata[name]).origin === new URL(config.issuer).origin);
    }
    const sessions = {};
    async function login(kind, context) {
      const page = await context.newPage();
      if (kind === "operator") operatorPage = page;
      page.setDefaultTimeout(15000);
      const observation = { authorization: null, callback: null, exchange: false, refresh: 0, logout: false, logoutCallback: false, appIdentityReady: false };
      page.on("request", request => {
        const url = new URL(request.url());
        if (url.origin + url.pathname === metadata.authorization_endpoint) observation.authorization = url;
        if (url.origin === config.app_url && url.pathname === "/auth/callback") observation.callback = url;
        if (url.origin === config.app_url && url.pathname === "/auth/logout-callback") observation.logoutCallback = true;
        if (request.url() === metadata.token_endpoint && request.method() === "POST") {
          const body = new URLSearchParams(request.postData() || "");
          if (body.get("grant_type") === "authorization_code" && observation.authorization && observation.callback) {
            const challenge = crypto.createHash("sha256").update(body.get("code_verifier") || "").digest("base64url");
            const auth = observation.authorization.searchParams, callback = observation.callback.searchParams;
            observation.exchange = /^[A-Za-z0-9._~-]{43,128}$/.test(body.get("code_verifier") || "") && auth.get("code_challenge_method") === "S256" &&
              challenge === auth.get("code_challenge") && body.get("code") === callback.get("code") &&
              !!body.get("code") && auth.get("response_type") === "code" && !!auth.get("state") && auth.get("state") === callback.get("state") &&
              auth.get("client_id") === config.client_id && body.get("client_id") === config.client_id &&
              auth.get("redirect_uri") === config.app_url + "/auth/callback" &&
              body.get("redirect_uri") === config.app_url + "/auth/callback";
          }
        }
        if (url.origin + url.pathname === metadata.end_session_endpoint) observation.logout = true;
      });
      page.on("response", response => {
        const request = response.request();
        const url = new URL(response.url());
        if (url.origin === config.app_url && url.pathname === "/api/v1/auth/me" && response.status() === 200) observation.appIdentityReady = true;
        if (request.url() === metadata.token_endpoint && response.status() === 200 &&
            new URLSearchParams(request.postData() || "").get("grant_type") === "refresh_token") observation.refresh++;
      });
      await page.goto(config.app_url);
      await page.getByRole("button", { name: "机构账号登录", exact: true }).click();
      await page.waitForURL(url => url.origin === new URL(config.issuer).origin);
      ensure(new URL(page.url()).origin === new URL(config.issuer).origin);
      const account = config.accounts[kind];
      await page.locator(config.selectors.username).fill(env[account.username_env]);
      await page.locator(config.selectors.password).fill(env[account.password_env]);
      await page.locator(config.selectors.submit).click();
      await page.waitForURL(url => url.origin === config.app_url && url.pathname === "/");
      await page.waitForFunction(({ issuer, client }) => {
        const raw = sessionStorage.getItem(`oidc.user:${issuer}:${client}`);
        return raw && JSON.parse(raw).access_token;
      }, { issuer: config.issuer, client: config.client_id });
      const appDeadline = Date.now() + 15000;
      while (!observation.appIdentityReady && Date.now() < appDeadline) await page.waitForTimeout(100);
      ensure(observation.appIdentityReady);
      const session = { page, observation };
      const me = await read(session, "/auth/me");
      ensure(me.status === 200 && me.body.subject === account.subject && me.body.tenant_id === account.tenant_id && me.body.client_id === config.client_id &&
        me.body.roles.length === 1 && me.body.roles[0] === account.role);
      if (kind === "operator") checks.login = "passed";
      active = kind === "operator" ? "pkce_callback" : active;
      ensure(observation.exchange);
      sessions[kind] = session;
      return session;
    }
    // Fixed same-origin GETs only; never follow redirects with a bearer token.
    async function read(session, path) {
      return session.page.evaluate(async ({ issuer, client, path }) => {
        const user = JSON.parse(sessionStorage.getItem(`oidc.user:${issuer}:${client}`));
        const response = await fetch("/api/v1" + path, { headers: { Authorization: "Bearer " + user.access_token }, redirect: "error", cache: "no-store", signal: AbortSignal.timeout(15000) });
        return { status: response.status, body: response.ok ? await response.json() : null };
      }, { issuer: config.issuer, client: config.client_id, path });
    }
    const operator = await login("operator", first);
    checks.login = "passed"; checks.pkce_callback = "passed";
    active = "token_refresh";
    const original = await operator.page.evaluate(({ issuer, client }) => JSON.parse(sessionStorage.getItem(`oidc.user:${issuer}:${client}`)).access_token,
      { issuer: config.issuer, client: config.client_id });
    const previousRefreshes = operator.observation.refresh;
    const deadline = Date.now() + config.refresh_timeout_seconds * 1000;
    while (operator.observation.refresh <= previousRefreshes && Date.now() < deadline) {
      await operator.page.waitForTimeout(1500);
      await operator.page.reload();
    }
    ensure(operator.observation.refresh > previousRefreshes);
    await operator.page.waitForFunction(({ issuer, client, original }) => {
      const raw = sessionStorage.getItem(`oidc.user:${issuer}:${client}`);
      return raw && JSON.parse(raw).access_token !== original;
    }, { issuer: config.issuer, client: config.client_id, original });
    const refreshed = await read(operator, "/auth/me"), expected = config.accounts.operator;
    ensure(refreshed.status === 200 && refreshed.body.subject === expected.subject && refreshed.body.tenant_id === expected.tenant_id &&
      refreshed.body.client_id === config.client_id && refreshed.body.roles.length === 1 && refreshed.body.roles[0] === expected.role);
    checks.token_refresh = "passed";
    active = "role_matrix";
    const limitedContext = await browser.newContext();
    const limited = await login("limited", limitedContext);
    ensure((await read(operator, "/audit-events")).status === 200 && (await read(limited, "/audit-events")).status === 403);
    ensure((await read(limited, "/counterparties")).status === 200);
    checks.role_matrix = "passed";
    active = "tenant_isolation";
    const otherContext = await browser.newContext();
    const other = await login("other_tenant", otherContext);
    const ownRows = await read(operator, "/counterparties"), otherRows = await read(other, "/counterparties");
    ensure(ownRows.status === 200 && otherRows.status === 200 && ownRows.body.length > 0 && otherRows.body.length > 0);
    // Positive reads in the owning tenant precede both cross-tenant 404 checks.
    // Distinct IDs prevent a coincidental same-ID object from masking leakage.
    const own = ownRows.body.find(row => !otherRows.body.some(otherRow => otherRow.id === row.id));
    const foreign = otherRows.body.find(row => !ownRows.body.some(ownRow => ownRow.id === row.id));
    ensure(own && foreign);
    for (const [session, id, status] of [[operator, own.id, 200], [other, foreign.id, 200], [operator, foreign.id, 404], [other, own.id, 404]])
      ensure((await read(session, "/counterparties/" + encodeURIComponent(id))).status === status);
    checks.tenant_isolation = "passed";
    active = "logout";
    logoutPage = operator.page;
    logoutStep = "click";
    const logoutResponse = await withDeadline(() => Promise.all([
      operator.page.waitForResponse(response => {
        const url = new URL(response.url());
        return response.request().isNavigationRequest() && url.origin + url.pathname === metadata.end_session_endpoint;
      }, { timeout: 15000 }),
      operator.page.getByRole("button", { name: "退出", exact: true }).click({ noWaitAfter: true }),
    ]).then(([response]) => response), 16000);
    logoutStep = "provider_response";
    ensure(logoutResponse.status() >= 200 && logoutResponse.status() < 400);
    logoutStep = "return_to_app";
    await withDeadline(() => operator.page.waitForURL(url => url.origin === config.app_url && url.pathname === "/",
      { waitUntil: "domcontentloaded", timeout: 15000 }), 16000);
    logoutStep = "login_button";
    await operator.page.getByRole("button", { name: "机构账号登录", exact: true }).waitFor();
    logoutStep = "provider_callback";
    ensure(operator.observation.logout && operator.observation.logoutCallback);
    logoutStep = "local_session";
    ensure(await operator.page.evaluate(({ issuer, client }) => !sessionStorage.getItem(`oidc.user:${issuer}:${client}`),
      { issuer: config.issuer, client: config.client_id }));
    logoutStep = "anonymous_request";
    const unauthenticated = await operator.page.evaluate(async () => (await fetch("/api/v1/auth/me", { redirect: "error", cache: "no-store", signal: AbortSignal.timeout(15000) })).status);
    ensure(unauthenticated === 401);
    checks.logout = "passed";
    payload.passed = CHECKS.every(key => checks[key] === "passed");
  } catch {
    checks[active] = "failed";
    payload.reason_code = "oidc_browser_" + active + "_failed";
    if (active === "login" && operatorPage) {
      payload.login_ui_state = await operatorPage.evaluate(() => {
        const heading = document.querySelector(".auth-content h1")?.textContent?.trim();
        const message = document.querySelector(".auth-content p")?.textContent?.trim();
        return heading === "登录配置不可用" && message === "OIDC 模式的 API 地址必须配置为同源 /api/v1" ? "api_configuration_error" : "other";
      }).catch(() => "unavailable");
    }
    if (active === "logout") {
      payload.logout_failure_step = logoutStep;
      if (logoutStep === "click" && logoutPage) {
        payload.logout_ui_state = await withDeadline(() => logoutPage.evaluate(() => {
          const texts = Array.from(document.querySelectorAll("button"), button => button.textContent?.trim());
          return texts.includes("退出") ? "logout_present" : texts.includes("机构账号登录") ? "signed_out" :
            texts.includes("重新检查") ? "auth_error" : "other";
        }), 2000).catch(() => "unavailable");
        payload.logout_session_present = await withDeadline(() => logoutPage.evaluate(({ issuer, client }) =>
          Boolean(sessionStorage.getItem(`oidc.user:${issuer}:${client}`)),
          { issuer: config.issuer, client: config.client_id }), 2000).catch(() => false);
      }
    }
  } finally {
    if (browser) await browser.close().catch(() => {});
  }
  return payload;
}

async function main(env = process.env, argv = process.argv.slice(2)) {
  const rehearsal = argv.length === 1 && argv[0] === "--rehearsal";
  try {
    ensure(argv.length === 0 || rehearsal);
    const path = env.CUSTOMER_OIDC_BROWSER_CONFIG;
    ensure(path && require("node:path").isAbsolute(path));
    const stat = fs.lstatSync(path); ensure(stat.isFile() && !stat.isSymbolicLink() && stat.size <= 65536);
    const config = validateConfig(JSON.parse(fs.readFileSync(path, "utf8")), env, rehearsal);
    ensure(typeof env.CUSTOMER_EVIDENCE_OUTPUT === "string" && require("node:path").isAbsolute(env.CUSTOMER_EVIDENCE_OUTPUT) && !fs.existsSync(env.CUSTOMER_EVIDENCE_OUTPUT));
    const result = await runBrowser(config, env, rehearsal);
    fs.writeFileSync(env.CUSTOMER_EVIDENCE_OUTPUT, JSON.stringify(result, null, 2) + "\n", { flag: "wx", mode: 0o600 });
    return result.passed ? 0 : 1;
  } catch {
    process.stdout.write(JSON.stringify({ adapter: "blocked", reason_code: "oidc_browser_configuration_or_output_invalid" }) + "\n");
    return 2;
  }
}
module.exports = { CHECKS, validateConfig, runBrowser, main };
if (require.main === module) main().then(code => { process.exitCode = code; }).catch(() => { process.exitCode = 2; });
