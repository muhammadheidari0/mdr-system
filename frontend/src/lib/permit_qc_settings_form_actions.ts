import {
  buildControlItemPayload,
  buildTemplateAssignmentPayload,
  buildTemplateCheckPayload,
  buildTemplateSettingsPayload,
  buildTemplateStationPayload,
  buildTopicCategoryPayload,
  buildTopicPayload,
} from "./permit_qc_settings_actions";
import {
  activateTemplateSettingsAction,
  type PermitQcSettingsActionDeps,
  saveControlItemSettingsAction,
  saveTemplateAssignmentSettingsAction,
  saveTemplateCheckSettingsAction,
  saveTemplateSettingsAction,
  saveTemplateStationSettingsAction,
  saveTopicSettingsAction,
} from "./permit_qc_settings_action_runners";

export async function handleSaveTemplateSettings(input: {
  actionDeps: PermitQcSettingsActionDeps;
  idValue: number;
  code?: string;
  name: string;
  description?: string;
  topicCategory?: string;
  topicCode?: string;
  isActive: boolean;
  isDefault: boolean;
  selectedTemplateId: number;
  notify: (message: string, tone?: string) => void;
}): Promise<number | null> {
  if (!input.name) {
    input.notify("نام الگو الزامی است.", "error");
    return null;
  }
  if (!input.topicCategory || !input.topicCode) {
    input.notify("برای الگو، رسته و موضوع را انتخاب کنید.", "error");
    return null;
  }
  const payload = buildTemplateSettingsPayload({
    id: input.idValue,
    code: input.code,
    name: input.name,
    description: input.description,
    topicCode: input.topicCode,
    isActive: input.isActive,
    isDefault: input.isDefault,
  });
  const result = await saveTemplateSettingsAction(
    input.actionDeps,
    payload,
    input.idValue || input.selectedTemplateId || 0
  );
  input.notify("Template با موفقیت ذخیره شد.", "success");
  return result.templateId;
}

export async function handleSaveTopicCategorySettings(input: {
  actionDeps: PermitQcSettingsActionDeps;
  categoryLabel: string;
  existingCategoryCode?: string;
  existingCategoryLabel?: string;
  categoryCode: string;
  generatedCode: string;
  isActive: boolean;
  notify: (message: string, tone?: string) => void;
}): Promise<
  | { mode: "invalid" }
  | { mode: "existing"; categoryCode: string; categoryLabel: string }
  | { mode: "created"; categoryCode: string; categoryLabel: string }
> {
  if (!input.categoryLabel) {
    input.notify("عنوان رسته الزامی است.", "error");
    return { mode: "invalid" };
  }
  if (input.existingCategoryCode) {
    input.notify("این رسته قبلا وجود دارد؛ موضوع جدید را زیر همین رسته تعریف کنید.", "info");
    return {
      mode: "existing",
      categoryCode: input.existingCategoryCode,
      categoryLabel: input.existingCategoryLabel || input.categoryLabel,
    };
  }
  const payload = buildTopicCategoryPayload({
    categoryCode: input.categoryCode,
    categoryLabel: input.categoryLabel,
    code: input.generatedCode,
    isActive: input.isActive,
  });
  await saveTopicSettingsAction(input.actionDeps, payload);
  input.notify("رسته ذخیره شد. حالا موضوع این رسته را تعریف کنید.", "success");
  return {
    mode: "created",
    categoryCode: input.categoryCode,
    categoryLabel: input.categoryLabel,
  };
}

export async function handleSaveTopicSettings(input: {
  actionDeps: PermitQcSettingsActionDeps;
  idValue: number;
  categoryCode: string;
  categoryLabel: string;
  code: string;
  label: string;
  description?: string;
  sortOrder: number;
  isActive: boolean;
  notify: (message: string, tone?: string) => void;
}): Promise<boolean> {
  if (!input.categoryCode || !input.categoryLabel) {
    input.notify("انتخاب یا ورود رسته الزامی است.", "error");
    return false;
  }
  if (!input.label) {
    input.notify("عنوان موضوع الزامی است.", "error");
    return false;
  }
  const payload = buildTopicPayload({
    id: input.idValue,
    code: input.code,
    categoryCode: input.categoryCode,
    categoryLabel: input.categoryLabel,
    label: input.label,
    description: input.description,
    sortOrder: input.sortOrder,
    isActive: input.isActive,
  });
  await saveTopicSettingsAction(input.actionDeps, payload);
  input.notify("موضوع با موفقیت ذخیره شد.", "success");
  return true;
}

