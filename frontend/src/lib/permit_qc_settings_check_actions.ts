import { buildControlItemPayload, buildTemplateCheckPayload } from "./permit_qc_settings_actions";
import {
  type PermitQcSettingsActionDeps,
  saveControlItemSettingsAction,
  saveTemplateCheckSettingsAction,
} from "./permit_qc_settings_action_runners";

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
}

export async function handleAddDrawerControlItemSettings(input: {
  actionDeps: PermitQcSettingsActionDeps;
  templateId: number;
  stationId: number;
  controlItemId: number;
  checkCode: string;
  checkLabel: string;
  checkType?: string;
  isRequired: boolean;
  sortOrder: number;
  duplicateExists: boolean;
  notify: (message: string, tone?: string) => void;
}): Promise<string | null> {
  if (input.templateId <= 0 || input.stationId <= 0 || input.controlItemId <= 0) {
    throw new Error("Template, station, and control item are required.");
  }
  if (input.duplicateExists) {
    input.notify("Ø§ÛŒÙ† Ø¢ÛŒØªÙ… Ù‚Ø¨Ù„Ø§ Ø¨Ù‡ Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ Ø§Ø¶Ø§ÙÙ‡ Ø´Ø¯Ù‡ Ø§Ø³Øª.", "warning");
    return null;
  }
  const payload = buildTemplateCheckPayload({
    stationId: input.stationId,
    controlItemId: input.controlItemId,
    checkCode: input.checkCode,
    checkLabel: input.checkLabel,
    checkType: input.checkType,
    isRequired: input.isRequired,
    isActive: true,
    sortOrder: input.sortOrder,
  });
  await saveTemplateCheckSettingsAction(input.actionDeps, input.templateId, payload);
  input.notify("Ø¢ÛŒØªÙ… Ú©Ù†ØªØ±Ù„ÛŒ Ø¨Ù‡ Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ Ø§Ø¶Ø§ÙÙ‡ Ø´Ø¯.", "success");
  return input.checkCode;
}

export async function handleQuickCreateDrawerControlItemSettings(input: {
  actionDeps: PermitQcSettingsActionDeps;
  templateId: number;
  stationId: number;
  code: string;
  label: string;
  description?: string;
  topicCode?: string;
  checkType?: string;
  isRequired: boolean;
  catalogSortOrder: number;
  checkSortOrder: number;
  duplicateExists: boolean;
  notify: (message: string, tone?: string) => void;
}): Promise<{ controlItemId: number; checkCode: string } | null> {
  if (input.templateId <= 0 || input.stationId <= 0) {
    throw new Error("Template and station are required.");
  }
  if (!input.label) {
    input.notify("Ø¹Ù†ÙˆØ§Ù† Ø¢ÛŒØªÙ… Ú©Ù†ØªØ±Ù„ÛŒ Ø§Ù„Ø²Ø§Ù…ÛŒ Ø§Ø³Øª.", "error");
    return null;
  }
  if (input.duplicateExists) {
    input.notify("Ø§ÛŒÙ† Ø¢ÛŒØªÙ… Ú©Ù†ØªØ±Ù„ÛŒ Ù‚Ø¨Ù„Ø§ Ø¯Ø± Ù‡Ù…ÛŒÙ† Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ Ø«Ø¨Øª Ø´Ø¯Ù‡ Ø§Ø³Øª.", "warning");
    return null;
  }
  const itemPayload = buildControlItemPayload({
    code: input.code,
    label: input.label,
    description: input.description,
    topicCode: input.topicCode,
    checkType: input.checkType,
    isRequired: input.isRequired,
    isActive: true,
    sortOrder: input.catalogSortOrder,
  });
  const body = await saveControlItemSettingsAction(input.actionDeps, itemPayload);
  const item = asRecord(body.data);
  const checkCode = String(item.code || input.code);
  const controlItemId = Number(item.id || 0) || null;
  const checkPayload = buildTemplateCheckPayload({
    stationId: input.stationId,
    controlItemId,
    checkCode,
    checkLabel: String(item.label || input.label),
    checkType: String(item.check_type || input.checkType || "BOOLEAN"),
    isRequired: Boolean(item.is_required ?? input.isRequired),
    isActive: true,
    sortOrder: input.checkSortOrder,
  });
  await saveTemplateCheckSettingsAction(input.actionDeps, input.templateId, checkPayload);
  input.notify("Ø¢ÛŒØªÙ… Ø¬Ø¯ÛŒØ¯ Ø³Ø§Ø®ØªÙ‡ Ùˆ Ø¨Ù‡ Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ Ø§Ø¶Ø§ÙÙ‡ Ø´Ø¯.", "success");
  return {
    controlItemId: Number(controlItemId || 0),
    checkCode,
  };
}
