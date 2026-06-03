import { norm, pickString, toInt, toIsoDate, upper } from "./permit_qc_shared";

export interface PermitQcCatalogScopeInput {
  source?: "form" | "filter";
  project_code?: unknown;
  discipline_code?: unknown;
  topic_code?: unknown;
  work_package?: unknown;
  organization_contract_id?: unknown;
  contractor_org_id?: unknown;
  selected_scope?: Record<string, unknown> | null;
}

export function buildCatalogScope(input: PermitQcCatalogScopeInput): Record<string, unknown> {
  const source = input.source || "form";
  const selectedScope = input.selected_scope || {};
  const lockedProject = norm(selectedScope.project_code);
  const lockedDiscipline = norm(selectedScope.discipline_code);
  const projectCode = norm(input.project_code);
  const disciplineCode = norm(input.discipline_code);
  const workProjectCode = source === "form" ? projectCode || lockedProject : projectCode;
  return {
    project_code: source === "form" ? lockedProject || null : projectCode || null,
    discipline_code: source === "form" ? lockedDiscipline || disciplineCode || null : disciplineCode || null,
    work_project_code: source === "form" ? workProjectCode || null : null,
    topic_code: norm(input.topic_code) || null,
    work_package: norm(input.work_package) || null,
    organization_contract_id: toInt(input.organization_contract_id),
    contractor_org_id: toInt(input.contractor_org_id),
  };
}

export function buildCreatePayload(moduleKey: string, payload: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {
    module_key: norm(moduleKey) || "contractor",
    description: norm(payload.description) || null,
    wall_name: norm(payload.wall_name) || null,
    floor_label: norm(payload.floor_label) || null,
    elevation_start: norm(payload.elevation_start) || null,
    elevation_end: norm(payload.elevation_end) || null,
    project_code: upper(payload.project_code),
    discipline_code: upper(payload.discipline_code),
    topic_code: upper(payload.topic_code) || null,
    work_package: upper(payload.work_package) || null,
    organization_contract_id: toInt(payload.organization_contract_id),
    contract_number: norm(payload.contract_number) || null,
    contract_subject: norm(payload.contract_subject) || null,
    contract_block: norm(payload.contract_block) || null,
    template_id: toInt(payload.template_id),
    template_assignment_id: toInt(payload.template_assignment_id),
    consultant_org_id: toInt(payload.consultant_org_id),
    approver_org_id: toInt(payload.approver_org_id) || toInt(payload.consultant_org_id),
  };
  const title = norm(payload.title);
  if (title) out.title = title;
  const permitNo = norm(payload.permit_no);
  if (permitNo) out.permit_no = permitNo;
  const permitDate = toIsoDate(payload.permit_date);
  if (permitDate) out.permit_date = permitDate;
  return out;
}

export function buildUpdatePayload(payload: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  const permitNo = pickString(payload, "permit_no");
  if (permitNo !== undefined) out.permit_no = permitNo;
  if ("permit_date" in payload) out.permit_date = toIsoDate(payload.permit_date);
  const title = pickString(payload, "title");
  if (title !== undefined) out.title = title;
  if ("description" in payload) out.description = norm(payload.description) || null;
  if ("wall_name" in payload) out.wall_name = norm(payload.wall_name) || null;
  if ("floor_label" in payload) out.floor_label = norm(payload.floor_label) || null;
  if ("elevation_start" in payload) out.elevation_start = norm(payload.elevation_start) || null;
  if ("elevation_end" in payload) out.elevation_end = norm(payload.elevation_end) || null;
  if ("project_code" in payload) out.project_code = upper(payload.project_code);
  if ("discipline_code" in payload) out.discipline_code = upper(payload.discipline_code);
  if ("topic_code" in payload) out.topic_code = upper(payload.topic_code) || null;
  if ("work_package" in payload) out.work_package = upper(payload.work_package) || null;
  if ("organization_contract_id" in payload) out.organization_contract_id = toInt(payload.organization_contract_id);
  if ("contract_number" in payload) out.contract_number = norm(payload.contract_number) || null;
  if ("contract_subject" in payload) out.contract_subject = norm(payload.contract_subject) || null;
  if ("contract_block" in payload) out.contract_block = norm(payload.contract_block) || null;
  if ("template_id" in payload) out.template_id = toInt(payload.template_id);
  if ("template_assignment_id" in payload) out.template_assignment_id = toInt(payload.template_assignment_id);
  if ("consultant_org_id" in payload) out.consultant_org_id = toInt(payload.consultant_org_id);
  if ("approver_org_id" in payload) out.approver_org_id = toInt(payload.approver_org_id);
  return out;
}
