// @ts-nocheck

import { csvUrl, getPaymentWorkActivitiesSummary, getPaymentWorkActivityBoq, getSourceReport, listMeasurements, listPaymentWorkActivities, listPaymentWorkReport, patchActivityQcFeedback, patchMeasurement, patchPaymentWorkBoqMeasurement, paymentWorkReportCsvUrl, transitionMeasurement } from "./project_control_data";

export interface ProjectControlUiDeps {
  fetch: (url: string, init?: RequestInit) => Promise<Response>;
  canEdit: () => boolean;
  canAdmin?: () => boolean;
  showToast: (message: string, type?: string) => void;
  cache: Record<string, unknown>;
}

export interface ProjectControlUiBridge {
  onTabOpened(moduleKey: string, tabKey: string, deps: ProjectControlUiDeps): Promise<boolean>;
  initModule(moduleKey: string, deps: ProjectControlUiDeps): Promise<boolean>;
}

const sections = [
  { key: "payment", label: "کارکرد / صورت‌وضعیت" },
  { key: "payment_summary", label: "مجموع صورت‌وضعیت" },
];
const paymentQuickFilters = [
  { key: "all", label: "همه" },
  { key: "no_boq", label: "بدون BOQ" },
  { key: "pending", label: "در انتظار مقدار سرپرست" },
  { key: "supervisor_done", label: "تکمیل سرپرست" },
  { key: "ready", label: "آماده Verify" },
  { key: "verified", label: "Verified" },
  { key: "qc_failed", label: "QC رد شده" },
  { key: "warning", label: "هشداردار" },
];
const DEFAULT_SECTION = "payment";
const MEASUREMENT_FIELD_SELECTOR = "[data-pcm-field]";
const PAYMENT_BOQ_FIELD_SELECTOR = "[data-pcw-boq-field]";
const PAYMENT_BOQ_DIMENSION_FIELDS = [
  "measurement_count",
  "measurement_length",
  "measurement_height",
  "measurement_width",
  "measurement_unit_weight",
  "deduction_quantity",
];
const ACTIVITY_QC_FEEDBACK_SELECTOR = "[data-pcm-qc-feedback-station], [data-pcm-qc-feedback-status]";
const PC_INTERACTIVE_SELECTOR = `${MEASUREMENT_FIELD_SELECTOR}, ${PAYMENT_BOQ_FIELD_SELECTOR}, ${ACTIVITY_QC_FEEDBACK_SELECTOR}`;
const PAYMENT_WORK_SCOPE_FILTERS = [
  "project",
  "organization_ids",
  "organization_contract_id",
  "organization_name",
  "discipline",
  "date_from",
  "date_to",
  "work_package",
  "activity_code",
  "pms_template_code",
  "search",
];
const PAYMENT_WORK_SCOPE_STORAGE_KEY = "mdr.project_control.payment_scope.v1";
const PAYMENT_WORK_PERSISTED_FILTERS = [
  ...PAYMENT_WORK_SCOPE_FILTERS,
  "qc_status",
  "measurement_status",
  "page_size",
];
const state: Record<string, any> = {};

function isAbortError(err: unknown): boolean {
  return err instanceof Error && err.name === "AbortError";
}
function depsWithSignal(deps: ProjectControlUiDeps, signal: AbortSignal): ProjectControlUiDeps {
  return {
    ...deps,
    fetch: (url: string, init?: RequestInit) => deps.fetch(url, { ...(init || {}), signal }),
  };
}
function normalize(v: unknown): string { return String(v ?? "").trim().toLowerCase(); }
function upper(v: unknown): string { return String(v ?? "").trim().toUpperCase(); }
function keyOf(m: unknown, t: unknown): string { return `${normalize(m)}-${normalize(t)}`; }
function esc(v: unknown): string {
  return String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}
