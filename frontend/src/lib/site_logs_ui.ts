import { createSiteLogsDataBridge } from "./site_logs_data";
import {
  siteLogAsArray as asArray,
  siteLogAsRecord as asRecord,
  siteLogBoardTitle as boardTitle,
  siteLogGetElement as getElement,
  siteLogGetValue as getValue,
  siteLogKeyOf as keyOf,
  siteLogSetValue as setValue,
} from "./site_logs_dom_helpers";
import {
  activityCodeDatalistOptions as buildActivityCodeDatalistOptions,
  activityCodeTypeaheadHtml as buildActivityCodeTypeaheadHtml,
  activityOptionDatalistOptions as buildActivityOptionDatalistOptions,
  activityCatalogBlock,
  activityOptionLabel,
  activityPickerHtml as buildActivityPickerHtml,
  activityRowFromCatalogItem as buildActivityRowFromCatalogItem,
  activityTitleDatalistOptions as buildActivityTitleDatalistOptions,
  activityTitleTypeaheadHtml as buildActivityTitleTypeaheadHtml,
  matchActivityOption as findActivityOption,
  matchPmsStep as findPmsStep,
  pmsStepTypeaheadHtml as buildPmsStepTypeaheadHtml,
} from "./site_logs_activity_helpers";
import {
  attachmentDownloadUrl,
  attachmentPreviewUrl,
  attachmentSectionCodeForRowSection,
  reportAttachmentFilesDetailHtml as buildReportAttachmentFilesDetailHtml,
  rowAttachmentFilesDetailHtml as buildRowAttachmentFilesDetailHtml,
  rowAttachmentFilesForRow as collectRowAttachmentFilesForRow,
  siteLogPreviewBodyHtml,
  siteLogPreviewType,
  siteLogPreviewUnsupportedMessage,
} from "./site_logs_attachments";
import {
  catalogCodeOptions as buildCatalogCodeOptions,
  catalogDatalistOptions as buildCatalogDatalistOptions,
  catalogDisplayValue,
  catalogLabel as catalogRowsLabel,
  logTypeOptions as buildLogTypeOptions,
  matchCatalogTypeaheadRow,
  optionHtml as buildOptionHtml,
  uniqueSortedValues,
  workflowStatusOptions as buildWorkflowStatusOptions,
  workStatusFilterOptions as buildWorkStatusFilterOptions,
  workStatusOptions as buildWorkStatusOptions,
} from "./site_logs_catalog_helpers";
import {
  materialCatalogMatchForRow as findMaterialCatalogMatchForRow,
  materialFilterOptionHtml as buildMaterialFilterOptionHtml,
  materialFilterSelectHtml as buildMaterialFilterSelectHtml,
  materialFilterValueForRow as resolveMaterialFilterValueForRow,
  materialRowsForFilters as filterMaterialRows,
  materialRowsForRow as filterMaterialRowsForRow,
  materialTitleDatalistOptions as buildMaterialTitleDatalistOptions,
  materialTitleTypeaheadHtml as buildMaterialTitleTypeaheadHtml,
} from "./site_logs_material_helpers";
import {
  autoActivityTodayValueForRow,
  autoCumulativeValueForRow,
  cumulativeTriggerFields,
  initialActivityCumulativeValueForRow,
  previousCumulativeForRow,
} from "./site_logs_cumulative_helpers";
import {
  catalogFieldLabel,
  escHtml,
  formatFaCount,
  formatInputNumber,
  formatNumber,
  normalize,
  searchNeedle,
  textValue,
  toNumber,
  upper,
} from "./site_logs_display";
import { createSiteLogsFormBridge } from "./site_logs_form";
import { createSiteLogsStateBridge } from "./site_logs_state";
import {
  AUTO_CUMULATIVE_SECTION_KINDS,
  SECTION_ATTACHMENT_NOTE_KEYS,
  SECTION_DEFS,
  SECTION_KINDS,
  type FormMode,
  type SectionFieldDef,
  type SectionKind,
} from "./site_logs_sections";
import { createSiteLogReportDetailCard } from "./site_logs_report_detail_card";
import { createSiteLogReportDetailSections } from "./site_logs_report_detail_sections";
import { createSiteLogReportPrintRenderer } from "./site_logs_report_print";
import { createSiteLogReportRenderers } from "./site_logs_report_renderers";
import {
  isMeaningfulSectionRow,
  meaningfulKeysForSection,
  validateRestrictedCatalogRows as validateRestrictedCatalogRowsFromHelpers,
} from "./site_logs_validation_helpers";
import {
  canEditSiteLogField as canEditField,
  isSiteLogGeneralInfoLocked,
  shouldShowSiteLogReturnAction,
  siteLogGeneralInfoControlIds,
  siteLogBoardCapabilities,
  type SiteLogBoardCapabilities,
} from "./site_logs_mode_helpers";
import {
  handleSiteLogWorkflowAction,
  siteLogBoardFilterActionForAction,
  siteLogOpenModeForAction,
  siteLogRowAttachmentSectionForAction,
  siteLogSectionRowActionForAction,
} from "./site_logs_action_helpers";
import { formatShamsiDate, formatShamsiDateTime } from "./persian_datetime";
import { initShamsiDateInputs } from "./shamsi_date_input";

export interface SiteLogsUiDeps {
  fetch: (url: string, init?: RequestInit) => Promise<Response>;
  canEdit: () => boolean;
  showToast: (message: string, type?: string) => void;
  cache: Record<string, unknown>;
}

export interface SiteLogsUiBridge {
  onTabOpened(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps): Promise<boolean>;
  initModule(moduleKey: string, deps: SiteLogsUiDeps): Promise<boolean>;
}

const dataBridge = createSiteLogsDataBridge();
const formBridge = createSiteLogsFormBridge();
const stateBridge = createSiteLogsStateBridge();
const {
  renderDetailPill,
  renderMetaItem,
  renderCompareMetric,
  renderSectionCard,
  renderEmptySection,
  renderSignatureStage,
} = createSiteLogReportRenderers(stateBridge.esc);
const {
  renderApprovalFlow,
  renderManpowerDetail,
  renderEquipmentDetail,
  renderActivityDetail,
  renderMaterialDetail,
  renderIssueDetail,
  renderReportAttachmentDetail,
  renderQcDetail,
} = createSiteLogReportDetailSections({
  esc: stateBridge.esc,
  renderSectionCard,
  renderEmptySection,
  renderSignatureStage,
  rowAttachmentFilesDetailHtml,
  reportAttachmentFilesDetailHtml,
});
const { renderNarrativeSummaryBoxes, renderDetailCardHtml } = createSiteLogReportDetailCard({
  esc: stateBridge.esc,
  projectName,
  statusClass: stateBridge.statusClass,
  renderDetailPill,
  renderMetaItem,
  renderCompareMetric,
  renderApprovalFlow,
  renderManpowerDetail,
  renderEquipmentDetail,
  renderActivityDetail,
  renderMaterialDetail,
  renderIssueDetail,
  renderReportAttachmentDetail,
  renderQcDetail,
});
const { buildSiteLogPrintHtml } = createSiteLogReportPrintRenderer({
  projectName,
  renderNarrativeSummaryBoxes,
});

const rowsByKey: Record<string, Record<string, unknown>[]> = {};
const selectedByKey: Record<string, number> = {};
const loadingByKey: Record<string, boolean> = {};
const boardLoadSeqByKey: Record<string, number> = {};
const debounceTimers: Record<string, number | undefined> = {};
const drawerDirtyByKey: Record<string, boolean> = {};
const modeByKey: Record<string, FormMode> = {};
const shamsiRegistryByKey: Record<string, { syncAll: () => void }> = {};
const detailRowByKey: Record<string, Record<string, unknown>> = {};
const activityOptionsByKey: Record<string, Record<string, unknown>[]> = {};
const attachmentOptionsByKey: Record<string, Record<string, unknown>[]> = {};
const qcSnapshotByKey: Record<string, Record<string, unknown>> = {};
const cumulativeSnapshotByKey: Record<string, Record<string, Record<string, unknown>>> = {};
const asyncSyncSeqByKey: Record<string, number> = {};
const collapsedSectionsByKey: Record<string, boolean> = {};

let catalogCache: Record<string, unknown> | null = null;
let actionsBound = false;
let dualFlowBound = false;
let siteLogAttachmentPreviewObjectUrl = "";

function closeSiteLogRowMenus(exceptMenu: HTMLElement | null = null): void {
  document.querySelectorAll<HTMLElement>(".archive-row-menu.is-open[data-sl-row-menu]").forEach((menu) => {
    if (exceptMenu && menu === exceptMenu) return;
    menu.classList.remove("is-open");
    const trigger = menu.querySelector<HTMLElement>("[data-sl-action='toggle-row-menu']");
    if (trigger) trigger.setAttribute("aria-expanded", "false");
  });
}

function toggleSiteLogRowMenu(triggerEl: HTMLElement): void {
  const menu = triggerEl.closest<HTMLElement>("[data-sl-row-menu]");
  if (!(menu instanceof HTMLElement)) return;
  const willOpen = !menu.classList.contains("is-open");
  closeSiteLogRowMenus(menu);
  menu.classList.toggle("is-open", willOpen);
  triggerEl.setAttribute("aria-expanded", willOpen ? "true" : "false");
}

function boardCapabilities(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps): SiteLogBoardCapabilities {
  return siteLogBoardCapabilities(moduleKey, tabKey, deps.canEdit());
}

function drawerFor(moduleKey: string, tabKey: string): HTMLElement | null {
  return getElement(`sl-drawer-${keyOf(moduleKey, tabKey)}`);
}

function setDrawerDirty(moduleKey: string, tabKey: string, dirty = true): void {
  drawerDirtyByKey[keyOf(moduleKey, tabKey)] = dirty;
}

function openDrawer(moduleKey: string, tabKey: string): void {
  const drawer = drawerFor(moduleKey, tabKey);
  if (!(drawer instanceof HTMLElement)) return;
  drawer.hidden = false;
  drawer.classList.add("is-open");
  document.body.classList.add("ci-drawer-open");
}

function closeDrawer(moduleKey: string, tabKey: string, force = false): boolean {
  const key = keyOf(moduleKey, tabKey);
  if (!force && drawerDirtyByKey[key]) {
    const ok = window.confirm("تغییرات ذخیره نشده‌اند. فرم بسته شود؟");
    if (!ok) return false;
  }
  const drawer = drawerFor(moduleKey, tabKey);
  if (drawer instanceof HTMLElement) {
    drawer.hidden = true;
    drawer.classList.remove("is-open");
  }
  drawerDirtyByKey[key] = false;
  const openCount = document.querySelectorAll(".ci-drawer.is-open").length;
  if (openCount <= 0) document.body.classList.remove("ci-drawer-open");
  return true;
}

function setDrawerTitle(moduleKey: string, tabKey: string, value: string): void {
  const el = getElement(`sl-drawer-title-${keyOf(moduleKey, tabKey)}`);
  if (el) el.textContent = value;
}

function ensureShamsiInputs(moduleKey: string, tabKey: string): void {
  const key = keyOf(moduleKey, tabKey);
  if (shamsiRegistryByKey[key]) {
    shamsiRegistryByKey[key].syncAll();
    return;
  }
  shamsiRegistryByKey[key] = initShamsiDateInputs([`sl-form-log-date-${key}`]);
  shamsiRegistryByKey[key].syncAll();
}

function currentFormMode(moduleKey: string, tabKey: string): FormMode {
  const value = getValue(`sl-form-mode-${keyOf(moduleKey, tabKey)}`) || "create";
  return (value as FormMode) || "create";
}

function sectionRowsKey(section: SectionKind): string {
  if (section === "report_attachment") return "attachment_rows";
  return `${section}_rows`;
}

function sectionBodyId(section: SectionKind, key: string): string {
  return `sl-form-${section}-body-${key}`;
}

function sectionStateKey(key: string, section: SectionKind): string {
  return `${key}:${section}`;
}

function isSectionCollapsed(key: string, section: SectionKind): boolean {
  const stateKey = sectionStateKey(key, section);
  if (collapsedSectionsByKey[stateKey] === undefined) {
    collapsedSectionsByKey[stateKey] = section === "report_attachment";
  }
  return Boolean(collapsedSectionsByKey[stateKey]);
}

function setSectionCollapsed(key: string, section: SectionKind, collapsed: boolean): void {
  collapsedSectionsByKey[sectionStateKey(key, section)] = collapsed;
}

function detailFieldsForSection(section: SectionKind): SectionFieldDef[] {
  return SECTION_DEFS[section].fields.filter((field) => Boolean(field.detail));
}

function mainFieldsForSection(section: SectionKind): SectionFieldDef[] {
  return SECTION_DEFS[section].fields.filter((field) => !field.detail);
}

function rowActionsHtml(
  key: string,
  section: SectionKind,
  row: Record<string, unknown>,
  index: number,
  removable: boolean,
  attachmentEditable: boolean,
  hasDetail = false
): string {
  const files = rowAttachmentFilesForRow(key, section, row, index);
  const fileItems = files.length
    ? files
        .map((item) => {
          const id = Number(item.id || 0);
          const name = String(item.file_name || "").trim() || "file";
          const previewUrl = String(item.preview_url || "").trim() || attachmentPreviewUrl(item);
          const downloadUrl = String(item.download_url || "").trim() || attachmentDownloadUrl(item);
          const previewAction = previewUrl
            ? `<a class="sl-row-file-action" href="${stateBridge.esc(previewUrl)}" data-sl-action="preview-attachment" data-sl-attachment-id="${id}" data-sl-file-name="${stateBridge.esc(name)}">مشاهده</a>`
            : "";
          const downloadAction = downloadUrl
            ? `<a class="sl-row-file-action" href="${stateBridge.esc(downloadUrl)}" download>دانلود</a>`
            : "";
          const deleteAction =
            attachmentEditable && id > 0
              ? `<button type="button" class="sl-row-file-action is-danger" data-sl-action="delete-attachment" data-sl-attachment-id="${id}">حذف</button>`
              : "";
          return `
            <div class="sl-row-file-item" data-sl-attachment-id="${id}">
              <span class="sl-row-file-name">${stateBridge.esc(name)}</span>
              <span class="sl-row-file-actions">${previewAction}${downloadAction}${deleteAction}</span>
            </div>
          `;
        })
        .join("")
    : `<div class="sl-row-menu-empty">پیوستی ثبت نشده است.</div>`;
  const uploadAction = section === "report_attachment" ? "upload-report-attachment-row" : "upload-row-attachment";
  const uploadHtml = attachmentEditable
    ? `
      <div class="sl-row-menu-upload">
        <input class="sl-row-file-input" type="file" multiple data-sl-row-attachment-file="${section}:${index}"${
          section === "report_attachment" ? ` data-sl-report-attachment-file="${index}"` : ""
        }>
        <button type="button" class="archive-row-menu-item" data-sl-action="${uploadAction}" data-sl-section="${section}" data-sl-index="${index}">
          <span class="material-icons-round">upload_file</span><span>بارگذاری پیوست</span>
        </button>
      </div>
    `
    : "";
  const removeHtml = removable
    ? `
      <button type="button" class="archive-row-menu-item text-danger" data-sl-action="remove-row" data-sl-section="${section}" data-sl-index="${index}">
        <span class="material-icons-round">delete</span><span>حذف ردیف</span>
      </button>
    `
    : "";
  const detailHtml = hasDetail
    ? `
      <button type="button" class="archive-row-menu-item" data-sl-action="toggle-row-detail" data-sl-section="${section}" data-sl-index="${index}">
        <span class="material-icons-round">unfold_more</span><span>جزئیات ردیف</span>
      </button>
    `
    : "";
  if (!files.length && !uploadHtml && !removeHtml && !detailHtml) return "-";
  return `
    <div class="archive-row-menu sl-form-row-menu" data-sl-row-menu>
      <button class="btn-archive-icon archive-row-menu-trigger" type="button" title="عملیات" data-sl-action="toggle-row-menu" aria-expanded="false">
        <span class="material-icons-round" style="font-size:18px;">more_vert</span>
      </button>
      <div class="archive-row-menu-dropdown">
        <div class="sl-row-menu-title"><span class="material-icons-round">attach_file</span><span>پیوست‌های ردیف</span></div>
        <div class="sl-row-menu-files">${fileItems}</div>
        ${uploadHtml}
        ${detailHtml}
        ${removeHtml}
      </div>
    </div>
  `;
}

function optionRowsFromCatalog(key: string): Record<string, unknown>[] {
  return asArray(asRecord(catalogCache)[key]);
}

function organizationsFromCatalog(): Record<string, unknown>[] {
  return optionRowsFromCatalog("organizations");
}

function contractsForOrganization(organizationId: unknown): Record<string, unknown>[] {
  const id = Number(organizationId || 0);
  if (id <= 0) return [];
  const match = organizationsFromCatalog().find((row) => Number(row.id || 0) === id);
  return asArray(match?.contracts);
}

function projectBlockLabel(row: Record<string, unknown>): string {
  return String(row.name ?? row.name_p ?? row.name_e ?? row.code ?? "").trim();
}

function blocksForProject(projectCode: unknown): Record<string, unknown>[] {
  const project = upper(projectCode);
  if (!project) return [];
  return optionRowsFromCatalog("blocks").filter((row) => upper(row.project_code) === project);
}

function projectBlockOptions(projectCode: unknown, current = ""): string {
  const normalizedCurrent = String(current ?? "").trim();
  const rows = blocksForProject(projectCode);
  let hasCurrent = false;
  const options = rows
    .map((row) => {
      const label = projectBlockLabel(row);
      if (!label) return "";
      if (label === normalizedCurrent) hasCurrent = true;
      const selected = label === normalizedCurrent ? " selected" : "";
      const code = String(row.code ?? "").trim();
      const display = code && code !== label ? `${code} - ${label}` : label;
      return `<option value="${stateBridge.esc(label)}"${selected}>${stateBridge.esc(display)}</option>`;
    })
    .filter(Boolean)
    .join("");
  const legacy =
    normalizedCurrent && !hasCurrent
      ? `<option value="${stateBridge.esc(normalizedCurrent)}" selected data-legacy-option="1">${stateBridge.esc(
          normalizedCurrent
        )} (مقدار قبلی)</option>`
      : "";
  return `<option value="">بلوک</option>${legacy}${options}`;
}

function syncProjectBlockOptions(moduleKey: string, tabKey: string, current?: unknown): void {
  const key = keyOf(moduleKey, tabKey);
  const select = getElement(`sl-form-contract-block-${key}`);
  if (!(select instanceof HTMLSelectElement)) return;
  const value = current === undefined ? select.value : String(current ?? "").trim();
  select.innerHTML = projectBlockOptions(getValue(`sl-form-project-${key}`), value);
  if (value && Array.from(select.options).some((option) => option.value === value)) {
    select.value = value;
  } else if (!value) {
    select.value = "";
  }
}

function activityOptionsForKey(key: string): Record<string, unknown>[] {
  return asArray(activityOptionsByKey[key]);
}

function activityScopeReady(row: Record<string, unknown>): boolean {
  return Boolean(String(row.block ?? "").trim() && String(row.floor ?? "").trim());
}

function blockAliasSet(row: Record<string, unknown>): Set<string> {
  return new Set(
    [row.code, row.name, row.name_p, row.name_e]
      .map((value) => upper(value))
      .filter(Boolean)
  );
}

function activityBlockMatchesCatalogBlock(key: string, rowBlock: unknown, catalogBlock: unknown): boolean {
  const selected = upper(rowBlock);
  const catalog = upper(catalogBlock);
  if (!catalog) return true;
  if (!selected) return false;
  if (selected === catalog) return true;
  return blocksForProject(getValue(`sl-form-project-${key}`)).some((block) => {
    const aliases = blockAliasSet(block);
    return aliases.has(selected) && aliases.has(catalog);
  });
}

function activityOptionMatchesScope(key: string, item: Record<string, unknown>, row: Record<string, unknown>): boolean {
  if (!activityScopeReady(row)) return false;
  const itemFloor = upper(item.floor);
  const rowFloor = upper(row.floor);
  if (itemFloor && itemFloor !== rowFloor) return false;
  return activityBlockMatchesCatalogBlock(key, row.block, activityCatalogBlock(item));
}

