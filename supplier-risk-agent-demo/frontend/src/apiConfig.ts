export function resolveApiBase(configured: string | undefined, mode: string): string {
  const base = configured ?? "/api/v1";
  if (mode === "oidc" && base !== "/api/v1") {
    throw new Error("OIDC 模式的 API 地址必须配置为同源 /api/v1");
  }
  return base;
}
