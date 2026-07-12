export interface OrganizationsListParams {
  includeInactive?: boolean;
  tree?: boolean;
  page?: number;
  pageSize?: number;
  search?: string;
  orgType?: string;
  status?: string;
}

export interface OrganizationsRequestOptions {
  signal?: AbortSignal;
}

declare global {
  interface Window {
    fetchWithAuth?: typeof fetch;
  }
}

function authFetch(url: string, options: RequestInit = {}): Promise<Response> {
  const requester = typeof window.fetchWithAuth === "function" ? window.fetchWithAuth : window.fetch.bind(window);
  return requester(url, options);
}

async function readJson(response: Response): Promise<any> {
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const payload = await response.clone().json();
      message = payload.detail || payload.message || message;
    } catch {
      const text = await response.text().catch(() => "");
      if (text) message = text;
    }
    throw new Error(message);
  }
  return response.json();
}

export async function listOrganizations(
  params: OrganizationsListParams = {},
  options: OrganizationsRequestOptions = {},
): Promise<any> {
  const query = new URLSearchParams();
  query.set("include_inactive", params.includeInactive === false ? "false" : "true");
  if (params.tree) query.set("tree", "true");
  if (params.page) query.set("page", String(params.page));
  if (params.pageSize) query.set("page_size", String(params.pageSize));
  if (params.search) query.set("search", params.search);
  if (params.orgType) query.set("org_type", params.orgType);
  if (params.status) query.set("status", params.status);
  const response = await authFetch(`/api/v1/settings/organizations?${query.toString()}`, {
    signal: options.signal,
  });
  return readJson(response);
}

export async function postOrganizationAction(path: "upsert" | "delete", payload: unknown): Promise<any> {
  const response = await authFetch(`/api/v1/settings/organizations/${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return readJson(response);
}