function activityOptionsForRowScope(key: string, row: Record<string, unknown>): Record<string, unknown>[] {
  return activityOptionsForKey(key).filter((item) => activityOptionMatchesScope(key, item, row));
}

function attachmentOptionsForKey(key: string): Record<string, unknown>[] {
  return asArray(attachmentOptionsByKey[key]);
}

function rowAttachmentFilesForRow(key: string, section: SectionKind, row: Record<string, unknown>, index: number): Record<string, unknown>[] {
  return collectRowAttachmentFilesForRow(attachmentOptionsForKey(key), section, row, index);
}

function rowAttachmentFilesDetailHtml(row: Record<string, unknown>): string {
  return buildRowAttachmentFilesDetailHtml(row, stateBridge.esc);
}

function reportAttachmentFilesDetailHtml(row: Record<string, unknown>): string {
  return buildReportAttachmentFilesDetailHtml(row, stateBridge.esc);
}

function rowAttachmentFileCellHtml(
  key: string,
  section: SectionKind,
  row: Record<string, unknown>,
  index: number,
  editable: boolean
): string {
  const files = rowAttachmentFilesForRow(key, section, row, index);
  const count = files.length;
  const statusClass = count > 0 ? "has-files" : "is-empty";
  const label = count > 0 ? `${formatFaCount(count)} فایل` : "بدون پیوست";
  return `
    <td class="sl-row-file-status-cell" data-sl-col-label="فایل‌ها">
      <span class="sl-row-file-status ${statusClass}" data-sl-file-status="${section}:${index}" title="${stateBridge.esc(label)}">
        <span class="material-icons-round">attach_file</span>
        <span>${stateBridge.esc(label)}</span>
      </span>
    </td>
  `;
}

function reportAttachmentFileCellHtml(
  key: string,
  row: Record<string, unknown>,
  index: number,
  editable: boolean
): string {
  return rowAttachmentFileCellHtml(key, "report_attachment", row, index, editable);
}

function sectionAttachmentCount(key: string, section: SectionKind, rows: Record<string, unknown>[]): number {
  return rows.reduce((sum, row, index) => sum + rowAttachmentFilesForRow(key, section, row, index).length, 0);
}

function sectionFileStateLabel(sectionEl: HTMLElement | null, fileCount: number): { label: string; className: string } {
  const hasError = Boolean(sectionEl?.querySelector?.(".sl-row-file-status.is-error"));
  const hasPending = Boolean(sectionEl?.querySelector?.(".sl-row-file-status.is-pending"));
  if (hasError) return { label: "خطای آپلود", className: "is-error" };
  if (hasPending) return { label: "در انتظار آپلود", className: "is-pending" };
  if (fileCount > 0) return { label: `${formatFaCount(fileCount)} فایل`, className: "has-files" };
  return { label: "بدون پیوست", className: "is-empty" };
}

function setRowFileStatus(moduleKey: string, tabKey: string, section: SectionKind, index: number, state: "pending" | "error" | "clear"): void {
  const key = keyOf(moduleKey, tabKey);
  const badge = document.querySelector<HTMLElement>(`[data-sl-file-status="${section}:${index}"]`);
  if (!(badge instanceof HTMLElement)) return;
  badge.classList.remove("is-pending", "is-error", "has-files", "is-empty");
  if (state === "pending") {
    badge.classList.add("is-pending");
    badge.title = "در انتظار آپلود";
    const label = badge.querySelector<HTMLElement>("span:last-child");
    if (label) label.textContent = "در انتظار آپلود";
  } else if (state === "error") {
    badge.classList.add("is-error");
    badge.title = "خطای آپلود";
    const label = badge.querySelector<HTMLElement>("span:last-child");
    if (label) label.textContent = "خطای آپلود";
  } else {
    const rows = collectSectionRows(moduleKey, tabKey, section);
    const files = rowAttachmentFilesForRow(key, section, rows[index] || {}, index);
    const fileLabel = files.length ? `${formatFaCount(files.length)} فایل` : "بدون پیوست";
    badge.classList.add(files.length ? "has-files" : "is-empty");
    badge.title = fileLabel;
    const label = badge.querySelector<HTMLElement>("span:last-child");
    if (label) label.textContent = fileLabel;
  }
  updateSectionChrome(moduleKey, tabKey, section);
}

function qcSnapshotForKey(key: string): Record<string, unknown> {
  return asRecord(qcSnapshotByKey[key]);
}

function contractLabel(row: Record<string, unknown>): string {
  const number = String(row.contract_number ?? "").trim();
  const subject = String(row.subject ?? "").trim();
  const parts = [number, subject].filter(Boolean);
  return parts.join(" | ");
}

function contractSubjectLabel(row: Record<string, unknown>): string {
  return String(row.subject ?? "").trim() || String(row.contract_number ?? "").trim() || "قرارداد بدون موضوع";
}

function selectedContractFromValue(
  organizationId: unknown,
  organizationContractId: unknown,
  contractNumber?: unknown
): Record<string, unknown> | null {
  const currentId = Number(organizationContractId || 0);
  const currentNumber = String(contractNumber ?? "").trim();
  const contracts = contractsForOrganization(organizationId);
  if (currentId > 0) {
    const direct = contracts.find((row) => Number(row.id || 0) === currentId);
    if (direct) return direct;
  }
  if (!currentNumber) return null;
  return contracts.find((row) => String(row.contract_number ?? "").trim() === currentNumber) || null;
}

function syncSelectedContractSnapshot(moduleKey: string, tabKey: string): Record<string, unknown> | null {
  const key = keyOf(moduleKey, tabKey);
  const organizationId = getValue(`sl-form-organization-${key}`);
  const contractId = getValue(`sl-form-contract-subject-${key}`);
  const fallbackNumber = getValue(`sl-form-contract-number-${key}`);
  const fallbackSubject =
    String((getElement(`sl-form-contract-subject-${key}`) as HTMLSelectElement | null)?.dataset.contractSubject || "").trim();
  const contract = selectedContractFromValue(organizationId, contractId, fallbackNumber);
  const contractNumber = contract ? String(contract.contract_number ?? "").trim() : fallbackNumber;
  const contractSubject = contract ? String(contract.subject ?? "").trim() : fallbackSubject;
  setValue(`sl-form-contract-number-${key}`, contractNumber);
  const select = getElement(`sl-form-contract-subject-${key}`);
  if (select instanceof HTMLSelectElement) {
    select.dataset.contractSubject = contractSubject;
  }
  return contract;
}

function syncOrganizationContractSubjectOptions(
  moduleKey: string,
  tabKey: string,
  values?: {
    organizationContractId?: unknown;
    contractNumber?: unknown;
    contractSubject?: unknown;
  }
): void {
  const key = keyOf(moduleKey, tabKey);
  const select = getElement(`sl-form-contract-subject-${key}`);
  if (!(select instanceof HTMLSelectElement)) return;
  const currentContractId = Number((values?.organizationContractId ?? getValue(`sl-form-contract-subject-${key}`)) || 0);
  const currentNumber = String(values?.contractNumber ?? getValue(`sl-form-contract-number-${key}`) ?? "").trim();
  const currentSubject =
    String(
      values?.contractSubject ??
        select.dataset.contractSubject ??
        ""
    ).trim();
  const organizationId = getValue(`sl-form-organization-${key}`);
  const contracts = contractsForOrganization(organizationId);
  let hasCurrent = false;
  const options = [`<option value="">موضوع قرارداد</option>`]
    .concat(
      contracts.map((row) => {
        const value = Number(row.id || 0);
        if (value <= 0) return "";
        if (value === currentContractId) hasCurrent = true;
        const selected = value === currentContractId ? " selected" : "";
        return `<option value="${value}"${selected}>${stateBridge.esc(contractLabel(row) || contractSubjectLabel(row))}</option>`;
      })
    )
    .filter(Boolean);
  if ((currentContractId > 0 || currentNumber) && !hasCurrent) {
    const legacyValue = currentContractId > 0 ? String(currentContractId) : "";
    const legacyLabel = currentSubject || currentNumber || "قرارداد قبلی";
    options.push(`<option value="${stateBridge.esc(legacyValue)}" selected>${stateBridge.esc(legacyLabel)} (مقدار قبلی)</option>`);
  }
  select.innerHTML = options.join("");
  if (currentContractId > 0) {
    select.value = String(currentContractId);
  } else if (!currentNumber) {
    select.value = "";
  }

  const contract = selectedContractFromValue(organizationId, select.value, currentNumber);
  setValue(`sl-form-contract-number-${key}`, contract ? contract.contract_number : currentNumber || "");
  select.dataset.contractSubject = contract ? String(contract.subject ?? "").trim() : currentSubject || "";
}

function boardFilterContractRows(organizationId: unknown): Record<string, unknown>[] {
  const orgId = Number(organizationId || 0);
  if (orgId > 0) return contractsForOrganization(orgId);
  return organizationsFromCatalog().flatMap((org) => {
    const orgName = String(org.name ?? "").trim();
    return asArray(org.contracts).map((contract) => ({ ...asRecord(contract), organization_name: orgName }));
  });
}

function boardFilterContractLabel(row: Record<string, unknown>, includeOrganization = false): string {
  const label = contractLabel(row) || contractSubjectLabel(row);
  const orgName = includeOrganization ? String(row.organization_name ?? "").trim() : "";
  return [label, orgName].filter(Boolean).join(" - ");
}

function boardFilterContractOptions(organizationId: unknown, current = ""): string {
  const normalizedCurrent = String(current ?? "").trim();
  const includeOrganization = Number(organizationId || 0) <= 0;
  const options = boardFilterContractRows(organizationId)
    .map((row) => {
      const value = String(row.id ?? "").trim();
      if (!value) return "";
      const selected = value === normalizedCurrent ? " selected" : "";
      return `<option value="${stateBridge.esc(value)}"${selected}>${stateBridge.esc(
        boardFilterContractLabel(row, includeOrganization)
      )}</option>`;
    })
    .filter(Boolean)
    .join("");
  return `<option value="">همه قراردادها</option>${options}`;
}

function syncBoardContractFilterOptions(moduleKey: string, tabKey: string): void {
  const key = keyOf(moduleKey, tabKey);
  const select = getElement(`sl-filter-contract-${key}`);
  if (!(select instanceof HTMLSelectElement)) return;
  const organizationId = getValue(`sl-filter-organization-${key}`);
  const current = select.value;
  select.innerHTML = boardFilterContractOptions(organizationId, current);
  if (current && !Array.from(select.options).some((option) => option.value === current)) {
    select.value = "";
  }
}

function optionHtml(
  rows: Record<string, unknown>[],
  valueKey: string,
  labelKey: string,
  placeholder: string,
  current = "",
  fallbackLabel = ""
): string {
  return buildOptionHtml(rows, valueKey, labelKey, placeholder, current, fallbackLabel, stateBridge.esc);
}

function workStatusOptions(current = "ACTIVE"): string {
  return buildWorkStatusOptions(optionRowsFromCatalog("work_statuses"), current, stateBridge.esc);
}

function workStatusFilterOptions(current = ""): string {
  return buildWorkStatusFilterOptions(optionRowsFromCatalog("work_statuses"), current, stateBridge.esc);
}

function workflowStatusOptions(current = "DRAFT"): string {
  return buildWorkflowStatusOptions(optionRowsFromCatalog("workflow_statuses"), current, stateBridge.esc);
}

function logTypeOptions(current = "DAILY"): string {
  return buildLogTypeOptions(optionRowsFromCatalog("log_types"), current, stateBridge.esc);
}

function catalogCodeOptions(catalogKey: string, current = "", placeholder = "انتخاب..."): string {
  return buildCatalogCodeOptions(optionRowsFromCatalog(catalogKey), current, placeholder, stateBridge.esc);
}

function uniqueActivityCatalogValues(
  rows: Record<string, unknown>[],
  valueForRow: (row: Record<string, unknown>) => unknown,
  labelForValue?: (value: string) => string
): Record<string, unknown>[] {
  const seen = new Map<string, Record<string, unknown>>();
  rows.forEach((row) => {
    const value = String(valueForRow(row) ?? "").trim();
    if (!value) return;
    const key = searchNeedle(value);
    if (!seen.has(key)) {
      seen.set(key, { value, label: labelForValue ? labelForValue(value) : value });
    }
  });
  return Array.from(seen.values()).sort((a, b) => String(a.label || a.value).localeCompare(String(b.label || b.value), "fa"));
}

function floorCatalogDisplayLabel(value: string): string {
  const target = upper(value);
  const row = optionRowsFromCatalog("floor_catalog").find((item) => {
    const candidates = [item.value, item.code, item.label, item.name, item.name_p, item.name_e].map((candidate) => upper(candidate));
    return candidates.includes(target);
  });
  const label = String(row?.label ?? row?.name_p ?? row?.name_e ?? row?.name ?? "").trim();
  return label && upper(label) !== target ? `${label} - ${value}` : value;
}

function activityBlockRowsForField(key: string): Record<string, unknown>[] {
  return uniqueActivityCatalogValues(activityOptionsForKey(key), (row) => activityCatalogBlock(row));
}

function activityFloorRowsForField(key: string, row?: Record<string, unknown>): Record<string, unknown>[] {
  const selectedBlock = String(row?.block ?? "").trim();
  const rows = selectedBlock
    ? activityOptionsForKey(key).filter((item) => activityBlockMatchesCatalogBlock(key, selectedBlock, activityCatalogBlock(item)))
    : activityOptionsForKey(key);
  return uniqueActivityCatalogValues(rows, (item) => item.floor, floorCatalogDisplayLabel);
}

function locationFloorValueForField(fieldKey: string, row?: Record<string, unknown>): string {
  if (!row) return "";
  if (fieldKey === "work_location") return upper(row.work_floor);
  if (fieldKey === "consumption_location") return upper(row.consumption_floor);
  if (fieldKey === "location") return upper(row.floor);
  return "";
}

function locationRowsForField(key: string, field: SectionFieldDef, row?: Record<string, unknown>): Record<string, unknown>[] {
  const projectCode = upper(getValue(`sl-form-project-${key}`));
  const selectedFloor = locationFloorValueForField(field.key, row);
  return optionRowsFromCatalog("location_catalog").filter((item) => {
    if (upper(item.project_code) !== projectCode) return false;
    const itemFloor = upper(item.floor_code);
    return !selectedFloor || !itemFloor || itemFloor === selectedFloor;
  });
}

function optionRowsForField(key: string, field: SectionFieldDef, row?: Record<string, unknown>): Record<string, unknown>[] {
  if (field.catalog === "__report_attachment_links__") {
    return attachmentOptionsForKey(key);
  }
  if (field.catalog === "activity_blocks") {
    return activityBlockRowsForField(key);
  }
  if (field.catalog === "activity_floors") {
    return activityFloorRowsForField(key, row);
  }
  if (field.catalog === "location_catalog") {
    return locationRowsForField(key, field, row);
  }
  if (field.catalog === "blocks") {
    const projectCode = upper(getValue(`sl-form-project-${key}`));
    return optionRowsFromCatalog(field.catalog).filter((row) => upper(row.project_code) === projectCode);
  }
  return field.catalog ? optionRowsFromCatalog(field.catalog) : [];
}

function catalogDatalistOptions(rows: Record<string, unknown>[], valueKey: string, labelKey: string): string {
  return buildCatalogDatalistOptions(rows, valueKey, labelKey, stateBridge.esc);
}

function materialCatalogRows(): Record<string, unknown>[] {
  return optionRowsFromCatalog("material_catalog");
}

function materialCatalogMatchForRow(row: Record<string, unknown>): Record<string, unknown> | null {
  return findMaterialCatalogMatchForRow(materialCatalogRows(), row);
}

function materialFilterValueForRow(row: Record<string, unknown>, filterKey: "category" | "main_group"): string {
  return resolveMaterialFilterValueForRow(materialCatalogRows(), row, filterKey);
}

function materialRowsForFilters(category: unknown, mainGroup: unknown): Record<string, unknown>[] {
  return filterMaterialRows(materialCatalogRows(), category, mainGroup);
}

function materialRowsForRow(row: Record<string, unknown>): Record<string, unknown>[] {
  return filterMaterialRowsForRow(materialCatalogRows(), row);
}

function materialRowsForRowElement(rowEl: HTMLElement | null): Record<string, unknown>[] {
  if (!(rowEl instanceof HTMLElement)) return materialCatalogRows();
  const category = String(
    rowEl.querySelector<HTMLSelectElement>('select[data-sl-material-filter="category"]')?.value || ""
  ).trim();
  const mainGroup = String(
    rowEl.querySelector<HTMLSelectElement>('select[data-sl-material-filter="main_group"]')?.value || ""
  ).trim();
  return materialRowsForFilters(category, mainGroup);
}

function materialFilterOptionHtml(values: string[], placeholder: string, current = ""): string {
  return buildMaterialFilterOptionHtml(values, placeholder, current, stateBridge.esc);
}

function materialFilterSelectHtml(
  field: SectionFieldDef,
  row: Record<string, unknown>,
  disabled: string
): string {
  return buildMaterialFilterSelectHtml(field, materialCatalogRows(), row, disabled, stateBridge.esc);
}

function materialTitleDatalistForRowElement(rowEl: HTMLElement | null): string {
  return buildMaterialTitleDatalistOptions(materialRowsForRowElement(rowEl), stateBridge.esc);
}

function syncMaterialTitleDatalist(rowEl: HTMLElement | null): void {
  if (!(rowEl instanceof HTMLElement)) return;
  const input = rowEl.querySelector<HTMLInputElement>(
    'input[data-sl-typeahead="catalog"][data-sl-catalog="material_catalog"][data-sl-target-field="title"]'
  );
  const listId = input?.getAttribute("list") || "";
  const list = listId ? getElement(listId) : null;
  if (list instanceof HTMLDataListElement) {
    list.innerHTML = materialTitleDatalistForRowElement(rowEl);
  }
}

function syncMaterialMainGroupOptions(rowEl: HTMLElement | null): void {
  if (!(rowEl instanceof HTMLElement)) return;
  const categorySelect = rowEl.querySelector<HTMLSelectElement>('select[data-sl-material-filter="category"]');
  const groupSelect = rowEl.querySelector<HTMLSelectElement>('select[data-sl-material-filter="main_group"]');
  if (!(groupSelect instanceof HTMLSelectElement)) return;
  const current = String(groupSelect.value || "").trim();
  const values = uniqueSortedValues(materialRowsForFilters(categorySelect?.value || "", ""), "main_group");
  groupSelect.innerHTML = materialFilterOptionHtml(values, "گروه اصلی", current);
  if (current && !values.some((value) => searchNeedle(value) === searchNeedle(current))) {
    groupSelect.value = "";
  }
}

function setMaterialFilterSelectValue(rowEl: HTMLElement | null, filterKey: "category" | "main_group", value: unknown): void {
  if (!(rowEl instanceof HTMLElement)) return;
  const select = rowEl.querySelector<HTMLSelectElement>(`select[data-sl-material-filter="${filterKey}"]`);
  if (select instanceof HTMLSelectElement) {
    select.value = String(value ?? "").trim();
  }
}

function clearMaterialCatalogSelection(rowEl: HTMLElement | null): void {
  if (!(rowEl instanceof HTMLElement)) return;
  setRowFieldValue(rowEl, "material_code", "");
  setRowFieldValue(rowEl, "title", "");
  setRowFieldValue(rowEl, "unit", "");
  const titleInput = rowEl.querySelector<HTMLInputElement>(
    'input[data-sl-typeahead="catalog"][data-sl-catalog="material_catalog"][data-sl-target-field="title"]'
  );
  if (titleInput instanceof HTMLInputElement) titleInput.title = "";
}

function handleMaterialFilterChange(select: HTMLSelectElement): void {
  const rowEl = select.closest("tr[data-sl-row-index], tr[data-sl-row-detail-for]") as HTMLElement | null;
  if (!(rowEl instanceof HTMLElement)) return;
  if (String(select.dataset.slMaterialFilter || "") === "category") {
    syncMaterialMainGroupOptions(rowEl);
  }
  clearMaterialCatalogSelection(rowEl);
  syncMaterialTitleDatalist(rowEl);
}

