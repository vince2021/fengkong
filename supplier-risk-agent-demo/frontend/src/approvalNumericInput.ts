/** Preserve explicit zero without turning an unfinished approval input into zero. */
export function approvalNumericInput(value: string | undefined, label: string): number {
  if (value === undefined || value.trim() === "") throw new Error(`请填写${label}；未填写不能作为零提交。`);
  const number = Number(value);
  if (!Number.isFinite(number)) throw new Error(`${label}须为有效数字。`);
  return number;
}
