import { asRecord } from "./reports_dom";
import type { ReportRow } from "./reports_state";

export type FetchWithAuth = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;

export interface XlsxRuntime {
  utils: {
    book_new: () => unknown;
    json_to_sheet: (rows: ReportRow[]) => unknown;
    table_to_sheet: (table: HTMLElement) => unknown;
    book_append_sheet: (workbook: unknown, sheet: unknown, name: string) => void;
  };
  writeFile: (workbook: unknown, filename: string) => void;
}

interface ReportsWindow {
  fetchWithAuth?: FetchWithAuth;
  ensureXlsxLoaded?: () => Promise<unknown>;
  XLSX?: XlsxRuntime;
}

function runtimeWindow(): ReportsWindow {
  return window as unknown as ReportsWindow;
}

export function fetchWithAuth(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const fetcher = runtimeWindow().fetchWithAuth;
  return typeof fetcher === "function" ? fetcher(input, init) : window.fetch(input, init);
}

export async function readJsonResponse(response: Response, fallbackMessage: string): Promise<ReportRow> {
  const bodyText = await response.text();
  let body: ReportRow = {};
  if (bodyText) {
    try {
      body = asRecord(JSON.parse(bodyText));
    } catch {
      throw new Error(response.ok ? "پاسخ سرور JSON معتبر نیست." : `${fallbackMessage} (${response.status})`);
    }
  }
  if (!response.ok || body.ok === false) {
    throw new Error(String(body.detail || body.message || `${fallbackMessage} (${response.status})`));
  }
  return body;
}

export async function getJson(url: string, fallbackMessage: string, init?: RequestInit): Promise<ReportRow> {
  const response = await fetchWithAuth(url, init);
  return readJsonResponse(response, fallbackMessage);
}

function parseFilenameFromDisposition(headerValue: string | null, fallback: string): string {
  const raw = String(headerValue || "");
  const utf8 = raw.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8) {
    try {
      return decodeURIComponent(utf8[1] || "");
    } catch {
      return utf8[1] || fallback;
    }
  }
  const normal = raw.match(/filename="?([^";]+)"?/i);
  return normal?.[1] || fallback;
}

export async function downloadBlobFromUrl(url: string, fallbackName: string): Promise<void> {
  const response = await fetchWithAuth(url);
  if (!response.ok) {
    let message = "دانلود ناموفق بود.";
    try {
      const body = asRecord(await response.json());
      message = String(body.detail || body.message || message);
    } catch {
      // Keep the generic download message for non-JSON error responses.
    }
    throw new Error(message);
  }
  const blob = await response.blob();
  const filename = parseFilenameFromDisposition(response.headers.get("Content-Disposition"), fallbackName);
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = filename || fallbackName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 5000);
}

export async function ensureXlsx(): Promise<XlsxRuntime> {
  await runtimeWindow().ensureXlsxLoaded?.();
  const xlsx = runtimeWindow().XLSX;
  if (!xlsx?.utils) throw new Error("XLSX library not available");
  return xlsx;
}
