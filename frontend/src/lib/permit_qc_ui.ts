// @ts-nocheck
import { createPermitQcDataBridge, type PermitQcPrintPreviewOptions } from "./permit_qc_data";
import { renderPermitAttachments } from "./permit_qc_attachments_ui";
import {
  applyPermitScopeOption as applyPermitScopeOptionFlow,
  moduleCatalogScope as moduleCatalogScopeFlow,
  selectedPermitScopeOption as selectedPermitScopeOptionFlow,
  type ApplyPermitScopeOptions,
} from "./permit_qc_create_flow";
import {
  resolveProjectSelection,
  resolveScopeAssignmentSelection,
  resolveTemplateSelection,
  resolveWorkPackageSelection,
} from "./permit_qc_create_controls";
import { savePermitFormAction } from "./permit_qc_create_actions";
import { previewAssignmentAction } from "./permit_qc_create_preview";
import { buildPermitFormPayload } from "./permit_qc_create_payload";
import { createPermitQcFormBridge } from "./permit_qc_form";
import {
  renderCheckDrawerCatalogList,
  renderCheckDrawerSelection,
  renderCheckDrawerSubtitle,
  renderCheckDrawerTitle,
} from "./permit_qc_check_drawer";
import { ensureModuleState } from "./permit_qc_module_state";
import {
  collectStationContractorChecks,
  collectStationReviewChecks,
  findMissingRequiredContractorChecks,
  findMissingRequiredReviewChecks,
  findRejectedBooleanReviewChecks,
} from "./permit_qc_review_checks";
import { createPermitQcStateBridge, permitDisplayStatus } from "./permit_qc_state";
import { TEMPLATE_STATE } from "./permit_qc_template_state";
import {
  buildPermitListQuery,
  populatePermitCatalogFilters,
  updatePermitListMeta,
  updatePermitListPagination,
  updatePermitQuickStats,
} from "./permit_qc_shell_list";
import {
  beginPermitListRequest,
  isCurrentPermitListRequest,
  permitListPageCount,
  permitListPaginationState as permitListPaginationStateForState,
  permitListRenderSignature,
  resetPermitListPageState,
} from "./permit_qc_list_runtime";
import { permitModuleShellText, renderPermitModuleShellHtml } from "./permit_qc_shell_render";
import { renderCheckDrawerShellHtml, renderTemplateEditorDrawerHtml, renderTopicDrawerHtml } from "./permit_qc_settings_drawers";
import {
  handleActivateTemplateSettings,
  handleSaveAssignmentSettings,
  handleSaveCheckSettings,
  handleSaveControlItemSettings,
  handleSaveStationSettings,
  handleSaveTemplateSettings,
  handleSaveTopicCategorySettings,
  handleSaveTopicSettings,
} from "./permit_qc_settings_form_actions";
import {
  handleAddDrawerControlItemSettings,
  handleQuickCreateDrawerControlItemSettings,
} from "./permit_qc_settings_check_actions";
import {
  handleDeactivateCheckSettings,
  handleDeactivateControlItemSettings,
  handleDeactivateStationSettings,
  handleToggleTemplateRowActiveSettings,
} from "./permit_qc_settings_mutation_actions";
import { handlePreviewTemplateAssignmentSettings } from "./permit_qc_settings_preview_actions";
import { renderPermitControlItemTable, renderPermitStationTable, renderPermitTemplateTable } from "./permit_qc_settings_table";
import {
  renderStationManagerCheckTable,
  renderStationManagerDocumentTable,
  renderStationManagerStationTable,
  stationManagerCheckSummary,
  stationManagerTemplateSummary,
} from "./permit_qc_station_manager";
import { repairMojibakeText } from "./mojibake_fix";

export interface PermitQcUiDeps {
  fetch: (url: string, init?: RequestInit) => Promise<Response>;
  canEdit: () => boolean;
  showToast: (message: string, type?: string) => void;
  cache: Record<string, unknown>;
}

export interface PermitQcUiBridge {
  onTabOpened(moduleKey: string, tabKey: string, deps: PermitQcUiDeps): Promise<boolean>;
  initModule(moduleKey: string, deps: PermitQcUiDeps): Promise<boolean>;
  initConsultantTemplateSettings(): Promise<boolean>;
}

const dataBridge = createPermitQcDataBridge();
const formBridge = createPermitQcFormBridge();
const stateBridge = createPermitQcStateBridge();

const DEFAULT_PERMIT_PAGE_SIZE = 25;
const MAX_PERMIT_QC_ATTACHMENT_SIZE_BYTES = 25 * 1024 * 1024;

let actionsBound = false;
let templateSettingsBound = false;
const permitFilterTimers: Record<string, number> = {};

function normalize(value: unknown): string {
  return String(value ?? "").trim().toLowerCase();
}

function displayText(value: unknown, fallback = ""): string {
  const text = String(value ?? "").trim();
  return repairMojibakeText(text || fallback);
}

function escDisplay(value: unknown, fallback = ""): string {
  return stateBridge.esc(displayText(value, fallback));
}

function upper(value: unknown): string {
  return String(value ?? "").trim().toUpperCase();
}

function keyOf(moduleKey: string): string {
  return normalize(moduleKey);
}

function isContractorModule(moduleKey: string): boolean {
  return keyOf(moduleKey) === "contractor";
}

function isConsultantModule(moduleKey: string): boolean {
  return keyOf(moduleKey) === "consultant";
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
}

function asRows(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? (value as Record<string, unknown>[]) : [];
}

function getElement(id: string): HTMLElement | null {
  try {
    return document.getElementById(id);
  } catch {
    return null;
  }
}

function closePermitRowMenus(exceptMenu: HTMLElement | null = null): void {
  document.querySelectorAll<HTMLElement>(".archive-row-menu.is-open[data-pqc-row-menu]").forEach((menu) => {
    if (exceptMenu && menu === exceptMenu) return;
    menu.classList.remove("is-open");
    const trigger = menu.querySelector<HTMLElement>("[data-pqc-action='toggle-row-menu']");
    if (trigger) trigger.setAttribute("aria-expanded", "false");
  });
}

function togglePermitRowMenu(triggerEl: HTMLElement): void {
  const menu = triggerEl.closest<HTMLElement>("[data-pqc-row-menu]");
  if (!(menu instanceof HTMLElement)) return;
  const willOpen = !menu.classList.contains("is-open");
  closePermitRowMenus(menu);
  menu.classList.toggle("is-open", willOpen);
  triggerEl.setAttribute("aria-expanded", willOpen ? "true" : "false");
}

function inputValue(id: string): string {
  const el = getElement(id);
  if (el instanceof HTMLInputElement || el instanceof HTMLSelectElement || el instanceof HTMLTextAreaElement) {
    return String(el.value || "").trim();
  }
  return "";
}

function setInputValue(id: string, value: unknown): void {
  const el = getElement(id);
  if (el instanceof HTMLInputElement || el instanceof HTMLSelectElement || el instanceof HTMLTextAreaElement) {
    el.value = String(value ?? "");
  }
}

function renderTemplateSettingsPreviewHost(
  host: HTMLElement | null,
  result: { valid: boolean; hasResult: boolean; html: string }
): void {
  if (!(host instanceof HTMLElement)) return;
  host.className = result.hasResult ? "permit-qc-rule-preview" : "permit-qc-empty";
  if (!result.valid) host.classList.remove("permit-qc-rule-preview");
  host.innerHTML = result.html;
}

function createTemplateSettingsActionDeps(runtimeFetch: typeof fetch) {
  return { dataBridge, http: { fetch: runtimeFetch } };
}

function resetTemplateSettingsFilters(): void {
  [
    "pqc-template-search",
    "pqc-template-filter-topic-category",
    "pqc-template-filter-topic",
    "pqc-template-filter-project",
    "pqc-template-filter-discipline",
    "pqc-template-filter-contractor-org-id",
    "pqc-template-filter-contract-id",
    "pqc-template-filter-work-package",
    "pqc-template-filter-status",
    "pqc-template-filter-priority",
  ].forEach((id) => setInputValue(id, ""));
  TEMPLATE_STATE.templateSearch = "";
  TEMPLATE_STATE.templateCategoryFilter = "";
  TEMPLATE_STATE.templateTopicFilter = "";
  TEMPLATE_STATE.templateProjectFilter = "";
  TEMPLATE_STATE.templateDisciplineFilter = "";
  TEMPLATE_STATE.templateContractorFilter = "";
  TEMPLATE_STATE.templateContractFilter = "";
  TEMPLATE_STATE.templateWorkPackageFilter = "";
  TEMPLATE_STATE.templateStatusFilter = "";
  TEMPLATE_STATE.templatePriorityFilter = "";
}

function handleTemplateSettingsSelectionClick(event: Event): boolean {
  const selectTopicEl = event?.target?.closest?.("[data-pqc-topic-select]");
  if (selectTopicEl) {
    event.preventDefault();
    fillTopicForm(Number(selectTopicEl.getAttribute("data-pqc-topic-select") || 0));
    TEMPLATE_STATE.topicDrawerMode = "topic";
    setTopicDrawerOpen(true);
    return true;
  }

  const selectTopicCategoryEl = event?.target?.closest?.("[data-pqc-topic-category-pick]");
  if (selectTopicCategoryEl) {
    event.preventDefault();
    const categoryCode = String(selectTopicCategoryEl.getAttribute("data-pqc-topic-category-pick") || "").trim();
    clearTopicForm();
    setInputValue("pqc-topic-category-select", categoryCode);
    setInputValue("pqc-topic-category-code", categoryCode);
    setInputValue("pqc-topic-category-label", categoryLabelByCode(TEMPLATE_STATE.topics, categoryCode));
    TEMPLATE_STATE.topicDrawerMode = "topic";
    setTopicDrawerOpen(true);
    return true;
  }

  const selectControlItemEl = event?.target?.closest?.("[data-pqc-control-item-select]");
  if (selectControlItemEl) {
    event.preventDefault();
    fillControlItemForm(Number(selectControlItemEl.getAttribute("data-pqc-control-item-select") || 0));
    setControlItemEditorOpen(true);
    return true;
  }

  const selectAssignmentEl = event?.target?.closest?.("[data-pqc-assignment-select]");
  if (selectAssignmentEl) {
    event.preventDefault();
    fillAssignmentForm(Number(selectAssignmentEl.getAttribute("data-pqc-assignment-select") || 0));
    return true;
  }

  const selectTemplateAssignmentEl = event?.target?.closest?.("[data-pqc-template-assignment-select]");
  if (selectTemplateAssignmentEl) {
    event.preventDefault();
    fillTemplateDrawerAssignmentForm(Number(selectTemplateAssignmentEl.getAttribute("data-pqc-template-assignment-select") || 0));
    return true;
  }

  const selectTemplateEl = event?.target?.closest?.("[data-pqc-template-select]");
  if (selectTemplateEl) {
    event.preventDefault();
    const templateId = Number(selectTemplateEl.getAttribute("data-pqc-template-select") || 0);
    if (templateId > 0) {
      fillTemplateForm(templateId);
      renderTemplateSettingsViews();
      syncWizardUi();
    }
    return true;
  }

  const selectStationEl = event?.target?.closest?.("[data-pqc-template-station-select]");
  if (selectStationEl) {
    event.preventDefault();
    const stationId = Number(selectStationEl.getAttribute("data-pqc-template-station-select") || 0);
    const templateId = Number(selectStationEl.getAttribute("data-pqc-template-id") || 0);
    if (templateId > 0 && stationId > 0) {
      fillTemplateForm(templateId);
      fillStationForm(templateId, stationId);
      setStationEditorOpen(true);
      renderTemplateSettingsViews();
    }
    return true;
  }

  return false;
}

async function handleTemplateSettingsNavigationAction(
  action: string,
  actionEl: HTMLElement,
  settingsActionDeps: ReturnType<typeof createTemplateSettingsActionDeps>
): Promise<boolean> {
  if (action === "clear-template-filters") {
    resetTemplateSettingsFilters();
    populateTemplateSettingsControls();
    renderTemplateMaster();
    return true;
  }
  if (action === "view-template" || action === "edit-template-row") {
    const templateId = Number(actionEl.getAttribute("data-pqc-template-id") || 0);
    if (templateId > 0) {
      fillTemplateForm(templateId);
      renderTemplateSettingsViews();
      setTemplateDrawerOpen(true);
    }
    return true;
  }
  if (action === "copy-template") {
    const templateId = Number(actionEl.getAttribute("data-pqc-template-id") || 0);
    const template = findTemplateRow(templateId);
    if (!template) return true;
    fillTemplateForm(templateId);
    setInputValue("pqc-template-id", "");
    setInputValue("pqc-template-code", "");
    setInputValue("pqc-template-name", `${String(template.name || template.code || "Template")} - Ú©Ù¾ÛŒ`);
    setBoolChecked("pqc-template-default", false);
    clearTemplateAssignmentForm();
    setTemplateDrawerOpen(true);
    return true;
  }
  if (action === "open-template-assignment-row") {
    const templateId = Number(actionEl.getAttribute("data-pqc-template-id") || 0);
    if (templateId > 0) {
      fillTemplateForm(templateId);
      clearTemplateAssignmentForm();
      renderTemplateSettingsViews();
      setTemplateDrawerOpen(true);
    }
    return true;
  }
  if (action === "open-template-stations") {
    const templateId = Number(actionEl.getAttribute("data-pqc-template-id") || 0);
    if (templateId > 0) {
      fillTemplateForm(templateId);
      TEMPLATE_STATE.stationTemplateFilter = String(templateId);
      setInputValue("pqc-station-template-filter", templateId);
      TEMPLATE_STATE.wizardStep = "stations";
      renderTemplateSettingsViews();
      clearStationForm();
      const template = findTemplateRow(templateId);
      TEMPLATE_STATE.selectedStationId = Number(asRows(template?.stations)[0]?.id || 0);
      clearStationCheckForm(selectedStationForChecks());
      setStationEditorOpen(true);
      syncWizardUi();
      getElement("pqc-station-list")?.scrollIntoView({ block: "start", behavior: "smooth" });
    }
    return true;
  }
  if (action === "toggle-template-active-row") {
    const templateId = Number(actionEl.getAttribute("data-pqc-template-id") || 0);
    const template = findTemplateRow(templateId);
    if (templateId > 0 && template) {
      await handleToggleTemplateRowActiveSettings({
        actionDeps: settingsActionDeps,
        templateId,
        isActive: template.is_active === false,
        isDefault: Boolean(template.is_default),
      });
      await loadTemplates();
    }
    return true;
  }
  if (action === "open-permit-settings") {
    TEMPLATE_STATE.stationTemplateFilter = "";
    setInputValue("pqc-station-template-filter", "");
    TEMPLATE_STATE.wizardStep = "stations";
    renderTemplateSettingsViews();
    syncWizardUi();
    return true;
  }
  if (action === "open-check-drawer") {
    const templateId = Number(actionEl.getAttribute("data-pqc-template-id") || TEMPLATE_STATE.selectedTemplateId || 0);
    const stationId = Number(actionEl.getAttribute("data-pqc-template-station-id") || 0);
    if (templateId > 0 && stationId > 0) {
      fillTemplateForm(templateId);
      fillStationForm(templateId, stationId);
      renderTemplateSettingsViews();
      setStationEditorOpen(true);
    }
    return true;
  }
  if (action === "close-check-drawer") {
    closeCheckDrawer();
    return true;
  }
  if (action === "open-template-drawer") {
    if (TEMPLATE_STATE.selectedTemplateId) fillTemplateForm(TEMPLATE_STATE.selectedTemplateId);
    setTemplateDrawerOpen(true);
    return true;
  }
  if (action === "close-template-drawer") {
    setTemplateDrawerOpen(false);
    return true;
  }
  if (action === "open-topic-drawer") {
    TEMPLATE_STATE.topicDrawerMode = "category";
    clearTopicCategoryForm();
    renderTopicCategoryList();
    renderTopicList();
    setTopicDrawerOpen(true);
    return true;
  }
  if (action === "close-topic-drawer") {
    setTopicDrawerOpen(false);
    return true;
  }
  if (action === "new-topic") {
    clearTopicForm();
    TEMPLATE_STATE.topicDrawerMode = "topic";
    setTopicDrawerOpen(true);
    return true;
  }
  if (action === "new-topic-category") {
    clearTopicCategoryForm();
    TEMPLATE_STATE.topicDrawerMode = "category";
    setTopicDrawerOpen(true);
    return true;
  }
  if (action === "switch-topic-drawer-mode") {
    TEMPLATE_STATE.topicDrawerMode = normalize(actionEl.getAttribute("data-pqc-topic-mode")) || "category";
    setTopicDrawerOpen(true);
    return true;
  }
  if (action === "switch-check-drawer-mode") {
    TEMPLATE_STATE.checkDrawerMode = normalize(actionEl.getAttribute("data-pqc-check-drawer-mode")) || "catalog";
    renderCheckDrawer();
    return true;
  }
  if (action === "select-drawer-control-item") {
    const itemId = Number(actionEl.getAttribute("data-pqc-control-item-id") || 0);
    const item = findControlItemRow(itemId);
    if (!item) return true;
    TEMPLATE_STATE.checkDrawerControlItemId = itemId;
    setInputValue("pqc-check-control-item-id", itemId || "");
    setInputValue("pqc-check-code", item.code || "");
    setInputValue("pqc-check-label", item.label || "");
    setInputValue("pqc-check-type", item.check_type || "BOOLEAN");
    setInputValue("pqc-check-sort", nextStationCheckSort(selectedCheckDrawerStation()));
    setBoolChecked("pqc-check-required", Boolean(item.is_required));
    setBoolChecked("pqc-check-active", true);
    renderCheckDrawerCatalog();
    return true;
  }
  if (action === "refresh") {
    await loadTemplates();
    return true;
  }
  if (action === "switch-wizard-step") {
    TEMPLATE_STATE.wizardStep = normalize(actionEl.getAttribute("data-pqc-template-step")) || "template";
    renderTemplateSettingsViews();
    syncWizardUi();
    return true;
  }
  if (action === "toggle-advanced") {
    TEMPLATE_STATE.advanced = !TEMPLATE_STATE.advanced;
    renderTemplateSettingsViews();
    syncWizardUi();
    return true;
  }
  if (action === "new-template") {
    clearTemplateForm();
    renderTemplateSettingsViews();
    TEMPLATE_STATE.wizardStep = "template";
    setTemplateDrawerOpen(true);
    syncWizardUi();
    return true;
  }
  if (action === "new-template-assignment") {
    if (!TEMPLATE_STATE.selectedTemplateId && !inputValue("pqc-template-id")) {
      notifyTemplateSettings("Ø§Ø¨ØªØ¯Ø§ Template Ø±Ø§ Ø°Ø®ÛŒØ±Ù‡ Ú©Ù†ÛŒØ¯ØŒ Ø¨Ø¹Ø¯ Ù…Ø­Ø¯ÙˆØ¯Ù‡ Ú©Ø§Ø±Ø¨Ø±Ø¯ Ø¢Ù† Ø±Ø§ ØªØ¹Ø±ÛŒÙ Ú©Ù†ÛŒØ¯.", "warning");
      return true;
    }
    clearTemplateAssignmentForm();
    return true;
  }
  if (action === "reset-template-form") {
    if (TEMPLATE_STATE.selectedTemplateId) fillTemplateForm(TEMPLATE_STATE.selectedTemplateId);
    else clearTemplateForm();
    renderTemplateSettingsViews();
    syncWizardUi();
    return true;
  }
  if (action === "new-station") {
    if (!TEMPLATE_STATE.selectedTemplateId) {
      notifyTemplateSettings("Ø§Ø¨ØªØ¯Ø§ ÛŒÚ© Template Ø§Ù†ØªØ®Ø§Ø¨ Ú©Ù†ÛŒØ¯.", "warning");
      return true;
    }
    clearStationForm();
    setStationEditorOpen(true);
    return true;
  }
  if (action === "select-station-checks") {
    const templateId = Number(actionEl.getAttribute("data-pqc-template-id") || TEMPLATE_STATE.selectedTemplateId || 0);
    const stationId = Number(actionEl.getAttribute("data-pqc-template-station-id") || 0);
    if (templateId > 0 && stationId > 0) {
      fillTemplateForm(templateId);
      fillStationForm(templateId, stationId);
      renderStationManagerDrawer();
      syncWizardUi();
    }
    return true;
  }
  if (action === "edit-station") {
    const templateId = Number(actionEl.getAttribute("data-pqc-template-id") || TEMPLATE_STATE.selectedTemplateId || 0);
    const stationId = Number(actionEl.getAttribute("data-pqc-template-station-id") || 0);
    if (templateId > 0 && stationId > 0) {
      fillTemplateForm(templateId);
      fillStationForm(templateId, stationId);
      renderTemplateSettingsViews();
      setStationEditorOpen(true);
    }
    return true;
  }
  if (action === "new-station-check") {
    const station = selectedStationForChecks();
    if (!station) {
      notifyTemplateSettings("Ø§Ø¨ØªØ¯Ø§ ÛŒÚ© Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ Ø±Ø§ Ø§Ù†ØªØ®Ø§Ø¨ Ú©Ù†ÛŒØ¯.", "warning");
      return true;
    }
    clearStationCheckForm(station);
    renderStationManagerDrawer();
    return true;
  }
  if (action === "new-station-document") {
    const station = selectedStationForChecks();
    if (!station) {
      notifyTemplateSettings("ابتدا یک ایستگاه را انتخاب کنید.", "warning");
      return true;
    }
    clearStationDocumentForm(station);
    renderStationManagerDrawer();
    return true;
  }
  if (action === "suggest-station-document") {
    const station = selectedStationForChecks();
    if (!station) {
      notifyTemplateSettings("ابتدا یک ایستگاه را انتخاب کنید.", "warning");
      return true;
    }
    setInputValue("pqc-station-document-id", "");
    setInputValue("pqc-station-document-station-id", station.id || "");
    setInputValue("pqc-station-document-code", actionEl.getAttribute("data-pqc-document-code") || "");
    setInputValue("pqc-station-document-label", actionEl.getAttribute("data-pqc-document-label") || "");
    setInputValue("pqc-station-document-sort", nextStationDocumentSort(station));
    setBoolChecked("pqc-station-document-required", true);
    setBoolChecked("pqc-station-document-active", true);
    return true;
  }
  if (action === "edit-station-check") {
    const templateId = Number(actionEl.getAttribute("data-pqc-template-id") || TEMPLATE_STATE.selectedTemplateId || 0);
    const stationId = Number(actionEl.getAttribute("data-pqc-template-station-id") || TEMPLATE_STATE.selectedStationId || 0);
    const checkId = Number(actionEl.getAttribute("data-pqc-template-check-id") || 0);
    fillStationCheckForm(templateId, stationId, checkId);
    renderStationManagerDrawer();
    return true;
  }
  if (action === "edit-station-document") {
    const templateId = Number(actionEl.getAttribute("data-pqc-template-id") || TEMPLATE_STATE.selectedTemplateId || 0);
    const stationId = Number(actionEl.getAttribute("data-pqc-template-station-id") || TEMPLATE_STATE.selectedStationId || 0);
    const documentId = Number(actionEl.getAttribute("data-pqc-template-document-id") || 0);
    fillStationDocumentForm(templateId, stationId, documentId);
    renderStationManagerDrawer();
    return true;
  }
  if (action === "cancel-station-edit") {
    setStationEditorOpen(false);
    return true;
  }
  if (action === "new-control-item") {
    clearControlItemForm();
    setControlItemEditorOpen(true);
    return true;
  }
  if (action === "new-document-catalog") {
    clearDocumentCatalogForm();
    TEMPLATE_STATE.wizardStep = "documents";
    renderTemplateSettingsViews();
    syncWizardUi();
    return true;
  }
  if (action === "edit-document-catalog") {
    fillDocumentCatalogForm(
      Number(actionEl.getAttribute("data-pqc-document-catalog-id") || 0),
      actionEl.getAttribute("data-pqc-document-catalog-code") || ""
    );
    TEMPLATE_STATE.wizardStep = "documents";
    renderTemplateSettingsViews();
    syncWizardUi();
    return true;
  }
  if (action === "cancel-control-item-edit") {
    setControlItemEditorOpen(false);
    return true;
  }
  return false;
}

async function handleTemplateSettingsPersistenceAction(
  action: string,
  actionEl: HTMLElement,
  settingsActionDeps: ReturnType<typeof createTemplateSettingsActionDeps>
): Promise<boolean> {
  if (action === "add-drawer-control-item") {
    const station = selectedCheckDrawerStation();
    const item = findControlItemRow(Number(TEMPLATE_STATE.checkDrawerControlItemId || 0));
    const templateId = Number(TEMPLATE_STATE.checkDrawerTemplateId || 0);
    const stationId = Number(TEMPLATE_STATE.checkDrawerStationId || 0);
    if (!station || !item || templateId <= 0 || stationId <= 0) return true;
    const savedCheckCode = await handleAddDrawerControlItemSettings({
      actionDeps: settingsActionDeps,
      templateId,
      stationId,
      controlItemId: Number(item.id || 0),
      checkCode: String(item.code || ""),
      checkLabel: String(item.label || ""),
      checkType: String(item.check_type || "BOOLEAN"),
      isRequired: Boolean(item.is_required),
      sortOrder: nextStationCheckSort(station),
      duplicateExists: stationHasControlItem(station, item),
      notify: notifyTemplateSettings,
    });
    if (!savedCheckCode) {
      renderCheckDrawerCatalog();
      return true;
    }
    TEMPLATE_STATE.selectedTemplateId = templateId;
    TEMPLATE_STATE.selectedStationId = stationId;
    TEMPLATE_STATE.lastAddedCheckKey = `${stationId}:${String(savedCheckCode)}`;
    await loadTemplates();
    return true;
  }
  if (action === "quick-create-control-item") {
    const station = selectedCheckDrawerStation();
    const templateId = Number(TEMPLATE_STATE.checkDrawerTemplateId || 0);
    const stationId = Number(TEMPLATE_STATE.checkDrawerStationId || 0);
    const label = inputValue("pqc-check-drawer-quick-label");
    if (!station || templateId <= 0 || stationId <= 0) return true;
    if (!label) {
      notifyTemplateSettings("Ø¹Ù†ÙˆØ§Ù† Ø¢ÛŒØªÙ… Ú©Ù†ØªØ±Ù„ÛŒ Ø§Ù„Ø²Ø§Ù…ÛŒ Ø§Ø³Øª.", "error");
      return true;
    }
    const checkType = inputValue("pqc-check-drawer-quick-type") || "BOOLEAN";
    const code = inputValue("pqc-check-drawer-quick-code") || generatedControlItemCode(station, label);
    const createdCheck = await handleQuickCreateDrawerControlItemSettings({
      actionDeps: settingsActionDeps,
      templateId,
      stationId,
      code,
      label,
      description: "",
      topicCode: inputValue("pqc-check-drawer-quick-topic") || String(station.topic_code || ""),
      checkType,
      isRequired: boolChecked("pqc-check-drawer-quick-required"),
      catalogSortOrder: TEMPLATE_STATE.controlItems.length + 1,
      checkSortOrder: nextStationCheckSort(station),
      duplicateExists: stationHasCheckDuplicate(station, label, code, 0),
      notify: notifyTemplateSettings,
    });
    if (!createdCheck) return true;
    TEMPLATE_STATE.selectedTemplateId = templateId;
    TEMPLATE_STATE.selectedStationId = stationId;
    TEMPLATE_STATE.checkDrawerControlItemId = createdCheck.controlItemId;
    TEMPLATE_STATE.lastAddedCheckKey = `${stationId}:${String(createdCheck.checkCode)}`;
    setInputValue("pqc-check-drawer-quick-label", "");
    setInputValue("pqc-check-drawer-quick-code", "");
    await loadTemplates();
    return true;
  }
  if (action === "deactivate-check") {
    const templateId = Number(actionEl.getAttribute("data-pqc-template-id") || 0);
    const stationId = Number(actionEl.getAttribute("data-pqc-template-station-id") || 0);
    const checkId = Number(actionEl.getAttribute("data-pqc-template-check-id") || 0);
    const check = findCheckRow(templateId, stationId, checkId);
    if (!check) return true;
    if (!window.confirm("Ø§ÛŒÙ† Ø¢ÛŒØªÙ… Ø§Ø² Ú†Ú©â€ŒÙ„ÛŒØ³Øª Ø§ÛŒÙ† Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ ØºÛŒØ±ÙØ¹Ø§Ù„ Ù…ÛŒâ€ŒØ´ÙˆØ¯ØŒ Ø§Ù…Ø§ Ø³Ø§Ø¨Ù‚Ù‡ Ø¢Ù† Ø­ÙØ¸ Ø®ÙˆØ§Ù‡Ø¯ Ø´Ø¯. Ø§Ø¯Ø§Ù…Ù‡ Ù…ÛŒâ€ŒØ¯Ù‡ÛŒØ¯ØŸ")) return true;
    await handleDeactivateCheckSettings({
      actionDeps: settingsActionDeps,
      templateId,
      stationId,
      checkId,
      check,
    });
    TEMPLATE_STATE.selectedTemplateId = templateId;
    TEMPLATE_STATE.selectedStationId = stationId;
    await loadTemplates();
    renderStationManagerDrawer();
    notifyTemplateSettings("Ø¢ÛŒØªÙ… Ø§Ø² Template ØºÛŒØ±ÙØ¹Ø§Ù„ Ø´Ø¯.", "success");
    return true;
  }
  if (action === "save-station-document") {
    const templateId = Number(inputValue("pqc-station-template-id") || TEMPLATE_STATE.selectedTemplateId || 0);
    const stationId = Number(inputValue("pqc-station-document-station-id") || TEMPLATE_STATE.selectedStationId || 0);
    const documentId = Number(inputValue("pqc-station-document-id") || 0);
    const label = inputValue("pqc-station-document-label");
    const code = inputValue("pqc-station-document-code");
    if (templateId <= 0 || stationId <= 0) {
      notifyTemplateSettings("ابتدا Template و ایستگاه را انتخاب کنید.", "warning");
      return true;
    }
    if (!label) {
      notifyTemplateSettings("عنوان مدرک QC الزامی است.", "warning");
      return true;
    }
    await settingsActionDeps.dataBridge.upsertTemplateStationDocument(
      templateId,
      {
        id: documentId || undefined,
        station_id: stationId,
        document_code: code || undefined,
        document_label: label,
        is_required: boolChecked("pqc-station-document-required"),
        is_active: boolChecked("pqc-station-document-active"),
        sort_order: Number(inputValue("pqc-station-document-sort") || 0),
      },
      settingsActionDeps.http
    );
    TEMPLATE_STATE.selectedTemplateId = templateId;
    TEMPLATE_STATE.selectedStationId = stationId;
    await loadTemplates();
    clearStationDocumentForm(findStationRow(templateId, stationId));
    renderStationManagerDrawer();
    notifyTemplateSettings("مدرک QC ایستگاه ذخیره شد.", "success");
    return true;
  }
  if (action === "deactivate-station-document") {
    const templateId = Number(actionEl.getAttribute("data-pqc-template-id") || TEMPLATE_STATE.selectedTemplateId || 0);
    const stationId = Number(actionEl.getAttribute("data-pqc-template-station-id") || TEMPLATE_STATE.selectedStationId || 0);
    const documentId = Number(actionEl.getAttribute("data-pqc-template-document-id") || 0);
    const documentRow = findStationDocumentRow(templateId, stationId, documentId);
    if (!documentRow) return true;
    if (!window.confirm("این مدرک QC از Template این ایستگاه غیرفعال می‌شود. ادامه می‌دهید؟")) return true;
    await settingsActionDeps.dataBridge.upsertTemplateStationDocument(
      templateId,
      {
        id: documentId,
        station_id: stationId,
        document_code: documentRow.document_code,
        document_label: documentRow.document_label,
        is_required: documentRow.is_required !== false,
        is_active: false,
        sort_order: Number(documentRow.sort_order || 0),
      },
      settingsActionDeps.http
    );
    TEMPLATE_STATE.selectedTemplateId = templateId;
    TEMPLATE_STATE.selectedStationId = stationId;
    await loadTemplates();
    renderStationManagerDrawer();
    notifyTemplateSettings("مدرک QC از Template غیرفعال شد.", "success");
    return true;
  }
  if (action === "save-template") {
    const templateId = await handleSaveTemplateSettings({
      actionDeps: settingsActionDeps,
      idValue: Number(inputValue("pqc-template-id") || 0),
      code: inputValue("pqc-template-code"),
      name: inputValue("pqc-template-name"),
      description: inputValue("pqc-template-description"),
      topicCategory: inputValue("pqc-template-topic-category"),
      topicCode: inputValue("pqc-template-topic"),
      isActive: boolChecked("pqc-template-active"),
      isDefault: boolChecked("pqc-template-default"),
      selectedTemplateId: TEMPLATE_STATE.selectedTemplateId,
      notify: notifyTemplateSettings,
    });
    if (!templateId) return true;
    TEMPLATE_STATE.selectedTemplateId = templateId;
    await loadTemplates();
    setTemplateDrawerOpen(true);
    return true;
  }
  if (action === "save-topic-category") {
    const categoryLabel = inputValue("pqc-topic-category-title");
    const existingCategory = topicCategories(TEMPLATE_STATE.topics).find((row) => {
      const rowLabel = normalize(row.label || row.category_label);
      return Boolean(rowLabel && rowLabel === normalize(categoryLabel));
    });
    const categoryCode = inputValue("pqc-topic-category-code-only") || generatedTopicCategoryCode(categoryLabel);
    const categoryResult = await handleSaveTopicCategorySettings({
      actionDeps: settingsActionDeps,
      categoryLabel,
      existingCategoryCode: existingCategory?.code ? String(existingCategory.code) : "",
      existingCategoryLabel: topicCategoryLabel(existingCategory),
      categoryCode,
      generatedCode: generatedTopicCode(categoryLabel, categoryCode),
      isActive: boolChecked("pqc-topic-category-active"),
      notify: notifyTemplateSettings,
    });
    if (categoryResult.mode === "invalid") return true;
    if (categoryResult.mode === "created") await loadTemplates();
    clearTopicCategoryForm();
    setInputValue("pqc-topic-category-select", categoryResult.categoryCode);
    setInputValue("pqc-topic-category-code", categoryResult.categoryCode);
    setInputValue("pqc-topic-category-label", categoryResult.categoryLabel);
    TEMPLATE_STATE.topicDrawerMode = "topic";
    setTopicDrawerOpen(true);
    return true;
  }
  if (action === "save-topic") {
    const selectedCategoryCode = inputValue("pqc-topic-category-select");
    const categoryCode = inputValue("pqc-topic-category-code") || selectedCategoryCode;
    const categoryLabel = categoryLabelByCode(TEMPLATE_STATE.topics, categoryCode) || inputValue("pqc-topic-category-label");
    const topicLabelValue = inputValue("pqc-topic-label");
    const topicSaved = await handleSaveTopicSettings({
      actionDeps: settingsActionDeps,
      idValue: Number(inputValue("pqc-topic-id") || 0),
      categoryCode,
      categoryLabel,
      code: inputValue("pqc-topic-code") || generatedTopicCode(topicLabelValue, categoryCode),
      label: topicLabelValue,
      description: inputValue("pqc-topic-description"),
      sortOrder: Number(inputValue("pqc-topic-sort") || 0),
      isActive: boolChecked("pqc-topic-active"),
      notify: notifyTemplateSettings,
    });
    if (!topicSaved) return true;
    await loadTemplates();
    renderTopicCategoryList();
    clearTopicForm();
    TEMPLATE_STATE.topicDrawerMode = "topic";
    setTopicDrawerOpen(true);
    return true;
  }
  if (action === "save-document-catalog") {
    const code = inputValue("pqc-document-catalog-code");
    const label = inputValue("pqc-document-catalog-label");
    if (!code || !label) {
      notifyTemplateSettings("کد و عنوان مدرک QC الزامی است.", "warning");
      return true;
    }
    await settingsActionDeps.dataBridge.upsertDocumentCatalogItem(
      {
        id: Number(inputValue("pqc-document-catalog-id") || 0) || undefined,
        code,
        label,
        description: inputValue("pqc-document-catalog-description"),
        is_active: boolChecked("pqc-document-catalog-active"),
        sort_order: Number(inputValue("pqc-document-catalog-sort") || 0),
      },
      settingsActionDeps.http
    );
    await loadTemplates();
    clearDocumentCatalogForm();
    TEMPLATE_STATE.wizardStep = "documents";
    renderTemplateSettingsViews();
    syncWizardUi();
    notifyTemplateSettings("مدرک QC در کاتالوگ ذخیره شد.", "success");
    return true;
  }
  if (action === "deactivate-document-catalog") {
    const row =
      TEMPLATE_STATE.documentCatalog.find(
        (item) =>
          Number(item.id || 0) === Number(actionEl.getAttribute("data-pqc-document-catalog-id") || 0) ||
          upper(item.code) === upper(actionEl.getAttribute("data-pqc-document-catalog-code") || "")
      ) || null;
    if (!row) return true;
    if (!window.confirm("این مدرک QC از لیست انتخاب سریع غیرفعال می‌شود. ادامه می‌دهید؟")) return true;
    await settingsActionDeps.dataBridge.upsertDocumentCatalogItem(
      {
        id: Number(row.id || 0) || undefined,
        code: row.code,
        label: row.label,
        description: row.description || "",
        is_active: false,
        sort_order: Number(row.sort_order || 0),
      },
      settingsActionDeps.http
    );
    await loadTemplates();
    TEMPLATE_STATE.wizardStep = "documents";
    renderTemplateSettingsViews();
    syncWizardUi();
    notifyTemplateSettings("مدرک QC غیرفعال شد.", "success");
    return true;
  }
  if (action === "save-control-item") {
    const controlSaved = await handleSaveControlItemSettings({
      actionDeps: settingsActionDeps,
      idValue: Number(inputValue("pqc-control-item-id") || 0),
      code: inputValue("pqc-control-item-code") || generatedCatalogControlItemCode(inputValue("pqc-control-item-label")),
      label: inputValue("pqc-control-item-label"),
      description: inputValue("pqc-control-item-description"),
      topicCode: inputValue("pqc-control-item-topic"),
      checkType: inputValue("pqc-control-item-type"),
      isRequired: boolChecked("pqc-control-item-required"),
      isActive: boolChecked("pqc-control-item-active"),
      sortOrder: Number(inputValue("pqc-control-item-sort") || 0),
      notify: notifyTemplateSettings,
    });
    if (!controlSaved) return true;
    setControlItemEditorOpen(false);
    await loadTemplates();
    return true;
  }
  if (action === "deactivate-control-item") {
    const itemId = Number(actionEl.getAttribute("data-pqc-control-item-id") || 0);
    const item = findControlItemRow(itemId);
    if (!item) return true;
    if (!window.confirm("Ø§ÛŒÙ† Ø¢ÛŒØªÙ… Ø¯Ø± Ø¨Ø§Ù†Ú© Ø¢ÛŒØªÙ…â€ŒÙ‡Ø§ÛŒ Ú©Ù†ØªØ±Ù„ÛŒ ØºÛŒØ±ÙØ¹Ø§Ù„ Ù…ÛŒâ€ŒØ´ÙˆØ¯ØŒ Ø§Ù…Ø§ Ø³Ø§Ø¨Ù‚Ù‡ Ø¢Ù† Ø­ÙØ¸ Ø®ÙˆØ§Ù‡Ø¯ Ø´Ø¯. Ø§Ø¯Ø§Ù…Ù‡ Ù…ÛŒâ€ŒØ¯Ù‡ÛŒØ¯ØŸ")) return true;
    await handleDeactivateControlItemSettings({
      actionDeps: settingsActionDeps,
      itemId,
      item,
    });
    await loadTemplates();
    notifyTemplateSettings("Ø¢ÛŒØªÙ… Ú©Ø§ØªØ§Ù„ÙˆÚ¯ ØºÛŒØ±ÙØ¹Ø§Ù„ Ø´Ø¯.", "success");
    return true;
  }
  if (action === "save-assignment" || action === "save-template-assignment") {
    const isTemplateAssignment = action === "save-template-assignment";
    const templateId = Number(
      inputValue(isTemplateAssignment ? "pqc-template-id" : "pqc-assignment-template-id") ||
      inputValue("pqc-template-id") ||
      TEMPLATE_STATE.selectedTemplateId ||
      0
    );
    if (isTemplateAssignment && templateId <= 0) {
      notifyTemplateSettings("Ø§Ø¨ØªØ¯Ø§ Template Ø±Ø§ Ø°Ø®ÛŒØ±Ù‡ ÛŒØ§ Ø§Ù†ØªØ®Ø§Ø¨ Ú©Ù†ÛŒØ¯.", "warning");
      return true;
    }
    const prefix = isTemplateAssignment ? "pqc-template-assignment" : "pqc-assignment";
    await handleSaveAssignmentSettings({
      actionDeps: settingsActionDeps,
      idValue: Number(inputValue(`${prefix}-id`) || 0),
      templateId,
      projectCode: inputValue(`${prefix}-project`),
      disciplineCode: inputValue(`${prefix}-discipline`),
      workPackage: inputValue(`${prefix}-work-package`),
      contractorOrgId: inputValue(`${prefix}-contractor-org-id`),
      organizationContractId: inputValue(`${prefix}-contract-id`),
      priority: Number(inputValue(`${prefix}-priority`) || 100),
      isActive: boolChecked(`${prefix}-active`),
    });
    await loadTemplates();
    if (isTemplateAssignment) {
      setTemplateDrawerOpen(true);
      notifyTemplateSettings("Ø§Ù†ØªØ³Ø§Ø¨ Template Ø¨Ø§ Ù…ÙˆÙÙ‚ÛŒØª Ø°Ø®ÛŒØ±Ù‡ Ø´Ø¯.", "success");
    }
    return true;
  }
  if (action === "preview-rule" || action === "preview-template-assignment") {
    const isTemplateAssignment = action === "preview-template-assignment";
    const host = getElement(isTemplateAssignment ? "pqc-template-assignment-preview" : "pqc-rule-preview");
    const prefix = isTemplateAssignment ? "pqc-template-assignment" : "pqc-assignment";
    const templateId = Number(
      inputValue(isTemplateAssignment ? "pqc-template-id" : "pqc-assignment-template-id") ||
      inputValue("pqc-template-id") ||
      TEMPLATE_STATE.selectedTemplateId ||
      0
    );
    const projectCode = inputValue(`${prefix}-project`);
    const disciplineCode = inputValue(`${prefix}-discipline`);
    const ruleTemplate = findTemplateRow(templateId);
    const result = await handlePreviewTemplateAssignmentSettings({
      actionDeps: settingsActionDeps,
      templateId,
      projectCode,
      disciplineCode,
      topicCode: String(ruleTemplate?.topic_code || ""),
      topicCategoryLabel: topicCategoryLabel(topicRowByCode(TEMPLATE_STATE.topics, ruleTemplate?.topic_code)),
      topicLabel: String(ruleTemplate?.topic_label || ruleTemplate?.topic_code || "Ù‡Ù…Ù‡"),
      workPackage: inputValue(`${prefix}-work-package`),
      contractId: inputValue(`${prefix}-contract-id`),
      contractorOrgId: inputValue(`${prefix}-contractor-org-id`),
      esc: stateBridge.esc,
    });
    renderTemplateSettingsPreviewHost(host, result);
    return true;
  }
  if (action === "activate-template") {
    await handleActivateTemplateSettings({
      actionDeps: settingsActionDeps,
      templateId: Number(inputValue("pqc-template-id") || TEMPLATE_STATE.selectedTemplateId || 0),
      isActive: boolChecked("pqc-template-active"),
      isDefault: boolChecked("pqc-template-default"),
    });
    await loadTemplates();
    return true;
  }
  if (action === "save-station") {
    const templateId = Number(
      inputValue("pqc-station-template-id") ||
      inputValue("pqc-template-id") ||
      TEMPLATE_STATE.selectedTemplateId ||
      0
    );
    const stationLabel = inputValue("pqc-station-label");
    const stationKey = inputValue("pqc-station-key") || generatedStationKey(stationLabel);
    const stationId = Number(inputValue("pqc-station-id") || 0);
    const savedStationKey = await handleSaveStationSettings({
      actionDeps: settingsActionDeps,
      templateId,
      stationId,
      stationKey,
      stationLabel,
      isRequired: boolChecked("pqc-station-required") || boolChecked("pqc-station-hold-point"),
      isHoldPoint: boolChecked("pqc-station-hold-point"),
      holdPointNote: inputValue("pqc-station-hold-note"),
      isActive: boolChecked("pqc-station-active"),
      sortOrder: Number(inputValue("pqc-station-sort") || 0),
      notify: notifyTemplateSettings,
    });
    if (!savedStationKey) return true;
    TEMPLATE_STATE.selectedTemplateId = templateId;
    TEMPLATE_STATE.selectedStationId = stationId;
    await loadTemplates();
    const refreshedTemplate = findTemplateRow(templateId);
    const savedStation = asRows(refreshedTemplate?.stations).find((station) => upper(station.station_key) === upper(savedStationKey));
    if (savedStation) TEMPLATE_STATE.selectedStationId = Number(savedStation.id || 0);
    renderStationManagerDrawer();
    return true;
  }
  if (action === "deactivate-station") {
    const templateId = Number(actionEl.getAttribute("data-pqc-template-id") || TEMPLATE_STATE.selectedTemplateId || 0);
    const stationId = Number(actionEl.getAttribute("data-pqc-template-station-id") || 0);
    const station = findStationRow(templateId, stationId);
    if (!station) return true;
    if (!window.confirm("Ø§ÛŒÙ† Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ Ø§Ø² Template ØºÛŒØ±ÙØ¹Ø§Ù„ Ù…ÛŒâ€ŒØ´ÙˆØ¯ØŒ Ø§Ù…Ø§ Ø³Ø§Ø¨Ù‚Ù‡ Ø¢Ù† Ø­ÙØ¸ Ø®ÙˆØ§Ù‡Ø¯ Ø´Ø¯. Ø§Ø¯Ø§Ù…Ù‡ Ù…ÛŒâ€ŒØ¯Ù‡ÛŒØ¯ØŸ")) return true;
    await handleDeactivateStationSettings({
      actionDeps: settingsActionDeps,
      templateId,
      stationId,
      station,
    });
    TEMPLATE_STATE.selectedTemplateId = templateId;
    await loadTemplates();
    renderStationManagerDrawer();
    notifyTemplateSettings("Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ ØºÛŒØ±ÙØ¹Ø§Ù„ Ø´Ø¯.", "success");
    return true;
  }
  if (action === "save-check") {
    const templateId = Number(
      inputValue("pqc-check-template-id") ||
      inputValue("pqc-template-id") ||
      TEMPLATE_STATE.selectedTemplateId ||
      0
    );
    const stationId = Number(inputValue("pqc-check-station-id") || TEMPLATE_STATE.selectedStationId || 0);
    const station = findStationRow(templateId, stationId);
    const checkLabel = inputValue("pqc-check-label");
    const checkId = Number(inputValue("pqc-check-id") || 0);
    const checkCode = inputValue("pqc-check-code") || generatedStationCheckCode(station, checkLabel);
    const savedCheckCode = await handleSaveCheckSettings({
      actionDeps: settingsActionDeps,
      templateId,
      stationId,
      checkId,
      checkCode,
      checkLabel,
      checkType: inputValue("pqc-check-type"),
      isRequired: boolChecked("pqc-check-required"),
      isActive: boolChecked("pqc-check-active"),
      sortOrder: Number(inputValue("pqc-check-sort") || 0),
      duplicateExists: stationHasCheckDuplicate(station, checkLabel, checkCode, checkId),
      stationExists: Boolean(station),
      notify: notifyTemplateSettings,
    });
    if (!savedCheckCode) return true;
    TEMPLATE_STATE.selectedTemplateId = templateId;
    TEMPLATE_STATE.selectedStationId = stationId;
    TEMPLATE_STATE.lastAddedCheckKey = `${stationId}:${String(savedCheckCode)}`;
    await loadTemplates();
    clearStationCheckForm(findStationRow(templateId, stationId));
    renderStationManagerDrawer();
    return true;
  }
  return false;
}