function materialCatalogUnitValue(row: Record<string, unknown>): string {
  return String(row.unit ?? row.default_unit ?? "").trim();
}

function activityOptionDatalistOptions(key: string): string {
  return buildActivityOptionDatalistOptions(activityOptionsForKey(key), stateBridge.esc);
}

function activityTitleDatalistOptions(key: string, row?: Record<string, unknown>): string {
  const rows = row ? activityOptionsForRowScope(key, row) : activityOptionsForKey(key);
  return buildActivityTitleDatalistOptions(rows, stateBridge.esc);
}

function activityCodeDatalistOptions(key: string, row?: Record<string, unknown>): string {
  const rows = row ? activityOptionsForRowScope(key, row) : activityOptionsForKey(key);
  return buildActivityCodeDatalistOptions(rows, stateBridge.esc);
}

function matchActivityOption(
  key: string,
  query: unknown,
  exactOnly = false,
  row?: Record<string, unknown>
): Record<string, unknown> | null {
  const rows = row ? activityOptionsForRowScope(key, row) : activityOptionsForKey(key);
  return findActivityOption(rows, query, exactOnly);
}

function pmsStepTypeaheadHtml(
  key: string,
  row: Record<string, unknown>,
  disabled: string,
  listScope: string,
  fieldKey = "pms_step_code"
): string {
  return buildPmsStepTypeaheadHtml(activityOptionsForKey(key), key, row, disabled, listScope, stateBridge.esc, fieldKey);
}

function activityTitleTypeaheadHtml(key: string, row: Record<string, unknown>, disabled: string, listScope: string): string {
  return buildActivityTitleTypeaheadHtml(activityOptionsForRowScope(key, row), key, row, disabled, listScope, stateBridge.esc);
}

function activityCodeTypeaheadHtml(key: string, row: Record<string, unknown>, disabled: string, listScope: string): string {
  return buildActivityCodeTypeaheadHtml(activityOptionsForRowScope(key, row), key, row, disabled, listScope, stateBridge.esc);
}

function activityPickerHtml(key: string): string {
  return buildActivityPickerHtml(activityOptionsForKey(key), key, stateBridge.esc);
}

function sectionTableHtml(section: SectionKind, key: string): string {
  const def = SECTION_DEFS[section];
  const mainFields = mainFieldsForSection(section);
  const header = mainFields
    .map((field) => `<th>${stateBridge.esc(field.label)}</th>`)
    .join("");
  const addButtonLabel = def.addButtonLabel || "افزودن ردیف";
  const collapsed = isSectionCollapsed(key, section);
  const sectionLabel = stateBridge.esc(def.title);
  return `
    <section id="sl-section-${section}-${key}" class="ci-form-section sl-form-section${collapsed ? " is-collapsed" : ""}" data-sl-section-wrap="${section}">
      <div class="sl-section-header">
        <div class="sl-section-heading">
          <button type="button" class="btn-archive-icon sl-section-toggle" data-sl-action="toggle-section" data-sl-section="${section}" aria-expanded="${collapsed ? "false" : "true"}" title="${collapsed ? "باز کردن بخش" : "بستن بخش"}">
            <span class="material-icons-round">${collapsed ? "keyboard_arrow_down" : "keyboard_arrow_up"}</span>
          </button>
          <h4 class="module-crud-form-title">${sectionLabel}</h4>
          <span id="sl-section-count-${section}-${key}" class="sl-section-badge">۰ ردیف</span>
          <span id="sl-section-files-${section}-${key}" class="sl-section-file-badge is-empty">بدون پیوست</span>
        </div>
        <div class="sl-section-actions">
          <button type="button" class="btn-archive-icon" data-sl-action="copy-last-row" data-sl-section="${section}" title="کپی ردیف قبلی">
            <span class="material-icons-round">content_copy</span>
          </button>
          <button type="button" class="btn-archive-icon" data-sl-action="add-row" data-sl-section="${section}">${stateBridge.esc(addButtonLabel)}</button>
        </div>
      </div>
      <div id="sl-section-content-${section}-${key}" class="sl-section-content"${collapsed ? " hidden" : ""}>
        ${def.toolbar === "activity-picker" ? activityPickerHtml(key) : ""}
        <div class="module-crud-table-wrap">
          <table class="module-crud-table sl-row-table">
            <thead>
              <tr>${header}<th>عملیات</th></tr>
            </thead>
            <tbody id="${sectionBodyId(section, key)}"></tbody>
          </table>
        </div>
      </div>
    </section>
  `;
}

function formAnchorBarHtml(key: string): string {
  const items = [
    ["base", "اطلاعات اصلی"],
    ["summary", "خلاصه مدیریت"],
    ["manpower", "منابع"],
    ["activity", "فعالیت‌ها"],
    ["material", "مصالح"],
    ["issue", "موانع"],
    ["qc", "QC"],
    ["report_attachment", "پیوست‌ها"],
  ];
  return `
    <nav class="sl-form-anchor-bar" aria-label="دسترسی سریع فرم">
      ${items
        .map(
          ([target, label]) => `
            <button type="button" class="sl-form-anchor" data-sl-action="jump-section" data-sl-target="${target}">
              ${stateBridge.esc(label)}
            </button>
          `
        )
        .join("")}
    </nav>
  `;
}

function catalogTypeaheadHtml(
  key: string,
  field: SectionFieldDef,
  row: Record<string, unknown>,
  disabled: string,
  listScope: string
): string {
  const valueKey = field.catalogValueKey || "code";
  const labelKey = field.catalogLabelKey || "label";
  const rows = optionRowsForField(key, field, row);
  const rawValue = String(row[field.key] ?? "");
  const useHiddenStoredValue = valueKey !== "label";
  const display = catalogDisplayValue(rawValue, rows, valueKey, labelKey, useHiddenStoredValue);
  const listId = `sl-catalog-list-${key}-${listScope}-${field.key}`;
  const commonAttrs = `data-sl-catalog="${stateBridge.esc(
    field.catalog || ""
  )}" data-sl-value-key="${stateBridge.esc(valueKey)}" data-sl-label-key="${stateBridge.esc(
    labelKey
  )}" data-sl-target-field="${stateBridge.esc(field.key)}"`;
  const options = catalogDatalistOptions(rows, valueKey, labelKey);
  const placeholder = rows.length ? `جستجو و انتخاب ${field.label}` : `برای ${field.label} کاتالوگی تعریف نشده است`;
  if (useHiddenStoredValue) {
    return `
      <div class="sl-typeahead-control">
        <input type="hidden" class="sl-row-input" data-sl-field="${stateBridge.esc(field.key)}" value="${stateBridge.esc(rawValue)}">
        <input class="module-crud-input sl-typeahead-input" type="text" list="${stateBridge.esc(listId)}" value="${stateBridge.esc(
          display || rawValue
        )}" data-sl-typeahead="catalog" ${commonAttrs}${disabled} placeholder="${stateBridge.esc(placeholder)}">
        <datalist id="${stateBridge.esc(listId)}">${options}</datalist>
      </div>
    `;
  }
  return `
    <div class="sl-typeahead-control">
      <input class="module-crud-input sl-row-input sl-typeahead-input" data-sl-field="${stateBridge.esc(
        field.key
      )}" type="text" list="${stateBridge.esc(listId)}" value="${stateBridge.esc(display || rawValue)}" data-sl-typeahead="catalog" ${commonAttrs}${disabled} placeholder="${stateBridge.esc(
        placeholder
  )}">
      <datalist id="${stateBridge.esc(listId)}">${options}</datalist>
    </div>
  `;
}

function catalogSelectHtml(
  key: string,
  field: SectionFieldDef,
  row: Record<string, unknown>,
  disabled: string
): string {
  const valueKey = field.catalogValueKey || "code";
  const labelKey = field.catalogLabelKey || "label";
  const rows = optionRowsForField(key, field, row);
  const rawValue = String(row[field.key] ?? "").trim();
  const hasCurrent = rows.some((item) => String(item[valueKey] ?? "").trim() === rawValue);
  const commonAttrs = `data-sl-catalog-select="1" data-sl-catalog="${stateBridge.esc(
    field.catalog || ""
  )}" data-sl-value-key="${stateBridge.esc(valueKey)}" data-sl-label-key="${stateBridge.esc(
    labelKey
  )}" data-sl-target-field="${stateBridge.esc(field.key)}"`;
  const options = rows
    .map((item) => {
      const value = String(item[valueKey] ?? "").trim();
      if (!value) return "";
      const label = String(item[labelKey] ?? value).trim() || value;
      const selected = value === rawValue ? " selected" : "";
      return `<option value="${stateBridge.esc(value)}"${selected}>${stateBridge.esc(label)}</option>`;
    })
    .filter(Boolean)
    .join("");
  const legacy =
    rawValue && !hasCurrent
      ? `<option value="${stateBridge.esc(rawValue)}" selected data-legacy-option="1">${stateBridge.esc(
          rawValue
        )} (مقدار قبلی)</option>`
      : "";
  const placeholder = rows.length ? field.label : `برای ${field.label} کاتالوگی تعریف نشده است`;
  return `<select class="module-crud-select sl-row-input" data-sl-field="${stateBridge.esc(
    field.key
  )}" ${commonAttrs}${disabled}><option value="">${stateBridge.esc(placeholder)}</option>${legacy}${options}</select>`;
}

function materialTitleTypeaheadHtml(
  key: string,
  field: SectionFieldDef,
  row: Record<string, unknown>,
  disabled: string,
  listScope: string
): string {
  return buildMaterialTitleTypeaheadHtml(materialCatalogRows(), key, field.key, row, disabled, listScope, stateBridge.esc);
}

function activityScopeLockAttrs(row: Record<string, unknown>, disabled: string): string {
  if (disabled) return disabled;
  if (activityScopeReady(row)) return "";
  return ' disabled title="برای انتخاب کد فعالیت، ابتدا بلوک و طبقه را انتخاب کنید"';
}

function activityCumulativeTooltipTitle(key: string, row: Record<string, unknown>): string {
  const hasScope = Boolean(upper(row.activity_code) && String(row.block ?? "").trim() && String(row.floor ?? "").trim());
  if (!hasScope) return "برای نمایش تجمعی قبلی، ابتدا کد فعالیت، بلوک و طبقه را انتخاب کنید.";
  const previousValue = previousCumulativeForRow(cumulativeSnapshotByKey[key], "activity", row);
  return `تجمعی قبلی تا قبل از این گزارش: ${formatInputNumber(previousValue) || "0"}`;
}

function rowFieldTooltipTitle(
  key: string,
  section: SectionKind | undefined,
  field: SectionFieldDef,
  row: Record<string, unknown>
): string {
  if (section === "activity" && field.key === "cumulative_quantity") {
    return activityCumulativeTooltipTitle(key, row);
  }
  return "";
}

function rowFieldControlHtml(
  key: string,
  section: SectionKind | undefined,
  field: SectionFieldDef,
  row: Record<string, unknown>,
  disabled: string,
  listScope = "main"
): string {
  const rawValue = String(row[field.key] ?? "");
  if (field.key === "pms_step_code" || field.key === "supervisor_pms_step_code") {
    return pmsStepTypeaheadHtml(key, row, disabled, listScope, field.key);
  }
  if (field.activityCode) {
    return activityCodeTypeaheadHtml(key, row, activityScopeLockAttrs(row, disabled), listScope);
  }
  if (field.activityTitle) {
    return activityTitleTypeaheadHtml(key, row, activityScopeLockAttrs(row, disabled), listScope);
  }
  if (field.materialFilter) {
    return materialFilterSelectHtml(field, row, disabled);
  }
  if (field.catalog === "material_catalog" && field.key === "title") {
    return materialTitleTypeaheadHtml(key, field, row, disabled, listScope);
  }
  if (field.catalog && field.catalogControl === "select") {
    return catalogSelectHtml(key, field, row, disabled);
  }
  if (field.catalog) {
    return catalogTypeaheadHtml(key, field, row, disabled, listScope);
  }
  if (field.options?.length) {
    const hasRawValue = !rawValue || field.options.some((option) => String(option.value) === rawValue);
    const options = field.options
      .map((option) => {
        const selected = String(option.value) === rawValue ? " selected" : "";
        return `<option value="${stateBridge.esc(option.value)}"${selected}>${stateBridge.esc(option.label)}</option>`;
      })
      .join("");
    const legacy = hasRawValue
      ? ""
      : `<option value="${stateBridge.esc(rawValue)}" selected data-legacy-option="1">${stateBridge.esc(rawValue)} (مقدار قبلی)</option>`;
    return `<select class="module-crud-select sl-row-input" data-sl-field="${stateBridge.esc(field.key)}"${disabled}>${legacy}${options}</select>`;
  }
  const type = field.type || (field.detail ? "textarea" : "text");
  const step = field.step ? ` step="${field.step}"` : "";
  const placeholder = field.placeholder ? ` placeholder="${stateBridge.esc(field.placeholder)}"` : "";
  const readonly = field.readonly ? ' readonly aria-readonly="true" data-sl-readonly="1" tabindex="-1"' : "";
  const effectiveDisabled = field.key === "activity_code" ? activityScopeLockAttrs(row, disabled) : disabled;
  const value = stateBridge.esc(rawValue);
  const codeLike = isCodeLikeRowField(field.key);
  const codeClass = codeLike ? " sl-code-input" : "";
  const codeAttrs = codeLike ? ` dir="ltr"${value ? ` title="${value}"` : ""}` : "";
  const tooltipTitle = rowFieldTooltipTitle(key, section, field, row);
  const tooltipAttrs = tooltipTitle ? ` title="${stateBridge.esc(tooltipTitle)}"` : "";
  if (type === "textarea") {
    return `<textarea class="module-crud-textarea sl-row-input" data-sl-field="${field.key}"${effectiveDisabled}${readonly}${placeholder}${tooltipAttrs}>${value}</textarea>`;
  }
  return `<input class="module-crud-input sl-row-input${codeClass}" data-sl-field="${field.key}" type="${type}" value="${value}"${step}${effectiveDisabled}${readonly}${placeholder}${codeAttrs}${tooltipAttrs}>`;
}

function rowFieldCellHtml(
  key: string,
  section: SectionKind,
  row: Record<string, unknown>,
  index: number,
  field: SectionFieldDef,
  mode: FormMode,
  capabilities: { canCreate: boolean; canVerify: boolean }
): string {
  const editable = canEditField(field.group, mode, capabilities);
  const disabled = editable ? "" : " disabled";
  if (field.key === "__files") {
    return rowAttachmentFileCellHtml(key, section, row, index, editable);
  }
  return `<td data-sl-col-label="${stateBridge.esc(field.label)}">${rowFieldControlHtml(
    key,
    section,
    field,
    row,
    disabled,
    `${section}-${index}`
  )}</td>`;
}

function rowDetailHtml(
  key: string,
  section: SectionKind,
  row: Record<string, unknown>,
  index: number,
  mode: FormMode,
  capabilities: { canCreate: boolean; canVerify: boolean },
  colSpan: number
): string {
  const fields = detailFieldsForSection(section);
  const files = rowAttachmentFilesForRow(key, section, row, index);
  const fileSummary = files.length
    ? files.map((item) => String(item.file_name || "").trim()).filter(Boolean).join("، ")
    : "پیوستی ثبت نشده است.";
  const fieldHtml = fields
    .map((field) => {
      const editable = canEditField(field.group, mode, capabilities);
      const disabled = editable ? "" : " disabled";
      return `
        <label class="sl-row-detail-field">
          <span>${stateBridge.esc(field.label)}</span>
          ${rowFieldControlHtml(key, section, field, row, disabled, `${section}-${index}-detail`)}
        </label>
      `;
    })
    .join("");
  return `
    <tr class="sl-row-detail" data-sl-row-detail-for="${index}" hidden>
      <td colspan="${colSpan}">
        <div class="sl-row-detail-panel">
          ${fieldHtml}
          <div class="sl-row-detail-field sl-row-detail-files">
            <span>پیوست‌ها</span>
            <strong>${stateBridge.esc(fileSummary)}</strong>
          </div>
        </div>
      </td>
    </tr>
  `;
}