export async function handleSaveControlItemSettings(input: {
  actionDeps: PermitQcSettingsActionDeps;
  idValue: number;
  code: string;
  label: string;
  description?: string;
  topicCode?: string;
  checkType?: string;
  isRequired: boolean;
  isActive: boolean;
  sortOrder: number;
  notify: (message: string, tone?: string) => void;
}): Promise<boolean> {
  if (!input.label) {
    input.notify("عنوان آیتم کنترلی الزامی است.", "error");
    return false;
  }
  const payload = buildControlItemPayload({
    id: input.idValue,
    code: input.code,
    label: input.label,
    description: input.description,
    topicCode: input.topicCode,
    checkType: input.checkType,
    isRequired: input.isRequired,
    isActive: input.isActive,
    sortOrder: input.sortOrder,
  });
  await saveControlItemSettingsAction(input.actionDeps, payload);
  return true;
}

export async function handleSaveAssignmentSettings(input: {
  actionDeps: PermitQcSettingsActionDeps;
  idValue: number;
  templateId: number;
  projectCode?: string;
  disciplineCode?: string;
  workPackage?: string;
  contractorOrgId?: string;
  organizationContractId?: string;
  priority: number;
  isActive: boolean;
}): Promise<boolean> {
  if (input.templateId <= 0) {
    throw new Error("Template is required for assignment rule.");
  }
  const payload = buildTemplateAssignmentPayload({
    id: input.idValue,
    templateId: input.templateId,
    projectCode: input.projectCode,
    disciplineCode: input.disciplineCode,
    topicCode: null,
    workPackage: input.workPackage,
    contractorOrgId: input.contractorOrgId,
    organizationContractId: input.organizationContractId,
    priority: input.priority,
    isActive: input.isActive,
  });
  await saveTemplateAssignmentSettingsAction(input.actionDeps, payload);
  return true;
}

export async function handleActivateTemplateSettings(input: {
  actionDeps: PermitQcSettingsActionDeps;
  templateId: number;
  isActive: boolean;
  isDefault: boolean;
}): Promise<boolean> {
  if (input.templateId <= 0) {
    throw new Error("شناسه الگو الزامی است.");
  }
  await activateTemplateSettingsAction(input.actionDeps, input.templateId, {
    is_active: input.isActive,
    is_default: input.isDefault,
  });
  return true;
}

export async function handleSaveStationSettings(input: {
  actionDeps: PermitQcSettingsActionDeps;
  templateId: number;
  stationId: number;
  stationKey: string;
  stationLabel: string;
  isRequired: boolean;
  isHoldPoint?: boolean;
  holdPointNote?: string;
  isActive: boolean;
  sortOrder: number;
  notify: (message: string, tone?: string) => void;
}): Promise<string | null> {
  if (input.templateId <= 0) {
    throw new Error("برای ایستگاه، شناسه الگو الزامی است.");
  }
  if (!input.stationLabel) {
    input.notify("عنوان ایستگاه الزامی است.", "error");
    return null;
  }
  const payload = buildTemplateStationPayload({
    id: input.stationId,
    stationKey: input.stationKey,
    stationLabel: input.stationLabel,
    isRequired: input.isRequired,
    isHoldPoint: Boolean(input.isHoldPoint),
    holdPointNote: input.holdPointNote,
    isActive: input.isActive,
    sortOrder: input.sortOrder,
  });
  await saveTemplateStationSettingsAction(input.actionDeps, input.templateId, payload);
  input.notify("ایستگاه ذخیره شد.", "success");
  return input.stationKey;
}

export async function handleSaveCheckSettings(input: {
  actionDeps: PermitQcSettingsActionDeps;
  templateId: number;
  stationId: number;
  checkId: number;
  checkCode: string;
  checkLabel: string;
  checkType?: string;
  isRequired: boolean;
  isActive: boolean;
  sortOrder: number;
  duplicateExists: boolean;
  stationExists: boolean;
  notify: (message: string, tone?: string) => void;
}): Promise<string | null> {
  if (input.templateId <= 0) {
    throw new Error("برای کنترل، شناسه الگو الزامی است.");
  }
  if (input.stationId <= 0) {
    throw new Error("برای کنترل، شناسه ایستگاه الزامی است.");
  }
  if (!input.stationExists) {
    throw new Error("ایستگاه انتخاب‌شده پیدا نشد.");
  }
  if (!input.checkLabel) {
    input.notify("عنوان آیتم کنترلی الزامی است.", "error");
    return null;
  }
  if (input.duplicateExists) {
    input.notify("این آیتم کنترلی قبلا در همین ایستگاه ثبت شده است.", "warning");
    return null;
  }
  const payload = buildTemplateCheckPayload({
    id: input.checkId,
    stationId: input.stationId,
    controlItemId: null,
    checkCode: input.checkCode,
    checkLabel: input.checkLabel,
    checkType: input.checkType,
    isRequired: input.isRequired,
    isActive: input.isActive,
    sortOrder: input.sortOrder,
  });
  await saveTemplateCheckSettingsAction(input.actionDeps, input.templateId, payload);
  input.notify("آیتم کنترلی ذخیره شد.", "success");
  return input.checkCode;
}
