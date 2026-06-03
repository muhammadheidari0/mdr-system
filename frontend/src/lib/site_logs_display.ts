export function normalize(value: unknown): string {
  return String(value ?? "").trim().toLowerCase();
}

export function searchNeedle(value: unknown): string {
  return String(value ?? "")
    .trim()
    .toLowerCase()
    .replace(/\u064a/g, "\u06cc")
    .replace(/\u0643/g, "\u06a9")
    .replace(/\s+/g, " ");
}

export function catalogFieldLabel(row: Record<string, unknown>, valueKey: string, labelKey: string): string {
  const value = String(row[valueKey] ?? "").trim();
  return String(row[labelKey] ?? value).trim() || value;
}

export function upper(value: unknown): string {
  return String(value ?? "").trim().toUpperCase();
}

export function toNumber(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

export function formatInputNumber(value: number): string {
  if (!Number.isFinite(value)) return "";
  return Math.abs(value % 1) < 0.000001
    ? String(Math.round(value))
    : value.toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
}

export function formatNumber(value: number | null, digits = 1, suffix = ""): string {
  if (value === null) return "\u2014";
  const normalized = Math.abs(value % 1) < 0.001 ? value.toFixed(0) : value.toFixed(digits);
  return `${normalized.replace(/\.0+$/, "")}${suffix}`;
}

export function formatFaCount(value: number): string {
  return Number(value || 0).toLocaleString("fa-IR");
}

export function textValue(value: unknown, fallback = "\u2014"): string {
  const raw = String(value ?? "").trim();
  return raw || fallback;
}

export function escHtml(value: unknown): string {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function logTypeLabelFa(value: unknown): string {
  const code = upper(value);
  if (code === "DAILY") return "\u0631\u0648\u0632\u0627\u0646\u0647";
  if (code === "WEEKLY") return "\u0647\u0641\u062a\u06af\u06cc";
  if (code === "SAFETY_INCIDENT") return "\u0627\u06cc\u0645\u0646\u06cc";
  return code || "-";
}

export function statusLabelFa(value: unknown): string {
  const code = upper(value);
  if (code === "DRAFT") return "\u067e\u06cc\u0634\u200c\u0646\u0648\u06cc\u0633";
  if (code === "SUBMITTED") return "\u0627\u0631\u0633\u0627\u0644\u200c\u0634\u062f\u0647";
  if (code === "RETURNED") return "\u0628\u0631\u06af\u0634\u062a\u200c\u0634\u062f\u0647";
  if (code === "VERIFIED") return "\u062a\u0627\u06cc\u06cc\u062f\u0634\u062f\u0647";
  return code || "-";
}

export function workStatusLabelFa(value: unknown): string {
  const code = upper(value) || "ACTIVE";
  if (code === "ACTIVE") return "\u0641\u0639\u0627\u0644";
  if (code === "HOLIDAY") return "\u062a\u0639\u0637\u06cc\u0644";
  if (code === "INACTIVE") return "\u063a\u06cc\u0631\u0641\u0639\u0627\u0644";
  return code || "-";
}