function buildBoardCard(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps): string {
  const key = keyOf(moduleKey, tabKey);
  const title = boardTitle(moduleKey, tabKey);
  const capabilities = boardCapabilities(moduleKey, tabKey, deps);
  const canSaveForm = capabilities.canCreate || capabilities.canVerify;
  const projects = optionRowsFromCatalog("projects");
  const organizations = optionRowsFromCatalog("organizations");
  const defaultLogType = formBridge.defaultLogType(moduleKey, tabKey);

  return `
    <div class="archive-card site-logs-card" data-module="${moduleKey}" data-tab="${tabKey}">
      <div class="module-panel-header">
        <h3 class="archive-title"><span class="material-icons-round">assignment</span>${stateBridge.esc(title)}</h3>
        <p class="archive-subtitle">ثبت روزانه/هفتگی کارگاه با مدل «اعلام پیمانکار» در برابر «تایید مشاور».</p>
      </div>

      <div class="module-crud-toolbar">
        <div class="module-crud-toolbar-left">
          ${capabilities.canCreate ? `<button type="button" class="btn btn-primary" data-sl-action="open-form">گزارش کارگاه</button>` : ""}
          <button type="button" class="btn-archive-icon" data-sl-action="refresh"><span class="material-icons-round">refresh</span></button>
        </div>
        <div class="module-crud-toolbar-right" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px;flex:1 1 100%;min-width:0;width:100%;">
          <select id="sl-filter-project-${key}" class="module-crud-select" data-sl-action="filter-project">${optionHtml(projects, "code", "name", "پروژه")}</select>
          <select id="sl-filter-organization-${key}" class="module-crud-select" data-sl-action="filter-organization">${optionHtml(organizations, "id", "name", "سازمان")}</select>
          <select id="sl-filter-contract-${key}" class="module-crud-select" data-sl-action="filter-contract">${boardFilterContractOptions("", "")}</select>
          <select id="sl-filter-log-type-${key}" class="module-crud-select" data-sl-action="filter-log-type"><option value="">نوع گزارش</option>${logTypeOptions("")}</select>
          <select id="sl-filter-status-${key}" class="module-crud-select" data-sl-action="filter-status"><option value="">وضعیت</option>${workflowStatusOptions("")}</select>
          <select id="sl-filter-work-status-${key}" class="module-crud-select" data-sl-action="filter-work-status"><option value="">وضعیت کارگاه</option>${workStatusFilterOptions("")}</select>
          <input id="sl-filter-date-from-${key}" class="module-crud-input" type="date" title="از تاریخ" aria-label="از تاریخ" data-sl-action="filter-date-from">
          <input id="sl-filter-date-to-${key}" class="module-crud-input" type="date" title="تا تاریخ" aria-label="تا تاریخ" data-sl-action="filter-date-to">
          <input id="sl-filter-search-${key}" class="module-crud-input" type="text" placeholder="جستجو شماره گزارش، قرارداد یا خلاصه" data-sl-action="filter-search">
        </div>
      </div>

      <div class="module-crud-table-wrap">
        <table class="module-crud-table">
          <thead>
            <tr><th>#</th><th>شماره گزارش</th><th>نوع</th><th>تاریخ</th><th>وضعیت</th><th>نفرات</th><th>تجهیزات</th><th>فعالیت</th><th>سازمان</th><th>عملیات</th></tr>
          </thead>
          <tbody id="sl-tbody-${key}"></tbody>
        </table>
      </div>

      <div id="sl-drawer-${key}" class="ci-drawer sl-drawer" hidden>
        <div class="ci-drawer-backdrop" data-sl-action="drawer-close"></div>
        <aside class="ci-drawer-panel sl-drawer-panel" role="dialog" aria-modal="true" aria-label="فرم گزارش کارگاهی">
          <header class="ci-drawer-header">
            <div id="sl-drawer-title-${key}" class="ci-drawer-title">گزارش کارگاهی</div>
            <button type="button" class="btn-archive-icon" data-sl-action="drawer-close"><span class="material-icons-round">close</span></button>
          </header>
          <div class="ci-drawer-body">
            <div id="sl-form-wrap-${key}" class="module-crud-form-wrap" hidden>
              <input id="sl-form-id-${key}" type="hidden" value="">
              <input id="sl-form-mode-${key}" type="hidden" value="create">
              ${formAnchorBarHtml(key)}
              <div id="sl-section-base-${key}" class="module-crud-form-grid">
                <div class="module-crud-form-field">
                  <label for="sl-form-project-${key}">پروژه</label>
                  <select id="sl-form-project-${key}" class="module-crud-select">${optionHtml(projects, "code", "name", "پروژه")}</select>
                </div>
                <div class="module-crud-form-field">
                  <label for="sl-form-contract-block-${key}">بلوک</label>
                  <select id="sl-form-contract-block-${key}" class="module-crud-select">${projectBlockOptions("", "")}</select>
                </div>
                <div class="module-crud-form-field">
                  <label for="sl-form-organization-${key}">سازمان</label>
                  <select id="sl-form-organization-${key}" class="module-crud-select">${optionHtml(organizations, "id", "name", "سازمان")}</select>
                </div>
                <div class="module-crud-form-field">
                  <label for="sl-form-contract-subject-${key}">موضوع قرارداد</label>
                  <select id="sl-form-contract-subject-${key}" class="module-crud-select"><option value="">موضوع قرارداد</option></select>
                </div>
                <div class="module-crud-form-field">
                  <label for="sl-form-contract-number-${key}">شماره قرارداد</label>
                  <input id="sl-form-contract-number-${key}" class="module-crud-input" type="text" placeholder="خودکار از موضوع قرارداد" readonly>
                </div>
                <div class="module-crud-form-field">
                  <label for="sl-form-log-type-${key}">نوع گزارش</label>
                  <select id="sl-form-log-type-${key}" class="module-crud-select">${logTypeOptions(defaultLogType)}</select>
                </div>
                <div class="module-crud-form-field">
                  <label for="sl-form-log-date-${key}">تاریخ گزارش</label>
                  <input id="sl-form-log-date-${key}" class="module-crud-input" type="date">
                </div>
                <div class="module-crud-form-field">
                  <label for="sl-form-work-status-${key}">وضعیت کارگاه</label>
                  <select id="sl-form-work-status-${key}" class="module-crud-select">${workStatusOptions("ACTIVE")}</select>
                </div>
                <div class="module-crud-form-field">
                  <label for="sl-form-shift-${key}">شیفت</label>
                  <select id="sl-form-shift-${key}" class="module-crud-select">${catalogCodeOptions("shift_catalog", "", "شیفت")}</select>
                </div>
                <div class="module-crud-form-field">
                  <label for="sl-form-weather-${key}">وضعیت جوی</label>
                  <select id="sl-form-weather-${key}" class="module-crud-select">${catalogCodeOptions("weather_catalog", "", "وضعیت جوی")}</select>
                </div>
                <div class="module-crud-form-field">
                  <label for="sl-form-status-${key}">وضعیت</label>
                  <select id="sl-form-status-${key}" class="module-crud-select" disabled>${workflowStatusOptions("DRAFT")}</select>
                </div>
              </div>

              <section id="sl-section-summary-${key}" class="ci-form-section">
                <div class="sl-section-header">
                  <h4 class="module-crud-form-title">خلاصه مدیریت</h4>
                </div>
                <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px;">
                  <div class="module-crud-form-field">
                    <label for="sl-form-current-work-${key}">کارهای در حال انجام</label>
                    <textarea id="sl-form-current-work-${key}" class="module-crud-textarea" placeholder="خلاصه عملیات و وضعیت جاری"></textarea>
                  </div>
                  <div class="module-crud-form-field">
                    <label for="sl-form-next-plan-${key}">برنامه بعدی</label>
                    <textarea id="sl-form-next-plan-${key}" class="module-crud-textarea" placeholder="برنامه فردا یا مرحله بعد"></textarea>
                  </div>
                </div>
              </section>

              ${sectionTableHtml("manpower", key)}
              ${sectionTableHtml("equipment", key)}
              ${sectionTableHtml("activity", key)}
              ${sectionTableHtml("material", key)}
              ${sectionTableHtml("issue", key)}
              ${sectionTableHtml("report_attachment", key)}

              <section id="sl-section-qc-${key}" class="ci-form-section">
                <div class="sl-section-header">
                  <h4 class="module-crud-form-title">QC</h4>
                </div>
                <div id="sl-qc-cards-${key}" class="sl-qc-grid">
                  <article class="sl-qc-card"><span>تست</span><strong>0</strong></article>
                  <article class="sl-qc-card"><span>بازرسی</span><strong>0</strong></article>
                  <article class="sl-qc-card"><span>Punch باز</span><strong>0</strong></article>
                  <article class="sl-qc-card"><span>NCR باز</span><strong>0</strong></article>
                </div>
                <div class="module-crud-form-grid">
                  <div class="module-crud-form-field">
                    <label for="sl-form-qc-open-punch-${key}">Punch باز</label>
                    <input id="sl-form-qc-open-punch-${key}" class="module-crud-input" type="number" min="0" step="1" placeholder="ورودی دستی">
                  </div>
                  <div class="module-crud-form-field module-crud-form-field-span-2">
                    <label for="sl-form-qc-note-${key}">شرح کیفیت / اقدام اصلاحی</label>
                    <textarea id="sl-form-qc-note-${key}" class="module-crud-textarea" placeholder="توضیح تست‌ها، بازرسی‌ها، NCR یا اقدام اصلاحی"></textarea>
                  </div>
                </div>
                <div id="sl-qc-meta-${key}" class="sl-qc-meta"></div>
              </section>

              <section id="sl-comments-wrap-${key}" class="ci-form-section" hidden>
                <h4 class="module-crud-form-title">یادداشت‌ها</h4>
                <div id="sl-comments-${key}" class="sl-comments-list"></div>
                <div class="sl-comment-box">
                  <button id="sl-return-action-${key}" type="button" class="btn btn-danger" data-sl-action="return-form" hidden>
                    <span class="material-icons-round">keyboard_return</span><span>برگشت برای اصلاح</span>
                  </button>
                  <label class="sl-consultant-note-field" for="sl-comment-input-${key}">
                    <span>نظر عمومی مشاور / ناظر</span>
                    <textarea id="sl-comment-input-${key}" class="module-crud-textarea" rows="2" placeholder="نظر کلی برای تایید یا دلیل برگشت"></textarea>
                  </label>
                </div>
              </section>

              <div class="module-crud-form-actions is-sticky sl-form-sticky-actions">
                <button type="button" class="btn btn-secondary" data-sl-action="close-form"><span class="material-icons-round">close</span><span>انصراف</span></button>
                ${canSaveForm ? `<button type="button" class="btn btn-primary" data-sl-action="save-form"><span class="material-icons-round">save</span><span>ذخیره</span></button>` : ""}
                ${capabilities.canCreate ? `<button type="button" class="btn btn-primary" data-sl-action="submit-form"><span class="material-icons-round">send</span><span>ارسال</span></button>` : ""}
                ${capabilities.canVerify ? `<button type="button" class="btn btn-primary" data-sl-action="verify-form"><span class="material-icons-round">verified</span><span>تایید</span></button>` : ""}
              </div>
            </div>
            <div id="sl-detail-wrap-${key}" class="archive-card sl-detail-wrap" style="display:none;"></div>
          </div>
        </aside>
      </div>
    </div>
  `;
}

function renderSectionRows(moduleKey: string, tabKey: string, section: SectionKind, rows: Record<string, unknown>[], mode: FormMode, capabilities: { canCreate: boolean; canVerify: boolean }): void {
  const key = keyOf(moduleKey, tabKey);
  const body = getElement(sectionBodyId(section, key));
  if (!(body instanceof HTMLElement)) return;
  const normalizedRows = rows.length ? rows : [{}];
  const def = SECTION_DEFS[section];
  const mainFields = mainFieldsForSection(section);
  const colSpan = mainFields.length + 1;
  const allowRemove = mode !== "detail" && capabilities.canCreate;
  body.innerHTML = normalizedRows
    .map((row, index) => {
      const fieldsHtml = mainFields
        .map((field) => rowFieldCellHtml(key, section, row, index, field, mode, capabilities))
        .join("");
      const hiddenHtml = (def.hiddenKeys || [])
        .map((hiddenKey) => {
          const hiddenValue = stateBridge.esc(String(row[hiddenKey] ?? ""));
          return `<input type="hidden" data-sl-field="${hiddenKey}" value="${hiddenValue}">`;
        })
        .join("");
      const rowDbId = Number(row.id || 0);
      const rowDbIdAttr = Number.isFinite(rowDbId) && rowDbId > 0 ? String(rowDbId) : "";
      const attachmentEditable = canEditField("base", mode, capabilities);
      return `
        <tr data-sl-row-index="${index}" data-sl-row-db-id="${rowDbIdAttr}">
          ${fieldsHtml}
          <td data-sl-col-label="عملیات">${rowActionsHtml(key, section, row, index, allowRemove, attachmentEditable, detailFieldsForSection(section).length > 0)}${hiddenHtml}</td>
        </tr>
        ${rowDetailHtml(key, section, row, index, mode, capabilities, colSpan)}
      `;
    })
    .join("");
  updateSectionChrome(moduleKey, tabKey, section, normalizedRows);
}

function collectSectionRows(moduleKey: string, tabKey: string, section: SectionKind): Record<string, unknown>[] {
  const key = keyOf(moduleKey, tabKey);
  const body = getElement(sectionBodyId(section, key));
  if (!(body instanceof HTMLElement)) return [];
  const rows: Record<string, unknown>[] = [];
  body.querySelectorAll<HTMLTableRowElement>("tr[data-sl-row-index]").forEach((rowEl, idx) => {
    const row: Record<string, unknown> = { sort_order: idx };
    const dbRowId = Number(rowEl.dataset.slRowDbId || 0);
    if (Number.isFinite(dbRowId) && dbRowId > 0) {
      row.id = dbRowId;
    }
    rowEl.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>("[data-sl-field]").forEach((fieldEl) => {
      const field = String(fieldEl.dataset.slField || "").trim();
      if (!field || field.startsWith("__")) return;
      row[field] = fieldEl.value;
    });
    const detailEl = body.querySelector<HTMLTableRowElement>(`tr[data-sl-row-detail-for="${idx}"]`);
    detailEl?.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>("[data-sl-field]").forEach((fieldEl) => {
      const field = String(fieldEl.dataset.slField || "").trim();
      if (!field || field.startsWith("__")) return;
      row[field] = fieldEl.value;
    });
    rows.push(row);
  });
  return rows;
}

function updateSectionChrome(moduleKey: string, tabKey: string, section: SectionKind, suppliedRows?: Record<string, unknown>[]): void {
  const key = keyOf(moduleKey, tabKey);
  const rows = suppliedRows || collectSectionRows(moduleKey, tabKey, section);
  const filledCount = rows.filter((row) => isMeaningfulSectionRow(section, row)).length;
  const countEl = getElement(`sl-section-count-${section}-${key}`);
  if (countEl) {
    countEl.textContent = `${formatFaCount(filledCount)} ردیف`;
  }
  const sectionEl = getElement(`sl-section-${section}-${key}`);
  const fileCount = sectionAttachmentCount(key, section, rows);
  const fileState = sectionFileStateLabel(sectionEl, fileCount);
  const fileEl = getElement(`sl-section-files-${section}-${key}`);
  if (fileEl) {
    fileEl.textContent = fileState.label;
    fileEl.className = `sl-section-file-badge ${fileState.className}`;
  }
}

function readForm(moduleKey: string, tabKey: string): Record<string, unknown> {
  const key = keyOf(moduleKey, tabKey);
  const contractSelect = getElement(`sl-form-contract-subject-${key}`) as HTMLSelectElement | null;
  return {
    id: Number(getValue(`sl-form-id-${key}`) || 0),
    log_type: getValue(`sl-form-log-type-${key}`),
    project_code: getValue(`sl-form-project-${key}`),
    discipline_code: "",
    organization_id: getValue(`sl-form-organization-${key}`),
    organization_contract_id: getValue(`sl-form-contract-subject-${key}`),
    log_date: getValue(`sl-form-log-date-${key}`),
    work_status: getValue(`sl-form-work-status-${key}`) || "ACTIVE",
    shift: getValue(`sl-form-shift-${key}`),
    contract_number: getValue(`sl-form-contract-number-${key}`),
    contract_subject: String(contractSelect?.dataset.contractSubject || "").trim(),
    contract_block: getValue(`sl-form-contract-block-${key}`),
    qc_open_punch_count: getValue(`sl-form-qc-open-punch-${key}`),
    qc_summary_note: getValue(`sl-form-qc-note-${key}`),
    weather: getValue(`sl-form-weather-${key}`),
    summary: "",
    current_work_summary: getValue(`sl-form-current-work-${key}`),
    next_plan_summary: getValue(`sl-form-next-plan-${key}`),
    status_code: getValue(`sl-form-status-${key}`) || "DRAFT",
    manpower_rows: collectSectionRows(moduleKey, tabKey, "manpower"),
    equipment_rows: collectSectionRows(moduleKey, tabKey, "equipment"),
    activity_rows: collectSectionRows(moduleKey, tabKey, "activity"),
    material_rows: collectSectionRows(moduleKey, tabKey, "material"),
    issue_rows: collectSectionRows(moduleKey, tabKey, "issue"),
    attachment_rows: collectSectionRows(moduleKey, tabKey, "report_attachment"),
    note: getValue(`sl-comment-input-${key}`),
  };
}

function setControlDisabled(id: string, disabled: boolean): void {
  const el = getElement(id);
  if (el instanceof HTMLInputElement || el instanceof HTMLSelectElement || el instanceof HTMLTextAreaElement) {
    el.disabled = disabled;
    el.setAttribute("aria-readonly", disabled ? "true" : "false");
  }
}

function syncGeneralInfoLock(moduleKey: string, tabKey: string, mode: FormMode): void {
  const key = keyOf(moduleKey, tabKey);
  const locked = isSiteLogGeneralInfoLocked(mode);
  siteLogGeneralInfoControlIds(key).forEach((id) => setControlDisabled(id, locked));
  shamsiRegistryByKey[key]?.syncAll();
}

function syncSectionMutationActions(moduleKey: string, tabKey: string, mode: FormMode): void {
  const key = keyOf(moduleKey, tabKey);
  const form = getElement(`sl-form-wrap-${key}`);
  if (!(form instanceof HTMLElement)) return;
  const locked = mode === "verify" || mode === "detail";
  form
    .querySelectorAll<HTMLElement>(
      '[data-sl-action="add-row"], [data-sl-action="copy-last-row"], .sl-section-toolbar'
    )
    .forEach((item) => {
      item.hidden = locked;
    });
}

function setFormMode(moduleKey: string, tabKey: string, mode: FormMode): void {
  const key = keyOf(moduleKey, tabKey);
  modeByKey[key] = mode;
  setValue(`sl-form-mode-${key}`, mode);
  syncGeneralInfoLock(moduleKey, tabKey, mode);
  syncSectionMutationActions(moduleKey, tabKey, mode);
  const returnAction = getElement(`sl-return-action-${key}`);
  if (returnAction instanceof HTMLElement) returnAction.hidden = !shouldShowSiteLogReturnAction(mode);
}

function showFormMode(moduleKey: string, tabKey: string): void {
  const key = keyOf(moduleKey, tabKey);
  const form = getElement(`sl-form-wrap-${key}`);
  const detail = getElement(`sl-detail-wrap-${key}`);
  if (form instanceof HTMLElement) form.hidden = false;
  if (detail instanceof HTMLElement) detail.style.display = "none";
}

function showDetailMode(moduleKey: string, tabKey: string): void {
  const key = keyOf(moduleKey, tabKey);
  const form = getElement(`sl-form-wrap-${key}`);
  const detail = getElement(`sl-detail-wrap-${key}`);
  if (form instanceof HTMLElement) form.hidden = true;
  if (detail instanceof HTMLElement) detail.style.display = "block";
}

function setExistingSectionsVisible(moduleKey: string, tabKey: string, visible: boolean): void {
  const key = keyOf(moduleKey, tabKey);
  const comments = getElement(`sl-comments-wrap-${key}`);
  if (comments instanceof HTMLElement) comments.hidden = !visible;
}

function renderQcSnapshot(moduleKey: string, tabKey: string): void {
  const key = keyOf(moduleKey, tabKey);
  const host = getElement(`sl-qc-cards-${key}`);
  if (!(host instanceof HTMLElement)) return;
  const snapshot = qcSnapshotForKey(key);
  const manualPunch = formBridge.toInt(getValue(`sl-form-qc-open-punch-${key}`)) ?? formBridge.toInt(snapshot.qc_open_punch_count) ?? 0;
  const cards = [
    { label: "تست", value: Number(snapshot.qc_test_count || 0) },
    { label: "بازرسی", value: Number(snapshot.qc_inspection_count || 0) },
    { label: "Punch باز", value: Number(manualPunch || 0) },
    { label: "NCR باز", value: Number(snapshot.qc_open_ncr_count || 0) },
  ];
  host.innerHTML = cards
    .map(
      (card) => `
        <article class="sl-qc-card">
          <span>${stateBridge.esc(card.label)}</span>
          <strong>${stateBridge.esc(String(card.value))}</strong>
        </article>
      `
    )
    .join("");
  const meta = getElement(`sl-qc-meta-${key}`);
  if (meta instanceof HTMLElement) {
    const snapshotAt = String(snapshot.qc_snapshot_at || "").trim();
    meta.textContent = snapshotAt ? `آخرین بروزرسانی QC: ${formatShamsiDateTime(snapshotAt)}` : "";
  }
}

function rerenderSection(moduleKey: string, tabKey: string, section: SectionKind, deps: SiteLogsUiDeps): void {
  const rows = collectSectionRows(moduleKey, tabKey, section);
  renderSectionRows(
    moduleKey,
    tabKey,
    section,
    rows.length ? rows : [{}],
    currentFormMode(moduleKey, tabKey),
    boardCapabilities(moduleKey, tabKey, deps)
  );
}

function rerenderAttachmentAwareSections(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps): void {
  SECTION_KINDS.forEach((section) => {
    rerenderSection(moduleKey, tabKey, section, deps);
  });
}

function updateActivityPickerUi(moduleKey: string, tabKey: string): void {
  const key = keyOf(moduleKey, tabKey);
  const picker = getElement(`sl-activity-picker-${key}`);
  const list = getElement(`sl-activity-picker-list-${key}`);
  if (list instanceof HTMLDataListElement) {
    list.innerHTML = activityOptionDatalistOptions(key);
  }
  if (picker instanceof HTMLInputElement) {
    picker.disabled = true;
    picker.placeholder = activityOptionsForKey(key).length
      ? "برای انتخاب فعالیت، داخل ردیف اول بلوک و طبقه را انتخاب کنید"
      : "برای این قرارداد کاتالوگ فعالیتی تعریف نشده است";
  }
  document.querySelectorAll<HTMLDataListElement>("datalist[data-sl-activity-title-list]").forEach((item) => {
    if (String(item.dataset.slActivityTitleList || "") === key) {
      const rowEl = item.closest("tr[data-sl-row-index], tr[data-sl-row-detail-for]") as HTMLElement | null;
      item.innerHTML = activityTitleDatalistOptions(key, rowEl ? rowFieldSnapshot(rowEl) : undefined);
    }
  });
  document.querySelectorAll<HTMLDataListElement>("datalist[data-sl-activity-code-list]").forEach((item) => {
    if (String(item.dataset.slActivityCodeList || "") === key) {
      const rowEl = item.closest("tr[data-sl-row-index], tr[data-sl-row-detail-for]") as HTMLElement | null;
      item.innerHTML = activityCodeDatalistOptions(key, rowEl ? rowFieldSnapshot(rowEl) : undefined);
    }
  });
}

