export type PermitQcCreatePayloadInput = {
  key: string;
  selectedScope: Record<string, unknown> | null;
  selectedTemplate: Record<string, unknown> | null;
  inputValue: (id: string) => string;
};

function text(value: unknown): string {
  return String(value ?? "").trim();
}

export function buildPermitFormPayload(input: PermitQcCreatePayloadInput): Record<string, unknown> {
  const { key, selectedScope, selectedTemplate, inputValue } = input;
  const field = (name: string): string => inputValue(`pqc-form-${name}-${key}`);
  const templateTopicCode = text(selectedTemplate?.topic_code);
  const derivedTitle =
    text(selectedTemplate?.name) ||
    text(selectedScope?.template_name) ||
    text(selectedTemplate?.code) ||
    text(selectedScope?.template_code);

  return {
    title: derivedTitle,
    permit_no: field("no"),
    permit_date: field("date"),
    description: field("description"),
    wall_name: field("wall"),
    floor_label: field("floor"),
    elevation_start: field("elev-start"),
    elevation_end: field("elev-end"),
    project_code: text(selectedScope?.project_code) || field("project") || text(selectedTemplate?.project_code),
    discipline_code: text(selectedScope?.discipline_code) || field("discipline") || text(selectedTemplate?.discipline_code),
    topic_code: templateTopicCode || text(selectedScope?.topic_code) || field("topic"),
    organization_contract_id: field("contract") || text(selectedScope?.organization_contract_id),
    work_package: field("work-package") || text(selectedScope?.work_package),
    contract_number: field("contract-number") || text(selectedScope?.contract_number),
    contract_subject: field("contract-subject") || text(selectedScope?.contract_subject),
    contract_block: field("contract-block") || text(selectedScope?.contract_block),
    template_id: field("template-real-id") || text(selectedScope?.template_id) || field("template-id"),
    template_assignment_id: field("template-assignment") || text(selectedScope?.template_assignment_id),
    consultant_org_id: field("consultant-org"),
    approver_org_id: field("consultant-org"),
  };
}
