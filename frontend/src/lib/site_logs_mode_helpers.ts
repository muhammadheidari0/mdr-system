import type { FormMode } from "./site_logs_sections";

export type SiteLogFormEditGroup = "base" | "claimed" | "verified" | "pms" | "note";

export interface SiteLogBoardCapabilities {
  canCreate: boolean;
  canVerify: boolean;
  canEdit: boolean;
}

const SITE_LOG_GENERAL_INFO_CONTROL_PREFIXES = [
  "sl-form-project",
  "sl-form-contract-block",
  "sl-form-organization",
  "sl-form-contract-subject",
  "sl-form-log-type",
  "sl-form-log-date",
  "sl-form-work-status",
  "sl-form-shift",
  "sl-form-weather",
  "sl-form-current-work",
  "sl-form-next-plan",
];

function normalizeKey(value: unknown): string {
  return String(value ?? "").trim().toLowerCase();
}

export function siteLogBoardCapabilities(
  moduleKey: string,
  tabKey: string,
  canEdit: boolean
): SiteLogBoardCapabilities {
  const isContractorExecution = normalizeKey(moduleKey) === "contractor" && normalizeKey(tabKey) === "execution";
  const isConsultantInspection = normalizeKey(moduleKey) === "consultant" && normalizeKey(tabKey) === "inspection";
  return {
    canCreate: canEdit && isContractorExecution,
    canVerify: canEdit && isConsultantInspection,
    canEdit,
  };
}

export function canEditSiteLogField(
  group: SiteLogFormEditGroup,
  mode: FormMode,
  capabilities: Pick<SiteLogBoardCapabilities, "canCreate" | "canVerify">
): boolean {
  if (mode === "detail") return false;
  if (mode === "verify") return capabilities.canVerify && (group === "verified" || group === "pms" || group === "note");
  if (group === "verified" && !capabilities.canVerify) return false;
  if (group === "pms") return capabilities.canCreate || capabilities.canVerify;
  return capabilities.canCreate || capabilities.canVerify;
}

export function isSiteLogGeneralInfoLocked(mode: FormMode): boolean {
  return mode === "verify" || mode === "detail";
}

export function siteLogGeneralInfoControlIds(key: string): string[] {
  return SITE_LOG_GENERAL_INFO_CONTROL_PREFIXES.map((prefix) => `${prefix}-${key}`);
}

export function shouldShowSiteLogReturnAction(mode: FormMode): boolean {
  return mode === "verify";
}
