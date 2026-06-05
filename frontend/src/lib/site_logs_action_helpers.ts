import type { FormMode, SectionKind } from "./site_logs_sections";

export interface SiteLogActionContext {
  moduleKey: string;
  tabKey: string;
}

export interface SiteLogWorkflowActionHandlers {
  saveForm: (moduleKey: string, tabKey: string) => void;
  submitForm: (moduleKey: string, tabKey: string) => void;
  verifyForm: (moduleKey: string, tabKey: string) => void;
  returnForm: (moduleKey: string, tabKey: string) => void;
}

export type SiteLogSectionRowAction = "add" | "copy-last" | "remove";
export type SiteLogBoardFilterAction = "organization" | "reload";

function normalizeActionValue(value: unknown): string {
  return String(value ?? "").trim().toLowerCase();
}

export function siteLogOpenModeForAction(action: string): FormMode | null {
  if (action === "open-edit") return "edit";
  if (action === "open-detail") return "detail";
  if (action === "open-verify") return "verify";
  return null;
}

export function handleSiteLogWorkflowAction(
  action: string,
  context: SiteLogActionContext,
  handlers: SiteLogWorkflowActionHandlers
): boolean {
  if (action === "save-form") {
    handlers.saveForm(context.moduleKey, context.tabKey);
    return true;
  }
  if (action === "submit-form") {
    handlers.submitForm(context.moduleKey, context.tabKey);
    return true;
  }
  if (action === "verify-form") {
    handlers.verifyForm(context.moduleKey, context.tabKey);
    return true;
  }
  if (action === "return-form") {
    handlers.returnForm(context.moduleKey, context.tabKey);
    return true;
  }
  return false;
}

export function siteLogRowAttachmentSectionForAction(action: string, section: unknown): SectionKind | null {
  if (action === "upload-report-attachment-row") return "report_attachment";
  if (action === "upload-row-attachment") return normalizeActionValue(section) as SectionKind;
  return null;
}

export function siteLogSectionRowActionForAction(action: string): SiteLogSectionRowAction | null {
  if (action === "add-row") return "add";
  if (action === "copy-last-row") return "copy-last";
  if (action === "remove-row") return "remove";
  return null;
}

export function siteLogBoardFilterActionForAction(action: string): SiteLogBoardFilterAction | null {
  if (action === "filter-organization") return "organization";
  if (
    action === "filter-project" ||
    action === "filter-contract" ||
    action === "filter-log-type" ||
    action === "filter-status" ||
    action === "filter-work-status" ||
    action === "filter-date-from" ||
    action === "filter-date-to"
  ) {
    return "reload";
  }
  return null;
}