function rowFieldSnapshot(rowEl: HTMLElement): Record<string, unknown> {
  const row: Record<string, unknown> = {};
  rowEl.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>("[data-sl-field]").forEach((fieldEl) => {
    const field = String(fieldEl.dataset.slField || "").trim();
    if (!field) return;
    row[field] = fieldEl.value;
  });
  return row;
}

function activityCodeAlreadyInRows(rows: Record<string, unknown>[], activityCode: unknown): boolean {
  const code = upper(activityCode);
  if (!code) return false;
  return rows.some((row) => upper(row.activity_code) === code);
}

function isCodeLikeRowField(fieldKey: string): boolean {
  return fieldKey === "reference_no" || fieldKey.endsWith("_code");
}

function setRowFieldValue(rowEl: HTMLElement | null, field: string, value: unknown): void {
  if (!rowEl) return;
  const textValue = String(value ?? "");
  const fieldEl = rowEl.querySelector<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>(`[data-sl-field="${field}"]`);
  if (fieldEl) fieldEl.value = textValue;
  const visibleEl = rowEl.querySelector<HTMLInputElement>(`[data-sl-target-field="${field}"]`);
  if (visibleEl && visibleEl !== fieldEl) visibleEl.value = textValue;
}

function updateActivityCumulativeTooltip(moduleKey: string, tabKey: string, rowEl: HTMLElement | null): void {
  if (!rowEl) return;
  const input = rowEl.querySelector<HTMLInputElement | HTMLTextAreaElement>('[data-sl-field="cumulative_quantity"]');
  if (!input) return;
  input.title = activityCumulativeTooltipTitle(keyOf(moduleKey, tabKey), rowFieldSnapshot(rowEl));
}

function clearActivityCatalogSelection(rowEl: HTMLElement | null, clearQuantities = false): void {
  if (!rowEl) return;
  setRowFieldValue(rowEl, "activity_code", "");
  setRowFieldValue(rowEl, "activity_title", "");
  setRowFieldValue(rowEl, "source_system", "MANUAL");
  setRowFieldValue(rowEl, "external_ref", "");
  setRowFieldValue(rowEl, "location", "");
  setRowFieldValue(rowEl, "unit", "");
  setRowFieldValue(rowEl, "pms_mapping_id", "");
  setRowFieldValue(rowEl, "pms_template_code", "");
  setRowFieldValue(rowEl, "pms_template_title", "");
  setRowFieldValue(rowEl, "pms_template_version", "");
  setRowFieldValue(rowEl, "pms_step_code", "");
  setRowFieldValue(rowEl, "pms_step_title", "");
  setRowFieldValue(rowEl, "pms_step_weight_pct", "");
  setRowFieldValue(rowEl, "supervisor_pms_step_code", "");
  setRowFieldValue(rowEl, "supervisor_pms_step_title", "");
  setRowFieldValue(rowEl, "supervisor_pms_step_weight_pct", "");
  if (clearQuantities) {
    setRowFieldValue(rowEl, "today_quantity", "");
    setRowFieldValue(rowEl, "cumulative_quantity", "");
  }
}

function handleActivityScopeChange(
  moduleKey: string,
  tabKey: string,
  target: HTMLElement,
  deps: SiteLogsUiDeps
): boolean {
  const field = String((target as HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement).dataset?.slField || "").trim();
  if (field !== "block" && field !== "floor") return false;
  const sectionEl = target.closest<HTMLElement>("[data-sl-section-wrap]");
  if (normalize(sectionEl?.dataset.slSectionWrap) !== "activity") return false;
  const rowEl = target.closest("tr[data-sl-row-index], tr[data-sl-row-detail-for]") as HTMLElement | null;
  if (!rowEl) return false;
  const row = rowFieldSnapshot(rowEl);
  const hadActivity = Boolean(upper(row.activity_code) || searchNeedle(row.activity_title) || String(row.external_ref || "").trim());
  if (hadActivity) {
    clearActivityCatalogSelection(rowEl, true);
    deps.showToast("با تغییر بلوک یا طبقه، انتخاب فعالیت این ردیف پاک شد. فعالیت را دوباره از کاتالوگ همان محدوده انتخاب کنید.", "info");
  }
  rerenderSection(moduleKey, tabKey, "activity", deps);
  setDrawerDirty(moduleKey, tabKey, true);
  return true;
}

function applyAutoCumulativeToRow(moduleKey: string, tabKey: string, section: SectionKind, rowEl: HTMLElement | null, overwrite = true): void {
  if (section !== "activity" && section !== "material") return;
  if (!(rowEl instanceof HTMLElement)) return;
  const key = keyOf(moduleKey, tabKey);
  const row = rowFieldSnapshot(rowEl);
  if (section === "activity") {
    if (!String(row.cumulative_quantity ?? "").trim()) {
      const initialValue = initialActivityCumulativeValueForRow(cumulativeSnapshotByKey[key], row);
      if (initialValue) setRowFieldValue(rowEl, "cumulative_quantity", initialValue);
    }
    setRowFieldValue(rowEl, "today_quantity", autoActivityTodayValueForRow(cumulativeSnapshotByKey[key], rowFieldSnapshot(rowEl)));
    updateActivityCumulativeTooltip(moduleKey, tabKey, rowEl);
    return;
  }
  if (!overwrite && String(row.cumulative_quantity ?? "").trim()) return;
  setRowFieldValue(rowEl, "cumulative_quantity", autoCumulativeValueForRow(cumulativeSnapshotByKey[key], section, row));
}

function applyAutoCumulativeFromTarget(moduleKey: string, tabKey: string, target: HTMLElement | null): void {
  if (!(target instanceof HTMLElement)) return;
  const sectionEl = target.closest<HTMLElement>("[data-sl-section-wrap]");
  const section = normalize(sectionEl?.dataset.slSectionWrap) as SectionKind;
  if (section !== "activity" && section !== "material") return;
  const rowEl = target.closest("tr[data-sl-row-index], tr[data-sl-row-detail-for]") as HTMLElement | null;
  if (!rowEl) return;
  const field = String((target as HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement).dataset?.slField || "").trim();
  const targetField = String((target as HTMLInputElement).dataset?.slTargetField || "").trim();
  const triggerFields = cumulativeTriggerFields(section);
  if (!triggerFields.includes(field) && !triggerFields.includes(targetField)) return;
  applyAutoCumulativeToRow(moduleKey, tabKey, section, rowEl);
}

function applyAutoCumulativeToVisibleRows(moduleKey: string, tabKey: string): void {
  const key = keyOf(moduleKey, tabKey);
  if (currentFormMode(moduleKey, tabKey) !== "create") return;
  AUTO_CUMULATIVE_SECTION_KINDS.forEach((section) => {
    const body = getElement(sectionBodyId(section, key));
    body?.querySelectorAll<HTMLElement>("tr[data-sl-row-index]").forEach((rowEl) => {
      applyAutoCumulativeToRow(moduleKey, tabKey, section, rowEl, false);
    });
  });
}

function isReadonlySiteLogField(target: EventTarget | null): target is HTMLInputElement | HTMLTextAreaElement {
  return (
    (target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement) &&
    String(target.dataset.slReadonly || "") === "1"
  );
}

function restoreReadonlyCumulativeValue(target: HTMLInputElement | HTMLTextAreaElement): void {
  const context = contextFromElement(target);
  if (!context) return;
  applyAutoCumulativeFromTarget(context.moduleKey, context.tabKey, target);
}

function applyCatalogMatchSideEffects(
  rowEl: HTMLElement | null,
  catalogKey: string,
  targetField: string,
  match: Record<string, unknown>
): void {
  if (!rowEl) return;
  if (catalogKey === "role_catalog" && targetField === "role_label") {
    setRowFieldValue(rowEl, "role_code", match.code || "");
  }
  if (catalogKey === "equipment_catalog" && targetField === "equipment_label") {
    setRowFieldValue(rowEl, "equipment_code", match.code || "");
  }
  if (catalogKey === "material_catalog" && targetField === "title") {
    setRowFieldValue(rowEl, "material_code", match.code || "");
    setRowFieldValue(rowEl, "unit", materialCatalogUnitValue(match));
    if (String(match.category || "").trim()) {
      setMaterialFilterSelectValue(rowEl, "category", match.category);
      syncMaterialMainGroupOptions(rowEl);
    }
    if (String(match.main_group || "").trim()) {
      setMaterialFilterSelectValue(rowEl, "main_group", match.main_group);
    }
    syncMaterialTitleDatalist(rowEl);
    const context = contextFromElement(rowEl);
    if (context) applyAutoCumulativeToRow(context.moduleKey, context.tabKey, "material", rowEl);
  }
}

function applyCatalogSelectValue(select: HTMLSelectElement): void {
  const catalogKey = String(select.dataset.slCatalog || "").trim();
  if (!catalogKey) return;
  const valueKey = String(select.dataset.slValueKey || "code").trim();
  const labelKey = String(select.dataset.slLabelKey || "label").trim();
  const targetField = String(select.dataset.slTargetField || select.dataset.slField || "").trim();
  const rowEl = select.closest("tr[data-sl-row-index], tr[data-sl-row-detail-for]") as HTMLElement | null;
  if (!String(select.value || "").trim()) {
    applyCatalogMatchSideEffects(rowEl, catalogKey, targetField, {});
    return;
  }
  const rows = optionRowsFromCatalog(catalogKey);
  const match = rows.find((row) => String(row[valueKey] ?? "").trim() === String(select.value || "").trim()) || null;
  if (match) {
    applyCatalogMatchSideEffects(rowEl, catalogKey, targetField, match);
  }
}

function applyCatalogTypeaheadValue(input: HTMLInputElement, commit = false): void {
  const catalogKey = String(input.dataset.slCatalog || "").trim();
  if (!catalogKey) return;
  const valueKey = String(input.dataset.slValueKey || "code").trim();
  const labelKey = String(input.dataset.slLabelKey || "label").trim();
  const targetField = String(input.dataset.slTargetField || input.dataset.slField || "").trim();
  const rowEl = input.closest("tr[data-sl-row-index], tr[data-sl-row-detail-for]") as HTMLElement | null;
  const rows =
    catalogKey === "material_catalog" && targetField === "title"
      ? materialRowsForRowElement(rowEl)
      : optionRowsFromCatalog(catalogKey);
  const match = matchCatalogTypeaheadRow(rows, input.value, valueKey, labelKey, !commit);
  const hiddenField = input.parentElement?.querySelector<HTMLInputElement>(`input[type="hidden"][data-sl-field="${targetField}"]`);

  if (!String(input.value || "").trim()) {
    if (hiddenField) hiddenField.value = "";
    if (catalogKey === "material_catalog" && targetField === "title") {
      applyCatalogMatchSideEffects(rowEl, catalogKey, targetField, {});
    }
    return;
  }

  if (match) {
    const storedValue = String(match[valueKey] ?? "").trim();
    const label = catalogFieldLabel(match, valueKey, labelKey);
    if (hiddenField) {
      hiddenField.value = storedValue;
      input.value = label || storedValue;
    } else {
      input.value = storedValue;
    }
    input.title = label && label !== storedValue ? `${storedValue} - ${label}` : storedValue;
    applyCatalogMatchSideEffects(rowEl, catalogKey, targetField, match);
    return;
  }

  if (!commit) {
    if (hiddenField) hiddenField.value = "";
    applyCatalogMatchSideEffects(rowEl, catalogKey, targetField, {});
    return;
  }

  if (commit) {
    if (hiddenField) hiddenField.value = "";
    input.value = "";
    input.title = "مقدار باید از کاتالوگ انتخاب شود.";
    applyCatalogMatchSideEffects(rowEl, catalogKey, targetField, {});
  }
}

function clearActivityCatalogReference(rowEl: HTMLElement | null, clearCounterpartField?: "activity_code" | "activity_title"): void {
  if (!rowEl) return;
  if (clearCounterpartField) setRowFieldValue(rowEl, clearCounterpartField, "");
  setRowFieldValue(rowEl, "source_system", "");
  setRowFieldValue(rowEl, "external_ref", "");
  setRowFieldValue(rowEl, "pms_mapping_id", "");
  setRowFieldValue(rowEl, "pms_template_code", "");
  setRowFieldValue(rowEl, "pms_template_title", "");
  setRowFieldValue(rowEl, "pms_template_version", "");
  setRowFieldValue(rowEl, "pms_step_code", "");
  setRowFieldValue(rowEl, "pms_step_title", "");
  setRowFieldValue(rowEl, "pms_step_weight_pct", "");
  setRowFieldValue(rowEl, "supervisor_pms_step_code", "");
  setRowFieldValue(rowEl, "supervisor_pms_step_title", "");
  setRowFieldValue(rowEl, "supervisor_pms_step_weight_pct", "");
}

function applyActivityCatalogMatch(
  moduleKey: string,
  tabKey: string,
  rowEl: HTMLElement,
  input: HTMLInputElement,
  match: Record<string, unknown>,
  targetField: "activity_code" | "activity_title",
  fallbackQuery: string
): boolean {
  const code = String(match.activity_code ?? "").trim();
  const title = String(match.activity_title ?? match.activity_code ?? fallbackQuery).trim();
  const id = Number(match.id || 0);
  setRowFieldValue(rowEl, "activity_code", code);
  setRowFieldValue(rowEl, "activity_title", title);
  setRowFieldValue(rowEl, "source_system", "CATALOG");
  setRowFieldValue(rowEl, "external_ref", id > 0 ? `site_log_activity_catalog:${id}` : "");
  const block = activityCatalogBlock(match);
  if (block) setRowFieldValue(rowEl, "block", block);
  if (String(match.floor ?? "").trim()) setRowFieldValue(rowEl, "floor", match.floor || "");
  setRowFieldValue(rowEl, "location", match.direction_location || "");
  setRowFieldValue(rowEl, "unit", match.default_unit || "");
  if (match.default_quantity !== null && match.default_quantity !== undefined && String(match.default_quantity).trim() !== "") {
    const currentQuantity = String(rowFieldSnapshot(rowEl).today_quantity ?? "").trim();
    if (!currentQuantity) setRowFieldValue(rowEl, "today_quantity", match.default_quantity);
  }
  setRowFieldValue(rowEl, "pms_mapping_id", Number(match.pms_mapping_id || 0) || "");
  setRowFieldValue(rowEl, "pms_template_code", match.pms_template_code || "");
  setRowFieldValue(rowEl, "pms_template_title", match.pms_template_title || "");
  setRowFieldValue(rowEl, "pms_template_version", Number(match.pms_snapshot_version || match.pms_template_version || 0) || "");
  setRowFieldValue(rowEl, "pms_step_code", "");
  setRowFieldValue(rowEl, "pms_step_title", "");
  setRowFieldValue(rowEl, "pms_step_weight_pct", "");
  setRowFieldValue(rowEl, "supervisor_pms_step_code", "");
  setRowFieldValue(rowEl, "supervisor_pms_step_title", "");
  setRowFieldValue(rowEl, "supervisor_pms_step_weight_pct", "");
  input.value = targetField === "activity_code" ? code : title;
  input.title = activityOptionLabel(match);
  applyAutoCumulativeToRow(moduleKey, tabKey, "activity", rowEl);
  return true;
}

function applyActivityTypeaheadValue(
  moduleKey: string,
  tabKey: string,
  input: HTMLInputElement,
  commit = false,
  targetField: "activity_code" | "activity_title"
): boolean {
  const key = keyOf(moduleKey, tabKey);
  const rowEl = input.closest("tr[data-sl-row-index]") as HTMLElement | null;
  if (!rowEl) return false;
  const query = String(input.value || "").trim();
  if (!query) {
    clearActivityCatalogSelection(rowEl, false);
    return true;
  }

  const match = matchActivityOption(key, query, !commit, rowFieldSnapshot(rowEl));
  if (match) {
    return applyActivityCatalogMatch(moduleKey, tabKey, rowEl, input, match, targetField, query);
  }

  if (!commit) {
    clearActivityCatalogReference(rowEl, targetField === "activity_code" ? "activity_title" : "activity_code");
    return false;
  }

  if (commit) {
    clearActivityCatalogSelection(rowEl, false);
    input.value = "";
    input.title = "فعالیت باید از کاتالوگ همین بلوک و طبقه انتخاب شود.";
    return true;
  }

  return false;
}

function applyActivityTitleTypeaheadValue(moduleKey: string, tabKey: string, input: HTMLInputElement, commit = false): boolean {
  return applyActivityTypeaheadValue(moduleKey, tabKey, input, commit, "activity_title");
}

function applyActivityCodeTypeaheadValue(moduleKey: string, tabKey: string, input: HTMLInputElement, commit = false): boolean {
  return applyActivityTypeaheadValue(moduleKey, tabKey, input, commit, "activity_code");
}

function matchPmsStep(key: string, row: Record<string, unknown>, query: unknown, exactOnly = false): Record<string, unknown> | null {
  return findPmsStep(activityOptionsForKey(key), row, query, exactOnly);
}

function pmsStepSnapshotKeys(fieldKey: string): { title: string; weight: string } {
  if (fieldKey === "supervisor_pms_step_code") {
    return { title: "supervisor_pms_step_title", weight: "supervisor_pms_step_weight_pct" };
  }
  return { title: "pms_step_title", weight: "pms_step_weight_pct" };
}

function applyPmsStepSelectValue(moduleKey: string, tabKey: string, select: HTMLSelectElement): void {
  const key = keyOf(moduleKey, tabKey);
  const rowEl = select.closest("tr[data-sl-row-index]") as HTMLElement | null;
  if (!rowEl) return;
  const fieldKey = String(select.dataset.slPmsStepSelect || select.dataset.slField || "pms_step_code").trim();
  const snapshotKeys = pmsStepSnapshotKeys(fieldKey);
  const stepCode = String(select.value || "").trim();
  if (!stepCode) {
    setRowFieldValue(rowEl, fieldKey, "");
    setRowFieldValue(rowEl, snapshotKeys.title, "");
    setRowFieldValue(rowEl, snapshotKeys.weight, "");
    return;
  }
  const match = matchPmsStep(key, rowFieldSnapshot(rowEl), stepCode, true);
  if (match) {
    const code = String(match.step_code ?? "").trim();
    setRowFieldValue(rowEl, fieldKey, code);
    setRowFieldValue(rowEl, snapshotKeys.title, match.step_title || "");
    setRowFieldValue(rowEl, snapshotKeys.weight, match.weight_pct || "");
  } else {
    setRowFieldValue(rowEl, fieldKey, stepCode);
    setRowFieldValue(rowEl, snapshotKeys.title, "");
    setRowFieldValue(rowEl, snapshotKeys.weight, "");
  }
}

function syncCatalogSelectValue(id: string, catalogKey: string, value: unknown, label: unknown, placeholder: string): void {
  const el = getElement(id);
  if (!(el instanceof HTMLSelectElement)) return;
  const current = upper(value);
  el.innerHTML = catalogCodeOptions(catalogKey, current, placeholder);
  if (current && !Array.from(el.options).some((option) => option.value === current)) {
    const option = document.createElement("option");
    option.value = current;
    option.textContent = `${String(label || current)} (مقدار قبلی)`;
    option.selected = true;
    option.dataset.legacyOption = "1";
    el.insertBefore(option, el.options[1] || null);
  }
  el.value = current;
}

