import { formatShamsiDate } from "./persian_datetime";
import type { ReportColumn, ReportRow } from "./reports_state";

export function asArray<T = unknown>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

export function asRecord(value: unknown): ReportRow {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as ReportRow) : {};
}

export function text(value: unknown, fallback = "-"): string {
  if (value === null || value === undefined || value === "") return fallback;
  return String(value);
}

export function esc(value: unknown): string {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function setText(id: string, value: unknown): void {
  const el = document.getElementById(id);
  if (el) el.textContent = String(value ?? "-");
}

export function formatNumber(value: unknown): string {
  if (value === null || value === undefined || value === "") return "-";
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  return new Intl.NumberFormat("fa-IR", { maximumFractionDigits: 2 }).format(num);
}

export function formatCell(column: ReportColumn, row: ReportRow): string {
  const key = column.key;
  const value = row[key];
  if (column.type === "date" || key === "log_date" || key === "created_at" || key === "updated_at") {
    return formatShamsiDate(value) || "-";
  }
  if (column.type === "number") return formatNumber(value);
  if (column.type === "percent") return value === null || value === undefined ? "-" : `${formatNumber(value)}%`;
  return text(value);
}

export function buildSearchParams(raw: Record<string, unknown>): string {
  const params = new URLSearchParams();
  Object.entries(raw || {}).forEach(([key, value]) => {
    if (value === null || value === undefined) return;
    const normalized = String(value).trim();
    if (!normalized) return;
    params.set(key, normalized);
  });
  return params.toString();
}

export function setSelectOptions(
  select: Element | null,
  rows: ReportRow[],
  placeholder: string,
  valueGetter: (row: ReportRow) => unknown,
  labelGetter: (row: ReportRow) => unknown,
): void {
  if (!(select instanceof HTMLSelectElement)) return;
  const previous = String(select.value || "");
  const options = [`<option value="">${esc(placeholder)}</option>`];
  rows.forEach((row) => {
    const value = String(valueGetter(row) ?? "").trim();
    if (!value) return;
    const label = String(labelGetter(row) ?? value).trim();
    options.push(`<option value="${esc(value)}">${esc(label)}</option>`);
  });
  select.innerHTML = options.join("");
  if (previous && Array.from(select.options).some((option) => option.value === previous)) {
    select.value = previous;
  }
}

export function selectedValue(id: string): string {
  const el = document.getElementById(id);
  return el instanceof HTMLInputElement || el instanceof HTMLSelectElement ? String(el.value || "").trim() : "";
}

export function toast(message: string, type = "info"): void {
  const showToast = (window as unknown as { showToast?: (message: string, type?: string) => void }).showToast;
  if (typeof showToast === "function") showToast(message, type);
}

export function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

export function csvEscape(value: unknown): string {
  const output = String(value ?? "");
  return /[",\r\n]/.test(output) ? `"${output.replace(/"/g, '""')}"` : output;
}

export function downloadTextFile(textBody: string, filename: string, type = "text/csv;charset=utf-8"): void {
  const blob = new Blob([textBody], { type });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 5000);
}
