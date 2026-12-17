import { UserManager, WebStorageStateStore } from "oidc-client-ts";
import { resolveApiBase } from "./apiConfig";

export const AUTH_SESSION_EVENT = "risk-platform:auth-session-expired";
export const authMode = import.meta.env.VITE_AUTH_MODE ?? "oidc";
const TOKEN_KEY = "risk-platform.dev-token";

let manager: UserManager | null = null;
let initialization: Promise<boolean> | null = null;
let refresh: ReturnType<UserManager["signinSilent"]> | null = null;

function oidcManager(): UserManager {
  if (manager) return manager;
  if (authMode !== "oidc") throw new Error("前端认证模式必须为 oidc 或 dev");
  const authority = import.meta.env.VITE_OIDC_AUTHORITY?.trim();
  const clientId = import.meta.env.VITE_OIDC_CLIENT_ID?.trim();
  if (!authority || !clientId) throw new Error("正式登录需要配置 VITE_OIDC_AUTHORITY 和 VITE_OIDC_CLIENT_ID");
  const url = new URL(authority);
  if (url.protocol !== "https:" && !["localhost", "127.0.0.1"].includes(url.hostname)) {
    throw new Error("OIDC 身份提供方必须使用 HTTPS");
  }
  manager = new UserManager({
    authority,
    client_id: clientId,
    redirect_uri: `${window.location.origin}/auth/callback`,
    post_logout_redirect_uri: `${window.location.origin}/auth/logout-callback`,
    response_type: "code",
    scope: import.meta.env.VITE_OIDC_SCOPE?.trim() || "openid profile",
    userStore: new WebStorageStateStore({ store: window.sessionStorage }),
    stateStore: new WebStorageStateStore({ store: window.sessionStorage }),
    automaticSilentRenew: false,
    monitorSession: false,
  });
  const renewOrExpire = () => {
    void getAccessToken().then((token) => {
      if (!token) window.dispatchEvent(new Event(AUTH_SESSION_EVENT));
    }).catch(() => window.dispatchEvent(new Event(AUTH_SESSION_EVENT)));
  };
  manager.events.addAccessTokenExpiring(renewOrExpire);
  manager.events.addAccessTokenExpired(renewOrExpire);
  return manager;
}

export function getDevToken(): string {
  return authMode === "dev" ? localStorage.getItem(TOKEN_KEY) ?? "dev-manager" : "";
}

export function setDevToken(token: string): void {
  if (authMode !== "dev") throw new Error("正式模式不允许切换演示身份");
  localStorage.setItem(TOKEN_KEY, token);
}

export function initializeAuth(): Promise<boolean> {
  initialization ??= initializeAuthOnce();
  return initialization;
}

async function initializeAuthOnce(): Promise<boolean> {
  if (authMode === "dev") return true;
  const oidc = oidcManager();
  if (window.location.pathname === "/auth/callback") {
    await oidc.signinRedirectCallback();
    window.history.replaceState(null, "", "/");
  } else if (window.location.pathname === "/auth/logout-callback") {
    await oidc.signoutRedirectCallback();
    window.history.replaceState(null, "", "/");
  }
  resolveApiBase(import.meta.env.VITE_API_BASE_URL, authMode);
  return Boolean(await getAccessToken());
}

export async function getAccessToken(): Promise<string | null> {
  if (authMode === "dev") return getDevToken();
  const oidc = oidcManager();
  const current = await oidc.getUser();
  if (!current) return null;
  let user = current;
  if (user.expired || (user.expires_in !== undefined && user.expires_in < 60)) {
    if (!user.refresh_token) {
      return user.expired ? null : user.access_token;
    }
    try {
      refresh ??= oidc.signinSilent().finally(() => { refresh = null; });
      const refreshed = await refresh;
      if (!refreshed) throw new Error("身份提供方未返回更新后的会话");
      user = refreshed;
    } catch {
      return user.expired ? null : user.access_token;
    }
  }
  return user.access_token;
}

export async function signIn(): Promise<void> {
  resolveApiBase(import.meta.env.VITE_API_BASE_URL, authMode);
  return oidcManager().signinRedirect();
}

export async function signOut(): Promise<void> {
  const oidc = oidcManager();
  try {
    await oidc.signoutRedirect();
  } catch {
    await oidc.removeUser();
    window.dispatchEvent(new Event(AUTH_SESSION_EVENT));
    throw new Error("本地会话已清除，但身份提供方退出失败；请关闭共享浏览器或在身份提供方退出");
  }
}
