export const DEFAULT_PERMISSION_CATEGORIES = ["consultant", "contractor", "employer", "dcc"] as const;
export const DEFAULT_PERMISSION_ROLES = ["manager", "dcc", "project_control", "user", "viewer"] as const;
export const DEFAULT_PERMISSION_SUBTABS = ["overview", "expert", "scope", "effective"] as const;

export type PermissionCategory = (typeof DEFAULT_PERMISSION_CATEGORIES)[number] | string;
export type PermissionRole = (typeof DEFAULT_PERMISSION_ROLES)[number] | string;
export type PermissionScopeRole = {
  projects: string[];
  disciplines: string[];
};
export type PermissionScopePayload = Record<string, PermissionScopeRole>;

function normalizeListValue(value: unknown): string {
  return String(value ?? "").trim();
}

export function normalizePermissionCategoryKey(
  value: unknown,
  allowed: readonly string[] = DEFAULT_PERMISSION_CATEGORIES,
  fallback = "consultant",
): PermissionCategory {
  const key = normalizeListValue(value).toLowerCase();
  return allowed.includes(key) ? key : fallback;
}

export function normalizePermissionRoleKey(
  value: unknown,
  allowed: readonly string[] = DEFAULT_PERMISSION_ROLES,
  fallback = "user",
): PermissionRole {
  const key = normalizeListValue(value).toLowerCase();
  return allowed.includes(key) ? key : fallback;
}

export function normalizePermissionSubtabKey(
  value: unknown,
  allowed: readonly string[] = DEFAULT_PERMISSION_SUBTABS,
  fallback = "overview",
): string {
  const key = normalizeListValue(value).toLowerCase();
  return allowed.includes(key) ? key : fallback;
}

export function clonePermissionValue<T>(value: T): T {
  return JSON.parse(JSON.stringify(value == null ? null : value)) as T;
}

export function normalizePermissionScopeValues(values: unknown): string[] {
  if (!Array.isArray(values)) return [];
  return Array.from(
    new Set(
      values
        .map((item) => normalizeListValue(item).toUpperCase())
        .filter(Boolean),
    ),
  ).sort();
}

export function createDefaultPermissionScope(roles: readonly string[] = DEFAULT_PERMISSION_ROLES): PermissionScopePayload {
  return roles.reduce<PermissionScopePayload>((acc, role) => {
    acc[role] = { projects: [], disciplines: [] };
    return acc;
  }, {});
}

export function normalizePermissionScopePayload(
  scope: unknown,
  roles: readonly string[] = DEFAULT_PERMISSION_ROLES,
): PermissionScopePayload {
  const normalized = createDefaultPermissionScope(roles);
  const source = scope && typeof scope === "object" ? (scope as Record<string, unknown>) : {};
  roles.forEach((role) => {
    const roleData = source[role] && typeof source[role] === "object"
      ? (source[role] as Record<string, unknown>)
      : {};
    normalized[role] = {
      projects: normalizePermissionScopeValues(roleData.projects),
      disciplines: normalizePermissionScopeValues(roleData.disciplines),
    };
  });
  return normalized;
}