function resetForm(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps): void {
  const key = keyOf(moduleKey, tabKey);
  const capabilities = boardCapabilities(moduleKey, tabKey, deps);
  setFormMode(moduleKey, tabKey, "create");
  setDrawerTitle(moduleKey, tabKey, "گزارش کارگاهی جدید");
  setValue(`sl-form-id-${key}`, "");
  setValue(`sl-form-log-type-${key}`, formBridge.defaultLogType(moduleKey, tabKey));
  setValue(`sl-form-project-${key}`, "");
  setValue(`sl-form-contract-number-${key}`, "");
  setValue(`sl-form-contract-block-${key}`, "");
  syncProjectBlockOptions(moduleKey, tabKey, "");
  setValue(`sl-form-organization-${key}`, "");
  syncOrganizationContractSubjectOptions(moduleKey, tabKey, {});
  setValue(`sl-form-log-date-${key}`, new Date().toISOString().slice(0, 10));
  setValue(`sl-form-work-status-${key}`, "ACTIVE");
  syncCatalogSelectValue(`sl-form-shift-${key}`, "shift_catalog", "", "", "شیفت");
  syncCatalogSelectValue(`sl-form-weather-${key}`, "weather_catalog", "CLEAR", "صاف", "وضعیت جوی");
  setValue(`sl-form-current-work-${key}`, "");
  setValue(`sl-form-next-plan-${key}`, "");
  setValue(`sl-form-qc-open-punch-${key}`, "");
  setValue(`sl-form-qc-note-${key}`, "");
  setValue(`sl-form-status-${key}`, "DRAFT");
  setValue(`sl-comment-input-${key}`, "");
  attachmentOptionsByKey[key] = [];
  activityOptionsByKey[key] = [];
  qcSnapshotByKey[key] = {};
  cumulativeSnapshotByKey[key] = {};
  renderSectionRows(moduleKey, tabKey, "manpower", [{}], "create", capabilities);
  renderSectionRows(moduleKey, tabKey, "equipment", [{}], "create", capabilities);
  renderSectionRows(moduleKey, tabKey, "activity", [{}], "create", capabilities);
  renderSectionRows(moduleKey, tabKey, "material", [{}], "create", capabilities);
  renderSectionRows(moduleKey, tabKey, "issue", [{}], "create", capabilities);
  renderSectionRows(moduleKey, tabKey, "report_attachment", [{}], "create", capabilities);
  updateActivityPickerUi(moduleKey, tabKey);
  renderQcSnapshot(moduleKey, tabKey);
  setExistingSectionsVisible(moduleKey, tabKey, false);
  showFormMode(moduleKey, tabKey);
  ensureShamsiInputs(moduleKey, tabKey);
  setDrawerDirty(moduleKey, tabKey, false);
}

function fillFormFromLog(moduleKey: string, tabKey: string, row: Record<string, unknown>, mode: FormMode, deps: SiteLogsUiDeps): void {
  const key = keyOf(moduleKey, tabKey);
  const capabilities = boardCapabilities(moduleKey, tabKey, deps);
  const statusCode = upper(row.status_code);
  const forceMode: FormMode = mode === "edit" && !["DRAFT", "RETURNED"].includes(statusCode) ? "detail" : mode;
  attachmentOptionsByKey[key] = [];
  cumulativeSnapshotByKey[key] = {};
  setFormMode(moduleKey, tabKey, forceMode);
  setValue(`sl-form-id-${key}`, Number(row.id || 0));
  setValue(`sl-form-log-type-${key}`, row.log_type || "DAILY");
  setValue(`sl-form-project-${key}`, row.project_code || "");
  syncProjectBlockOptions(moduleKey, tabKey, row.contract_block || "");
  setValue(`sl-form-organization-${key}`, row.organization_id || "");
  syncOrganizationContractSubjectOptions(
    moduleKey,
    tabKey,
    {
      organizationContractId: row.organization_contract_id || "",
      contractNumber: row.contract_number || "",
      contractSubject: row.contract_subject || "",
    }
  );
  syncSelectedContractSnapshot(moduleKey, tabKey);
  setValue(`sl-form-log-date-${key}`, String(row.log_date || "").slice(0, 10));
  setValue(`sl-form-work-status-${key}`, row.work_status || "ACTIVE");
  syncCatalogSelectValue(`sl-form-shift-${key}`, "shift_catalog", row.shift || "", row.shift_label || row.shift || "", "شیفت");
  syncCatalogSelectValue(`sl-form-weather-${key}`, "weather_catalog", row.weather || "", row.weather_label || row.weather || "", "وضعیت جوی");
  setValue(`sl-form-current-work-${key}`, row.current_work_summary || row.summary || "");
  setValue(`sl-form-next-plan-${key}`, row.next_plan_summary || "");
  setValue(`sl-form-qc-open-punch-${key}`, row.qc_open_punch_count ?? "");
  setValue(`sl-form-qc-note-${key}`, row.qc_summary_note || "");
  setValue(`sl-comment-input-${key}`, forceMode === "verify" ? row.consultant_review_draft_note || "" : "");
  setValue(`sl-form-status-${key}`, row.status_code || "DRAFT");
  renderSectionRows(moduleKey, tabKey, "manpower", asArray(row.manpower_rows), forceMode, capabilities);
  renderSectionRows(moduleKey, tabKey, "equipment", asArray(row.equipment_rows), forceMode, capabilities);
  renderSectionRows(moduleKey, tabKey, "activity", asArray(row.activity_rows), forceMode, capabilities);
  renderSectionRows(moduleKey, tabKey, "material", asArray(row.material_rows), forceMode, capabilities);
  renderSectionRows(moduleKey, tabKey, "issue", asArray(row.issue_rows), forceMode, capabilities);
  renderSectionRows(moduleKey, tabKey, "report_attachment", asArray(row.attachment_rows), forceMode, capabilities);
  qcSnapshotByKey[key] = {
    qc_test_count: row.qc_test_count,
    qc_inspection_count: row.qc_inspection_count,
    qc_open_ncr_count: row.qc_open_ncr_count,
    qc_open_punch_count: row.qc_open_punch_count,
    qc_snapshot_at: row.qc_snapshot_at,
  };
  renderQcSnapshot(moduleKey, tabKey);
  setExistingSectionsVisible(moduleKey, tabKey, Number(row.id || 0) > 0);
  setDrawerTitle(moduleKey, tabKey, forceMode === "verify" ? "تایید گزارش کارگاهی" : forceMode === "detail" ? "جزئیات گزارش" : "ویرایش گزارش");
  showFormMode(moduleKey, tabKey);
  ensureShamsiInputs(moduleKey, tabKey);
  setDrawerDirty(moduleKey, tabKey, false);
}

function catalogLabel(listKey: string, matchKey: string, value: unknown, labelKey: string): string {
  return catalogRowsLabel(optionRowsFromCatalog(listKey), matchKey, value, labelKey);
}

function projectName(value: unknown): string {
  return catalogLabel("projects", "code", value, "name");
}

function disciplineName(value: unknown): string {
  return catalogLabel("disciplines", "code", value, "name");
}

function openPrintHtml(html: string, title: string): boolean {
  const popup = window.open("", "_blank", "width=1100,height=900");
  if (!popup) return false;
  popup.document.open();
  popup.document.write(html);
  popup.document.title = title;
  popup.document.close();
  popup.focus();
  return true;
}

function triggerBlobDownload(blob: Blob, fileName: string): void {
  const url = window.URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = fileName || "site-log.pdf";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => window.URL.revokeObjectURL(url), 0);
}

async function downloadDetailPdf(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps, actionEl?: HTMLElement): Promise<void> {
  const key = keyOf(moduleKey, tabKey);
  const row = detailRowByKey[key];
  const id = Number(row?.id || 0);
  if (id <= 0) {
    deps.showToast("اطلاعات گزارش برای دانلود PDF در دسترس نیست.", "error");
    return;
  }
  const button = actionEl instanceof HTMLButtonElement ? actionEl : null;
  if (button) button.disabled = true;
  try {
    const result = await dataBridge.downloadPdf(id, { fetch: deps.fetch });
    triggerBlobDownload(result.blob, result.fileName || `${textValue(row?.log_no, `site-log-${id}`)}.pdf`);
    deps.showToast("فایل PDF گزارش آماده دانلود شد.", "success");
  } catch (error) {
    deps.showToast(error instanceof Error && error.message ? error.message : "دانلود PDF گزارش ناموفق بود.", "error");
  } finally {
    if (button) button.disabled = false;
  }
}

function closeSiteLogAttachmentPreview(): void {
  const modal = document.getElementById("slPreviewModal");
  const body = document.getElementById("slPreviewBody");
  const download = document.getElementById("slPreviewDownload") as HTMLAnchorElement | null;
  if (modal) {
    modal.style.display = "none";
    modal.setAttribute("aria-hidden", "true");
  }
  if (body) body.innerHTML = "";
  if (download) {
    download.removeAttribute("href");
    download.removeAttribute("download");
  }
  if (siteLogAttachmentPreviewObjectUrl) {
    window.URL.revokeObjectURL(siteLogAttachmentPreviewObjectUrl);
    siteLogAttachmentPreviewObjectUrl = "";
  }
}

function ensureSiteLogAttachmentPreviewModal(): HTMLElement {
  const existing = document.getElementById("slPreviewModal");
  if (existing instanceof HTMLElement) return existing;
  const modal = document.createElement("div");
  modal.id = "slPreviewModal";
  modal.className = "am-modal-overlay sl-preview-modal";
  modal.setAttribute("aria-hidden", "true");
  modal.innerHTML = `
    <div class="am-modal-box sl-preview-box" role="dialog" aria-modal="true" aria-labelledby="slPreviewTitle">
      <div class="sl-preview-header">
        <h3 id="slPreviewTitle">پیش‌نمایش فایل</h3>
        <button type="button" class="btn-archive-icon" data-sl-preview-close aria-label="بستن پیش‌نمایش">
          <span class="material-icons-round">close</span>
        </button>
      </div>
      <div id="slPreviewBody" class="sl-preview-body"></div>
      <div class="sl-preview-footer">
        <a id="slPreviewDownload" class="btn-archive-icon" href="#" download>
          <span class="material-icons-round">download</span>
          دانلود
        </a>
        <button type="button" class="btn-archive-primary" data-sl-preview-close>بستن</button>
      </div>
    </div>
  `;
  modal.addEventListener("click", (event) => {
    if (event.target === modal || (event.target as HTMLElement | null)?.closest?.("[data-sl-preview-close]")) {
      closeSiteLogAttachmentPreview();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && modal.getAttribute("aria-hidden") === "false") {
      closeSiteLogAttachmentPreview();
    }
  });
  document.body.appendChild(modal);
  return modal;
}

async function previewSiteLogAttachment(attachmentId: number, fallbackName: string, deps: SiteLogsUiDeps): Promise<void> {
  const id = Math.max(0, Number(attachmentId) || 0);
  if (id <= 0) {
    deps.showToast("فایل برای پیش‌نمایش در دسترس نیست.", "error");
    return;
  }
  try {
    const result = await dataBridge.previewAttachment(id, { fetch: deps.fetch });
    const fileName = String(result.fileName || fallbackName || `attachment-${id}`).trim() || `attachment-${id}`;
    const previewType = siteLogPreviewType(result.contentType, fileName);
    if (!previewType) {
      deps.showToast(siteLogPreviewUnsupportedMessage(), "warning");
      return;
    }
    closeSiteLogAttachmentPreview();
    const typedBlob = result.blob.type
      ? result.blob
      : new Blob([result.blob], { type: previewType === "pdf" ? "application/pdf" : result.contentType || "image/*" });
    const url = window.URL.createObjectURL(typedBlob);
    siteLogAttachmentPreviewObjectUrl = url;

    const modal = ensureSiteLogAttachmentPreviewModal();
    const title = document.getElementById("slPreviewTitle");
    const body = document.getElementById("slPreviewBody");
    const download = document.getElementById("slPreviewDownload") as HTMLAnchorElement | null;
    if (title) title.textContent = `پیش‌نمایش: ${fileName}`;
    if (download) {
      download.href = url;
      download.download = fileName;
    }
    if (body) body.innerHTML = siteLogPreviewBodyHtml(previewType, url, fileName, stateBridge.esc);
    modal.style.display = "flex";
    modal.setAttribute("aria-hidden", "false");
  } catch (error) {
    deps.showToast(error instanceof Error && error.message ? error.message : siteLogPreviewUnsupportedMessage(), "warning");
  }
}

function renderDetailCard(moduleKey: string, tabKey: string, row: Record<string, unknown>): void {
  const key = keyOf(moduleKey, tabKey);
  const host = getElement(`sl-detail-wrap-${key}`);
  if (!(host instanceof HTMLElement)) return;
  detailRowByKey[key] = row;
  host.innerHTML = renderDetailCardHtml(row);
}

function activityRowFromCatalogItem(item: Record<string, unknown>, index: number): Record<string, unknown> {
  return buildActivityRowFromCatalogItem(item, index);
}

async function refreshFormRuntimeData(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps): Promise<void> {
  const key = keyOf(moduleKey, tabKey);
  const sequence = (asyncSyncSeqByKey[key] || 0) + 1;
  asyncSyncSeqByKey[key] = sequence;
  const projectCode = upper(getValue(`sl-form-project-${key}`));
  const organizationId = formBridge.toInt(getValue(`sl-form-organization-${key}`));
  const organizationContractId = formBridge.toInt(getValue(`sl-form-contract-subject-${key}`));
  const logDate = getValue(`sl-form-log-date-${key}`);

  if (!projectCode) {
    activityOptionsByKey[key] = [];
    qcSnapshotByKey[key] = {};
    cumulativeSnapshotByKey[key] = {};
    updateActivityPickerUi(moduleKey, tabKey);
    rerenderSection(moduleKey, tabKey, "activity", deps);
    renderQcSnapshot(moduleKey, tabKey);
    return;
  }

  try {
    const activityPayload = await dataBridge.activityOptions(
      {
        project_code: projectCode,
        organization_id: organizationId,
        organization_contract_id: organizationContractId,
      },
      { fetch: deps.fetch }
    );
    if (asyncSyncSeqByKey[key] !== sequence) return;
    activityOptionsByKey[key] = asArray(activityPayload.data);
    updateActivityPickerUi(moduleKey, tabKey);
    rerenderSection(moduleKey, tabKey, "activity", deps);
  } catch (error) {
    if (asyncSyncSeqByKey[key] !== sequence) return;
    activityOptionsByKey[key] = [];
    updateActivityPickerUi(moduleKey, tabKey);
    rerenderSection(moduleKey, tabKey, "activity", deps);
    console.warn("siteLogs activity options refresh failed:", error);
  }

  if (!logDate) {
    qcSnapshotByKey[key] = {};
    cumulativeSnapshotByKey[key] = {};
    renderQcSnapshot(moduleKey, tabKey);
    return;
  }

  try {
    const cumulativePayload = await dataBridge.cumulativeSnapshot(
      {
        project_code: projectCode,
        organization_id: organizationId,
        organization_contract_id: organizationContractId,
        log_date: logDate,
        exclude_log_id: Number(getValue(`sl-form-id-${key}`) || 0) || undefined,
      },
      { fetch: deps.fetch }
    );
    if (asyncSyncSeqByKey[key] !== sequence) return;
    cumulativeSnapshotByKey[key] = {
      activity: asRecord(cumulativePayload.activity),
      material: asRecord(cumulativePayload.material),
    };
    applyAutoCumulativeToVisibleRows(moduleKey, tabKey);
  } catch (error) {
    if (asyncSyncSeqByKey[key] !== sequence) return;
    cumulativeSnapshotByKey[key] = {};
    console.warn("siteLogs cumulative snapshot refresh failed:", error);
  }

  try {
    const qcPayload = await dataBridge.qcSnapshot(
      {
        project_code: projectCode,
        organization_id: organizationId,
        log_date: logDate,
      },
      { fetch: deps.fetch }
    );
    if (asyncSyncSeqByKey[key] !== sequence) return;
    qcSnapshotByKey[key] = qcPayload;
    renderQcSnapshot(moduleKey, tabKey);
  } catch (error) {
    if (asyncSyncSeqByKey[key] !== sequence) return;
    qcSnapshotByKey[key] = {};
    renderQcSnapshot(moduleKey, tabKey);
    console.warn("siteLogs qc snapshot refresh failed:", error);
  }
}

function addActivityOptionRow(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps): void {
  const key = keyOf(moduleKey, tabKey);
  const picker = getElement(`sl-activity-picker-${key}`);
  if (!(picker instanceof HTMLInputElement)) return;
  const query = String(picker.value || "").trim();
  if (!query) {
    deps.showToast("ابتدا یک فعالیت از کاتالوگ انتخاب کنید.", "error");
    return;
  }
  const selected = matchActivityOption(key, query, false);
  if (!selected) {
    deps.showToast("فعالیت نزدیک یا مطابق در کاتالوگ پیدا نشد.", "error");
    return;
  }
  const rows = collectSectionRows(moduleKey, tabKey, "activity");
  if (activityCodeAlreadyInRows(rows, selected.activity_code)) {
    const code = upper(selected.activity_code);
    const title = String(selected.activity_title || "").trim();
    const label = [code, title].filter(Boolean).join(" - ");
    deps.showToast(
      `این فعالیت قبلاً در همین گزارش اضافه شده است: ${label}. برای اصلاح مقدار این گزارش/تجمعی تا امروز، همان ردیف قبلی را ویرایش کنید؛ افزودن دوباره یک کد فعالیت در یک گزارش مجاز نیست.`,
      "error"
    );
    return;
  }
  const nextRow = activityRowFromCatalogItem(selected, rows.length);
  const cumulativeValue = initialActivityCumulativeValueForRow(cumulativeSnapshotByKey[key], nextRow);
  if (cumulativeValue) nextRow.cumulative_quantity = cumulativeValue;
  rows.push(nextRow);
  renderSectionRows(moduleKey, tabKey, "activity", rows, currentFormMode(moduleKey, tabKey), boardCapabilities(moduleKey, tabKey, deps));
  focusSectionRow(moduleKey, tabKey, "activity", rows.length - 1);
  picker.value = "";
  setDrawerDirty(moduleKey, tabKey, true);
}

async function refreshCommentsAndAttachments(moduleKey: string, tabKey: string, logId: number, deps: SiteLogsUiDeps): Promise<void> {
  const key = keyOf(moduleKey, tabKey);
  if (logId <= 0) {
    stateBridge.renderComments(getElement(`sl-comments-${key}`), []);
    stateBridge.renderAttachments(getElement(`sl-attachments-${key}`), {});
    attachmentOptionsByKey[key] = [];
    rerenderAttachmentAwareSections(moduleKey, tabKey, deps);
    return;
  }
  try {
    const comments = await dataBridge.listComments(logId, { fetch: deps.fetch });
    stateBridge.renderComments(getElement(`sl-comments-${key}`), asArray(comments.data));
  } catch (error) {
    console.warn("siteLogs comments refresh failed:", error);
  }
  try {
    const attachments = await dataBridge.listAttachments(logId, { fetch: deps.fetch });
    stateBridge.renderAttachments(getElement(`sl-attachments-${key}`), attachments);
    attachmentOptionsByKey[key] = asArray(attachments.data);
    rerenderAttachmentAwareSections(moduleKey, tabKey, deps);
  } catch (error) {
    console.warn("siteLogs attachments refresh failed:", error);
  }
}

function listQuery(moduleKey: string, tabKey: string): Record<string, unknown> {
  const key = keyOf(moduleKey, tabKey);
  return {
    module_key: moduleKey,
    tab_key: tabKey,
    project_code: getValue(`sl-filter-project-${key}`),
    organization_id: getValue(`sl-filter-organization-${key}`),
    organization_contract_id: getValue(`sl-filter-contract-${key}`),
    log_type: getValue(`sl-filter-log-type-${key}`),
    status_code: getValue(`sl-filter-status-${key}`),
    work_status: getValue(`sl-filter-work-status-${key}`),
    log_date_from: getValue(`sl-filter-date-from-${key}`),
    log_date_to: getValue(`sl-filter-date-to-${key}`),
    search: getValue(`sl-filter-search-${key}`),
    skip: 0,
    limit: 100,
  };
}

async function loadBoard(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps, force = false): Promise<boolean> {
  const key = keyOf(moduleKey, tabKey);
  if (!force && loadingByKey[key]) return false;
  const sequence = (boardLoadSeqByKey[key] || 0) + 1;
  boardLoadSeqByKey[key] = sequence;
  loadingByKey[key] = true;
  try {
    const payload = await dataBridge.list(listQuery(moduleKey, tabKey), { fetch: deps.fetch });
    if (boardLoadSeqByKey[key] !== sequence) return false;
    const rows = asArray(payload.data);
    rowsByKey[key] = rows;
    const capabilities = boardCapabilities(moduleKey, tabKey, deps);
    stateBridge.renderRows(getElement(`sl-tbody-${key}`), rows, { canEdit: capabilities.canCreate, canVerify: capabilities.canVerify });
    stateBridge.renderStats(moduleKey, rows, Number(payload.total || rows.length));
    return true;
  } catch (error) {
    if (boardLoadSeqByKey[key] === sequence) {
      deps.showToast(String((error as Error)?.message || "بارگذاری لیست گزارش‌ها ناموفق بود."), "error");
    }
    return false;
  } finally {
    if (boardLoadSeqByKey[key] === sequence) {
      loadingByKey[key] = false;
    }
  }
}