function asArray(v: unknown): any[] { return Array.isArray(v) ? v : []; }
function q(root: HTMLElement, selector: string): HTMLElement | null { return root.querySelector(selector); }
function value(root: HTMLElement, selector: string): string {
  const el = q(root, selector);
  if (el instanceof HTMLSelectElement && el.multiple) {
    return Array.from(el.selectedOptions).map((option) => String(option.value || "").trim()).filter(Boolean).join(",");
  }
  if (el instanceof HTMLInputElement || el instanceof HTMLSelectElement) return String(el.value || "").trim();
  return "";
}
function hasFilterValue(control: HTMLInputElement | HTMLSelectElement): boolean {
  if (control instanceof HTMLSelectElement && control.multiple) {
    return Array.from(control.selectedOptions).some((option) => String(option.value || "").trim() !== "");
  }
  return String(control.value || "").trim() !== "";
}
function clearFilterControl(control: HTMLInputElement | HTMLSelectElement): void {
  if (control instanceof HTMLSelectElement && control.multiple) {
    Array.from(control.options).forEach((option) => {
      option.selected = false;
    });
    return;
  }
  control.value = "";
}
function projectControlStorage(): Storage | null {
  try {
    return window.localStorage || null;
  } catch {
    return null;
  }
}
function readPaymentWorkScopePreference(): Record<string, string> {
  const storage = projectControlStorage();
  if (!storage) return {};
  try {
    const parsed = JSON.parse(storage.getItem(PAYMENT_WORK_SCOPE_STORAGE_KEY) || "{}");
    const rawFilters = parsed && typeof parsed === "object" && parsed.filters && typeof parsed.filters === "object"
      ? parsed.filters
      : parsed;
    const filters: Record<string, string> = {};
    for (const key of PAYMENT_WORK_PERSISTED_FILTERS) {
      const raw = rawFilters?.[key];
      const value = Array.isArray(raw) ? raw.map((item) => String(item || "").trim()).filter(Boolean).join(",") : String(raw || "").trim();
      if (value) filters[key] = value;
    }
    return filters;
  } catch {
    return {};
  }
}
function writePaymentWorkScopePreference(root: HTMLElement): void {
  const storage = projectControlStorage();
  if (!storage) return;
  const filters: Record<string, string> = {};
  for (const key of PAYMENT_WORK_PERSISTED_FILTERS) {
    const raw = value(root, `[data-pc-filter='${key}']`);
    if (raw) filters[key] = raw;
  }
  try {
    if (Object.keys(filters).length) {
      storage.setItem(PAYMENT_WORK_SCOPE_STORAGE_KEY, JSON.stringify({ filters, updated_at: new Date().toISOString() }));
    } else {
      storage.removeItem(PAYMENT_WORK_SCOPE_STORAGE_KEY);
    }
  } catch {
    // Preference storage is a convenience; ignore quota/private-mode failures.
  }
}
function clearPaymentWorkScopePreference(): void {
  const storage = projectControlStorage();
  if (!storage) return;
  try {
    storage.removeItem(PAYMENT_WORK_SCOPE_STORAGE_KEY);
  } catch {
    // Ignore storage failures.
  }
}
function applyFilterControlValue(control: HTMLInputElement | HTMLSelectElement, rawValue: unknown): boolean {
  const raw = Array.isArray(rawValue)
    ? rawValue.map((item) => String(item || "").trim()).filter(Boolean).join(",")
    : String(rawValue || "").trim();
  if (!raw) return false;
  if (control instanceof HTMLSelectElement && control.multiple) {
    const wanted = new Set(raw.split(",").map((item) => item.trim()).filter(Boolean));
    const options = Array.from(control.options).filter((option) => !option.disabled);
    if (!options.length) {
      control.dataset.pcPendingValue = Array.from(wanted).join(",");
      return false;
    }
    let changed = false;
    options.forEach((option) => {
      const shouldSelect = wanted.has(String(option.value || "").trim());
      if (option.selected !== shouldSelect) {
        option.selected = shouldSelect;
        changed = true;
      }
    });
    delete control.dataset.pcPendingValue;
    return changed;
  }
  if (control.value !== raw) {
    control.value = raw;
    return true;
  }
  return false;
}
function applyPaymentWorkScopePreference(root: HTMLElement): boolean {
  const filters = readPaymentWorkScopePreference();
  let changed = false;
  for (const [filterKey, raw] of Object.entries(filters)) {
    const control = q(root, `[data-pc-filter='${filterKey}']`) as HTMLInputElement | HTMLSelectElement | null;
    if (!control) continue;
    changed = applyFilterControlValue(control, raw) || changed;
  }
  if (changed) updateFilterSummary(root);
  return changed;
}
function canReopenMeasurements(deps: ProjectControlUiDeps): boolean {
  if (typeof deps.canAdmin === "function" && deps.canAdmin()) return true;
  const user = (deps.cache?.currentUser || (window as any).CURRENT_USER || (window as any).authManager?.user || {}) as any;
  return user?.is_system_admin === true;
}
function rootFor(moduleKey: string, tabKey: string): HTMLElement | null {
  return document.querySelector(`.project-control-root[data-module="${normalize(moduleKey)}"][data-tab="${normalize(tabKey)}"]`);
}
function currentSection(key: string): string {
  const section = String(state[key]?.section || "");
  return sections.some((item) => item.key === section) ? section : DEFAULT_SECTION;
}
function setSection(key: string, raw: unknown): string {
  const requested = String(raw || "").trim();
  const section = sections.some((item) => item.key === requested) ? requested : DEFAULT_SECTION;
  state[key] ||= {};
  state[key].section = section;
  return section;
}
function isPaymentLikeSection(section: string): boolean {
  return section === "payment" || section === "payment_summary";
}
function paymentQuickFilter(key: string): string {
  const current = String(state[key]?.paymentQuickFilter || "all");
  return paymentQuickFilters.some((item) => item.key === current) ? current : "all";
}
function setPaymentQuickFilter(key: string, raw: unknown): string {
  const requested = String(raw || "all");
  const filter = paymentQuickFilters.some((item) => item.key === requested) ? requested : "all";
  state[key] ||= {};
  state[key].paymentQuickFilter = filter;
  return filter;
}
function paymentAdvancedFiltersOpen(key: string): boolean {
  return state[key]?.paymentAdvancedFiltersOpen === true;
}
function setPaymentAdvancedFiltersOpen(key: string, open: boolean): void {
  state[key] ||= {};
  state[key].paymentAdvancedFiltersOpen = open === true;
}
function filterFieldAppliesToSection(item: HTMLElement, section: string): boolean {
  const sectionScoped = item.hasAttribute("data-pc-activity-filter")
    || item.hasAttribute("data-pc-material-filter")
    || item.hasAttribute("data-pc-payment-filter");
  if (!sectionScoped) return true;
  return (item.hasAttribute("data-pc-activity-filter") && section === "activity")
    || (item.hasAttribute("data-pc-material-filter") && section === "material")
    || (item.hasAttribute("data-pc-payment-filter") && isPaymentLikeSection(section));
}
function syncPaymentAdvancedFilters(root: HTMLElement, key: string, section: string): void {
  const paymentLike = isPaymentLikeSection(section);
  const advancedOpen = paymentLike && paymentAdvancedFiltersOpen(key);
  const panel = q(root, "[data-pc-filter-panel]");
  if (panel) {
    panel.dataset.pcAdvancedOpen = advancedOpen ? "true" : "false";
  }
  root.querySelectorAll("[data-pc-advanced-filter]").forEach((el) => {
    const item = el as HTMLElement;
    item.hidden = !(advancedOpen && filterFieldAppliesToSection(item, section));
  });
  const advancedToggle = q(root, "[data-pc-action='toggle-payment-advanced']");
  if (advancedToggle) {
    advancedToggle.setAttribute("aria-expanded", advancedOpen ? "true" : "false");
    advancedToggle.classList.toggle("active", advancedOpen);
    const label = advancedToggle.querySelector("[data-pc-advanced-label]");
    if (label) label.textContent = advancedOpen ? "بستن فیلترهای پیشرفته" : "فیلترهای پیشرفته";
  }
}
function organizationOptionLabel(row: any): string {
  const name = String(row?.name || row?.name_p || row?.name_e || "").trim();
  const code = String(row?.code || "").trim();
  const type = String(row?.org_type || "").trim();
  return [name || code || row?.id, code && name ? code : "", type].filter(Boolean).join(" | ");
}
function contractOptionLabel(row: any): string {
  const number = String(row?.contract_number || row?.number || row?.code || "").trim();
  const subject = String(row?.subject || row?.title || "").trim();
  const organization = String(row?.organization_label || "").trim();
  const block = String(row?.block_label || row?.block_code || "").trim();
  const main = [number, subject].filter(Boolean).join(" - ") || String(row?.id || "");
  return [main, organization, block].filter(Boolean).join(" | ");
}
function flattenOrganizationContracts(rows: any[]): any[] {
  const contracts: any[] = [];
  for (const row of asArray(rows)) {
    const orgId = Number(row?.id || 0);
    if (!orgId) continue;
    const orgLabel = organizationOptionLabel(row);
    for (const contract of asArray(row?.contracts)) {
      if (!Number(contract?.id || 0)) continue;
      contracts.push({
        ...contract,
        organization_id: orgId,
        organization_label: orgLabel,
      });
    }
  }
  return contracts.sort((a, b) => {
    const orgA = String(a.organization_label || "");
    const orgB = String(b.organization_label || "");
    if (orgA !== orgB) return orgA.localeCompare(orgB);
    return Number(a.sort_order || 0) - Number(b.sort_order || 0) || Number(a.id || 0) - Number(b.id || 0);
  });
}
function selectedOrganizationIdSet(root: HTMLElement): Set<string> {
  const raw = value(root, "[data-pc-filter='organization_ids']");
  return new Set(raw.split(",").map((item) => item.trim()).filter(Boolean));
}
function syncContractFilterOptions(root: HTMLElement): void {
  const select = q(root, "[data-pc-filter='organization_contract_id']") as HTMLSelectElement | null;
  if (!select) return;
  const key = keyOf(root.dataset.module, root.dataset.tab);
  const selectedOrgIds = selectedOrganizationIdSet(root);
  const contracts = asArray(state[key]?.organizationContracts);
  const preferred = String(select.dataset.pcPendingValue || readPaymentWorkScopePreference().organization_contract_id || select.value || "").trim();
  const filtered = selectedOrgIds.size
    ? contracts.filter((row) => selectedOrgIds.has(String(row?.organization_id || "")))
    : contracts;
  select.innerHTML = [
    `<option value="">همه قراردادها</option>`,
    ...filtered.map((row) => `<option value="${esc(row.id)}">${esc(contractOptionLabel(row))}</option>`),
  ].join("");
  if (preferred && Array.from(select.options).some((option) => option.value === preferred)) {
    select.value = preferred;
    delete select.dataset.pcPendingValue;
  } else {
    select.value = "";
  }
}
function projectOptionLabel(row: any): string {
  const code = String(row?.code || row?.project_code || "").trim();
  const name = String(row?.project_name || row?.name || row?.name_p || row?.name_e || "").trim();
  if (code && name && normalize(code) !== normalize(name)) return `${code} - ${name}`;
  return code || name || String(row?.id || "");
}
async function hydrateProjectFilter(root: HTMLElement, deps: ProjectControlUiDeps): Promise<void> {
  const select = q(root, "[data-pc-filter='project']") as HTMLSelectElement | null;
  if (!select || select.dataset.pcLoaded === "1" || select.dataset.pcLoading === "1") return;
  const key = keyOf(root.dataset.module, root.dataset.tab);
  const pendingValue = String(select.dataset.pcPendingValue || readPaymentWorkScopePreference().project || "").trim();
  select.dataset.pcLoading = "1";
  select.innerHTML = `<option value="">در حال دریافت پروژه‌ها...</option>`;
  try {
    const resp = await deps.fetch("/api/v1/settings/projects");
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || data?.ok === false) throw new Error(data?.detail || "لیست پروژه‌ها دریافت نشد.");
    const rows = asArray(data?.items).filter((row) => {
      const code = String(row?.code || row?.project_code || "").trim();
      return Boolean(code) && row?.is_active !== false;
    });
    select.innerHTML = [
      `<option value="">انتخاب پروژه</option>`,
      ...rows.map((row) => {
        const code = String(row?.code || row?.project_code || "").trim();
        return `<option value="${esc(code)}">${esc(projectOptionLabel(row))}</option>`;
      }),
    ].join("");
    if (!rows.length) select.innerHTML = `<option value="">پروژه‌ای برای انتخاب نیست</option>`;
    select.dataset.pcLoaded = "1";
    let selectionChanged = false;
    if (pendingValue) {
      selectionChanged = applyFilterControlValue(select, pendingValue);
    } else if (rows.length === 1 && !value(root, "[data-pc-filter='project']")) {
      select.value = String(rows[0]?.code || rows[0]?.project_code || "").trim();
      selectionChanged = Boolean(select.value);
      if (selectionChanged) writePaymentWorkScopePreference(root);
    }
    if (selectionChanged) {
      updateFilterSummary(root);
      setCurrentPage(key, 1);
      if (isPaymentLikeSection(currentSection(key))) {
        void load(root, key, deps, { force: true });
      }
    }
  } catch (err) {
    select.innerHTML = `<option value="">خطا در دریافت پروژه‌ها</option>`;
    select.dataset.pcLoaded = "0";
    deps.showToast(err instanceof Error ? err.message : "لیست پروژه‌ها دریافت نشد.", "warning");
  } finally {
    delete select.dataset.pcLoading;
  }
}
async function hydrateOrganizationFilter(root: HTMLElement, deps: ProjectControlUiDeps): Promise<void> {
  const select = q(root, "[data-pc-filter='organization_ids']") as HTMLSelectElement | null;
  if (!select || select.dataset.pcLoaded === "1" || select.dataset.pcLoading === "1") return;
  const key = keyOf(root.dataset.module, root.dataset.tab);
  const pendingValue = String(select.dataset.pcPendingValue || readPaymentWorkScopePreference().organization_ids || "").trim();
  select.dataset.pcLoading = "1";
  select.innerHTML = `<option disabled>در حال دریافت سازمان‌ها...</option>`;
  try {
    const resp = await deps.fetch("/api/v1/settings/organizations?include_inactive=false");
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || data?.ok === false) throw new Error(data?.detail || "لیست سازمان‌ها دریافت نشد.");
    const rows = asArray(data?.items).filter((row) => Number(row?.id || 0) > 0);
    state[key] ||= {};
    state[key].organizationContracts = flattenOrganizationContracts(rows);
    select.innerHTML = rows.map((row) => `
      <option value="${esc(row.id)}">${esc(organizationOptionLabel(row))}</option>
    `).join("");
    if (!rows.length) select.innerHTML = `<option disabled>سازمانی برای انتخاب نیست</option>`;
    select.dataset.pcLoaded = "1";
    let selectionChanged = false;
    if (pendingValue) {
      selectionChanged = applyFilterControlValue(select, pendingValue);
    } else if (rows.length === 1 && !value(root, "[data-pc-filter='organization_ids']")) {
      const first = Array.from(select.options).find((option) => !option.disabled);
      if (first) {
        first.selected = true;
        selectionChanged = true;
        writePaymentWorkScopePreference(root);
      }
    }
    syncContractFilterOptions(root);
    if (selectionChanged) {
      updateFilterSummary(root);
      setCurrentPage(key, 1);
      if (isPaymentLikeSection(currentSection(key))) {
        void load(root, key, deps, { force: true });
      }
    }
  } catch (err) {
    select.innerHTML = `<option disabled>خطا در دریافت سازمان‌ها</option>`;
    select.dataset.pcLoaded = "0";
    deps.showToast(err instanceof Error ? err.message : "لیست سازمان‌ها دریافت نشد.", "warning");
  } finally {
    delete select.dataset.pcLoading;
  }
}
async function fetchJson(deps: ProjectControlUiDeps, url: string): Promise<any> {
  const resp = await deps.fetch(url);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok || data?.ok === false) throw new Error(data?.detail || "گزارش کنترل پروژه دریافت نشد.");
  return data;
}
function filenameFromDisposition(headerValue: string | null, fallback: string): string {
  const raw = String(headerValue || "");
  const utf8 = raw.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8) {
    try {
      return decodeURIComponent(utf8[1] || "") || fallback;
    } catch {
      return utf8[1] || fallback;
    }
  }
  const normal = raw.match(/filename="?([^";]+)"?/i);
  return normal?.[1] || fallback;
}
async function downloadCsv(deps: ProjectControlUiDeps, url: string, fallbackName: string): Promise<void> {
  try {
    const response = await deps.fetch(url);
    if (!response.ok) {
      const text = await response.text().catch(() => "");
      let message = text || `دانلود CSV ناموفق بود. (${response.status})`;
      try {
        const body = JSON.parse(text || "{}");
        message = body?.detail || body?.message || message;
      } catch {
        // Keep server text for non-JSON failures.
      }
      throw new Error(message);
    }
    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filenameFromDisposition(response.headers.get("Content-Disposition"), fallbackName);
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 5000);
    deps.showToast("خروجی CSV آماده شد.", "success");
  } catch (err) {
    deps.showToast(err instanceof Error ? err.message : "دانلود CSV انجام نشد.", "error");
  }
}
function reportParams(root: HTMLElement, key: string): URLSearchParams {
  const params = new URLSearchParams();
  params.set("report_section", "material");
  params.set("page_size", value(root, "[data-pc-filter='page_size']") || "50");
  params.set("page", String(currentPage(key)));
  const filters = [
    ["project_code", "project"],
    ["discipline_code", "discipline"],
    ["status_code", "status"],
    ["log_date_from", "date_from"],
    ["log_date_to", "date_to"],
    ["search", "search"],
  ];
  for (const [apiKey, uiKey] of filters) {
    const raw = value(root, `[data-pc-filter='${uiKey}']`);
    if (raw) params.set(apiKey, raw);
  }
  return params;
}
function currentPage(key: string): number {
  return Math.max(1, Number(state[key]?.page || 1) || 1);
}
function setCurrentPage(key: string, page: number): void {
  state[key] ||= {};
  state[key].page = Math.max(1, Number(page || 1) || 1);
}
function measurementParams(root: HTMLElement, key?: string): Record<string, unknown> {
  const params: Record<string, unknown> = {
    page_size: value(root, "[data-pc-filter='page_size']") || "50",
    page: key ? currentPage(key) : 1,
  };
  const filters = [
    ["project_code", "project"],
    ["discipline_code", "discipline"],
    ["date_from", "date_from"],
    ["date_to", "date_to"],
    ["organization_ids", "organization_ids"],
    ["organization_contract_id", "organization_contract_id"],
    ["organization_name", "organization_name"],
    ["search", "search"],
    ["activity_code", "activity_code"],
    ["work_package", "work_package"],
    ["qc_status", "qc_status"],
    ["measurement_status", "measurement_status"],
    ["pms_template_code", "pms_template_code"],
  ];
  for (const [apiKey, uiKey] of filters) {
    const raw = value(root, `[data-pc-filter='${uiKey}']`);
    if (raw) params[apiKey] = raw;
  }
  return params;
}
function paymentIncludesQc(root: HTMLElement, key?: string): boolean {
  const activeQuickFilter = key ? paymentQuickFilter(key) : "all";
  return activeQuickFilter === "warning" || activeQuickFilter === "qc_failed" || Boolean(value(root, "[data-pc-filter='qc_status']"));
}
function paymentParams(root: HTMLElement, key?: string): Record<string, unknown> {
  const params: Record<string, unknown> = {
    page_size: value(root, "[data-pc-filter='page_size']") || "50",
    page: key ? currentPage(key) : 1,
    include_boq_items: false,
  };
  const activeQuickFilter = key ? paymentQuickFilter(key) : "all";
  if (activeQuickFilter !== "all") params.quick_filter = activeQuickFilter;
  params.include_qc = paymentIncludesQc(root, key);
  const filters = [
    ["project_code", "project"],
    ["discipline_code", "discipline"],
    ["date_from", "date_from"],
    ["date_to", "date_to"],
    ["organization_ids", "organization_ids"],
    ["organization_contract_id", "organization_contract_id"],
    ["organization_name", "organization_name"],
    ["search", "search"],
    ["activity_code", "activity_code"],
    ["work_package", "work_package"],
    ["pms_template_code", "pms_template_code"],
    ["qc_status", "qc_status"],
    ["measurement_status", "measurement_status"],
  ];
  for (const [apiKey, uiKey] of filters) {
    const raw = value(root, `[data-pc-filter='${uiKey}']`);
    if (raw) params[apiKey] = raw;
  }
  return params;
}
function paymentSummaryOnlyParams(root: HTMLElement, key?: string): Record<string, unknown> {
  const params = paymentParams(root, key);
  delete params.page;
  delete params.page_size;
  delete params.include_boq_items;
  delete params.include_summary;
  return params;
}
function paymentSummaryParams(root: HTMLElement, key?: string): Record<string, unknown> {
  const params = paymentParams(root, key);
  delete params.quick_filter;
  params.group_by = "boq_item";
  params.include_empty_boq = true;
  return params;
}
function hasPaymentWorkScope(root: HTMLElement): boolean {
  return Boolean(value(root, "[data-pc-filter='project']"));
}
function emptyProjectControlPayload(root: HTMLElement): Record<string, unknown> {
  const pageSize = Math.max(1, Number(value(root, "[data-pc-filter='page_size']") || 50) || 50);
  return {
    ok: true,
    data: [],
    summary: {},
    pagination: { page: 1, pages: 1, total: 0, page_size: pageSize },
  };
}
function renderPaymentWorkScopePrompt(root: HTMLElement, section: string): void {
  const table = q(root, "[data-pc-table]");
  if (!table) return;
  const summaryMode = section === "payment_summary";
  table.innerHTML = `
    <div class="pc-empty-state">
      <strong>${summaryMode ? "برای مشاهده مجموع صورت‌وضعیت، محدوده کاری را مشخص کنید." : "برای بارگذاری جدول کارکرد، محدوده کاری را مشخص کنید."}</strong>
      <p>برای جلوگیری از رفرش سنگین، ابتدا پروژه را انتخاب کنید. انتخاب چند سازمان، قرارداد، پکیج، تاریخ یا جستجو دامنه گزارش را محدودتر می‌کند.</p>
    </div>
  `;
  const count = q(root, "[data-pc-count]");
  if (count) count.textContent = summaryMode ? "0 ردیف BOQ" : "0 ردیف";
}
function numericValue(value: unknown): number | null {
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
}
function calculatedAmount(quantity: unknown, rate: unknown): number | null {
  const qty = numericValue(quantity);
  const unitRate = numericValue(rate);
  if (qty === null || unitRate === null) return null;
  return Math.round(qty * unitRate * 100) / 100;
}
function renderKpis(root: HTMLElement, summary: any, section: string): void {
  const items = section === "payment_summary"
    ? [
        ["ردیف BOQ", summary?.total ?? 0],
        ["فعالیت تاییدشده", summary?.activity_line_count ?? 0],
        ["مقدار تایید شده", summary?.verified_quantity ?? 0],
        ["مبلغ تایید شده", summary?.gross_amount ?? 0],
        ["هشدارها", summary?.warning_count ?? 0],
        ["بیش از پیمان", summary?.over_contract_count ?? 0],
        ["فعالیت بررسی‌نشده", summary?.unverified_source_count ?? 0],
      ]
    : section === "payment"
    ? [
        ["کل ردیف‌ها", summary?.total ?? 0],
        ["فعالیت منبع", summary?.source_total ?? 0],
        ["فعالیت BOQدار", summary?.boq_activity_count ?? 0],
        ["بدون BOQ", summary?.missing_boq_activity_count ?? summary?.missing_boq_count ?? 0],
        ["آیتم BOQ", summary?.boq_item_count ?? 0],
        ["تکمیل سرپرست", summary?.supervisor_done_count ?? 0],
        ["در انتظار مقدار", summary?.pending_boq_count ?? 0],
        ["مقدار تاییدی", summary?.verified_quantity ?? 0],
        ["مبلغ ناخالص", summary?.gross_amount ?? 0],
        ["هشدارها", summary?.warning_count ?? 0],
      ]
    : section === "activity"
    ? [
        ["کل ردیف‌ها", summary?.total ?? 0],
        ["در انتظار", summary?.draft ?? 0],
        ["اندازه‌گیری‌شده", summary?.measured ?? 0],
        ["نهایی‌شده", summary?.verified ?? 0],
        ["QC مانده", summary?.qc_pending ?? 0],
        ["QC تایید", summary?.qc_passed ?? 0],
        ["پیشرفت تاییدی", summary?.verified_avg_progress_pct ?? "-"],
        ["اختلاف", summary?.progress_delta_pct ?? "-"],
      ]
    : [
        ["کل ردیف‌های مصالح", summary?.total ?? 0],
        ["ورودی", summary?.incoming_quantity ?? 0],
        ["مصرف", summary?.consumed_quantity ?? 0],
        ["تجمعی", summary?.cumulative_quantity ?? 0],
        ["پیوست‌ها", summary?.row_attachment_count ?? 0],
        ["گزارش‌های پیش‌نویس", summary?.draft ?? 0],
        ["گزارش‌های ارسال‌شده", summary?.submitted ?? 0],
        ["گزارش‌های تاییدشده", summary?.verified ?? 0],
      ];
  q(root, "[data-pc-kpis]")!.innerHTML = items.map(([label, val]) => `
    <div class="edms-info-card">
      <div class="edms-info-card-value">${esc(val)}</div>
      <div class="edms-info-card-label">${esc(label)}</div>
    </div>
  `).join("");
}
function statusClass(value: unknown): string {
  const v = upper(value);
  if (["APPROVED", "PASSED", "VERIFIED", "CLOSED"].includes(v)) return "success";
  if (["FAILED", "REJECTED"].includes(v)) return "danger";
  if (["MEASURED", "SUBMITTED", "PENDING"].includes(v)) return "warning";
  return "neutral";
}
function qcLabel(value: unknown): string {
  const map: Record<string, string> = {
    PENDING: "در انتظار QC",
    PASSED: "تایید QC",
    FAILED: "رد QC",
    NA: "نیاز ندارد",
  };
  return map[upper(value)] || String(value || "-");
}
function qcSourceLabel(row: any): string {
  return upper(row?.qc_source) === "PERMIT_QC" ? "Permit/QC" : "Legacy";
}
function qcCellDisplay(row: any): string {
  const status = row?.effective_qc_status || row?.qc_status;
  const source = qcSourceLabel(row);
  const scope = row?.qc_match_scope ? ` | ${row.qc_match_scope}` : "";
  return `
    <div class="pc-qc-cell" title="${esc(`منبع: ${source}${scope}`)}">
      <span class="module-crud-status is-${statusClass(status)}">${esc(qcLabel(status))}</span>
      <small class="pc-qc-source-chip">${esc(source)}</small>
    </div>
  `;
}
function stationStatusLabel(value: unknown): string {
  const map: Record<string, string> = {
    PENDING: "در انتظار",
    APPROVED: "تایید",
    REJECTED: "رد",
    RETURNED: "برگشتی",
  };
  return map[upper(value)] || String(value || "-");
}
function measurementLabel(value: unknown): string {
  const map: Record<string, string> = {
    DRAFT: "در انتظار",
    MEASURED: "اندازه‌گیری‌شده",
    VERIFIED: "نهایی‌شده",
  };
  return map[upper(value)] || String(value || "-");
}
function inputValue(value: unknown): string {
  return value === null || value === undefined ? "" : String(value);
}
function paymentBoqDimensionInputValue(item: any, field: string): string {
  const value = item?.[field];
  if (field === "measurement_count" && (value === null || value === undefined || value === "")) return "1";
  return inputValue(value);
}
function paymentBoqDimensionInput(row: any, item: any, field: string, lockedAttr: string): string {
  return `
    <div class="pc-boq-input-cell">
      <input class="form-control compact-input" type="number" min="0" step="0.01"
        data-pcw-boq-field="${esc(field)}"
        data-row-id="${esc(row.row_id)}"
        data-payment-contract-item-id="${esc(item?.payment_contract_item_id)}"
        value="${esc(paymentBoqDimensionInputValue(item, field))}"${lockedAttr}>
      <span class="pc-boq-save-status" data-pcw-save-status data-row-id="${esc(row.row_id)}" data-payment-contract-item-id="${esc(item?.payment_contract_item_id)}" data-field="${esc(field)}"></span>
    </div>
  `;
}
function activeMeasurementField(root: HTMLElement): HTMLElement | null {
  const active = document.activeElement as HTMLElement | null;
  if (!active || !root.contains(active)) return null;
  return active.matches(MEASUREMENT_FIELD_SELECTOR) ? active : null;
}
function displayPmsStep(row: any): any | null {
  const steps = asArray(row?.pms_steps);
  if (!steps.length) return null;
  return steps.find((step) => step?.is_current_step) || steps[steps.length - 1] || null;
}
function pmsBadges(row: any): string {
  const step = displayPmsStep(row);
  if (!step) return `<span class="muted">-</span>`;
  return `
    <span class="module-crud-status is-${step?.is_current_step ? "success" : "neutral"}" title="${esc(step?.step_weight_pct ?? "")}">
      ${esc(step?.step_title || step?.step_code || "-")}
    </span>
  `;
}
function supervisorPmsSelect(row: any, lockedAttr: string): string {
  const steps = asArray(row?.pms_steps);
  const current = upper(row?.supervisor_pms_step_code);
  const disabledAttr = lockedAttr || (!steps.length ? " disabled" : "");
  return `
    <select class="form-control compact-input" data-pcm-field="supervisor_pms_step_code" data-row-id="${esc(row.row_id)}"${disabledAttr}>
      <option value="">انتخاب PMS</option>
      ${steps.map((step) => {
        const code = upper(step?.step_code);
        const label = step?.step_title || step?.step_code || "-";
        return `<option value="${esc(code)}" ${current === code ? "selected" : ""}>${esc(label)}</option>`;
      }).join("")}
    </select>
  `;
}
function permitQcStationSummary(row: any): string {
  const links = asArray(row?.permit_qc_links);
  const stations = links.flatMap((link) =>
    asArray(link?.stations).map((station) => ({
      ...station,
      permit_no: link?.permit_no,
    }))
  );
  if (!stations.length) {
    const linkedCount = Number(row?.linked_count ?? row?.permit_qc_summary?.linked_count ?? 0);
    const emptyText = linkedCount > 0 ? "بدون ایستگاه" : "در انتظار Permit";
    return `<span class="muted" data-pcm-qc-stations data-pcm-qc-station-count="0">${esc(emptyText)}</span>`;
  }

  const labelFor = (station: any) => `${station?.station_label || station?.station_key || "ایستگاه"}: ${stationStatusLabel(station?.status_code)}`;
  const visible = stations.slice(0, 3).map(labelFor);
  const more = stations.length > visible.length ? ` +${stations.length - visible.length}` : "";
  const full = stations.map((station) => {
    const permitNo = station?.permit_no ? `${station.permit_no} | ` : "";
    const required = station?.is_required ? "required" : "optional";
    return `${permitNo}${labelFor(station)} (${required})`;
  }).join(" | ");
  return `
    <span class="muted" data-pcm-qc-stations data-pcm-qc-station-count="${esc(stations.length)}" title="${esc(full)}">
      ${esc(visible.join("، "))}${esc(more)}
    </span>
  `;
}
function activityQcFeedbackLabel(value: unknown): string {
  const map: Record<string, string> = {
    APPROVED: "تایید فعالیت",
    RETURNED: "عودت فعالیت",
    REJECTED: "رد فعالیت",
  };
  return map[upper(value)] || String(value || "");
}
function activityQcFeedbackValue(station: any, feedback: any): string {
  const official = upper(station?.status_code);
  if (official === "APPROVED" || official === "REJECTED") return official;
  return upper(feedback?.status_code);
}
function activityQcFeedbackCell(row: any, lockedAttr: string): string {
  if (upper(row?.qc_source || "MANUAL") !== "PERMIT_QC") return `<span class="muted">-</span>`;
  const links = asArray(row?.permit_qc_links);
  const stations = links.flatMap((link) =>
    asArray(link?.stations).map((station) => ({
      ...station,
      permit_id: link?.id,
      permit_no: link?.permit_no,
    }))
  );
  if (!stations.length) {
    const emptyText = Number(row?.linked_count ?? row?.permit_qc_summary?.linked_count ?? 0) > 0 ? "بدون ایستگاه" : "در انتظار Permit";
    return `<span class="muted" data-pcm-qc-feedback-empty>${esc(emptyText)}</span>`;
  }
  const feedbackMap: Record<string, any> = {};
  asArray(row?.activity_qc_feedback).forEach((feedback) => {
    const stationId = String(feedback?.permit_station_id || feedback?.station_id || "");
    if (stationId) feedbackMap[stationId] = feedback;
  });
  const selectedStation = stations.find((station) => feedbackMap[String(station?.id || "")]) || stations[0];
  const selectedStationId = String(selectedStation?.id || "");
  const selectedFeedback = feedbackMap[selectedStationId] || null;
  const selectedValue = activityQcFeedbackValue(selectedStation, selectedFeedback);
  const officialStatus = upper(selectedStation?.status_code);
  const statusLocked = Boolean(lockedAttr) || officialStatus === "APPROVED" || officialStatus === "REJECTED";
  const stationDisabled = (Boolean(lockedAttr) || stations.length <= 1) ? " disabled" : "";
  const statusDisabled = statusLocked ? " disabled" : "";
  const title = officialStatus === "APPROVED"
    ? "این ایستگاه از سمت Permit تایید شده است."
    : officialStatus === "REJECTED"
      ? "این ایستگاه از سمت Permit رد شده است."
      : "بازخورد فعالیت در Timeline پرمیت ثبت می‌شود و وضعیت رسمی ایستگاه را تغییر نمی‌دهد.";
  return `
    <div class="pc-qc-feedback" title="${esc(title)}">
      <select class="form-control compact-input" data-pcm-qc-feedback-station data-row-id="${esc(row.row_id)}"${stationDisabled}>
        ${stations.map((station) => {
          const stationId = String(station?.id || "");
          const feedback = feedbackMap[stationId] || {};
          const label = station?.station_label || station?.station_key || `Station ${stationId}`;
          const permitNo = station?.permit_no ? `${station.permit_no} / ` : "";
          return `<option value="${esc(stationId)}"
            data-official-status="${esc(upper(station?.status_code))}"
            data-feedback-status="${esc(upper(feedback?.status_code))}"
            ${stationId === selectedStationId ? "selected" : ""}>${esc(permitNo + label)}</option>`;
        }).join("")}
      </select>
      <select class="form-control compact-input" data-pcm-qc-feedback-status data-row-id="${esc(row.row_id)}" data-row-locked="${lockedAttr ? "1" : "0"}"${statusDisabled}>
        <option value="" ${!selectedValue ? "selected" : ""}>بازخورد</option>
        ${["APPROVED", "RETURNED", "REJECTED"].map((value) => (
          `<option value="${value}" ${selectedValue === value ? "selected" : ""}>${esc(activityQcFeedbackLabel(value))}</option>`
        )).join("")}
      </select>
    </div>
  `;
}
function renderActivityQcDetailSection(row: any, lockedAttr: string): string {
  const source = upper(row?.qc_source || "MANUAL");
  const feedback = activityQcFeedbackCell(row, lockedAttr);
  return `
    <section class="pc-source-section pc-source-qc-section" data-pcm-qc-feedback-row>
      <div class="pc-source-section-head">
        <h4>QC فعالیت</h4>
        <span>${esc(source === "PERMIT_QC" ? "Permit/QC" : "Manual")}</span>
      </div>
      <div class="pc-qc-detail-grid">
        <div>
          <div class="pc-qc-detail-label">وضعیت QC</div>
          <div class="pc-qc-detail-value">${qcCell(row, lockedAttr)}</div>
        </div>
        <div>
          <div class="pc-qc-detail-label">ایستگاه‌ها</div>
          <div class="pc-qc-detail-value">${source === "PERMIT_QC" ? permitQcStationSummary(row) : `<span class="muted">-</span>`}</div>
        </div>
        <div class="pc-qc-detail-wide">
          <div class="pc-qc-detail-label">بازخورد فعالیت</div>
          <div class="pc-qc-detail-value">${feedback}</div>
        </div>
      </div>
    </section>
  `;
}
function qcCell(row: any, lockedAttr: string): string {
  const source = upper(row?.qc_source || "MANUAL");
  const effectiveStatus = upper(row?.effective_qc_status || row?.qc_status || "PENDING");
  if (source === "PERMIT_QC") {
    const summary = row?.permit_qc_summary || {};
    const linkedCount = summary?.linked_count ?? row?.linked_count ?? 0;
    const title = [
      "source: Permit/QC",
      `linked: ${linkedCount}`,
      `approved: ${summary?.approved_count ?? 0}`,
      `pending: ${summary?.pending_count ?? 0}`,
      `failed: ${summary?.failed_count ?? 0}`,
    ].join(" | ");
    return `
      <span class="module-crud-status is-${statusClass(effectiveStatus)}"
        data-pcm-qc-source="PERMIT_QC"
        data-pcm-qc-status="${esc(effectiveStatus)}"
        data-pcm-qc-linked-count="${esc(linkedCount)}"
        title="${esc(title)}">${esc(qcLabel(effectiveStatus))}</span>
    `;
  }
  return `
    <select class="form-control compact-input" data-pcm-field="qc_status" data-row-id="${esc(row.row_id)}" data-pcm-qc-source="MANUAL"${lockedAttr}>
      ${["PENDING", "PASSED", "FAILED", "NA"].map((v) => `<option value="${v}" ${upper(row.qc_status) === v ? "selected" : ""}>${esc(qcLabel(v))}</option>`).join("")}
    </select>
  `;
}
function renderReadOnlyTable(root: HTMLElement, data: any): void {
  const columns = asArray(data.columns);
  const rows = asArray(data.data);
  q(root, "[data-pc-table]")!.innerHTML = `
    <table class="edms-table compact">
      <thead><tr>${columns.map((col) => `<th>${esc(col.label || col.key)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((row) => `<tr>${columns.map((col) => `<td>${esc(row[col.key] ?? "-")}</td>`).join("")}</tr>`).join("") || `<tr><td colspan="${Math.max(columns.length, 1)}" class="muted">داده‌ای برای گزارش وجود ندارد.</td></tr>`}</tbody>
    </table>
  `;
  q(root, "[data-pc-count]")!.textContent = `${esc(data.pagination?.total ?? rows.length)} ردیف`;
}
function boqStatusLabel(value: unknown): string {
  const map: Record<string, string> = {
    PENDING: "در انتظار",
    SPECIALIST_DONE: "کارشناس",
    SUPERVISOR_DONE: "سرپرست",
  };
  return map[upper(value)] || String(value || "-");
}
function paymentActivityKey(row: any): string {
  return String(row?.row_id || row?.measurement_key || "");
}
function expandedPaymentRows(key: string): Set<string> {
  state[key] ||= {};
  if (!(state[key].expandedPaymentRows instanceof Set)) state[key].expandedPaymentRows = new Set<string>();
  return state[key].expandedPaymentRows;
}
function paymentRowFromState(key: string, rowKey: string): any | null {
  const rows = asArray(state[key]?.data?.data);
  return rows.find((row) => paymentActivityKey(row) === rowKey) || null;
}
function paymentRowNeedsBoqDetails(row: any): boolean {
  return row && row.boq_items_loaded === false && !Array.isArray(row.boq_items) && !row.boq_items_error;
}
async function ensurePaymentBoqDetails(root: HTMLElement, key: string, rowKey: string, deps: ProjectControlUiDeps): Promise<void> {
  const row = paymentRowFromState(key, rowKey);
  if (!paymentRowNeedsBoqDetails(row) || row?.boq_items_loading === true) return;
  const rowId = Number(row?.row_id || 0);
  if (!Number.isFinite(rowId) || rowId <= 0) {
    row.boq_items = [];
    row.boq_items_loaded = true;
    row.boq_items_loading = false;
    row.boq_items_error = "شناسه ردیف فعالیت برای دریافت جزئیات BOQ موجود نیست.";
    renderPaymentWorkTableWithActions(root, key, state[key]?.data || { data: [] }, deps);
    return;
  }
  row.boq_items_loading = true;
  renderPaymentWorkTableWithActions(root, key, state[key]?.data || { data: [] }, deps);
  try {
    const result = await getPaymentWorkActivityBoq(rowId, deps);
    mergePaymentRowInState(key, { ...(result?.data || {}), boq_items_error: "" });
  } catch (err) {
    const failedRow = paymentRowFromState(key, rowKey);
    const message = err instanceof Error ? err.message : "دریافت جزئیات BOQ انجام نشد.";
    if (failedRow) {
      failedRow.boq_items = [];
      failedRow.boq_items_loaded = true;
      failedRow.boq_items_loading = false;
      failedRow.boq_items_error = message;
    }
    deps.showToast(message, "error");
  }
  renderPaymentWorkTableWithActions(root, key, state[key]?.data || { data: [] }, deps);
}
function ensureExpandedPaymentBoqDetails(root: HTMLElement, key: string, deps: ProjectControlUiDeps): void {
  expandedPaymentRows(key).forEach((rowKey) => {
    const row = paymentRowFromState(key, rowKey);
    if (paymentRowNeedsBoqDetails(row) && row?.boq_items_loading !== true) {
      void ensurePaymentBoqDetails(root, key, rowKey, deps);
    }
  });
}
function togglePaymentRow(root: HTMLElement, key: string, rowKey: string, deps?: ProjectControlUiDeps): void {
  if (!rowKey) return;
  const expanded = expandedPaymentRows(key);
  const opening = !expanded.has(rowKey);
  if (opening) expanded.add(rowKey);
  else expanded.delete(rowKey);
  renderPaymentWorkTableWithActions(root, key, state[key]?.data || { data: [] }, deps);
  if (opening && deps) {
    void ensurePaymentBoqDetails(root, key, rowKey, deps);
  }
}
function paymentBoqCounts(row: any): { total: number; done: number; warnings: number } {
  const items = asArray(row?.boq_items);
  const total = Number(row?.boq_item_count ?? items.length ?? 0) || 0;
  const done = Number(row?.boq_supervisor_done_count ?? 0) || 0;
  const warnings = Number(row?.warning_count ?? row?.boq_warning_count ?? 0) || items.reduce((count, item) => {
    return count + String(item?.warnings || "").split(",").filter(Boolean).length;
  }, 0);
  return { total, done, warnings };
}
function paymentIssues(row: any, key: "blockers" | "warnings"): any[] {
  return asArray(row?.[key]);
}
function paymentIssueText(issue: any): string {
  return String(issue?.message || issue?.code || "").trim();
}
function paymentIssueBadges(row: any): string {
  const blockers = paymentIssues(row, "blockers");
  const warnings = paymentIssues(row, "warnings");
  return [
    ...blockers.map((item) => `<span class="module-crud-status is-danger" title="${esc(paymentIssueText(item))}">${esc(item?.code || "BLOCKER")}</span>`),
    ...warnings.map((item) => `<span class="module-crud-status is-warning" title="${esc(paymentIssueText(item))}">${esc(item?.code || "WARNING")}</span>`),
  ].join("");
}
function isPaymentRowReady(row: any): boolean {
  if (typeof row?.can_verify === "boolean") return row.can_verify;
  const counts = paymentBoqCounts(row);
  return upper(row?.measurement_status) !== "VERIFIED"
    && counts.total > 0
    && counts.done >= counts.total;
}
function paymentVerifyBlockReason(row: any): string {
  const blockers = paymentIssues(row, "blockers");
  const counts = paymentBoqCounts(row);
  if (upper(row?.measurement_status) === "VERIFIED") return "این فعالیت نهایی شده است.";
  if (blockers.length) return paymentIssueText(blockers[0]) || "این ردیف مانع نهایی‌سازی دارد.";
  if (counts.total <= 0) return "BOQ تخصیص ندارد.";
  if (counts.done < counts.total) return "همه BOQها مقدار سرپرست ندارند.";
  return "";
}
function paymentRowMatchesQuickFilter(row: any, filter: string): boolean {
  const counts = paymentBoqCounts(row);
  if (filter === "no_boq") return counts.total <= 0;
  if (filter === "pending") return counts.total > 0 && counts.done < counts.total;
  if (filter === "supervisor_done") return counts.total > 0 && counts.done >= counts.total;
  if (filter === "ready") return isPaymentRowReady(row);
  if (filter === "verified") return upper(row?.measurement_status) === "VERIFIED";
  if (filter === "warning") return counts.warnings > 0 || paymentIssues(row, "warnings").length > 0;
  if (filter === "qc_failed") return upper(row?.effective_qc_status || row?.qc_status) === "FAILED";
  return true;
}
function paymentQuickFilterCounts(rows: any[]): Record<string, number> {
  const counts: Record<string, number> = {};
  paymentQuickFilters.forEach((item) => {
    counts[item.key] = rows.filter((row) => paymentRowMatchesQuickFilter(row, item.key)).length;
  });
  return counts;
}
function renderPaymentQuickFilters(key: string, countsOrRows: Record<string, unknown> | any[]): string {
  const active = paymentQuickFilter(key);
  const counts = Array.isArray(countsOrRows)
    ? paymentQuickFilterCounts(countsOrRows)
    : countsOrRows;
  return `
    <div class="pc-payment-workbench">
      <div class="pc-payment-quick-filters" role="toolbar" aria-label="فیلتر سریع کارکرد">
        ${paymentQuickFilters.map((item) => `
          <button type="button"
            class="${item.key === active ? "active" : ""}"
            data-pc-action="payment-quick-filter"
            data-pc-payment-quick="${esc(item.key)}"
            aria-pressed="${item.key === active ? "true" : "false"}">
            <span>${esc(item.label)}</span>
            <b>${esc(counts[item.key] ?? 0)}</b>
          </button>
        `).join("")}
      </div>
    </div>
  `;
}
function updatePaymentQuickFilterCounts(root: HTMLElement, key: string, countsOrRows: Record<string, unknown> | any[]): boolean {
  const toolbar = root.querySelector<HTMLElement>(".pc-payment-quick-filters");
  if (!toolbar) return false;
  const active = paymentQuickFilter(key);
  const counts = Array.isArray(countsOrRows)
    ? paymentQuickFilterCounts(countsOrRows)
    : countsOrRows;
  paymentQuickFilters.forEach((item) => {
    const button = toolbar.querySelector<HTMLButtonElement>(`[data-pc-payment-quick="${item.key}"]`);
    if (!button) return;
    button.classList.toggle("active", item.key === active);
    button.setAttribute("aria-pressed", item.key === active ? "true" : "false");
    const countEl = button.querySelector<HTMLElement>("b");
    if (countEl) countEl.textContent = String(counts[item.key] ?? 0);
  });
  return true;
}
function bindPaymentQuickFilterActions(root: HTMLElement, key: string, deps: ProjectControlUiDeps): void {
  root.querySelectorAll<HTMLElement>("[data-pc-action='payment-quick-filter']").forEach((button) => {
    button.addEventListener("click", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      setPaymentQuickFilter(key, button.dataset.pcPaymentQuick || "all");
      setCurrentPage(key, 1);
      void load(root, key, deps, { force: true });
    });
  });
}
function mergePaymentRowInState(key: string, updatedRow: any): void {
  if (!updatedRow || !state[key]?.data) return;
  const rows = asArray(state[key].data.data);
  const updatedKey = paymentActivityKey(updatedRow);
  state[key].data.data = rows.map((row) => paymentActivityKey(row) === updatedKey ? updatedRow : row);
}
function preservePaymentBoqDetails(key: string, incomingData: any): any {
  if (!incomingData || typeof incomingData !== "object") return incomingData;
  const previousRows = asArray(state[key]?.data?.data);
  if (!previousRows.length) return incomingData;
  const previousByKey = new Map<string, any>();
  previousRows.forEach((row) => {
    const rowKey = paymentActivityKey(row);
    if (rowKey) previousByKey.set(rowKey, row);
  });
  const incomingRows = asArray(incomingData.data);
  let changed = false;
  const rows = incomingRows.map((row) => {
    const previous = previousByKey.get(paymentActivityKey(row));
    if (!previous || Array.isArray(row?.boq_items)) return row;
    if (!Array.isArray(previous.boq_items) && !previous.boq_items_error) return row;
    changed = true;
    return {
      ...row,
      boq_items: Array.isArray(previous.boq_items) ? previous.boq_items : [],
      boq_items_loaded: true,
      boq_items_loading: false,
      boq_items_error: previous.boq_items_error || row?.boq_items_error || "",
    };
  });
  return changed ? { ...incomingData, data: rows } : incomingData;
}
function reconcileExpandedPaymentRowsAfterLoad(key: string, incomingData: any): void {
  const expanded = expandedPaymentRows(key);
  if (!expanded.size) return;
  const rowsByKey = new Map<string, any>();
  asArray(incomingData?.data).forEach((row) => {
    const rowKey = paymentActivityKey(row);
    if (rowKey) rowsByKey.set(rowKey, row);
  });
  Array.from(expanded).forEach((rowKey) => {
    const row = rowsByKey.get(rowKey);
    if (!row || paymentRowNeedsBoqDetails(row) || row?.boq_items_loading === true) {
      expanded.delete(rowKey);
    }
  });
}
function setPaymentBoqSaveStatus(
  root: HTMLElement,
  rowId: number,
  paymentContractItemId: number,
  field: string,
  status: "saving" | "saved" | "error" | ""
): void {
  const statusEl = root.querySelector<HTMLElement>(
    `[data-pcw-save-status][data-row-id="${rowId}"][data-payment-contract-item-id="${paymentContractItemId}"][data-field="${field}"]`
  );
  if (!statusEl) return;
  const labels: Record<string, string> = {
    saving: "در حال ذخیره",
    saved: "ذخیره شد",
    error: "خطا",
  };
  statusEl.textContent = labels[status] || "";
  statusEl.dataset.state = status || "";
  if (status === "saved") {
    window.setTimeout(() => {
      if (statusEl.dataset.state === "saved") {
        statusEl.textContent = "";
        statusEl.dataset.state = "";
      }
    }, 1800);
  }
}
function renderPaymentBoqPanel(row: any, locked: boolean, colspan = 12): string {
  const disabledAttr = locked ? " disabled" : "";
  const items = asArray(row?.boq_items);
  const loading = row?.boq_items_loading === true;
  const waiting = row?.boq_items_loaded === false && !Array.isArray(row?.boq_items);
  const errorMessage = String(row?.boq_items_error || "").trim();
  const body = errorMessage
    ? `<tr><td colspan="14" class="muted"><span class="module-crud-status is-danger">خطا</span> ${esc(errorMessage)}</td></tr>`
    : loading || waiting
    ? `<tr><td colspan="14" class="muted">${loading ? "در حال دریافت جزئیات BOQ..." : "برای نمایش جزئیات BOQ چند لحظه صبر کنید."}</td></tr>`
    : items.map((item) => {
        const warnings = String(item?.warnings || "").trim();
        return `
          <tr>
            <td><b class="pc-boq-code">${esc(item?.payment_item_code || "-")}</b></td>
            <td title="${esc(item?.payment_item_title || "-")}"><span class="pc-boq-title">${esc(item?.payment_item_title || "-")}</span></td>
            <td>${esc(item?.payment_unit || "-")}</td>
            <td>${esc(item?.payment_contract_quantity ?? "-")}</td>
            <td>${esc(item?.payment_unit_rate ?? "-")}</td>
            <td>${paymentBoqDimensionInput(row, item, "measurement_count", disabledAttr)}</td>
            <td>${paymentBoqDimensionInput(row, item, "measurement_length", disabledAttr)}</td>
            <td>${paymentBoqDimensionInput(row, item, "measurement_height", disabledAttr)}</td>
            <td>${paymentBoqDimensionInput(row, item, "measurement_width", disabledAttr)}</td>
            <td>${paymentBoqDimensionInput(row, item, "measurement_unit_weight", disabledAttr)}</td>
            <td>${paymentBoqDimensionInput(row, item, "deduction_quantity", disabledAttr)}</td>
            <td><input class="form-control compact-input" type="number" data-pcw-boq-calculated="supervisor_approved_quantity" value="${esc(inputValue(item?.supervisor_approved_quantity))}" readonly disabled></td>
            <td><b>${esc(item?.gross_amount ?? "-")}</b></td>
            <td>
              <span class="module-crud-status is-${statusClass(item?.status_code)}">${esc(boqStatusLabel(item?.status_code))}</span>
              ${warnings ? `<span class="module-crud-status is-warning">${esc(warnings)}</span>` : ""}
            </td>
          </tr>
        `;
      }).join("") || `<tr><td colspan="14" class="muted">BOQ تخصیص ندارد.</td></tr>`;
  return `
    <tr class="pc-payment-boq-detail" data-pcw-detail-for="${esc(paymentActivityKey(row))}">
      <td colspan="${esc(colspan)}">
        <div class="pc-payment-boq-panel">
          ${locked ? `<div class="pc-payment-locked-note"><span class="material-icons-round" aria-hidden="true">lock</span> بعد از تایید نهایی، مقادیر قفل هستند.</div>` : ""}
          <table class="edms-table compact pc-payment-boq-table">
            <thead>
              <tr>
                <th>کد BOQ</th><th>شرح</th><th>واحد</th><th>مقدار پیمان</th><th>نرخ</th>
                <th>تعداد</th><th>طول</th><th>ارتفاع</th><th>عرض</th><th>وزن واحد</th>
                <th>کسر مقدار</th><th>مقدار سرپرست</th><th>مبلغ</th><th>وضعیت</th>
              </tr>
            </thead>
            <tbody>
              ${body}
            </tbody>
          </table>
        </div>
      </td>
    </tr>
  `;
}
function renderPaymentWorkTable(root: HTMLElement, key: string, data: any): void {
  const sourceRows = asArray(data.data);
  const activeQuickFilter = paymentQuickFilter(key);
  const rows = sourceRows;
  const showQcColumn = paymentIncludesQc(root, key);
  const tableColspan = showQcColumn ? 12 : 11;
  const summary = state[key]?.paymentSummary || data?.summary || {};
  const quickCounts = summary?.quick_filter_counts && typeof summary.quick_filter_counts === "object"
    ? summary.quick_filter_counts
    : paymentQuickFilterCounts(sourceRows);
  const expanded = expandedPaymentRows(key);
  const allowReopen = canReopenMeasurements(state[key]?.deps || {});
  q(root, "[data-pc-table]")!.innerHTML = `
    ${renderPaymentQuickFilters(key, quickCounts)}
    <table class="edms-table compact pc-payment-work-table">
      <thead>
        <tr>
          <th></th><th>فعالیت</th><th>سازمان</th><th>پکیج</th><th>مقدار</th><th>مقدار پیمانکار</th>
          <th>BOQ</th><th>PMS</th>${showQcColumn ? "<th>QC</th>" : ""}<th>وضعیت کارکرد</th><th>مبلغ</th><th>اقدامات</th>
        </tr>
      </thead>
      <tbody>
        ${rows.map((row) => {
          const rowKey = paymentActivityKey(row);
          const open = expanded.has(rowKey);
          const locked = upper(row.measurement_status) === "VERIFIED";
          const counts = paymentBoqCounts(row);
          const boqCount = counts.total;
          const doneCount = counts.done;
          const ready = isPaymentRowReady(row);
          const blockReason = paymentVerifyBlockReason(row);
          const rowClass = [locked ? "pc-locked-row" : "", open ? "is-expanded" : ""].filter(Boolean).join(" ");
          const issueBadges = paymentIssueBadges(row);
          return `
            <tr class="pc-payment-activity-row ${rowClass}" data-pcw-row="${esc(rowKey)}">
              <td>
                <button type="button" class="btn-archive-icon pc-payment-expand" data-pc-action="toggle-payment-row" data-row-key="${esc(rowKey)}" aria-expanded="${open ? "true" : "false"}" title="BOQهای فعالیت">
                  <span class="material-icons-round" aria-hidden="true">${open ? "expand_less" : "expand_more"}</span>
                </button>
              </td>
              <td>
                <div class="pc-payment-activity-main">
                  <b>${esc(row.activity_code || "-")}</b>
                  <span title="${esc(row.activity_title || "-")}">${esc(row.activity_title || "-")}</span>
                </div>
              </td>
              <td>${esc(row.organization_name || "-")}</td>
              <td>${esc(row.work_package || "-")}</td>
              <td>${esc(row.catalog_default_quantity ?? "-")}</td>
              <td>${esc(row.contractor_cumulative_quantity ?? "-")}</td>
              <td><span class="module-crud-status is-${doneCount === boqCount && boqCount > 0 ? "success" : "warning"}">${esc(doneCount)} / ${esc(boqCount)}</span></td>
              <td>${pmsBadges(row)}</td>
              ${showQcColumn ? `<td>${qcCellDisplay(row)}</td>` : ""}
              <td>
                <span class="module-crud-status is-${statusClass(row.measurement_status)}">${esc(measurementLabel(row.measurement_status || "DRAFT"))}</span>
                ${issueBadges ? `<div class="pc-payment-row-issues">${issueBadges}</div>` : ""}
              </td>
              <td><b>${esc(row.boq_gross_amount ?? "-")}</b></td>
              <td class="pc-actions-cell">
                ${locked && allowReopen ? `
                <button type="button" class="btn btn-sm"
                  data-pc-action="reopen"
                  data-row-id="${esc(row.row_id)}"
                  title="باز کردن کارکرد برای اصلاح">
                  <span class="material-icons-round" aria-hidden="true">lock_open</span>
                </button>
                ` : `
                <button type="button" class="btn btn-sm ${ready ? "btn-primary" : ""}"
                  data-pc-action="finalize"
                  data-row-id="${esc(row.row_id)}"
                  title="${esc(blockReason || "آماده نهایی‌سازی")}"
                  ${ready ? "" : " disabled"}>
                  <span class="material-icons-round" aria-hidden="true">task_alt</span>
                </button>
                `}
              </td>
            </tr>
            ${open ? renderPaymentBoqPanel(row, locked, tableColspan) : ""}
          `;
        }).join("") || `<tr><td colspan="${esc(tableColspan)}" class="muted">${activeQuickFilter === "all" ? "فعالیتی برای فیلترهای فعلی وجود ندارد." : "فعالیتی در این فیلتر سریع وجود ندارد."}</td></tr>`}
      </tbody>
    </table>
  `;
  q(root, "[data-pc-count]")!.textContent = `${esc(data.pagination?.total ?? rows.length)} ردیف`;
}
function renderPaymentSummaryTable(root: HTMLElement, data: any): void {
  const rows = asArray(data.data);
  q(root, "[data-pc-table]")!.innerHTML = `
    <table class="edms-table compact pc-payment-summary-table">
      <colgroup>
        <col class="pc-payment-summary-code-col">
        <col class="pc-payment-summary-title-col">
        <col class="pc-payment-summary-project-col">
        <col class="pc-payment-summary-contract-col">
        <col class="pc-payment-summary-unit-col">
        <col class="pc-payment-summary-number-col">
        <col class="pc-payment-summary-number-col">
        <col class="pc-payment-summary-number-col">
        <col class="pc-payment-summary-progress-col">
        <col class="pc-payment-summary-number-col">
        <col class="pc-payment-summary-number-col">
        <col class="pc-payment-summary-number-col">
        <col class="pc-payment-summary-activity-col">
        <col class="pc-payment-summary-warning-col">
      </colgroup>
      <thead>
        <tr>
          <th>کد BOQ</th><th>شرح</th><th>پروژه</th><th>سازمان / قرارداد</th><th>واحد</th>
          <th>مقدار کل پیمان</th><th>تایید شده تا امروز</th><th>مانده</th><th>پیشرفت</th>
          <th>نرخ واحد</th><th>مبلغ پیمان</th><th>مبلغ تایید شده</th><th>فعالیت‌ها</th><th>هشدار</th>
        </tr>
      </thead>
      <tbody>
        ${rows.map((row) => {
          const progress = numericValue(row.progress_pct);
          const progressWidth = progress === null ? 0 : Math.max(0, Math.min(100, progress));
          const contractAmount = row.contract_amount ?? calculatedAmount(row.contract_quantity, row.unit_rate);
          const warnings = String(row.warnings || "").split(",").map((item) => item.trim()).filter(Boolean);
          const contractText = [row.organization_name, row.contract_number].map((item) => String(item || "").trim()).filter(Boolean).join(" / ");
          return `
            <tr>
              <td><b class="pc-boq-code">${esc(row.payment_item_code || "-")}</b></td>
              <td class="pc-payment-summary-title-cell" title="${esc(row.payment_item_title || "-")}"><span class="pc-boq-title">${esc(row.payment_item_title || "-")}</span></td>
              <td>${esc(row.project_code || "-")}</td>
              <td>${esc(contractText || "-")}</td>
              <td>${esc(row.payment_unit || "-")}</td>
              <td>${esc(row.contract_quantity ?? "-")}</td>
              <td><b>${esc(row.verified_quantity ?? "-")}</b></td>
              <td>${esc(row.remaining_quantity ?? "-")}</td>
              <td>
                <div class="pc-summary-progress" title="${esc(progress === null ? "-" : `${progress}%`)}">
                  <span>${esc(progress === null ? "-" : `${progress}%`)}</span>
                  <i><b style="width:${esc(progressWidth)}%"></b></i>
                </div>
              </td>
              <td>${esc(row.unit_rate ?? "-")}</td>
              <td>${esc(contractAmount ?? "-")}</td>
              <td><b>${esc(row.gross_amount ?? "-")}</b></td>
              <td>
                <span class="module-crud-status is-info">${esc(row.activity_count ?? 0)} فعالیت</span>
                <span class="module-crud-status is-info">${esc(row.source_log_count ?? 0)} گزارش</span>
              </td>
              <td>${warnings.map((code) => `<span class="module-crud-status is-warning">${esc(code)}</span>`).join("") || "-"}</td>
            </tr>
          `;
        }).join("") || `<tr><td colspan="14" class="muted">برای فیلترهای فعلی ردیف BOQ تاییدشده‌ای وجود ندارد.</td></tr>`}
      </tbody>
    </table>
  `;
  q(root, "[data-pc-count]")!.textContent = `${esc(data.pagination?.total ?? rows.length)} ردیف BOQ`;
}
function renderPaymentWorkTableWithActions(
  root: HTMLElement,
  key: string,
  data: any,
  deps: ProjectControlUiDeps | undefined = state[key]?.deps
): void {
  renderPaymentWorkTable(root, key, data);
  if (deps) {
    bindPaymentQuickFilterActions(root, key, deps);
    bindPaymentWorkActions(root, key, deps);
    ensureExpandedPaymentBoqDetails(root, key, deps);
    window.setTimeout(() => ensureExpandedPaymentBoqDetails(root, key, deps), 0);
  }
}
function renderPagination(root: HTMLElement, key: string, data: any, deps: ProjectControlUiDeps): void {
  const pagination = data?.pagination || {};
  const page = Math.max(1, Number(pagination.page || currentPage(key)) || 1);
  const pages = Math.max(1, Number(pagination.pages || 1) || 1);
  const total = Math.max(0, Number(pagination.total || 0) || 0);
  const pageSize = Math.max(1, Number(pagination.page_size || value(root, "[data-pc-filter='page_size']") || 50) || 50);
  setCurrentPage(key, page);
  const paginationEl = q(root, "[data-pc-pagination]");
  if (!paginationEl) return;
  paginationEl.dataset.pcPage = String(page);
  paginationEl.dataset.pcPages = String(pages);
  paginationEl.innerHTML = `
    <div class="pc-pagination-info">
      <span>صفحه ${esc(page)} از ${esc(pages)}</span>
      <span>${esc(total)} ردیف</span>
      <span>${esc(pageSize)} ردیف در صفحه</span>
    </div>
    <div class="pc-pagination-actions">
      <button type="button" class="btn btn-sm" data-pc-action="page-prev"${page <= 1 ? " disabled" : ""}>
        <span class="material-icons-round" aria-hidden="true">chevron_right</span>
        قبلی
      </button>
      <button type="button" class="btn btn-sm" data-pc-action="page-next"${page >= pages ? " disabled" : ""}>
        بعدی
        <span class="material-icons-round" aria-hidden="true">chevron_left</span>
      </button>
    </div>
  `;
  paginationEl.querySelectorAll<HTMLElement>("[data-pc-action='page-prev'], [data-pc-action='page-next']").forEach((button) => {
    button.addEventListener("click", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      if ((button as HTMLButtonElement).disabled) return;
      const direction = button.dataset.pcAction === "page-next" ? 1 : -1;
      setCurrentPage(key, currentPage(key) + direction);
      void load(root, key, deps, { force: true });
    });
  });
}
function renderActivityTable(root: HTMLElement, data: any, deps: ProjectControlUiDeps): void {
  const rows = asArray(data.data);
  const allowReopen = canReopenMeasurements(deps);
  q(root, "[data-pc-table]")!.innerHTML = `
    <table class="edms-table compact pc-measurement-table">
      <thead>
        <tr>
          <th>فعالیت</th><th>سازمان</th><th>پکیج</th><th>بلوک / طبقه</th><th>مقدار</th><th>واحد پیمانکار</th>
          <th>مقدار پیمانکار</th><th>PMS</th><th>PMS مشاور</th><th>QC</th><th>وضعیت</th><th>اقدامات</th>
        </tr>
      </thead>
      <tbody>
        ${rows.map((row) => {
          const sourceCount = Number(row.source_log_count ?? row.source_row_count ?? 0) || asArray(row.source_reports).length || 1;
          const locked = upper(row.measurement_status) === "VERIFIED";
          const lockedAttr = locked ? " disabled" : "";
          const blockFloor = [row.block, row.floor].map((value) => String(value || "").trim()).filter(Boolean).join(" / ");
          return `
          <tr data-pcm-row="${esc(row.row_id)}" class="${locked ? "pc-locked-row" : ""}">
            <td><b>${esc(row.activity_code || "-")}</b><div class="muted">${esc(row.activity_title || "-")}</div></td>
            <td>${esc(row.organization_name || "-")}</td>
            <td>${esc(row.work_package || "-")}</td>
            <td>${esc(blockFloor || "-")}</td>
            <td>${esc(row.catalog_default_quantity ?? "-")}</td>
            <td>${esc(row.contractor_unit || "-")}</td>
            <td>${esc(row.contractor_cumulative_quantity ?? "-")}</td>
            <td>${pmsBadges(row)}</td>
            <td>${supervisorPmsSelect(row, lockedAttr)}</td>
            <td>${qcCell(row, lockedAttr)}</td>
            <td><span class="module-crud-status is-${statusClass(row.measurement_status)}" data-pcm-status-for="${esc(row.row_id)}">${esc(measurementLabel(row.measurement_status || "DRAFT"))}</span></td>
            <td class="pc-actions-cell">
              <div class="archive-row-menu pc-row-menu" data-pc-row-menu>
                <button type="button" class="btn-archive-icon archive-row-menu-trigger" data-pc-action="toggle-row-menu" aria-expanded="false" title="عملیات">
                  <span class="material-icons-round" aria-hidden="true">more_vert</span>
                </button>
                <div class="archive-row-menu-dropdown pc-row-menu-dropdown">
                  <button type="button" class="archive-row-menu-item" data-pc-action="source" data-row-id="${esc(row.row_id)}" title="جزئیات فعالیت و گزارش‌های منبع">
                    <span class="material-icons-round" aria-hidden="true">visibility</span>
                    <span>جزئیات منابع</span>
                    <small class="pc-source-count">${esc(sourceCount)} منبع</small>
                  </button>
                  <button type="button" class="archive-row-menu-item" data-pc-action="finalize" data-row-id="${esc(row.row_id)}"${locked ? " disabled title=\"این ردیف نهایی شده است.\"" : ""}>
                    <span class="material-icons-round" aria-hidden="true">task_alt</span>
                    <span>نهایی‌سازی</span>
                  </button>
                  ${locked && allowReopen ? `
                  <button type="button" class="archive-row-menu-item" data-pc-action="reopen" data-row-id="${esc(row.row_id)}" title="باز کردن ردیف نهایی‌شده برای اصلاح">
                    <span class="material-icons-round" aria-hidden="true">lock_open</span>
                    <span>بازگشایی</span>
                  </button>
                  ` : ""}
                </div>
              </div>
            </td>
          </tr>
        `;
        }).join("") || `<tr><td colspan="12" class="muted">ردیف فعالیتی برای اندازه‌گیری وجود ندارد.</td></tr>`}
      </tbody>
    </table>
  `;
  q(root, "[data-pc-count]")!.textContent = `${esc(data.pagination?.total ?? rows.length)} ردیف`;
}
function bindActivityTableActions(root: HTMLElement, key: string, deps: ProjectControlUiDeps): void {
  root.querySelectorAll("[data-pc-action='toggle-row-menu']").forEach((button) => {
    if ((button as HTMLElement).dataset.pcBound === "1") return;
    (button as HTMLElement).dataset.pcBound = "1";
    button.addEventListener("click", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      toggleRowMenu(root, button as HTMLElement);
    });
  });
  root.querySelectorAll("[data-pc-action='source']").forEach((button) => {
    if ((button as HTMLElement).dataset.pcBound === "1") return;
    (button as HTMLElement).dataset.pcBound = "1";
    button.addEventListener("click", async (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      closeRowMenus(root);
      try {
        renderSourceDrawer(root, await getSourceReport(Number((button as HTMLElement).dataset.rowId || 0), deps));
      } catch (err) {
        deps.showToast(err instanceof Error ? err.message : "گزارش مبدا دریافت نشد.", "error");
      }
    });
  });
  root.querySelectorAll("[data-pc-action='finalize']").forEach((button) => {
    if ((button as HTMLElement).dataset.pcBound === "1") return;
    (button as HTMLElement).dataset.pcBound = "1";
    button.addEventListener("click", async (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      if ((button as HTMLButtonElement).disabled) return;
      closeRowMenus(root);
      try {
        await transitionMeasurement(Number((button as HTMLElement).dataset.rowId || 0), "VERIFIED", deps);
        deps.showToast("ردیف فعالیت نهایی شد.", "success");
        void load(root, key, deps, { force: true });
      } catch (err) {
        deps.showToast(err instanceof Error ? err.message : "نهایی‌سازی انجام نشد.", "error");
      }
    });
  });
  root.querySelectorAll("[data-pc-action='reopen']").forEach((button) => {
    if ((button as HTMLElement).dataset.pcBound === "1") return;
    (button as HTMLElement).dataset.pcBound = "1";
    button.addEventListener("click", async (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      closeRowMenus(root);
      try {
        await transitionMeasurement(Number((button as HTMLElement).dataset.rowId || 0), "REOPEN", deps);
        deps.showToast("ردیف فعالیت برای ویرایش باز شد.", "success");
        void load(root, key, deps, { force: true });
      } catch (err) {
        deps.showToast(err instanceof Error ? err.message : "بازگشایی انجام نشد.", "error");
      }
    });
  });
}
function bindPaymentWorkActions(root: HTMLElement, key: string, deps: ProjectControlUiDeps): void {
  root.querySelectorAll("[data-pcw-row] [data-pc-action='finalize']").forEach((button) => {
    const actionButton = button as HTMLButtonElement;
    if (actionButton.dataset.pcPaymentBound === "1") return;
    actionButton.dataset.pcPaymentBound = "1";
    actionButton.addEventListener("click", async (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      if (actionButton.disabled) return;
      try {
        await transitionMeasurement(Number(actionButton.dataset.rowId || 0), "VERIFIED", deps);
        deps.showToast("رسیدگی کارکرد نهایی شد.", "success");
        void load(root, key, deps, { force: true });
      } catch (err) {
        deps.showToast(err instanceof Error ? err.message : "نهایی‌سازی کارکرد انجام نشد.", "error");
      }
    });
  });
  root.querySelectorAll("[data-pcw-row] [data-pc-action='reopen']").forEach((button) => {
    const actionButton = button as HTMLButtonElement;
    if (actionButton.dataset.pcPaymentBound === "1") return;
    actionButton.dataset.pcPaymentBound = "1";
    actionButton.addEventListener("click", async (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      try {
        await transitionMeasurement(Number(actionButton.dataset.rowId || 0), "REOPEN", deps);
        deps.showToast("رسیدگی کارکرد برای اصلاح باز شد.", "success");
        void load(root, key, deps, { force: true });
      } catch (err) {
        deps.showToast(err instanceof Error ? err.message : "بازگشایی کارکرد انجام نشد.", "error");
      }
    });
  });
}
async function load(root: HTMLElement, key: string, deps: ProjectControlUiDeps, options: { force?: boolean; allowUnscoped?: boolean } = {}): Promise<void> {
  state[key] ||= {};
  state[key].deps = deps;
  const section = currentSection(key);
  syncSectionChrome(root, key);
  if (!options.force && section === "activity" && activeMeasurementField(root)) {
    state[key].deferredLoad = true;
    return;
  }
  const loadSeq = Number(state[key].loadSeq || 0) + 1;
  state[key].loadSeq = loadSeq;
  if (isPaymentLikeSection(section) && !options.allowUnscoped && !hasPaymentWorkScope(root)) {
    if (typeof AbortController !== "undefined" && state[key].loadController instanceof AbortController) {
      state[key].loadController.abort();
      state[key].loadController = null;
    }
    const emptyData = emptyProjectControlPayload(root);
    state[key].data = emptyData;
    state[key].paymentSummary = null;
    state[key].loading = false;
    state[key].hasLoaded = true;
    state[key].deferredLoad = false;
    renderKpis(root, {}, section);
    renderPaymentWorkScopePrompt(root, section);
    renderPagination(root, key, emptyData, deps);
    return;
  }
  state[key].loading = true;
  if (typeof AbortController !== "undefined" && state[key].loadController instanceof AbortController) {
    state[key].loadController.abort();
  }
  const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
  if (controller) state[key].loadController = controller;
  const loadDeps = controller ? depsWithSignal(deps, controller.signal) : deps;
  try {
    if (section === "activity") {
      const data = await listMeasurements(measurementParams(root, key), loadDeps);
      if (loadSeq !== Number(state[key].loadSeq || 0)) return;
      state[key].data = data;
      if (!options.force && activeMeasurementField(root)) {
        state[key].deferredLoad = true;
        state[key].loading = false;
        state[key].hasLoaded = true;
        return;
      }
      renderKpis(root, data.summary || {}, section);
      renderActivityTable(root, data, deps);
      renderPagination(root, key, data, deps);
      bindActivityTableActions(root, key, deps);
      state[key].loading = false;
      state[key].hasLoaded = true;
      state[key].deferredLoad = false;
      return;
    }
    if (section === "payment") {
      const params = paymentParams(root, key);
      const summarySeq = Number(state[key].paymentSummarySeq || 0) + 1;
      state[key].paymentSummarySeq = summarySeq;
      state[key].paymentSummary = null;
      const summaryPromise = getPaymentWorkActivitiesSummary(paymentSummaryOnlyParams(root, key), loadDeps).catch((error) => {
        if (isAbortError(error)) return null;
        console.warn("project control payment summary failed", error);
        return null;
      });
      const data = preservePaymentBoqDetails(
        key,
        await listPaymentWorkActivities({ ...params, include_summary: false }, loadDeps)
      );
      if (loadSeq !== Number(state[key].loadSeq || 0)) return;
      reconcileExpandedPaymentRowsAfterLoad(key, data);
      state[key].data = data;
      renderKpis(root, state[key].paymentSummary || data.summary || {}, section);
      renderPaymentWorkTableWithActions(root, key, data, deps);
      renderPagination(root, key, data, deps);
      state[key].loading = false;
      state[key].hasLoaded = true;
      state[key].deferredLoad = false;
      summaryPromise
        .then((summaryData) => {
          if (!summaryData) return;
          if (loadSeq !== Number(state[key].loadSeq || 0)) return;
          if (summarySeq !== Number(state[key].paymentSummarySeq || 0)) return;
          state[key].paymentSummary = summaryData.summary || {};
          renderKpis(root, state[key].paymentSummary || {}, section);
          if (!updatePaymentQuickFilterCounts(root, key, state[key].paymentSummary?.quick_filter_counts || {})) {
            renderPaymentWorkTableWithActions(root, key, state[key].data || data, deps);
          }
        });
      return;
    }
    if (section === "payment_summary") {
      const data = await listPaymentWorkReport(paymentSummaryParams(root, key), loadDeps);
      if (loadSeq !== Number(state[key].loadSeq || 0)) return;
      state[key].data = data;
      renderKpis(root, data.summary || {}, section);
      renderPaymentSummaryTable(root, data);
      renderPagination(root, key, data, deps);
      state[key].loading = false;
      state[key].hasLoaded = true;
      state[key].deferredLoad = false;
      return;
    }
    const data = await fetchJson(loadDeps, `/api/v1/site-logs/reports/table?${reportParams(root, key)}`);
    if (loadSeq !== Number(state[key].loadSeq || 0)) return;
    state[key].data = data;
    renderKpis(root, data.summary || {}, section);
    renderReadOnlyTable(root, data);
    renderPagination(root, key, data, deps);
    state[key].loading = false;
    state[key].hasLoaded = true;
    state[key].deferredLoad = false;
  } catch (err) {
    if (isAbortError(err)) return;
    if (loadSeq === Number(state[key].loadSeq || 0)) {
      state[key].loading = false;
    }
    throw err;
  } finally {
    if (controller && state[key]?.loadController === controller) {
      state[key].loadController = null;
    }
  }
}
function fieldPayload(field: string, raw: string): Record<string, unknown> {
  if (["supervisor_today_quantity", "supervisor_cumulative_quantity", "verified_progress_pct"].includes(field)) {
    return { [field]: raw.trim() ? Number(raw) : null };
  }
  return { [field]: raw.trim() || null };
}
function paymentBoqNumberPayloadValue(field: string, raw: string): number | null {
  const value = String(raw || "").trim();
  if (!value) return field === "measurement_count" ? 1 : null;
  return Number(value);
}
function paymentBoqFieldPayload(fieldEl: HTMLInputElement): Record<string, unknown> {
  const field = String(fieldEl.dataset.pcwBoqField || "");
  if (PAYMENT_BOQ_DIMENSION_FIELDS.includes(field)) {
    const rowEl = fieldEl.closest("tr");
    return PAYMENT_BOQ_DIMENSION_FIELDS.reduce((payload, itemField) => {
      const input = rowEl?.querySelector<HTMLInputElement>(`[data-pcw-boq-field="${itemField}"]`);
      payload[itemField] = paymentBoqNumberPayloadValue(itemField, String(input?.value || ""));
      return payload;
    }, {} as Record<string, unknown>);
  }
  return { [field]: paymentBoqNumberPayloadValue(field, String(fieldEl.value || "")) };
}
async function saveField(root: HTMLElement, key: string, deps: ProjectControlUiDeps, fieldEl: HTMLInputElement | HTMLSelectElement): Promise<void> {
  const rowId = Number(fieldEl.dataset.rowId || 0);
  const field = String(fieldEl.dataset.pcmField || "");
  if (!rowId || !field) return;
  const insideDrawer = Boolean(fieldEl.closest("[data-pc-drawer]"));
  try {
    const result = await patchMeasurement(rowId, fieldPayload(field, String(fieldEl.value || "")), deps);
    const row = result?.data || {};
    if (insideDrawer) {
      state[key].deferredLoad = false;
      syncActivityTableRow(root, rowId, row);
      await refreshSourceDrawer(root, rowId, deps);
      return;
    }
    const statusEl = root.querySelector(`[data-pcm-status-for="${rowId}"]`);
    if (statusEl) {
      statusEl.textContent = measurementLabel(row?.measurement_status || "DRAFT");
      statusEl.className = `module-crud-status is-${statusClass(row?.measurement_status)}`;
    }
  } catch (err) {
    deps.showToast(err instanceof Error ? err.message : "ذخیره اندازه‌گیری انجام نشد.", "error");
  }
}
function syncActivityQcFeedbackStatus(stationSelect: HTMLSelectElement): void {
  const rowEl = stationSelect.closest("[data-pcm-qc-feedback-row]") || stationSelect.closest("tr");
  const statusSelect = rowEl?.querySelector("[data-pcm-qc-feedback-status]") as HTMLSelectElement | null;
  const selectedOption = stationSelect.selectedOptions?.[0] as HTMLOptionElement | undefined;
  if (!statusSelect || !selectedOption) return;
  const official = upper(selectedOption.dataset.officialStatus);
  const feedback = upper(selectedOption.dataset.feedbackStatus);
  const officialFinal = official === "APPROVED" || official === "REJECTED";
  statusSelect.disabled = statusSelect.dataset.rowLocked === "1" || officialFinal;
  statusSelect.value = officialFinal ? official : feedback;
}
async function saveActivityQcFeedback(
  root: HTMLElement,
  key: string,
  deps: ProjectControlUiDeps,
  statusSelect: HTMLSelectElement
): Promise<void> {
  if (statusSelect.disabled) return;
  const rowEl = statusSelect.closest("[data-pcm-qc-feedback-row]") || statusSelect.closest("tr");
  const stationSelect = rowEl?.querySelector("[data-pcm-qc-feedback-station]") as HTMLSelectElement | null;
  const rowId = Number(statusSelect.dataset.rowId || 0);
  const permitStationId = Number(stationSelect?.value || 0);
  const statusCode = upper(statusSelect.value);
  if (!rowId || !permitStationId || !statusCode) return;

  let note = "";
  if (statusCode === "RETURNED" || statusCode === "REJECTED") {
    const promptText = statusCode === "RETURNED" ? "دلیل عودت فعالیت را وارد کنید:" : "دلیل رد فعالیت را وارد کنید:";
    const entered = window.prompt(promptText, "");
    if (entered === null) {
      if (stationSelect) syncActivityQcFeedbackStatus(stationSelect);
      return;
    }
    note = String(entered || "").trim();
  }

  try {
    const result = await patchActivityQcFeedback(
      rowId,
      { permit_station_id: permitStationId, status_code: statusCode, note },
      deps
    );
    const message = String((result?.data as any)?.message || "بازخورد QC فعالیت ثبت شد.");
    deps.showToast(message, "success");
    state[key].deferredLoad = false;
    syncActivityTableRow(root, rowId, (result?.data as any) || {});
    await refreshSourceDrawer(root, rowId, deps);
  } catch (err) {
    deps.showToast(err instanceof Error ? err.message : "ثبت بازخورد QC فعالیت انجام نشد.", "error");
    if (stationSelect) syncActivityQcFeedbackStatus(stationSelect);
  }
}
async function savePaymentBoqField(
  root: HTMLElement,
  key: string,
  deps: ProjectControlUiDeps,
  fieldEl: HTMLInputElement
): Promise<void> {
  const rowId = Number(fieldEl.dataset.rowId || 0);
  const paymentContractItemId = Number(fieldEl.dataset.paymentContractItemId || 0);
  const field = String(fieldEl.dataset.pcwBoqField || "");
  if (!rowId || !paymentContractItemId || !field) return;
  if (fieldEl.dataset.pcwSaving === "1") return;
  fieldEl.dataset.pcwSaving = "1";
  setPaymentBoqSaveStatus(root, rowId, paymentContractItemId, field, "saving");
  try {
    const result = await patchPaymentWorkBoqMeasurement(rowId, paymentContractItemId, paymentBoqFieldPayload(fieldEl), deps);
    mergePaymentRowInState(key, result?.data || {});
    renderPaymentWorkTableWithActions(root, key, state[key]?.data || { data: [] }, deps);
    setPaymentBoqSaveStatus(root, rowId, paymentContractItemId, field, "saved");
  } catch (err) {
    setPaymentBoqSaveStatus(root, rowId, paymentContractItemId, field, "error");
    deps.showToast(err instanceof Error ? err.message : "ذخیره مقدار BOQ انجام نشد.", "error");
  } finally {
    delete fieldEl.dataset.pcwSaving;
  }
}
function syncActivityTableRow(root: HTMLElement, rowId: number, row: any): void {
  const tableRow = root.querySelector<HTMLElement>(`tr[data-pcm-row="${rowId}"]`);
  if (!tableRow) return;
  const statusEl = tableRow.querySelector<HTMLElement>(`[data-pcm-status-for="${rowId}"]`);
  if (statusEl) {
    statusEl.textContent = measurementLabel(row?.measurement_status || "DRAFT");
    statusEl.className = `module-crud-status is-${statusClass(row?.measurement_status)}`;
  }
  const tableQc = tableRow.querySelector<HTMLSelectElement>('[data-pcm-field="qc_status"]');
  if (tableQc && row?.qc_status !== undefined) {
    tableQc.value = upper(row.qc_status) || "PENDING";
  }
  const tablePms = tableRow.querySelector<HTMLSelectElement>('[data-pcm-field="supervisor_pms_step_code"]');
  if (tablePms && row?.supervisor_pms_step_code !== undefined) {
    tablePms.value = String(row.supervisor_pms_step_code || "");
  }
}
async function refreshSourceDrawer(root: HTMLElement, rowId: number, deps: ProjectControlUiDeps): Promise<void> {
  const drawerHost = q(root, "[data-pc-drawer]");
  if (!drawerHost || !drawerHost.innerHTML.trim()) return;
  renderSourceDrawer(root, await getSourceReport(rowId, deps));
}
function renderSourceDrawer(root: HTMLElement, payload: any): void {
  const data = payload?.data || {};
  const log = data?.site_log || {};
  const row = data?.row || {};
  const sourceLogs = asArray(data?.source_logs || row?.source_reports);
  const lockedAttr = upper(row.measurement_status) === "VERIFIED" ? " disabled" : "";
  document.body.classList.add("pc-source-drawer-open");
  q(root, "[data-pc-drawer]")!.innerHTML = `
    <div class="pc-source-drawer-shell" role="dialog" aria-modal="true" aria-label="جزئیات فعالیت">
      <button type="button" class="pc-source-drawer-backdrop" data-pc-action="close-drawer" aria-label="بستن"></button>
      <aside class="pc-source-drawer-panel" tabindex="-1">
        <div class="pc-source-drawer-header">
          <div>
            <h3>جزئیات فعالیت</h3>
            <p>${esc(row.activity_code || "-")} | ${esc(row.source_log_count || sourceLogs.length || 1)} گزارش منبع</p>
          </div>
          <button type="button" class="btn" data-pc-action="close-drawer">بستن</button>
        </div>
        <div class="pc-source-drawer-body">
          <div class="pc-source-info-grid">
            <div class="edms-info-card"><div class="edms-info-card-label">پروژه</div><div class="edms-info-card-value">${esc(log.project_code || "-")}</div></div>
            <div class="edms-info-card"><div class="edms-info-card-label">سازمان</div><div class="edms-info-card-value">${esc(log.organization_name || "-")}</div></div>
            <div class="edms-info-card"><div class="edms-info-card-label">آخرین تاریخ</div><div class="edms-info-card-value">${esc(log.log_date || "-")}</div></div>
            <div class="edms-info-card"><div class="edms-info-card-label">پکیج کاری</div><div class="edms-info-card-value">${esc(row.work_package || "-")}</div></div>
          </div>
          <section class="pc-source-section">
            <h4>${esc(row.activity_title || "-")}</h4>
            <p>${esc(log.current_work_summary || log.summary || "-")}</p>
          </section>
          ${renderActivityQcDetailSection(row, lockedAttr)}
          <section class="pc-source-section">
            <div class="pc-source-section-head">
              <h4>گزارش‌های منبع</h4>
              <span>${esc(sourceLogs.length || 1)} ردیف</span>
            </div>
            <div class="table-responsive">
              <table class="edms-table compact pc-source-log-table">
                <thead><tr><th>گزارش</th><th>تاریخ</th><th>امروز پیمانکار</th><th>تجمعی پیمانکار</th></tr></thead>
                <tbody>
                  ${(sourceLogs.length ? sourceLogs : [log]).map((item) => `
                    <tr>
                      <td>${esc(item?.log_no || "-")}</td>
                      <td>${esc(item?.log_date || "-")}</td>
                      <td>${esc(item?.contractor_today_quantity ?? "-")}</td>
                      <td>${esc(item?.contractor_cumulative_quantity ?? "-")}</td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      </aside>
    </div>
  `;
  const drawer = q(root, ".pc-source-drawer-shell");
  drawer?.querySelectorAll("[data-pc-action='close-drawer']").forEach((button) => {
    button.addEventListener("click", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      closeSourceDrawer(root);
    });
  });
  drawer?.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape") return;
    ev.preventDefault();
    ev.stopPropagation();
    closeSourceDrawer(root);
  });
  window.setTimeout(() => q(root, ".pc-source-drawer-panel")?.focus(), 0);
}
function closeSourceDrawer(root: HTMLElement): void {
  q(root, "[data-pc-drawer]")!.innerHTML = "";
  document.body.classList.remove("pc-source-drawer-open");
}
function closeRowMenus(root: HTMLElement): void {
  root.querySelectorAll<HTMLElement>("[data-pc-row-menu].is-open").forEach((menuEl) => {
    menuEl.classList.remove("is-open");
    menuEl.querySelector<HTMLElement>("[data-pc-action='toggle-row-menu']")?.setAttribute("aria-expanded", "false");
  });
}
function toggleRowMenu(root: HTMLElement, triggerEl: HTMLElement | null): void {
  const menuEl = triggerEl?.closest?.("[data-pc-row-menu]");
  if (!(menuEl instanceof HTMLElement)) return;
  const shouldOpen = !menuEl.classList.contains("is-open");
  closeRowMenus(root);
  if (!shouldOpen) return;
  menuEl.classList.add("is-open");
  triggerEl?.setAttribute("aria-expanded", "true");
}
function syncSectionChrome(root: HTMLElement, key: string): void {
  const section = currentSection(key);
  const paymentLike = isPaymentLikeSection(section);
  delete root.dataset.pcSection;
  root.dataset.pcCurrentSection = section;
  root.querySelectorAll("[data-pc-section]").forEach((btn) => {
    btn.classList.toggle("active", (btn as HTMLElement).dataset.pcSection === section);
  });
  root.querySelectorAll("[data-pc-activity-only]").forEach((el) => {
    (el as HTMLElement).hidden = section !== "activity";
  });
  root.querySelectorAll("[data-pc-material-only]").forEach((el) => {
    (el as HTMLElement).hidden = section !== "material";
  });
  root.querySelectorAll("[data-pc-payment-only]").forEach((el) => {
    (el as HTMLElement).hidden = !paymentLike;
  });
  root.querySelectorAll("[data-pc-filter-field]").forEach((el) => {
    const item = el as HTMLElement;
    item.hidden = !filterFieldAppliesToSection(item, section);
  });
  syncPaymentAdvancedFilters(root, key, section);
  const title = q(root, "[data-pc-section-title]");
  if (title) title.textContent = section === "payment_summary" ? "مجموع صورت‌وضعیت BOQ" : "رسیدگی کارکرد BOQ";
  const hint = q(root, "[data-pc-section-hint]");
  if (hint) {
    hint.textContent = section === "payment_summary"
      ? "خلاصه خواندنی هر ردیف BOQ؛ مقدار تایید شده تا امروز، مانده پیمان، درصد پیشرفت و مبلغ تایید شده را نشان می‌دهد."
      : "روی هر فعالیت کلیک کنید تا BOQهای متصل باز شوند؛ Verify در این میز تایید رسیدگی کارکرد است و QC فقط هشدار جداگانه دارد.";
  }
  updateFilterSummary(root);
}
function currentFilterControls(root: HTMLElement): Array<HTMLInputElement | HTMLSelectElement> {
  const section = currentSection(keyOf(root.dataset.module, root.dataset.tab));
  return Array.from(root.querySelectorAll<HTMLInputElement | HTMLSelectElement>("[data-pc-filter]")).filter((control) => {
    const holder = control.closest<HTMLElement>("[data-pc-filter-field]");
    if (!holder) return true;
    const sectionScoped = holder.hasAttribute("data-pc-activity-filter")
      || holder.hasAttribute("data-pc-material-filter")
      || holder.hasAttribute("data-pc-payment-filter");
    if (sectionScoped) {
      const applies =
        (holder.hasAttribute("data-pc-activity-filter") && section === "activity") ||
        (holder.hasAttribute("data-pc-material-filter") && section === "material") ||
        (holder.hasAttribute("data-pc-payment-filter") && isPaymentLikeSection(section));
      if (!applies) return false;
    }
    return true;
  });
}
function activeFilterCount(root: HTMLElement): number {
  return currentFilterControls(root).filter((control) => {
    const key = String(control.dataset.pcFilter || "");
    if (key === "page_size") return false;
    return hasFilterValue(control);
  }).length;
}
function updateFilterSummary(root: HTMLElement): void {
  const summary = q(root, "[data-pc-filter-summary]");
  if (!summary) return;
  const count = activeFilterCount(root);
  summary.textContent = count > 0 ? `${count} فیلتر فعال` : "بدون فیلتر";
}
function clearProjectControlFilters(root: HTMLElement): void {
  const key = keyOf(root.dataset.module, root.dataset.tab);
  if (isPaymentLikeSection(currentSection(key))) setPaymentQuickFilter(key, "all");
  root.querySelectorAll<HTMLInputElement | HTMLSelectElement>("[data-pc-filter]").forEach((control) => {
    if (control.dataset.pcFilter === "page_size") return;
    clearFilterControl(control);
  });
  syncContractFilterOptions(root);
  updateFilterSummary(root);
}
function renderShell(root: HTMLElement, key: string, deps: ProjectControlUiDeps): void {
  if (root.dataset.pcReady === "1") return;
  root.dataset.pcReady = "1";
  state[key] ||= {};
  state[key].deps = deps;
  setSection(key, state[key]?.section || DEFAULT_SECTION);
  root.innerHTML = `
    <div class="module-card module-card-flat">
      <div class="module-toolbar">
        <div>
          <h3 class="module-title"><span class="material-icons-round">monitoring</span> کنترل پروژه</h3>
          <p class="module-subtitle">میز کارکرد برای رسیدگی BOQ؛ QC و PMS در این صفحه فقط خواندنی هستند.</p>
        </div>
        <div class="module-actions">
          <button class="btn btn-primary" data-pc-action="run"><span class="material-icons-round">manage_search</span> اجرای گزارش</button>
          <button class="btn" data-pc-action="payment-csv" data-pc-payment-only><span class="material-icons-round">download</span> CSV کارکرد</button>
          <button class="btn" data-pc-action="csv-wide" data-pc-activity-only><span class="material-icons-round">download</span> CSV wide</button>
          <button class="btn" data-pc-action="csv-long" data-pc-activity-only><span class="material-icons-round">download</span> CSV long</button>
        </div>
      </div>
      <div class="segmented-control pc-sections">
        ${sections.map((s) => `<button type="button" class="${s.key === currentSection(key) ? "active" : ""}" data-pc-section="${esc(s.key)}">${esc(s.label)}</button>`).join("")}
      </div>
      <div class="module-filter-bar compact pc-filter-panel" data-pc-filter-panel>
        <div class="pc-filter-head">
          <div>
            <strong>فیلترهای جدول</strong>
            <span data-pc-filter-summary>بدون فیلتر</span>
          </div>
          <button type="button" class="btn btn-sm pc-advanced-toggle" data-pc-action="toggle-payment-advanced" data-pc-payment-only aria-expanded="false">
            <span class="material-icons-round" aria-hidden="true">tune</span>
            <span data-pc-advanced-label>فیلترهای پیشرفته</span>
          </button>
        </div>
        <div class="pc-filter-grid">
          <label class="pc-filter-field pc-filter-wide" data-pc-filter-field>
            <span>جستجو</span>
            <input class="form-control" data-pc-filter="search" placeholder="شماره، سازمان، قرارداد، فعالیت...">
          </label>
          <label class="pc-filter-field pc-filter-scope" data-pc-filter-field data-pc-payment-filter>
            <span>پروژه</span>
            <select class="form-control" data-pc-filter="project">
              <option value="">انتخاب پروژه</option>
            </select>
          </label>
          <label class="pc-filter-field" data-pc-filter-field data-pc-advanced-filter>
            <span>دیسیپلین</span>
            <input class="form-control" data-pc-filter="discipline" placeholder="کد دیسیپلین">
          </label>
          <label class="pc-filter-field" data-pc-filter-field data-pc-advanced-filter>
            <span>از تاریخ</span>
            <input class="form-control" type="date" data-pc-filter="date_from">
          </label>
          <label class="pc-filter-field" data-pc-filter-field data-pc-advanced-filter>
            <span>تا تاریخ</span>
            <input class="form-control" type="date" data-pc-filter="date_to">
          </label>
          <label class="pc-filter-field" data-pc-filter-field data-pc-activity-filter data-pc-payment-filter data-pc-advanced-filter>
            <span>جستجوی سازمان</span>
            <input class="form-control" data-pc-filter="organization_name" placeholder="نام سازمان">
          </label>
          <label class="pc-filter-field pc-filter-scope pc-filter-org-scope" data-pc-filter-field data-pc-activity-filter data-pc-payment-filter>
            <span>سازمان‌ها</span>
            <select class="form-control pc-filter-multi" data-pc-filter="organization_ids" multiple size="3"></select>
          </label>
          <label class="pc-filter-field pc-filter-scope" data-pc-filter-field data-pc-activity-filter data-pc-payment-filter>
            <span>قرارداد</span>
            <select class="form-control" data-pc-filter="organization_contract_id">
              <option value="">همه قراردادها</option>
            </select>
          </label>
          <label class="pc-filter-field pc-filter-scope" data-pc-filter-field data-pc-activity-filter data-pc-payment-filter>
            <span>پکیج کاری</span>
            <input class="form-control" data-pc-filter="work_package" placeholder="T202-PKG...">
          </label>
          <label class="pc-filter-field" data-pc-filter-field data-pc-activity-filter data-pc-payment-filter data-pc-advanced-filter>
            <span>فعالیت</span>
            <input class="form-control" data-pc-filter="activity_code" placeholder="کد فعالیت">
          </label>
          <label class="pc-filter-field" data-pc-filter-field data-pc-activity-filter data-pc-payment-filter data-pc-advanced-filter>
            <span>PMS</span>
            <input class="form-control" data-pc-filter="pms_template_code" placeholder="کد Template">
          </label>
          <label class="pc-filter-field" data-pc-filter-field data-pc-activity-filter data-pc-payment-filter data-pc-advanced-filter>
            <span>QC</span>
            <select class="form-control" data-pc-filter="qc_status">
              <option value="">همه QC</option>
              <option value="PENDING">در انتظار</option>
              <option value="PASSED">تایید</option>
              <option value="FAILED">رد</option>
              <option value="NA">نیاز ندارد</option>
            </select>
          </label>
          <label class="pc-filter-field" data-pc-filter-field data-pc-activity-filter data-pc-payment-filter data-pc-advanced-filter>
            <span>وضعیت کارکرد</span>
            <select class="form-control" data-pc-filter="measurement_status">
              <option value="">همه وضعیت‌ها</option>
              <option value="DRAFT">در انتظار</option>
              <option value="MEASURED">اندازه‌گیری‌شده</option>
              <option value="VERIFIED">نهایی‌شده</option>
            </select>
          </label>
          <label class="pc-filter-field" data-pc-filter-field>
            <span>تعداد</span>
            <select class="form-control" data-pc-filter="page_size"><option>50</option><option>100</option><option>200</option></select>
          </label>
        </div>
        <div class="pc-filter-actions">
          <button type="button" class="btn btn-primary" data-pc-action="run"><span class="material-icons-round">manage_search</span> اعمال فیلتر</button>
          <button type="button" class="btn" data-pc-action="clear-filters"><span class="material-icons-round">filter_alt_off</span> پاک کردن</button>
        </div>
      </div>
      <div class="edms-info-grid" data-pc-kpis></div>
      <div class="module-table-title pc-table-title">
        <div>
          <b data-pc-section-title>جدول اندازه‌گیری فعالیت‌ها</b>
          <p data-pc-section-hint class="module-subtitle">ردیف‌های فعالیت گزارش‌های کارگاهی برای ثبت مقدار مشاور، QC و نهایی‌سازی اندازه‌گیری.</p>
        </div>
        <b data-pc-count>0 ردیف</b>
      </div>
      <div class="table-responsive" data-pc-table></div>
      <div class="pc-pagination" data-pc-pagination></div>
      <div data-pc-drawer></div>
    </div>
  `;
  applyPaymentWorkScopePreference(root);
  syncSectionChrome(root, key);
  void hydrateProjectFilter(root, deps);
  void hydrateOrganizationFilter(root, deps);
  root.addEventListener("pointerdown", (ev) => {
    const target = ev.target as HTMLElement;
    if (!target.closest(PC_INTERACTIVE_SELECTOR)) return;
    ev.stopPropagation();
  });
  root.addEventListener("click", async (ev) => {
    const target = ev.target as HTMLElement;
    const actionEl = target.closest("[data-pc-action]") as HTMLElement | null;
    if (!actionEl && target.closest(PC_INTERACTIVE_SELECTOR)) {
      ev.stopPropagation();
      return;
    }
    if (!actionEl) {
      const paymentRow = target.closest("[data-pcw-row]") as HTMLElement | null;
      if (paymentRow && currentSection(key) === "payment") {
        ev.preventDefault();
        ev.stopPropagation();
        togglePaymentRow(root, key, String(paymentRow.dataset.pcwRow || ""), deps);
        return;
      }
    }
    const sectionEl = target.closest(".pc-sections [data-pc-section]") as HTMLElement | null;
    if (sectionEl) {
      setSection(key, sectionEl.dataset.pcSection);
      setCurrentPage(key, 1);
      syncSectionChrome(root, key);
      void load(root, key, deps, { force: true });
      return;
    }
    if (!actionEl) {
      if (!target.closest("[data-pc-row-menu]")) closeRowMenus(root);
      return;
    }
    const action = actionEl.dataset.pcAction || "";
    if (action === "toggle-row-menu") {
      ev.preventDefault();
      ev.stopPropagation();
      toggleRowMenu(root, actionEl);
      return;
    }
    if (action === "toggle-payment-row") {
      ev.preventDefault();
      ev.stopPropagation();
      togglePaymentRow(root, key, String(actionEl.dataset.rowKey || ""), deps);
      return;
    }
    if (action === "payment-quick-filter") {
      ev.preventDefault();
      ev.stopPropagation();
      setPaymentQuickFilter(key, actionEl.dataset.pcPaymentQuick || "all");
      setCurrentPage(key, 1);
      void load(root, key, deps, { force: true });
      return;
    }
    if (action === "toggle-payment-advanced") {
      ev.preventDefault();
      ev.stopPropagation();
      setPaymentAdvancedFiltersOpen(key, !paymentAdvancedFiltersOpen(key));
      syncSectionChrome(root, key);
      return;
    }
    closeRowMenus(root);
    if (action === "run") {
      updateFilterSummary(root);
      writePaymentWorkScopePreference(root);
      setCurrentPage(key, 1);
      void load(root, key, deps, { force: true, allowUnscoped: true });
      return;
    }
    if (action === "clear-filters") {
      clearPaymentWorkScopePreference();
      clearProjectControlFilters(root);
      setCurrentPage(key, 1);
      void load(root, key, deps, { force: true });
      return;
    }
    if (action === "page-prev") {
      setCurrentPage(key, currentPage(key) - 1);
      void load(root, key, deps, { force: true });
    }
    if (action === "page-next") {
      setCurrentPage(key, currentPage(key) + 1);
      void load(root, key, deps, { force: true });
    }
    if (action === "csv") {
      if (currentSection(key) === "activity") {
        void downloadCsv(deps, csvUrl("wide", measurementParams(root)), "project-control-activity-wide.csv");
      } else if (currentSection(key) === "payment") {
        void downloadCsv(deps, paymentWorkReportCsvUrl(paymentParams(root)), "project-control-payment-work-report.csv");
      } else if (currentSection(key) === "payment_summary") {
        void downloadCsv(deps, paymentWorkReportCsvUrl(paymentSummaryParams(root)), "project-control-payment-summary.csv");
      } else {
        void downloadCsv(deps, `/api/v1/site-logs/reports/table.csv?${reportParams(root, key)}`, "project-control-material.csv");
      }
      return;
    }
    if (action === "payment-csv") {
      const summarySection = currentSection(key) === "payment_summary";
      void downloadCsv(
        deps,
        paymentWorkReportCsvUrl(summarySection ? paymentSummaryParams(root) : paymentParams(root)),
        summarySection ? "project-control-payment-summary.csv" : "project-control-payment-work-report.csv"
      );
      return;
    }
    if (action === "csv-wide") {
      void downloadCsv(deps, csvUrl("wide", measurementParams(root)), "project-control-activity-wide.csv");
      return;
    }
    if (action === "csv-long") {
      void downloadCsv(deps, csvUrl("long", measurementParams(root)), "project-control-activity-long.csv");
      return;
    }
    if (action === "finalize") {
      try {
        await transitionMeasurement(Number(actionEl.dataset.rowId || 0), "VERIFIED", deps);
        deps.showToast("ردیف فعالیت نهایی شد.", "success");
        void load(root, key, deps, { force: true });
      } catch (err) {
        deps.showToast(err instanceof Error ? err.message : "نهایی‌سازی انجام نشد.", "error");
      }
    }
    if (action === "reopen") {
      try {
        await transitionMeasurement(Number(actionEl.dataset.rowId || 0), "REOPEN", deps);
        deps.showToast("ردیف فعالیت برای ویرایش باز شد.", "success");
        void load(root, key, deps, { force: true });
      } catch (err) {
        deps.showToast(err instanceof Error ? err.message : "بازگشایی انجام نشد.", "error");
      }
    }
    if (action === "source") {
      try {
        renderSourceDrawer(root, await getSourceReport(Number(actionEl.dataset.rowId || 0), deps));
      } catch (err) {
        deps.showToast(err instanceof Error ? err.message : "گزارش مبدا دریافت نشد.", "error");
      }
    }
    if (action === "close-drawer") closeSourceDrawer(root);
  });
  root.addEventListener("change", (ev) => {
    const target = ev.target as HTMLElement;
    if (target.matches("[data-pcm-qc-feedback-station]")) {
      ev.stopPropagation();
      syncActivityQcFeedbackStatus(target as HTMLSelectElement);
      return;
    }
    if (target.matches("[data-pcm-qc-feedback-status]")) {
      ev.stopPropagation();
      void saveActivityQcFeedback(root, key, deps, target as HTMLSelectElement);
      return;
    }
    if (target.matches(MEASUREMENT_FIELD_SELECTOR)) {
      ev.stopPropagation();
      void saveField(root, key, deps, target as HTMLInputElement | HTMLSelectElement);
      return;
    }
    if (target.matches(PAYMENT_BOQ_FIELD_SELECTOR)) {
      ev.stopPropagation();
      void savePaymentBoqField(root, key, deps, target as HTMLInputElement);
      return;
    }
    if (target.matches("[data-pc-filter]")) {
      if (target.matches("[data-pc-filter='organization_ids']")) {
        syncContractFilterOptions(root);
      }
      updateFilterSummary(root);
      writePaymentWorkScopePreference(root);
      setCurrentPage(key, 1);
      void load(root, key, deps, { force: true });
    }
  });
  root.addEventListener("input", (ev) => {
    const target = ev.target as HTMLElement;
    if (target.matches("[data-pc-filter]")) {
      updateFilterSummary(root);
      return;
    }
    if (target.matches(PAYMENT_BOQ_FIELD_SELECTOR)) {
      ev.stopPropagation();
      return;
    }
    if (!target.matches(MEASUREMENT_FIELD_SELECTOR)) return;
    ev.stopPropagation();
  });
  root.addEventListener("keydown", (ev) => {
    const target = ev.target as HTMLElement;
    if (ev.key === "Escape") {
      closeRowMenus(root);
      closeSourceDrawer(root);
      return;
    }
    if (ev.key === "Enter" && target.matches("[data-pc-filter]")) {
      ev.preventDefault();
      updateFilterSummary(root);
      writePaymentWorkScopePreference(root);
      setCurrentPage(key, 1);
      void load(root, key, deps, { force: true });
      return;
    }
    if (ev.key === "Enter" && target.matches(PAYMENT_BOQ_FIELD_SELECTOR)) {
      ev.preventDefault();
      ev.stopPropagation();
      void savePaymentBoqField(root, key, deps, target as HTMLInputElement);
      (target as HTMLInputElement).blur();
      return;
    }
    if (ev.key !== "Enter" || !target.matches(MEASUREMENT_FIELD_SELECTOR)) return;
    ev.preventDefault();
    ev.stopPropagation();
    void saveField(root, key, deps, target as HTMLInputElement | HTMLSelectElement);
    (target as HTMLInputElement | HTMLSelectElement).blur();
  });
  root.addEventListener("focusout", (ev) => {
    const target = ev.target as HTMLElement;
    if (!target.matches(MEASUREMENT_FIELD_SELECTOR)) return;
    window.setTimeout(() => {
      if (activeMeasurementField(root)) return;
      if (!state[key]?.deferredLoad) return;
      void load(root, key, deps, { force: true });
    }, 0);
  });
}
async function open(moduleKey: string, tabKey: string, deps: ProjectControlUiDeps): Promise<boolean> {
  const root = rootFor(moduleKey, tabKey);
  if (!root) return false;
  const key = keyOf(moduleKey, tabKey);
  state[key] ||= {};
  setSection(key, state[key]?.section || DEFAULT_SECTION);
  renderShell(root, key, deps);
  if (!state[key].hasLoaded && !state[key].loading) {
    await load(root, key, deps);
  } else {
    syncSectionChrome(root, key);
  }
  return true;
}
export function createProjectControlUiBridge(): ProjectControlUiBridge {
  return {
    async onTabOpened(moduleKey, tabKey, deps) {
      return open(moduleKey, tabKey, deps);
    },
    async initModule(moduleKey, deps) {
      const roots = document.querySelectorAll(`.project-control-root[data-module="${normalize(moduleKey)}"][data-tab]`);
      for (const root of Array.from(roots)) {
        await open(moduleKey, (root as HTMLElement).dataset.tab || "control", deps);
      }
      return roots.length > 0;
    },
  };
}
