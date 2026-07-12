import {
  previewTemplateAssignmentSettingsAction,
  type PermitQcSettingsActionDeps,
} from "./permit_qc_settings_action_runners";
import { repairMojibakeText } from "./mojibake_fix";

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
}

function displayText(value: unknown, fallback = ""): string {
  const text = String(value ?? "").trim();
  return repairMojibakeText(text || fallback);
}

export interface PermitQcSettingsPreviewResult {
  valid: boolean;
  hasResult: boolean;
  html: string;
}

export async function handlePreviewTemplateAssignmentSettings(input: {
  actionDeps: PermitQcSettingsActionDeps;
  templateId: number;
  projectCode?: string;
  disciplineCode?: string;
  topicCode?: string | null;
  topicCategoryLabel?: string;
  topicLabel?: string;
  workPackage?: string;
  contractId?: string;
  contractorOrgId?: string;
  esc: (value: unknown) => string;
}): Promise<PermitQcSettingsPreviewResult> {
  if (!input.projectCode || !input.disciplineCode) {
    return {
      valid: false,
      hasResult: false,
      html: "برای preview، پروژه و دیسیپلین را انتخاب کنید.",
    };
  }
  const body = await previewTemplateAssignmentSettingsAction(input.actionDeps, {
    module_key: "consultant",
    project_code: input.projectCode,
    discipline_code: input.disciplineCode,
    topic_code: input.topicCode || null,
    work_package: input.workPackage || null,
    contractor_org_id: input.contractorOrgId || null,
    organization_contract_id: input.contractId || null,
    template_id: input.templateId || null,
  });
  const template = asRecord(body.template);
  const assignment = asRecord(body.assignment);
  const name = String(template.name || template.code || "").trim();
  if (!name) {
    return {
      valid: true,
      hasResult: false,
      html: "Template فعالی برای این ترکیب پیدا نشد.",
    };
  }
  return {
    valid: true,
    hasResult: true,
    html: repairMojibakeText(`
      <div class="permit-qc-rule-preview-title">Ù†ØªÛŒØ¬Ù‡ Preview</div>
      <div class="permit-qc-rule-preview-grid">
        <span>Ù¾Ø±ÙˆÚ˜Ù‡: ${input.esc(displayText(input.projectCode, "همه"))}</span>
        <span>Ø¯ÛŒØ³ÛŒÙ¾Ù„ÛŒÙ†: ${input.esc(displayText(input.disciplineCode, "همه"))}</span>
        <span>Ø±Ø³ØªÙ‡: ${input.esc(displayText(input.topicCategoryLabel, "عمومی"))}</span>
        <span>Ù…ÙˆØ¶ÙˆØ¹: ${input.esc(displayText(input.topicLabel, "همه"))}</span>
        <span>Ù¾Ú©ÛŒØ¬ Ú©Ø§Ø±ÛŒ: ${input.esc(displayText(input.workPackage, "همه"))}</span>
        <span>Ù‚Ø±Ø§Ø±Ø¯Ø§Ø¯: ${input.esc(displayText(input.contractId, "همه"))}</span>
        <span>Ù¾ÛŒÙ…Ø§Ù†Ú©Ø§Ø±: ${input.esc(displayText(input.contractorOrgId, "همه"))}</span>
      </div>
      <strong>Template Ù¾ÛŒØ´Ù†Ù‡Ø§Ø¯ÛŒ: ${input.esc(displayText(name))}</strong>
      <span>Ø§ÛŒØ³ØªÚ¯Ø§Ù‡â€ŒÙ‡Ø§: ${Number(template.station_count || 0)} | ${assignment.id ? `Rule #${input.esc(assignment.id)}` : "Fallback"}</span>
    `),
  };
}
