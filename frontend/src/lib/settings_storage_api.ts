export type JsonRecord = Record<string, unknown>;
export type FetchWithAuth = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;

interface SettingsStorageWindow {
  fetchWithAuth?: FetchWithAuth;
}

function runtimeWindow(): SettingsStorageWindow {
  return window as unknown as SettingsStorageWindow;
}

function fetchWithAuth(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const fetcher = runtimeWindow().fetchWithAuth;
  return typeof fetcher === "function" ? fetcher(input, init) : window.fetch(input, init);
}

function normalizeDetailLine(item: unknown): string {
  if (!item || typeof item !== "object") return String(item ?? "").trim();
  const row = item as { field?: unknown; loc?: unknown; message?: unknown; detail?: unknown; msg?: unknown };
  const field = String(row.field ?? row.loc ?? "").trim();
  const text = String(row.message ?? row.detail ?? row.msg ?? "").trim();
  if (field && text) return `${field}: ${text}`;
  return text || JSON.stringify(item);
}

async function readJsonResponse(response: Response, fallbackMessage: string): Promise<JsonRecord> {
  if (!response.ok) {
    let message = `${fallbackMessage} (${response.status})`;
    let details: unknown = null;
    try {
      const body = (await response.clone().json()) as JsonRecord;
      details = body.detail;
      if (Array.isArray(details) && details.length) {
        const lines = details.map(normalizeDetailLine).filter(Boolean);
        if (lines.length) message = lines.join(" | ");
      } else {
        message = String(body.detail || body.message || message);
      }
    } catch {
      try {
        message = await response.text();
      } catch {
        // Keep fallback message.
      }
    }
    const error = new Error(message);
    if (Array.isArray(details)) (error as Error & { details?: unknown }).details = details;
    throw error;
  }
  return (await response.json()) as JsonRecord;
}

export async function settingsStorageRequest(
  url: string,
  options: RequestInit = {},
  fallbackMessage = "Request failed",
): Promise<JsonRecord> {
  const headers = new Headers(options.headers || {});
  const body = options.body;
  if (body !== undefined && !(body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetchWithAuth(url, { ...options, headers });
  return readJsonResponse(response, fallbackMessage);
}

export function getStoragePaths(signal?: AbortSignal): Promise<JsonRecord> {
  return settingsStorageRequest("/api/v1/settings/storage-paths", { signal }, "Storage paths request failed");
}

export function saveStoragePaths(payload: JsonRecord): Promise<JsonRecord> {
  return settingsStorageRequest(
    "/api/v1/settings/storage-paths",
    { method: "POST", body: JSON.stringify(payload) },
    "Storage paths save failed",
  );
}

export function getStoragePolicy(signal?: AbortSignal): Promise<JsonRecord> {
  return settingsStorageRequest("/api/v1/settings/storage-policy", { signal }, "Storage policy request failed");
}

export function saveStoragePolicy(payload: JsonRecord): Promise<JsonRecord> {
  return settingsStorageRequest(
    "/api/v1/settings/storage-policy",
    { method: "POST", body: JSON.stringify(payload) },
    "Storage policy save failed",
  );
}

export function getStorageIntegrations(signal?: AbortSignal): Promise<JsonRecord> {
  return settingsStorageRequest(
    "/api/v1/settings/storage-integrations",
    { signal },
    "Storage integrations request failed",
  );
}

export function saveStorageIntegrations(payload: JsonRecord): Promise<JsonRecord> {
  return settingsStorageRequest(
    "/api/v1/settings/storage-integrations",
    { method: "POST", body: JSON.stringify(payload) },
    "Storage integrations save failed",
  );
}

export function clearOpenProjectToken(): Promise<JsonRecord> {
  return settingsStorageRequest(
    "/api/v1/settings/storage-integrations/openproject/clear-token",
    { method: "POST" },
    "OpenProject token clear failed",
  );
}

export function getSiteCacheProfiles(signal?: AbortSignal): Promise<JsonRecord> {
  return settingsStorageRequest(
    "/api/v1/settings/site-cache/profiles?include_inactive=true",
    { signal },
    "Site Cache profiles request failed",
  );
}

export function getSiteCacheTokens(profileId: number, signal?: AbortSignal): Promise<JsonRecord> {
  return settingsStorageRequest(
    `/api/v1/settings/site-cache/tokens?profile_id=${Number(profileId || 0)}`,
    { signal },
    "Site Cache tokens request failed",
  );
}
