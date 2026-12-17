import { afterEach, describe, expect, it, vi } from "vitest";
import { resolveApiBase } from "./apiConfig";

describe("API target configuration", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    vi.doUnmock("./auth");
    vi.resetModules();
  });
  it("defaults to the same-origin proxy in both modes", () => {
    expect(resolveApiBase(undefined, "oidc")).toBe("/api/v1");
    expect(resolveApiBase(undefined, "dev")).toBe("/api/v1");
  });

  it("rejects noncanonical or cross-origin OIDC targets", () => {
    for (const value of ["", "http://127.0.0.1:8000/api/v1", "https://other.example/api/v1", "//other.example/api/v1", "/api/v1/", " /api/v1"]) {
      expect(() => resolveApiBase(value, "oidc")).toThrow("同源 /api/v1");
    }
    expect(resolveApiBase("/api/v1", "oidc")).toBe("/api/v1");
  });

  it("retains explicit development targets", () => {
    expect(resolveApiBase("http://127.0.0.1:8000/api/v1", "dev")).toBe("http://127.0.0.1:8000/api/v1");
  });

  it("does not send a bearer token when an OIDC target is invalid", async () => {
    vi.stubEnv("VITE_API_BASE_URL", "https://other.example/api/v1");
    vi.doMock("./auth", () => ({ authMode: "oidc", AUTH_SESSION_EVENT: "expired", getAccessToken: async () => "private-token" }));
    vi.resetModules();
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await import("./api");
    await expect(api.me()).rejects.toThrow("同源 /api/v1");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each(["read", "write", "download"])("rejects redirects without retrying a %s request", async (kind) => {
    vi.stubEnv("VITE_API_BASE_URL", "/api/v1");
    vi.doMock("./auth", () => ({ authMode: "oidc", AUTH_SESSION_EVENT: "expired", getAccessToken: async () => "private-token" }));
    vi.resetModules();
    const fetchMock = vi.fn().mockRejectedValue(new TypeError("redirect rejected"));
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("window", { dispatchEvent: vi.fn() });
    const { api } = await import("./api");
    const result = kind === "read" ? api.me() : kind === "download" ? api.downloadDecisionIntegrationKit() :
      api.runDecision({ request_id: "test" } as Parameters<typeof api.runDecision>[0]);
    await expect(result).rejects.toThrow("重定向");
    expect(fetchMock).toHaveBeenCalledOnce();
    expect(fetchMock.mock.calls[0][1].redirect).toBe("error");
  });
});
