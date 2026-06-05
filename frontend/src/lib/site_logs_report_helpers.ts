import { toNumber } from "./site_logs_display";

export type SummaryBlockKey = "current_work_summary" | "next_plan_summary";

export function sumRows(rows: Record<string, unknown>[], key: string): number | null {
  let hasValue = false;
  const total = rows.reduce((sum, row) => {
    const value = toNumber(row[key]);
    if (value === null) return sum;
    hasValue = true;
    return sum + value;
  }, 0);
  return hasValue ? total : null;
}

export function avgRows(rows: Record<string, unknown>[], key: string): number | null {
  const values = rows
    .map((row) => toNumber(row[key]))
    .filter((value): value is number => value !== null);
  if (!values.length) return null;
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

export function summaryBlockText(row: Record<string, unknown>, key: SummaryBlockKey): string {
  const direct = String(row[key] ?? "").trim();
  if (direct) return direct;
  if (key === "current_work_summary") return String(row.summary ?? "").trim();
  return "";
}

export function printRows(rows: Record<string, unknown>[], maxRows: number): Record<string, unknown>[] {
  return rows.slice(0, Math.max(0, maxRows));
}