function optionHtml(value: unknown, label: unknown, selectedValue: unknown = ""): string {
  const rawValue = String(value ?? "").trim();
  const selected = rawValue && rawValue === String(selectedValue ?? "").trim() ? " selected" : "";
  return `<option value="${stateBridge.esc(rawValue)}"${selected}>${stateBridge.esc(label || rawValue || "-")}</option>`;
}

function ensureSelectOption(select: HTMLElement | null, value: unknown, label: unknown): void {
  const rawValue = String(value ?? "").trim();
  if (!(select instanceof HTMLSelectElement) || !rawValue) return;
  const exists = Array.from(select.options).some((option) => option.value === rawValue);
  if (!exists) {
    const option = document.createElement("option");
    option.value = rawValue;
    option.textContent = String(label ?? "").trim() || rawValue;
    select.appendChild(option);
  }
  select.value = rawValue;
}

function templateLabel(row: Record<string, unknown>): string {
  const code = String(row.code ?? "").trim();
  const name = String(row.name ?? "").trim();
  return [code, name].filter(Boolean).join(" - ") || String(row.id || "-");
}

function orgLabel(row: Record<string, unknown>): string {
  const code = String(row.code ?? "").trim();
  const name = String(row.name ?? "").trim();
  return [code, name].filter(Boolean).join(" - ") || String(row.id || "-");
}

function contractLabel(row: Record<string, unknown>): string {
  const org = String(row.organization_name ?? "").trim();
  const number = String(row.contract_number ?? "").trim();
  const subject = String(row.subject ?? "").trim();
  const contract = [number, subject].filter(Boolean).join(" - ") || String(row.id || "-");
  return org ? `${org} | ${contract}` : contract;
}

function permitScopeOptionLabel(row: Record<string, unknown>, topics: Record<string, unknown>[]): string {
  const templateName = String(row.template_name ?? row.template_code ?? "").trim() || "Template";
  const topic = topicRowByCode(topics, row.topic_code);
  const category = topicCategoryLabel(topic);
  const topicText = (topic ? topicLabel(topic) : String(row.topic_code || "").trim()) || "Ù‡Ù…Ù‡ Ù…ÙˆØ¶ÙˆØ¹â€ŒÙ‡Ø§";
  const project = String(row.project_code || "").trim() || "Ù‡Ù…Ù‡ Ù¾Ø±ÙˆÚ˜Ù‡â€ŒÙ‡Ø§";
  const discipline = String(row.discipline_code || "").trim() || "Ù‡Ù…Ù‡ Ø¯ÛŒØ³ÛŒÙ¾Ù„ÛŒÙ†â€ŒÙ‡Ø§";
  const contract = String(row.contract_number || "").trim() || "Ù‡Ù…Ù‡ Ù‚Ø±Ø§Ø±Ø¯Ø§Ø¯Ù‡Ø§";
  const workPackage = String(row.work_package || "").trim() || "Ù‡Ù…Ù‡ Ù¾Ú©ÛŒØ¬â€ŒÙ‡Ø§";
  return `${templateName} | ${category} / ${topicText} | ${project} / ${discipline} | ${contract} | ${workPackage}`;
}

function topicLabel(row: Record<string, unknown>): string {
  const code = String(row.code ?? "").trim();
  const label = String(row.label ?? "").trim();
  return label || code || String(row.id || "-");
}

function isCategorySeedTopic(row: Record<string, unknown> | null | undefined): boolean {
  return String(row?.description ?? "").trim() === "__CATEGORY__";
}

function topicCategoryCode(row: Record<string, unknown> | null | undefined): string {
  return upper(row?.category_code || row?.code || "GENERAL") || "GENERAL";
}

function topicCategoryLabel(row: Record<string, unknown> | null | undefined): string {
  const code = topicCategoryCode(row);
  const label = String(row?.category_label ?? row?.label ?? "").trim() || (code === "GENERAL" ? "Ø¹Ù…ÙˆÙ…ÛŒ" : code);
  return label || code;
}

function topicCategories(rows: Record<string, unknown>[]): Record<string, unknown>[] {
  const byCode = new Map<string, Record<string, unknown>>();
  rows.forEach((row) => {
    const code = topicCategoryCode(row);
    if (!code || byCode.has(code)) return;
    byCode.set(code, {
      code,
      label: String(row.category_label ?? "").trim() || (code === "GENERAL" ? "Ø¹Ù…ÙˆÙ…ÛŒ" : code),
    });
  });
  if (!byCode.size) {
    byCode.set("GENERAL", { code: "GENERAL", label: "Ø¹Ù…ÙˆÙ…ÛŒ" });
  }
  return Array.from(byCode.values()).sort((a, b) => topicCategoryLabel(a).localeCompare(topicCategoryLabel(b)));
}

function topicRowByCode(rows: Record<string, unknown>[], topicCode: unknown): Record<string, unknown> | null {
  const code = normalize(topicCode);
  if (!code) return null;
  return rows.find((row) => normalize(row.code) === code) || null;
}

function categoryForTopic(rows: Record<string, unknown>[], topicCode: unknown): string {
  const row = topicRowByCode(rows, topicCode);
  return row ? topicCategoryCode(row) : "";
}

function categoryLabelByCode(rows: Record<string, unknown>[], categoryCode: unknown): string {
  const code = normalize(categoryCode);
  if (!code) return "";
  const category = topicCategories(rows).find((row) => normalize(row.code) === code);
  return category ? topicCategoryLabel(category) : String(categoryCode || "");
}

function filterTopicsByCategory(rows: Record<string, unknown>[], categoryCode: unknown): Record<string, unknown>[] {
  const category = normalize(categoryCode);
  if (!category) return rows;
  return rows.filter((row) => normalize(topicCategoryCode(row)) === category);
}

function topicOptionsHtml(
  rows: Record<string, unknown>[],
  selectedTopic: unknown,
  categoryCode: unknown,
  placeholder = "Ù…ÙˆØ¶ÙˆØ¹"
): string {
  const topicRows = filterTopicsByCategory(rows, categoryCode).filter((row) => !isCategorySeedTopic(row));
  return [
    `<option value="">${stateBridge.esc(placeholder)}</option>`,
    ...topicRows.map((row) => optionHtml(row.code, topicLabel(row), selectedTopic)),
  ].join("");
}

function categoryOptionsHtml(
  rows: Record<string, unknown>[],
  selectedCategory: unknown,
  placeholder = "Ø±Ø³ØªÙ‡"
): string {
  return [
    `<option value="">${stateBridge.esc(placeholder)}</option>`,
    ...topicCategories(rows).map((row) => optionHtml(row.code, topicCategoryLabel(row), selectedCategory)),
  ].join("");
}

function withTopicCategory(row: Record<string, unknown>, topics: Record<string, unknown>[]): Record<string, unknown> {
  const topic = topicRowByCode(topics, row.topic_code);
  if (!topic) return row;
  return {
    ...row,
    topic_category_code: topicCategoryCode(topic),
    topic_category_label: topic.category_label || topicCategoryCode(topic),
    topic_label: topic.label || topic.code,
  };
}

function syncCategoryFromTopicSelect(categoryId: string, topicId: string, topics: Record<string, unknown>[]): void {
  const topic = inputValue(topicId);
  if (!topic) return;
  const category = categoryForTopic(topics, topic);
  if (category) setInputValue(categoryId, category);
}

function checkTypeLabel(value: unknown): string {
  const type = upper(value || "BOOLEAN");
  if (type === "BOOLEAN") return "بله/خیر";
  if (type === "TEXT") return "متن";
  if (type === "NUMBER") return "عدد";
  if (type === "DATE") return "تاریخ";
  return type || "بله/خیر";
}

function notifyTemplateSettings(message: string, tone = "info"): void {
  const showToast = (window as any).showToast;
  if (typeof showToast === "function") {
    showToast(message, tone);
  }
}

function codeToken(value: unknown, fallback: string, maxLength = 8): string {
  const token = upper(value)
    .replace(/[^A-Z0-9]+/g, "")
    .slice(0, maxLength);
  return token || fallback;
}

function generatedShortSeed(): string {
  return Date.now().toString(36).toUpperCase().replace(/[^A-Z0-9]+/g, "").slice(-6);
}

function generatedTopicCategoryCode(label: string): string {
  const normalizedLabel = normalize(label);
  const existingCategory = topicCategories(TEMPLATE_STATE.topics).find((row) => {
    const rowLabel = normalize(row.label || row.category_label);
    return Boolean(normalizedLabel && rowLabel === normalizedLabel);
  });
  if (existingCategory?.code) return String(existingCategory.code);
  const labelToken = codeToken(label, "", 8);
  const base = labelToken ? `CAT_${labelToken}` : `CAT_${generatedShortSeed()}`;
  const existingCodes = new Set(topicCategories(TEMPLATE_STATE.topics).map((row) => upper(row.code)));
  if (!existingCodes.has(upper(base))) return base;
  for (let index = 2; index < 100; index += 1) {
    const candidate = `${base}_${index}`;
    if (!existingCodes.has(upper(candidate))) return candidate;
  }
  return `${base}_${Math.floor(Math.random() * 1000)}`;
}

function generatedTopicCode(label: string, categoryCode: string): string {
  const categoryPart = codeToken(categoryCode, "TOPIC", 8);
  const labelPart = codeToken(label, "", 8);
  const base = labelPart ? `${categoryPart}_${labelPart}` : `${categoryPart}_TOPIC_${generatedShortSeed()}`;
  const existingCodes = new Set(TEMPLATE_STATE.topics.map((row) => upper(row.code)));
  if (!existingCodes.has(upper(base))) return base;
  for (let index = 2; index < 100; index += 1) {
    const candidate = `${base}_${index}`;
    if (!existingCodes.has(upper(candidate))) return candidate;
  }
  return `${base}_${Math.floor(Math.random() * 1000)}`;
}

function projectLabel(row: Record<string, unknown>): string {
  const code = String(row.code ?? row.project_code ?? "").trim();
  const name = String(row.name ?? row.project_name ?? "").trim();
  return [code, name].filter(Boolean).join(" - ") || code || "-";
}

function disciplineLabel(row: Record<string, unknown>): string {
  const code = String(row.code ?? row.discipline_code ?? "").trim();
  const name = String(row.name ?? row.name_e ?? row.name_p ?? "").trim();
  return [code, name].filter(Boolean).join(" - ") || code || "-";
}

function catalogOptionValue(row: Record<string, unknown>, keys: string[]): string {
  for (const key of keys) {
    const value = String(row[key] ?? "").trim();
    if (value) return value;
  }
  return "";
}

function catalogOptionLabel(row: Record<string, unknown>, keys: string[], fallback: string): string {
  for (const key of keys) {
    const value = String(row[key] ?? "").trim();
    if (value) return value;
  }
  return fallback || "-";
}

function catalogOptionsWithLegacy(
  rows: Record<string, unknown>[],
  selectedValue: string,
  placeholder: string,
  valueKeys: string[],
  labelKeys: string[]
): string {
  const selected = String(selectedValue || "").trim();
  const values = new Set<string>();
  const options = rows
    .map((row) => {
      const value = catalogOptionValue(row, valueKeys);
      if (!value || values.has(value)) return "";
      values.add(value);
      return optionHtml(value, catalogOptionLabel(row, labelKeys, value), selected);
    })
    .filter(Boolean);
  if (selected && !values.has(selected)) {
    options.unshift(optionHtml(selected, selected, selected));
  }
  return [`<option value="">${stateBridge.esc(placeholder)}</option>`, ...options].join("");
}

function getCatalogRows(moduleKey: string, key: string): Record<string, unknown>[] {
  const state = ensureState(moduleKey);
  const catalog = asRecord(state.catalog);
  return asRows(catalog[key]);
}

function selectedModuleTemplateRow(moduleKey: string): Record<string, unknown> | null {
  const key = keyOf(moduleKey);
  const scopeOption = selectedPermitScopeOption(moduleKey);
  if (scopeOption) {
    const templateId = Number(scopeOption.template_id || 0);
    return getCatalogRows(moduleKey, "templates").find((row) => Number(row.id || 0) === templateId) || {
      id: templateId,
      code: scopeOption.template_code,
      name: scopeOption.template_name,
      topic_code: scopeOption.topic_code,
      station_count: scopeOption.station_count,
      check_count: scopeOption.check_count,
    };
  }
  const templateId = Number(inputValue(`pqc-form-template-real-id-${key}`) || inputValue(`pqc-form-template-id-${key}`) || 0);
  if (templateId <= 0) return null;
  return getCatalogRows(moduleKey, "templates").find((row) => Number(row.id || 0) === templateId) || null;
}

function selectedPermitScopeOption(moduleKey: string): Record<string, unknown> | null {
  return selectedPermitScopeOptionFlow(moduleKey, { inputValue, getCatalogRows });
}

function allContractRows(moduleKey: string): Record<string, unknown>[] {
  return getCatalogRows(moduleKey, "organizations").flatMap((org) =>
    asRows(org.contracts).map((contract) => ({
      ...contract,
      organization_name: org.name,
      organization_id: org.id,
      organization_type: org.org_type,
    }))
  );
}

function applyPermitScopeOption(
  moduleKey: string,
  option: Record<string, unknown> | null,
  options: ApplyPermitScopeOptions = {}
): void {
  applyPermitScopeOptionFlow(moduleKey, option, options, {
    inputValue,
    setInputValue,
    updateContractSummary,
  });
}

type PermitFormSelectionSnapshot = {
  project: string;
  topic: string;
  assignment: string;
};

function permitFormSelectionSnapshot(moduleKey: string): PermitFormSelectionSnapshot {
  const key = keyOf(moduleKey);
  return {
    project: inputValue(`pqc-form-project-${key}`),
    topic: inputValue(`pqc-form-topic-${key}`),
    assignment:
      inputValue(`pqc-form-template-assignment-${key}`) ||
      inputValue(`pqc-form-template-id-${key}`),
  };
}

function permitFormSelectionChanged(
  before: PermitFormSelectionSnapshot,
  after: PermitFormSelectionSnapshot
): boolean {
  return before.project !== after.project || before.topic !== after.topic || before.assignment !== after.assignment;
}

function populateModuleControls(moduleKey: string): void {
  const key = keyOf(moduleKey);
  const templates = getCatalogRows(moduleKey, "templates");
  const projects = getCatalogRows(moduleKey, "projects");
  const disciplines = getCatalogRows(moduleKey, "disciplines");
  const approverOrganizations = getCatalogRows(moduleKey, "approver_organizations");
  const workPackages = getCatalogRows(moduleKey, "work_packages");
  const blocks = getCatalogRows(moduleKey, "blocks");
  const floors = getCatalogRows(moduleKey, "floors").length
    ? getCatalogRows(moduleKey, "floors")
    : getCatalogRows(moduleKey, "floor_catalog");
  const topics = getCatalogRows(moduleKey, "topics");
  const scopeOptions = getCatalogRows(moduleKey, "permit_scope_options");
  const catalog = asRecord(ensureState(moduleKey).catalog);
  const approvalRoutesMissing = Boolean(catalog.approval_routes_missing);
  const contractRows = allContractRows(moduleKey).filter((row) => normalize(row.organization_type) === "contractor");
  const selectedTemplateAssignment = inputValue(`pqc-form-template-assignment-${key}`) || inputValue(`pqc-form-template-id-${key}`);
  const selectedConsultant = inputValue(`pqc-form-consultant-org-${key}`);
  const selectedContract = inputValue(`pqc-form-contract-${key}`);
  const selectedWorkPackage = inputValue(`pqc-form-work-package-${key}`);
  const selectedWall = inputValue(`pqc-form-wall-${key}`);
  const selectedFloor = inputValue(`pqc-form-floor-${key}`);
  const selectedProject = inputValue(`pqc-form-project-${key}`);
  const selectedDiscipline = inputValue(`pqc-form-discipline-${key}`);
  const selectedTopicCategory = inputValue(`pqc-form-topic-category-${key}`);
  const selectedTopic = inputValue(`pqc-form-topic-${key}`);

  const projectSelect = getElement(`pqc-form-project-${key}`);
  if (projectSelect instanceof HTMLSelectElement) {
    const selectedScope = selectedPermitScopeOption(moduleKey);
    const projectSelection = resolveProjectSelection({
      selectedProject,
      lockedProject: selectedScope?.project_code,
      projects,
    });
    if (projectSelection.value && projectSelection.value !== selectedProject) {
      setInputValue(`pqc-form-project-${key}`, projectSelection.value);
    }
    const projectRows = projectSelection.locked
      ? [{ code: projectSelection.value, name: projectSelection.value }]
      : projects;
    projectSelect.innerHTML = [
      `<option value="">پروژه کاری</option>`,
      ...projectRows.map((row) => optionHtml(row.code || row.project_code, projectLabel(row), projectSelection.value)),
    ].join("");
    projectSelect.disabled = projectSelection.locked;
    projectSelect.dataset.locked = projectSelection.locked ? "1" : "0";
    projectSelect.title = projectSelection.locked
      ? "پروژه از محدوده کاربرد Template تعیین شده است و قابل تغییر نیست."
      : projectRows.length === 1 && projectSelection.value
        ? "فقط یک پروژه کاری برای این انتخاب در دسترس است و به صورت خودکار انتخاب شد."
        : "";
  }

  const disciplineSelect = getElement(`pqc-form-discipline-${key}`);
  if (disciplineSelect instanceof HTMLSelectElement) {
    disciplineSelect.innerHTML = [
      `<option value="">دیسیپلین</option>`,
      ...disciplines.map((row) => optionHtml(row.code, disciplineLabel(row), selectedDiscipline)),
    ].join("");
  }

  const topicCategorySelect = getElement(`pqc-form-topic-category-${key}`);
  const categories = topicCategories(topics);
  let effectiveTopicCategory = selectedTopicCategory || categoryForTopic(topics, selectedTopic);
  if (!effectiveTopicCategory && categories.length === 1) {
    effectiveTopicCategory = String(categories[0]?.code || "").trim();
    setInputValue(`pqc-form-topic-category-${key}`, effectiveTopicCategory);
  }
  if (topicCategorySelect instanceof HTMLSelectElement) {
    topicCategorySelect.innerHTML = categoryOptionsHtml(topics, effectiveTopicCategory, "رسته");
    topicCategorySelect.value = effectiveTopicCategory || "";
  }
  const topicSelect = getElement(`pqc-form-topic-${key}`);
  const topicRowsForCategory = filterTopicsByCategory(topics, effectiveTopicCategory).filter((row) => !isCategorySeedTopic(row));
  let effectiveTopic = selectedTopic;
  if (!effectiveTopic && topicRowsForCategory.length === 1) {
    effectiveTopic = String(topicRowsForCategory[0]?.code || "").trim();
    setInputValue(`pqc-form-topic-${key}`, effectiveTopic);
  }
  if (topicSelect instanceof HTMLSelectElement) {
    topicSelect.innerHTML = topicOptionsHtml(topics, selectedTopic, effectiveTopicCategory, "موضوع");
  }

  if (topicSelect instanceof HTMLSelectElement && effectiveTopic) {
    topicSelect.value = effectiveTopic;
  }

  const templateSelect = getElement(`pqc-form-template-id-${key}`);
  if (templateSelect instanceof HTMLSelectElement) {
    if (scopeOptions.length) {
      const assignmentSelection = resolveScopeAssignmentSelection({
        selectedAssignment: selectedTemplateAssignment,
        scopeOptions,
      });
      if (assignmentSelection.autoSelected) {
        setInputValue(`pqc-form-template-assignment-${key}`, assignmentSelection.value);
        setInputValue(`pqc-form-template-id-${key}`, assignmentSelection.value);
      }
      templateSelect.innerHTML = [
        `<option value="">انتخاب Template مجاز</option>`,
        ...scopeOptions.map((row) =>
          optionHtml(row.template_assignment_id || row.id, permitScopeOptionLabel(row, topics), assignmentSelection.value)
        ),
      ].join("");
      templateSelect.value = assignmentSelection.value;
      if (assignmentSelection.value) {
        const selectedOption =
          scopeOptions.find((row) => String(row.template_assignment_id || row.id || "").trim() === assignmentSelection.value) || null;
        applyPermitScopeOption(moduleKey, selectedOption, { preserveProject: true, preserveWorkPackage: true });
      } else {
        setInputValue(`pqc-form-template-assignment-${key}`, "");
        setInputValue(`pqc-form-template-real-id-${key}`, "");
      }
      if (selectedTemplateAssignment && !assignmentSelection.selectedStillAllowed) {
        templateSelect.value = "";
        applyPermitScopeOption(moduleKey, null, { preserveProject: true, preserveWorkPackage: true });
        showTemplateScopeMessage(
          moduleKey,
          "Template قبلی برای محدوده انتخاب‌شده مجاز نیست. یک Template مجاز از لیست انتخاب کنید.",
          "warning"
        );
      }
    } else {
      const selectedTemplate = inputValue(`pqc-form-template-real-id-${key}`) || inputValue(`pqc-form-template-id-${key}`);
      const templateSelection = resolveTemplateSelection({ selectedTemplate, templates });
      if (templateSelection.autoSelected) {
        setInputValue(`pqc-form-template-id-${key}`, templateSelection.value);
      }
      templateSelect.innerHTML = [
        `<option value="">انتخاب خودکار Template</option>`,
        ...templates.map((row) => optionHtml(row.id, templateLabel(row), templateSelection.value)),
      ].join("");
      setInputValue(`pqc-form-template-real-id-${key}`, templateSelection.value);
      setInputValue(`pqc-form-template-assignment-${key}`, "");
      if (selectedTemplate && !templateSelection.selectedStillAllowed) {
        templateSelect.value = "";
        setInputValue(`pqc-form-template-id-${key}`, "");
        setInputValue(`pqc-form-template-real-id-${key}`, "");
        setInputValue(`pqc-form-topic-${key}`, "");
        setInputValue(`pqc-form-topic-category-${key}`, "");
        showTemplateScopeMessage(
          moduleKey,
          "Template قبلی برای پروژه، قرارداد، موضوع یا پکیج کاری انتخاب‌شده مجاز نیست. سیستم Template مجاز را به‌صورت خودکار پیشنهاد می‌کند.",
          "warning"
        );
      } else if (templateSelection.autoSelected) {
        showTemplateScopeMessage(
          moduleKey,
          "فقط یک Template مجاز برای این محدوده وجود داشت و به صورت خودکار انتخاب شد. در مرحله ۲ فقط پروژه کاری و پکیج کاری را مشخص کنید.",
          "info"
        );
      }
    }
  }
  const selectedTemplateRow = selectedModuleTemplateRow(moduleKey);
  const templateTopic = String(selectedTemplateRow?.topic_code || "").trim();
  if (templateTopic) {
    setInputValue(`pqc-form-topic-${key}`, templateTopic);
    setInputValue(`pqc-form-topic-category-${key}`, categoryForTopic(topics, templateTopic));
  }
  const topicBadge = getElement(`pqc-form-template-topic-${key}`);
  if (topicBadge instanceof HTMLElement) {
    const topic = topicRowByCode(topics, templateTopic);
    topicBadge.innerHTML = selectedTemplateRow
      ? `
        <span>رسته</span><strong>${stateBridge.esc(topicCategoryLabel(topic))}</strong>
        <span>موضوع</span><strong>${stateBridge.esc((topic ? topicLabel(topic) : "") || templateTopic || "-")}</strong>
      `
      : `<span>بعد از انتخاب Template، رسته و موضوع آن اینجا نمایش داده می‌شود.</span>`;
  }
  updateDerivedPermitTitleSummary(moduleKey);

  const consultantSelect = getElement(`pqc-form-consultant-org-${key}`);
  if (consultantSelect instanceof HTMLSelectElement) {
    const consultantRows = approverOrganizations;
    const editingPermitId = Number(inputValue(`pqc-form-id-${key}`) || 0);
    let effectiveConsultant = selectedConsultant;
    if (!editingPermitId && !effectiveConsultant && consultantRows.length === 1) {
      effectiveConsultant = String(
        consultantRows[0]?.approver_org_id || consultantRows[0]?.organization_id || consultantRows[0]?.id || ""
      ).trim();
      setInputValue(`pqc-form-consultant-org-${key}`, effectiveConsultant);
    }
    const hasSelected = consultantRows.some((row) => {
      const value = String(row.approver_org_id || row.organization_id || row.id || "").trim();
      return Boolean(value && effectiveConsultant && value === effectiveConsultant);
    });
    if (!editingPermitId && effectiveConsultant && !hasSelected) {
      setInputValue(`pqc-form-consultant-org-${key}`, "");
      effectiveConsultant = "";
    }
    const legacySelected =
      editingPermitId && selectedConsultant && !hasSelected
        ? optionHtml(selectedConsultant, `سازمان تاییدکننده قبلی #${selectedConsultant}`, selectedConsultant)
        : "";
    const placeholder = approvalRoutesMissing
      ? "برای این پیمانکار تاییدکننده تعریف نشده"
      : "سازمان تاییدکننده";
    consultantSelect.innerHTML = [
      `<option value="">${stateBridge.esc(placeholder)}</option>`,
      legacySelected,
      ...consultantRows.map((row) =>
        optionHtml(row.approver_org_id || row.organization_id || row.id, orgLabel(row), effectiveConsultant)
      ),
    ]
      .filter(Boolean)
      .join("");
    if (effectiveConsultant) consultantSelect.value = effectiveConsultant;
    consultantSelect.disabled = Boolean(isContractorModule(moduleKey) && approvalRoutesMissing);
    consultantSelect.title = approvalRoutesMissing
      ? "ابتدا در تنظیمات سازمان پیمانکار، سازمان تاییدکننده Permit/QC را تعریف کنید."
      : "";
  }

  const contractSelect = getElement(`pqc-form-contract-${key}`);
  if (contractSelect instanceof HTMLSelectElement) {
    const effectiveContract = inputValue(`pqc-form-contract-${key}`) || selectedContract;
    contractSelect.innerHTML = [
      `<option value="">قرارداد</option>`,
      ...contractRows.map((row) => optionHtml(row.id, contractLabel(row), effectiveContract)),
    ].join("");
    if (effectiveContract) contractSelect.value = effectiveContract;
  }

  const workPackageSelect = getElement(`pqc-form-work-package-${key}`);
  if (workPackageSelect instanceof HTMLSelectElement) {
    const workPackageSelection = resolveWorkPackageSelection({
      selectedWorkPackage,
      lockedWorkPackage: selectedPermitScopeOption(moduleKey)?.work_package,
      workPackages,
    });
    const autoSelectedWorkPackage =
      !workPackageSelection.locked &&
      !selectedWorkPackage &&
      workPackageSelection.packageRows.length === 1 &&
      workPackageSelection.value === workPackageSelection.packageRows[0]?.value;
    if (workPackageSelection.locked) {
      workPackageSelect.innerHTML = [
        optionHtml(workPackageSelection.value, workPackageSelection.value, workPackageSelection.value),
      ].join("");
      workPackageSelect.value = workPackageSelection.value;
      workPackageSelect.disabled = true;
      workPackageSelect.title = "پکیج کاری از محدوده کاربرد Template تعیین شده است و قابل تغییر نیست.";
    } else {
      if (workPackageSelection.value && workPackageSelection.value !== selectedWorkPackage) {
        setInputValue(`pqc-form-work-package-${key}`, workPackageSelection.value);
      } else if (selectedWorkPackage && !workPackageSelection.selectedStillAvailable) {
        setInputValue(`pqc-form-work-package-${key}`, "");
      }
      workPackageSelect.innerHTML = [
        `<option value="">پکیج کاری</option>`,
        ...workPackageSelection.packageRows.map((row) => optionHtml(row.value, row.label || row.value, workPackageSelection.value)),
      ].join("");
      if (workPackageSelection.value) workPackageSelect.value = workPackageSelection.value;
      workPackageSelect.disabled = false;
      workPackageSelect.title = autoSelectedWorkPackage
        ? "فقط یک پکیج کاری برای این محدوده وجود داشت و به صورت خودکار انتخاب شد."
        : "";
    }
    workPackageSelect.dataset.locked = workPackageSelection.locked ? "1" : "0";
  }

  const wallSelect = getElement(`pqc-form-wall-${key}`);
  if (wallSelect instanceof HTMLSelectElement) {
    const workProject = inputValue(`pqc-form-project-${key}`);
    const scopedBlocks = blocks.filter((row) => !workProject || upper(row.project_code) === upper(workProject));
    wallSelect.innerHTML = catalogOptionsWithLegacy(
      scopedBlocks,
      selectedWall,
      "بلوک / دیوار / محدوده",
      ["value", "name", "label", "code"],
      ["label", "name", "name_p", "name_e", "code"]
    );
    if (selectedWall) wallSelect.value = selectedWall;
  }

  const floorSelect = getElement(`pqc-form-floor-${key}`);
  if (floorSelect instanceof HTMLSelectElement) {
    floorSelect.innerHTML = catalogOptionsWithLegacy(
      floors,
      selectedFloor,
      "طبقه",
      ["value", "code"],
      ["label", "name", "name_p", "name_e", "code"]
    );
    if (selectedFloor) floorSelect.value = selectedFloor;
  }

  updatePermitWorkScopeSummary(moduleKey);

}

