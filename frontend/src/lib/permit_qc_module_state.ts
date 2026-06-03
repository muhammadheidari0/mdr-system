export type PermitQcModuleState = Record<string, unknown>;

const MODULE_STATE: Record<string, PermitQcModuleState> = {};

function normalizeModuleKey(moduleKey: string): string {
  return String(moduleKey ?? "").trim().toLowerCase();
}

export function ensureModuleState(moduleKey: string): PermitQcModuleState {
  const key = normalizeModuleKey(moduleKey);
  if (!MODULE_STATE[key]) {
    MODULE_STATE[key] = {
      initialized: false,
      actions: {},
      catalog: {},
      selectedPermitId: 0,
      rows: [],
    };
  }
  return MODULE_STATE[key];
}
