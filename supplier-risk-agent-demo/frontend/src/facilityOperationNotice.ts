export function facilityOperationNotice(refreshed: boolean, success: string): { kind: "success" | "error"; text: string } {
  return refreshed
    ? { kind: "success", text: success }
    : { kind: "error", text: `${success}；台账刷新未完成，请重新加载后核对，勿重复提交。` };
}
