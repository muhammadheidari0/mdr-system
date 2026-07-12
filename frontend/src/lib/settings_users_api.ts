export interface UsersRequestOptions {
  signal?: AbortSignal;
}

export interface UserSavePayload {
  email?: string;
  password?: string;
  full_name?: string;
  organization_id?: number | null;
  organization_role?: string;
  is_active?: boolean;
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

export function fetchUsersPage(query: string, options: UsersRequestOptions = {}): Promise<Response> {
  return authFetch(`/api/v1/users/paged?${query}`, { signal: options.signal });
}

export function fetchUsersLegacy(query: string, options: UsersRequestOptions = {}): Promise<Response> {
  return authFetch(`/api/v1/users/?${query}`, { signal: options.signal });
}

export function fetchUserOrganizations(options: UsersRequestOptions = {}): Promise<Response> {
  return authFetch("/api/v1/users/organizations/catalog", { signal: options.signal });
}

export function saveUserPayload(userId: string | number | null | undefined, payload: UserSavePayload): Promise<Response> {
  const isEdit = Boolean(userId);
  return authFetch(isEdit ? `/api/v1/users/${userId}` : "/api/v1/users/", {
    method: isEdit ? "PUT" : "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function deleteUserById(userId: string | number): Promise<Response> {
  return authFetch(`/api/v1/users/${userId}`, { method: "DELETE" });
}
