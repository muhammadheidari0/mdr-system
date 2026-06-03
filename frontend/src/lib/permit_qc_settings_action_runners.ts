import type { PermitQcDataBridge, PermitQcHttpDeps } from "./permit_qc_data";

type SettingsPayload = Record<string, unknown>;

type SettingsDataBridge = Pick<
  PermitQcDataBridge,
  | "activateTemplate"
  | "assignmentPreview"
  | "upsertControlItem"
  | "upsertTemplate"
  | "upsertTemplateAssignment"
  | "upsertTemplateCheck"
  | "upsertTemplateStation"
  | "upsertTopic"
>;

export interface PermitQcSettingsActionDeps {
  dataBridge: SettingsDataBridge;
  http: PermitQcHttpDeps;
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
}

export async function saveTemplateSettingsAction(
  deps: PermitQcSettingsActionDeps,
  payload: SettingsPayload,
  fallbackId = 0
): Promise<{ body: Record<string, unknown>; data: Record<string, unknown>; templateId: number }> {
  const body = asRecord(await deps.dataBridge.upsertTemplate(payload, deps.http));
  const data = asRecord(body.data);
  return {
    body,
    data,
    templateId: Number(data.id || payload.id || fallbackId || 0),
  };
}

export async function saveTopicSettingsAction(
  deps: PermitQcSettingsActionDeps,
  payload: SettingsPayload
): Promise<Record<string, unknown>> {
  return asRecord(await deps.dataBridge.upsertTopic(payload, deps.http));
}

export async function saveControlItemSettingsAction(
  deps: PermitQcSettingsActionDeps,
  payload: SettingsPayload
): Promise<Record<string, unknown>> {
  return asRecord(await deps.dataBridge.upsertControlItem(payload, deps.http));
}

export async function saveTemplateAssignmentSettingsAction(
  deps: PermitQcSettingsActionDeps,
  payload: SettingsPayload
): Promise<Record<string, unknown>> {
  return asRecord(await deps.dataBridge.upsertTemplateAssignment(payload, deps.http));
}

export async function activateTemplateSettingsAction(
  deps: PermitQcSettingsActionDeps,
  templateId: number,
  payload: SettingsPayload
): Promise<Record<string, unknown>> {
  return asRecord(await deps.dataBridge.activateTemplate(templateId, payload, deps.http));
}

export async function saveTemplateStationSettingsAction(
  deps: PermitQcSettingsActionDeps,
  templateId: number,
  payload: SettingsPayload
): Promise<Record<string, unknown>> {
  return asRecord(await deps.dataBridge.upsertTemplateStation(templateId, payload, deps.http));
}

export async function saveTemplateCheckSettingsAction(
  deps: PermitQcSettingsActionDeps,
  templateId: number,
  payload: SettingsPayload
): Promise<Record<string, unknown>> {
  return asRecord(await deps.dataBridge.upsertTemplateCheck(templateId, payload, deps.http));
}

export async function previewTemplateAssignmentSettingsAction(
  deps: PermitQcSettingsActionDeps,
  payload: SettingsPayload
): Promise<Record<string, unknown>> {
  return asRecord(await deps.dataBridge.assignmentPreview(payload, deps.http));
}
