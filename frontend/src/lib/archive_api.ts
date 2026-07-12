export type ArchiveRow = Record<string, unknown> & {
  id?: number | string | null;
  openproject_sync_status?: string | null;
  openproject_work_package_id?: number | string | null;
  openproject_attachment_id?: number | string | null;
  openproject_last_synced_at?: string | null;
};

export type ArchiveListPayload = {
  ok: boolean;
  total?: number;
  summary?: Record<string, unknown>;
  data?: ArchiveRow[];
};

type FetchWithAuth = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;

function fetcher(): FetchWithAuth {
  const candidate = (window as unknown as { fetchWithAuth?: FetchWithAuth }).fetchWithAuth;
  return typeof candidate === "function" ? candidate : window.fetch.bind(window);
}

async function readJsonSafe(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

export function archiveErrorDetail(payload: unknown, fallback = ""): string {
  const record = payload && typeof payload === "object" ? (payload as Record<string, unknown>) : {};
  const detail = record.detail ?? record.message ?? fallback;
  if (detail == null) return String(fallback || "").trim();
  if (typeof detail === "string") return detail.trim();
  if (typeof detail === "object") {
    const nested = detail as Record<string, unknown>;
    const nestedMessage = nested.detail ?? nested.message ?? nested.error;
    if (nestedMessage) return String(nestedMessage).trim();
    try {
      return JSON.stringify(detail);
    } catch {
      return String(fallback || "").trim();
    }
  }
  return String(detail).trim();
}

function stringOrNumberOrNull(value: unknown): string | number | null {
  if (typeof value === "string" || typeof value === "number") return value;
  return null;
}

function stringOrNull(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

export async function archiveRequestJson<T extends Record<string, unknown> = Record<string, unknown>>(
  url: string,
  init?: RequestInit | null,
): Promise<T> {
  const response = await fetcher()(url, init || undefined);
  const payload = await readJsonSafe(response);
  const record = payload && typeof payload === "object" ? (payload as Record<string, unknown>) : {};
  if (!response.ok || record.ok !== true) {
    const detail = archiveErrorDetail(payload, `Request failed (${response.status})`);
    const error = new Error(detail || `Request failed (${response.status})`) as Error & {
      statusCode?: number;
      detail?: string;
    };
    error.statusCode = Number(response.status || 0);
    error.detail = detail;
    throw error;
  }
  return record as T;
}

export async function enrichArchiveOpenProjectStatus(rows: ArchiveRow[]): Promise<ArchiveRow[]> {
  const list = Array.isArray(rows) ? rows : [];
  const missingItems = list
    .filter((row) => !String(row.openproject_sync_status || "").trim())
    .map((row) => ({ entity_type: "archive_file", entity_id: Number(row.id || 0) }))
    .filter((item) => item.entity_id > 0);
  if (!missingItems.length) return list;

  try {
    const payload = await archiveRequestJson<{ ok: boolean; items?: Record<string, unknown>[] }>(
      "/api/v1/storage/openproject/status",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items: missingItems }),
      },
    );
    const map = new Map(
      (Array.isArray(payload.items) ? payload.items : []).map((item) => [Number(item.entity_id || 0), item]),
    );
    return list.map((row) => {
      const resolved = map.get(Number(row.id || 0));
      if (!resolved) return row;
      return {
        ...row,
        openproject_sync_status: String(resolved.sync_status ?? row.openproject_sync_status ?? ""),
        openproject_work_package_id:
          stringOrNumberOrNull(resolved.work_package_id) ??
          stringOrNumberOrNull(row.openproject_work_package_id),
        openproject_attachment_id:
          stringOrNumberOrNull(resolved.openproject_attachment_id) ??
          stringOrNumberOrNull(row.openproject_attachment_id),
        openproject_last_synced_at: stringOrNull(resolved.last_synced_at) ?? stringOrNull(row.openproject_last_synced_at),
      };
    });
  } catch (error) {
    console.error("Failed to fetch OpenProject status map for archive files", error);
    return list;
  }
}
