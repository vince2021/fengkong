import { describe, expect, it, vi } from "vitest";
import { ApiRequestError } from "./api";
import { FacilityTransactionRecovery, type FacilityTransactionCommand } from "./facilityTransactionRecovery";

const command: FacilityTransactionCommand = { transaction_ref: "TX-ORIGINAL", transaction_type: "drawdown", amount: 100,
  expected_row_version: 1, reason: "订单占用额度" };
function storage() {
  const rows = new Map<string, string>();
  return { rows, getItem: (key: string) => rows.get(key) ?? null,
    setItem: (key: string, value: string) => { rows.set(key, value); }, removeItem: (key: string) => { rows.delete(key); } };
}
const rejected = (error: unknown) => error instanceof ApiRequestError && [409, 422].includes(error.status);

describe("facility transaction recovery", () => {
  it("recovers the original command after a committed response is lost, including a remount", async () => {
    const saved = storage();
    const ledger = new Map<string, FacilityTransactionCommand>();
    let balance = 0;
    const send = vi.fn(async (_facility: string, payload: FacilityTransactionCommand) => {
      if (ledger.has(payload.transaction_ref)) return { idempotent: true };
      ledger.set(payload.transaction_ref, { ...payload }); balance += payload.amount;
      throw new Error("response lost after commit");
    });
    const first = new FacilityTransactionRecovery("tenant/user/client", () => saved, send, rejected);
    await expect(first.submit("facility-one", () => ({ ...command }))).rejects.toThrow("response lost");
    expect(first.pending("facility-one")?.command).toEqual(command);
    const reloaded = new FacilityTransactionRecovery("tenant/user/client", () => saved, send, rejected);
    const changedDraft = vi.fn(() => ({ ...command, transaction_ref: "TX-NEW", amount: 500, expected_row_version: 9 }));
    expect(await reloaded.submit("facility-one", changedDraft)).toEqual({ idempotent: true });
    expect(changedDraft).not.toHaveBeenCalled();
    expect(send.mock.calls.map((call) => call[1])).toEqual([command, command]);
    expect(balance).toBe(100); expect(ledger.size).toBe(1);
    expect(saved.rows.size).toBe(0);
  });

  it("coalesces rapid double clicks into one request", async () => {
    const saved = storage();
    let finish!: (value: boolean) => void;
    const send = vi.fn(() => new Promise<boolean>((resolve) => { finish = resolve; }));
    const recovery = new FacilityTransactionRecovery("scope", () => saved, send, rejected);
    const first = recovery.submit("facility", () => command);
    const duplicate = recovery.submit("facility", () => ({ ...command, transaction_ref: "TX-SECOND" }));
    expect(duplicate).toBe(first);
    await Promise.resolve(); expect(send).toHaveBeenCalledTimes(1);
    finish(true); await first;
    expect(recovery.pending("facility")).toBeNull();
  });

  it.each([0, 401, 403, 404, 500, 503])("keeps uncertain or inaccessible results for status %s", async (status) => {
    const saved = storage();
    const recovery = new FacilityTransactionRecovery("scope", () => saved,
      async () => { throw new ApiRequestError("not confirmed", status); }, rejected);
    await expect(recovery.submit("facility", () => command)).rejects.toThrow("not confirmed");
    expect(recovery.pending("facility")?.command).toEqual(command);
  });

  it.each([409, 422])("unlocks a command only after explicit business rejection %s", async (status) => {
    const saved = storage();
    const recovery = new FacilityTransactionRecovery("scope", () => saved,
      async () => { throw new ApiRequestError("rejected", status); }, rejected);
    await expect(recovery.submit("facility", () => command)).rejects.toThrow("rejected");
    expect(recovery.pending("facility")).toBeNull();
  });

  it("separates tenants, users, clients and facilities", async () => {
    const saved = storage();
    const send = async () => { throw new Error("unknown"); };
    const originalScope = JSON.stringify(["tenant-one", "user-one", "client-one"]);
    const original = new FacilityTransactionRecovery(originalScope, () => saved, send, rejected);
    await expect(original.submit("facility-one", () => command)).rejects.toThrow();
    for (const parts of [["tenant-two", "user-one", "client-one"], ["tenant-one", "user-two", "client-one"], ["tenant-one", "user-one", "client-two"]]) {
      const other = new FacilityTransactionRecovery(JSON.stringify(parts), () => saved, send, rejected);
      expect(other.pending("facility-one")).toBeNull();
    }
    expect(original.pending("facility-two")).toBeNull();
    expect(original.pending("facility-one")?.command.transaction_ref).toBe(command.transaction_ref);
  });

  it("does not send without a saved key or when recovery data is corrupt", async () => {
    const saved = storage(); const send = vi.fn(async () => true);
    const unavailable = new FacilityTransactionRecovery("scope", () => ({ ...saved, setItem() { throw new Error("quota"); } }), send, rejected);
    expect(() => unavailable.submit("facility", () => command)).toThrow("尚未提交");
    expect(send).not.toHaveBeenCalled();
    const recovery = new FacilityTransactionRecovery("scope", () => saved, async () => { throw new Error("lost"); }, rejected);
    await expect(recovery.submit("facility", () => command)).rejects.toThrow();
    for (const key of saved.rows.keys()) saved.rows.set(key, "{broken");
    expect(() => recovery.submit("facility", () => command)).toThrow("记录无效");
    expect(send).not.toHaveBeenCalled();
  });

  it("does not let a late response erase a newer pending transaction", async () => {
    const saved = storage();
    let finishOld!: (value: boolean) => void;
    let finishNew!: (value: boolean) => void;
    const oldView = new FacilityTransactionRecovery("scope", () => saved,
      () => new Promise<boolean>((resolve) => { finishOld = resolve; }), rejected);
    const oldRequest = oldView.submit("facility", () => command);
    await Promise.resolve();
    const confirmer = new FacilityTransactionRecovery("scope", () => saved, async () => true, rejected);
    await confirmer.submit("facility", () => command);
    const newView = new FacilityTransactionRecovery("scope", () => saved,
      () => new Promise<boolean>((resolve) => { finishNew = resolve; }), rejected);
    const newRequest = newView.submit("facility", () => ({ ...command, transaction_ref: "TX-NEXT", expected_row_version: 2 }));
    await Promise.resolve(); finishOld(true); await oldRequest;
    expect(newView.pending("facility")?.command.transaction_ref).toBe("TX-NEXT");
    finishNew(true); await newRequest;
    expect(saved.rows.size).toBe(0);
  });
});
