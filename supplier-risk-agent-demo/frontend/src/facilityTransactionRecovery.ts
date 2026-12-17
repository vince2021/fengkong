export type FacilityTransactionCommand = {
  transaction_ref: string;
  transaction_type: "drawdown" | "repayment";
  amount: number;
  expected_row_version: number;
  reason: string;
};

type RecoveryStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;
export type PendingFacilityTransaction = {
  schema_version: "facility-transaction-recovery-v1";
  scope: string;
  facility_id: string;
  command: FacilityTransactionCommand;
};

function checkedCommand(value: unknown): FacilityTransactionCommand {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("待核对交易格式无效，请先核对台账流水");
  const row = value as Record<string, unknown>;
  if (typeof row.transaction_ref !== "string" || row.transaction_ref.trim().length < 3 || row.transaction_ref.length > 128 ||
      !["drawdown", "repayment"].includes(String(row.transaction_type)) || typeof row.transaction_type !== "string" ||
      typeof row.amount !== "number" || !Number.isFinite(row.amount) || row.amount < 0.01 || row.amount >= 1e16 ||
      typeof row.expected_row_version !== "number" || !Number.isSafeInteger(row.expected_row_version) || row.expected_row_version < 1 ||
      typeof row.reason !== "string" || row.reason.trim().length < 2 || row.reason.length > 1000) {
    throw new Error("待核对交易内容无效，请先核对台账流水");
  }
  return { transaction_ref: row.transaction_ref, transaction_type: row.transaction_type as FacilityTransactionCommand["transaction_type"],
    amount: row.amount, expected_row_version: row.expected_row_version, reason: row.reason };
}

/** Save before sending; uncertainty must never generate a new transaction key. */
export class FacilityTransactionRecovery<Result> {
  private inFlight = new Map<string, Promise<Result>>();

  constructor(
    private readonly scope: string,
    private readonly storage: () => RecoveryStorage,
    private readonly send: (facilityId: string, command: FacilityTransactionCommand) => Promise<Result>,
    private readonly isDefiniteRejection: (error: unknown) => boolean,
  ) {}

  private key(facilityId: string): string {
    if (!this.scope || !facilityId) throw new Error("缺少当前登录身份或授信台账，不能提交交易");
    return `risk-platform:facility-transaction:v1:${encodeURIComponent(this.scope)}:${encodeURIComponent(facilityId)}`;
  }

  pending(facilityId: string): PendingFacilityTransaction | null {
    let raw: string | null;
    try { raw = this.storage().getItem(this.key(facilityId)); }
    catch { throw new Error("无法读取待核对交易，请检查浏览器会话存储并核对台账流水"); }
    if (raw === null) return null;
    try {
      if (raw.length > 10000) throw new Error();
      const row = JSON.parse(raw) as PendingFacilityTransaction;
      if (row.schema_version !== "facility-transaction-recovery-v1" || row.scope !== this.scope || row.facility_id !== facilityId) throw new Error();
      return { schema_version: row.schema_version, scope: row.scope, facility_id: row.facility_id, command: checkedCommand(row.command) };
    } catch { throw new Error("待核对交易记录无效，已暂停新交易；请先核对台账流水"); }
  }

  private clearCurrent(facilityId: string, serialized: string): void {
    const storage = this.storage();
    // A late response from another mounted view must not erase a newer command.
    if (JSON.stringify(this.pending(facilityId)) === serialized) storage.removeItem(this.key(facilityId));
  }

  submit(facilityId: string, prepare: () => FacilityTransactionCommand): Promise<Result> {
    const running = this.inFlight.get(facilityId);
    if (running) return running;
    const existing = this.pending(facilityId);
    const attempt: PendingFacilityTransaction = existing ?? {
      schema_version: "facility-transaction-recovery-v1", scope: this.scope, facility_id: facilityId, command: checkedCommand(prepare()),
    };
    const serialized = JSON.stringify(attempt);
    if (!existing) {
      try { this.storage().setItem(this.key(facilityId), serialized); }
      catch { throw new Error("未能保存交易号，尚未提交；请检查浏览器会话存储后重试"); }
    }
    const runningRequest = Promise.resolve().then(async () => {
      let result: Result;
      try { result = await this.send(facilityId, { ...attempt.command }); }
      catch (error) {
        // Only explicit business/version rejection can unlock this command.
        // Network errors, 5xx and permission/session failures remain uncertain.
        if (this.isDefiniteRejection(error)) this.clearCurrent(facilityId, serialized);
        throw error;
      }
      this.clearCurrent(facilityId, serialized);
      return result;
    }).finally(() => this.inFlight.delete(facilityId));
    this.inFlight.set(facilityId, runningRequest);
    return runningRequest;
  }
}