function syncPermitDetailSnapshotDisplay(moduleKey: string, row: Record<string, unknown>): void {
  const key = keyOf(moduleKey);
  const topicCategoryValue = row.topic_category_code || inputValue(`pqc-form-topic-category-${key}`);
  const topicValue = row.topic_code || inputValue(`pqc-form-topic-${key}`);
  const templateAssignmentValue = row.template_assignment_id || "";
  const templateValue = templateAssignmentValue || row.template_id || inputValue(`pqc-form-template-id-${key}`);
  const consultantValue = row.consultant_org_id || inputValue(`pqc-form-consultant-org-${key}`);
  const projectValue = row.project_code || inputValue(`pqc-form-project-${key}`);
  const contractValue = row.organization_contract_id || inputValue(`pqc-form-contract-${key}`);
  const workPackageValue = row.work_package || inputValue(`pqc-form-work-package-${key}`);
  const wallValue = row.wall_name || inputValue(`pqc-form-wall-${key}`);
  const floorValue = row.floor_label || inputValue(`pqc-form-floor-${key}`);

  ensureSelectOption(
    getElement(`pqc-form-topic-category-${key}`) as HTMLSelectElement | null,
    topicCategoryValue,
    row.topic_category_label || topicCategoryValue || "رسته"
  );
  ensureSelectOption(
    getElement(`pqc-form-topic-${key}`) as HTMLSelectElement | null,
    topicValue,
    row.topic_label || topicValue || "موضوع"
  );
  ensureSelectOption(
    getElement(`pqc-form-template-id-${key}`) as HTMLSelectElement | null,
    templateValue,
    row.template_assignment_template_name || row.template_name || row.template_code || row.title || templateValue
  );
  ensureSelectOption(
    getElement(`pqc-form-consultant-org-${key}`) as HTMLSelectElement | null,
    consultantValue,
    row.approver_org_label || row.approver_org_name || row.consultant_org_label || row.consultant_org_name || consultantValue
  );
  ensureSelectOption(
    getElement(`pqc-form-project-${key}`) as HTMLSelectElement | null,
    projectValue,
    row.project_label || row.project_name || projectValue
  );
  ensureSelectOption(
    getElement(`pqc-form-contract-${key}`) as HTMLSelectElement | null,
    contractValue,
    row.organization_contract_number || row.contract_number || contractValue
  );
  ensureSelectOption(getElement(`pqc-form-work-package-${key}`) as HTMLSelectElement | null, workPackageValue, workPackageValue);
  ensureSelectOption(getElement(`pqc-form-wall-${key}`) as HTMLSelectElement | null, wallValue, wallValue);
  ensureSelectOption(getElement(`pqc-form-floor-${key}`) as HTMLSelectElement | null, floorValue, floorValue);

  setInputValue(`pqc-form-topic-category-${key}`, topicCategoryValue || "");
  setInputValue(`pqc-form-topic-${key}`, topicValue || "");
  setInputValue(`pqc-form-template-assignment-${key}`, templateAssignmentValue || "");
  setInputValue(`pqc-form-template-real-id-${key}`, row.template_id || "");
  setInputValue(`pqc-form-template-id-${key}`, templateValue || "");
  setInputValue(`pqc-form-consultant-org-${key}`, consultantValue || "");
  setInputValue(`pqc-form-project-${key}`, projectValue || "");
  setInputValue(`pqc-form-contract-${key}`, contractValue || "");
  setInputValue(`pqc-form-work-package-${key}`, workPackageValue || "");
  setInputValue(`pqc-form-wall-${key}`, wallValue || "");
  setInputValue(`pqc-form-floor-${key}`, floorValue || "");

  const topicBadge = getElement(`pqc-form-template-topic-${key}`);
  if (topicBadge instanceof HTMLElement) {
    topicBadge.innerHTML = `
      <span>رسته</span><strong>${stateBridge.esc(row.topic_category_label || topicCategoryValue || "-")}</strong>
      <span>موضوع</span><strong>${stateBridge.esc(row.topic_label || topicValue || "-")}</strong>
    `;
  }
  const derivedTitle = row.template_assignment_template_name || row.template_name || row.template_code || row.title || "-";
  const derivedHost = getElement(`pqc-derived-title-summary-${key}`);
  if (derivedHost instanceof HTMLElement) {
    derivedHost.className = "permit-qc-contract-summary is-wide is-info";
    derivedHost.innerHTML = `
      <div><span>عنوان پرمیت</span><strong>${stateBridge.esc(row.title || "-")}</strong></div>
      <div><span>Template</span><strong>${stateBridge.esc(derivedTitle)}</strong></div>
    `;
  }
  updatePermitSourceSummary(moduleKey, row);
  updateContractSummary(moduleKey);
  updatePermitWorkScopeSummary(moduleKey);
}

function syncContractSnapshot(moduleKey: string): void {
  const key = keyOf(moduleKey);
  const contractId = Number(inputValue(`pqc-form-contract-${key}`) || 0);
  const contract = allContractRows(moduleKey).find((row) => Number(row.id || 0) === contractId);
  setInputValue(`pqc-form-contract-number-${key}`, contract?.contract_number || "");
  setInputValue(`pqc-form-contract-subject-${key}`, contract?.subject || "");
  setInputValue(`pqc-form-contract-block-${key}`, contract?.block_name || contract?.block_label || "");
  updateContractSummary(moduleKey);
}

function moduleCatalogScope(moduleKey: string, source: "form" | "filter" = "form"): Record<string, unknown> {
  return moduleCatalogScopeFlow(moduleKey, source, {
    inputValue,
    allContractRows,
    selectedPermitScopeOption,
  });
}

async function loadCatalog(
  moduleKey: string,
  deps: PermitQcUiDeps,
  scope: Record<string, unknown> | undefined = moduleCatalogScope(moduleKey, "form")
): Promise<void> {
  const state = ensureState(moduleKey);
  let effectiveScope = scope;
  let pass = 0;
  while (pass < 3) {
    const before = isContractorModule(moduleKey) ? permitFormSelectionSnapshot(moduleKey) : null;
    const catalog = asRecord(await dataBridge.catalog(moduleKey, effectiveScope, deps));
    state.catalog = catalog;
    populatePermitCatalogFilters({
      key: keyOf(moduleKey),
      catalog,
      getElement,
      asRows,
      optionHtml,
      categoryForTopic,
      categoryOptionsHtml,
      topicOptionsHtml,
      projectLabel,
      disciplineLabel,
    });
    populateModuleControls(moduleKey);
    if (!isContractorModule(moduleKey) || !before) break;
    const after = permitFormSelectionSnapshot(moduleKey);
    if (!permitFormSelectionChanged(before, after)) break;
    effectiveScope = moduleCatalogScope(moduleKey, "form");
    pass += 1;
  }
}

async function refreshModuleCatalogForSelection(
  moduleKey: string,
  deps: PermitQcUiDeps,
  source: "form" | "filter" = "form"
): Promise<void> {
  await loadCatalog(moduleKey, deps, moduleCatalogScope(moduleKey, source));
}

async function refreshModuleWorkPackagesForProject(
  moduleKey: string,
  deps: PermitQcUiDeps
): Promise<void> {
  const state = ensureState(moduleKey);
  const catalog = asRecord(
    await dataBridge.catalog(moduleKey, moduleCatalogScope(moduleKey, "form"), deps)
  );
  state.catalog = {
    ...asRecord(state.catalog),
    work_packages: asRows(catalog.work_packages),
    blocks: asRows(catalog.blocks),
    floors: asRows(catalog.floors).length ? asRows(catalog.floors) : asRows(catalog.floor_catalog),
    floor_catalog: asRows(catalog.floor_catalog).length ? asRows(catalog.floor_catalog) : asRows(catalog.floors),
    projects: asRows(catalog.projects).length ? asRows(catalog.projects) : getCatalogRows(moduleKey, "projects"),
  };
  populatePermitCatalogFilters({
    key: keyOf(moduleKey),
    catalog: asRecord(state.catalog),
    getElement,
    asRows,
    optionHtml,
    categoryForTopic,
    categoryOptionsHtml,
    topicOptionsHtml,
    projectLabel,
    disciplineLabel,
  });
  populateModuleControls(moduleKey);
}

function permitListPaginationState(moduleKey: string): Record<string, number> {
  return permitListPaginationStateForState(ensureState(moduleKey), DEFAULT_PERMIT_PAGE_SIZE);
}

function resetPermitListPage(moduleKey: string): void {
  resetPermitListPageState(ensureState(moduleKey), DEFAULT_PERMIT_PAGE_SIZE);
}

async function loadList(moduleKey: string, deps: PermitQcUiDeps): Promise<void> {
  const state = ensureState(moduleKey);
  const key = keyOf(moduleKey);
  const pagination = permitListPaginationState(moduleKey);
  const requestSeq = beginPermitListRequest(state);
  const body = asRecord(
    await dataBridge.list(
      buildPermitListQuery({
        key,
        inputValue,
        page: pagination.page,
        pageSize: pagination.pageSize,
      }) as any,
      deps
    )
  );
  if (!isCurrentPermitListRequest(state, requestSeq)) return;
  const rows = asRows(body.data || body.rows);
  const total = Number(body.total || rows.length || 0);
  const statusCounts = asRecord(body.status_counts || {});
  const pageCount = permitListPageCount(total, Number(pagination.pageSize || DEFAULT_PERMIT_PAGE_SIZE), DEFAULT_PERMIT_PAGE_SIZE);
  if (total > 0 && Number(pagination.page || 1) > pageCount) {
    pagination.page = pageCount;
    await loadList(moduleKey, deps);
    return;
  }
  pagination.total = total;
  state.rows = rows;
  state.total = total;
  state.statusCounts = statusCounts;
  const offset = (Math.max(1, Number(pagination.page || 1) || 1) - 1) * Math.max(1, Number(pagination.pageSize || DEFAULT_PERMIT_PAGE_SIZE) || DEFAULT_PERMIT_PAGE_SIZE);
  const renderSignature = permitListRenderSignature(rows, {
    page: Number(pagination.page || 1) || 1,
    pageSize: Number(pagination.pageSize || DEFAULT_PERMIT_PAGE_SIZE) || DEFAULT_PERMIT_PAGE_SIZE,
    total,
  });
  if (state.listRenderSignature !== renderSignature) {
    stateBridge.renderRows(getElement(`pqc-list-body-${key}`), rows, isContractorModule(moduleKey), offset);
    state.listRenderSignature = renderSignature;
  }
  updateQuickStats(moduleKey, rows, total, statusCounts);
  updateListMeta(moduleKey, rows, total);
  updatePermitListPagination({
    key,
    rows,
    total,
    page: Number(pagination.page || 1) || 1,
    pageSize: Number(pagination.pageSize || DEFAULT_PERMIT_PAGE_SIZE) || DEFAULT_PERMIT_PAGE_SIZE,
    getElement,
  });
  closePermitRowMenus();
}

function templatePreviewStationsHtml(template: Record<string, unknown>): string {
  const stations = asRows(template.stations).filter((station) => station.is_active !== false);
  if (!stations.length) {
    return `<div class="permit-qc-empty">برای این Template هنوز ایستگاه کنترلی ثبت نشده است.</div>`;
  }
  return `
    <div class="permit-qc-preview-stations">
      ${stations
        .map((station, index) => {
          const checks = asRows(station.checks).filter((check) => check.is_active !== false);
          return `
            <div class="permit-qc-preview-station">
              <div class="permit-qc-preview-station-head">
                <strong>${index + 1}. ${escDisplay(station.station_label || station.station_key, "-")}</strong>
                <span>${station.is_required === false ? "اختیاری" : "اجباری"}</span>
              </div>
              <div class="permit-qc-preview-checks">
                ${
                  checks.length
                    ? checks
                        .map(
                          (check) => `
                            <span>
                              ${escDisplay(check.check_label || check.control_item_label || check.check_code, "-")}
                              <small>${stateBridge.esc(checkTypeLabel(check.check_type))} / ${
                                check.is_required === false ? "اختیاری" : "اجباری"
                              }</small>
                            </span>
                          `
                        )
                        .join("")
                    : `<em>آیتم کنترلی ثبت نشده است.</em>`
                }
              </div>
            </div>
          `;
        })
        .join("")}
    </div>
  `;
}

async function previewAssignment(moduleKey: string, deps: PermitQcUiDeps): Promise<void> {
  const key = keyOf(moduleKey);
  const host = getElement(`pqc-assignment-preview-${key}`);
  const payload = buildFormPayload(moduleKey);
  const scopeOption = selectedPermitScopeOption(moduleKey);
  const selectedTemplate = selectedModuleTemplateRow(moduleKey);
  await previewAssignmentAction({
    moduleKey,
    key,
    host: host instanceof HTMLElement ? host : null,
    payload,
    scopeOption,
    selectedTemplate,
    topics: getCatalogRows(moduleKey, "topics"),
    deps,
    dataBridge,
    esc: stateBridge.esc,
    topicRowByCode,
    topicLabel,
    topicCategoryLabel,
    templatePreviewStationsHtml,
    showTemplateScopeMessage,
  });
}

function ensureState(moduleKey: string): Record<string, unknown> {
  return ensureModuleState(moduleKey);
}

function setLoading(moduleKey: string, loading: boolean): void {
  const loadingEl = getElement(`pqc-loading-${keyOf(moduleKey)}`);
  if (!(loadingEl instanceof HTMLElement)) return;
  loadingEl.style.display = loading ? "inline-flex" : "none";
}

function renderModuleShell(moduleKey: string): void {
  const roots = Array.from(
    document.querySelectorAll(`.permit-qc-root[data-module="${normalize(moduleKey)}"][data-tab="permit-qc"]`)
  );
  if (!roots.length) return;
  roots.forEach((root) => {
    const key = keyOf(moduleKey);
    const contractorMode = isContractorModule(moduleKey);
    if (root.dataset.pqcReady === "1") return;
    root.innerHTML = renderPermitModuleShellHtml(key);
    const shellText = permitModuleShellText(contractorMode);
    const renderedHeaderTitle = root.querySelector<HTMLElement>(".module-panel-header .archive-title");
    if (renderedHeaderTitle) {
      renderedHeaderTitle.innerHTML = `<span class="material-icons-round">verified</span>${stateBridge.esc(shellText.title)}`;
    }
    const renderedHeaderSubtitle = root.querySelector<HTMLElement>(".module-panel-header .archive-subtitle");
    if (renderedHeaderSubtitle) renderedHeaderSubtitle.textContent = shellText.subtitle;
    if (!contractorMode) {
      root.querySelectorAll<HTMLElement>('[data-pqc-action="open-create"], [data-pqc-action="save-form"], [data-pqc-action="preview-assignment"]').forEach((el) => el.remove());
    }
    const renderedFormNo = root.querySelector<HTMLInputElement>(`#pqc-form-no-${key}`);
    const renderedFormDate = root.querySelector<HTMLInputElement>(`#pqc-form-date-${key}`);
    if (renderedFormNo) renderedFormNo.type = "hidden";
    if (renderedFormDate) renderedFormDate.type = "hidden";
    const renderedFormGrid = root.querySelector<HTMLElement>(".permit-qc-form-grid");
    if (renderedFormGrid && !root.querySelector(`#pqc-auto-meta-${key}`)) {
      const meta = document.createElement("div");
      meta.id = `pqc-auto-meta-${key}`;
      meta.className = "permit-qc-auto-meta";
      meta.textContent = "شماره و تاریخ پرمیت توسط سیستم ثبت می‌شود.";
      renderedFormGrid.parentElement?.insertBefore(meta, renderedFormGrid);
    }
    enhancePermitDrawerForm(root, key, contractorMode);
    const renderedDrawer = root.querySelector<HTMLElement>(`#pqc-drawer-${key}`);
    if (renderedDrawer) renderedDrawer.dataset.pqcModule = key;
    if (renderedDrawer && renderedDrawer.parentElement !== document.body) {
      document.body.appendChild(renderedDrawer);
    }
    const renderedPrintModal = root.querySelector<HTMLElement>(`#pqc-print-preview-modal-${key}`);
    if (renderedPrintModal && renderedPrintModal.parentElement !== document.body) {
      document.body.appendChild(renderedPrintModal);
    }
    root.dataset.pqcReady = "1";
    return;
  });
}

function toggleDrawer(moduleKey: string, show: boolean): void {
  const drawer = getElement(`pqc-drawer-${keyOf(moduleKey)}`);
  if (!(drawer instanceof HTMLElement)) return;
  if (show) {
    delete drawer.dataset.closing;
    drawer.hidden = false;
    document.body.classList.add("permit-qc-drawer-open");
    window.requestAnimationFrame(() => drawer.classList.add("is-open"));
    return;
  }
  drawer.dataset.closing = "1";
  drawer.classList.remove("is-open");
  window.setTimeout(() => {
    if (drawer.dataset.closing !== "1") return;
    drawer.hidden = true;
    delete drawer.dataset.closing;
    if (!document.querySelector(".permit-qc-drawer.is-open")) {
      document.body.classList.remove("permit-qc-drawer-open");
    }
  }, 180);
}

function setPermitFormReadonly(moduleKey: string, readonly: boolean, attachmentReadonly = readonly): void {
  const key = keyOf(moduleKey);
  const drawer = getElement(`pqc-drawer-${key}`);
  if (!(drawer instanceof HTMLElement)) return;
  drawer.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>(
    ".permit-qc-form-grid input, .permit-qc-form-grid select, .permit-qc-form-grid textarea"
  ).forEach((control) => {
    control.disabled = readonly;
  });
  ["pqc-form-contract-number", "pqc-form-contract-subject", "pqc-form-contract-block"].forEach((prefix) => {
    const control = getElement(`${prefix}-${key}`) as HTMLInputElement | null;
    if (control) control.readOnly = true;
  });
  const uploadInput = getElement(`pqc-attachment-file-${key}`) as HTMLInputElement | null;
  const uploadButton = drawer.querySelector<HTMLElement>('[data-pqc-action="upload-attachment"]');
  if (uploadInput) uploadInput.disabled = attachmentReadonly;
  if (uploadButton) uploadButton.style.display = attachmentReadonly ? "none" : "";
}

function ensurePermitDrawerStatusHint(drawer: HTMLElement): HTMLElement {
  let hint = drawer.querySelector<HTMLElement>(".permit-qc-drawer-status-hint");
  if (hint) return hint;
  hint = document.createElement("span");
  hint.className = "permit-qc-drawer-status-hint";
  const actions = drawer.querySelector<HTMLElement>(".permit-qc-drawer-actions");
  if (actions) actions.insertAdjacentElement("afterbegin", hint);
  return hint;
}

function permitDrawerStatusHint(row: Record<string, unknown> | null): string {
  if (!row) return "پیش‌نویس را تکمیل کنید؛ صدور پرمیت فقط ایستگاه‌ها را آماده می‌کند و ارسال برای بازرسی از داخل هر ایستگاه انجام می‌شود.";
  const display = permitDisplayStatus(row);
  const code = upper(display.code);
  if (code === "ISSUED") return "پرمیت صادر شده است؛ هر ایستگاه باید جداگانه برای بازرسی مشاور ارسال شود.";
  if (code === "UNDER_REVIEW") return "یک یا چند ایستگاه در حال بازبینی مشاور است؛ تغییر همان ایستگاه‌ها تا ثبت نظر مشاور قفل است.";
  if (code === "RETURNED") return "ایستگاه‌های عودت‌شده را اصلاح کنید و از داخل همان ایستگاه دوباره برای بازرسی بفرستید.";
  if (code === "APPROVED") return "همه ایستگاه‌های لازم تایید و قفل شده‌اند.";
  if (code === "REJECTED") return "این پرمیت به صورت نهایی رد شده و قابل ادامه نیست.";
  if (code === "CANCELLED") return "این پرمیت لغو شده و قابل ادامه نیست.";
  return "برای ادامه، وضعیت ایستگاه‌های کنترل را بررسی کنید.";
}

function syncPermitDrawerActions(moduleKey: string, row?: Record<string, unknown> | null): void {
  const key = keyOf(moduleKey);
  const drawer = getElement(`pqc-drawer-${key}`);
  if (!(drawer instanceof HTMLElement)) return;
  const data = row || null;
  const display = permitDisplayStatus(data || { status_code: "DRAFT" });
  const actions = asRecord(data?.allowed_actions);
  const status = upper(data?.status_code || "DRAFT");
  const isDraft = !data || status === "DRAFT";
  const isContractor = isContractorModule(moduleKey);
  const allowUpdate = isContractor && (isDraft || Boolean(actions.update));
  const allowIssue = isContractor && isDraft && (!data || Boolean(actions.submit) || Number(data.id || 0) <= 0);
  const saveButton = drawer.querySelector<HTMLButtonElement>('[data-pqc-action="save-form"]');
  const saveSubmitButton = drawer.querySelector<HTMLButtonElement>('[data-pqc-action="save-submit"]');
  if (saveButton) {
    saveButton.hidden = !allowUpdate;
    saveButton.disabled = !allowUpdate;
    saveButton.textContent = isDraft ? "ذخیره پیش‌نویس" : "ذخیره تغییرات مشخصات";
  }
  if (saveSubmitButton) {
    saveSubmitButton.hidden = !allowIssue;
    saveSubmitButton.disabled = !allowIssue;
    saveSubmitButton.textContent = "ذخیره و صدور پرمیت";
  }
  const hint = ensurePermitDrawerStatusHint(drawer);
  hint.innerHTML = `
    <span class="module-crud-status is-${stateBridge.statusClass(display.code)}">${stateBridge.esc(display.label)}</span>
    <small>${stateBridge.esc(permitDrawerStatusHint(data))}</small>
  `;
}

function updatePermitAutoMeta(moduleKey: string, row?: Record<string, unknown>): void {
  const key = keyOf(moduleKey);
  const meta = getElement(`pqc-auto-meta-${key}`);
  if (!meta) return;
  const permitNo = String(row?.permit_no || "").trim();
  const permitDate = String(row?.permit_date || "").slice(0, 10);
  const display = row ? permitDisplayStatus(row) : null;
  if (permitNo || permitDate) {
    meta.textContent = `شماره پرمیت: ${permitNo || "-"} | تاریخ: ${permitDate || "-"}${display ? ` | وضعیت: ${display.label}` : ""}`;
  } else {
    meta.textContent = "شماره و تاریخ پرمیت توسط سیستم ثبت می‌شود.";
  }
}

function appendPermitField(
  host: HTMLElement,
  control: HTMLElement | null,
  label: string,
  options: { hint?: string; wide?: boolean } = {}
): void {
  if (!control) return;
  const field = document.createElement("label");
  field.className = `permit-qc-field${options.wide ? " is-wide" : ""}`;
  const labelEl = document.createElement("span");
  labelEl.textContent = label;
  field.appendChild(labelEl);
  field.appendChild(control);
  if (options.hint) {
    const hint = document.createElement("small");
    hint.textContent = options.hint;
    field.appendChild(hint);
  }
  host.appendChild(field);
}

function makePermitSection(title: string, subtitle: string): HTMLElement {
  const section = document.createElement("section");
  section.className = "permit-qc-form-section";
  const head = document.createElement("div");
  head.className = "permit-qc-form-section-head";
  head.innerHTML = `<strong>${stateBridge.esc(title)}</strong><small>${stateBridge.esc(subtitle)}</small>`;
  const grid = document.createElement("div");
  grid.className = "permit-qc-field-grid";
  section.appendChild(head);
  section.appendChild(grid);
  return section;
}

function updateContractSummary(moduleKey: string): void {
  const key = keyOf(moduleKey);
  const number = inputValue(`pqc-form-contract-number-${key}`) || "-";
  const subject = inputValue(`pqc-form-contract-subject-${key}`) || "-";
  const block = inputValue(`pqc-form-contract-block-${key}`) || "-";
  const numberEl = getElement(`pqc-contract-summary-number-${key}`);
  const subjectEl = getElement(`pqc-contract-summary-subject-${key}`);
  const blockEl = getElement(`pqc-contract-summary-block-${key}`);
  if (numberEl) numberEl.textContent = number;
  if (subjectEl) subjectEl.textContent = subject;
  if (blockEl) blockEl.textContent = block;
}

function updateDerivedPermitTitleSummary(moduleKey: string): void {
  const key = keyOf(moduleKey);
  const host = getElement(`pqc-derived-title-summary-${key}`);
  if (!(host instanceof HTMLElement)) return;

  const selectedScope = selectedPermitScopeOption(moduleKey);
  const selectedTemplate = selectedModuleTemplateRow(moduleKey);
  const derivedTitle =
    String(selectedTemplate?.name || "").trim() ||
    String(selectedScope?.template_name || "").trim() ||
    String(selectedTemplate?.code || "").trim() ||
    String(selectedScope?.template_code || "").trim();

  host.className = "permit-qc-contract-summary is-wide is-info";
  host.innerHTML = `
    <div>
      <span>عنوان پرمیت</span>
      <strong>${stateBridge.esc(derivedTitle || "-")}</strong>
    </div>
    <div>
      <span>راهنما</span>
      <strong>${stateBridge.esc(derivedTitle ? "عنوان از Template انتخاب‌شده ساخته می‌شود." : "بعد از انتخاب Template، عنوان سیستمی اینجا نمایش داده می‌شود.")}</strong>
    </div>
  `;
}

function permitRecordLabel(row: Record<string, unknown> | null | undefined, keys: string[], fallback: unknown = "-"): string {
  for (const key of keys) {
    const value = String(row?.[key] ?? "").trim();
    if (value) return value;
  }
  return String(fallback ?? "-").trim() || "-";
}

function updatePermitSourceSummary(moduleKey: string, row: Record<string, unknown> | null = null): void {
  const key = keyOf(moduleKey);
  const host = getElement(`pqc-permit-source-summary-${key}`);
  if (!(host instanceof HTMLElement)) return;
  const creator = permitRecordLabel(row, ["created_by_name", "creator_name", "created_by_id"]);
  const creatorOrg = permitRecordLabel(row, ["creator_org_label", "creator_org_name", "contractor_org_label", "contractor_org_name"]);
  const approverOrg = permitRecordLabel(row, ["approver_org_label", "approver_org_name", "consultant_org_label", "consultant_org_name"]);
  const template = permitRecordLabel(row, ["template_assignment_template_name", "template_name", "template_code"]);
  host.innerHTML = row
    ? `
      <div><span>ایجادکننده</span><strong>${stateBridge.esc(creator)}</strong></div>
      <div><span>سازمان ایجادکننده</span><strong>${stateBridge.esc(creatorOrg)}</strong></div>
      <div><span>سازمان تاییدکننده</span><strong>${stateBridge.esc(approverOrg)}</strong></div>
      <div><span>Template</span><strong>${stateBridge.esc(template)}</strong></div>
    `
    : `<span>پس از انتخاب یا باز کردن پرمیت، ایجادکننده، سازمان ایجادکننده و Template اینجا نمایش داده می‌شود.</span>`;
}

function updatePermitWorkScopeSummary(moduleKey: string): void {
  const key = keyOf(moduleKey);
  const host = getElement(`pqc-work-scope-summary-${key}`);
  if (!(host instanceof HTMLElement)) return;

  const selectedScope = selectedPermitScopeOption(moduleKey);
  const lockedProject = String(selectedScope?.project_code || "").trim();
  const lockedWorkPackage = String(selectedScope?.work_package || "").trim();
  const selectedProject = inputValue(`pqc-form-project-${key}`) || "";
  const selectedWorkPackage = inputValue(`pqc-form-work-package-${key}`) || "";

  let message = "اگر پیمانکار در چند پروژه فعالیت دارد، در این مرحله پروژه را فقط برای فیلتر پکیج کاری انتخاب کنید.";
  let tone = "is-info";

  if (lockedProject && lockedWorkPackage) {
    message = `پروژه ${lockedProject} و پکیج کاری ${lockedWorkPackage} از محدوده کاربرد Template تعیین شده‌اند. در این مرحله فقط محل اجرا را تکمیل کنید.`;
  } else if (lockedProject) {
    message = `پروژه ${lockedProject} از محدوده کاربرد Template تعیین شده است. در این مرحله فقط پکیج کاری و محل اجرا را مشخص کنید.`;
  } else if (selectedProject && selectedWorkPackage) {
    message = `پروژه ${selectedProject} فقط برای فیلتر پکیج‌های کاری استفاده شده و پکیج ${selectedWorkPackage} برای اجرای این پرمیت انتخاب شده است.`;
  } else if (selectedProject) {
    message = `پروژه ${selectedProject} فقط برای فیلتر پکیج‌های کاری استفاده می‌شود. انتخاب‌های مرحله ۱ حفظ می‌شوند.`;
  }

  host.className = `permit-qc-contract-summary is-wide ${tone}`;
  host.innerHTML = `<span>${stateBridge.esc(message)}</span>`;
}

function setAssignmentPreviewHint(moduleKey: string): void {
  const host = getElement(`pqc-assignment-preview-${keyOf(moduleKey)}`);
  if (!host) return;
  host.className = "permit-qc-template-preview-panel";
  host.innerHTML = `
    <div>
      <strong>Template پیشنهادی</strong>
      <span>بعد از انتخاب رسته، موضوع، سازمان تاییدکننده و Template، ایستگاه‌ها و محدوده کاربرد اینجا نمایش داده می‌شود.</span>
    </div>
  `;
}

function showTemplateScopeMessage(moduleKey: string, message: string, tone: "info" | "warning" | "error" = "info"): void {
  const host = getElement(`pqc-assignment-preview-${keyOf(moduleKey)}`);
  if (!host) return;
  host.className = `permit-qc-template-preview-panel is-wide is-${tone}`;
  host.innerHTML = `
    <div>
      <strong>Template پرمیت</strong>
      <span>${stateBridge.esc(message)}</span>
    </div>
  `;
}

function makePermitDrawerTab(key: string, tab: string, label: string, icon: string, active = false): HTMLButtonElement {
  const button = document.createElement("button");
  button.type = "button";
  button.className = `permit-qc-drawer-tab${active ? " is-active" : ""}`;
  button.dataset.pqcAction = "drawer-tab";
  button.dataset.pqcModule = key;
  button.dataset.pqcTab = tab;
  button.innerHTML = `<span class="material-icons-round">${icon}</span><strong>${label}</strong>`;
  return button;
}

function makePermitDrawerPanel(tab: string, title: string, hint: string): HTMLElement {
  const panel = document.createElement("section");
  panel.className = `permit-qc-tab-panel${tab === "summary" ? " is-active" : ""}`;
  panel.dataset.pqcTabPanel = tab;
  panel.hidden = tab !== "summary";
  panel.innerHTML = `
    <div class="permit-qc-tab-panel-head">
      <strong>${stateBridge.esc(title)}</strong>
      <span>${stateBridge.esc(hint)}</span>
    </div>
  `;
  return panel;
}

function enhancePermitDrawerTabs(root: Element, key: string, summaryContent: HTMLElement): void {
  const body = root.querySelector<HTMLElement>(`#pqc-drawer-${key} .permit-qc-drawer-body`);
  if (!body || body.querySelector(".permit-qc-drawer-tabs")) return;

  const detailGrid = body.querySelector<HTMLElement>(".permit-qc-detail-grid");
  const stationHost = body.querySelector<HTMLElement>(`#pqc-stations-${key}`);
  const attachmentUpload = body.querySelector<HTMLElement>(".permit-qc-attachment-upload");
  const attachmentsHost = body.querySelector<HTMLElement>(`#pqc-attachments-${key}`);
  const timelineHost = body.querySelector<HTMLElement>(`#pqc-timeline-${key}`);

  const tabs = document.createElement("nav");
  tabs.className = "permit-qc-drawer-tabs";
  tabs.setAttribute("aria-label", "بخش‌های پرمیت");
  tabs.appendChild(makePermitDrawerTab(key, "summary", "مشخصات و محل اجرا", "assignment", true));
  tabs.appendChild(makePermitDrawerTab(key, "stations", "ایستگاه‌های کنترل", "fact_check"));
  tabs.appendChild(makePermitDrawerTab(key, "activities", "فعالیت‌های محدوده", "checklist"));
  tabs.appendChild(makePermitDrawerTab(key, "attachments", "پیوست‌ها", "attach_file"));
  tabs.appendChild(makePermitDrawerTab(key, "timeline", "گردش وضعیت", "history"));

  const panels = document.createElement("div");
  panels.className = "permit-qc-tab-panels";

  const summaryPanel = makePermitDrawerPanel("summary", "مشخصات پرمیت", "محدوده، Template، پکیج کاری و محل اجرا را اینجا کنترل کنید.");
  summaryPanel.appendChild(summaryContent);
  panels.appendChild(summaryPanel);

  const stationsPanel = makePermitDrawerPanel("stations", "ایستگاه‌های کنترل", "آیتم‌های کنترلی و تصمیم مشاور برای هر ایستگاه در این بخش است.");
  const stationSyncActions = document.createElement("div");
  stationSyncActions.className = "permit-qc-station-actions";
  stationSyncActions.innerHTML = `
    <button type="button" class="btn-archive-icon" data-pqc-action="sync-station-checks" data-pqc-module="${key}">
      افزودن کنترل‌های جدید Template
    </button>
    <button type="button" class="btn-archive-icon" data-pqc-action="sync-station-documents" data-pqc-module="${key}">
      همگام‌سازی مدارک QC Template
    </button>
    <span class="permit-qc-muted-text">فقط موارد جدید را به ایستگاه‌های باز اضافه می‌کند؛ حذف/ویرایش نمی‌کند و ایستگاه‌های تاییدشده را تغییر نمی‌دهد.</span>
  `;
  stationsPanel.appendChild(stationSyncActions);
  if (stationHost) stationsPanel.appendChild(stationHost);
  panels.appendChild(stationsPanel);

  const activitiesPanel = makePermitDrawerPanel(
    "activities",
    "فعالیت‌های مشمول محدوده کاری",
    "فعالیت‌ها از کاتالوگ اجرایی و براساس سازمان، قرارداد، پکیج کاری، طبقه و محدوده همین پرمیت پیشنهاد می‌شوند."
  );
  const activityHost = document.createElement("div");
  activityHost.id = `pqc-activities-${key}`;
  activityHost.className = "permit-qc-activity-scope-host";
  activityHost.innerHTML = `<div class="permit-qc-empty">فعالیت‌های محدوده بعد از باز شدن پرمیت بارگذاری می‌شوند.</div>`;
  activitiesPanel.appendChild(activityHost);
  panels.appendChild(activitiesPanel);

  const attachmentsPanel = makePermitDrawerPanel("attachments", "پیوست‌ها", "فایل‌ها و مدارک مرتبط با پرمیت را اینجا ببینید یا بارگذاری کنید.");
  if (attachmentUpload) attachmentsPanel.appendChild(attachmentUpload);
  if (attachmentsHost) attachmentsPanel.appendChild(attachmentsHost);
  panels.appendChild(attachmentsPanel);

  const timelinePanel = makePermitDrawerPanel("timeline", "گردش وضعیت", "تاریخچه ساخت، ارسال، عودت، تایید و سایر رویدادهای پرمیت.");
  if (timelineHost) timelinePanel.appendChild(timelineHost);
  panels.appendChild(timelinePanel);

  body.appendChild(tabs);
  body.appendChild(panels);
  detailGrid?.remove();
}

function selectPermitDrawerTab(moduleKey: string, tab: unknown): void {
  const key = keyOf(moduleKey);
  const drawer = getElement(`pqc-drawer-${key}`);
  if (!(drawer instanceof HTMLElement)) return;
  const selected = ["summary", "stations", "activities", "attachments", "timeline"].includes(normalize(tab)) ? normalize(tab) : "summary";

  drawer.querySelectorAll<HTMLElement>("[data-pqc-tab]").forEach((button) => {
    const isActive = normalize(button.dataset.pqcTab) === selected;
    button.classList.toggle("is-active", isActive);
    button.setAttribute("aria-selected", isActive ? "true" : "false");
  });
  drawer.querySelectorAll<HTMLElement>("[data-pqc-tab-panel]").forEach((panel) => {
    const isActive = normalize(panel.dataset.pqcTabPanel) === selected;
    panel.classList.toggle("is-active", isActive);
    panel.hidden = !isActive;
  });
}

function enhancePermitDrawerForm(root: Element, key: string, contractorMode: boolean): void {
  const formGrid = root.querySelector<HTMLElement>(".permit-qc-form-grid");
  if (!formGrid || formGrid.dataset.enhanced === "1") return;

  const byId = (suffix: string) => root.querySelector<HTMLElement>(`#${suffix}-${key}`);
  const hidden = document.createElement("div");
  hidden.hidden = true;
  [
    "pqc-form-no",
    "pqc-form-date",
    "pqc-form-title",
    "pqc-form-discipline",
    "pqc-form-contract",
    "pqc-form-contract-number",
    "pqc-form-contract-subject",
    "pqc-form-contract-block",
  ].forEach((prefix) => {
    const control = byId(prefix);
    if (control) hidden.appendChild(control);
  });

  const sections = document.createElement("div");
  sections.className = "permit-qc-form-grid permit-qc-form-sections";
  sections.dataset.enhanced = "1";

  const scopeSection = makePermitSection("۱. محدوده پرمیت", "رسته، موضوع، سازمان تاییدکننده و Template مجاز را انتخاب کنید.");
  const scopeGrid = scopeSection.querySelector<HTMLElement>(".permit-qc-field-grid")!;
  appendPermitField(scopeGrid, byId("pqc-form-topic-category"), "رسته");
  appendPermitField(scopeGrid, byId("pqc-form-topic"), "موضوع");
  appendPermitField(scopeGrid, byId("pqc-form-consultant-org"), "سازمان تاییدکننده");
  appendPermitField(scopeGrid, byId("pqc-form-template-id"), "Template + محدوده کاربرد");
  const templateTopic = document.createElement("div");
  templateTopic.id = `pqc-form-template-topic-${key}`;
  templateTopic.className = "permit-qc-contract-summary is-wide";
  templateTopic.innerHTML = `<span>بعد از انتخاب Template، رسته، موضوع و محدوده کاربرد آن اینجا نمایش داده می‌شود.</span>`;
  scopeGrid.appendChild(templateTopic);
  const derivedTitleSummary = document.createElement("div");
  derivedTitleSummary.id = `pqc-derived-title-summary-${key}`;
  derivedTitleSummary.className = "permit-qc-contract-summary is-wide is-info";
  scopeGrid.appendChild(derivedTitleSummary);
  const sourceSummary = document.createElement("div");
  sourceSummary.id = `pqc-permit-source-summary-${key}`;
  sourceSummary.className = "permit-qc-contract-summary is-wide";
  scopeGrid.appendChild(sourceSummary);
  const contractSummary = document.createElement("div");
  contractSummary.className = "permit-qc-contract-summary is-wide";
  contractSummary.innerHTML = `
    <div><span>شماره قرارداد</span><strong id="pqc-contract-summary-number-${key}">-</strong></div>
    <div><span>موضوع قرارداد</span><strong id="pqc-contract-summary-subject-${key}">-</strong></div>
    <div><span>بلوک قرارداد</span><strong id="pqc-contract-summary-block-${key}">-</strong></div>
  `;
  scopeGrid.appendChild(contractSummary);

  const workSection = makePermitSection("۲. کار و محل اجرا", "پروژه کاری فقط برای فیلتر پکیج‌های کاری استفاده می‌شود.");
  const workGrid = workSection.querySelector<HTMLElement>(".permit-qc-field-grid")!;
  const workScopeSummary = document.createElement("div");
  workScopeSummary.id = `pqc-work-scope-summary-${key}`;
  workScopeSummary.className = "permit-qc-contract-summary is-wide";
  workGrid.appendChild(workScopeSummary);
  appendPermitField(workGrid, byId("pqc-form-project"), "پروژه کاری", {
    hint: "برای فیلتر پکیج کاری فعالیت",
  });
  appendPermitField(workGrid, byId("pqc-form-work-package"), "پکیج کاری");
  appendPermitField(workGrid, byId("pqc-form-wall"), "بلوک / دیوار / محدوده");
  appendPermitField(workGrid, byId("pqc-form-floor"), "طبقه");
  appendPermitField(workGrid, byId("pqc-form-elev-start"), "آکس / تراز از");
  appendPermitField(workGrid, byId("pqc-form-elev-end"), "آکس / تراز تا");
  appendPermitField(workGrid, byId("pqc-form-description"), "شرح", { wide: true });

  const previewSection = makePermitSection("۳. کنترل و ارسال", "ایستگاه‌های کنترل و پیوست‌ها قبل از ارسال قابل بررسی هستند.");
  const previewGrid = previewSection.querySelector<HTMLElement>(".permit-qc-field-grid")!;
  const assignmentPreview = getElement(`pqc-assignment-preview-${key}`);
  if (assignmentPreview instanceof HTMLElement) {
    assignmentPreview.className = "permit-qc-template-preview-panel is-wide";
    previewGrid.appendChild(assignmentPreview);
  }

  sections.appendChild(hidden);
  sections.appendChild(scopeSection);
  sections.appendChild(workSection);
  sections.appendChild(previewSection);
  formGrid.replaceWith(sections);

  const previewActions = root.querySelector<HTMLElement>(".module-crud-form-actions");
  const previewButton = root.querySelector<HTMLElement>('[data-pqc-action="preview-assignment"]');
  if (previewActions && previewButton) {
    previewButton.textContent = "به‌روزرسانی پیش‌نمایش Template";
    previewGrid.appendChild(previewActions);
  }

  const saveButton = root.querySelector<HTMLElement>('[data-pqc-action="save-form"]');
  if (contractorMode && saveButton) {
    saveButton.textContent = "ذخیره پیش‌نویس";
    const saveSubmit = document.createElement("button");
    saveSubmit.type = "button";
    saveSubmit.className = "btn btn-primary";
    saveSubmit.dataset.pqcAction = "save-submit";
    saveSubmit.dataset.pqcModule = key;
    saveSubmit.textContent = "ذخیره و صدور پرمیت";
    saveButton.insertAdjacentElement("afterend", saveSubmit);
  }

  enhancePermitDrawerTabs(root, key, sections);
  updateContractSummary(key);
  updateDerivedPermitTitleSummary(key);
  updatePermitSourceSummary(key);
  updatePermitWorkScopeSummary(key);
  setAssignmentPreviewHint(key);
}