function debouncedLoad(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps): void {
  const key = keyOf(moduleKey, tabKey);
  if (debounceTimers[key]) window.clearTimeout(debounceTimers[key]);
  debounceTimers[key] = window.setTimeout(() => {
    void loadBoard(moduleKey, tabKey, deps, true);
  }, 320);
}

async function openCreateDrawer(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps): Promise<void> {
  resetForm(moduleKey, tabKey, deps);
  openDrawer(moduleKey, tabKey);
  await refreshFormRuntimeData(moduleKey, tabKey, deps);
}

async function openExistingDrawer(moduleKey: string, tabKey: string, logId: number, mode: FormMode, deps: SiteLogsUiDeps): Promise<void> {
  if (!logId) return;
  try {
    const payload = await dataBridge.get(logId, { fetch: deps.fetch });
    const row = asRecord(payload.data);
    selectedByKey[keyOf(moduleKey, tabKey)] = Number(row.id || logId);
    if (mode === "detail") {
      renderDetailCard(moduleKey, tabKey, row);
      showDetailMode(moduleKey, tabKey);
      setDrawerTitle(moduleKey, tabKey, "جزئیات گزارش");
    } else {
      fillFormFromLog(moduleKey, tabKey, row, mode, deps);
      showFormMode(moduleKey, tabKey);
    }
    openDrawer(moduleKey, tabKey);
    await refreshCommentsAndAttachments(moduleKey, tabKey, Number(row.id || logId), deps);
    if (mode !== "detail") {
      await refreshFormRuntimeData(moduleKey, tabKey, deps);
    }
  } catch (error) {
    deps.showToast(String((error as Error)?.message || "باز کردن گزارش ناموفق بود."), "error");
  }
}

function validateAndNotify(errors: string[], deps: SiteLogsUiDeps): boolean {
  if (!errors.length) return true;
  deps.showToast(errors[0], "error");
  return false;
}

function validateRestrictedCatalogRows(input: Record<string, unknown>, key: string): string[] {
  const projectCode = upper(input.project_code);
  const resolveRows = (catalogKey: string): Record<string, unknown>[] => {
    const rows = optionRowsFromCatalog(catalogKey);
    if (catalogKey !== "location_catalog" && catalogKey !== "blocks") return rows;
    return rows.filter((row) => upper(row.project_code) === projectCode);
  };
  return validateRestrictedCatalogRowsFromHelpers(input, resolveRows, activityOptionsForKey(key));
}

function validateActivityCumulativeRows(input: Record<string, unknown>, key: string): string[] {
  const rows = asArray(input.activity_rows);
  for (const row of rows) {
    const cumulativeValue = toNumber(row.cumulative_quantity);
    if (cumulativeValue === null) continue;
    const previousValue = previousCumulativeForRow(cumulativeSnapshotByKey[key], "activity", row);
    if (cumulativeValue + 0.000001 < previousValue) {
      const code = String(row.activity_code || row.activity_title || "ردیف فعالیت").trim();
      return [
        `تجمعی تا امروز برای ${code} کمتر از تجمعی قبلی است. تجمعی قبلی ${formatInputNumber(previousValue)} است؛ برای اصلاح، عدد تجمعی را برابر یا بیشتر وارد کنید.`,
      ];
    }
  }
  return [];
}

async function saveReviewDraftForm(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps): Promise<number> {
  const raw = readForm(moduleKey, tabKey);
  const id = Number(raw.id || 0);
  if (id <= 0) {
    deps.showToast("ابتدا یک گزارش ارسال‌شده را انتخاب کنید.", "error");
    return 0;
  }
  try {
    const payload = formBridge.buildVerifyPayload(raw);
    const res = await dataBridge.saveReviewDraft(id, payload, { fetch: deps.fetch });
    const row = asRecord(res.data);
    fillFormFromLog(moduleKey, tabKey, row, currentFormMode(moduleKey, tabKey), deps);
    setValue(`sl-form-status-${keyOf(moduleKey, tabKey)}`, row.status_code || "SUBMITTED");
    setDrawerDirty(moduleKey, tabKey, false);
    deps.showToast("بررسی مشاور ذخیره شد.", "success");
    await loadBoard(moduleKey, tabKey, deps, true);
    await refreshCommentsAndAttachments(moduleKey, tabKey, id, deps);
    return id;
  } catch (error) {
    deps.showToast(String((error as Error)?.message || "ذخیره بررسی مشاور ناموفق بود."), "error");
    return 0;
  }
}

async function saveForm(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps): Promise<number> {
  const mode = currentFormMode(moduleKey, tabKey);
  const capabilities = boardCapabilities(moduleKey, tabKey, deps);
  if (mode === "verify" && capabilities.canVerify) {
    return saveReviewDraftForm(moduleKey, tabKey, deps);
  }
  const raw = readForm(moduleKey, tabKey);
  const key = keyOf(moduleKey, tabKey);
  const errors = [...formBridge.validateBase(raw), ...validateRestrictedCatalogRows(raw, key), ...validateActivityCumulativeRows(raw, key)];
  if (!validateAndNotify(errors, deps)) return 0;
  const currentId = Number(raw.id || 0);
  try {
    const payload = currentId > 0 ? formBridge.buildUpdatePayload(raw) : formBridge.buildCreatePayload(raw);
    const res = currentId > 0 ? await dataBridge.update(currentId, payload, { fetch: deps.fetch }) : await dataBridge.create(payload, { fetch: deps.fetch });
    const row = asRecord(res.data);
    const id = Number(row.id || 0);
    if (id > 0) {
      selectedByKey[key] = id;
      fillFormFromLog(moduleKey, tabKey, row, currentFormMode(moduleKey, tabKey), deps);
      setValue(`sl-form-id-${key}`, id);
      setValue(`sl-form-status-${key}`, row.status_code || "DRAFT");
      setExistingSectionsVisible(moduleKey, tabKey, true);
      await refreshCommentsAndAttachments(moduleKey, tabKey, id, deps);
      await refreshFormRuntimeData(moduleKey, tabKey, deps);
      setDrawerDirty(moduleKey, tabKey, false);
      deps.showToast("ذخیره با موفقیت انجام شد.", "success");
      await loadBoard(moduleKey, tabKey, deps, true);
      return id;
    }
    return 0;
  } catch (error) {
    deps.showToast(String((error as Error)?.message || "ذخیره ناموفق بود."), "error");
    return 0;
  }
}

async function submitForm(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps): Promise<boolean> {
  const raw = readForm(moduleKey, tabKey);
  const key = keyOf(moduleKey, tabKey);
  const errors = [...formBridge.validateForSubmit(raw), ...validateRestrictedCatalogRows(raw, key), ...validateActivityCumulativeRows(raw, key)];
  if (!validateAndNotify(errors, deps)) return false;
  const confirmed = window.confirm(
    "آیا از ارسال گزارش کارگاهی مطمئن هستید؟\nبعد از ارسال، پیمانکار دیگر امکان ویرایش گزارش را ندارد و گزارش برای تایید مشاور ارسال می‌شود."
  );
  if (!confirmed) return false;
  let id = Number(raw.id || 0);
  if (id <= 0) {
    id = await saveForm(moduleKey, tabKey, deps);
    if (id <= 0) return false;
  } else {
    const savedId = await saveForm(moduleKey, tabKey, deps);
    if (savedId <= 0) return false;
  }
  try {
    const res = await dataBridge.submit(id, { note: null }, { fetch: deps.fetch });
    const row = asRecord(res.data);
    setValue(`sl-form-status-${key}`, row.status_code || "SUBMITTED");
    setDrawerDirty(moduleKey, tabKey, false);
    deps.showToast("ارسال با موفقیت انجام شد.", "success");
    await loadBoard(moduleKey, tabKey, deps, true);
    return true;
  } catch (error) {
    deps.showToast(String((error as Error)?.message || "ارسال ناموفق بود."), "error");
    return false;
  }
}

async function verifyForm(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps): Promise<boolean> {
  const raw = readForm(moduleKey, tabKey);
  const id = Number(raw.id || 0);
  if (id <= 0) {
    deps.showToast("ابتدا یک گزارش ارسال‌شده را انتخاب کنید.", "error");
    return false;
  }
  const confirmed = window.confirm("آیا از تایید نهایی این گزارش کارگاهی مطمئن هستید؟");
  if (!confirmed) return false;
  try {
    const payload = formBridge.buildVerifyPayload(raw);
    const res = await dataBridge.verify(id, payload, { fetch: deps.fetch });
    const row = asRecord(res.data);
    setValue(`sl-form-status-${keyOf(moduleKey, tabKey)}`, row.status_code || "VERIFIED");
    setDrawerDirty(moduleKey, tabKey, false);
    deps.showToast("تایید با موفقیت انجام شد.", "success");
    await loadBoard(moduleKey, tabKey, deps, true);
    await refreshCommentsAndAttachments(moduleKey, tabKey, id, deps);
    return true;
  } catch (error) {
    deps.showToast(String((error as Error)?.message || "تایید ناموفق بود."), "error");
    return false;
  }
}

async function returnForRevisionForm(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps): Promise<boolean> {
  const key = keyOf(moduleKey, tabKey);
  const id = Number(getValue(`sl-form-id-${key}`) || 0);
  if (id <= 0) {
    deps.showToast("ابتدا یک گزارش ارسال‌شده را انتخاب کنید.", "error");
    return false;
  }
  const note = getValue(`sl-comment-input-${key}`);
  try {
    const res = await dataBridge.returnForRevision(id, { note }, { fetch: deps.fetch });
    const row = asRecord(res.data);
    setValue(`sl-form-status-${key}`, row.status_code || "RETURNED");
    setValue(`sl-comment-input-${key}`, "");
    setDrawerDirty(moduleKey, tabKey, false);
    deps.showToast("گزارش برای اصلاح به پیمانکار برگشت داده شد.", "success");
    await loadBoard(moduleKey, tabKey, deps, true);
    closeDrawer(moduleKey, tabKey);
    return true;
  } catch (error) {
    deps.showToast(String((error as Error)?.message || "برگشت گزارش ناموفق بود."), "error");
    return false;
  }
}

async function uploadAttachment(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps): Promise<boolean> {
  const key = keyOf(moduleKey, tabKey);
  const id = Number(getValue(`sl-form-id-${key}`) || 0);
  if (id <= 0) {
    deps.showToast("ابتدا گزارش را ذخیره کنید.", "error");
    return false;
  }
  const input = getElement(`sl-attachment-file-${key}`);
  if (!(input instanceof HTMLInputElement) || !input.files || !input.files.length) {
    deps.showToast("برای بارگذاری، یک فایل انتخاب کنید.", "error");
    return false;
  }
  const files = Array.from(input.files);
  const hadUnsavedChanges = Boolean(drawerDirtyByKey[key]);
  try {
    for (const file of files) {
      const formData = new FormData();
      formData.append("file", file);
      formData.append("section_code", getValue(`sl-attachment-section-${key}`) || "GENERAL");
      formData.append("file_kind", getValue(`sl-attachment-kind-${key}`) || "attachment");
      await dataBridge.uploadAttachment(id, formData, { fetch: deps.fetch });
    }
    input.value = "";
    await refreshCommentsAndAttachments(moduleKey, tabKey, id, deps);
    if (!hadUnsavedChanges) setDrawerDirty(moduleKey, tabKey, false);
    deps.showToast(files.length > 1 ? "پیوست‌ها با موفقیت بارگذاری شدند." : "پیوست با موفقیت بارگذاری شد.", "success");
    return true;
  } catch (error) {
    deps.showToast(String((error as Error)?.message || "بارگذاری ناموفق بود."), "error");
    return false;
  }
}

function rowAttachmentNote(section: SectionKind, rowMeta: Record<string, unknown>): string {
  return (SECTION_ATTACHMENT_NOTE_KEYS[section] || ["note"])
    .map((key) => String(rowMeta[key] || "").trim())
    .filter(Boolean)
    .join(" | ");
}

function rowAttachmentStableRowId(key: string, section: SectionKind, rowIndex: number): number {
  if (section === "report_attachment") return 0;
  const rowEl = getElement(sectionBodyId(section, key))?.querySelector<HTMLTableRowElement>(
    `tr[data-sl-row-index="${rowIndex}"]`
  );
  const dbRowId = Number(rowEl?.dataset.slRowDbId || 0);
  return Number.isFinite(dbRowId) && dbRowId > 0 ? dbRowId : 0;
}

function rowAttachmentTargetRowId(key: string, section: SectionKind, rowIndex: number): number {
  const stableRowId = rowAttachmentStableRowId(key, section, rowIndex);
  return stableRowId > 0 ? stableRowId : rowIndex + 1;
}

async function uploadRowAttachment(
  moduleKey: string,
  tabKey: string,
  section: SectionKind,
  rowIndex: number,
  deps: SiteLogsUiDeps
): Promise<boolean> {
  const key = keyOf(moduleKey, tabKey);
  if (!SECTION_DEFS[section]) {
    deps.showToast("بخش ردیف پیوست معتبر نیست.", "error");
    return false;
  }
  const input = getElement(sectionBodyId(section, key))?.querySelector<HTMLInputElement>(
    `input[data-sl-row-attachment-file="${section}:${rowIndex}"]`
  );
  if (!(input instanceof HTMLInputElement) || !input.files || !input.files.length) {
    deps.showToast("برای این ردیف حداقل یک فایل انتخاب کنید.", "error");
    return false;
  }
  setRowFileStatus(moduleKey, tabKey, section, rowIndex, "pending");
  const files = Array.from(input.files);
  const rowsBeforeSave = collectSectionRows(moduleKey, tabKey, section);
  const rowMeta = asRecord(rowsBeforeSave[rowIndex]);
  let id = Number(getValue(`sl-form-id-${key}`) || 0);
  const hadUnsavedChanges = id > 0 && Boolean(drawerDirtyByKey[key]);
  const needsStableRowId = section !== "report_attachment" && rowAttachmentStableRowId(key, section, rowIndex) <= 0;
  if (id <= 0 || needsStableRowId) {
    id = await saveForm(moduleKey, tabKey, deps);
    if (id <= 0) {
      setRowFileStatus(moduleKey, tabKey, section, rowIndex, "error");
      return false;
    }
  }
  const targetRowId = rowAttachmentTargetRowId(key, section, rowIndex);
  const note = rowAttachmentNote(section, rowMeta);
  try {
    for (const file of files) {
      const formData = new FormData();
      formData.append("file", file);
      formData.append("section_code", attachmentSectionCodeForRowSection(section));
      formData.append("file_kind", "attachment");
      formData.append("row_id", String(targetRowId));
      if (note) formData.append("note", note);
      await dataBridge.uploadAttachment(id, formData, { fetch: deps.fetch });
    }
    input.value = "";
    await refreshCommentsAndAttachments(moduleKey, tabKey, id, deps);
    setRowFileStatus(moduleKey, tabKey, section, rowIndex, "clear");
    if (!hadUnsavedChanges) setDrawerDirty(moduleKey, tabKey, false);
    const sectionTitle = SECTION_DEFS[section]?.title || "ردیف";
    deps.showToast(
      files.length > 1 ? `فایل‌های ردیف ${sectionTitle} بارگذاری شدند.` : `فایل ردیف ${sectionTitle} بارگذاری شد.`,
      "success"
    );
    return true;
  } catch (error) {
    setRowFileStatus(moduleKey, tabKey, section, rowIndex, "error");
    deps.showToast(String((error as Error)?.message || "بارگذاری فایل‌های ردیف ناموفق بود."), "error");
    return false;
  }
}

async function uploadReportAttachmentRow(moduleKey: string, tabKey: string, rowIndex: number, deps: SiteLogsUiDeps): Promise<boolean> {
  return uploadRowAttachment(moduleKey, tabKey, "report_attachment", rowIndex, deps);
}

async function deleteAttachment(moduleKey: string, tabKey: string, attachmentId: number, deps: SiteLogsUiDeps): Promise<boolean> {
  const key = keyOf(moduleKey, tabKey);
  const id = Number(getValue(`sl-form-id-${key}`) || 0);
  if (id <= 0 || attachmentId <= 0) return false;
  const hadUnsavedChanges = Boolean(drawerDirtyByKey[key]);
  try {
    await dataBridge.deleteAttachment(id, attachmentId, { fetch: deps.fetch });
    const body = getElement(`sl-form-report_attachment-body-${key}`);
    body?.querySelectorAll<HTMLInputElement>(`input[data-sl-field="linked_attachment_id"]`).forEach((input) => {
      if (Number(input.value || 0) === attachmentId) {
        const rowEl = input.closest("tr[data-sl-row-index]");
        input.value = "";
        rowEl?.querySelectorAll<HTMLInputElement>(
          `input[data-sl-field="linked_attachment_file_name"], input[data-sl-field="linked_attachment_file_kind"], input[data-sl-field="linked_attachment_download_url"]`
        ).forEach((hidden) => {
          hidden.value = "";
        });
      }
    });
    await refreshCommentsAndAttachments(moduleKey, tabKey, id, deps);
    if (!hadUnsavedChanges) setDrawerDirty(moduleKey, tabKey, false);
    deps.showToast("پیوست حذف شد.", "success");
    return true;
  } catch (error) {
    deps.showToast(String((error as Error)?.message || "حذف ناموفق بود."), "error");
    return false;
  }
}

function addSectionRow(moduleKey: string, tabKey: string, section: SectionKind, deps: SiteLogsUiDeps): void {
  const key = keyOf(moduleKey, tabKey);
  const rows = collectSectionRows(moduleKey, tabKey, section);
  const nextRow: Record<string, unknown> = { sort_order: rows.length };
  if (section === "activity") {
    nextRow.source_system = "MANUAL";
  }
  rows.push(nextRow);
  const mode = (getValue(`sl-form-mode-${key}`) || "create") as FormMode;
  renderSectionRows(moduleKey, tabKey, section, rows, mode, boardCapabilities(moduleKey, tabKey, deps));
  focusSectionRow(moduleKey, tabKey, section, rows.length - 1);
  setDrawerDirty(moduleKey, tabKey, true);
}

function copyLastSectionRow(moduleKey: string, tabKey: string, section: SectionKind, deps: SiteLogsUiDeps): void {
  const key = keyOf(moduleKey, tabKey);
  const rows = collectSectionRows(moduleKey, tabKey, section);
  const source = [...rows].reverse().find((row) => isMeaningfulSectionRow(section, row));
  const clone = source ? { ...source } : {};
  delete clone.id;
  clone.sort_order = rows.length;
  if (section === "report_attachment") {
    delete clone.linked_attachment_id;
    delete clone.linked_attachment_file_name;
    delete clone.linked_attachment_file_kind;
    delete clone.linked_attachment_download_url;
  }
  rows.push(clone);
  const mode = (getValue(`sl-form-mode-${key}`) || "create") as FormMode;
  renderSectionRows(moduleKey, tabKey, section, rows, mode, boardCapabilities(moduleKey, tabKey, deps));
  focusSectionRow(moduleKey, tabKey, section, rows.length - 1);
  setDrawerDirty(moduleKey, tabKey, true);
}

function removeSectionRow(moduleKey: string, tabKey: string, section: SectionKind, index: number, deps: SiteLogsUiDeps): void {
  const rows = collectSectionRows(moduleKey, tabKey, section);
  const filtered = rows.filter((_row, idx) => idx !== index);
  const key = keyOf(moduleKey, tabKey);
  const mode = (getValue(`sl-form-mode-${key}`) || "create") as FormMode;
  renderSectionRows(moduleKey, tabKey, section, filtered.length ? filtered : [{}], mode, boardCapabilities(moduleKey, tabKey, deps));
  setDrawerDirty(moduleKey, tabKey, true);
}

