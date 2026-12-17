import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
vi.mock("./auth", () => ({ AUTH_SESSION_EVENT: "auth-session", authMode: "dev", getAccessToken: async () => "dev-admin", getDevToken: () => "dev-admin", setDevToken: vi.fn() }));
import { api } from "./api";
const dispatch = vi.fn();
beforeEach(() => {
  dispatch.mockReset();
  vi.stubGlobal("window", { dispatchEvent: dispatch });
});
afterEach(() => vi.unstubAllGlobals());
describe("read-only request cancellation and API status", () => {
  it.each([api.ratingModelCatalog, api.models, api.salesDemoOverview, api.salesDemoValueDashboard, api.salesDemoChampionChallenger, api.salesDemoPostCreditAlert])("forwards cancellation without reporting a disconnected service", async (load) => {
    const controller = new AbortController();
    const aborted = new DOMException("Aborted", "AbortError");
    const fetch = vi.fn(async (_url, init: RequestInit) => {
      expect(init.signal).toBe(controller.signal);
      controller.abort();
      throw aborted;
    });
    vi.stubGlobal("fetch", fetch);
    await expect(load(controller.signal)).rejects.toBe(aborted);
    expect(dispatch).not.toHaveBeenCalled();
  });
  it("still reports an actual connection failure", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(api.salesDemoOverview()).rejects.toThrow("无法连接业务服务");
    expect(dispatch).toHaveBeenCalledOnce();
    expect(dispatch.mock.calls[0][0].detail).toEqual({connected:false});
  });
});
