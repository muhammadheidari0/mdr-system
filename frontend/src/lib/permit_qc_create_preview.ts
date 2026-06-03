export type PermitQcPreviewRuntimeDeps = {
  fetch: (url: string, init?: RequestInit) => Promise<Response>;
};

export type PermitQcPreviewDataBridge = {
  assignmentPreview: (
    query: Record<string, unknown>,
    deps: PermitQcPreviewRuntimeDeps
  ) => Promise<Record<string, unknown>>;
};

export type PermitQcPreviewActionInput = {
  moduleKey: string;
  key: string;
  host: HTMLElement | null;
  payload: Record<string, unknown>;
  scopeOption: Record<string, unknown> | null;
  selectedTemplate: Record<string, unknown> | null;
  topics: Record<string, unknown>[];
  deps: PermitQcPreviewRuntimeDeps;
  dataBridge: PermitQcPreviewDataBridge;
  esc: (value: unknown) => string;
  topicRowByCode: (rows: Record<string, unknown>[], topicCode: unknown) => Record<string, unknown> | null;
  topicLabel: (row: Record<string, unknown>) => string;
  topicCategoryLabel: (row: Record<string, unknown> | null | undefined) => string;
  templatePreviewStationsHtml: (template: Record<string, unknown>) => string;
  showTemplateScopeMessage: (
    moduleKey: string,
    message: string,
    tone?: "info" | "warning" | "error"
  ) => void;
};

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
}

function text(value: unknown): string {
  return String(value ?? "").trim();
}

function renderLocalTemplatePreview(input: PermitQcPreviewActionInput, template: Record<string, unknown>): void {
  const topicCode = text(template.topic_code || input.scopeOption?.topic_code || input.payload.topic_code);
  const topic = input.topicRowByCode(input.topics, topicCode);
  if (!input.host) return;

  const hasAssignment = Boolean(text(input.payload.template_assignment_id));
  const ruleLabel = hasAssignment ? `Rule #${input.esc(input.payload.template_assignment_id)}` : "Template";
  const lockedProject = text(input.scopeOption?.project_code);
  const scopeHint = lockedProject
    ? `پروژه ${lockedProject} از محدوده کاربرد این Template تعیین شده است. در مرحله ۲ فقط پکیج کاری و محل اجرا را مشخص کنید.`
    : text(input.payload.project_code)
      ? "پیش‌نمایش Template آماده است. حالا در مرحله ۲ پکیج کاری و محل اجرا را کامل کنید."
      : "برای فیلتر پکیج کاری، پروژه کاری را در مرحله ۲ انتخاب کنید. انتخاب‌های مرحله ۱ حفظ می‌شوند.";

  input.host.className = "permit-qc-template-preview-panel is-wide is-warning";
  input.host.innerHTML = `
    <div>
      <strong>${input.esc(template.name || template.code || "Template")}</strong>
      <span>${input.esc(scopeHint)}</span>
    </div>
    <div class="permit-qc-preview-tags">
      <span>ایستگاه‌ها: ${Number(template.station_count || 0)}</span>
      <span>${ruleLabel}</span>
      <span>رسته: ${input.esc(input.topicCategoryLabel(topic))}</span>
      <span>موضوع: ${input.esc((topic ? input.topicLabel(topic) : "") || topicCode || "-")}</span>
      <span>${input.esc(text(input.payload.work_package || input.scopeOption?.work_package) || "همه پکیج‌ها")}</span>
    </div>
    ${input.templatePreviewStationsHtml(template)}
  `;
}

function renderRemotePreview(
  input: PermitQcPreviewActionInput,
  template: Record<string, unknown>,
  assignment: Record<string, unknown>,
  topicCode: string
): void {
  if (!input.host) return;

  const topic = input.topicRowByCode(input.topics, topicCode);
  const name = text(template.name || template.code);
  const stationCount = Number(template.station_count || 0);
  const rule = assignment.id ? `Rule #${assignment.id}` : "Fallback / انتخاب دستی";

  input.host.className = "permit-qc-template-preview-panel is-wide";
  input.host.innerHTML = name
    ? `
      <div>
        <strong>${input.esc(name)}</strong>
        <span>Template انتخاب شده برای این پرمیت</span>
      </div>
      <div class="permit-qc-preview-tags">
        <span>ایستگاه‌ها: ${stationCount}</span>
        <span>${input.esc(rule)}</span>
        <span>رسته: ${input.esc(input.topicCategoryLabel(topic))}</span>
        <span>موضوع: ${input.esc((topic ? input.topicLabel(topic) : "") || topicCode || "-")}</span>
        <span>${input.esc(text(input.payload.work_package) || "همه پکیج‌ها")}</span>
      </div>
      ${input.templatePreviewStationsHtml(template)}
    `
    : `
      <div>
        <strong>Template فعالی پیدا نشد</strong>
        <span>پروژه، قرارداد یا پکیج کاری را اصلاح کنید یا یک Template مجاز دیگر انتخاب کنید.</span>
      </div>
    `;
}

export async function previewAssignmentAction(input: PermitQcPreviewActionInput): Promise<void> {
  const hasCompleteBackendScope = Boolean(text(input.payload.project_code) && text(input.payload.discipline_code));
  if (!hasCompleteBackendScope) {
    if (input.selectedTemplate) {
      renderLocalTemplatePreview(input, input.selectedTemplate);
      return;
    }
    input.showTemplateScopeMessage(
      input.moduleKey,
      "ابتدا رسته، موضوع، سازمان تاییدکننده و Template مجاز را در مرحله ۱ انتخاب کنید.",
      "warning"
    );
    return;
  }

  const body = asRecord(
    await input.dataBridge.assignmentPreview(
      {
        module_key: input.key,
        project_code: input.payload.project_code,
        discipline_code: input.payload.discipline_code,
        topic_code: input.payload.topic_code,
        work_package: input.payload.work_package,
        organization_contract_id: input.payload.organization_contract_id,
        template_id: input.payload.template_id,
        template_assignment_id: input.payload.template_assignment_id,
      },
      input.deps
    )
  );

  const template = asRecord(body.template);
  const assignment = asRecord(body.assignment);
  const topicCode = text(body.topic_code || template.topic_code || input.payload.topic_code);
  renderRemotePreview(input, template, assignment, topicCode);
}