function closePermitPrintPreview(moduleKey: string): void {
  const key = keyOf(moduleKey);
  const state = ensureState(moduleKey);
  const modal = getElement(`pqc-print-preview-modal-${key}`);
  const body = getElement(`pqc-print-preview-body-${key}`);
  const meta = getElement(`pqc-print-preview-meta-${key}`);
  if (modal instanceof HTMLElement) {
    modal.style.display = "none";
    modal.setAttribute("aria-hidden", "true");
  }
  if (body) body.innerHTML = "";
  if (meta) meta.textContent = "-";
  if (state.printPreviewUrl) {
    window.URL.revokeObjectURL(String(state.printPreviewUrl));
  }
  state.printPreviewUrl = "";
  state.printPreviewFileName = "";
  state.printPreviewPermitId = 0;
  state.printOptionsPermitId = 0;
  setPermitPrintToolbarEnabled(moduleKey, false);
}

function setPermitPrintToolbarEnabled(moduleKey: string, enabled: boolean): void {
  const key = keyOf(moduleKey);
  document
    .querySelectorAll<HTMLButtonElement>(
      `#pqc-print-preview-modal-${key} [data-pqc-action="print-preview-print"], #pqc-print-preview-modal-${key} [data-pqc-action="print-preview-download"]`
    )
    .forEach((button) => {
      button.disabled = !enabled;
    });
}

function permitPrintModeLabel(mode: unknown): string {
  const value = normalize(mode || "full");
  if (value === "stations") return "ایستگاه‌های منتخب";
  if (value === "summary") return "خلاصه یک‌صفحه‌ای";
  return "کلی";
}

function stationPrintStatusLabel(status: unknown): string {
  const code = upper(status);
  const labels: Record<string, string> = {
    CONTRACTOR_DRAFT: "در اختیار پیمانکار",
    INSPECTION_REQUESTED: "درخواست بازرسی",
    RETURNED_TO_CONTRACTOR: "عودت به پیمانکار",
    APPROVED_LOCKED: "تایید و قفل شده",
  };
  return labels[code] || code || "-";
}

async function loadPermitDetailForPrint(
  moduleKey: string,
  permitId: number,
  deps: PermitQcUiDeps
): Promise<Record<string, unknown>> {
  const key = keyOf(moduleKey);
  const state = ensureState(moduleKey);
  const cached = asRecord(state.currentPermitDetail);
  if (Number(cached.id || 0) === permitId && Array.isArray(cached.stations)) return cached;
  const body = asRecord(await dataBridge.get(permitId, key, deps));
  const data = asRecord(body.data);
  state.currentPermitDetail = data;
  return data;
}

function renderPermitPrintOptionsHtml(moduleKey: string, permit: Record<string, unknown>): string {
  const key = keyOf(moduleKey);
  const stations = asRows(permit.stations);
  const stationRows = stations.length
    ? stations
        .map((station, index) => {
          const id = Number(station.id || 0);
          const checks = asRows(station.checks).length;
          const docs = asRows(station.required_documents).length;
          return `
            <tr>
              <td><input type="checkbox" data-pqc-print-station value="${id}" checked></td>
              <td>${index + 1}</td>
              <td><strong>${escDisplay(station.station_label || station.station_key, "-")}</strong></td>
              <td>${escDisplay(stationPrintStatusLabel(station.status_code), "-")}</td>
              <td>${checks}</td>
              <td>${docs}</td>
            </tr>
          `;
        })
        .join("")
    : `<tr><td colspan="6" class="center-text">ایستگاهی برای این پرمیت ثبت نشده است.</td></tr>`;
  return `
    <div class="permit-qc-print-options" data-pqc-print-options data-pqc-module="${stateBridge.esc(key)}">
      <div class="permit-qc-print-options-head">
        <strong>انتخاب قالب چاپ</strong>
        <span>${escDisplay(permit.permit_no || permit.id, "-")}</span>
      </div>
      <div class="permit-qc-print-mode-grid" role="radiogroup" aria-label="نوع چاپ پرمیت">
        <label class="permit-qc-print-mode-card">
          <input type="radio" name="pqc-print-mode-${stateBridge.esc(key)}" data-pqc-print-mode value="full" checked>
          <strong>چاپ کلی</strong>
          <span>مشخصات، ایستگاه‌ها، آیتم‌های کنترلی، پیوست‌ها و محل امضا</span>
        </label>
        <label class="permit-qc-print-mode-card">
          <input type="radio" name="pqc-print-mode-${stateBridge.esc(key)}" data-pqc-print-mode value="stations">
          <strong>چاپ ایستگاه‌های منتخب</strong>
          <span>فقط ایستگاه‌هایی که در لیست پایین تیک خورده‌اند با آیتم‌های کنترلی چاپ می‌شوند.</span>
        </label>
        <label class="permit-qc-print-mode-card">
          <input type="radio" name="pqc-print-mode-${stateBridge.esc(key)}" data-pqc-print-mode value="summary">
          <strong>خلاصه یک‌صفحه‌ای</strong>
          <span>بدون شرح کامل آیتم‌های کنترلی؛ مناسب گردش و امضا.</span>
        </label>
      </div>
      <div class="permit-qc-print-station-picker">
        <div class="permit-qc-print-station-picker-head">
          <strong>ایستگاه‌ها</strong>
          <span>برای چاپ منتخب، ایستگاه‌های مورد نظر را نگه دارید.</span>
        </div>
        <div class="module-crud-table-wrap">
          <table class="module-crud-table permit-qc-compact-table">
            <thead>
              <tr>
                <th>انتخاب</th>
                <th>#</th>
                <th>ایستگاه</th>
                <th>وضعیت</th>
                <th>کنترل</th>
                <th>مدرک QC</th>
              </tr>
            </thead>
            <tbody>${stationRows}</tbody>
          </table>
        </div>
      </div>
      <div class="permit-qc-print-options-actions">
        <button type="button" class="btn btn-primary" data-pqc-action="generate-print-preview" data-pqc-module="${stateBridge.esc(key)}">
          ساخت پیش‌نمایش چاپ
        </button>
      </div>
    </div>
  `;
}

async function openPermitPrintOptions(moduleKey: string, permitId: number, deps: PermitQcUiDeps): Promise<void> {
  const key = keyOf(moduleKey);
  const id = Math.max(0, Number(permitId) || 0);
  if (id <= 0) throw new Error("پرمیت برای چاپ مشخص نیست.");
  const permit = await loadPermitDetailForPrint(moduleKey, id, deps);
  closePermitPrintPreview(moduleKey);
  const state = ensureState(moduleKey);
  const modal = getElement(`pqc-print-preview-modal-${key}`);
  const body = getElement(`pqc-print-preview-body-${key}`);
  const meta = getElement(`pqc-print-preview-meta-${key}`);
  if (!(modal instanceof HTMLElement) || !(body instanceof HTMLElement)) {
    throw new Error("پنجره پیش‌نمایش چاپ در صفحه پیدا نشد.");
  }
  state.printPreviewPermitId = id;
  state.printOptionsPermitId = id;
  if (meta) meta.textContent = `Permit QC ${displayText(permit.permit_no || id)} - انتخاب قالب چاپ`;
  body.innerHTML = renderPermitPrintOptionsHtml(moduleKey, permit);
  setPermitPrintToolbarEnabled(moduleKey, false);
  modal.style.display = "flex";
  modal.setAttribute("aria-hidden", "false");
}

function collectPermitPrintOptions(moduleKey: string): PermitQcPrintPreviewOptions {
  const key = keyOf(moduleKey);
  const root = getElement(`pqc-print-preview-body-${key}`);
  const modeInput = root?.querySelector<HTMLInputElement>("[data-pqc-print-mode]:checked");
  const printMode = String(modeInput?.value || "full");
  const stationIds = Array.from(root?.querySelectorAll<HTMLInputElement>("[data-pqc-print-station]:checked") || [])
    .map((input) => Number(input.value || 0))
    .filter((value) => Number.isFinite(value) && value > 0);
  if (printMode === "stations" && !stationIds.length) {
    throw new Error("برای چاپ ایستگاه‌های منتخب، حداقل یک ایستگاه را انتخاب کنید.");
  }
  return {
    printMode,
    stationIds: printMode === "stations" || printMode === "summary" ? stationIds : [],
  };
}

async function openPermitPrintPreview(
  moduleKey: string,
  permitId: number,
  deps: PermitQcUiDeps,
  options?: PermitQcPrintPreviewOptions
): Promise<void> {
  const key = keyOf(moduleKey);
  const id = Math.max(0, Number(permitId) || 0);
  if (id <= 0) throw new Error("پرمیت برای چاپ مشخص نیست.");
  const state = ensureState(moduleKey);
  const result = await dataBridge.previewPrint(id, key, deps, options);
  closePermitPrintPreview(moduleKey);
  const modal = getElement(`pqc-print-preview-modal-${key}`);
  const body = getElement(`pqc-print-preview-body-${key}`);
  const meta = getElement(`pqc-print-preview-meta-${key}`);
  if (!(modal instanceof HTMLElement) || !(body instanceof HTMLElement)) {
    throw new Error("پنجره پیش‌نمایش چاپ در صفحه پیدا نشد.");
  }
  const blob = new Blob([result.html || ""], { type: "text/html;charset=utf-8" });
  const url = window.URL.createObjectURL(blob);
  state.printPreviewUrl = url;
  state.printPreviewFileName = result.fileName || `Permit_QC_${id}.html`;
  state.printPreviewPermitId = id;
  if (meta) meta.textContent = `Permit QC ${id} - ${permitPrintModeLabel(options?.printMode)}`;
  body.innerHTML = `<iframe class="pqc-print-preview-frame" src="${url}" title="پیش‌نمایش چاپ پرمیت"></iframe>`;
  setPermitPrintToolbarEnabled(moduleKey, true);
  modal.style.display = "flex";
  modal.setAttribute("aria-hidden", "false");
}

function printPermitPreview(moduleKey: string): void {
  const frame = document.querySelector(`#pqc-print-preview-body-${keyOf(moduleKey)} iframe`) as HTMLIFrameElement | null;
  const frameWindow = frame?.contentWindow;
  if (!frameWindow) {
    throw new Error("پیش‌نمایش چاپ هنوز آماده نیست.");
  }
  frameWindow.focus();
  frameWindow.print();
}

function downloadPermitPrintHtml(moduleKey: string): void {
  const state = ensureState(moduleKey);
  const url = String(state.printPreviewUrl || "");
  if (!url) {
    throw new Error("فایل چاپ برای دانلود آماده نیست.");
  }
  const a = document.createElement("a");
  a.href = url;
  a.download = String(state.printPreviewFileName || "Permit_QC_Print.html");
  document.body.appendChild(a);
  a.click();
  a.remove();
}

