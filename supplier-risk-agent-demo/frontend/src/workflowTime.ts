const formatter = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
export function formatWorkflowTime(value: string | null | undefined): string {
  if (!value) return "—";
  // Historical JSON used both server-local and UTC wall clocks. Never infer an offset.
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(value))
    return `${value}（历史记录，时区未记录）`;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "时间无效，请核对原始记录" : `${formatter.format(parsed)}（北京时间 UTC+8）`;
}
