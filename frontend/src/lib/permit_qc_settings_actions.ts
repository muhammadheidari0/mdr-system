type SettingsPayload = Record<string, unknown>;

function withOptionalId(payload: SettingsPayload, id?: number): SettingsPayload {
  if (Number(id || 0) > 0) payload.id = Number(id);
  return payload;
}

function optionalText(value: unknown): string | null {
  const text = String(value ?? "").trim();
  return text || null;
}

export function buildTemplateSettingsPayload(input: {
  id?: number;
  code?: string | null;
  name: string;
  description?: string | null;
  topicCode?: string | null;
  isActive: boolean;
  isDefault: boolean;
}): SettingsPayload {
  return withOptionalId(
    {
      code: optionalText(input.code),
      name: input.name,
      description: optionalText(input.description),
      project_code: null,
      discipline_code: null,
      topic_code: optionalText(input.topicCode),
      is_active: input.isActive,
      is_default: input.isDefault,
    },
    input.id
  );
}

export function buildTopicCategoryPayload(input: {
  categoryCode: string;
  categoryLabel: string;
  code: string;
  isActive: boolean;
}): SettingsPayload {
  return {
    code: input.code,
    category_code: input.categoryCode,
    category_label: input.categoryLabel,
    label: input.categoryLabel,
    description: "__CATEGORY__",
    sort_order: 0,
    is_active: input.isActive,
  };
}

export function buildTopicPayload(input: {
  id?: number;
  code: string;
  categoryCode: string;
  categoryLabel: string;
  label: string;
  description?: string | null;
  sortOrder: number;
  isActive: boolean;
}): SettingsPayload {
  return withOptionalId(
    {
      code: input.code,
      category_code: input.categoryCode,
      category_label: input.categoryLabel,
      label: input.label,
      description: optionalText(input.description),
      sort_order: Number(input.sortOrder || 0),
      is_active: input.isActive,
    },
    input.id
  );
}

export function buildControlItemPayload(input: {
  id?: number;
  code: string;
  label: string;
  description?: string | null;
  topicCode?: string | null;
  checkType?: string | null;
  isRequired: boolean;
  isActive: boolean;
  sortOrder: number;
}): SettingsPayload {
  return withOptionalId(
    {
      code: input.code,
      label: input.label,
      description: optionalText(input.description),
      topic_code: optionalText(input.topicCode),
      check_type: input.checkType || "BOOLEAN",
      is_required: input.isRequired,
      is_active: input.isActive,
      sort_order: Number(input.sortOrder || 0),
    },
    input.id
  );
}

export function buildControlItemDeactivatePayload(itemId: number, item: Record<string, unknown>): SettingsPayload {
  return {
    id: itemId,
    code: item.code,
    label: item.label,
    description: item.description || null,
    topic_code: item.topic_code || null,
    check_type: item.check_type || "BOOLEAN",
    is_required: Boolean(item.is_required),
    is_active: false,
    sort_order: Number(item.sort_order || 0),
  };
}

export function buildTemplateAssignmentPayload(input: {
  id?: number;
  templateId: number;
  projectCode?: string | null;
  disciplineCode?: string | null;
  topicCode?: string | null;
  workPackage?: string | null;
  contractorOrgId?: string | null;
  organizationContractId?: string | null;
  priority: number;
  isActive: boolean;
}): SettingsPayload {
  return withOptionalId(
    {
      template_id: Number(input.templateId || 0),
      project_code: optionalText(input.projectCode),
      discipline_code: optionalText(input.disciplineCode),
      topic_code: optionalText(input.topicCode),
      work_package: optionalText(input.workPackage),
      contractor_org_id: optionalText(input.contractorOrgId),
      organization_contract_id: optionalText(input.organizationContractId),
      priority: Number(input.priority || 100),
      is_active: input.isActive,
    },
    input.id
  );
}

export function buildTemplateStationPayload(input: {
  id?: number;
  stationKey: string;
  stationLabel: string;
  isRequired: boolean;
  isHoldPoint?: boolean;
  holdPointNote?: string | null;
  isActive: boolean;
  sortOrder: number;
}): SettingsPayload {
  const isHoldPoint = Boolean(input.isHoldPoint);
  return withOptionalId(
    {
      station_key: input.stationKey,
      station_label: input.stationLabel,
      topic_code: null,
      organization_id: null,
      is_required: input.isRequired || isHoldPoint,
      is_hold_point: isHoldPoint,
      hold_point_note: optionalText(input.holdPointNote),
      is_active: input.isActive,
      sort_order: Number(input.sortOrder || 0),
    },
    input.id
  );
}

export function buildTemplateStationDeactivatePayload(stationId: number, station: Record<string, unknown>): SettingsPayload {
  return {
    id: stationId,
    station_key: station.station_key,
    station_label: station.station_label,
    topic_code: null,
    organization_id: null,
    is_required: Boolean(station.is_required) || Boolean(station.is_hold_point),
    is_hold_point: Boolean(station.is_hold_point),
    hold_point_note: optionalText(station.hold_point_note),
    is_active: false,
    sort_order: Number(station.sort_order || 0),
  };
}

export function buildTemplateCheckPayload(input: {
  id?: number;
  stationId: number;
  controlItemId?: string | number | null;
  checkCode: string;
  checkLabel: string;
  checkType?: string | null;
  isRequired: boolean;
  isActive: boolean;
  sortOrder: number;
}): SettingsPayload {
  return withOptionalId(
    {
      station_id: Number(input.stationId || 0),
      control_item_id: input.controlItemId || null,
      check_code: input.checkCode,
      check_label: input.checkLabel,
      check_type: input.checkType || "BOOLEAN",
      is_required: input.isRequired,
      is_active: input.isActive,
      sort_order: Number(input.sortOrder || 0),
    },
    input.id
  );
}

export function buildTemplateCheckDeactivatePayload(
  checkId: number,
  stationId: number,
  check: Record<string, unknown>
): SettingsPayload {
  return {
    id: checkId,
    station_id: stationId,
    control_item_id: check.control_item_id || null,
    check_code: check.check_code,
    check_label: check.check_label,
    check_type: check.check_type || "BOOLEAN",
    is_required: Boolean(check.is_required),
    is_active: false,
    sort_order: Number(check.sort_order || 0),
  };
}