function toggleSection(moduleKey: string, tabKey: string, section: SectionKind): void {
  const key = keyOf(moduleKey, tabKey);
  const collapsed = !isSectionCollapsed(key, section);
  setSectionCollapsed(key, section, collapsed);
  const sectionEl = getElement(`sl-section-${section}-${key}`);
  const content = getElement(`sl-section-content-${section}-${key}`);
  const button = sectionEl?.querySelector<HTMLElement>("[data-sl-action='toggle-section']");
  sectionEl?.classList.toggle("is-collapsed", collapsed);
  if (content instanceof HTMLElement) content.hidden = collapsed;
  if (button) {
    button.setAttribute("aria-expanded", collapsed ? "false" : "true");
    const icon = button.querySelector<HTMLElement>(".material-icons-round");
    if (icon) icon.textContent = collapsed ? "keyboard_arrow_down" : "keyboard_arrow_up";
  }
}

function toggleRowDetail(section: SectionKind, index: number, trigger: HTMLElement): void {
  const row = trigger.closest("tr");
  const body = row?.parentElement;
  const detail = body?.querySelector<HTMLTableRowElement>(`tr[data-sl-row-detail-for="${index}"]`);
  if (!(detail instanceof HTMLTableRowElement)) return;
  const willOpen = detail.hidden;
  detail.hidden = !willOpen;
  trigger.closest("[data-sl-row-menu]")?.querySelector("[data-sl-action='toggle-row-menu']")?.setAttribute("aria-expanded", "false");
}

function jumpToFormSection(moduleKey: string, tabKey: string, target: string): void {
  const key = keyOf(moduleKey, tabKey);
  const normalizedTarget = normalize(target);
  const id =
    normalizedTarget === "base" || normalizedTarget === "summary" || normalizedTarget === "qc"
      ? `sl-section-${normalizedTarget}-${key}`
      : `sl-section-${normalizedTarget}-${key}`;
  const el = getElement(id);
  if (el instanceof HTMLElement) {
    if (["manpower", "equipment", "activity", "material", "issue", "report_attachment"].includes(normalizedTarget)) {
      if (isSectionCollapsed(key, normalizedTarget as SectionKind)) {
        toggleSection(moduleKey, tabKey, normalizedTarget as SectionKind);
      }
    }
    el.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

function focusSectionRow(moduleKey: string, tabKey: string, section: SectionKind, index: number): void {
  const key = keyOf(moduleKey, tabKey);
  window.setTimeout(() => {
    const body = getElement(sectionBodyId(section, key));
    const row = body?.querySelector<HTMLElement>(`tr[data-sl-row-index="${index}"]`);
    const firstKey = meaningfulKeysForSection(section)[0];
    const firstField =
      (firstKey && row?.querySelector<HTMLElement>(`[data-sl-field="${firstKey}"]`)) ||
      row?.querySelector<HTMLElement>("[data-sl-field]:not([type='hidden'])");
    firstField?.focus();
  }, 0);
}

function bindDualFlowActions(): void {
  if (dualFlowBound) return;
  document.addEventListener("click", (event) => {
    const el = event.target && (event.target as HTMLElement).closest ? (event.target as HTMLElement).closest("[data-dual-flow-action]") : null;
    if (!(el instanceof HTMLElement)) return;
    const action = String(el.dataset.dualFlowAction || "").trim().toLowerCase();
    const shell = el.closest(".dual-flow-shell");
    if (!(shell instanceof HTMLElement)) return;
    const flow = action === "show-site-log" ? "site-log" : "comm";
    shell.querySelectorAll<HTMLElement>("[data-dual-flow-action]").forEach((button) => {
      const btnFlow = String(button.dataset.dualFlowAction || "").trim().toLowerCase() === "show-site-log" ? "site-log" : "comm";
      button.classList.toggle("is-active", btnFlow === flow);
    });
    shell.querySelectorAll<HTMLElement>("[data-dual-flow-panel]").forEach((panel) => {
      panel.classList.toggle("is-active", String(panel.dataset.dualFlowPanel || "") === flow);
    });
  });
  dualFlowBound = true;
}

function contextFromElement(el: HTMLElement | null): { moduleKey: string; tabKey: string } | null {
  if (!el) return null;
  const card = el.closest(".site-logs-card[data-module][data-tab]") as HTMLElement | null;
  if (!card) return null;
  const moduleKey = normalize(card.dataset.module);
  const tabKey = normalize(card.dataset.tab);
  if (!moduleKey || !tabKey) return null;
  return { moduleKey, tabKey };
}

function bindActions(deps: SiteLogsUiDeps): void {
  if (actionsBound) return;
  const workflowActionHandlers = {
    saveForm: (moduleKey: string, tabKey: string) => {
      void saveForm(moduleKey, tabKey, deps);
    },
    submitForm: (moduleKey: string, tabKey: string) => {
      void submitForm(moduleKey, tabKey, deps);
    },
    verifyForm: (moduleKey: string, tabKey: string) => {
      void verifyForm(moduleKey, tabKey, deps);
    },
    returnForm: (moduleKey: string, tabKey: string) => {
      void returnForRevisionForm(moduleKey, tabKey, deps);
    },
  };

  document.addEventListener("click", (event) => {
    const actionEl = event.target && (event.target as HTMLElement).closest ? (event.target as HTMLElement).closest("[data-sl-action]") : null;
    if (!(actionEl instanceof HTMLElement)) {
      if ((event.target as HTMLElement | null)?.closest?.(".archive-row-menu-dropdown")) return;
      closeSiteLogRowMenus();
      return;
    }
    const action = normalize(actionEl.dataset.slAction);
    if (action !== "toggle-row-menu") {
      closeSiteLogRowMenus();
    }
    const context = contextFromElement(actionEl);
    if (!context) return;

    if (action === "toggle-row-menu") {
      toggleSiteLogRowMenu(actionEl);
      return;
    }
    if (action === "toggle-section") {
      toggleSection(context.moduleKey, context.tabKey, normalize(actionEl.dataset.slSection) as SectionKind);
      return;
    }
    if (action === "toggle-row-detail") {
      toggleRowDetail(normalize(actionEl.dataset.slSection) as SectionKind, Number(actionEl.dataset.slIndex || 0), actionEl);
      return;
    }
    if (action === "jump-section") {
      jumpToFormSection(context.moduleKey, context.tabKey, String(actionEl.dataset.slTarget || ""));
      return;
    }
    if (action === "open-form") {
      void openCreateDrawer(context.moduleKey, context.tabKey, deps);
      return;
    }
    const openMode = siteLogOpenModeForAction(action);
    if (openMode) {
      void openExistingDrawer(context.moduleKey, context.tabKey, Number(actionEl.dataset.slId || 0), openMode, deps);
      return;
    }
    if (action === "refresh") {
      void loadBoard(context.moduleKey, context.tabKey, deps, true);
      return;
    }
    if (action === "drawer-close" || action === "close-form") {
      closeDrawer(context.moduleKey, context.tabKey);
      return;
    }
    if (action === "download-detail-pdf") {
      void downloadDetailPdf(context.moduleKey, context.tabKey, deps, actionEl);
      return;
    }
    if (action === "preview-attachment") {
      event.preventDefault();
      void previewSiteLogAttachment(Number(actionEl.dataset.slAttachmentId || 0), String(actionEl.dataset.slFileName || ""), deps);
      return;
    }
    if (action === "print-detail-summary" || action === "print-detail-full") {
      const key = keyOf(context.moduleKey, context.tabKey);
      const row = detailRowByKey[key];
      if (!row) {
        deps.showToast("اطلاعات گزارش برای چاپ در دسترس نیست.", "error");
        return;
      }
      const mode = action === "print-detail-summary" ? "summary" : "full";
      const ok = openPrintHtml(
        buildSiteLogPrintHtml(row, mode),
        `${mode === "summary" ? "خلاصه گزارش کارگاهی" : "گزارش کارگاهی"} - ${textValue(row.log_no, "print")}`
      );
      if (!ok) {
        deps.showToast("باز کردن پنجره چاپ توسط مرورگر مسدود شد.", "error");
      }
      return;
    }
    if (handleSiteLogWorkflowAction(action, context, workflowActionHandlers)) return;
    if (action === "upload-attachment") {
      void uploadAttachment(context.moduleKey, context.tabKey, deps);
      return;
    }
    const rowAttachmentSection = siteLogRowAttachmentSectionForAction(action, actionEl.dataset.slSection);
    if (rowAttachmentSection) {
      void uploadRowAttachment(context.moduleKey, context.tabKey, rowAttachmentSection, Number(actionEl.dataset.slIndex || 0), deps);
      return;
    }
    if (action === "delete-attachment") {
      void deleteAttachment(context.moduleKey, context.tabKey, Number(actionEl.dataset.slAttachmentId || 0), deps);
      return;
    }
    if (action === "add-activity-option") {
      addActivityOptionRow(context.moduleKey, context.tabKey, deps);
      return;
    }
    const sectionRowAction = siteLogSectionRowActionForAction(action);
    if (sectionRowAction) {
      const section = normalize(actionEl.dataset.slSection) as SectionKind;
      if (sectionRowAction === "add") {
        addSectionRow(context.moduleKey, context.tabKey, section, deps);
      } else if (sectionRowAction === "copy-last") {
        copyLastSectionRow(context.moduleKey, context.tabKey, section, deps);
      } else {
        removeSectionRow(context.moduleKey, context.tabKey, section, Number(actionEl.dataset.slIndex || -1), deps);
      }
      return;
    }
  });

  document.addEventListener("input", (event) => {
    const actionEl = event.target && (event.target as HTMLElement).closest ? (event.target as HTMLElement).closest("[data-sl-action]") : null;
    const target = event.target as HTMLElement;
    const context = contextFromElement(target || null);
    if (!context) return;
    if (isReadonlySiteLogField(event.target)) {
      restoreReadonlyCumulativeValue(event.target);
      event.preventDefault();
      return;
    }
    if (actionEl instanceof HTMLElement && normalize(actionEl.dataset.slAction) === "filter-search") {
      debouncedLoad(context.moduleKey, context.tabKey, deps);
      return;
    }
    const key = keyOf(context.moduleKey, context.tabKey);
    if ((target?.id || "") === `sl-form-qc-open-punch-${key}`) {
      renderQcSnapshot(context.moduleKey, context.tabKey);
    }
    if (target instanceof HTMLInputElement && target.type === "file") {
      return;
    }
    if (target instanceof HTMLInputElement && target.dataset.slTypeahead === "catalog") {
      applyCatalogTypeaheadValue(target, false);
    }
    if (target instanceof HTMLInputElement && target.dataset.slTypeahead === "activity-title") {
      applyActivityTitleTypeaheadValue(context.moduleKey, context.tabKey, target, false);
    }
    if (target instanceof HTMLInputElement && target.dataset.slTypeahead === "activity-code") {
      applyActivityCodeTypeaheadValue(context.moduleKey, context.tabKey, target, false);
    }
    applyAutoCumulativeFromTarget(context.moduleKey, context.tabKey, target);
    if (target?.closest?.(".ci-drawer-body")) {
      setDrawerDirty(context.moduleKey, context.tabKey, true);
      const rowEl = target.closest?.("tr[data-sl-row-index], tr[data-sl-row-detail-for]") as HTMLElement | null;
      const sectionEl = target.closest?.("[data-sl-section-wrap]") as HTMLElement | null;
      const section = normalize(sectionEl?.dataset.slSectionWrap) as SectionKind;
      if (rowEl && SECTION_DEFS[section]) updateSectionChrome(context.moduleKey, context.tabKey, section);
    }
  });

  document.addEventListener("change", (event) => {
    const actionEl = event.target && (event.target as HTMLElement).closest ? (event.target as HTMLElement).closest("[data-sl-action]") : null;
    const context = contextFromElement((event.target as HTMLElement) || null);
    if (!context) return;
    if (isReadonlySiteLogField(event.target)) {
      restoreReadonlyCumulativeValue(event.target);
      event.preventDefault();
      return;
    }
    if (actionEl instanceof HTMLElement) {
      const action = normalize(actionEl.dataset.slAction);
      const filterAction = siteLogBoardFilterActionForAction(action);
      if (filterAction === "organization") {
        syncBoardContractFilterOptions(context.moduleKey, context.tabKey);
        void loadBoard(context.moduleKey, context.tabKey, deps, true);
        return;
      }
      if (filterAction === "reload") {
        void loadBoard(context.moduleKey, context.tabKey, deps, true);
        return;
      }
    }
    const targetId = (event.target as HTMLElement)?.id || "";
    const key = keyOf(context.moduleKey, context.tabKey);
    if (targetId === `sl-form-organization-${key}`) {
      setValue(`sl-form-contract-number-${key}`, "");
      syncOrganizationContractSubjectOptions(context.moduleKey, context.tabKey, {});
      void refreshFormRuntimeData(context.moduleKey, context.tabKey, deps);
    }
    if (targetId === `sl-form-contract-subject-${key}`) {
      syncSelectedContractSnapshot(context.moduleKey, context.tabKey);
      void refreshFormRuntimeData(context.moduleKey, context.tabKey, deps);
    }
    if (targetId === `sl-form-project-${key}`) {
      syncProjectBlockOptions(context.moduleKey, context.tabKey, "");
      rerenderSection(context.moduleKey, context.tabKey, "manpower", deps);
      rerenderSection(context.moduleKey, context.tabKey, "equipment", deps);
      rerenderSection(context.moduleKey, context.tabKey, "activity", deps);
      rerenderSection(context.moduleKey, context.tabKey, "material", deps);
      void refreshFormRuntimeData(context.moduleKey, context.tabKey, deps);
    }
    if (targetId === `sl-form-log-date-${key}`) {
      void refreshFormRuntimeData(context.moduleKey, context.tabKey, deps);
    }
    const targetEl = event.target as HTMLElement;
    if (targetEl instanceof HTMLInputElement && targetEl.type === "file") {
      const marker = String(targetEl.dataset.slRowAttachmentFile || "");
      const [sectionRaw, indexRaw] = marker.split(":");
      const section = normalize(sectionRaw) as SectionKind;
      if (SECTION_DEFS[section] && targetEl.files && targetEl.files.length) {
        setRowFileStatus(context.moduleKey, context.tabKey, section, Number(indexRaw || 0), "pending");
      }
      return;
    }
    if (targetEl instanceof HTMLSelectElement && targetEl.dataset.slMaterialFilter) {
      handleMaterialFilterChange(targetEl);
    }
    if (targetEl instanceof HTMLSelectElement && targetEl.dataset.slCatalogSelect === "1") {
      applyCatalogSelectValue(targetEl);
    }
    if (targetEl instanceof HTMLSelectElement && targetEl.dataset.slPmsStepSelect) {
      applyPmsStepSelectValue(context.moduleKey, context.tabKey, targetEl);
    }
    if (handleActivityScopeChange(context.moduleKey, context.tabKey, targetEl, deps)) {
      return;
    }
    if (targetEl instanceof HTMLInputElement && targetEl.dataset.slTypeahead === "catalog") {
      applyCatalogTypeaheadValue(targetEl, true);
    }
    if (targetEl instanceof HTMLInputElement && targetEl.dataset.slTypeahead === "activity-title") {
      if (applyActivityTitleTypeaheadValue(context.moduleKey, context.tabKey, targetEl, true)) {
        rerenderSection(context.moduleKey, context.tabKey, "activity", deps);
      }
    }
    if (targetEl instanceof HTMLInputElement && targetEl.dataset.slTypeahead === "activity-code") {
      if (applyActivityCodeTypeaheadValue(context.moduleKey, context.tabKey, targetEl, true)) {
        rerenderSection(context.moduleKey, context.tabKey, "activity", deps);
      }
    }
    applyAutoCumulativeFromTarget(context.moduleKey, context.tabKey, targetEl);
    if (targetEl?.closest?.(".ci-drawer-body")) {
      setDrawerDirty(context.moduleKey, context.tabKey, true);
    }
  });

  document.addEventListener("keydown", (event) => {
    const target = event.target as HTMLElement | null;
    const context = contextFromElement(target || null);
    if (isReadonlySiteLogField(event.target)) {
      const allowed = ["Tab", "Shift", "Control", "Alt", "Meta", "Escape"].includes(event.key);
      if (!allowed) event.preventDefault();
      return;
    }
    if (event.key === "Enter" && context && target instanceof HTMLInputElement) {
      const key = keyOf(context.moduleKey, context.tabKey);
      if ((target.id || "") === `sl-activity-picker-${key}`) {
        event.preventDefault();
        addActivityOptionRow(context.moduleKey, context.tabKey, deps);
        return;
      }
      if (target.dataset.slTypeahead === "activity-title") {
        event.preventDefault();
        if (applyActivityTitleTypeaheadValue(context.moduleKey, context.tabKey, target, true)) {
          rerenderSection(context.moduleKey, context.tabKey, "activity", deps);
        }
        return;
      }
      if (target.dataset.slTypeahead === "activity-code") {
        event.preventDefault();
        if (applyActivityCodeTypeaheadValue(context.moduleKey, context.tabKey, target, true)) {
          rerenderSection(context.moduleKey, context.tabKey, "activity", deps);
        }
        return;
      }
    }
    if (event.key !== "Escape") return;
    closeSiteLogRowMenus();
  });

  document.addEventListener("beforeinput", (event) => {
    if (isReadonlySiteLogField(event.target)) {
      event.preventDefault();
    }
  });

  document.addEventListener("paste", (event) => {
    if (isReadonlySiteLogField(event.target)) {
      event.preventDefault();
    }
  });

  document.addEventListener("drop", (event) => {
    if (isReadonlySiteLogField(event.target)) {
      event.preventDefault();
    }
  });

  document.addEventListener(
    "wheel",
    (event) => {
      if (isReadonlySiteLogField(event.target)) {
        event.preventDefault();
      }
    },
    { passive: false }
  );

  actionsBound = true;
}

async function ensureCatalog(deps: SiteLogsUiDeps): Promise<boolean> {
  if (catalogCache) return true;
  const payload = await dataBridge.catalog({ fetch: deps.fetch });
  catalogCache = payload;
  return true;
}

function ensureBoards(moduleKey: string, deps: SiteLogsUiDeps): Array<{ moduleKey: string; tabKey: string }> {
  bindDualFlowActions();
  bindActions(deps);
  const roots = document.querySelectorAll(`.site-logs-root[data-module="${normalize(moduleKey)}"][data-tab]`);
  const contexts: Array<{ moduleKey: string; tabKey: string }> = [];
  roots.forEach((root) => {
    const m = normalize(root.getAttribute("data-module"));
    const t = normalize(root.getAttribute("data-tab"));
    if (!m || !t) return;
    if (!root.innerHTML.trim()) {
      root.innerHTML = buildBoardCard(m, t, deps);
    }
    const key = keyOf(m, t);
    if (!modeByKey[key]) modeByKey[key] = "create";
    ensureShamsiInputs(m, t);
    contexts.push({ moduleKey: m, tabKey: t });
  });
  return contexts;
}

async function onTabOpened(moduleKey: string, tabKey: string, deps: SiteLogsUiDeps): Promise<boolean> {
  await ensureCatalog(deps);
  const contexts = ensureBoards(moduleKey, deps);
  const target = contexts.find((ctx) => ctx.tabKey === normalize(tabKey));
  if (!target) return false;
  await loadBoard(target.moduleKey, target.tabKey, deps, true);
  return true;
}

async function initModule(moduleKey: string, deps: SiteLogsUiDeps): Promise<boolean> {
  await ensureCatalog(deps);
  const contexts = ensureBoards(moduleKey, deps);
  if (!contexts.length) return false;
  for (const ctx of contexts) {
    await loadBoard(ctx.moduleKey, ctx.tabKey, deps, true);
  }
  return true;
}

export function createSiteLogsUiBridge(): SiteLogsUiBridge {
  return {
    onTabOpened,
    initModule,
  };
}

if (typeof window !== "undefined") {
  window.addEventListener("site-log-catalogs:updated", () => {
    catalogCache = null;
  });
}