async function downloadPermitAttachment(moduleKey: string, attachmentId: number, deps: PermitQcUiDeps): Promise<void> {
  const id = Math.max(0, Number(attachmentId) || 0);
  if (id <= 0) throw new Error("پیوست برای دانلود مشخص نیست.");
  const result = await dataBridge.downloadAttachment(id, moduleKey, deps);
  const url = window.URL.createObjectURL(result.blob);
  try {
    const a = document.createElement("a");
    a.href = url;
    a.download = result.fileName || `permit-qc-attachment-${id}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
  } finally {
    window.setTimeout(() => window.URL.revokeObjectURL(url), 1000);
  }
}

function updateQuickStats(
  moduleKey: string,
  rows: Record<string, unknown>[],
  total?: number,
  statusCounts?: Record<string, unknown>
): void {
  updatePermitQuickStats({ moduleKey, rows, total, statusCounts, getElement, normalize, upper });
}

function updateListMeta(moduleKey: string, rows: Record<string, unknown>[], total: number): void {
  const key = keyOf(moduleKey);
  const pagination = permitListPaginationState(moduleKey);
  updatePermitListMeta({
    key,
    rows,
    total,
    page: Number(pagination.page || 1) || 1,
    pageSize: Number(pagination.pageSize || DEFAULT_PERMIT_PAGE_SIZE) || DEFAULT_PERMIT_PAGE_SIZE,
    getElement,
    inputValue,
  });
}

function renderAttachments(moduleKey: string, rows: Record<string, unknown>[]): void {
  const host = getElement(`pqc-attachments-${keyOf(moduleKey)}`);
  renderPermitAttachments({
    moduleKey,
    rows,
    host: host instanceof HTMLElement ? host : null,
    keyOf,
    esc: stateBridge.esc,
    isContractorModule,
  });
}

function permitActivityChecked(row: Record<string, unknown>, moduleKey: string): boolean {
  if (isConsultantModule(moduleKey)) {
    return Boolean(row.consultant_touched) ? Boolean(row.consultant_selected) : Boolean(row.contractor_selected);
  }
  return Boolean(row.contractor_selected);
}

function permitActivityBadges(row: Record<string, unknown>): string {
  const badges: string[] = [];
  if (Boolean(row.contractor_selected)) {
    badges.push(`<span class="permit-qc-activity-badge">پیمانکار</span>`);
  }
  if (Boolean(row.consultant_touched)) {
    badges.push(
      Boolean(row.consultant_selected)
        ? `<span class="permit-qc-activity-badge is-consultant">مشاور</span>`
        : `<span class="permit-qc-activity-badge is-muted">حذف مشاور</span>`
    );
  }
  if (Boolean(row.contractor_locked)) {
    badges.push(`<span class="permit-qc-activity-badge is-locked">قفل پیمانکار</span>`);
  }
  return badges.join(" ") || `<span class="permit-qc-muted-text">-</span>`;
}

function syncPermitActivitySelectAll(moduleKey: string): void {
  const host = getElement(`pqc-activities-${keyOf(moduleKey)}`);
  if (!(host instanceof HTMLElement)) return;
  const master = host.querySelector<HTMLInputElement>("[data-pqc-activity-select-all]");
  if (!master) return;
  const boxes = Array.from(host.querySelectorAll<HTMLInputElement>("[data-pqc-activity-check]")).filter((input) => {
    const row = input.closest<HTMLElement>("[data-pqc-activity-row]");
    return !input.disabled && !row?.hidden;
  });
  const checkedCount = boxes.filter((input) => input.checked).length;
  master.disabled = boxes.length === 0;
  master.checked = boxes.length > 0 && checkedCount === boxes.length;
  master.indeterminate = checkedCount > 0 && checkedCount < boxes.length;
}

function setPermitActivitySelectionForVisibleRows(moduleKey: string, checked: boolean): void {
  const host = getElement(`pqc-activities-${keyOf(moduleKey)}`);
  if (!(host instanceof HTMLElement)) return;
  host.querySelectorAll<HTMLInputElement>("[data-pqc-activity-check]").forEach((input) => {
    const row = input.closest<HTMLElement>("[data-pqc-activity-row]");
    if (input.disabled || row?.hidden) return;
    input.checked = checked;
  });
  syncPermitActivitySelectAll(moduleKey);
}

function permitActivityDirectionLocation(row: Record<string, unknown>): string {
  const parts = [
    displayText(row.direction_label || row.direction_location),
    displayText(row.location_label || row.default_location),
  ].filter((part) => part && part !== "-");
  return Array.from(new Set(parts)).join(" / ");
}

function renderPermitActivityScope(moduleKey: string, payload: Record<string, unknown>): void {
  const key = keyOf(moduleKey);
  const host = getElement(`pqc-activities-${key}`);
  if (!(host instanceof HTMLElement)) return;
  const rows = asRows(payload.data);
  const summary = asRecord(payload.summary);
  const canSave = Boolean(summary.can_save);
  const contractorCanRemove = Boolean(summary.contractor_can_remove);
  const readonlyHint = isContractorModule(moduleKey) && !contractorCanRemove
    ? "پیمانکار بعد از صدور فقط می‌تواند فعالیت جدید اضافه کند؛ انتخاب‌های قبلی برداشته نمی‌شوند."
    : isConsultantModule(moduleKey)
      ? "مشاور می‌تواند انتخاب نهایی این مرحله را تغییر دهد؛ اگر تصمیم مشاور ثبت نشده باشد، انتخاب پیمانکار مبناست."
      : "انتخاب فعالیت‌ها برای پرمیت ثبت می‌شود.";
  if (!rows.length) {
    host.innerHTML = `
      <div class="permit-qc-empty">
        فعالیت اجرایی منطبق با محدوده این پرمیت پیدا نشد. محدوده با پروژه، سازمان/قرارداد، پکیج کاری، طبقه و بلوک بررسی می‌شود.
      </div>
    `;
    return;
  }
  const body = rows
    .map((row) => {
      const id = Number(row.activity_catalog_id || row.id || 0);
      const checked = permitActivityChecked(row, moduleKey);
      const disabled = Boolean(row.contractor_locked) || !canSave;
      const directionLocation = permitActivityDirectionLocation(row);
      const searchKey = [
        row.activity_code,
        row.activity_title,
        row.work_package,
        row.block_label,
        row.floor,
        directionLocation,
      ].map((item) => displayText(item)).join(" ").toLowerCase();
      return `
        <tr data-pqc-activity-row data-pqc-activity-key="${stateBridge.esc(searchKey)}">
          <td>
            <input type="checkbox" data-pqc-activity-check value="${id}" ${checked ? "checked" : ""} ${disabled ? "disabled" : ""}>
          </td>
          <td><strong>${escDisplay(row.activity_code, "-")}</strong></td>
          <td>${escDisplay(row.activity_title, "-")}</td>
          <td>${escDisplay(row.work_package, "-")}</td>
          <td>${escDisplay(row.floor, "-")}</td>
          <td>${escDisplay(row.block_label, "-")}</td>
          <td>${escDisplay(directionLocation, "-")}</td>
          <td>${permitActivityBadges(row)}</td>
        </tr>
      `;
    })
    .join("");
  host.innerHTML = `
    <div class="permit-qc-activity-scope-toolbar">
      <div class="permit-qc-activity-scope-summary">
        <span>کاندید: <strong>${Number(summary.candidate_count || rows.length) || rows.length}</strong></span>
        <span>انتخاب پیمانکار: <strong>${Number(summary.contractor_selected_count || 0)}</strong></span>
        <span>انتخاب/تصمیم مشاور: <strong>${Number(summary.consultant_selected_count || 0)}</strong></span>
        <span>موثر فعلی: <strong>${Number(summary.effective_selected_count || 0)}</strong></span>
      </div>
      <div class="permit-qc-activity-scope-actions">
        <input class="module-crud-input" type="search" data-pqc-activity-search data-pqc-module="${stateBridge.esc(key)}" placeholder="جستجو در فعالیت‌ها...">
        <button type="button" class="btn btn-primary" data-pqc-action="save-activity-scope" data-pqc-module="${stateBridge.esc(key)}" ${canSave ? "" : "disabled"}>
          ذخیره فعالیت‌های محدوده
        </button>
      </div>
    </div>
    <p class="permit-qc-muted-text">${stateBridge.esc(readonlyHint)}</p>
    <div class="module-crud-table-wrap permit-qc-activity-scope-table-wrap">
      <table class="module-crud-table permit-qc-settings-table permit-qc-compact-table">
        <thead>
          <tr>
            <th class="permit-qc-activity-select-col">
              <label class="permit-qc-activity-select-all">
                <input type="checkbox" data-pqc-activity-select-all data-pqc-module="${stateBridge.esc(key)}" ${canSave ? "" : "disabled"}>
                <span>انتخاب</span>
              </label>
            </th>
            <th>کد فعالیت</th>
            <th>عنوان</th>
            <th>پکیج کاری</th>
            <th>طبقه</th>
            <th>بلوک</th>
            <th>جهت / محل</th>
            <th>وضعیت انتخاب</th>
          </tr>
        </thead>
        <tbody>${body}</tbody>
      </table>
    </div>
  `;
  syncPermitActivitySelectAll(moduleKey);
}

async function loadPermitActivityScope(moduleKey: string, permitId: number, deps: PermitQcUiDeps): Promise<void> {
  const host = getElement(`pqc-activities-${keyOf(moduleKey)}`);
  if (host) host.innerHTML = `<div class="permit-qc-empty">در حال بارگذاری فعالیت‌های محدوده...</div>`;
  const payload = await dataBridge.listActivities(permitId, moduleKey, deps);
  renderPermitActivityScope(moduleKey, payload);
}

function collectPermitActivityScopeSelection(moduleKey: string): number[] {
  const host = getElement(`pqc-activities-${keyOf(moduleKey)}`);
  if (!(host instanceof HTMLElement)) return [];
  return Array.from(host.querySelectorAll<HTMLInputElement>("[data-pqc-activity-check]:checked"))
    .map((input) => Number(input.value || 0))
    .filter((id) => Number.isFinite(id) && id > 0);
}

function filterPermitActivityScopeRows(moduleKey: string, query: string): void {
  const host = getElement(`pqc-activities-${keyOf(moduleKey)}`);
  if (!(host instanceof HTMLElement)) return;
  const needle = normalize(query);
  host.querySelectorAll<HTMLElement>("[data-pqc-activity-row]").forEach((row) => {
    const haystack = normalize(row.dataset.pqcActivityKey || row.textContent || "");
    row.hidden = Boolean(needle) && !haystack.includes(needle);
  });
  syncPermitActivitySelectAll(moduleKey);
}

function clearForm(moduleKey: string): void {
  const key = keyOf(moduleKey);
  [
    `pqc-form-id-${key}`,
    `pqc-form-no-${key}`,
    `pqc-form-title-${key}`,
    `pqc-form-project-${key}`,
    `pqc-form-discipline-${key}`,
    `pqc-form-date-${key}`,
    `pqc-form-topic-category-${key}`,
    `pqc-form-topic-${key}`,
    `pqc-form-contract-${key}`,
    `pqc-form-work-package-${key}`,
    `pqc-form-template-id-${key}`,
    `pqc-form-template-assignment-${key}`,
    `pqc-form-template-real-id-${key}`,
    `pqc-form-consultant-org-${key}`,
    `pqc-form-contract-number-${key}`,
    `pqc-form-contract-subject-${key}`,
    `pqc-form-contract-block-${key}`,
    `pqc-form-wall-${key}`,
    `pqc-form-floor-${key}`,
    `pqc-form-elev-start-${key}`,
    `pqc-form-elev-end-${key}`,
    `pqc-form-description-${key}`,
  ].forEach((id) => setInputValue(id, ""));
  setAssignmentPreviewHint(moduleKey);
  updateContractSummary(moduleKey);
  updateDerivedPermitTitleSummary(moduleKey);
  updatePermitSourceSummary(moduleKey);
  updatePermitWorkScopeSummary(moduleKey);
  updatePermitAutoMeta(moduleKey);
  setPermitFormReadonly(moduleKey, !isContractorModule(moduleKey));
  syncPermitDrawerActions(moduleKey, null);
}

function fillForm(moduleKey: string, row: Record<string, unknown>): void {
  const key = keyOf(moduleKey);
  setInputValue(`pqc-form-id-${key}`, row.id || "");
  setInputValue(`pqc-form-no-${key}`, row.permit_no || "");
  setInputValue(`pqc-form-title-${key}`, row.title || "");
  setInputValue(`pqc-form-project-${key}`, row.project_code || "");
  setInputValue(`pqc-form-discipline-${key}`, row.discipline_code || "");
  setInputValue(`pqc-form-date-${key}`, String(row.permit_date || "").slice(0, 10));
  setInputValue(`pqc-form-topic-category-${key}`, categoryForTopic(getCatalogRows(moduleKey, "topics"), row.topic_code));
  setInputValue(`pqc-form-topic-${key}`, row.topic_code || "");
  setInputValue(`pqc-form-contract-${key}`, row.organization_contract_id || "");
  setInputValue(`pqc-form-work-package-${key}`, row.work_package || "");
  setInputValue(`pqc-form-template-assignment-${key}`, row.template_assignment_id || "");
  setInputValue(`pqc-form-template-real-id-${key}`, row.template_id || "");
  setInputValue(`pqc-form-template-id-${key}`, row.template_assignment_id || row.template_id || "");
  setInputValue(`pqc-form-consultant-org-${key}`, row.consultant_org_id || "");
  setInputValue(`pqc-form-contract-number-${key}`, row.contract_number || "");
  setInputValue(`pqc-form-contract-subject-${key}`, row.contract_subject || "");
  setInputValue(`pqc-form-contract-block-${key}`, row.contract_block || "");
  setInputValue(`pqc-form-wall-${key}`, row.wall_name || "");
  setInputValue(`pqc-form-floor-${key}`, row.floor_label || "");
  setInputValue(`pqc-form-elev-start-${key}`, row.elevation_start || "");
  setInputValue(`pqc-form-elev-end-${key}`, row.elevation_end || "");
  setInputValue(`pqc-form-description-${key}`, row.description || "");
  updateContractSummary(moduleKey);
  updateDerivedPermitTitleSummary(moduleKey);
  updatePermitWorkScopeSummary(moduleKey);
  updatePermitAutoMeta(moduleKey, row);
  updatePermitSourceSummary(moduleKey, row);
  const title = getElement(`pqc-drawer-title-${key}`);
  if (title) title.textContent = isConsultantModule(moduleKey) ? "بررسی و تایید پرمیت" : "پرمیت";
  syncPermitDrawerActions(moduleKey, row);
}

async function openDetail(moduleKey: string, permitId: number, deps: PermitQcUiDeps): Promise<void> {
  const key = keyOf(moduleKey);
  const state = ensureState(moduleKey);
  const body = asRecord(await dataBridge.get(permitId, key, deps));
  const data = asRecord(body.data);
  state.selectedPermitId = Number(data.id || 0);
  state.currentPermitDetail = data;
  fillForm(moduleKey, data);
  if (isContractorModule(moduleKey)) {
    await refreshModuleCatalogForSelection(moduleKey, deps, "form");
  } else {
    populateModuleControls(moduleKey);
  }
  syncPermitDetailSnapshotDisplay(moduleKey, data);
  const actions = asRecord(data.allowed_actions);
  const formReadonly = isConsultantModule(moduleKey) || (isContractorModule(moduleKey) && !Boolean(actions.update));
  setPermitFormReadonly(moduleKey, formReadonly, isConsultantModule(moduleKey));
  syncPermitDrawerActions(moduleKey, data);
  toggleDrawer(moduleKey, true);
  const canReview = Boolean(actions.review);
  stateBridge.renderStations(getElement(`pqc-stations-${key}`), asRows(data.stations), canReview, moduleKey);
  if (canReview) {
    ensureConsultantReviewStationUi(moduleKey);
    window.setTimeout(() => ensureConsultantReviewStationUi(moduleKey), 0);
  }
  stateBridge.renderTimeline(getElement(`pqc-timeline-${key}`), asRows(data.timeline));
  renderAttachments(moduleKey, asRows(data.attachments));
  await loadPermitActivityScope(moduleKey, Number(data.id || permitId || 0), deps).catch((error) => {
    const host = getElement(`pqc-activities-${key}`);
    if (host) {
      host.innerHTML = `<div class="permit-qc-empty">${stateBridge.esc(String((error as Error)?.message || "بارگذاری فعالیت‌های محدوده ناموفق بود."))}</div>`;
    }
  });
  if (isContractorModule(moduleKey)) {
    await previewAssignment(moduleKey, deps).catch(() => {});
  }
  selectPermitDrawerTab(moduleKey, canReview ? "stations" : "summary");
}

function ensureConsultantPermitRejectUi(moduleKey: string): void {
  const key = keyOf(moduleKey);
  const host = getElement(`pqc-stations-${key}`);
  if (!(host instanceof HTMLElement)) return;

  let panel = host.querySelector<HTMLElement>(".permit-qc-permit-decision");
  if (!panel) {
    panel = document.createElement("div");
    panel.className = "permit-qc-permit-decision";
    host.insertAdjacentElement("beforeend", panel);
  } else if (panel.parentElement === host) {
    host.appendChild(panel);
  }
  panel.dataset.pqcModule = key;
  panel.innerHTML = `
    <div class="permit-qc-permit-decision-head">
      <strong>رد نهایی پرمیت</strong>
      <span>رد نهایی روی کل پرمیت ثبت می‌شود و گردش را تمام می‌کند؛ برای مورد قابل اصلاح از عودت ایستگاه استفاده کنید.</span>
    </div>
    <div class="permit-qc-review-guidance is-danger">این عملیات برای اشتباه‌های قابل اصلاح نیست. اگر پیمانکار باید اصلاح کند، دکمه «عودت با توضیح» را روی همان ایستگاه بزنید.</div>
    <label class="permit-qc-permit-decision-note">
      <span>علت رد نهایی</span>
      <textarea class="module-crud-input" rows="2" data-pqc-permit-reject-note placeholder="علت رد نهایی پرمیت را واضح بنویسید."></textarea>
    </label>
    <div class="permit-qc-review-error" data-pqc-permit-reject-error hidden></div>
    <div class="permit-qc-permit-decision-actions">
      <button type="button" class="btn-archive-icon permit-qc-review-btn is-reject" data-pqc-action="reject-permit" data-pqc-module="${stateBridge.esc(key)}">رد نهایی پرمیت</button>
    </div>
  `;
}

function ensureConsultantReviewStationUi(moduleKey: string): void {
  const key = keyOf(moduleKey);
  const drawer = getElement(`pqc-drawer-${key}`);
  if (drawer instanceof HTMLElement) drawer.dataset.pqcModule = key;
  const host = getElement(`pqc-stations-${key}`);
  if (!(host instanceof HTMLElement)) return;
  host.dataset.pqcModule = key;
  ensureConsultantPermitRejectUi(moduleKey);
  host.querySelectorAll<HTMLElement>(".permit-qc-station-card").forEach((card) => {
    const buttons = Array.from(card.querySelectorAll<HTMLButtonElement>('button[data-pqc-action="review-station"]'));
    if (!buttons.length) return;
    card.dataset.pqcReviewUiVersion = "20260607a";
    card.dataset.pqcModule = key;
    const isHoldPoint = card.dataset.pqcStationHoldPoint === "1";
    const holdPointStatus = normalize(card.dataset.pqcStationHoldStatus);
    const holdPointNote = normalize(card.dataset.pqcStationHoldNote);
    card.classList.toggle("is-hold-point", isHoldPoint);

    const head = card.querySelector<HTMLElement>(".permit-qc-station-head");
    if (isHoldPoint && head && !head.querySelector(".permit-qc-hold-badge")) {
      const badge = document.createElement("span");
      badge.className = "permit-qc-hold-badge";
      badge.textContent = holdPointStatus === "released" ? "Hold آزاد شده" : "Hold Point";
      head.appendChild(badge);
    }

    let guidance = card.querySelector<HTMLElement>(".permit-qc-review-guidance");
    if (!guidance) {
      guidance = document.createElement("div");
      guidance.className = "permit-qc-review-guidance";
      const firstButton = buttons[0];
      const actionsHost = firstButton.closest<HTMLElement>(".permit-qc-station-actions");
      const tableHost = card.querySelector<HTMLElement>(".table-wrap");
      if (actionsHost) {
        actionsHost.insertAdjacentElement("beforebegin", guidance);
      } else if (tableHost) {
        tableHost.insertAdjacentElement("beforebegin", guidance);
      } else {
        card.appendChild(guidance);
      }
    }
    guidance.textContent = isHoldPoint
      ? "این ایستگاه Hold Point است؛ ادامه کار بعد از این نقطه نیازمند تایید مشاور است."
      : "تایید ایستگاه: همه آیتم‌های اجباری باید تکمیل و قبول شده باشند. عودت: برای موارد قابل اصلاح و با توضیح انجام می‌شود.";
    guidance.classList.toggle("is-hold-point", isHoldPoint);

    if (isHoldPoint && !card.querySelector(".permit-qc-hold-warning")) {
      const warning = document.createElement("div");
      warning.className = "permit-qc-hold-warning";
      warning.textContent = holdPointNote || "ادامه کار بعد از این نقطه نیازمند تایید مشاور است.";
      guidance.insertAdjacentElement("afterend", warning);
    }

    let actionsHost = buttons[0].closest<HTMLElement>(".permit-qc-station-actions");
    if (!actionsHost) {
      actionsHost = document.createElement("div");
      actionsHost.className = "permit-qc-station-actions";
      buttons[0].insertAdjacentElement("beforebegin", actionsHost);
      buttons.forEach((button) => actionsHost?.appendChild(button));
    }

    let noteRow = card.querySelector<HTMLElement>(".permit-qc-review-note-row");
    if (!noteRow) {
      noteRow = document.createElement("div");
      noteRow.className = "permit-qc-review-note-row";
      const label = document.createElement("label");
      const caption = document.createElement("span");
      caption.textContent = "یادداشت بررسی";
      const textarea = document.createElement("textarea");
      textarea.className = "module-crud-input permit-qc-review-note";
      textarea.rows = 2;
      textarea.dataset.pqcReviewNote = "";
      textarea.placeholder = "برای عودت، علت را اینجا بنویسید. برای تایید اختیاری است.";
      label.appendChild(caption);
      label.appendChild(textarea);
      const error = document.createElement("div");
      error.className = "permit-qc-review-error";
      error.dataset.pqcReviewError = "";
      error.hidden = true;
      noteRow.appendChild(label);
      noteRow.appendChild(error);
      actionsHost.insertAdjacentElement("beforebegin", noteRow);
    } else {
      const caption = noteRow.querySelector("label > span");
      if (caption) caption.textContent = "یادداشت بررسی";
      const textarea = noteRow.querySelector<HTMLTextAreaElement>("[data-pqc-review-note]");
      if (textarea) {
        textarea.placeholder = "برای عودت، علت را اینجا بنویسید. برای تایید اختیاری است.";
      }
    }

    buttons.forEach((button) => {
      const action = normalize(button.getAttribute("data-pqc-review-action"));
      if (action === "reject") {
        button.remove();
        return;
      }
      button.dataset.pqcModule = key;
      button.classList.add("permit-qc-review-btn");
      button.classList.remove("is-approve", "is-return", "is-reject");
      if (action === "approve") {
        button.classList.add("is-approve");
        button.textContent = isHoldPoint ? "آزادسازی / تایید ایستگاه" : "تایید ایستگاه";
        button.title = isHoldPoint
          ? "آزادسازی Hold Point پس از تایید آیتم‌های اجباری"
          : "تایید ایستگاه پس از تکمیل همه آیتم‌های اجباری";
      } else if (action === "return") {
        button.classList.add("is-return");
        button.textContent = "عودت با توضیح";
        button.title = "عودت پرمیت به پیمانکار؛ وارد کردن علت عودت الزامی است";
      }
    });
  });
}

function moduleFromActionElement(actionEl: HTMLElement): string | null {
  const explicit = normalize(actionEl.dataset.pqcModule);
  if (explicit) return explicit;
  const scoped = actionEl.closest("[data-pqc-module]");
  const scopedModule = normalize(scoped?.getAttribute("data-pqc-module"));
  if (scopedModule) return scopedModule;
  const drawerId = normalize(actionEl.closest<HTMLElement>(".permit-qc-drawer")?.id);
  if (drawerId === "pqc-drawer-contractor") return "contractor";
  if (drawerId === "pqc-drawer-consultant") return "consultant";
  const stationHostId = normalize(actionEl.closest<HTMLElement>(".permit-qc-stations")?.id);
  if (stationHostId === "pqc-stations-contractor") return "contractor";
  if (stationHostId === "pqc-stations-consultant") return "consultant";
  return null;
}

function buildFormPayload(moduleKey: string): Record<string, unknown> {
  const key = keyOf(moduleKey);
  return buildPermitFormPayload({
    key,
    selectedScope: selectedPermitScopeOption(moduleKey),
    selectedTemplate: selectedModuleTemplateRow(moduleKey),
    inputValue,
  });
}

async function savePermitForm(moduleKey: string, deps: PermitQcUiDeps, submitAfter = false): Promise<void> {
  if (!isContractorModule(moduleKey)) {
    deps.showToast?.("در هاب نظارت، مشخصات پرمیت فقط خواندنی است.", "warning");
    return;
  }
  const state = ensureState(moduleKey);
  const formPayload = buildFormPayload(moduleKey);
  const selectedApprover = String(formPayload.approver_org_id || formPayload.consultant_org_id || "").trim();
  if (!selectedApprover) {
    const catalog = asRecord(state.catalog);
    const message = catalog.approval_routes_missing
      ? "برای این پیمانکار/قرارداد هنوز سازمان تاییدکننده تعریف نشده است. ابتدا در تنظیمات سازمان، تاییدکننده Permit/QC را اضافه کنید."
      : "سازمان تاییدکننده را انتخاب کنید.";
    deps.showToast?.(message, "error");
    return;
  }
  const hasScopeOptions = getCatalogRows(moduleKey, "permit_scope_options").length > 0;
  if (!String(formPayload.template_id || "").trim() || (hasScopeOptions && !String(formPayload.template_assignment_id || "").trim())) {
    deps.showToast?.("Template مجاز برای این پرمیت را انتخاب کنید.", "error");
    return;
  }
  const currentId = Number(inputValue(`pqc-form-id-${keyOf(moduleKey)}`) || 0);
  await savePermitFormAction({
    moduleKey,
    deps,
    isContractor: isContractorModule(moduleKey),
    state,
    formPayload,
    hasScopeOptions,
    currentId,
    submitAfter,
    formBridge,
    dataBridge,
    loadList,
    openDetail,
  });
}

function collectReviewChecks(actionEl: HTMLElement): Record<string, unknown>[] {
  return collectStationReviewChecks({ actionEl, upper });
}

function collectContractorChecks(actionEl: HTMLElement): Record<string, unknown>[] {
  return collectStationContractorChecks({ actionEl, upper });
}

function reviewActionLabel(action: unknown): string {
  const value = normalize(action);
  if (value === "approve") return "تایید";
  if (value === "return") return "عودت";
  if (value === "reject") return "رد";
  return "بررسی";
}

function reviewPromptMessage(action: unknown): string {
  const value = normalize(action);
  if (value === "approve") return "یادداشت تایید، اختیاری";
  if (value === "return") return "علت عودت را وارد کنید";
  if (value === "reject") return "علت رد پرمیت را وارد کنید";
  return "یادداشت بررسی";
}

function reviewSuccessMessage(action: unknown): string {
  const value = normalize(action);
  if (value === "approve") return "ایستگاه کنترل با موفقیت تایید شد.";
  if (value === "return") return "پرمیت با یادداشت شما به پیمانکار عودت شد.";
  if (value === "reject") return "پرمیت با یادداشت شما رد شد.";
  return "بررسی پرمیت ثبت شد.";
}

function reviewErrorMessage(error: unknown, action: unknown): string {
  const raw = String((error as Error)?.message || "").trim();
  const label = reviewActionLabel(action);
  if (!raw) return `${label} پرمیت ناموفق بود.`;
  if (/Review note is required|RETURN\/REJECT/i.test(raw)) {
    return `برای ${label} پرمیت، یادداشت بررسی الزامی است.`;
  }
  if (/Required check|value_bool|value_text|value_number|value_date/i.test(raw)) {
    return raw.includes("«") ? raw : `قبل از تایید، همه آیتم‌های اجباری این ایستگاه را تکمیل کنید.`;
  }
  if (/Review access denied|access denied|403/i.test(raw)) {
    return "این ایستگاه مربوط به سازمان تاییدکننده شما نیست یا دسترسی بررسی آن را ندارید.";
  }
  if (/SUBMITTED|UNDER_REVIEW|Review is allowed/i.test(raw)) {
    return "این پرمیت در وضعیت قابل بررسی نیست. فقط پرمیت ارسال‌شده یا در حال بررسی قابل تایید/عودت/رد است.";
  }
  if (/Station not found|Check not found/i.test(raw)) {
    return "ایستگاه یا آیتم کنترلی انتخاب‌شده در این پرمیت پیدا نشد. صفحه را به‌روزرسانی کنید.";
  }
  if (/Invalid review action/i.test(raw)) {
    return "عملیات انتخاب‌شده برای بررسی پرمیت معتبر نیست.";
  }
  return raw;
}

function renderTemplateSettingsRoot(): void {
  const root = getElement("consultantPermitQcTemplateRoot");
  if (!(root instanceof HTMLElement) || root.dataset.pqcTemplatesReady === "1") return;
  root.innerHTML = `
    <div class="permit-qc-template-shell permit-qc-wizard-shell permit-qc-settings-table-shell">
      <div class="permit-qc-wizard-header">
        <div class="permit-qc-wizard-steps" role="tablist">
          <button type="button" class="permit-qc-wizard-step is-active" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="template">Û±. Ù…Ø´Ø®ØµØ§Øª Template</button>
          <button type="button" class="permit-qc-wizard-step" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="stations">Û². Ø§ÛŒØ³ØªÚ¯Ø§Ù‡â€ŒÙ‡Ø§ÛŒ Ú©Ù†ØªØ±Ù„</button>
          <button type="button" class="permit-qc-wizard-step" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="documents">مدارک QC</button>
          <button type="button" class="permit-qc-wizard-step permit-qc-advanced-field" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="controls">Û³. Ø¨Ø§Ù†Ú© Ø¢ÛŒØªÙ…â€ŒÙ‡Ø§</button>
          <button type="button" class="permit-qc-wizard-step" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="rules">Û´. Ù‚ÙˆØ§Ù†ÛŒÙ† Ø§Ù†ØªØ³Ø§Ø¨</button>
        </div>
        <div class="permit-qc-wizard-actions">
          <button type="button" class="btn-archive-icon" data-pqc-template-action="refresh" title="Ø¨Ù‡â€ŒØ±ÙˆØ²Ø±Ø³Ø§Ù†ÛŒ">
            <span class="material-icons-round">refresh</span>
          </button>
          <button type="button" class="btn btn-secondary" data-pqc-template-action="toggle-advanced">Advanced IDs</button>
        </div>
      </div>

      <div class="permit-qc-wizard-layout">
        <aside class="permit-qc-template-master permit-qc-template-table-panel">
          <div class="permit-qc-template-master-head permit-qc-template-list-head">
            <div>
              <strong>Template Ù‡Ø§ÛŒ Permit + QC</strong>
              <p class="permit-qc-muted-text">TemplateÙ‡Ø§ Ø±Ø§ Ø¯Ø± Ø¬Ø¯ÙˆÙ„ Ù…Ø¯ÛŒØ±ÛŒØª Ú©Ù†ÛŒØ¯Ø› Ù…Ø­Ø¯ÙˆØ¯Ù‡ Ú©Ø§Ø±Ø¨Ø±Ø¯ Ù‡Ø± Template Ø§Ø² Ù‚ÙˆØ§Ù†ÛŒÙ† Ø§Ù†ØªØ³Ø§Ø¨ Ø®ÙˆØ§Ù†Ø¯Ù‡ Ù…ÛŒâ€ŒØ´ÙˆØ¯.</p>
            </div>
            <div class="permit-qc-table-actions permit-qc-template-main-actions">
              <button type="button" class="btn btn-primary" data-pqc-template-action="new-template">+ Template Ø¬Ø¯ÛŒØ¯</button>
              <button type="button" class="btn btn-secondary" data-pqc-template-action="open-topic-drawer">+ رسته / موضوع جدید</button>
              <button type="button" class="btn btn-secondary" data-pqc-template-action="open-permit-settings">ØªÙ†Ø¸ÛŒÙ…Ø§Øª Permit</button>
              <button type="button" class="btn-archive-icon" data-pqc-template-action="refresh" title="Ø¨Ù‡â€ŒØ±ÙˆØ²Ø±Ø³Ø§Ù†ÛŒ">
                <span class="material-icons-round">refresh</span>
              </button>
              <button type="button" class="btn btn-secondary" data-pqc-template-action="toggle-advanced">Advanced IDs</button>
            </div>
          </div>
          <div class="permit-qc-settings-filter-grid permit-qc-template-filters">
            <label class="permit-qc-filter-search"><span>Ø¬Ø³ØªØ¬Ùˆ</span><input id="pqc-template-search" class="module-crud-input permit-qc-template-search" placeholder="Ø¬Ø³ØªØ¬Ùˆ Ø¯Ø± Template"></label>
            <label><span>Ø±Ø³ØªÙ‡</span><select id="pqc-template-filter-topic-category" class="module-crud-select"><option value="">Ù‡Ù…Ù‡ Ø±Ø³ØªÙ‡â€ŒÙ‡Ø§</option></select></label>
            <label><span>Ù…ÙˆØ¶ÙˆØ¹</span><select id="pqc-template-filter-topic" class="module-crud-select"><option value="">Ù‡Ù…Ù‡ Ù…ÙˆØ¶ÙˆØ¹â€ŒÙ‡Ø§</option></select></label>
            <label><span>Ù¾Ø±ÙˆÚ˜Ù‡</span><select id="pqc-template-filter-project" class="module-crud-select"><option value="">Ù‡Ù…Ù‡ Ù¾Ø±ÙˆÚ˜Ù‡â€ŒÙ‡Ø§</option></select></label>
            <label><span>Ø¯ÛŒØ³ÛŒÙ¾Ù„ÛŒÙ†</span><select id="pqc-template-filter-discipline" class="module-crud-select"><option value="">Ù‡Ù…Ù‡ Ø¯ÛŒØ³ÛŒÙ¾Ù„ÛŒÙ†â€ŒÙ‡Ø§</option></select></label>
            <label><span>Ù¾ÛŒÙ…Ø§Ù†Ú©Ø§Ø±</span><select id="pqc-template-filter-contractor-org-id" class="module-crud-select"><option value="">Ù‡Ù…Ù‡ Ù¾ÛŒÙ…Ø§Ù†Ú©Ø§Ø±Ù‡Ø§</option></select></label>
            <label><span>Ù‚Ø±Ø§Ø±Ø¯Ø§Ø¯</span><select id="pqc-template-filter-contract-id" class="module-crud-select"><option value="">Ù‡Ù…Ù‡ Ù‚Ø±Ø§Ø±Ø¯Ø§Ø¯Ù‡Ø§</option></select></label>
            <label><span>Ù¾Ú©ÛŒØ¬ Ú©Ø§Ø±ÛŒ</span><select id="pqc-template-filter-work-package" class="module-crud-select"><option value="">Ù‡Ù…Ù‡ Ù¾Ú©ÛŒØ¬â€ŒÙ‡Ø§</option></select></label>
            <label><span>ÙˆØ¶Ø¹ÛŒØª</span><select id="pqc-template-filter-status" class="module-crud-select"><option value="">Ù‡Ù…Ù‡ ÙˆØ¶Ø¹ÛŒØªâ€ŒÙ‡Ø§</option><option value="active">ÙØ¹Ø§Ù„</option><option value="inactive">ØºÛŒØ±ÙØ¹Ø§Ù„</option></select></label>
            <label><span>Ø§ÙˆÙ„ÙˆÛŒØª</span><select id="pqc-template-filter-priority" class="module-crud-select"><option value="">Ù‡Ù…Ù‡ Ø§ÙˆÙ„ÙˆÛŒØªâ€ŒÙ‡Ø§</option><option value="high">Ø¨Ø§Ù„Ø§</option><option value="medium">Ù…ØªÙˆØ³Ø·</option><option value="low">Ù¾Ø§ÛŒÛŒÙ†</option></select></label>
          </div>
          <div class="permit-qc-table-toolbar">
            <span id="pqc-template-table-total" class="permit-qc-table-count">Template: 0</span>
            <button type="button" class="btn-archive-icon permit-qc-clear-filters" data-pqc-template-action="clear-template-filters">Ù¾Ø§Ú© Ú©Ø±Ø¯Ù† ÙÛŒÙ„ØªØ±Ù‡Ø§</button>
          </div>
          <div id="pqc-template-list" class="permit-qc-template-list"></div>
        </aside>

        <main class="permit-qc-wizard-main">
          <section class="permit-qc-wizard-panel is-active permit-qc-template-table-placeholder" data-pqc-wizard-panel="template" aria-hidden="true"></section>

          <section class="permit-qc-wizard-panel" data-pqc-wizard-panel="stations">
            <div class="permit-qc-settings-subnav" role="tablist" aria-label="ØªÙ†Ø¸ÛŒÙ…Ø§Øª Permit">
              <button type="button" class="permit-qc-settings-subtab" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="template" data-pqc-settings-step="template">TemplateÙ‡Ø§</button>
              <button type="button" class="permit-qc-settings-subtab is-active" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="stations" data-pqc-settings-step="stations">Ø§ÛŒØ³ØªÚ¯Ø§Ù‡â€ŒÙ‡Ø§ÛŒ Ú©Ù†ØªØ±Ù„ÛŒ</button>
              <button type="button" class="permit-qc-settings-subtab" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="documents" data-pqc-settings-step="documents">مدارک QC</button>
              <button type="button" class="permit-qc-settings-subtab permit-qc-advanced-field" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="controls" data-pqc-settings-step="controls">Ø¨Ø§Ù†Ú© Ø¢ÛŒØªÙ…â€ŒÙ‡Ø§</button>
              <button type="button" class="permit-qc-settings-subtab" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="rules" data-pqc-settings-step="rules">Ù‚ÙˆØ§Ù†ÛŒÙ† Ø§Ù†ØªØ³Ø§Ø¨</button>
            </div>
            <div class="permit-qc-template-editor-card permit-qc-station-toolbar">
              <div>
                <h4>Ø§ÛŒØ³ØªÚ¯Ø§Ù‡â€ŒÙ‡Ø§ÛŒ Ú©Ù†ØªØ±Ù„</h4>
                <div id="pqc-station-template-summary" class="permit-qc-muted-text"></div>
              </div>
              <button type="button" class="btn btn-primary" data-pqc-template-action="new-station">Ø§ÙØ²ÙˆØ¯Ù† Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ Ø¬Ø¯ÛŒØ¯</button>
            </div>
            <div class="permit-qc-template-editor-card">
              <div class="permit-qc-settings-filter-grid is-compact">
                <label><span>Template</span><select id="pqc-station-template-filter" class="module-crud-select"><option value="">Ù‡Ù…Ù‡ TemplateÙ‡Ø§</option></select></label>
                <label><span>Ø¬Ø³ØªØ¬Ùˆ</span><input id="pqc-station-search" class="module-crud-input" placeholder="Ù†Ø§Ù… Ø§ÛŒØ³ØªÚ¯Ø§Ù‡"></label>
                <label><span>ÙˆØ¶Ø¹ÛŒØª</span><select id="pqc-station-status-filter" class="module-crud-select"><option value="">Ù‡Ù…Ù‡ ÙˆØ¶Ø¹ÛŒØªâ€ŒÙ‡Ø§</option><option value="active">ÙØ¹Ø§Ù„</option><option value="inactive">ØºÛŒØ±ÙØ¹Ø§Ù„</option></select></label>
              </div>
            </div>

            <div id="pqc-station-editor" class="permit-qc-check-drawer permit-qc-station-manager-drawer" hidden>
              <div class="permit-qc-check-drawer-backdrop" data-pqc-template-action="cancel-station-edit"></div>
              <aside class="permit-qc-check-drawer-panel" role="dialog" aria-modal="true" aria-labelledby="pqc-station-editor-title">
                <div class="permit-qc-check-drawer-header">
                  <div>
                    <h3 id="pqc-station-editor-title">Ø§ÛŒØ³ØªÚ¯Ø§Ù‡â€ŒÙ‡Ø§ÛŒ Template</h3>
                    <p>Ø§ÛŒØ³ØªÚ¯Ø§Ù‡â€ŒÙ‡Ø§ ÙÙ‚Ø· Ø¨Ø±Ø§ÛŒ Ù‡Ù…ÛŒÙ† Template Ø³Ø§Ø®ØªÙ‡ Ù…ÛŒâ€ŒØ´ÙˆÙ†Ø¯Ø› Ø¢ÛŒØªÙ…â€ŒÙ‡Ø§ÛŒ Ú©Ù†ØªØ±Ù„ÛŒ Ù‡Ù… ÙÙ‚Ø· Ø²ÛŒØ± Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ Ø§Ù†ØªØ®Ø§Ø¨â€ŒØ´Ø¯Ù‡ ØªØ¹Ø±ÛŒÙ Ù…ÛŒâ€ŒØ´ÙˆÙ†Ø¯.</p>
                  </div>
                  <button type="button" class="btn-archive-icon" data-pqc-template-action="cancel-station-edit" aria-label="Ø¨Ø³ØªÙ†">
                    <span class="material-icons-round">close</span>
                  </button>
                </div>
                <div id="pqc-station-drawer-template-summary" class="permit-qc-selected-summary"></div>
                <div class="permit-qc-check-drawer-section">
                  <div class="permit-qc-editor-card-head">
                    <div>
                      <h4>Ø§ÛŒØ³ØªÚ¯Ø§Ù‡â€ŒÙ‡Ø§ÛŒ Ø§ÛŒÙ† Template</h4>
                      <p class="permit-qc-muted-text">ÛŒÚ© Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ Ø±Ø§ Ø§Ù†ØªØ®Ø§Ø¨ Ú©Ù†ÛŒØ¯ ØªØ§ Ø¢ÛŒØªÙ…â€ŒÙ‡Ø§ÛŒ Ú©Ù†ØªØ±Ù„ÛŒ Ù‡Ù…Ø§Ù† Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ Ù¾Ø§ÛŒÛŒÙ† Ù‡Ù…ÛŒÙ† Ù¾Ù†Ù„ Ù†Ù…Ø§ÛŒØ´ Ø¯Ø§Ø¯Ù‡ Ø´ÙˆØ¯.</p>
                    </div>
                    <button type="button" class="btn btn-secondary" data-pqc-template-action="new-station">+ Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ Ø¬Ø¯ÛŒØ¯</button>
                  </div>
                  <div id="pqc-station-drawer-list" class="permit-qc-drawer-table-host"></div>
                </div>
                <div class="permit-qc-check-drawer-section">
                  <h4>ØªØ¹Ø±ÛŒÙ / ÙˆÛŒØ±Ø§ÛŒØ´ Ø§ÛŒØ³ØªÚ¯Ø§Ù‡</h4>
                  <input id="pqc-station-id" class="module-crud-input permit-qc-advanced-field" type="number" min="1" placeholder="Station ID">
                  <input id="pqc-station-template-id" class="module-crud-input permit-qc-advanced-field" type="number" min="1" placeholder="Template ID">
                  <div class="permit-qc-template-form-grid">
                    <input id="pqc-station-label" class="module-crud-input" placeholder="Ø¹Ù†ÙˆØ§Ù† Ø§ÛŒØ³ØªÚ¯Ø§Ù‡">
                    <input id="pqc-station-sort" class="module-crud-input permit-qc-advanced-field" type="number" value="0" placeholder="ØªØ±ØªÛŒØ¨ Ù†Ù…Ø§ÛŒØ´">
                    <label class="permit-qc-inline-check"><input id="pqc-station-hold-point" type="checkbox"> Hold Point / توقف اجباری</label>
                    <label class="permit-qc-inline-check permit-qc-advanced-field"><input id="pqc-station-required" type="checkbox" checked> Ø§Ø¬Ø¨Ø§Ø±ÛŒ</label>
                    <label class="permit-qc-inline-check permit-qc-advanced-field"><input id="pqc-station-active" type="checkbox" checked> ÙØ¹Ø§Ù„</label>
                    <input id="pqc-station-key" class="module-crud-input permit-qc-advanced-field" placeholder="Station Key">
                    <textarea id="pqc-station-hold-note" class="module-crud-input permit-qc-template-form-wide" rows="2" placeholder="توضیح Hold Point؛ مثلا ادامه کار بعد از این نقطه نیازمند تایید مشاور است."></textarea>
                  </div>
                  <div class="module-crud-form-actions">
                    <button type="button" class="btn btn-primary" data-pqc-template-action="save-station">Ø°Ø®ÛŒØ±Ù‡ Ø§ÛŒØ³ØªÚ¯Ø§Ù‡</button>
                    <button type="button" class="btn btn-secondary" data-pqc-template-action="cancel-station-edit">Ù„ØºÙˆ</button>
                  </div>
                </div>
                <div id="pqc-station-check-panel" class="permit-qc-check-drawer-section">
                  <div class="permit-qc-editor-card-head">
                    <div>
                      <h4>Ø¢ÛŒØªÙ…â€ŒÙ‡Ø§ÛŒ Ú©Ù†ØªØ±Ù„ÛŒ Ø§ÛŒÙ† Ø§ÛŒØ³ØªÚ¯Ø§Ù‡</h4>
                      <p id="pqc-station-check-summary" class="permit-qc-muted-text">Ø§Ø¨ØªØ¯Ø§ ÛŒÚ© Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ Ø§Ø² Ø¬Ø¯ÙˆÙ„ Ø¨Ø§Ù„Ø§ Ø§Ù†ØªØ®Ø§Ø¨ Ú©Ù†ÛŒØ¯.</p>
                    </div>
                    <button type="button" class="btn btn-secondary" data-pqc-template-action="new-station-check">+ Ø¢ÛŒØªÙ… Ø¬Ø¯ÛŒØ¯</button>
                  </div>
                  <div id="pqc-station-check-list" class="permit-qc-drawer-table-host"></div>
                  <div class="permit-qc-template-form-grid">
                    <input id="pqc-check-id" class="module-crud-input permit-qc-advanced-field" type="number" min="1" placeholder="Check ID">
                    <input id="pqc-check-template-id" class="module-crud-input permit-qc-advanced-field" type="number" min="1" placeholder="Template ID">
                    <input id="pqc-check-station-id" class="module-crud-input permit-qc-advanced-field" type="number" min="1" placeholder="Station ID">
                    <input id="pqc-check-control-item-id" type="hidden">
                    <input id="pqc-check-label" class="module-crud-input" placeholder="Ø¹Ù†ÙˆØ§Ù† Ø¢ÛŒØªÙ… Ú©Ù†ØªØ±Ù„ÛŒ">
                    <select id="pqc-check-type" class="module-crud-select">
                      <option value="BOOLEAN">Ø¨Ù„Ù‡/Ø®ÛŒØ±</option>
                      <option value="TEXT">Ù…ØªÙ†</option>
                      <option value="NUMBER">Ø¹Ø¯Ø¯</option>
                      <option value="DATE">ØªØ§Ø±ÛŒØ®</option>
                    </select>
                    <label class="permit-qc-inline-check"><input id="pqc-check-required" type="checkbox" checked> Ø§Ø¬Ø¨Ø§Ø±ÛŒ</label>
                    <input id="pqc-check-code" class="module-crud-input permit-qc-advanced-field" placeholder="Check Code">
                    <input id="pqc-check-sort" class="module-crud-input permit-qc-advanced-field" type="number" value="0" placeholder="ØªØ±ØªÛŒØ¨ Ù†Ù…Ø§ÛŒØ´">
                    <label class="permit-qc-inline-check permit-qc-advanced-field"><input id="pqc-check-active" type="checkbox" checked> ÙØ¹Ø§Ù„</label>
                  </div>
                  <div class="module-crud-form-actions">
                    <button type="button" class="btn btn-primary" data-pqc-template-action="save-check">Ø°Ø®ÛŒØ±Ù‡ Ø¢ÛŒØªÙ… Ú©Ù†ØªØ±Ù„ÛŒ</button>
                    <button type="button" class="btn btn-secondary" data-pqc-template-action="new-station-check">Ù¾Ø§Ú© Ú©Ø±Ø¯Ù† ÙØ±Ù… Ø¢ÛŒØªÙ…</button>
                  </div>
                </div>
                <div id="pqc-station-document-panel" class="permit-qc-check-drawer-section">
                  <div class="permit-qc-editor-card-head">
                    <div>
                      <h4>مدارک الزامی / مدارک QC این ایستگاه</h4>
                      <p id="pqc-station-document-summary" class="permit-qc-muted-text">ابتدا یک ایستگاه از جدول بالا انتخاب کنید.</p>
                    </div>
                    <button type="button" class="btn btn-secondary" data-pqc-template-action="new-station-document">+ مدرک QC جدید</button>
                  </div>
                  <div id="pqc-station-document-list" class="permit-qc-drawer-table-host"></div>
                  <div class="permit-qc-template-form-grid">
                    <input id="pqc-station-document-id" class="module-crud-input permit-qc-advanced-field" type="number" min="1" placeholder="Document ID">
                    <input id="pqc-station-document-station-id" class="module-crud-input permit-qc-advanced-field" type="number" min="1" placeholder="Station ID">
                    <select id="pqc-station-document-catalog" class="module-crud-select"><option value="">انتخاب از کاتالوگ مدارک QC</option></select>
                    <input id="pqc-station-document-label" class="module-crud-input" placeholder="عنوان مدرک QC؛ مثل تست جوش VT">
                    <input id="pqc-station-document-code" class="module-crud-input" placeholder="کد مدرک؛ مثل VT">
                    <label class="permit-qc-inline-check"><input id="pqc-station-document-required" type="checkbox" checked> اجباری</label>
                    <label class="permit-qc-inline-check"><input id="pqc-station-document-active" type="checkbox" checked> فعال</label>
                    <input id="pqc-station-document-sort" class="module-crud-input permit-qc-advanced-field" type="number" value="0" placeholder="ترتیب نمایش">
                  </div>
                  <p class="permit-qc-muted-text">انتخاب از کاتالوگ فقط فرم را سریع پر می‌کند؛ کد و عنوان هنوز قابل ویرایش هستند.</p>
                  <div class="module-crud-form-actions">
                    <button type="button" class="btn btn-primary" data-pqc-template-action="save-station-document">ذخیره مدرک QC</button>
                    <button type="button" class="btn btn-secondary" data-pqc-template-action="new-station-document">پاک کردن فرم مدرک</button>
                  </div>
                </div>
              </aside>
            </div>

            <div id="pqc-station-list" class="permit-qc-station-list"></div>
          </section>

          <section class="permit-qc-wizard-panel" data-pqc-wizard-panel="documents">
            <div class="permit-qc-settings-subnav" role="tablist" aria-label="تنظیمات Permit">
              <button type="button" class="permit-qc-settings-subtab" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="template" data-pqc-settings-step="template">Templateها</button>
              <button type="button" class="permit-qc-settings-subtab" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="stations" data-pqc-settings-step="stations">ایستگاه‌های کنترلی</button>
              <button type="button" class="permit-qc-settings-subtab is-active" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="documents" data-pqc-settings-step="documents">مدارک QC</button>
              <button type="button" class="permit-qc-settings-subtab permit-qc-advanced-field" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="controls" data-pqc-settings-step="controls">بانک آیتم‌ها</button>
              <button type="button" class="permit-qc-settings-subtab" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="rules" data-pqc-settings-step="rules">قوانین انتساب</button>
            </div>
            <div class="permit-qc-template-editor-card permit-qc-control-guide">
              <h4>کاتالوگ مدارک QC</h4>
              <p>این لیست برای انتخاب سریع مدارک آزمایشگاهی و مدارک کنترل کیفیت در Template ایستگاه‌ها استفاده می‌شود. تغییر این کاتالوگ، Permitهای صادرشده قبلی را تغییر نمی‌دهد.</p>
            </div>
            <div class="permit-qc-template-editor-card">
              <div class="permit-qc-editor-card-head">
                <h4>مدارک پیش‌فرض Permit/QC</h4>
                <button type="button" class="btn btn-primary" data-pqc-template-action="new-document-catalog">مدرک QC جدید</button>
              </div>
              <div class="permit-qc-template-form-grid permit-qc-control-filters">
                <input id="pqc-document-catalog-search" class="module-crud-input" placeholder="جستجو در کد، عنوان یا توضیح">
                <label class="permit-qc-inline-check"><input id="pqc-document-catalog-active-only" type="checkbox"> فقط فعال‌ها</label>
              </div>
              <input id="pqc-document-catalog-id" class="module-crud-input permit-qc-advanced-field" type="number" min="1" placeholder="Document Catalog ID">
              <div class="permit-qc-template-form-grid">
                <input id="pqc-document-catalog-code" class="module-crud-input" placeholder="کد؛ مثل VT">
                <input id="pqc-document-catalog-label" class="module-crud-input" placeholder="عنوان؛ مثل تست چشمی جوش VT">
                <input id="pqc-document-catalog-description" class="module-crud-input" placeholder="توضیح اختیاری">
                <input id="pqc-document-catalog-sort" class="module-crud-input" type="number" value="0" placeholder="ترتیب">
                <label class="permit-qc-inline-check"><input id="pqc-document-catalog-active" type="checkbox" checked> فعال</label>
              </div>
              <div class="module-crud-form-actions">
                <button type="button" class="btn btn-primary" data-pqc-template-action="save-document-catalog">ذخیره مدرک QC</button>
                <button type="button" class="btn btn-secondary" data-pqc-template-action="new-document-catalog">پاک کردن فرم</button>
              </div>
              <div id="pqc-document-catalog-list" class="permit-qc-template-list"></div>
            </div>
          </section>

          <section class="permit-qc-wizard-panel permit-qc-advanced-field" data-pqc-wizard-panel="controls">
            <div class="permit-qc-settings-subnav" role="tablist" aria-label="ØªÙ†Ø¸ÛŒÙ…Ø§Øª Permit">
              <button type="button" class="permit-qc-settings-subtab" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="template" data-pqc-settings-step="template">TemplateÙ‡Ø§</button>
              <button type="button" class="permit-qc-settings-subtab" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="stations" data-pqc-settings-step="stations">Ø§ÛŒØ³ØªÚ¯Ø§Ù‡â€ŒÙ‡Ø§ÛŒ Ú©Ù†ØªØ±Ù„ÛŒ</button>
              <button type="button" class="permit-qc-settings-subtab" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="documents" data-pqc-settings-step="documents">مدارک QC</button>
              <button type="button" class="permit-qc-settings-subtab permit-qc-advanced-field is-active" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="controls" data-pqc-settings-step="controls">Ø¨Ø§Ù†Ú© Ø¢ÛŒØªÙ…â€ŒÙ‡Ø§</button>
              <button type="button" class="permit-qc-settings-subtab" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="rules" data-pqc-settings-step="rules">Ù‚ÙˆØ§Ù†ÛŒÙ† Ø§Ù†ØªØ³Ø§Ø¨</button>
            </div>
            <div class="permit-qc-template-editor-card permit-qc-control-guide">
              <h4>Ø¨Ø§Ù†Ú© Ø¢ÛŒØªÙ…â€ŒÙ‡Ø§ÛŒ Ú©Ù†ØªØ±Ù„ÛŒ</h4>
              <p>Ø§ÛŒÙ† ØªØ¨ ÙÙ‚Ø· Ø¨Ø±Ø§ÛŒ Ø³Ø§Ø®ØªØŒ ÙˆÛŒØ±Ø§ÛŒØ´ Ùˆ ÙØ¹Ø§Ù„/ØºÛŒØ±ÙØ¹Ø§Ù„ Ú©Ø±Ø¯Ù† Ø¢ÛŒØªÙ…â€ŒÙ‡Ø§ÛŒ Ú©Ø§ØªØ§Ù„ÙˆÚ¯ Ø§Ø³Øª. Ø§ØªØµØ§Ù„ Ø¢ÛŒØªÙ… Ø¨Ù‡ Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ Ø§Ø² ØªØ¨ Â«Ø§ÛŒØ³ØªÚ¯Ø§Ù‡â€ŒÙ‡Ø§ÛŒ Ú©Ù†ØªØ±Ù„Â» Ùˆ Ø¯Ú©Ù…Ù‡ Â«Ø§ÙØ²ÙˆØ¯Ù† Ø¢ÛŒØªÙ… Ú©Ù†ØªØ±Ù„ÛŒÂ» Ø¯Ø§Ø®Ù„ Ú©Ø§Ø±Øª Ù‡Ù…Ø§Ù† Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ Ø§Ù†Ø¬Ø§Ù… Ù…ÛŒâ€ŒØ´ÙˆØ¯.</p>
            </div>

            <div class="permit-qc-template-editor-card">
              <div class="permit-qc-editor-card-head">
                <h4>Ø¨Ø§Ù†Ú© Ø¢ÛŒØªÙ…â€ŒÙ‡Ø§ÛŒ Ú©Ù†ØªØ±Ù„ÛŒ</h4>
                <button type="button" class="btn btn-primary" data-pqc-template-action="new-control-item">Ø¢ÛŒØªÙ… Ú©Ù†ØªØ±Ù„ÛŒ Ø¬Ø¯ÛŒØ¯</button>
              </div>
              <div class="permit-qc-template-form-grid permit-qc-control-filters">
                <input id="pqc-control-item-search" class="module-crud-input" placeholder="Ø¬Ø³ØªØ¬ÙˆÛŒ Ø¹Ù†ÙˆØ§Ù† ÛŒØ§ Ú©Ø¯">
                <select id="pqc-control-item-topic-category-filter" class="module-crud-select"><option value="">Ù‡Ù…Ù‡ Ø±Ø³ØªÙ‡â€ŒÙ‡Ø§</option></select>
                <select id="pqc-control-item-topic-filter" class="module-crud-select"><option value="">Ù‡Ù…Ù‡ Ù…ÙˆØ¶ÙˆØ¹â€ŒÙ‡Ø§</option></select>
                <select id="pqc-control-item-type-filter" class="module-crud-select">
                  <option value="">Ù‡Ù…Ù‡ Ù†ÙˆØ¹â€ŒÙ‡Ø§</option>
                  <option value="BOOLEAN">Ø¨Ù„Ù‡/Ø®ÛŒØ±</option>
                  <option value="TEXT">Ù…ØªÙ†</option>
                  <option value="NUMBER">Ø¹Ø¯Ø¯</option>
                  <option value="DATE">ØªØ§Ø±ÛŒØ®</option>
                </select>
                <label class="permit-qc-inline-check"><input id="pqc-control-item-active-only" type="checkbox" checked> ÙÙ‚Ø· ÙØ¹Ø§Ù„â€ŒÙ‡Ø§</label>
              </div>
            </div>

            <div id="pqc-control-item-editor" class="permit-qc-check-drawer permit-qc-side-drawer--right" hidden>
              <div class="permit-qc-check-drawer-backdrop" data-pqc-template-action="cancel-control-item-edit"></div>
              <aside class="permit-qc-check-drawer-panel" role="dialog" aria-modal="true" aria-labelledby="pqc-control-item-editor-title">
                <div class="permit-qc-check-drawer-header">
                  <div>
                    <h3 id="pqc-control-item-editor-title">Ø¢ÛŒØªÙ… Ú©Ù†ØªØ±Ù„ÛŒ Ø¬Ø¯ÛŒØ¯</h3>
                    <p>Ø¨Ø§Ù†Ú© Ø¢ÛŒØªÙ…â€ŒÙ‡Ø§ÛŒ Ú©Ù†ØªØ±Ù„ÛŒ Ø±Ø§ Ù…Ø¯ÛŒØ±ÛŒØª Ú©Ù†ÛŒØ¯Ø› Ø§ØªØµØ§Ù„ Ø¢ÛŒØªÙ… Ø¨Ù‡ Ø§ÛŒØ³ØªÚ¯Ø§Ù‡ Ø§Ø² Ø¬Ø¯ÙˆÙ„ Ø§ÛŒØ³ØªÚ¯Ø§Ù‡â€ŒÙ‡Ø§ Ø§Ù†Ø¬Ø§Ù… Ù…ÛŒâ€ŒØ´ÙˆØ¯.</p>
                  </div>
                  <button type="button" class="btn-archive-icon" data-pqc-template-action="cancel-control-item-edit" aria-label="Ø¨Ø³ØªÙ†">
                    <span class="material-icons-round">close</span>
                  </button>
                </div>
                <div class="permit-qc-check-drawer-section">
                  <input id="pqc-control-item-id" class="module-crud-input permit-qc-advanced-field" type="number" min="1" placeholder="Control Item ID">
                  <div class="permit-qc-template-form-grid">
                    <input id="pqc-control-item-label" class="module-crud-input" placeholder="Ø¹Ù†ÙˆØ§Ù†">
                    <select id="pqc-control-item-topic-category" class="module-crud-select"><option value="">Ø±Ø³ØªÙ‡</option></select>
                    <select id="pqc-control-item-topic" class="module-crud-select"><option value="">Ù…ÙˆØ¶ÙˆØ¹</option></select>
                    <input id="pqc-control-item-description" class="module-crud-input" placeholder="Ø´Ø±Ø­">
                    <select id="pqc-control-item-type" class="module-crud-select">
                      <option value="BOOLEAN">Ø¨Ù„Ù‡/Ø®ÛŒØ±</option>
                      <option value="TEXT">Ù…ØªÙ†</option>
                      <option value="NUMBER">Ø¹Ø¯Ø¯</option>
                      <option value="DATE">ØªØ§Ø±ÛŒØ®</option>
                    </select>
                    <input id="pqc-control-item-sort" class="module-crud-input" type="number" value="0" placeholder="ØªØ±ØªÛŒØ¨">
                    <label class="permit-qc-inline-check"><input id="pqc-control-item-required" type="checkbox" checked> Ø§Ø¬Ø¨Ø§Ø±ÛŒ</label>
                    <label class="permit-qc-inline-check"><input id="pqc-control-item-active" type="checkbox" checked> ÙØ¹Ø§Ù„</label>
                    <input id="pqc-control-item-code" class="module-crud-input permit-qc-advanced-field" placeholder="Code">
                  </div>
                  <div class="module-crud-form-actions">
                    <button type="button" class="btn btn-secondary" data-pqc-template-action="save-control-item">Ø°Ø®ÛŒØ±Ù‡ Ø¢ÛŒØªÙ… Ú©Ø§ØªØ§Ù„ÙˆÚ¯</button>
                    <button type="button" class="btn btn-secondary" data-pqc-template-action="cancel-control-item-edit">Ù„ØºÙˆ</button>
                  </div>
                </div>
              </aside>
            </div>
            <div id="pqc-control-item-list" class="permit-qc-template-list"></div>
          </section>

          <section class="permit-qc-wizard-panel" data-pqc-wizard-panel="rules">
            <div class="permit-qc-settings-subnav" role="tablist" aria-label="ØªÙ†Ø¸ÛŒÙ…Ø§Øª Permit">
              <button type="button" class="permit-qc-settings-subtab" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="template" data-pqc-settings-step="template">TemplateÙ‡Ø§</button>
              <button type="button" class="permit-qc-settings-subtab" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="stations" data-pqc-settings-step="stations">Ø§ÛŒØ³ØªÚ¯Ø§Ù‡â€ŒÙ‡Ø§ÛŒ Ú©Ù†ØªØ±Ù„ÛŒ</button>
              <button type="button" class="permit-qc-settings-subtab" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="documents" data-pqc-settings-step="documents">مدارک QC</button>
              <button type="button" class="permit-qc-settings-subtab permit-qc-advanced-field" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="controls" data-pqc-settings-step="controls">Ø¨Ø§Ù†Ú© Ø¢ÛŒØªÙ…â€ŒÙ‡Ø§</button>
              <button type="button" class="permit-qc-settings-subtab is-active" data-pqc-template-action="switch-wizard-step" data-pqc-template-step="rules" data-pqc-settings-step="rules">Ù‚ÙˆØ§Ù†ÛŒÙ† Ø§Ù†ØªØ³Ø§Ø¨</button>
            </div>
            <div class="permit-qc-template-editor-card">
              <h4>Rule Builder Ø§Ù†ØªØ³Ø§Ø¨ Template</h4>
              <p class="permit-qc-muted-text">Ù‚ÙˆØ§Ù†ÛŒÙ† Ø§Ù†ØªØ³Ø§Ø¨ Ù…Ø´Ø®Øµ Ù…ÛŒâ€ŒÚ©Ù†Ù†Ø¯ Ù‡Ø± Template Ø¯Ø± Ú©Ø¯Ø§Ù… Ù¾Ø±ÙˆÚ˜Ù‡ØŒ Ø¯ÛŒØ³ÛŒÙ¾Ù„ÛŒÙ†ØŒ Ù¾ÛŒÙ…Ø§Ù†Ú©Ø§Ø±ØŒ Ù‚Ø±Ø§Ø±Ø¯Ø§Ø¯ Ùˆ Ù¾Ú©ÛŒØ¬ Ú©Ø§Ø±ÛŒ Ù‚Ø§Ø¨Ù„ Ø§Ø³ØªÙØ§Ø¯Ù‡ Ø§Ø³Øª. Ø±Ø³ØªÙ‡ Ùˆ Ù…ÙˆØ¶ÙˆØ¹ Ø§Ø² Ø®ÙˆØ¯ Template Ù…ÛŒâ€ŒØ¢ÛŒØ¯ Ùˆ Ø¯Ø± Ø§ÛŒÙ† Ø¨Ø®Ø´ Ø¯ÙˆØ¨Ø§Ø±Ù‡ Ø§Ù†ØªØ®Ø§Ø¨ Ù†Ù…ÛŒâ€ŒØ´ÙˆØ¯.</p>
              <p class="permit-qc-muted-text">اگر برای Template انتساب تعریف شود، فقط در محدوده همان انتساب قابل استفاده است. اگر برای محدوده انتخابی انتساب فعالی تعریف نشده باشد، محدوده استفاده از روی فیلدهای خود Template کنترل می‌شود. فیلد خالی در انتساب یعنی «همه» فقط برای همان فیلد.</p>
              <input id="pqc-assignment-id" class="module-crud-input permit-qc-advanced-field" type="number" min="1" placeholder="Rule ID">
              <div class="permit-qc-section-label">Ø´Ø±Ø·â€ŒÙ‡Ø§ÛŒ Ø§Ù†ØªØ³Ø§Ø¨</div>
              <div class="permit-qc-template-form-grid">
                <select id="pqc-assignment-template-id" class="module-crud-select"><option value="">Template</option></select>
                <select id="pqc-assignment-project" class="module-crud-select"><option value="">Ù‡Ù…Ù‡ Ù¾Ø±ÙˆÚ˜Ù‡â€ŒÙ‡Ø§</option></select>
                <select id="pqc-assignment-discipline" class="module-crud-select"><option value="">Ù‡Ù…Ù‡ Ø¯ÛŒØ³ÛŒÙ¾Ù„ÛŒÙ†â€ŒÙ‡Ø§</option></select>
                <select id="pqc-assignment-work-package" class="module-crud-select"><option value="">Work package</option></select>
                <select id="pqc-assignment-contractor-org-id" class="module-crud-select"><option value="">Contractor</option></select>
                <select id="pqc-assignment-contract-id" class="module-crud-select"><option value="">Contract</option></select>
              </div>
              <div class="permit-qc-section-label">Ø§ÙˆÙ„ÙˆÛŒØª Ùˆ ÙˆØ¶Ø¹ÛŒØª</div>
              <div class="permit-qc-template-form-grid">
                <input id="pqc-assignment-priority" class="module-crud-input" type="number" value="100" placeholder="Priority">
                <label class="permit-qc-inline-check"><input id="pqc-assignment-active" type="checkbox" checked> ÙØ¹Ø§Ù„</label>
              </div>
              <div class="module-crud-form-actions">
                <button type="button" class="btn btn-secondary" data-pqc-template-action="preview-rule">Preview Rule</button>
                <button type="button" class="btn btn-primary" data-pqc-template-action="save-assignment">Ø°Ø®ÛŒØ±Ù‡ Ù‚Ø§Ù†ÙˆÙ† Ø§Ù†ØªØ³Ø§Ø¨</button>
              </div>
              <div id="pqc-rule-preview" class="permit-qc-empty"></div>
              <div id="pqc-assignment-list" class="permit-qc-template-list"></div>
            </div>
          </section>
        </main>
      </div>

      ${renderTemplateEditorDrawerHtml()}

      ${renderTopicDrawerHtml()}

      ${renderCheckDrawerShellHtml()}
    </div>
  `;
  root.dataset.pqcTemplatesReady = "1";
}

function boolChecked(id: string): boolean {
  const el = getElement(id);
  return el instanceof HTMLInputElement ? Boolean(el.checked) : false;
}

function setBoolChecked(id: string, value: unknown): void {
  const el = getElement(id);
  if (el instanceof HTMLInputElement) {
    el.checked = Boolean(value);
  }
}

function syncWizardUi(): void {
  if (!TEMPLATE_STATE.advanced && normalize(TEMPLATE_STATE.wizardStep) === "controls") {
    TEMPLATE_STATE.wizardStep = "stations";
  }
  const step = TEMPLATE_STATE.wizardStep || "template";
  const shell = document.querySelector<HTMLElement>(".permit-qc-settings-table-shell");
  if (shell) {
    const normalizedStep = normalize(step);
    shell.classList.toggle("is-template-table-view", normalizedStep === "template");
    shell.classList.toggle("is-permit-settings-view", ["stations", "documents", "controls"].includes(normalizedStep));
    shell.classList.toggle("is-assignment-rules-view", normalizedStep === "rules");
  }
  document.querySelectorAll<HTMLElement>("[data-pqc-wizard-panel]").forEach((panel) => {
    panel.classList.toggle("is-active", normalize(panel.dataset.pqcWizardPanel) === normalize(step));
  });
  document.querySelectorAll<HTMLElement>("[data-pqc-template-step]").forEach((button) => {
    button.classList.toggle("is-active", normalize(button.dataset.pqcTemplateStep) === normalize(step));
  });
  document.querySelectorAll<HTMLElement>("[data-pqc-settings-step]").forEach((button) => {
    button.classList.toggle("is-active", normalize(button.dataset.pqcSettingsStep) === normalize(step));
  });
  document.querySelectorAll<HTMLElement>(".permit-qc-advanced-field").forEach((field) => {
    field.classList.toggle("is-visible", Boolean(TEMPLATE_STATE.advanced));
  });
  document.querySelectorAll<HTMLElement>("[data-pqc-check-drawer-panel]").forEach((panel) => {
    panel.hidden = normalize(panel.dataset.pqcCheckDrawerPanel) !== normalize(TEMPLATE_STATE.checkDrawerMode || "catalog");
  });
  document.querySelectorAll<HTMLElement>("[data-pqc-check-drawer-mode]").forEach((button) => {
    button.classList.toggle("is-active", normalize(button.dataset.pqcCheckDrawerMode) === normalize(TEMPLATE_STATE.checkDrawerMode || "catalog"));
  });
  document.querySelectorAll<HTMLElement>("[data-pqc-topic-mode-panel]").forEach((panel) => {
    panel.hidden = normalize(panel.dataset.pqcTopicModePanel) !== normalize(TEMPLATE_STATE.topicDrawerMode || "category");
  });
  document.querySelectorAll<HTMLElement>("[data-pqc-topic-mode]").forEach((button) => {
    button.classList.toggle("is-active", normalize(button.dataset.pqcTopicMode) === normalize(TEMPLATE_STATE.topicDrawerMode || "category"));
  });
}

function rowStatusBadge(isActive: unknown): string {
  const active = isActive !== false;
  return `<span class="module-crud-status is-${active ? "active" : "inactive"}">${active ? "ÙØ¹Ø§Ù„" : "ØºÛŒØ±ÙØ¹Ø§Ù„"}</span>`;
}

function templateAssignments(templateId: number): Record<string, unknown>[] {
  return TEMPLATE_STATE.assignments.filter((row) => Number(row.template_id || 0) === Number(templateId || 0));
}

function assignmentTemplate(row: Record<string, unknown>): Record<string, unknown> | null {
  return findTemplateRow(Number(row.template_id || 0));
}

function activeAssignmentRows(templateId: number): Record<string, unknown>[] {
  return templateAssignments(templateId).filter((row) => row.is_active !== false);
}

function assignmentCount(templateId: number): number {
  return activeAssignmentRows(templateId).length;
}

function templateTopPriority(templateId: number): number | null {
  const priorities = activeAssignmentRows(templateId)
    .map((row) => Number(row.priority || 0))
    .filter((value) => Number.isFinite(value));
  if (!priorities.length) return null;
  return Math.min(...priorities);
}

function priorityBadge(priority: number | null): string {
  if (priority === null) return `<span class="permit-qc-priority-pill is-muted">-</span>`;
  const level = priority <= 100 ? "is-high" : priority <= 300 ? "is-medium" : "is-low";
  const label = priority <= 100 ? "بالا" : priority <= 300 ? "متوسط" : "پایین";
  return `<span class="permit-qc-priority-pill ${level}">${stateBridge.esc(label)} · ${stateBridge.esc(priority)}</span>`;
}

function formatRuleValue(value: unknown, fallback = "همه"): string {
  const text = String(value ?? "").trim();
  return displayText(text || fallback);
}

function assignmentScopeText(row: Record<string, unknown>): string {
  return [
    `پروژه: ${formatRuleValue(row.project_code)}`,
    TEMPLATE_STATE.advanced ? `دیسیپلین: ${formatRuleValue(row.discipline_code)}` : "",
    `پیمانکار: ${formatRuleValue(row.contractor_org_name || row.contractor_org_code || row.contractor_org_id)}`,
    `قرارداد: ${formatRuleValue(row.contract_number || row.organization_contract_id)}`,
    `پکیج کاری: ${formatRuleValue(row.work_package)}`,
  ]
    .filter(Boolean)
    .join(" | ");
}

function templateScopeSummary(templateId: number): string {
  const rows = activeAssignmentRows(templateId);
  if (!rows.length) return "بدون قانون انتساب";
  const first = rows[0];
  const more = rows.length > 1 ? ` +${rows.length - 1}` : "";
  return `${assignmentScopeText(first)}${more}`;
}

function templateMatchesFilters(row: Record<string, unknown>): boolean {
  const templateId = Number(row.id || 0);
  const assignments = activeAssignmentRows(templateId);
  const search = normalize(TEMPLATE_STATE.templateSearch || inputValue("pqc-template-search"));
  const category = normalize(TEMPLATE_STATE.templateCategoryFilter || inputValue("pqc-template-filter-topic-category"));
  const topic = normalize(TEMPLATE_STATE.templateTopicFilter || inputValue("pqc-template-filter-topic"));
  const project = normalize(TEMPLATE_STATE.templateProjectFilter || inputValue("pqc-template-filter-project"));
  const discipline = normalize(TEMPLATE_STATE.templateDisciplineFilter || inputValue("pqc-template-filter-discipline"));
  const contractor = normalize(TEMPLATE_STATE.templateContractorFilter || inputValue("pqc-template-filter-contractor-org-id"));
  const contract = normalize(TEMPLATE_STATE.templateContractFilter || inputValue("pqc-template-filter-contract-id"));
  const workPackage = normalize(TEMPLATE_STATE.templateWorkPackageFilter || inputValue("pqc-template-filter-work-package"));
  const status = normalize(TEMPLATE_STATE.templateStatusFilter || inputValue("pqc-template-filter-status"));
  const priority = normalize(TEMPLATE_STATE.templatePriorityFilter || inputValue("pqc-template-filter-priority"));
  const rowCategory = normalize(categoryForTopic(TEMPLATE_STATE.topics, row.topic_code));
  if (category && rowCategory !== category) return false;
  if (topic && normalize(row.topic_code) !== topic) return false;
  if (status === "active" && row.is_active === false) return false;
  if (status === "inactive" && row.is_active !== false) return false;
  if (project && !assignments.some((assignment) => normalize(assignment.project_code) === project)) return false;
  if (discipline && !assignments.some((assignment) => normalize(assignment.discipline_code) === discipline)) return false;
  if (contractor && !assignments.some((assignment) => normalize(assignment.contractor_org_id) === contractor)) return false;
  if (contract && !assignments.some((assignment) => normalize(assignment.organization_contract_id) === contract)) return false;
  if (workPackage && !assignments.some((assignment) => normalize(assignment.work_package) === workPackage)) return false;
  const topPriority = templateTopPriority(templateId);
  if (priority === "high" && !(topPriority !== null && topPriority <= 100)) return false;
  if (priority === "medium" && !(topPriority !== null && topPriority > 100 && topPriority <= 300)) return false;
  if (priority === "low" && !(topPriority !== null && topPriority > 300)) return false;
  if (!search) return true;
  const haystack = normalize(
    [
      row.code,
      row.name,
      row.topic_category_code,
      row.topic_category_label,
      row.topic_label,
      row.topic_code,
      templateScopeSummary(templateId),
    ]
      .filter(Boolean)
      .join(" ")
  );
  return haystack.includes(search);
}

function renderTemplateMaster(): void {
  const host = getElement("pqc-template-list");
  if (!(host instanceof HTMLElement)) return;
  const rows = TEMPLATE_STATE.rows.filter(templateMatchesFilters);
  const total = getElement("pqc-template-table-total");
  if (total) total.textContent = `Template: ${rows.length}`;
  host.innerHTML = renderPermitTemplateTable({
    rows,
    topics: TEMPLATE_STATE.topics,
    selectedTemplateId: Number(TEMPLATE_STATE.selectedTemplateId || 0),
    advanced: Boolean(TEMPLATE_STATE.advanced),
    esc: stateBridge.esc,
    asRows,
    topicRowByCode,
    topicCategoryLabel,
    topicLabel,
    templateScopeSummary,
    templateTopPriority,
    priorityBadge,
    assignmentCount,
    rowStatusBadge,
  });
}

function selectedTemplateRow(): Record<string, unknown> | null {
  return findTemplateRow(TEMPLATE_STATE.selectedTemplateId);
}

function renderSelectedTemplateSummary(): void {
  const template = selectedTemplateRow();
  const disciplinePart = TEMPLATE_STATE.advanced ? ` | Ø¯ÛŒØ³ÛŒÙ¾Ù„ÛŒÙ†: ${template?.discipline_code || "Ù‡Ù…Ù‡"}` : "";
  const categoryPart = template?.topic_code
    ? ` | Ø±Ø³ØªÙ‡: ${topicCategoryLabel(topicRowByCode(TEMPLATE_STATE.topics, template.topic_code))}`
    : " | Ø±Ø³ØªÙ‡: Ù‡Ù…Ù‡";
  const text = template
    ? `Template Ø§Ù†ØªØ®Ø§Ø¨â€ŒØ´Ø¯Ù‡: ${templateLabel(template)}${disciplinePart}${categoryPart} | Ù…ÙˆØ¶ÙˆØ¹: ${template.topic_label || template.topic_code || "Ù‡Ù…Ù‡"}`
    : "Ø§Ø¨ØªØ¯Ø§ ÛŒÚ© Template Ø§Ø² Ø¬Ø¯ÙˆÙ„ Ø§Ù†ØªØ®Ø§Ø¨ Ú©Ù†ÛŒØ¯.";
  ["pqc-selected-template-summary", "pqc-station-template-summary"].forEach((id) => {
    const host = getElement(id);
    if (host) host.textContent = text;
  });
}

function setSideDrawerOpen(id: string, open: boolean): void {
  const drawer = getElement(id);
  if (!(drawer instanceof HTMLElement)) return;
  if (open) {
    drawer.hidden = false;
    window.requestAnimationFrame(() => drawer.classList.add("is-open"));
  } else {
    drawer.classList.remove("is-open");
    window.setTimeout(() => {
      if (!drawer.classList.contains("is-open")) drawer.hidden = true;
    }, 180);
  }
  syncWizardUi();
}

function setTemplateDrawerOpen(open: boolean): void {
  const title = getElement("pqc-template-editor-drawer-title");
  if (title) title.textContent = inputValue("pqc-template-id") ? "ÙˆÛŒØ±Ø§ÛŒØ´ Ù…Ø´Ø®ØµØ§Øª Template" : "ØªØ¹Ø±ÛŒÙ Ø§Ù„Ú¯ÙˆÛŒ Ø¬Ø¯ÛŒØ¯";
  setSideDrawerOpen("pqc-template-editor-drawer", open);
}

function setTopicDrawerOpen(open: boolean): void {
  const title = getElement("pqc-topic-drawer-title");
  if (title) {
    if (TEMPLATE_STATE.topicDrawerMode === "topic") {
      title.textContent = inputValue("pqc-topic-id") ? "ÙˆÛŒØ±Ø§ÛŒØ´ Ù…ÙˆØ¶ÙˆØ¹ Ù¾Ø±Ù…ÛŒØª" : "ØªØ¹Ø±ÛŒÙ Ù…ÙˆØ¶ÙˆØ¹ Ø¬Ø¯ÛŒØ¯";
    } else {
      title.textContent = "ØªØ¹Ø±ÛŒÙ Ø±Ø³ØªÙ‡ Ø¬Ø¯ÛŒØ¯";
    }
  }
  setSideDrawerOpen("pqc-topic-drawer", open);
}

function setStationEditorOpen(open: boolean): void {
  TEMPLATE_STATE.stationEditorOpen = open;
  const title = getElement("pqc-station-editor-title");
  if (title) title.textContent = "Ø§ÛŒØ³ØªÚ¯Ø§Ù‡â€ŒÙ‡Ø§ÛŒ Template";
  if (open) renderStationManagerDrawer();
  setSideDrawerOpen("pqc-station-editor", open);
}

function syncStationHoldPointControls(): void {
  const hold = getElement("pqc-station-hold-point") as HTMLInputElement | null;
  const required = getElement("pqc-station-required") as HTMLInputElement | null;
  const note = getElement("pqc-station-hold-note") as HTMLTextAreaElement | null;
  const isHoldPoint = Boolean(hold?.checked);
  if (required) {
    if (isHoldPoint) required.checked = true;
    required.disabled = isHoldPoint;
  }
  if (note) {
    note.hidden = !isHoldPoint;
  }
}

function clearStationForm(): void {
  const templateId = TEMPLATE_STATE.selectedTemplateId || Number(inputValue("pqc-template-id") || 0);
  setInputValue("pqc-station-id", "");
  setInputValue("pqc-station-template-id", templateId || "");
  setInputValue("pqc-station-key", "");
  setInputValue("pqc-station-label", "");
  setInputValue("pqc-station-org-id", "");
  const stationCount = asRows(selectedTemplateRow()?.stations).length;
  setInputValue("pqc-station-sort", stationCount + 1);
  setBoolChecked("pqc-station-required", true);
  setBoolChecked("pqc-station-hold-point", false);
  setInputValue("pqc-station-hold-note", "");
  setBoolChecked("pqc-station-active", true);
  clearStationCheckForm(null);
  clearStationDocumentForm(null);
  syncStationHoldPointControls();
}

function setControlItemEditorOpen(open: boolean): void {
  TEMPLATE_STATE.controlItemEditorOpen = open;
  const title = getElement("pqc-control-item-editor-title");
  if (title) title.textContent = inputValue("pqc-control-item-id") ? "ÙˆÛŒØ±Ø§ÛŒØ´ Ø¢ÛŒØªÙ… Ú©Ù†ØªØ±Ù„ÛŒ" : "Ø¢ÛŒØªÙ… Ú©Ù†ØªØ±Ù„ÛŒ Ø¬Ø¯ÛŒØ¯";
  setSideDrawerOpen("pqc-control-item-editor", open);
}

function clearControlItemForm(): void {
  setInputValue("pqc-control-item-id", "");
  setInputValue("pqc-control-item-code", "");
  setInputValue("pqc-control-item-label", "");
  setInputValue("pqc-control-item-description", "");
  const topic = selectedTemplateRow()?.topic_code || "";
  setInputValue("pqc-control-item-topic-category", categoryForTopic(TEMPLATE_STATE.topics, topic));
  setInputValue("pqc-control-item-topic", topic);
  setInputValue("pqc-control-item-type", "BOOLEAN");
  setInputValue("pqc-control-item-sort", TEMPLATE_STATE.controlItems.length + 1);
  setBoolChecked("pqc-control-item-required", true);
  setBoolChecked("pqc-control-item-active", true);
}

function generatedStationKey(label: string): string {
  const template = selectedTemplateRow();
  const seed = Date.now().toString(36).toUpperCase().replace(/[^A-Z0-9]+/g, "").slice(-5);
  const base = `${codeToken(template?.topic_code || template?.code || "ST", "ST", 6)}_${codeToken(label, "STAGE", 8)}_${seed}`;
  const existing = new Set(asRows(template?.stations).map((station) => upper(station.station_key)));
  if (!existing.has(base)) return base;
  for (let index = 2; index < 100; index += 1) {
    const candidate = `${base}_${index}`;
    if (!existing.has(candidate)) return candidate;
  }
  return `${base}_${Math.floor(Math.random() * 1000)}`;
}

function generatedCatalogControlItemCode(label: string): string {
  const topic = inputValue("pqc-control-item-topic") || "CTRL";
  const seed = Date.now().toString(36).toUpperCase().replace(/[^A-Z0-9]+/g, "").slice(-5);
  const base = `${codeToken(topic, "CTRL", 6)}_${codeToken(label, "ITEM", 10)}_${seed}`;
  const existing = new Set(TEMPLATE_STATE.controlItems.map((item) => upper(item.code)));
  if (!existing.has(base)) return base;
  for (let index = 2; index < 100; index += 1) {
    const candidate = `${base}_${index}`;
    if (!existing.has(candidate)) return candidate;
  }
  return `${base}_${Math.floor(Math.random() * 1000)}`;
}

function renderStationList(): void {
  const host = getElement("pqc-station-list");
  if (!(host instanceof HTMLElement)) return;
  const templateFilter = Number(TEMPLATE_STATE.stationTemplateFilter || inputValue("pqc-station-template-filter") || 0);
  const search = normalize(TEMPLATE_STATE.stationSearch || inputValue("pqc-station-search"));
  const status = normalize(TEMPLATE_STATE.stationStatusFilter || inputValue("pqc-station-status-filter"));
  const stationRows = TEMPLATE_STATE.rows
    .filter((template) => !templateFilter || Number(template.id || 0) === templateFilter)
    .flatMap((template) =>
      asRows(template.stations).map((station) => ({
        ...station,
        template_id: template.id,
        template_name: template.name,
        template_code: template.code,
        template_topic_code: template.topic_code,
      }))
    )
    .filter((station) => {
      if (status === "active" && station.is_active === false) return false;
      if (status === "inactive" && station.is_active !== false) return false;
      if (!search) return true;
      const haystack = normalize([station.station_key, station.station_label, station.template_name, station.topic_code].filter(Boolean).join(" "));
      return haystack.includes(search);
    })
    .sort((a, b) => {
      const templateCompare = String(a.template_name || "").localeCompare(String(b.template_name || ""));
      if (templateCompare) return templateCompare;
      return Number(a.sort_order || 0) - Number(b.sort_order || 0);
    });
  host.innerHTML = renderPermitStationTable({
    rows: stationRows,
    advanced: Boolean(TEMPLATE_STATE.advanced),
    esc: stateBridge.esc,
    asRows,
    rowStatusBadge,
  });
}

function renderTemplateSettingsViews(): void {
  renderTemplateMaster();
  renderSelectedTemplateSummary();
  renderStationList();
  renderControlItemList();
  renderDocumentCatalogList();
  renderAssignmentList();
  renderTemplateDrawerAssignmentList();
  renderTemplateAssignmentTopicBadge();
  renderTopicCategoryList();
  if (TEMPLATE_STATE.stationEditorOpen) renderStationManagerDrawer();
}

function clearTemplateForm(): void {
  [
    "pqc-template-id",
    "pqc-template-code",
    "pqc-template-name",
    "pqc-template-description",
    "pqc-template-project",
    "pqc-template-topic-category",
    "pqc-template-discipline",
    "pqc-template-topic",
    "pqc-topic-category-code",
    "pqc-topic-category-label",
    "pqc-station-template-id",
    "pqc-check-template-id",
    "pqc-assignment-template-id",
    "pqc-template-assignment-id",
    "pqc-template-assignment-project",
    "pqc-template-assignment-discipline",
    "pqc-template-assignment-contractor-org-id",
    "pqc-template-assignment-contract-id",
    "pqc-template-assignment-work-package",
  ].forEach((id) => setInputValue(id, ""));
  setInputValue("pqc-topic-category-code", "GENERAL");
  setInputValue("pqc-topic-category-label", "Ø¹Ù…ÙˆÙ…ÛŒ");
  setBoolChecked("pqc-template-active", true);
  setBoolChecked("pqc-template-default", false);
  TEMPLATE_STATE.selectedTemplateId = 0;
  TEMPLATE_STATE.selectedStationId = 0;
  TEMPLATE_STATE.stationEditorOpen = false;
  TEMPLATE_STATE.controlItemEditorOpen = false;
  setStationEditorOpen(false);
  setControlItemEditorOpen(false);
  clearTemplateAssignmentForm();
}

function clearTopicForm(): void {
  setInputValue("pqc-topic-id", "");
  setInputValue("pqc-topic-category-code", "");
  setInputValue("pqc-topic-category-label", "");
  setInputValue("pqc-topic-category-select", "");
  setInputValue("pqc-topic-code", "");
  setInputValue("pqc-topic-label", "");
  setInputValue("pqc-topic-description", "");
  setInputValue("pqc-topic-sort", TEMPLATE_STATE.topics.length + 1);
  setBoolChecked("pqc-topic-active", true);
}

function clearTopicCategoryForm(): void {
  setInputValue("pqc-topic-category-title", "");
  setInputValue("pqc-topic-category-code-only", "");
  setBoolChecked("pqc-topic-category-active", true);
}

function clearTemplateAssignmentForm(prefix = "pqc-template-assignment"): void {
  [
    `${prefix}-id`,
    `${prefix}-project`,
    `${prefix}-discipline`,
    `${prefix}-contractor-org-id`,
    `${prefix}-contract-id`,
    `${prefix}-work-package`,
  ].forEach((id) => setInputValue(id, ""));
  setInputValue(`${prefix}-priority`, "100");
  setBoolChecked(`${prefix}-active`, true);
  const preview = getElement(`${prefix}-preview`);
  if (preview) {
    preview.className = "permit-qc-empty";
    preview.textContent = "";
  }
}

function setAssignmentFields(prefix: string, row: Record<string, unknown>): void {
  setInputValue(`${prefix}-id`, row.id || "");
  setInputValue(`${prefix}-project`, row.project_code || "");
  setInputValue(`${prefix}-discipline`, row.discipline_code || "");
  setInputValue(`${prefix}-work-package`, row.work_package || "");
  setInputValue(`${prefix}-contractor-org-id`, row.contractor_org_id || "");
  setInputValue(`${prefix}-contract-id`, row.organization_contract_id || "");
  setInputValue(`${prefix}-priority`, row.priority || 100);
  setBoolChecked(`${prefix}-active`, Boolean(row.is_active));
}

function renderTemplateAssignmentTopicBadge(): void {
  const host = getElement("pqc-template-assignment-topic-badge");
  if (!(host instanceof HTMLElement)) return;
  const template = selectedTemplateRow();
  const topic = topicRowByCode(TEMPLATE_STATE.topics, template?.topic_code);
  host.innerHTML = template
    ? `
      <div><span>رسته Template</span><strong>${escDisplay(topicCategoryLabel(topic))}</strong></div>
      <div><span>موضوع Template</span><strong>${escDisplay((topic ? topicLabel(topic) : "") || template.topic_code, "-")}</strong></div>
    `
    : `<span>ابتدا یک Template انتخاب یا ذخیره کنید.</span>`;
}

function renderTemplateDrawerAssignmentList(): void {
  const host = getElement("pqc-template-drawer-assignment-list");
  if (!(host instanceof HTMLElement)) return;
  const templateId = Number(TEMPLATE_STATE.selectedTemplateId || inputValue("pqc-template-id") || 0);
  if (templateId <= 0) {
    host.innerHTML = `<div class="permit-qc-empty">بعد از ذخیره Template می‌توانید محدوده کاربرد آن را تعریف کنید.</div>`;
    return;
  }
  const rows = TEMPLATE_STATE.assignments.filter((row) => Number(row.template_id || 0) === templateId);
  if (!rows.length) {
    host.innerHTML = `<div class="permit-qc-empty">برای این Template هنوز انتسابی تعریف نشده است.</div>`;
    return;
  }
  host.innerHTML = rows
    .map((row) => {
      const id = Number(row.id || 0);
      return `
        <div class="permit-qc-template-card">
          <div class="permit-qc-template-head">
            <strong>${escDisplay(row.project_code, "همه پروژه‌ها")}</strong>
            <button type="button" class="btn-archive-icon" data-pqc-template-assignment-select="${id}">ویرایش</button>
          </div>
          <div class="permit-qc-template-meta">
            ${TEMPLATE_STATE.advanced ? `<span>Rule ID: ${stateBridge.esc(id || "-")}</span>` : ""}
            <span>دیسیپلین: ${escDisplay(row.discipline_code, "همه")}</span>
            <span>پیمانکار: ${escDisplay(row.contractor_org_name, "همه")}</span>
            <span>قرارداد: ${escDisplay(row.contract_number, "همه")}</span>
            <span>پکیج کاری: ${escDisplay(row.work_package, "همه")}</span>
            <span>اولویت: ${stateBridge.esc(row.priority ?? 0)}</span>
            <span>${row.is_active ? "فعال" : "غیرفعال"}</span>
          </div>
        </div>
      `;
    })
    .join("");
}

function findTemplateRow(templateId: number): Record<string, unknown> | null {
  if (templateId <= 0) return null;
  const row = TEMPLATE_STATE.rows.find((item) => Number(item.id || 0) === templateId);
  return row || null;
}

function findStationRow(templateId: number, stationId: number): Record<string, unknown> | null {
  if (templateId <= 0 || stationId <= 0) return null;
  const templateRow = findTemplateRow(templateId);
  if (!templateRow) return null;
  const stations = asRows(templateRow.stations);
  const station = stations.find((item) => Number(item.id || 0) === stationId);
  return station || null;
}

function findCheckRow(templateId: number, stationId: number, checkId: number): Record<string, unknown> | null {
  const station = findStationRow(templateId, stationId);
  if (!station || checkId <= 0) return null;
  const row = asRows(station.checks).find((item) => Number(item.id || 0) === checkId);
  return row || null;
}

function findStationDocumentRow(templateId: number, stationId: number, documentId: number): Record<string, unknown> | null {
  const station = findStationRow(templateId, stationId);
  if (!station || documentId <= 0) return null;
  const documents = asRows(station.required_documents || station.documents);
  return documents.find((item) => Number(item.id || 0) === documentId) || null;
}

function findControlItemRow(itemId: number): Record<string, unknown> | null {
  if (itemId <= 0) return null;
  return TEMPLATE_STATE.controlItems.find((item) => Number(item.id || 0) === itemId) || null;
}

function selectedCheckDrawerStation(): Record<string, unknown> | null {
  return findStationRow(TEMPLATE_STATE.checkDrawerTemplateId, TEMPLATE_STATE.checkDrawerStationId);
}

function nextStationCheckSort(station: Record<string, unknown> | null): number {
  const checks = asRows(station?.checks);
  const maxSort = checks.reduce((max, check) => Math.max(max, Number(check.sort_order || 0)), 0);
  return maxSort + 1;
}

function nextStationDocumentSort(station: Record<string, unknown> | null): number {
  const documents = asRows(station?.required_documents || station?.documents);
  const maxSort = documents.reduce((max, document) => Math.max(max, Number(document.sort_order || 0)), 0);
  return maxSort + 1;
}

function stationHasControlItem(station: Record<string, unknown> | null, item: Record<string, unknown> | null): boolean {
  if (!station || !item) return false;
  const itemId = Number(item.id || 0);
  const itemCode = normalize(item.code);
  return asRows(station.checks).some((check) => {
    if (!check.is_active) return false;
    if (itemId > 0 && Number(check.control_item_id || 0) === itemId) return true;
    return Boolean(itemCode && normalize(check.check_code) === itemCode);
  });
}

function generatedControlItemCode(station: Record<string, unknown> | null, label: string): string {
  const template = findTemplateRow(TEMPLATE_STATE.checkDrawerTemplateId);
  const topic = inputValue("pqc-check-drawer-quick-topic") || station?.topic_code || template?.topic_code || "CTRL";
  const stationKey = station?.station_key || "ST";
  const labelPart = label ? codeToken(label, "ITEM", 5) : "ITEM";
  const seed = Date.now().toString(36).toUpperCase().replace(/[^A-Z0-9]+/g, "").slice(-5);
  const base = `${codeToken(topic, "CTRL", 6)}_${codeToken(stationKey, "ST", 5)}_${labelPart}_${seed}`;
  const existing = new Set(TEMPLATE_STATE.controlItems.map((item) => upper(item.code)));
  if (!existing.has(base)) return base;
  for (let index = 2; index < 100; index += 1) {
    const candidate = `${base}_${index}`;
    if (!existing.has(candidate)) return candidate;
  }
  return `${base}_${Math.floor(Math.random() * 1000)}`;
}

function selectedStationForChecks(): Record<string, unknown> | null {
  return findStationRow(TEMPLATE_STATE.selectedTemplateId, TEMPLATE_STATE.selectedStationId);
}

function generatedStationCheckCode(station: Record<string, unknown> | null, label: string): string {
  const template = selectedTemplateRow();
  const stationKey = station?.station_key || template?.code || "ST";
  const seed = Date.now().toString(36).toUpperCase().replace(/[^A-Z0-9]+/g, "").slice(-5);
  const base = `${codeToken(stationKey, "ST", 6)}_${codeToken(label, "CHECK", 10)}_${seed}`;
  const existing = new Set(asRows(station?.checks).map((check) => upper(check.check_code)));
  if (!existing.has(base)) return base;
  for (let index = 2; index < 100; index += 1) {
    const candidate = `${base}_${index}`;
    if (!existing.has(candidate)) return candidate;
  }
  return `${base}_${Math.floor(Math.random() * 1000)}`;
}

function stationHasCheckDuplicate(
  station: Record<string, unknown> | null,
  label: string,
  code: string,
  editingId = 0
): boolean {
  if (!station) return false;
  const wantedLabel = normalize(label);
  const wantedCode = upper(code);
  return asRows(station.checks).some((check) => {
    if (Number(check.id || 0) === Number(editingId || 0)) return false;
    const checkCode = upper(check.check_code);
    const checkLabel = normalize(check.check_label);
    if (wantedCode && checkCode === wantedCode) return true;
    return Boolean(wantedLabel && checkLabel === wantedLabel);
  });
}

function clearStationCheckForm(stationArg?: Record<string, unknown> | null): void {
  const station = stationArg || selectedStationForChecks();
  setInputValue("pqc-check-id", "");
  setInputValue("pqc-check-template-id", TEMPLATE_STATE.selectedTemplateId || "");
  setInputValue("pqc-check-station-id", station?.id || "");
  setInputValue("pqc-check-control-item-id", "");
  setInputValue("pqc-check-code", "");
  setInputValue("pqc-check-label", "");
  setInputValue("pqc-check-type", "BOOLEAN");
  setInputValue("pqc-check-sort", station ? nextStationCheckSort(station) : 1);
  setBoolChecked("pqc-check-required", true);
  setBoolChecked("pqc-check-active", true);
}

function fillStationCheckForm(templateId: number, stationId: number, checkId: number): void {
  const check = findCheckRow(templateId, stationId, checkId);
  if (!check) return;
  TEMPLATE_STATE.selectedTemplateId = templateId;
  TEMPLATE_STATE.selectedStationId = stationId;
  setInputValue("pqc-check-id", check.id || "");
  setInputValue("pqc-check-template-id", templateId || "");
  setInputValue("pqc-check-station-id", stationId || "");
  setInputValue("pqc-check-control-item-id", "");
  setInputValue("pqc-check-code", check.check_code || "");
  setInputValue("pqc-check-label", check.check_label || "");
  setInputValue("pqc-check-type", check.check_type || "BOOLEAN");
  setInputValue("pqc-check-sort", check.sort_order || 0);
  setBoolChecked("pqc-check-required", Boolean(check.is_required));
  setBoolChecked("pqc-check-active", check.is_active !== false);
}

function clearStationDocumentForm(stationArg?: Record<string, unknown> | null): void {
  const station = stationArg || selectedStationForChecks();
  setInputValue("pqc-station-document-id", "");
  setInputValue("pqc-station-document-station-id", station?.id || "");
  setInputValue("pqc-station-document-catalog", "");
  setInputValue("pqc-station-document-code", "");
  setInputValue("pqc-station-document-label", "");
  setInputValue("pqc-station-document-sort", station ? nextStationDocumentSort(station) : 1);
  setBoolChecked("pqc-station-document-required", true);
  setBoolChecked("pqc-station-document-active", true);
}

function fillStationDocumentForm(templateId: number, stationId: number, documentId: number): void {
  const documentRow = findStationDocumentRow(templateId, stationId, documentId);
  if (!documentRow) return;
  TEMPLATE_STATE.selectedTemplateId = templateId;
  TEMPLATE_STATE.selectedStationId = stationId;
  setInputValue("pqc-station-document-id", documentRow.id || "");
  setInputValue("pqc-station-document-station-id", stationId || "");
  setInputValue("pqc-station-document-catalog", documentRow.document_code || "");
  setInputValue("pqc-station-document-code", documentRow.document_code || "");
  setInputValue("pqc-station-document-label", documentRow.document_label || "");
  setInputValue("pqc-station-document-sort", documentRow.sort_order || 0);
  setBoolChecked("pqc-station-document-required", documentRow.is_required !== false);
  setBoolChecked("pqc-station-document-active", documentRow.is_active !== false);
}

function renderStationManagerDrawer(): void {
  const summaryHost = getElement("pqc-station-drawer-template-summary");
  const stationHost = getElement("pqc-station-drawer-list");
  const checkHost = getElement("pqc-station-check-list");
  const checkSummary = getElement("pqc-station-check-summary");
  const documentHost = getElement("pqc-station-document-list");
  const documentSummary = getElement("pqc-station-document-summary");
  const template = selectedTemplateRow();
  if (!template) {
    if (summaryHost) summaryHost.textContent = "ابتدا یک Template از جدول انتخاب کنید.";
    if (stationHost instanceof HTMLElement) stationHost.innerHTML = `<div class="permit-qc-empty">Template انتخاب نشده است.</div>`;
    if (checkHost instanceof HTMLElement) checkHost.innerHTML = "";
    if (documentHost instanceof HTMLElement) documentHost.innerHTML = "";
    return;
  }

  const templateId = Number(template.id || 0);
  const topic = topicRowByCode(TEMPLATE_STATE.topics, template.topic_code);
  if (summaryHost) {
    summaryHost.textContent = stationManagerTemplateSummary({
      templateLabel: templateLabel(template),
      categoryLabel: topicCategoryLabel(topic),
      topicLabel: (topic ? topicLabel(topic) : String(template.topic_code || "").trim()) || "همه",
    });
  }

  const stations = asRows(template.stations).sort((a, b) => Number(a.sort_order || 0) - Number(b.sort_order || 0));
  const hasSelected = stations.some((station) => Number(station.id || 0) === Number(TEMPLATE_STATE.selectedStationId || 0));
  if (!hasSelected) {
    TEMPLATE_STATE.selectedStationId = Number(stations[0]?.id || 0);
  }
  const selectedStation = selectedStationForChecks();

  if (stationHost instanceof HTMLElement) {
    stationHost.innerHTML = renderStationManagerStationTable({
      templateId,
      stations,
      selectedStationId: Number(TEMPLATE_STATE.selectedStationId || 0),
      advanced: Boolean(TEMPLATE_STATE.advanced),
      esc: stateBridge.esc,
      asRows,
      rowStatusBadge,
    });
  }

  if (checkSummary) {
    checkSummary.textContent = stationManagerCheckSummary(selectedStation);
  }
  if (documentSummary) {
    documentSummary.textContent = selectedStation
      ? `${selectedStation.station_label || selectedStation.station_key || "ایستگاه"} | مدارک QC فقط زیر همین ایستگاه ذخیره می‌شوند.`
      : "ابتدا یک ایستگاه از جدول بالا انتخاب کنید.";
  }
  if (!(checkHost instanceof HTMLElement)) return;
  if (!selectedStation) {
    checkHost.innerHTML = renderStationManagerCheckTable({
      templateId,
      station: null,
      checks: [],
      advanced: Boolean(TEMPLATE_STATE.advanced),
      esc: stateBridge.esc,
      checkTypeLabel,
      rowStatusBadge,
    });
    if (documentHost instanceof HTMLElement) {
      documentHost.innerHTML = renderStationManagerDocumentTable({
        templateId,
        station: null,
        documents: [],
        advanced: Boolean(TEMPLATE_STATE.advanced),
        esc: stateBridge.esc,
        rowStatusBadge,
      });
    }
    clearStationCheckForm(null);
    clearStationDocumentForm(null);
    return;
  }

  const checks = asRows(selectedStation.checks).sort((a, b) => Number(a.sort_order || 0) - Number(b.sort_order || 0));
  const documents = asRows(selectedStation.required_documents || selectedStation.documents).sort(
    (a, b) => Number(a.sort_order || 0) - Number(b.sort_order || 0)
  );
  checkHost.innerHTML = renderStationManagerCheckTable({
    templateId,
    station: selectedStation,
    checks,
    advanced: Boolean(TEMPLATE_STATE.advanced),
    esc: stateBridge.esc,
    checkTypeLabel,
    rowStatusBadge,
  });
  if (documentHost instanceof HTMLElement) {
    documentHost.innerHTML = renderStationManagerDocumentTable({
      templateId,
      station: selectedStation,
      documents,
      advanced: Boolean(TEMPLATE_STATE.advanced),
      esc: stateBridge.esc,
      rowStatusBadge,
    });
  }
  if (!inputValue("pqc-check-station-id")) clearStationCheckForm(selectedStation);
  if (!inputValue("pqc-station-document-station-id")) clearStationDocumentForm(selectedStation);
  highlightLastAddedCheck();
}

function highlightLastAddedCheck(): void {
  const key = TEMPLATE_STATE.lastAddedCheckKey;
  if (!key) return;
  window.requestAnimationFrame(() => {
    document.querySelectorAll<HTMLElement>("[data-pqc-template-check-key]").forEach((node) => {
      if (node.getAttribute("data-pqc-template-check-key") !== key) return;
      node.classList.add("is-new");
      window.setTimeout(() => node.classList.remove("is-new"), 1800);
    });
    window.setTimeout(() => {
      if (TEMPLATE_STATE.lastAddedCheckKey === key) TEMPLATE_STATE.lastAddedCheckKey = "";
    }, 1900);
  });
}

function closeCheckDrawer(): void {
  const drawer = getElement("pqc-check-drawer");
  if (!(drawer instanceof HTMLElement)) return;
  drawer.classList.remove("is-open");
  drawer.hidden = true;
  TEMPLATE_STATE.checkDrawerControlItemId = 0;
}

function renderCheckDrawerCatalog(): void {
  const host = getElement("pqc-check-drawer-catalog");
  const selection = getElement("pqc-check-drawer-selection");
  const addButton = getElement("pqc-check-drawer-add-selected");
  if (!(host instanceof HTMLElement)) return;
  const station = selectedCheckDrawerStation();
  const search = normalize(inputValue("pqc-check-drawer-search"));
  const category = normalize(inputValue("pqc-check-drawer-topic-category-filter"));
  const topic = normalize(inputValue("pqc-check-drawer-topic-filter"));
  const type = upper(inputValue("pqc-check-drawer-type-filter"));
  const rows = TEMPLATE_STATE.controlItems
    .filter((item) => item.is_active !== false)
    .filter((item) => !category || normalize(categoryForTopic(TEMPLATE_STATE.topics, item.topic_code)) === category)
    .filter((item) => !topic || normalize(item.topic_code) === topic)
    .filter((item) => !type || upper(item.check_type) === type)
    .filter((item) => {
      if (!search) return true;
      const haystack = normalize([item.code, item.label, item.description, item.topic_code].filter(Boolean).join(" "));
      return haystack.includes(search);
    });
  host.innerHTML = renderCheckDrawerCatalogList({
    stationAvailable: Boolean(station),
    rows: rows.map((item) => {
      const itemId = Number(item.id || 0);
      return {
        item,
        duplicate: stationHasControlItem(station, item),
        selected: Number(TEMPLATE_STATE.checkDrawerControlItemId || 0) === itemId,
      };
    }),
    topics: TEMPLATE_STATE.topics,
    esc: stateBridge.esc,
    topicRowByCode,
    topicCategoryLabel,
    checkTypeLabel,
  });

  const selectedItem = findControlItemRow(Number(TEMPLATE_STATE.checkDrawerControlItemId || 0));
  const isDuplicate = stationHasControlItem(station, selectedItem);
  if (selection instanceof HTMLElement) {
    selection.innerHTML = renderCheckDrawerSelection({
      selectedItem,
      isDuplicate,
      esc: stateBridge.esc,
    });
    selection.classList.toggle("is-warning", Boolean(isDuplicate));
  }
  if (addButton instanceof HTMLButtonElement) {
    addButton.disabled = !selectedItem || isDuplicate || !station;
  }
}

function renderCheckDrawer(): void {
  const drawer = getElement("pqc-check-drawer");
  if (!(drawer instanceof HTMLElement) || drawer.hidden) return;
  const template = findTemplateRow(TEMPLATE_STATE.checkDrawerTemplateId);
  const station = selectedCheckDrawerStation();
  const title = getElement("pqc-check-drawer-title");
  const subtitle = getElement("pqc-check-drawer-subtitle");
  if (title) {
    title.textContent = renderCheckDrawerTitle(station);
  }
  if (subtitle) {
    const count = asRows(station?.checks).filter((check) => check.is_active !== false).length;
    subtitle.textContent = renderCheckDrawerSubtitle({ template, activeCheckCount: count });
  }
  renderCheckDrawerCatalog();
  syncWizardUi();
}

function openCheckDrawer(templateId: number, stationId: number): void {
  const drawer = getElement("pqc-check-drawer");
  const station = findStationRow(templateId, stationId);
  if (!(drawer instanceof HTMLElement) || !station) return;
  fillTemplateForm(templateId);
  fillStationForm(templateId, stationId);
  TEMPLATE_STATE.wizardStep = "stations";
  TEMPLATE_STATE.checkDrawerMode = "catalog";
  TEMPLATE_STATE.checkDrawerTemplateId = templateId;
  TEMPLATE_STATE.checkDrawerStationId = stationId;
  TEMPLATE_STATE.checkDrawerControlItemId = 0;
  const template = findTemplateRow(templateId);
  setInputValue("pqc-check-drawer-search", "");
  const drawerTopic = station.topic_code || template?.topic_code || "";
  setInputValue("pqc-check-drawer-topic-category-filter", categoryForTopic(TEMPLATE_STATE.topics, drawerTopic));
  setInputValue("pqc-check-drawer-topic-filter", drawerTopic);
  setInputValue("pqc-check-drawer-type-filter", "");
  setInputValue("pqc-check-drawer-quick-label", "");
  setInputValue("pqc-check-drawer-quick-type", "BOOLEAN");
  setInputValue("pqc-check-drawer-quick-topic-category", categoryForTopic(TEMPLATE_STATE.topics, drawerTopic));
  setInputValue("pqc-check-drawer-quick-topic", drawerTopic);
  setInputValue("pqc-check-drawer-quick-code", "");
  setBoolChecked("pqc-check-drawer-quick-required", true);
  drawer.hidden = false;
  window.requestAnimationFrame(() => drawer.classList.add("is-open"));
  renderCheckDrawer();
}

function fillTemplateForm(templateId: number): void {
  const row = findTemplateRow(templateId);
  if (!row) return;
  TEMPLATE_STATE.selectedTemplateId = templateId;
  setInputValue("pqc-template-id", row.id || "");
  setInputValue("pqc-template-code", row.code || "");
  setInputValue("pqc-template-name", row.name || "");
  setInputValue("pqc-template-description", row.description || "");
  setInputValue("pqc-template-project", row.project_code || "");
  setInputValue("pqc-template-discipline", row.discipline_code || "");
  setInputValue("pqc-template-topic-category", categoryForTopic(TEMPLATE_STATE.topics, row.topic_code));
  setInputValue("pqc-template-topic", row.topic_code || "");
  setBoolChecked("pqc-template-active", Boolean(row.is_active));
  setBoolChecked("pqc-template-default", Boolean(row.is_default));
  setInputValue("pqc-station-template-id", row.id || "");
  setInputValue("pqc-check-template-id", row.id || "");
  setInputValue("pqc-assignment-template-id", row.id || "");
  clearTemplateAssignmentForm();
  renderTemplateAssignmentTopicBadge();
  renderTemplateDrawerAssignmentList();
}

function fillStationForm(templateId: number, stationId: number): void {
  const row = findStationRow(templateId, stationId);
  if (!row) return;
  TEMPLATE_STATE.selectedTemplateId = templateId;
  TEMPLATE_STATE.selectedStationId = stationId;
  setInputValue("pqc-station-id", row.id || "");
  setInputValue("pqc-station-template-id", templateId || "");
  setInputValue("pqc-station-key", row.station_key || "");
  setInputValue("pqc-station-label", row.station_label || "");
  setInputValue("pqc-station-org-id", row.organization_id || "");
  setInputValue("pqc-station-sort", row.sort_order || 0);
  setBoolChecked("pqc-station-required", Boolean(row.is_required));
  setBoolChecked("pqc-station-hold-point", Boolean(row.is_hold_point));
  setInputValue("pqc-station-hold-note", row.hold_point_note || "");
  setBoolChecked("pqc-station-active", Boolean(row.is_active));
  syncStationHoldPointControls();
  setInputValue("pqc-check-template-id", templateId || "");
  setInputValue("pqc-check-station-id", stationId || "");
  clearStationCheckForm(row);
  clearStationDocumentForm(row);
}

function documentCatalogRowByCode(code: unknown): Record<string, unknown> | null {
  const value = upper(code);
  if (!value) return null;
  return TEMPLATE_STATE.documentCatalog.find((row) => upper(row.code) === value) || null;
}

function clearDocumentCatalogForm(): void {
  setInputValue("pqc-document-catalog-id", "");
  setInputValue("pqc-document-catalog-code", "");
  setInputValue("pqc-document-catalog-label", "");
  setInputValue("pqc-document-catalog-description", "");
  setInputValue("pqc-document-catalog-sort", TEMPLATE_STATE.documentCatalog.length + 1);
  setBoolChecked("pqc-document-catalog-active", true);
}

function fillDocumentCatalogForm(itemId: number, code?: string): void {
  const row =
    TEMPLATE_STATE.documentCatalog.find((item) => Number(item.id || 0) === Number(itemId || 0)) ||
    documentCatalogRowByCode(code || "");
  if (!row) return;
  setInputValue("pqc-document-catalog-id", row.id || "");
  setInputValue("pqc-document-catalog-code", row.code || "");
  setInputValue("pqc-document-catalog-label", row.label || "");
  setInputValue("pqc-document-catalog-description", row.description || "");
  setInputValue("pqc-document-catalog-sort", row.sort_order || 0);
  setBoolChecked("pqc-document-catalog-active", row.is_active !== false);
}

function applyStationDocumentCatalogSelection(code: unknown): void {
  const row = documentCatalogRowByCode(code);
  if (!row) return;
  setInputValue("pqc-station-document-code", row.code || "");
  setInputValue("pqc-station-document-label", row.label || "");
}

function documentCatalogMatches(row: Record<string, unknown>): boolean {
  if (TEMPLATE_STATE.documentCatalogActiveOnly && row.is_active === false) return false;
  const search = normalize(TEMPLATE_STATE.documentCatalogSearch || inputValue("pqc-document-catalog-search"));
  if (!search) return true;
  return normalize([row.code, row.label, row.description].filter(Boolean).join(" ")).includes(search);
}

function renderDocumentCatalogList(): void {
  const host = getElement("pqc-document-catalog-list");
  if (!(host instanceof HTMLElement)) return;
  const rows = TEMPLATE_STATE.documentCatalog.filter(documentCatalogMatches);
  if (!rows.length) {
    host.innerHTML = `<div class="permit-qc-empty">مدرک QC برای نمایش وجود ندارد.</div>`;
    return;
  }
  host.innerHTML = `
    <div class="module-crud-table-wrap permit-qc-settings-table-wrap">
      <table class="module-crud-table permit-qc-settings-table permit-qc-compact-table">
        <thead>
          <tr>
            <th>کد</th>
            <th>عنوان مدرک</th>
            <th>توضیح</th>
            <th>ترتیب</th>
            <th>وضعیت</th>
            <th>عملیات</th>
          </tr>
        </thead>
        <tbody>
          ${rows
            .map((row) => {
              const id = Number(row.id || 0);
              const code = String(row.code || "");
              return `
                <tr>
                  <td><span class="permit-qc-code-chip">${stateBridge.esc(code || "-")}</span></td>
                  <td><strong>${stateBridge.esc(row.label || "-")}</strong>${row.is_default ? '<small class="permit-qc-muted-inline">پیش‌فرض</small>' : ""}</td>
                  <td>${stateBridge.esc(row.description || "-")}</td>
                  <td>${Number(row.sort_order || 0)}</td>
                  <td>${rowStatusBadge(row.is_active)}</td>
                  <td>
                    <div class="permit-qc-table-actions">
                      <button type="button" class="btn-archive-icon" data-pqc-template-action="edit-document-catalog" data-pqc-document-catalog-id="${id}" data-pqc-document-catalog-code="${stateBridge.esc(code)}">ویرایش</button>
                      ${
                        row.is_active !== false
                          ? `<button type="button" class="btn-archive-icon" data-pqc-template-action="deactivate-document-catalog" data-pqc-document-catalog-id="${id}" data-pqc-document-catalog-code="${stateBridge.esc(code)}">غیرفعال</button>`
                          : ""
                      }
                    </div>
                  </td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    </div>
  `;
}

function renderControlItemList(): void {
  const host = getElement("pqc-control-item-list");
  if (!(host instanceof HTMLElement)) return;
  const search = normalize(TEMPLATE_STATE.controlSearch || inputValue("pqc-control-item-search"));
  const category = normalize(inputValue("pqc-control-item-topic-category-filter"));
  const topic = normalize(TEMPLATE_STATE.controlTopicFilter || inputValue("pqc-control-item-topic-filter"));
  const type = upper(TEMPLATE_STATE.controlTypeFilter || inputValue("pqc-control-item-type-filter"));
  const activeOnly = Boolean(TEMPLATE_STATE.controlActiveOnly);
  const rows = TEMPLATE_STATE.controlItems.filter((row) => {
    if (activeOnly && row.is_active === false) return false;
    if (category && normalize(categoryForTopic(TEMPLATE_STATE.topics, row.topic_code)) !== category) return false;
    if (topic && normalize(row.topic_code) !== topic) return false;
    if (type && upper(row.check_type) !== type) return false;
    if (!search) return true;
    const haystack = normalize([row.code, row.label, row.description, row.topic_code].filter(Boolean).join(" "));
    return haystack.includes(search);
  });
  host.innerHTML = renderPermitControlItemTable({
    rows,
    topics: TEMPLATE_STATE.topics,
    advanced: Boolean(TEMPLATE_STATE.advanced),
    esc: stateBridge.esc,
    topicRowByCode,
    topicCategoryLabel,
    topicLabel,
    checkTypeLabel,
    rowStatusBadge,
  });
}

function renderTopicList(): void {
  const host = getElement("pqc-topic-list");
  if (!(host instanceof HTMLElement)) return;
  const rows = TEMPLATE_STATE.topics.filter((row) => !isCategorySeedTopic(row));
  if (!rows.length) {
    host.innerHTML = `<div class="permit-qc-empty">Ù…ÙˆØ¶ÙˆØ¹ÛŒ Ø«Ø¨Øª Ù†Ø´Ø¯Ù‡ Ø§Ø³Øª.</div>`;
    return;
  }
  const grouped = new Map<string, Record<string, unknown>[]>();
  rows.forEach((row) => {
    const key = topicCategoryCode(row);
    const bucket = grouped.get(key) || [];
    bucket.push(row);
    grouped.set(key, bucket);
  });
  host.innerHTML = Array.from(grouped.entries())
    .map(([categoryCode, topicRows]) => {
      const categoryLabel = topicCategoryLabel(topicRows[0]);
      const items = topicRows
        .map((row) => {
          const id = Number(row.id || 0);
          return `
            <div class="permit-qc-topic-row">
              <div>
                <strong>${stateBridge.esc(topicLabel(row))}</strong>
                <span>${stateBridge.esc(row.description || "-")}</span>
              </div>
              <div class="permit-qc-template-head-actions">
                <span class="module-crud-status is-${row.is_active ? "active" : "inactive"}">${row.is_active ? "ÙØ¹Ø§Ù„" : "ØºÛŒØ±ÙØ¹Ø§Ù„"}</span>
                <button type="button" class="btn-archive-icon" data-pqc-topic-select="${id}">ÙˆÛŒØ±Ø§ÛŒØ´</button>
              </div>
            </div>
          `;
        })
        .join("");
      return `
        <div class="permit-qc-topic-category-card">
          <div class="permit-qc-template-head">
            <strong>Ø±Ø³ØªÙ‡: ${stateBridge.esc(categoryLabel)}</strong>
            ${TEMPLATE_STATE.advanced ? `<span class="permit-qc-template-check-code">${stateBridge.esc(categoryCode)}</span>` : ""}
          </div>
          <div class="permit-qc-topic-rows">${items}</div>
        </div>
      `;
    })
    .join("");
}

function renderTopicCategoryList(): void {
  const host = getElement("pqc-topic-category-list");
  if (!(host instanceof HTMLElement)) return;
  const rows = TEMPLATE_STATE.topics;
  const categories = topicCategories(rows);
  if (!categories.length) {
    host.innerHTML = `<div class="permit-qc-empty">Ù‡Ù†ÙˆØ² Ø±Ø³ØªÙ‡â€ŒØ§ÛŒ ØªØ¹Ø±ÛŒÙ Ù†Ø´Ø¯Ù‡ Ø§Ø³Øª. Ø§ÙˆÙ„ÛŒÙ† Ù…ÙˆØ¶ÙˆØ¹ Ø±Ø§ Ø¨Ø§ Ø¹Ù†ÙˆØ§Ù† Ø±Ø³ØªÙ‡ Ø°Ø®ÛŒØ±Ù‡ Ú©Ù†ÛŒØ¯.</div>`;
    return;
  }
  host.innerHTML = categories
    .map((category) => {
      const code = String(category.code || "").trim();
      const count = rows.filter((row) => normalize(topicCategoryCode(row)) === normalize(code) && !isCategorySeedTopic(row)).length;
      return `
        <div class="permit-qc-template-card">
          <div class="permit-qc-template-head">
            <strong>${stateBridge.esc(topicCategoryLabel(category))}</strong>
            <button type="button" class="btn-archive-icon" data-pqc-topic-category-pick="${stateBridge.esc(code)}">Ù…ÙˆØ¶ÙˆØ¹ Ø¬Ø¯ÛŒØ¯</button>
          </div>
          <div class="permit-qc-template-meta">
            <span>${stateBridge.esc(count)} Ù…ÙˆØ¶ÙˆØ¹</span>
            ${TEMPLATE_STATE.advanced ? `<span>Ú©Ø¯: ${stateBridge.esc(code)}</span>` : ""}
          </div>
        </div>
      `;
    })
    .join("");
}

function renderAssignmentList(): void {
  const host = getElement("pqc-assignment-list");
  if (!(host instanceof HTMLElement)) return;
  const rows = TEMPLATE_STATE.assignments;
  if (!rows.length) {
    host.innerHTML = `<div class="permit-qc-empty">Ø¨Ø±Ø§ÛŒ Ø§ÛŒÙ† Template Ù‡Ù†ÙˆØ² Ù‚Ø§Ù†ÙˆÙ† Ø§Ù†ØªØ³Ø§Ø¨ ØªØ¹Ø±ÛŒÙ Ù†Ø´Ø¯Ù‡ Ø§Ø³Øª.</div>`;
    return;
  }
  host.innerHTML = repairMojibakeText(`
    <div class="module-crud-table-wrap permit-qc-settings-table-wrap">
      <table class="module-crud-table permit-qc-settings-table">
        <thead>
          <tr>
            ${TEMPLATE_STATE.advanced ? "<th>Rule ID</th>" : ""}
            <th>Template</th>
            <th>Ø±Ø³ØªÙ‡/Ù…ÙˆØ¶ÙˆØ¹</th>
            <th>Ù¾Ø±ÙˆÚ˜Ù‡</th>
            <th>Ø¯ÛŒØ³ÛŒÙ¾Ù„ÛŒÙ†</th>
            <th>Ù¾ÛŒÙ…Ø§Ù†Ú©Ø§Ø±</th>
            <th>Ù‚Ø±Ø§Ø±Ø¯Ø§Ø¯</th>
            <th>Ù¾Ú©ÛŒØ¬ Ú©Ø§Ø±ÛŒ</th>
            <th>Priority</th>
            <th>ÙˆØ¶Ø¹ÛŒØª</th>
            <th>Ø¹Ù…Ù„ÛŒØ§Øª</th>
          </tr>
        </thead>
        <tbody>
          ${rows
            .map((row) => {
              const id = Number(row.id || 0);
              const template = assignmentTemplate(row);
              const topic = topicRowByCode(TEMPLATE_STATE.topics, template?.topic_code || row.topic_code);
              return `
                <tr>
                  ${TEMPLATE_STATE.advanced ? `<td>${id || "-"}</td>` : ""}
                  <td><strong>${escDisplay(template?.name || row.template_name || row.template_id, "-")}</strong></td>
                  <td>${escDisplay(topicCategoryLabel(topic))} / ${escDisplay((topic ? topicLabel(topic) : "") || template?.topic_code, "-")}</td>
                  <td>${escDisplay(row.project_code, "همه")}</td>
                  <td>${escDisplay(row.discipline_code, "همه")}</td>
                  <td>${escDisplay(row.contractor_org_name || row.contractor_org_id, "همه")}</td>
                  <td>${escDisplay(row.contract_number || row.organization_contract_id, "همه")}</td>
                  <td>${escDisplay(row.work_package, "همه")}</td>
                  <td>${stateBridge.esc(row.priority ?? 0)}</td>
                  <td>${rowStatusBadge(row.is_active)}</td>
                  <td>
                    <div class="permit-qc-table-actions">
                      <button type="button" class="btn-archive-icon" data-pqc-assignment-select="${id}">ÙˆÛŒØ±Ø§ÛŒØ´</button>
                    </div>
                  </td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    </div>
  `);
}

function populateTemplateSettingsControls(): void {
  const catalog = asRecord(TEMPLATE_STATE.catalog);
  const orgs = asRows(catalog.organizations);
  const projects = asRows(catalog.projects);
  const disciplines = asRows(catalog.disciplines);
  const workPackages = asRows(catalog.work_packages);
  const contractorOrgs = orgs.filter((org) => normalize(org.org_type) === "contractor");
  const contracts = contractorOrgs.flatMap((org) =>
    asRows(org.contracts).map((contract) => ({
      ...contract,
      organization_name: org.name,
      organization_id: org.id,
      organization_type: org.org_type,
    }))
  );
  const topics = TEMPLATE_STATE.topics.length ? TEMPLATE_STATE.topics : asRows(catalog.topics);

  [
    ["pqc-template-project", "Ù‡Ù…Ù‡ Ù¾Ø±ÙˆÚ˜Ù‡â€ŒÙ‡Ø§"],
    ["pqc-template-filter-project", "Ù‡Ù…Ù‡ Ù¾Ø±ÙˆÚ˜Ù‡â€ŒÙ‡Ø§"],
    ["pqc-assignment-project", "Ù‡Ù…Ù‡ Ù¾Ø±ÙˆÚ˜Ù‡â€ŒÙ‡Ø§"],
    ["pqc-template-assignment-project", "Ù‡Ù…Ù‡ Ù¾Ø±ÙˆÚ˜Ù‡â€ŒÙ‡Ø§"],
  ].forEach(([id, placeholder]) => {
    const el = getElement(id);
    if (el instanceof HTMLSelectElement) {
      const current = el.value;
      el.innerHTML = [`<option value="">${placeholder}</option>`, ...projects.map((row) => optionHtml(row.code, projectLabel(row), current))].join("");
    }
  });

  [
    ["pqc-template-discipline", "Ù‡Ù…Ù‡ Ø¯ÛŒØ³ÛŒÙ¾Ù„ÛŒÙ†â€ŒÙ‡Ø§"],
    ["pqc-template-filter-discipline", "Ù‡Ù…Ù‡ Ø¯ÛŒØ³ÛŒÙ¾Ù„ÛŒÙ†â€ŒÙ‡Ø§"],
    ["pqc-assignment-discipline", "Ù‡Ù…Ù‡ Ø¯ÛŒØ³ÛŒÙ¾Ù„ÛŒÙ†â€ŒÙ‡Ø§"],
    ["pqc-template-assignment-discipline", "Ù‡Ù…Ù‡ Ø¯ÛŒØ³ÛŒÙ¾Ù„ÛŒÙ†â€ŒÙ‡Ø§"],
  ].forEach(([id, placeholder]) => {
    const el = getElement(id);
    if (el instanceof HTMLSelectElement) {
      const current = el.value;
      el.innerHTML = [`<option value="">${placeholder}</option>`, ...disciplines.map((row) => optionHtml(row.code, disciplineLabel(row), current))].join("");
    }
  });

  const topicCategoryDatalist = getElement("pqc-topic-category-options");
  if (topicCategoryDatalist instanceof HTMLDataListElement) {
    topicCategoryDatalist.innerHTML = topicCategories(topics)
      .map((row) => `<option value="${stateBridge.esc(row.code || "")}">${stateBridge.esc(topicCategoryLabel(row))}</option>`)
      .join("");
  }
  const topicCategoryLabelDatalist = getElement("pqc-topic-category-label-options");
  if (topicCategoryLabelDatalist instanceof HTMLDataListElement) {
    topicCategoryLabelDatalist.innerHTML = topicCategories(topics)
      .map((row) => `<option value="${stateBridge.esc(row.label || row.category_label || topicCategoryLabel(row))}"></option>`)
      .join("");
  }
  const topicCategorySelect = getElement("pqc-topic-category-select");
  if (topicCategorySelect instanceof HTMLSelectElement) {
    const current = topicCategorySelect.value || inputValue("pqc-topic-category-code");
    topicCategorySelect.innerHTML = [
      `<option value="">Ø§Ù†ØªØ®Ø§Ø¨ Ø±Ø³ØªÙ‡ Ù…ÙˆØ¬ÙˆØ¯</option>`,
      ...topicCategories(topics).map((row) => optionHtml(row.code, topicCategoryLabel(row), current)),
    ].join("");
    topicCategorySelect.value = current || "";
  }

  [
    ["pqc-template-topic-category", "pqc-template-topic", "Ø±Ø³ØªÙ‡", "Ù…ÙˆØ¶ÙˆØ¹"],
    ["pqc-template-filter-topic-category", "pqc-template-filter-topic", "Ù‡Ù…Ù‡ Ø±Ø³ØªÙ‡â€ŒÙ‡Ø§", "Ù‡Ù…Ù‡ Ù…ÙˆØ¶ÙˆØ¹â€ŒÙ‡Ø§"],
    ["pqc-station-topic-category", "pqc-station-topic", "Ø±Ø³ØªÙ‡", "Ù…ÙˆØ¶ÙˆØ¹"],
    ["pqc-control-item-topic-category", "pqc-control-item-topic", "Ø±Ø³ØªÙ‡", "Ù…ÙˆØ¶ÙˆØ¹"],
    ["pqc-control-item-topic-category-filter", "pqc-control-item-topic-filter", "Ù‡Ù…Ù‡ Ø±Ø³ØªÙ‡â€ŒÙ‡Ø§", "Ù‡Ù…Ù‡ Ù…ÙˆØ¶ÙˆØ¹â€ŒÙ‡Ø§"],
    ["pqc-check-drawer-quick-topic-category", "pqc-check-drawer-quick-topic", "Ø±Ø³ØªÙ‡", "Ù…ÙˆØ¶ÙˆØ¹"],
  ].forEach(([categoryId, topicId, categoryPlaceholder, topicPlaceholder]) => {
    const categoryEl = getElement(categoryId);
    const topicEl = getElement(topicId);
    const currentTopic = topicEl instanceof HTMLSelectElement ? topicEl.value : "";
    const currentCategory =
      (categoryEl instanceof HTMLSelectElement ? categoryEl.value : "") || categoryForTopic(topics, currentTopic);
    if (categoryEl instanceof HTMLSelectElement) {
      categoryEl.innerHTML = categoryOptionsHtml(topics, currentCategory, categoryPlaceholder);
      categoryEl.value = currentCategory || "";
    }
    if (topicEl instanceof HTMLSelectElement) {
      topicEl.innerHTML = topicOptionsHtml(topics, currentTopic, currentCategory, topicPlaceholder);
    }
  });

  const topicCategoryCodeInput = getElement("pqc-topic-category-code");
  if (topicCategoryCodeInput instanceof HTMLInputElement && !topicCategoryCodeInput.value) {
    topicCategoryCodeInput.value = "GENERAL";
  }
  const topicCategoryLabelInput = getElement("pqc-topic-category-label");
  if (topicCategoryLabelInput instanceof HTMLInputElement && !topicCategoryLabelInput.value && inputValue("pqc-topic-category-code")) {
    topicCategoryLabelInput.value = categoryLabelByCode(topics, inputValue("pqc-topic-category-code"));
  }

  const drawerTopicFilter = getElement("pqc-check-drawer-topic-filter");
  const drawerTopicCategoryFilter = getElement("pqc-check-drawer-topic-category-filter");
  const drawerSelectedTopic = drawerTopicFilter instanceof HTMLSelectElement ? drawerTopicFilter.value : "";
  const drawerSelectedCategory =
    (drawerTopicCategoryFilter instanceof HTMLSelectElement ? drawerTopicCategoryFilter.value : "") ||
    categoryForTopic(topics, drawerSelectedTopic);
  if (drawerTopicCategoryFilter instanceof HTMLSelectElement) {
    drawerTopicCategoryFilter.innerHTML = categoryOptionsHtml(topics, drawerSelectedCategory, "Ù‡Ù…Ù‡ Ø±Ø³ØªÙ‡â€ŒÙ‡Ø§");
    drawerTopicCategoryFilter.value = drawerSelectedCategory || "";
  }
  if (drawerTopicFilter instanceof HTMLSelectElement) {
    drawerTopicFilter.innerHTML = topicOptionsHtml(topics, drawerSelectedTopic, drawerSelectedCategory, "Ù‡Ù…Ù‡ Ù…ÙˆØ¶ÙˆØ¹â€ŒÙ‡Ø§");
  }

  const stationTemplateFilter = getElement("pqc-station-template-filter");
  if (stationTemplateFilter instanceof HTMLSelectElement) {
    const current = stationTemplateFilter.value || String(TEMPLATE_STATE.stationTemplateFilter || "");
    stationTemplateFilter.innerHTML = [
      `<option value="">Ù‡Ù…Ù‡ TemplateÙ‡Ø§</option>`,
      ...TEMPLATE_STATE.rows.map((row) => optionHtml(row.id, templateLabel(row), current)),
    ].join("");
    stationTemplateFilter.value = current || "";
  }

  const checkControl = getElement("pqc-check-control-item-id");
  if (checkControl instanceof HTMLSelectElement) {
    const current = checkControl.value;
    checkControl.innerHTML = [
      `<option value="">Ø¨Ø§Ù†Ú© Ø¢ÛŒØªÙ…â€ŒÙ‡Ø§ÛŒ Ú©Ù†ØªØ±Ù„ÛŒ</option>`,
      ...TEMPLATE_STATE.controlItems.map((row) => optionHtml(row.id, `${row.code || ""} - ${row.label || ""}`, current)),
    ].join("");
  }

  const stationDocumentCatalog = getElement("pqc-station-document-catalog");
  if (stationDocumentCatalog instanceof HTMLSelectElement) {
    const current = stationDocumentCatalog.value;
    const activeDocuments = TEMPLATE_STATE.documentCatalog.filter((row) => row.is_active !== false);
    stationDocumentCatalog.innerHTML = [
      `<option value="">انتخاب از کاتالوگ مدارک QC</option>`,
      ...activeDocuments.map((row) => optionHtml(row.code, `${row.code || ""} - ${row.label || ""}`, current)),
    ].join("");
    stationDocumentCatalog.value = current || "";
  }

  const assignmentTemplate = getElement("pqc-assignment-template-id");
  if (assignmentTemplate instanceof HTMLSelectElement) {
    const current = assignmentTemplate.value || String(TEMPLATE_STATE.selectedTemplateId || "");
    assignmentTemplate.innerHTML = [
      `<option value="">Template</option>`,
      ...TEMPLATE_STATE.rows.map((row) => optionHtml(row.id, templateLabel(row), current)),
    ].join("");
  }

  ["pqc-assignment-work-package", "pqc-template-assignment-work-package", "pqc-template-filter-work-package"].forEach((id) => {
    const el = getElement(id);
    if (el instanceof HTMLSelectElement) {
      const current = el.value;
      el.innerHTML = [
        `<option value="">Work package</option>`,
        ...workPackages.map((row) => optionHtml(row.value || row.package_code, row.label || row.value, current)),
      ].join("");
    }
  });

  ["pqc-assignment-contractor-org-id", "pqc-template-assignment-contractor-org-id", "pqc-template-filter-contractor-org-id"].forEach((id) => {
    const el = getElement(id);
    if (el instanceof HTMLSelectElement) {
      const current = el.value;
      el.innerHTML = [
        `<option value="">Contractor</option>`,
        ...contractorOrgs.map((row) => optionHtml(row.id, orgLabel(row), current)),
      ].join("");
    }
  });

  [
    ["pqc-assignment-contract-id", "pqc-assignment-contractor-org-id"],
    ["pqc-template-assignment-contract-id", "pqc-template-assignment-contractor-org-id"],
    ["pqc-template-filter-contract-id", "pqc-template-filter-contractor-org-id"],
  ].forEach(([contractId, contractorId]) => {
    const el = getElement(contractId);
    if (el instanceof HTMLSelectElement) {
      const current = el.value;
      const selectedContractorId = Number(inputValue(contractorId) || 0);
      const scopedContracts = selectedContractorId > 0
        ? contracts.filter((row) => Number(row.organization_id || 0) === selectedContractorId)
        : contracts;
      el.innerHTML = [
        `<option value="">Contract</option>`,
        ...scopedContracts.map((row) => optionHtml(row.id, contractLabel(row), current)),
      ].join("");
    }
  });
}

function fillControlItemForm(itemId: number): void {
  const row = TEMPLATE_STATE.controlItems.find((item) => Number(item.id || 0) === itemId);
  if (!row) return;
  setInputValue("pqc-control-item-id", row.id || "");
  setInputValue("pqc-control-item-code", row.code || "");
  setInputValue("pqc-control-item-label", row.label || "");
  setInputValue("pqc-control-item-description", row.description || "");
  setInputValue("pqc-control-item-topic-category", categoryForTopic(TEMPLATE_STATE.topics, row.topic_code));
  setInputValue("pqc-control-item-topic", row.topic_code || "");
  setInputValue("pqc-control-item-type", row.check_type || "BOOLEAN");
  setInputValue("pqc-control-item-sort", row.sort_order || 0);
  setBoolChecked("pqc-control-item-required", Boolean(row.is_required));
  setBoolChecked("pqc-control-item-active", Boolean(row.is_active));
}

function fillTopicForm(itemId: number): void {
  const row = TEMPLATE_STATE.topics.find((item) => Number(item.id || 0) === itemId);
  if (!row) return;
  setInputValue("pqc-topic-id", row.id || "");
  setInputValue("pqc-topic-category-code", row.category_code || "GENERAL");
  setInputValue("pqc-topic-category-label", row.category_label || "Ø¹Ù…ÙˆÙ…ÛŒ");
  setInputValue("pqc-topic-category-select", row.category_code || "GENERAL");
  setInputValue("pqc-topic-code", row.code || "");
  setInputValue("pqc-topic-label", row.label || "");
  setInputValue("pqc-topic-description", row.description || "");
  setInputValue("pqc-topic-sort", row.sort_order || 0);
  setBoolChecked("pqc-topic-active", Boolean(row.is_active));
}

function fillAssignmentForm(itemId: number): void {
  const row = TEMPLATE_STATE.assignments.find((item) => Number(item.id || 0) === itemId);
  if (!row) return;
  setInputValue("pqc-assignment-id", row.id || "");
  setInputValue("pqc-assignment-template-id", row.template_id || "");
  setAssignmentFields("pqc-assignment", row);
  populateTemplateSettingsControls();
}

function fillTemplateDrawerAssignmentForm(itemId: number): void {
  const row = TEMPLATE_STATE.assignments.find((item) => Number(item.id || 0) === itemId);
  if (!row) return;
  setAssignmentFields("pqc-template-assignment", row);
  populateTemplateSettingsControls();
}

async function refreshTemplateAssignmentWorkPackages(
  runtimeFetch: (url: string, init?: RequestInit) => Promise<Response>,
  prefix = "pqc-assignment"
): Promise<void> {
  const contractId = Number(inputValue(`${prefix}-contract-id`) || 0);
  const contractorOrgId = Number(inputValue(`${prefix}-contractor-org-id`) || 0);
  const catalog = asRecord(
    await dataBridge.catalog(
      "consultant",
      {
        project_code: inputValue(`${prefix}-project`) || null,
        discipline_code: inputValue(`${prefix}-discipline`) || null,
        contractor_org_id: contractorOrgId || null,
        organization_contract_id: contractId || null,
      },
      { fetch: runtimeFetch }
    )
  );
  TEMPLATE_STATE.catalog = {
    ...TEMPLATE_STATE.catalog,
    work_packages: catalog.work_packages || [],
  };
  populateTemplateSettingsControls();
}

async function loadTemplates(): Promise<void> {
  const runtimeFetch = (window as any).fetchWithAuth;
  if (typeof runtimeFetch !== "function") return;
  const catalog = asRecord(await dataBridge.catalog("consultant", undefined, { fetch: runtimeFetch }));
  TEMPLATE_STATE.catalog = catalog;
  const body = asRecord(await dataBridge.templates({ fetch: runtimeFetch }));
  const topicBody = asRecord(await dataBridge.topics({ fetch: runtimeFetch }));
  const controlBody = asRecord(await dataBridge.controlItems({ fetch: runtimeFetch }));
  const documentCatalogBody = asRecord(await dataBridge.documentCatalog({ fetch: runtimeFetch }));
  const assignmentBody = asRecord(await dataBridge.templateAssignments({ fetch: runtimeFetch }));
  const rows = asRows(body.data);
  TEMPLATE_STATE.topics = asRows(topicBody.data);
  TEMPLATE_STATE.rows = rows.map((row) => withTopicCategory(row, TEMPLATE_STATE.topics));
  TEMPLATE_STATE.controlItems = asRows(controlBody.data);
  TEMPLATE_STATE.documentCatalog = asRows(documentCatalogBody.data);
  TEMPLATE_STATE.assignments = asRows(assignmentBody.data);
  populateTemplateSettingsControls();
  renderTopicList();
  if (!TEMPLATE_STATE.selectedTemplateId && rows.length) {
    fillTemplateForm(Number(rows[0].id || 0));
  } else if (TEMPLATE_STATE.selectedTemplateId) {
    fillTemplateForm(TEMPLATE_STATE.selectedTemplateId);
  }
  renderTemplateSettingsViews();
  renderDocumentCatalogList();
  renderCheckDrawer();
  highlightLastAddedCheck();
  syncWizardUi();
}

function bindTemplateSettingsActions(): void {
  if (templateSettingsBound) return;
  bindTemplateSettingsInputActions();
  bindTemplateSettingsChangeActions();
  bindTemplateSettingsClickActions();
  templateSettingsBound = true;
}

function bindTemplateSettingsInputActions(): void {
  document.addEventListener("input", (event) => {
    const target = event?.target;
    if (!(target instanceof HTMLElement)) return;
    if (target.id === "pqc-check-drawer-search") {
      renderCheckDrawerCatalog();
      return;
    }
    if (target.id === "pqc-template-search") {
      TEMPLATE_STATE.templateSearch = inputValue("pqc-template-search");
      renderTemplateMaster();
      return;
    }
    if (target.id === "pqc-control-item-search") {
      TEMPLATE_STATE.controlSearch = inputValue("pqc-control-item-search");
      renderControlItemList();
      return;
    }
    if (target.id === "pqc-document-catalog-search") {
      TEMPLATE_STATE.documentCatalogSearch = inputValue("pqc-document-catalog-search");
      renderDocumentCatalogList();
      return;
    }
    if (target.id === "pqc-station-search") {
      TEMPLATE_STATE.stationSearch = inputValue("pqc-station-search");
      renderStationList();
    }
  });
}

function bindTemplateSettingsChangeActions(): void {
  document.addEventListener("change", (event) => {
    const target = event?.target;
    if (!(target instanceof HTMLElement)) return;
    if (target.id === "pqc-station-hold-point") {
      syncStationHoldPointControls();
      return;
    }
    if (target.id === "pqc-template-filter-topic-category") {
      setInputValue("pqc-template-filter-topic", "");
      TEMPLATE_STATE.templateCategoryFilter = inputValue("pqc-template-filter-topic-category");
      TEMPLATE_STATE.templateTopicFilter = "";
      populateTemplateSettingsControls();
      renderTemplateMaster();
      return;
    }
    if (
      [
        "pqc-template-filter-topic",
        "pqc-template-filter-project",
        "pqc-template-filter-discipline",
        "pqc-template-filter-contractor-org-id",
        "pqc-template-filter-contract-id",
        "pqc-template-filter-work-package",
        "pqc-template-filter-status",
        "pqc-template-filter-priority",
      ].includes(target.id)
    ) {
      TEMPLATE_STATE.templateTopicFilter = inputValue("pqc-template-filter-topic");
      TEMPLATE_STATE.templateProjectFilter = inputValue("pqc-template-filter-project");
      TEMPLATE_STATE.templateDisciplineFilter = inputValue("pqc-template-filter-discipline");
      TEMPLATE_STATE.templateContractorFilter = inputValue("pqc-template-filter-contractor-org-id");
      TEMPLATE_STATE.templateContractFilter = inputValue("pqc-template-filter-contract-id");
      TEMPLATE_STATE.templateWorkPackageFilter = inputValue("pqc-template-filter-work-package");
      TEMPLATE_STATE.templateStatusFilter = inputValue("pqc-template-filter-status");
      TEMPLATE_STATE.templatePriorityFilter = inputValue("pqc-template-filter-priority");
      if (target.id === "pqc-template-filter-contractor-org-id") {
        setInputValue("pqc-template-filter-contract-id", "");
        TEMPLATE_STATE.templateContractFilter = "";
        populateTemplateSettingsControls();
      }
      renderTemplateMaster();
      return;
    }
    if (["pqc-station-template-filter", "pqc-station-status-filter"].includes(target.id)) {
      TEMPLATE_STATE.stationTemplateFilter = inputValue("pqc-station-template-filter");
      TEMPLATE_STATE.stationStatusFilter = inputValue("pqc-station-status-filter");
      renderStationList();
      return;
    }
    if (target.id === "pqc-control-item-topic-category-filter") {
      setInputValue("pqc-control-item-topic-filter", "");
      TEMPLATE_STATE.controlTopicFilter = "";
      populateTemplateSettingsControls();
      renderControlItemList();
      return;
    }
    if (["pqc-control-item-topic-filter", "pqc-control-item-type-filter", "pqc-control-item-active-only"].includes(target.id)) {
      TEMPLATE_STATE.controlTopicFilter = inputValue("pqc-control-item-topic-filter");
      TEMPLATE_STATE.controlTypeFilter = inputValue("pqc-control-item-type-filter");
      TEMPLATE_STATE.controlActiveOnly = boolChecked("pqc-control-item-active-only");
      renderControlItemList();
      return;
    }
    if (target.id === "pqc-document-catalog-active-only") {
      TEMPLATE_STATE.documentCatalogActiveOnly = boolChecked("pqc-document-catalog-active-only");
      renderDocumentCatalogList();
      return;
    }
    if (target.id === "pqc-station-document-catalog") {
      applyStationDocumentCatalogSelection(inputValue("pqc-station-document-catalog"));
      return;
    }
    if (target.id === "pqc-check-drawer-topic-category-filter") {
      setInputValue("pqc-check-drawer-topic-filter", "");
      populateTemplateSettingsControls();
      renderCheckDrawerCatalog();
      return;
    }
    if (["pqc-check-drawer-topic-filter", "pqc-check-drawer-type-filter"].includes(target.id)) {
      renderCheckDrawerCatalog();
      return;
    }
    if (target.id === "pqc-topic-category-select") {
      const code = inputValue("pqc-topic-category-select");
      setInputValue("pqc-topic-category-code", code);
      setInputValue("pqc-topic-category-label", code ? categoryLabelByCode(TEMPLATE_STATE.topics, code) : "");
      return;
    }
    if (target.id === "pqc-topic-category-label") {
      const label = normalize(inputValue("pqc-topic-category-label"));
      const category = topicCategories(TEMPLATE_STATE.topics).find((row) => normalize(row.label || row.category_label) === label);
      setInputValue("pqc-topic-category-code", category?.code || "");
      setInputValue("pqc-topic-category-select", category?.code || "");
      return;
    }
    if (
      [
        "pqc-template-topic-category",
        "pqc-station-topic-category",
        "pqc-control-item-topic-category",
        "pqc-check-drawer-quick-topic-category",
      ].includes(target.id)
    ) {
      const topicTarget = target.id.replace("-topic-category", "-topic");
      setInputValue(topicTarget, "");
      populateTemplateSettingsControls();
      if (target.id === "pqc-control-item-topic-category") renderControlItemList();
      return;
    }
    if (
      [
        "pqc-template-topic",
        "pqc-station-topic",
        "pqc-control-item-topic",
        "pqc-check-drawer-quick-topic",
      ].includes(target.id)
    ) {
      syncCategoryFromTopicSelect(target.id.replace("-topic", "-topic-category"), target.id, TEMPLATE_STATE.topics);
      populateTemplateSettingsControls();
      return;
    }
    if (target.id === "pqc-check-control-item-id") {
      const itemId = Number((target as HTMLInputElement | HTMLSelectElement).value || 0);
      const row = TEMPLATE_STATE.controlItems.find((item) => Number(item.id || 0) === itemId);
      if (!row) return;
      if (!inputValue("pqc-check-code")) setInputValue("pqc-check-code", row.code || "");
      if (!inputValue("pqc-check-label")) setInputValue("pqc-check-label", row.label || "");
      setInputValue("pqc-check-type", row.check_type || "BOOLEAN");
      setBoolChecked("pqc-check-required", Boolean(row.is_required));
      return;
    }
    if (target.id === "pqc-assignment-contractor-org-id" || target.id === "pqc-template-assignment-contractor-org-id") {
      const prefix = target.id === "pqc-template-assignment-contractor-org-id" ? "pqc-template-assignment" : "pqc-assignment";
      setInputValue(`${prefix}-contract-id`, "");
      populateTemplateSettingsControls();
      const runtimeFetch = (window as any).fetchWithAuth;
      if (typeof runtimeFetch === "function") void refreshTemplateAssignmentWorkPackages(runtimeFetch, prefix).catch(() => {});
      return;
    }
    if (
      [
        "pqc-assignment-project",
        "pqc-assignment-discipline",
        "pqc-assignment-contract-id",
        "pqc-template-assignment-project",
        "pqc-template-assignment-discipline",
        "pqc-template-assignment-contract-id",
      ].includes(target.id)
    ) {
      const prefix = target.id.startsWith("pqc-template-assignment") ? "pqc-template-assignment" : "pqc-assignment";
      const runtimeFetch = (window as any).fetchWithAuth;
      if (typeof runtimeFetch === "function") void refreshTemplateAssignmentWorkPackages(runtimeFetch, prefix).catch(() => {});
    }
  });
}

function bindTemplateSettingsClickActions(): void {
  document.addEventListener("click", async (event) => {
    if (handleTemplateSettingsSelectionClick(event)) return;
    const actionEl = event?.target?.closest?.("[data-pqc-template-action]");
    if (!actionEl) return;
    event.preventDefault();
    const action = normalize(actionEl.getAttribute("data-pqc-template-action"));
    const runtimeFetch = (window as any).fetchWithAuth;
    if (typeof runtimeFetch !== "function") return;
    const settingsActionDeps = createTemplateSettingsActionDeps(runtimeFetch);
    if (await handleTemplateSettingsNavigationAction(action, actionEl, settingsActionDeps)) return;
    if (await handleTemplateSettingsPersistenceAction(action, actionEl, settingsActionDeps)) return;
  });
}

function bindActions(): void {
  if (actionsBound) return;
  document.addEventListener("input", (event) => {
    const target = event?.target;
    if (!(target instanceof HTMLInputElement)) return;
    if (target.matches("[data-pqc-activity-search]")) {
      const activityModule = moduleFromActionElement(target);
      if (activityModule) filterPermitActivityScopeRows(activityModule, target.value);
      return;
    }
    if (!target.id.startsWith("pqc-filter-search-")) return;
    const moduleKey = target.id.endsWith("-contractor") ? "contractor" : target.id.endsWith("-consultant") ? "consultant" : "";
    if (!moduleKey) return;
    const runtimeFetch = (window as any).fetchWithAuth;
    if (typeof runtimeFetch !== "function") return;
    const deps: PermitQcUiDeps = {
      fetch: runtimeFetch,
      canEdit: () => true,
      showToast: (msg: string, tone = "info") => (window as any).showToast?.(msg, tone),
      cache: (window as any).CACHE || {},
    };
    window.clearTimeout(permitFilterTimers[moduleKey]);
    resetPermitListPage(moduleKey);
    permitFilterTimers[moduleKey] = window.setTimeout(() => {
      loadList(moduleKey, deps).catch(() => {});
    }, 280);
  });
  document.addEventListener("change", (event) => {
    const target = event?.target;
    if (!(target instanceof HTMLElement)) return;
    if (target instanceof HTMLInputElement && target.matches("[data-pqc-activity-select-all]")) {
      const activityModule = moduleFromActionElement(target);
      if (activityModule) setPermitActivitySelectionForVisibleRows(activityModule, target.checked);
      return;
    }
    if (target instanceof HTMLInputElement && target.matches("[data-pqc-activity-check]")) {
      const activityModule = moduleFromActionElement(target);
      if (activityModule) syncPermitActivitySelectAll(activityModule);
      return;
    }
    const moduleKey = target.id.endsWith("-contractor") ? "contractor" : target.id.endsWith("-consultant") ? "consultant" : "";
    if (!moduleKey) return;
    const runtimeFetch = (window as any).fetchWithAuth;
    if (typeof runtimeFetch !== "function") return;
    const deps: PermitQcUiDeps = {
      fetch: runtimeFetch,
      canEdit: () => true,
      showToast: (msg: string, tone = "info") => (window as any).showToast?.(msg, tone),
      cache: (window as any).CACHE || {},
    };
    const key = keyOf(moduleKey);
    if (
      [
        `pqc-form-project-${key}`,
        `pqc-form-discipline-${key}`,
        `pqc-form-topic-category-${key}`,
        `pqc-form-topic-${key}`,
        `pqc-form-contract-${key}`,
        `pqc-form-consultant-org-${key}`,
        `pqc-form-work-package-${key}`,
        `pqc-form-template-id-${key}`,
      ].includes(target.id)
    ) {
      if (target.id === `pqc-form-topic-category-${key}`) {
        setInputValue(`pqc-form-topic-${key}`, "");
        applyPermitScopeOption(moduleKey, null, { preserveProject: true, preserveWorkPackage: true });
      }
      if (target.id === `pqc-form-topic-${key}`) {
        syncCategoryFromTopicSelect(`pqc-form-topic-category-${key}`, `pqc-form-topic-${key}`, getCatalogRows(moduleKey, "topics"));
        applyPermitScopeOption(moduleKey, null, { preserveProject: true, preserveWorkPackage: true });
      }
      if (target.id === `pqc-form-project-${key}`) {
        setInputValue(`pqc-form-work-package-${key}`, "");
        setInputValue(`pqc-form-wall-${key}`, "");
      }
      if (target.id === `pqc-form-contract-${key}`) {
        syncContractSnapshot(moduleKey);
        applyPermitScopeOption(moduleKey, null, { preserveProject: true, preserveWorkPackage: true });
      }
      if (target.id === `pqc-form-template-id-${key}`) {
        const option = selectedPermitScopeOption(moduleKey);
        if (option) {
          applyPermitScopeOption(moduleKey, option, { preserveProject: true, preserveWorkPackage: true });
        } else {
          setInputValue(`pqc-form-template-assignment-${key}`, "");
          setInputValue(`pqc-form-template-real-id-${key}`, inputValue(`pqc-form-template-id-${key}`));
        }
        populateModuleControls(moduleKey);
        void previewAssignment(moduleKey, deps).catch(() => {});
        return;
      }
        if (target.id === `pqc-form-project-${key}`) {
          void (async () => {
            await refreshModuleWorkPackagesForProject(moduleKey, deps);
            await previewAssignment(moduleKey, deps).catch(() => {});
          })().catch(() => {});
          return;
        }
        if (target.id === `pqc-form-work-package-${key}`) {
          updatePermitWorkScopeSummary(moduleKey);
          void previewAssignment(moduleKey, deps).catch(() => {});
          return;
        }
      void (async () => {
        await refreshModuleCatalogForSelection(moduleKey, deps, "form");
        await previewAssignment(moduleKey, deps).catch(() => {});
      })().catch(() => {});
      return;
    }
    if (target.id === `pqc-page-size-${key}`) {
      const pagination = permitListPaginationState(moduleKey);
      pagination.pageSize = Math.max(5, Math.min(100, Number((target as HTMLSelectElement).value || DEFAULT_PERMIT_PAGE_SIZE) || DEFAULT_PERMIT_PAGE_SIZE));
      pagination.page = 1;
      void loadList(moduleKey, deps).catch(() => {});
      return;
    }
    if (!target.id.startsWith("pqc-filter-")) return;
    const shouldRefreshCatalog = [
      `pqc-filter-project-${key}`,
      `pqc-filter-discipline-${key}`,
      `pqc-filter-topic-category-${key}`,
      `pqc-filter-topic-${key}`,
      `pqc-filter-work-package-${key}`,
    ].includes(target.id);
    resetPermitListPage(moduleKey);
    void (async () => {
      if (target.id === `pqc-filter-topic-category-${key}`) {
        setInputValue(`pqc-filter-topic-${key}`, "");
      }
      if (target.id === `pqc-filter-topic-${key}`) {
        syncCategoryFromTopicSelect(`pqc-filter-topic-category-${key}`, `pqc-filter-topic-${key}`, getCatalogRows(moduleKey, "topics"));
      }
      if (shouldRefreshCatalog) await refreshModuleCatalogForSelection(moduleKey, deps, "filter");
      await loadList(moduleKey, deps);
    })().catch(() => {});
  });

  document.addEventListener("click", async (event) => {
    const actionEl = event?.target?.closest?.("[data-pqc-action]");
    if (!actionEl) {
      closePermitRowMenus();
      return;
    }
    event.preventDefault();
    const moduleKey = moduleFromActionElement(actionEl);
    if (!moduleKey) {
      (window as any).showToast?.("ماژول پرمیت برای این عملیات پیدا نشد. صفحه را به‌روزرسانی کنید.", "error");
      return;
    }
    const runtimeFetch = (window as any).fetchWithAuth;
    if (typeof runtimeFetch !== "function") return;
    const deps: PermitQcUiDeps = {
      fetch: runtimeFetch,
      canEdit: () => true,
      showToast: (msg: string, tone = "info") => (window as any).showToast?.(msg, tone),
      cache: (window as any).CACHE || {},
    };
    const action = normalize(actionEl.getAttribute("data-pqc-action"));
    if (action !== "toggle-row-menu") {
      closePermitRowMenus();
    }
    const state = ensureState(moduleKey);
    const permitId = Number(actionEl.getAttribute("data-pqc-id") || 0);

    try {
      if (action === "toggle-row-menu") {
        togglePermitRowMenu(actionEl as HTMLElement);
        return;
      }
      if (action === "refresh") {
        await loadList(moduleKey, deps);
        return;
      }
      if (action === "page-prev" || action === "page-next") {
        const pagination = permitListPaginationState(moduleKey);
        const pageSize = Number(pagination.pageSize || DEFAULT_PERMIT_PAGE_SIZE) || DEFAULT_PERMIT_PAGE_SIZE;
        const pageCount = permitListPageCount(Number(pagination.total || state.total || 0) || 0, pageSize);
        const currentPage = Math.max(1, Number(pagination.page || 1) || 1);
        pagination.page = action === "page-prev"
          ? Math.max(1, currentPage - 1)
          : Math.min(pageCount, currentPage + 1);
        await loadList(moduleKey, deps);
        return;
      }
      if (action === "clear-filters") {
        const key = keyOf(moduleKey);
        [
          `pqc-filter-search-${key}`,
          `pqc-filter-status-${key}`,
          `pqc-filter-project-${key}`,
          `pqc-filter-discipline-${key}`,
          `pqc-filter-topic-category-${key}`,
          `pqc-filter-topic-${key}`,
          `pqc-filter-work-package-${key}`,
        ].forEach((id) => setInputValue(id, ""));
        resetPermitListPage(moduleKey);
        await loadCatalog(moduleKey, deps);
        await loadList(moduleKey, deps);
        return;
      }
      if (action === "drawer-tab") {
        selectPermitDrawerTab(moduleKey, actionEl.getAttribute("data-pqc-tab"));
        return;
      }
      if (action === "open-create") {
        if (!isContractorModule(moduleKey)) {
          deps.showToast?.("Ø³Ø§Ø®Øª Ù¾Ø±Ù…ÛŒØª ÙÙ‚Ø· Ø§Ø² Ù‡Ø§Ø¨ ÙØ±Ù…â€ŒÙ‡Ø§ Ùˆ Ø§Ø¬Ø±Ø§ Ø§Ù†Ø¬Ø§Ù… Ù…ÛŒâ€ŒØ´ÙˆØ¯.", "warning");
          return;
        }
        clearForm(moduleKey);
        await loadCatalog(moduleKey, deps);
        state.selectedPermitId = 0;
        setPermitFormReadonly(moduleKey, false);
        syncPermitDrawerActions(moduleKey, null);
        const title = getElement(`pqc-drawer-title-${keyOf(moduleKey)}`);
        if (title) title.textContent = "پرمیت جدید";
        toggleDrawer(moduleKey, true);
        selectPermitDrawerTab(moduleKey, "summary");
        await previewAssignment(moduleKey, deps).catch(() => {});
        return;
      }
      if (action === "close-drawer") {
        toggleDrawer(moduleKey, false);
        return;
      }
      if (action === "open-print") {
        const id = permitId > 0 ? permitId : Number(state.selectedPermitId || 0);
        await openPermitPrintOptions(moduleKey, id, deps);
        return;
      }
      if (action === "generate-print-preview") {
        const id = Number(state.printOptionsPermitId || state.printPreviewPermitId || state.selectedPermitId || 0);
        const options = collectPermitPrintOptions(moduleKey);
        await openPermitPrintPreview(moduleKey, id, deps, options);
        return;
      }
      if (action === "close-print-preview") {
        closePermitPrintPreview(moduleKey);
        return;
      }
      if (action === "print-preview-print") {
        printPermitPreview(moduleKey);
        return;
      }
      if (action === "print-preview-download") {
        downloadPermitPrintHtml(moduleKey);
        return;
      }
      if (action === "download-attachment") {
        const attachmentId = Number(actionEl.getAttribute("data-pqc-attachment-id") || 0);
        await downloadPermitAttachment(moduleKey, attachmentId, deps);
        return;
      }
      if (action === "preview-assignment") {
        await previewAssignment(moduleKey, deps);
        return;
      }
      if (action === "save-submit") {
        await savePermitForm(moduleKey, deps, true);
        return;
      }
      if (action === "save-form") {
        await savePermitForm(moduleKey, deps, false);
        return;
      }
      if (action === "open-detail" || action === "open-edit") {
        if (permitId <= 0) return;
        await openDetail(moduleKey, permitId, deps);
        return;
      }
      if (action === "submit") {
        if (permitId <= 0) return;
        await dataBridge.submit(permitId, deps);
        await loadList(moduleKey, deps);
        await openDetail(moduleKey, permitId, deps);
        return;
      }
      if (action === "cancel") {
        if (permitId <= 0) return;
        const note = window.prompt("ÛŒØ§Ø¯Ø¯Ø§Ø´Øª Ù„ØºÙˆ (Ø§Ø®ØªÛŒØ§Ø±ÛŒ)", "") || "";
        await dataBridge.cancel(permitId, note, deps);
        await loadList(moduleKey, deps);
        return;
      }
      if (action === "reject-permit") {
        const currentPermit = Number(state.selectedPermitId || 0);
        if (currentPermit <= 0) {
          deps.showToast?.("پرمیت فعال برای رد نهایی پیدا نشد. لطفاً پرمیت را دوباره باز کنید.", "error");
          return;
        }
        const panel = actionEl.closest<HTMLElement>(".permit-qc-permit-decision");
        const noteEl = panel?.querySelector<HTMLTextAreaElement>("[data-pqc-permit-reject-note]");
        const errorEl = panel?.querySelector<HTMLElement>("[data-pqc-permit-reject-error]");
        const setRejectError = (message: string): void => {
          if (errorEl) {
            errorEl.textContent = message;
            errorEl.hidden = !message;
          }
          if (message) noteEl?.focus();
        };
        setRejectError("");
        const note = String(noteEl?.value || "").trim();
        if (!note) {
          const message = "برای رد نهایی پرمیت، علت رد را وارد کنید.";
          setRejectError(message);
          deps.showToast?.(message, "warning");
          return;
        }
        const confirmed = window.confirm("رد نهایی پرمیت گردش را تمام می‌کند و برای موارد قابل اصلاح نباید استفاده شود. ادامه می‌دهید؟");
        if (!confirmed) return;
        try {
          await dataBridge.reject(currentPermit, note, deps);
        } catch (error) {
          const message = reviewErrorMessage(error, "reject");
          setRejectError(message);
          deps.showToast?.(message, "error");
          return;
        }
        deps.showToast?.("پرمیت با یادداشت شما به صورت نهایی رد شد.", "success");
        await loadList(moduleKey, deps);
        await openDetail(moduleKey, currentPermit, deps);
        return;
      }
      if (action === "save-activity-scope") {
        const currentPermit = Number(state.selectedPermitId || 0);
        if (currentPermit <= 0) {
          deps.showToast?.("پرمیت فعال برای ذخیره فعالیت‌های محدوده پیدا نشد.", "warning");
          return;
        }
        const selectedActivityIds = collectPermitActivityScopeSelection(moduleKey);
        try {
          const response = await dataBridge.saveActivities(currentPermit, moduleKey, selectedActivityIds, deps);
          renderPermitActivityScope(moduleKey, response);
        } catch (error) {
          deps.showToast?.(String((error as Error)?.message || "ذخیره فعالیت‌های محدوده ناموفق بود."), "error");
          return;
        }
        deps.showToast?.("فعالیت‌های محدوده کاری پرمیت ذخیره شد.", "success");
        return;
      }
      if (action === "save-contractor-qc") {
        if (!isContractorModule(moduleKey)) {
          deps.showToast?.("QC پیمانکار فقط در هاب پیمانکار قابل ثبت است.", "warning");
          return;
        }
        const stationId = Number(actionEl.getAttribute("data-pqc-station-id") || 0);
        const currentPermit = Number(state.selectedPermitId || 0);
        if (currentPermit <= 0 || stationId <= 0) {
          deps.showToast?.("پرمیت یا ایستگاه مشخص نیست. صفحه را به‌روزرسانی کنید.", "warning");
          return;
        }
        const missingRequired = findMissingRequiredContractorChecks({ actionEl: actionEl as HTMLElement, upper });
        if (missingRequired.length) {
          const preview = missingRequired.slice(0, 3).join("، ");
          const suffix = missingRequired.length > 3 ? ` و ${missingRequired.length - 3} مورد دیگر` : "";
          deps.showToast?.(`QC پیمانکار برای آیتم‌های اجباری تکمیل نشده است: ${preview}${suffix}`, "warning");
          return;
        }
        try {
          await dataBridge.contractorQc(
            currentPermit,
            {
              station_id: stationId,
              checks: collectContractorChecks(actionEl as HTMLElement),
            },
            deps
          );
        } catch (error) {
          deps.showToast?.(String((error as Error)?.message || "ذخیره QC پیمانکار ناموفق بود."), "error");
          return;
        }
        deps.showToast?.("QC پیمانکار برای این ایستگاه ذخیره شد.", "success");
        await openDetail(moduleKey, currentPermit, deps);
        return;
      }
      if (action === "request-inspection") {
        if (!isContractorModule(moduleKey)) {
          deps.showToast?.("ارسال برای بازرسی فقط در هاب پیمانکار قابل انجام است.", "warning");
          return;
        }
        const stationId = Number(actionEl.getAttribute("data-pqc-station-id") || 0);
        const currentPermit = Number(state.selectedPermitId || 0);
        if (currentPermit <= 0 || stationId <= 0) {
          deps.showToast?.("پرمیت یا ایستگاه مشخص نیست. صفحه را به‌روزرسانی کنید.", "warning");
          return;
        }
        const stationCard = actionEl.closest<HTMLElement>(".permit-qc-station-card");
        const missingDocs = Array.from(
          stationCard?.querySelectorAll<HTMLElement>('[data-pqc-required-document-missing="1"]') || []
        )
          .map((item) => String(item.querySelector("strong")?.textContent || "").trim())
          .filter(Boolean);
        if (missingDocs.length) {
          const preview = missingDocs.slice(0, 3).join("، ");
          const suffix = missingDocs.length > 3 ? ` و ${missingDocs.length - 3} مورد دیگر` : "";
          deps.showToast?.(`مدارک الزامی ایستگاه پیوست نشده است: ${preview}${suffix}`, "warning");
          return;
        }
        const note = window.prompt("یادداشت ارسال برای بازرسی (اختیاری)", "") || "";
        try {
          await dataBridge.requestInspection(
            currentPermit,
            {
              station_id: stationId,
              note,
            },
            deps
          );
        } catch (error) {
          deps.showToast?.(String((error as Error)?.message || "ارسال ایستگاه برای بازرسی ناموفق بود."), "error");
          return;
        }
        deps.showToast?.("ایستگاه برای بررسی مشاور ارسال شد.", "success");
        await loadList(moduleKey, deps);
        await openDetail(moduleKey, currentPermit, deps);
        return;
      }
      if (action === "sync-station-checks") {
        const currentPermit = Number(state.selectedPermitId || 0);
        if (currentPermit <= 0) {
          deps.showToast?.("پرمیت فعال برای افزودن کنترل‌های جدید مشخص نیست. لطفاً پرمیت را دوباره باز کنید.", "warning");
          return;
        }
        try {
          const response = await dataBridge.syncStationChecks(currentPermit, moduleKey, deps);
          const sync = asRecord(response.sync);
          const addedCount = Number(sync.added_count || 0);
          const lockedCount = Number(sync.locked_station_count || 0);
          const lockedSuffix = lockedCount > 0 ? `؛ ${lockedCount} ایستگاه تاییدشده دست‌نخورده ماند` : "";
          const updatedStations = asRows(sync.updated_stations);
          const stationPreview = updatedStations
            .slice(0, 5)
            .map((item) => {
              const name = String(item.station_label || item.station_id || "ایستگاه").trim();
              const count = Number(item.added_count || 0);
              return count > 1 ? `${name} (${count})` : name;
            })
            .filter(Boolean)
            .join("، ");
          const moreStations = updatedStations.length > 5 ? ` و ${updatedStations.length - 5} ایستگاه دیگر` : "";
          const stationPart = stationPreview ? `ایستگاه‌های به‌روزشده: ${stationPreview}${moreStations}` : "ایستگاه‌های باز به‌روزرسانی شدند";
          deps.showToast?.(
            addedCount > 0
              ? `${addedCount} آیتم کنترلی اضافه شد. ${stationPart}${lockedSuffix}.`
              : `موردی برای به‌روزرسانی ایستگاه‌های باز نبود${lockedSuffix}.`,
            addedCount > 0 ? "success" : "info"
          );
        } catch (error) {
          deps.showToast?.(String((error as Error)?.message || "افزودن کنترل‌های جدید ناموفق بود."), "error");
          return;
        }
        await openDetail(moduleKey, currentPermit, deps);
        return;
      }
      if (action === "sync-station-documents") {
        const currentPermit = Number(state.selectedPermitId || 0);
        if (currentPermit <= 0) {
          deps.showToast?.("پرمیت فعال برای همگام‌سازی مشخص نیست. لطفاً پرمیت را دوباره باز کنید.", "warning");
          return;
        }
        try {
          const response = await dataBridge.syncStationDocuments(currentPermit, moduleKey, deps);
          const sync = asRecord(response.sync);
          const addedCount = Number(sync.added_count || 0);
          const lockedCount = Number(sync.locked_station_count || 0);
          const lockedSuffix = lockedCount > 0 ? `؛ ${lockedCount} ایستگاه تاییدشده دست‌نخورده ماند` : "";
          deps.showToast?.(
            addedCount > 0
              ? `${addedCount} مدرک QC به ایستگاه‌های باز اضافه شد${lockedSuffix}.`
              : `مدرک QC جدیدی برای ایستگاه‌های باز پیدا نشد${lockedSuffix}.`,
            addedCount > 0 ? "success" : "info"
          );
        } catch (error) {
          deps.showToast?.(String((error as Error)?.message || "همگام‌سازی مدارک QC ناموفق بود."), "error");
          return;
        }
        await openDetail(moduleKey, currentPermit, deps);
        return;
      }
      if (action === "upload-station-document") {
        if (actionEl.getAttribute("data-pqc-uploading") === "1") return;
        if (!isContractorModule(moduleKey)) {
          deps.showToast?.("پیوست مدارک QC ایستگاه از مسیر پیمانکار انجام می‌شود.", "warning");
          return;
        }
        const currentPermit = Number(state.selectedPermitId || 0);
        const stationId = Number(actionEl.getAttribute("data-pqc-station-id") || 0);
        const stationDocumentId = Number(actionEl.getAttribute("data-pqc-station-document-id") || 0);
        if (currentPermit <= 0 || stationId <= 0 || stationDocumentId <= 0) {
          deps.showToast?.("پرمیت، ایستگاه یا مدرک QC مشخص نیست. صفحه را به‌روزرسانی کنید.", "warning");
          return;
        }
        const row = actionEl.closest<HTMLElement>(".permit-qc-station-document");
        const uploadHost = actionEl.closest<HTMLElement>(".permit-qc-station-document-upload");
        const input =
          uploadHost?.querySelector<HTMLInputElement>(`[data-pqc-station-document-file="${stationDocumentId}"]`) ||
          row?.querySelector<HTMLInputElement>(`[data-pqc-station-document-file="${stationDocumentId}"]`);
        const statusEl =
          uploadHost?.querySelector<HTMLElement>("[data-pqc-station-document-upload-status]") ||
          row?.querySelector<HTMLElement>("[data-pqc-station-document-upload-status]");
        const file = input?.files?.[0];
        if (!file) {
          deps.showToast?.("ابتدا فایل مدرک QC را انتخاب کنید.", "warning");
          return;
        }
        if (file.size > MAX_PERMIT_QC_ATTACHMENT_SIZE_BYTES) {
          deps.showToast?.("حداکثر حجم مجاز هر پیوست پرمیت 25 مگابایت است.", "warning");
          return;
        }
        const setUploadState = (isUploading: boolean, message = ""): void => {
          actionEl.setAttribute("data-pqc-uploading", isUploading ? "1" : "0");
          (actionEl as HTMLButtonElement).disabled = isUploading;
          if (input) input.disabled = isUploading;
          row?.classList.toggle("is-uploading", isUploading);
          if (statusEl) {
            statusEl.textContent = message;
            statusEl.hidden = !message;
            statusEl.classList.toggle("is-error", !isUploading && Boolean(message));
          }
          if (isUploading) {
            actionEl.textContent = "در حال بارگذاری...";
          } else {
            actionEl.textContent = "پیوست مدرک";
          }
        };
        const formData = new FormData();
        formData.append("file", file);
        formData.append("file_kind", "qc_document");
        formData.append("station_id", String(stationId));
        formData.append("station_document_id", String(stationDocumentId));
        setUploadState(true, "در حال بارگذاری مدرک...");
        try {
          await dataBridge.uploadAttachment(currentPermit, moduleKey, formData, deps);
        } catch (error) {
          setUploadState(false, "بارگذاری ناموفق بود.");
          deps.showToast?.(String((error as Error)?.message || "بارگذاری مدرک QC ناموفق بود."), "error");
          return;
        }
        if (input) input.value = "";
        deps.showToast?.("مدرک QC ایستگاه پیوست شد.", "success");
        await openDetail(moduleKey, currentPermit, deps);
        return;
      }
      if (action === "review-station") {
        const stationId = Number(actionEl.getAttribute("data-pqc-station-id") || 0);
        const reviewAction = normalize(actionEl.getAttribute("data-pqc-review-action"));
        const currentPermit = Number(state.selectedPermitId || 0);
        if (currentPermit <= 0) {
          deps.showToast?.("پرمیت فعال برای بررسی پیدا نشد. لطفاً پرمیت را دوباره باز کنید.", "error");
          return;
        }
        if (stationId <= 0) {
          deps.showToast?.("ایستگاه کنترل برای بررسی مشخص نیست. لطفاً پرمیت را دوباره باز کنید.", "error");
          return;
        }
        if (!["approve", "return"].includes(reviewAction)) {
          deps.showToast?.("عملیات بررسی پرمیت معتبر نیست.", "error");
          return;
        }
        const stationCard = actionEl.closest<HTMLElement>(".permit-qc-station-card");
        const noteEl = stationCard?.querySelector<HTMLTextAreaElement>("[data-pqc-review-note]");
        const errorEl = stationCard?.querySelector<HTMLElement>("[data-pqc-review-error]");
        const setReviewError = (message: string): void => {
          if (errorEl) {
            errorEl.textContent = message;
            errorEl.hidden = !message;
          }
          if (message) noteEl?.focus();
        };
        setReviewError("");
        if (reviewAction === "approve") {
          const missingRequired = findMissingRequiredReviewChecks({ actionEl: actionEl as HTMLElement, upper });
          if (missingRequired.length) {
            const preview = missingRequired.slice(0, 3).join("، ");
            const suffix = missingRequired.length > 3 ? ` و ${missingRequired.length - 3} مورد دیگر` : "";
            const message = `قبل از تایید، مقدار آیتم‌های اجباری را تکمیل کنید: ${preview}${suffix}`;
            setReviewError(message);
            deps.showToast?.(message, "warning");
            return;
          }
          const rejectedChecks = findRejectedBooleanReviewChecks({ actionEl: actionEl as HTMLElement, upper });
          if (rejectedChecks.length) {
            const preview = rejectedChecks.slice(0, 3).join("، ");
            const suffix = rejectedChecks.length > 3 ? ` و ${rejectedChecks.length - 3} مورد دیگر` : "";
            const message = `برای تایید ایستگاه، آیتم‌های مردود باید اصلاح شوند یا پرمیت عودت داده شود: ${preview}${suffix}`;
            setReviewError(message);
            deps.showToast?.(message, "warning");
            return;
          }
        }
        let note = String(noteEl?.value || "").trim();
        if (reviewAction === "return" && !note) {
          const message = `برای ${reviewActionLabel(reviewAction)} پرمیت، یادداشت بررسی الزامی است.`;
          setReviewError(message);
          deps.showToast?.(message, "warning");
          return;
        }
        if (!note && reviewAction === "approve") {
          note = "";
        }
        const payload = formBridge.buildReviewPayload({
          station_id: stationId,
          action: reviewAction,
          note,
          checks: collectReviewChecks(actionEl as HTMLElement),
        });
        try {
          await dataBridge.review(currentPermit, payload, deps);
        } catch (error) {
          const message = reviewErrorMessage(error, reviewAction);
          setReviewError(message);
          deps.showToast?.(message, "error");
          return;
        }
        deps.showToast?.(reviewSuccessMessage(reviewAction), "success");
        await loadList(moduleKey, deps);
        await openDetail(moduleKey, currentPermit, deps);
        return;
      }
      if (action === "upload-attachment") {
        if (!isContractorModule(moduleKey)) {
          deps.showToast?.("Ø¨Ø§Ø±Ú¯Ø°Ø§Ø±ÛŒ Ù¾ÛŒÙˆØ³Øª Ù¾Ø±Ù…ÛŒØª Ø§Ø² Ù…Ø³ÛŒØ± Ù¾ÛŒÙ…Ø§Ù†Ú©Ø§Ø± Ø§Ù†Ø¬Ø§Ù… Ù…ÛŒâ€ŒØ´ÙˆØ¯.", "warning");
          return;
        }
        const currentPermit = Number(state.selectedPermitId || 0);
        if (currentPermit <= 0) return;
        const input = getElement(`pqc-attachment-file-${keyOf(moduleKey)}`) as HTMLInputElement | null;
        const file = input?.files?.[0];
        if (!file) return;
        if (file.size > MAX_PERMIT_QC_ATTACHMENT_SIZE_BYTES) {
          deps.showToast?.("حداکثر حجم مجاز هر پیوست پرمیت 25 مگابایت است.", "warning");
          return;
        }
        const formData = new FormData();
        formData.append("file", file);
        formData.append("file_kind", "attachment");
        await dataBridge.uploadAttachment(currentPermit, moduleKey, formData, deps);
        await openDetail(moduleKey, currentPermit, deps);
        return;
      }
      if (action === "delete-attachment") {
        if (!isContractorModule(moduleKey)) {
          deps.showToast?.("Ø­Ø°Ù Ù¾ÛŒÙˆØ³Øª Ù¾Ø±Ù…ÛŒØª Ø§Ø² Ù…Ø³ÛŒØ± Ù¾ÛŒÙ…Ø§Ù†Ú©Ø§Ø± Ø§Ù†Ø¬Ø§Ù… Ù…ÛŒâ€ŒØ´ÙˆØ¯.", "warning");
          return;
        }
        const currentPermit = Number(state.selectedPermitId || 0);
        const attachmentId = Number(actionEl.getAttribute("data-pqc-attachment-id") || 0);
        if (currentPermit <= 0 || attachmentId <= 0) return;
        await dataBridge.deleteAttachment(currentPermit, moduleKey, attachmentId, deps);
        await openDetail(moduleKey, currentPermit, deps);
      }
    } catch (error) {
      deps.showToast(String((error as any)?.message || "Ø¹Ù…Ù„ÛŒØ§Øª Ù¾Ø±Ù…ÛŒØª Ù†Ø§Ù…ÙˆÙÙ‚ Ø¨ÙˆØ¯."), "error");
    }
  });

  actionsBound = true;
}

async function initModule(moduleKey: string, deps: PermitQcUiDeps): Promise<boolean> {
  const module = normalize(moduleKey);
  if (!module) return false;
  const roots = document.querySelectorAll(`.permit-qc-root[data-module="${module}"][data-tab="permit-qc"]`);
  if (!roots.length) return false;
  renderModuleShell(module);
  bindActions();
  const state = ensureState(module);
  if (!state.initialized) {
    await loadCatalog(module, deps);
    state.initialized = true;
  }
  await loadList(module, deps);
  return true;
}

async function onTabOpened(moduleKey: string, tabKey: string, deps: PermitQcUiDeps): Promise<boolean> {
  if (normalize(tabKey) !== "permit-qc") return false;
  return initModule(moduleKey, deps);
}

async function initConsultantTemplateSettings(): Promise<boolean> {
  const root = getElement("consultantPermitQcTemplateRoot");
  if (!(root instanceof HTMLElement)) return false;
  renderTemplateSettingsRoot();
  bindTemplateSettingsActions();
  await loadTemplates();
  return true;
}

export function createPermitQcUiBridge(): PermitQcUiBridge {
  return {
    onTabOpened,
    initModule,
    initConsultantTemplateSettings,
  };
}
