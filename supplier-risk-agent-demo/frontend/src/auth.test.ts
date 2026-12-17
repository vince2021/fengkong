import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const oidc = vi.hoisted(() => ({
  getUser: vi.fn(),
  signinRedirect: vi.fn(),
  signinSilent: vi.fn(),
  signinRedirectCallback: vi.fn(),
  signoutRedirect: vi.fn(),
  signoutRedirectCallback: vi.fn(),
  removeUser: vi.fn(),
  addAccessTokenExpiring: vi.fn(),
  addAccessTokenExpired: vi.fn(),
}));

vi.mock("oidc-client-ts", () => ({
  WebStorageStateStore: class {},
  UserManager: class {
    getUser = oidc.getUser;
    signinRedirect = oidc.signinRedirect;
    signinSilent = oidc.signinSilent;
    signinRedirectCallback = oidc.signinRedirectCallback;
    signoutRedirect = oidc.signoutRedirect;
    signoutRedirectCallback = oidc.signoutRedirectCallback;
    removeUser = oidc.removeUser;
    events = {
      addAccessTokenExpiring: oidc.addAccessTokenExpiring,
      addAccessTokenExpired: oidc.addAccessTokenExpired,
    };
  },
}));

beforeEach(() => {
  vi.resetModules();
  vi.stubGlobal("window", {
    location: { origin: "https://platform.example.com", pathname: "/" },
    history: { replaceState: vi.fn() },
    sessionStorage: {},
    dispatchEvent: vi.fn(),
  });
  vi.stubGlobal("localStorage", { getItem: vi.fn(() => "dev-admin"), setItem: vi.fn() });
  oidc.getUser.mockReset();
  oidc.signinRedirect.mockReset();
  oidc.signinSilent.mockReset();
  oidc.signinRedirectCallback.mockReset();
  oidc.signoutRedirect.mockReset();
  oidc.signoutRedirectCallback.mockReset();
  oidc.removeUser.mockReset();
  oidc.addAccessTokenExpiring.mockReset();
  oidc.addAccessTokenExpired.mockReset();
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("frontend authentication boundary", () => {
  it("defaults to OIDC and never reads a stored demo identity", async () => {
    vi.stubEnv("VITE_AUTH_MODE", undefined);
    vi.stubEnv("VITE_OIDC_AUTHORITY", "https://identity.example.com/realm");
    vi.stubEnv("VITE_OIDC_CLIENT_ID", "risk-platform-web");
    oidc.getUser.mockResolvedValue(null);
    const auth = await import("./auth");
    expect(auth.authMode).toBe("oidc");
    expect(auth.getDevToken()).toBe("");
    expect(await auth.initializeAuth()).toBe(false);
    expect(localStorage.getItem).not.toHaveBeenCalled();
  });

  it("requires explicit development mode for demo identities", async () => {
    vi.stubEnv("VITE_AUTH_MODE", "dev");
    const auth = await import("./auth");
    expect(await auth.initializeAuth()).toBe(true);
    expect(auth.getDevToken()).toBe("dev-admin");
    auth.setDevToken("dev-risk");
    expect(localStorage.setItem).toHaveBeenCalledWith("risk-platform.dev-token", "dev-risk");
  });

  it("rejects an invalid OIDC API target before redirecting to the identity provider", async () => {
    vi.stubEnv("VITE_AUTH_MODE", "oidc");
    vi.stubEnv("VITE_API_BASE_URL", "https://other.example/api/v1");
    vi.stubEnv("VITE_OIDC_AUTHORITY", "https://identity.example.com/realm");
    vi.stubEnv("VITE_OIDC_CLIENT_ID", "risk-platform-web");
    const auth = await import("./auth");
    await expect(auth.initializeAuth()).rejects.toThrow("同源 /api/v1");
    await expect(auth.signIn()).rejects.toThrow("同源 /api/v1");
    expect(oidc.signinRedirect).not.toHaveBeenCalled();
    expect(oidc.getUser).not.toHaveBeenCalled();
  });

  it("cleans up an OIDC callback before reporting a bad API target", async () => {
    vi.stubEnv("VITE_AUTH_MODE", "oidc");
    vi.stubEnv("VITE_API_BASE_URL", "https://other.example/api/v1");
    vi.stubEnv("VITE_OIDC_AUTHORITY", "https://identity.example.com/realm");
    vi.stubEnv("VITE_OIDC_CLIENT_ID", "risk-platform-web");
    window.location.pathname = "/auth/callback";
    oidc.signinRedirectCallback.mockResolvedValue({ access_token: "callback-token" });
    const auth = await import("./auth");
    await expect(auth.initializeAuth()).rejects.toThrow("同源 /api/v1");
    expect(oidc.signinRedirectCallback).toHaveBeenCalledOnce();
    expect(window.history.replaceState).toHaveBeenCalledWith(null, "", "/");
    expect(oidc.getUser).not.toHaveBeenCalled();
  });

  it("refreshes a near-expiry access token before using it", async () => {
    vi.stubEnv("VITE_AUTH_MODE", "oidc");
    vi.stubEnv("VITE_OIDC_AUTHORITY", "https://identity.example.com/realm");
    vi.stubEnv("VITE_OIDC_CLIENT_ID", "risk-platform-web");
    oidc.getUser.mockResolvedValue({ access_token: "old", refresh_token: "refresh", expires_in: 10, expired: false });
    oidc.signinSilent.mockResolvedValue({ access_token: "new", expires_in: 3600, expired: false });
    const auth = await import("./auth");
    expect(await auth.getAccessToken()).toBe("new");
    expect(oidc.signinSilent).toHaveBeenCalledOnce();
  });

  it("does not send an expired token without refresh capability", async () => {
    vi.stubEnv("VITE_AUTH_MODE", "oidc");
    vi.stubEnv("VITE_OIDC_AUTHORITY", "https://identity.example.com/realm");
    vi.stubEnv("VITE_OIDC_CLIENT_ID", "risk-platform-web");
    oidc.getUser.mockResolvedValue({ access_token: "expired", expires_in: -1, expired: true });
    const auth = await import("./auth");
    expect(await auth.getAccessToken()).toBeNull();
    expect(oidc.signinSilent).not.toHaveBeenCalled();
  });

  it("completes the authorization callback and returns to the workspace", async () => {
    vi.stubEnv("VITE_AUTH_MODE", "oidc");
    vi.stubEnv("VITE_OIDC_AUTHORITY", "https://identity.example.com/realm");
    vi.stubEnv("VITE_OIDC_CLIENT_ID", "risk-platform-web");
    window.location.pathname = "/auth/callback";
    oidc.signinRedirectCallback.mockResolvedValue({ access_token: "callback-token" });
    oidc.getUser.mockResolvedValue({ access_token: "callback-token", expired: false });
    const auth = await import("./auth");

    await expect(auth.initializeAuth()).resolves.toBe(true);
    expect(oidc.signinRedirectCallback).toHaveBeenCalledOnce();
    expect(window.history.replaceState).toHaveBeenCalledWith(null, "", "/");
  });

  it("completes the logout callback and clears the authenticated state", async () => {
    vi.stubEnv("VITE_AUTH_MODE", "oidc");
    vi.stubEnv("VITE_OIDC_AUTHORITY", "https://identity.example.com/realm");
    vi.stubEnv("VITE_OIDC_CLIENT_ID", "risk-platform-web");
    window.location.pathname = "/auth/logout-callback";
    oidc.signoutRedirectCallback.mockResolvedValue(undefined);
    oidc.getUser.mockResolvedValue(null);
    const auth = await import("./auth");

    await expect(auth.initializeAuth()).resolves.toBe(false);
    expect(oidc.signoutRedirectCallback).toHaveBeenCalledOnce();
    expect(window.history.replaceState).toHaveBeenCalledWith(null, "", "/");
  });

  it("uses the OIDC redirect and rejects a non-HTTPS remote authority", async () => {
    vi.stubEnv("VITE_AUTH_MODE", "oidc");
    vi.stubEnv("VITE_OIDC_AUTHORITY", "https://identity.example.com/realm");
    vi.stubEnv("VITE_OIDC_CLIENT_ID", "risk-platform-web");
    const auth = await import("./auth");
    oidc.signinRedirect.mockResolvedValue(undefined);
    await expect(auth.signIn()).resolves.toBeUndefined();
    expect(oidc.signinRedirect).toHaveBeenCalledOnce();

    vi.resetModules();
    vi.stubEnv("VITE_OIDC_AUTHORITY", "http://identity.example.com/realm");
    const invalidAuth = await import("./auth");
    await expect(invalidAuth.initializeAuth()).rejects.toThrow("HTTPS");
  });

  it("clears local OIDC state when provider logout fails", async () => {
    vi.stubEnv("VITE_AUTH_MODE", "oidc");
    vi.stubEnv("VITE_OIDC_AUTHORITY", "https://identity.example.com/realm");
    vi.stubEnv("VITE_OIDC_CLIENT_ID", "risk-platform-web");
    oidc.signoutRedirect.mockRejectedValue(new Error("provider unavailable"));
    oidc.removeUser.mockResolvedValue(undefined);
    const auth = await import("./auth");

    await expect(auth.signOut()).rejects.toThrow("本地会话已清除");
    expect(oidc.removeUser).toHaveBeenCalledOnce();
    expect(window.dispatchEvent).toHaveBeenCalledWith(expect.objectContaining({ type: auth.AUTH_SESSION_EVENT }));
  });
});
