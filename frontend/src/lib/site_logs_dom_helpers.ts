import { normalize } from "./site_logs_display";

export function siteLogKeyOf(moduleKey: unknown, tabKey: unknown): string {
  return `${normalize(moduleKey)}-${normalize(tabKey)}`;
}

export function siteLogAsRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
}

export function siteLogAsArray(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? (value as Record<string, unknown>[]) : [];
}

export function siteLogGetElement(id: string): HTMLElement | null {
  try {
    return document.getElementById(id);
  } catch {
    return null;
  }
}

export function siteLogGetValue(id: string): string {
  const el = siteLogGetElement(id);
  if (el instanceof HTMLInputElement || el instanceof HTMLSelectElement || el instanceof HTMLTextAreaElement) {
    return String(el.value || "").trim();
  }
  return "";
}

export function siteLogSetValue(id: string, value: unknown): void {
  const el = siteLogGetElement(id);
  if (el instanceof HTMLInputElement || el instanceof HTMLSelectElement || el instanceof HTMLTextAreaElement) {
    el.value = String(value ?? "");
  }
}

export function siteLogBoardTitle(moduleKey: string, tabKey: string): string {
  const map: Record<string, string> = {
    "contractor:execution": "\u06af\u0632\u0627\u0631\u0634 \u06a9\u0627\u0631\u06af\u0627\u0647\u06cc",
    "consultant:inspection":
      "\u062a\u0627\u06cc\u06cc\u062f \u06af\u0632\u0627\u0631\u0634 \u06a9\u0627\u0631\u06af\u0627\u0647\u06cc",
  };
  return map[`${moduleKey}:${tabKey}`] || map["contractor:execution"];
}
