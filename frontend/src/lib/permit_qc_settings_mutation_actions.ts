import {
  buildControlItemDeactivatePayload,
  buildTemplateCheckDeactivatePayload,
  buildTemplateStationDeactivatePayload,
} from "./permit_qc_settings_actions";
import {
  activateTemplateSettingsAction,
  type PermitQcSettingsActionDeps,
  saveControlItemSettingsAction,
  saveTemplateCheckSettingsAction,
  saveTemplateStationSettingsAction,
} from "./permit_qc_settings_action_runners";

export async function handleToggleTemplateRowActiveSettings(input: {
  actionDeps: PermitQcSettingsActionDeps;
  templateId: number;
  isActive: boolean;
  isDefault: boolean;
}): Promise<void> {
  if (input.templateId <= 0) {
    throw new Error("Template id is required.");
  }
  await activateTemplateSettingsAction(input.actionDeps, input.templateId, {
    is_active: input.isActive,
    is_default: input.isDefault,
  });
}

export async function handleDeactivateControlItemSettings(input: {
  actionDeps: PermitQcSettingsActionDeps;
  itemId: number;
  item: Record<string, unknown>;
}): Promise<void> {
  await saveControlItemSettingsAction(input.actionDeps, buildControlItemDeactivatePayload(input.itemId, input.item));
}

export async function handleDeactivateStationSettings(input: {
  actionDeps: PermitQcSettingsActionDeps;
  templateId: number;
  stationId: number;
  station: Record<string, unknown>;
}): Promise<void> {
  await saveTemplateStationSettingsAction(
    input.actionDeps,
    input.templateId,
    buildTemplateStationDeactivatePayload(input.stationId, input.station)
  );
}

export async function handleDeactivateCheckSettings(input: {
  actionDeps: PermitQcSettingsActionDeps;
  templateId: number;
  stationId: number;
  checkId: number;
  check: Record<string, unknown>;
}): Promise<void> {
  await saveTemplateCheckSettingsAction(
    input.actionDeps,
    input.templateId,
    buildTemplateCheckDeactivatePayload(input.checkId, input.stationId, input.check)
  );
}
