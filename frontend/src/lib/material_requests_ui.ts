// @ts-nocheck
import { formatShamsiDate } from "./persian_datetime";
import { initShamsiDateInputs } from "./shamsi_date_input";

export interface MaterialRequestsUiDeps {
  fetch: (url: string, init?: RequestInit) => Promise<Response>;
  canEdit: () => boolean;
  showToast: (message: string, type?: string) => void;
  cache: Record<string, unknown>;
}

export interface MaterialRequestsUiBridge {
  onTabOpened(moduleKey: string, tabKey: string, deps: MaterialRequestsUiDeps): Promise<boolean>;
  initModule(moduleKey: string, deps: MaterialRequestsUiDeps): Promise<boolean>;
}

const state: Record<string, any> = {};
const filterTimers: Record<string, number> = {};

const REQUEST_KIND_LABELS: Record<string, string> = {
  ISSUE_TO_CONTRACTOR: "خروج مصالح به پیمانکار",
  CONTRACTOR_DELIVERY_TO_WAREHOUSE: "ورود مصالح پیمانکار به انبار کارفرما",
};
const REQUEST_KIND_SHORT: Record<string, string> = {
  ISSUE_TO_CONTRACTOR: "خروج مصالح",
  CONTRACTOR_DELIVERY_TO_WAREHOUSE: "ورود به انبار",
};
const STATUS_LABELS: Record<string, string> = {
  DRAFT: "پیش نویس",
  SUBMITTED: "ارسال شده",
  RETURNED: "برگشت شده",
  RESPONDED: "پاسخ داده شده",
  RECEIPT_SUBMITTED: "دریافت ارسال شده",
  RECEIPT_RETURNED: "اصلاح دریافت",
  RECEIPT_CONFIRMED: "دریافت نهایی تایید شد",
};
const ESTIMATE_STATUS_LABELS: Record<string, string> = {
  DRAFT: "Ù¾ÛŒØ´ Ù†ÙˆÛŒØ³",
  SUBMITTED: "Ø§Ø±Ø³Ø§Ù„ Ø´Ø¯Ù‡",
  RETURNED: "Ø¨Ø±Ú¯Ø´Øª Ø´Ø¯Ù‡",
  APPROVED: "ØªØ§ÛŒÛŒØ¯ Ø´Ø¯Ù‡",
};
const REVIEW_LABELS: Record<string, string> = {
  APPROVED: "تایید",
  APPROVED_AS_NOTED: "تایید مشروط",
  REJECTED: "رد",
};
const PRIORITY_LABELS: Record<string, string> = {
  LOW: "کم",
  NORMAL: "عادی",
  HIGH: "بالا",
  URGENT: "فوری",
};
const ATTACHMENT_CHECKS = [
  ["datasheet", "کاتالوگ / دیتاشیت مصالح"],
  ["coa", "گواهی کیفیت / COA"],
  ["sample", "نمونه فیزیکی تحویل شده"],
  ["spec_compliance", "مطابقت با مشخصات فنی پروژه"],
  ["brand_approval", "تایید تامین کننده / برند"],
  ["schedule", "برنامه زمان بندی مصرف"],
  ["lab_records", "سوابق آزمایشگاهی"],
];
const DRAWER_TABS = [
  ["header", "هدر درخواست", "assignment"],
  ["items", "آیتم‌ها", "format_list_bulleted"],
  ["attachments", "پیوست‌ها", "attach_file"],
  ["timeline", "گردش و نظرات", "forum"],
];

function normalize(value: unknown): string { return String(value ?? "").trim().toLowerCase(); }
function upper(value: unknown): string { return String(value ?? "").trim().toUpperCase(); }
function keyOf(moduleKey: unknown, tabKey: unknown): string { return `${normalize(moduleKey)}-${normalize(tabKey) || "material-requests"}`; }
function asArray(value: unknown): any[] { return Array.isArray(value) ? value : []; }
function asRecord(value: unknown): Record<string, unknown> { return value && typeof value === "object" ? value as Record<string, unknown> : {}; }
function esc(value: unknown): string {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}
function q(root: HTMLElement | Document, selector: string): HTMLElement | null {
  return root.querySelector(selector);
}
function qa(root: HTMLElement | Document, selector: string): HTMLElement[] {
  return Array.from(root.querySelectorAll(selector)) as HTMLElement[];
}
function value(root: HTMLElement | Document, selector: string): string {
  const el = q(root, selector);
  if (el instanceof HTMLInputElement || el instanceof HTMLSelectElement || el instanceof HTMLTextAreaElement) {
    return String(el.value || "").trim();
  }
  return "";
}
function checkedValues(root: HTMLElement, selector: string): string[] {
  return qa(root, selector)
    .filter((el) => el instanceof HTMLInputElement && el.checked)
    .map((el) => String((el as HTMLInputElement).value || "").trim())
    .filter(Boolean);
}
function maybeNumber(value: unknown): number | null {
  const raw = String(value ?? "").trim();
  if (!raw) return null;
  const parsed = Number(raw);
  return Number.isFinite(parsed) ? parsed : null;
}
function toDateTime(value: unknown): string | null {
  const raw = String(value ?? "").trim();
  if (!raw) return null;
  return raw.length === 10 ? `${raw}T00:00:00` : raw;
}
function formatDay(value: unknown): string {
  return formatShamsiDate(String(value || "")) || String(value || "").slice(0, 10) || "-";
}
function labelFrom(rows: any[], code: unknown, fallback: Record<string, string> = {}): string {
  const target = upper(code);
  const row = rows.find((item) => upper(item?.code) === target);
  return row?.label || row?.name || fallback[target] || target || "-";
}
function rootFor(moduleKey: string, tabKey: string): HTMLElement | null {
  return document.querySelector(`.material-requests-root[data-module="${normalize(moduleKey)}"][data-tab="${normalize(tabKey)}"]`);
}
function isContractor(moduleKey: string): boolean { return normalize(moduleKey) === "contractor"; }
function isConsultant(moduleKey: string): boolean { return normalize(moduleKey) === "consultant"; }
function getUserOrgId(deps: MaterialRequestsUiDeps): number | null {
  const current = asRecord(deps.cache?.currentUser || (window as any).CURRENT_USER || (window as any).authManager?.user || {});
  return maybeNumber(current.organization_id || current.org_id);
}
function optionHtml(rows: any[], valueKey: string, labelKey: string, selected?: unknown, empty = "انتخاب..."): string {
  const sel = String(selected ?? "");
  return `<option value="">${esc(empty)}</option>` + asArray(rows).map((row) => {
    const value = String(row?.[valueKey] ?? "");
    const label = row?.[labelKey] || row?.name || row?.label || value;
    return `<option value="${esc(value)}"${value === sel ? " selected" : ""}>${esc(label)}</option>`;
  }).join("");
}
function contractOptionHtml(rows: any[], selected?: unknown, orgId?: unknown): string {
  const sel = String(selected ?? "");
  const orgValue = maybeNumber(orgId);
  const filtered = orgValue ? asArray(rows).filter((row) => Number(row?.organization_id || 0) === orgValue) : asArray(rows);
  return `<option value="">بدون قرارداد مشخص</option>` + filtered.map((row) => {
    const value = String(row?.id ?? "");
    const label = [row?.contract_number, row?.subject, row?.block].filter(Boolean).join(" - ") || value;
    return `<option value="${esc(value)}"${value === sel ? " selected" : ""}>${esc(label)}</option>`;
  }).join("");
}
function selectedOptionLabel(root: HTMLElement, selector: string): string {
  const el = q(root, selector);
  if (el instanceof HTMLSelectElement && el.selectedOptions.length) return String(el.selectedOptions[0].textContent || "").trim();
  return "";
}
function uniqueMaterialValues(catalog: any, field: string, filters: Record<string, string> = {}): string[] {
  const values = new Set<string>();
  asArray(catalog.material_catalog).forEach((row) => {
    const matches = Object.entries(filters).every(([key, expected]) => !expected || normalize(row?.[key]) === normalize(expected));
    const value = String(row?.[field] || "").trim();
    if (matches && value) values.add(value);
  });
  return Array.from(values).sort((a, b) => a.localeCompare(b, "fa"));
}
function simpleOptionHtml(values: string[], selected: unknown, emptyLabel: string): string {
  const selectedValue = String(selected ?? "");
  return `<option value="">${esc(emptyLabel)}</option>` + values.map((value) => (
    `<option value="${esc(value)}"${value === selectedValue ? " selected" : ""}>${esc(value)}</option>`
  )).join("");
}
function safeDomId(value: unknown): string {
  return String(value ?? "").replace(/[^a-zA-Z0-9_-]+/g, "-");
}
function projectScopedCatalogRows(catalog: any, key: string, projectCode: unknown): any[] {
  const projectNeedle = upper(projectCode);
  return asArray(catalog?.[key]).filter((row) => !projectNeedle || upper(row?.project_code) === projectNeedle);
}
function projectBlockSelectHtml(catalog: any, projectCode: unknown, selected: unknown, editable: boolean): string {
  const current = String(selected ?? "");
  const options = projectScopedCatalogRows(catalog, "blocks", projectCode).map((row) => {
    const value = String(row?.code || "").trim();
    const label = String(row?.label || row?.code || "").trim() || value;
    return `<option value="${esc(value)}"${value === current ? " selected" : ""}>${esc(label)}</option>`;
  });
  if (current && !options.some((option) => option.includes(`value="${esc(current)}"`))) {
    options.unshift(`<option value="${esc(current)}" selected>${esc(current)}</option>`);
  }
  return `<select class="form-control" data-mr-item-field="usage_block" ${editable ? "" : "disabled"}><option value="">بلوک مصرف</option>${options.join("")}</select>`;
}
function projectLocationSelectHtml(catalog: any, projectCode: unknown, selected: unknown, editable: boolean): string {
  const current = String(selected ?? "");
  const options = projectScopedCatalogRows(catalog, "locations", projectCode).map((row) => {
    const value = String(row?.label || "").trim();
    const label = String(row?.label || "").trim() || value;
    return `<option value="${esc(value)}"${value === current ? " selected" : ""}>${esc(label)}</option>`;
  });
  if (current && !options.some((option) => option.includes(`value="${esc(current)}"`))) {
    options.unshift(`<option value="${esc(current)}" selected>${esc(current)}</option>`);
  }
  return `<select class="form-control" data-mr-item-field="usage_location" ${editable ? "" : "disabled"}><option value="">محل مصرف</option>${options.join("")}</select>`;
}
function projectFloorSelectHtml(catalog: any, projectCode: unknown, selected: unknown, editable: boolean): string {
  const current = String(selected ?? "");
  const options = projectScopedCatalogRows(catalog, "floors", projectCode).map((row) => {
    const value = String(row?.value || "");
    const label = String(row?.label || row?.value || "").trim() || value;
    return `<option value="${esc(value)}"${value === current ? " selected" : ""}>${esc(label)}</option>`;
  });
  if (current && !options.some((option) => option.includes(`value="${esc(current)}"`))) {
    options.unshift(`<option value="${esc(current)}" selected>${esc(current)}</option>`);
  }
  return `<select class="form-control" data-mr-item-field="work_package" ${editable ? "" : "disabled"}><option value="">طبقه مصرف</option>${options.join("")}</select>`;
}
async function fetchJson(deps: MaterialRequestsUiDeps, url: string, init?: RequestInit): Promise<any> {
  const response = await deps.fetch(url, init);
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data?.ok === false) {
    throw new Error(data?.detail || data?.message || `Request failed: ${response.status}`);
  }
  return data;
}
async function ensureCatalog(key: string, moduleKey: string, deps: MaterialRequestsUiDeps): Promise<any> {
  state[key] ||= {};
  if (!state[key].catalog) {
    state[key].catalog = await fetchJson(deps, `/api/v1/material-requests/catalog?module_key=${encodeURIComponent(normalize(moduleKey))}`);
  }
  return state[key].catalog;
}
function currentFilters(root: HTMLElement): Record<string, string> {
  return {
    q: value(root, "[data-mr-filter='q']"),
    status_code: value(root, "[data-mr-filter='status']"),
    request_kind: value(root, "[data-mr-filter='kind']"),
    project_code: value(root, "[data-mr-filter='project']"),
    organization_contract_id: value(root, "[data-mr-filter='contract']"),
    recipient_org_id: value(root, "[data-mr-filter='recipient']"),
    approver_org_id: value(root, "[data-mr-filter='approver']"),
    date_from: value(root, "[data-mr-filter='date_from']"),
    date_to: value(root, "[data-mr-filter='date_to']"),
  };
}
function renderFilterChips(root: HTMLElement, catalog: any): void {
  const filters = currentFilters(root);
  const chips: string[] = [];
  if (filters.q) chips.push(`<span class="mr-filter-chip">جستجو: ${esc(filters.q)}</span>`);
  if (filters.status_code) chips.push(`<span class="mr-filter-chip">وضعیت: ${esc(labelFrom(catalog.statuses, filters.status_code, STATUS_LABELS))}</span>`);
  if (filters.request_kind) chips.push(`<span class="mr-filter-chip">نوع: ${esc(REQUEST_KIND_SHORT[upper(filters.request_kind)] || filters.request_kind)}</span>`);
  if (filters.project_code) chips.push(`<span class="mr-filter-chip">پروژه: ${esc(filters.project_code)}</span>`);
  if (filters.organization_contract_id) chips.push(`<span class="mr-filter-chip">قرارداد: ${esc(selectedOptionLabel(root, "[data-mr-filter='contract']") || filters.organization_contract_id)}</span>`);
  if (filters.recipient_org_id) chips.push(`<span class="mr-filter-chip">گیرنده: ${esc(selectedOptionLabel(root, "[data-mr-filter='recipient']") || filters.recipient_org_id)}</span>`);
  if (filters.approver_org_id) chips.push(`<span class="mr-filter-chip">مشاور: ${esc(selectedOptionLabel(root, "[data-mr-filter='approver']") || filters.approver_org_id)}</span>`);
  if (filters.date_from || filters.date_to) chips.push(`<span class="mr-filter-chip">تاریخ: ${esc(filters.date_from || "...")} تا ${esc(filters.date_to || "...")}</span>`);
  const host = q(root, "[data-mr-filter-chips]");
  if (host) {
    host.innerHTML = chips.length
      ? `${chips.join("")}<button type="button" class="mr-clear-filters" data-mr-action="clear-filters">پاک کردن فیلترها</button>`
      : `<span class="mr-filter-hint">فیلتر فعالی انتخاب نشده است.</span>`;
  }
}
function renderKpis(root: HTMLElement, rows: any[]): void {
  const stats = [
    ["کل", rows.length, "inventory_2"],
    ["پیش نویس", rows.filter((row) => upper(row.status_code) === "DRAFT").length, "edit_note"],
    ["ارسال شده", rows.filter((row) => upper(row.status_code) === "SUBMITTED").length, "outgoing_mail"],
    ["پاسخ داده شده", rows.filter((row) => upper(row.status_code) === "RESPONDED").length, "done_all"],
  ];
  const host = q(root, "[data-mr-kpis]");
  if (host) {
    host.innerHTML = stats.map(([label, count, icon]) => `
      <div class="mr-kpi-card">
        <span class="material-icons-round">${esc(icon)}</span>
        <div><strong>${esc(count)}</strong><small>${esc(label)}</small></div>
      </div>
    `).join("");
  }
}
function statusClass(code: unknown): string {
  return `is-${normalize(code || "unknown").replace(/_/g, "-")}`;
}
function kindClass(code: unknown): string {
  return upper(code) === "CONTRACTOR_DELIVERY_TO_WAREHOUSE" ? "is-inbound" : "is-outbound";
}
function actionMenu(row: any, moduleKey: string): string {
  const id = esc(row.id);
  const status = upper(row.status_code);
  const kind = upper(row.request_kind);
  const reviewResult = upper(row.review_result_code);
  const canContractorEdit = isContractor(moduleKey) && ["DRAFT", "RETURNED"].includes(status);
  const canConsultantReview = isConsultant(moduleKey) && status === "SUBMITTED";
  const canContractorReceipt = isContractor(moduleKey) && kind === "ISSUE_TO_CONTRACTOR" && ["RESPONDED", "RECEIPT_RETURNED"].includes(status) && reviewResult !== "REJECTED";
  const canConsultantReceiptReview = isConsultant(moduleKey) && kind === "ISSUE_TO_CONTRACTOR" && status === "RECEIPT_SUBMITTED";
  return `
    <div class="mr-row-actions" data-mr-row-menu>
      <button type="button" class="mr-icon-btn" data-mr-action="toggle-row-menu" aria-expanded="false" title="عملیات">
        <span class="material-icons-round">more_horiz</span>
      </button>
      <div class="mr-action-menu">
        <button type="button" data-mr-action="detail" data-id="${id}"><span class="material-icons-round">visibility</span>مشاهده</button>
        ${canContractorEdit ? `<button type="button" data-mr-action="edit" data-id="${id}"><span class="material-icons-round">edit</span>ویرایش</button>` : ""}
        ${canContractorEdit ? `<button type="button" data-mr-action="submit-row" data-id="${id}"><span class="material-icons-round">send</span>ارسال</button>` : ""}
        ${canConsultantReview ? `<button type="button" data-mr-action="review" data-id="${id}"><span class="material-icons-round">rate_review</span>بررسی / پاسخ</button>` : ""}
        ${canContractorReceipt ? `<button type="button" data-mr-action="receipt" data-id="${id}"><span class="material-icons-round">inventory</span>ثبت مقدار دریافتی</button>` : ""}
        ${canConsultantReceiptReview ? `<button type="button" data-mr-action="receipt-review" data-id="${id}"><span class="material-icons-round">fact_check</span>تایید دریافت</button>` : ""}
        <button type="button" data-mr-action="print" data-id="${id}"><span class="material-icons-round">print</span>چاپ</button>
      </div>
    </div>
  `;
}
function renderRows(root: HTMLElement, key: string, moduleKey: string): void {
  const rows = asArray(state[key]?.rows);
  const catalog = state[key]?.catalog || {};
  renderKpis(root, rows);
  renderFilterChips(root, catalog);
  const tbody = q(root, "[data-mr-tbody]");
  if (!tbody) return;
  if (state[key]?.loading) {
    tbody.innerHTML = `<tr><td colspan="9"><div class="mr-state-row"><span class="material-icons-round">sync</span>در حال بارگذاری درخواست‌ها...</div></td></tr>`;
    return;
  }
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="9"><div class="mr-state-row is-empty"><span class="material-icons-round">inventory_2</span><strong>درخواستی پیدا نشد</strong><small>فیلترها را تغییر بدهید یا یک درخواست جدید ثبت کنید.</small></div></td></tr>`;
    return;
  }
  tbody.innerHTML = rows.map((row) => {
    const status = upper(row.status_code);
    const kind = upper(row.request_kind);
    return `
      <tr class="mr-list-row" data-mr-row data-id="${esc(row.id)}">
        <td data-label="شماره"><strong class="mono">${esc(row.request_no)}</strong><small>${esc(row.contract_number || "")}</small></td>
        <td data-label="نوع"><span class="mr-kind-badge ${kindClass(kind)}">${esc(REQUEST_KIND_SHORT[kind] || kind)}</span></td>
        <td data-label="پروژه">${esc(row.project_code || "-")}</td>
        <td data-label="پیمانکار">${esc(row.organization_name || "-")}</td>
        <td data-label="وضعیت"><span class="mr-status-badge ${statusClass(status)}">${esc(labelFrom(catalog.statuses, status, STATUS_LABELS))}</span></td>
        <td data-label="آیتم">${esc(row.item_count || 0)}</td>
        <td data-label="تاریخ">${esc(formatDay(row.request_date))}</td>
        <td data-label="مشاور">${esc(row.approver_org_name || "-")}</td>
        <td data-label="عملیات">${actionMenu(row, moduleKey)}</td>
      </tr>
    `;
  }).join("");
}
async function loadRows(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps): Promise<void> {
  const catalog = await ensureCatalog(key, moduleKey, deps);
  state[key].loading = true;
  renderRows(root, key, moduleKey);
  const params = new URLSearchParams();
  params.set("module_key", normalize(moduleKey));
  params.set("limit", "200");
  const filters = currentFilters(root);
  Object.entries(filters).forEach(([filterKey, filterValue]) => {
    if (!filterValue || filterKey === "approver_org_id") return;
    if (filterKey === "date_from" || filterKey === "date_to") {
      const normalizedDate = toDateTime(filterValue);
      if (normalizedDate) params.set(filterKey, normalizedDate);
      return;
    }
    params.set(filterKey, filterValue);
  });
  const body = await fetchJson(deps, `/api/v1/material-requests/list?${params.toString()}`);
  let rows = asArray(body.data);
  if (filters.approver_org_id) {
    rows = rows.filter((row) => String(row?.approver_org_id || "") === String(filters.approver_org_id));
  }
  state[key].rows = rows;
  state[key].loading = false;
  renderRows(root, key, moduleKey);
  renderFilterChips(root, catalog);
}
function estimateActionMenu(row: any, moduleKey: string): string {
  const id = esc(row.id);
  const status = upper(row.status_code);
  const canContractorEdit = isContractor(moduleKey) && ["DRAFT", "RETURNED"].includes(status);
  const canConsultantReview = isConsultant(moduleKey) && status === "SUBMITTED";
  return `
    <div class="mr-row-actions" data-me-row-menu>
      <button type="button" class="mr-icon-btn" data-me-action="toggle-row-menu" aria-expanded="false" title="Ø¹Ù…Ù„ÛŒØ§Øª">
        <span class="material-icons-round">more_horiz</span>
      </button>
      <div class="mr-action-menu">
        <button type="button" data-me-action="detail" data-id="${id}"><span class="material-icons-round">visibility</span>Ù…Ø´Ø§Ù‡Ø¯Ù‡</button>
        <button type="button" data-me-action="print" data-id="${id}"><span class="material-icons-round">print</span>چاپ</button>
        ${canContractorEdit ? `<button type="button" data-me-action="edit" data-id="${id}"><span class="material-icons-round">edit</span>ÙˆÛŒØ±Ø§ÛŒØ´</button>` : ""}
        ${canContractorEdit ? `<button type="button" data-me-action="submit-row" data-id="${id}"><span class="material-icons-round">send</span>Ø§Ø±Ø³Ø§Ù„</button>` : ""}
        ${canConsultantReview ? `<button type="button" data-me-action="review" data-id="${id}"><span class="material-icons-round">rate_review</span>Ø¨Ø±Ø±Ø³ÛŒ / ØªØ§ÛŒÛŒØ¯</button>` : ""}
      </div>
    </div>
  `;
}
function renderEstimateRows(root: HTMLElement, key: string, moduleKey: string): void {
  const rows = asArray(state[key]?.estimateRows);
  const tbody = q(root, "[data-me-tbody]");
  if (!tbody) return;
  if (state[key]?.estimateLoading) {
    tbody.innerHTML = `<tr><td colspan="9"><div class="mr-state-row"><span class="material-icons-round">sync</span>Ø¯Ø± Ø­Ø§Ù„ Ø¨Ø§Ø±Ú¯Ø°Ø§Ø±ÛŒ Ø¨Ø±Ø¢ÙˆØ±Ø¯Ù‡Ø§...</div></td></tr>`;
    return;
  }
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="9"><div class="mr-state-row is-empty"><span class="material-icons-round">summarize</span><strong>Ø¨Ø±Ø¢ÙˆØ±Ø¯ÛŒ Ø«Ø¨Øª Ù†Ø´Ø¯Ù‡ Ø§Ø³Øª</strong><small>Ø¨Ø±Ø¢ÙˆØ±Ø¯ Ú©Ù„ÛŒ Ù…ØµØ§Ù„Ø­ Ø±Ø§ Ø§Ø² Ø¯Ú©Ù…Ù‡ Ø¨Ø§Ù„Ø§ Ø«Ø¨Øª Ú©Ù†ÛŒØ¯.</small></div></td></tr>`;
    return;
  }
  tbody.innerHTML = rows.map((row) => {
    const status = upper(row.status_code);
    return `
      <tr class="mr-list-row" data-me-row data-id="${esc(row.id)}">
        <td data-label="انتخاب"><input type="checkbox" data-me-select value="${esc(row.id)}" aria-label="انتخاب برآورد ${esc(row.estimate_no)}"></td>
        <td data-label="Ø´Ù…Ø§Ø±Ù‡"><strong class="mono">${esc(row.estimate_no)}</strong><small>${esc(row.contract_number || "")}</small></td>
        <td data-label="Ù¾Ø±ÙˆÚ˜Ù‡">${esc(row.project_code || "-")}</td>
        <td data-label="Ù¾ÛŒÙ…Ø§Ù†Ú©Ø§Ø±">${esc(row.organization_name || "-")}</td>
        <td data-label="ÙˆØ¶Ø¹ÛŒØª"><span class="mr-status-badge ${statusClass(status)}">${esc(ESTIMATE_STATUS_LABELS[status] || status)}</span></td>
        <td data-label="Ø¢ÛŒØªÙ…">${esc(row.item_count || 0)}</td>
        <td data-label="ØªØ§Ø±ÛŒØ®">${esc(formatDay(row.estimate_date))}</td>
        <td data-label="Ù…Ø´Ø§ÙˆØ±">${esc(row.approver_org_name || "-")}</td>
        <td data-label="Ø¹Ù…Ù„ÛŒØ§Øª">${estimateActionMenu(row, moduleKey)}</td>
      </tr>
    `;
  }).join("");
}
async function loadEstimateRows(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps): Promise<void> {
  await ensureCatalog(key, moduleKey, deps);
  state[key].estimateLoading = true;
  renderEstimateRows(root, key, moduleKey);
  const params = new URLSearchParams();
  params.set("module_key", normalize(moduleKey));
  params.set("limit", "200");
  const body = await fetchJson(deps, `/api/v1/material-estimates/list?${params.toString()}`);
  state[key].estimateRows = asArray(body.data);
  state[key].estimateLoading = false;
  renderEstimateRows(root, key, moduleKey);
}
function renderShell(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps, catalog: any): void {
  if (root.dataset.mrReady === "1") return;
  root.dataset.mrReady = "1";
  const canCreate = isContractor(moduleKey) && deps.canEdit();
  root.innerHTML = `
    <div class="mr-shell">
      <section class="mr-hero">
        <div class="mr-hero-copy">
          <span class="mr-eyebrow">گردش مصالح پیمانکار</span>
          <h3><span class="material-icons-round">inventory_2</span> مدیریت مصالح</h3>
          <p>ثبت درخواست خروج مصالح به پیمانکار یا تایید ورود مصالح پیمانکار به انبار کارفرما.</p>
        </div>
        <div class="mr-hero-actions">
          <button type="button" class="btn" data-mr-action="reload"><span class="material-icons-round">refresh</span> به روزرسانی</button>
        </div>
      </section>

      <nav class="mr-main-tabs" data-mr-main-tabs>
        <button type="button" class="mr-main-tab" data-mr-main-tab="estimates"><span class="material-icons-round">summarize</span> Ø¨Ø±Ø¢ÙˆØ±Ø¯ Ú©Ù„ÛŒ Ù…ØµØ§Ù„Ø­</button>
        <button type="button" class="mr-main-tab is-active" data-mr-main-tab="requests"><span class="material-icons-round">inventory_2</span> Ø¯Ø±Ø®ÙˆØ§Ø³Øª Ù…ØµØ§Ù„Ø­</button>
      </nav>

      <section class="mr-main-panel" data-mr-main-panel="estimates">
        <section class="mr-table-card">
          <div class="mr-table-head">
            <div><strong>Ø¨Ø±Ø¢ÙˆØ±Ø¯ Ú©Ù„ÛŒ Ù…ØµØ§Ù„Ø­</strong><small>Ù¾ÛŒÙ…Ø§Ù†Ú©Ø§Ø± Ø¨Ø±Ø¢ÙˆØ±Ø¯ Ø±Ø§ Ø«Ø¨Øª Ù…ÛŒâ€ŒÚ©Ù†Ø¯ Ùˆ Ù…Ø´Ø§ÙˆØ± Ù…Ù‚Ø¯Ø§Ø± ØªØ§ÛŒÛŒØ¯ÛŒ Ø±Ø§ Ø¨Ø±Ø±Ø³ÛŒ Ù…ÛŒâ€ŒÚ©Ù†Ø¯.</small></div>
            <div class="mr-table-actions">
              <button type="button" class="btn" data-me-action="print-selected"><span class="material-icons-round">print</span> چاپ انتخاب‌شده</button>
              ${canCreate ? `<button type="button" class="btn btn-primary" data-me-action="new"><span class="material-icons-round">add</span> Ø¨Ø±Ø¢ÙˆØ±Ø¯ Ú©Ù„ÛŒ Ù…ØµØ§Ù„Ø­</button>` : ""}
            </div>
          </div>
          <div class="mr-table-wrap">
            <table class="mr-table">
              <thead>
                <tr>
                  <th><input type="checkbox" data-me-select-all aria-label="انتخاب همه برآوردها"></th><th>Ø´Ù…Ø§Ø±Ù‡</th><th>Ù¾Ø±ÙˆÚ˜Ù‡</th><th>Ù¾ÛŒÙ…Ø§Ù†Ú©Ø§Ø±</th><th>ÙˆØ¶Ø¹ÛŒØª</th><th>Ø¢ÛŒØªÙ…</th><th>ØªØ§Ø±ÛŒØ®</th><th>Ù…Ø´Ø§ÙˆØ±</th><th>Ø¹Ù…Ù„ÛŒØ§Øª</th>
                </tr>
              </thead>
              <tbody data-me-tbody><tr><td colspan="9"><div class="mr-state-row"><span class="material-icons-round">sync</span>Ø¯Ø± Ø­Ø§Ù„ Ø¨Ø§Ø±Ú¯Ø°Ø§Ø±ÛŒ...</div></td></tr></tbody>
            </table>
          </div>
        </section>
      </section>

      <section class="mr-main-panel is-active" data-mr-main-panel="requests">
      <section class="mr-toolbar-card">
        <div class="mr-filter-toolbar">
          <label class="mr-search-field"><span class="material-icons-round">search</span><input class="form-control" data-mr-filter="q" placeholder="جستجو در شماره، توضیح، محل مصرف..."></label>
          <select class="form-control" data-mr-filter="status">
            <option value="">همه وضعیت‌ها</option>
            ${asArray(catalog.statuses).map((row) => `<option value="${esc(row.code)}">${esc(row.label || STATUS_LABELS[upper(row.code)] || row.code)}</option>`).join("")}
          </select>
          <select class="form-control" data-mr-filter="kind">
            <option value="">همه نوع‌ها</option>
            ${asArray(catalog.request_kinds).map((row) => `<option value="${esc(row.code)}">${esc(row.label || REQUEST_KIND_LABELS[upper(row.code)] || row.code)}</option>`).join("")}
          </select>
          <select class="form-control" data-mr-filter="project">${optionHtml(catalog.projects, "code", "name", "", "همه پروژه‌ها")}</select>
          <button type="button" class="btn btn-primary" data-mr-action="run"><span class="material-icons-round">manage_search</span> اجرا</button>
          <button type="button" class="btn mr-advanced-toggle" data-mr-action="toggle-advanced" aria-expanded="false"><span class="material-icons-round">tune</span> فیلترهای پیشرفته</button>
        </div>
        <div class="mr-advanced-filters" data-mr-advanced hidden>
          <select class="form-control" data-mr-filter="contract">${contractOptionHtml(catalog.contracts, "")}</select>
          <select class="form-control" data-mr-filter="recipient">${optionHtml(catalog.organizations, "id", "name", "", "گیرنده / انبار")}</select>
          <select class="form-control" data-mr-filter="approver">${optionHtml(catalog.approver_organizations, "approver_org_id", "name", "", "مشاور تاییدکننده")}</select>
          <input class="form-control" type="date" data-mr-filter="date_from" aria-label="از تاریخ">
          <input class="form-control" type="date" data-mr-filter="date_to" aria-label="تا تاریخ">
        </div>
        <div class="mr-filter-chips" data-mr-filter-chips></div>
      </section>

      <div class="mr-kpi-grid" data-mr-kpis></div>

      <section class="mr-table-card">
        <div class="mr-table-head">
          <div><strong>فهرست درخواست‌ها</strong><small>برای مشاهده جزئیات روی ردیف کلیک کنید.</small></div>
          <div>${canCreate ? `<button type="button" class="btn btn-primary" data-mr-action="new"><span class="material-icons-round">add</span> درخواست جدید مصالح</button>` : ""}</div>
        </div>
        <div class="mr-table-wrap">
          <table class="mr-table">
            <thead>
              <tr>
                <th>شماره</th><th>نوع</th><th>پروژه</th><th>پیمانکار</th><th>وضعیت</th><th>آیتم</th><th>تاریخ</th><th>مشاور</th><th>عملیات</th>
              </tr>
            </thead>
            <tbody data-mr-tbody><tr><td colspan="9"><div class="mr-state-row"><span class="material-icons-round">sync</span>در حال بارگذاری...</div></td></tr></tbody>
          </table>
        </div>
      </section>
      </section>
      <div class="mr-drawer-host" data-mr-drawer></div>
    </div>
  `;
  renderFilterChips(root, catalog);
}
function defaultRequest(moduleKey: string, deps: MaterialRequestsUiDeps): any {
  const catalog = state[keyOf(moduleKey, "material-requests")]?.catalog || {};
  const userOrgId = getUserOrgId(deps);
  const organization = asArray(catalog.organizations).find((row) => Number(row?.id || 0) === userOrgId) || asArray(catalog.organizations)[0] || {};
  const approver = asArray(catalog.approver_organizations)[0] || {};
  return {
    request_kind: "ISSUE_TO_CONTRACTOR",
    status_code: "DRAFT",
    priority: "NORMAL",
    project_code: asArray(catalog.projects)[0]?.code || "",
    discipline_code: "",
    organization_id: organization?.id || userOrgId || "",
    approver_org_id: approver?.approver_org_id || approver?.organization_id || "",
    attachment_checks: [],
    items: [{ sort_order: 0, requested_quantity: 0 }],
  };
}
function materialRowsForFilters(catalog: any, category: unknown, mainGroup: unknown): any[] {
  const categoryNeedle = normalize(category);
  const groupNeedle = normalize(mainGroup);
  return asArray(catalog.material_catalog).filter((row) => (
    (!categoryNeedle || normalize(row?.category) === categoryNeedle) &&
    (!groupNeedle || normalize(row?.main_group) === groupNeedle)
  ));
}
function materialLabel(row: any): string {
  return String(row?.label || row?.code || "").trim();
}
function materialByCode(catalog: any, code: unknown): any | null {
  const needle = upper(code);
  if (!needle) return null;
  return asArray(catalog.material_catalog).find((material) => upper(material?.code) === needle) || null;
}
function materialOptionValue(row: any): string {
  const label = materialLabel(row);
  const code = String(row?.code || "").trim();
  if (label && code && normalize(label) !== normalize(code)) return `${label} — ${code}`;
  return label || code;
}
function materialDatalistOptions(rows: any[]): string {
  return rows.map((row) => {
    const display = materialOptionValue(row);
    const code = String(row?.code || "").trim();
    if (!display) return "";
    const meta = [code, row?.category, row?.main_group, row?.unit].filter(Boolean).join(" | ");
    return `<option value="${esc(display)}" label="${esc(meta)}"></option>`;
  }).join("");
}
function materialDisplayValue(catalog: any, item: any): string {
  const code = upper(item?.material_code);
  if (!code) return "";
  const row = materialByCode(catalog, code);
  return materialLabel(row) || String(item?.material_code || "");
}
function materialComboHtml(catalog: any, item: any, editable: boolean, rowScope: string): string {
  const code = String(item?.material_code || "");
  const display = materialDisplayValue(catalog, item);
  const title = code ? [code, display].filter(Boolean).join(" - ") : "";
  const listId = `mr-material-title-list-${rowScope}`;
  const rows = materialRowsForFilters(catalog, item?.category, item?.main_group);
  return `
    <div class="mr-typeahead-control">
      <input type="hidden" data-mr-item-field="material_code" value="${esc(code)}">
      <input class="form-control" data-mr-material-title type="text" list="${esc(listId)}" value="${esc(display)}" placeholder="نام یا کد مصالح..." title="${esc(title)}" ${editable ? "" : "readonly"}>
      <datalist id="${esc(listId)}" data-mr-material-datalist>${materialDatalistOptions(rows)}</datalist>
      ${!rows.length ? `<small class="mr-inline-help">برای این رشته / گروه اصلی، مصالح فعالی در کاتالوگ پیدا نشد.</small>` : ""}
    </div>
  `;
}
function materialCategorySelectHtml(catalog: any, item: any, editable: boolean): string {
  return `<select class="form-control" data-mr-item-field="category" ${editable ? "" : "disabled"}>${simpleOptionHtml(uniqueMaterialValues(catalog, "category"), item?.category, "رشته")}</select>`;
}
function materialMainGroupSelectHtml(catalog: any, item: any, editable: boolean): string {
  const filters = item?.category ? { category: String(item.category) } : {};
  return `<select class="form-control" data-mr-item-field="main_group" ${editable ? "" : "disabled"}>${simpleOptionHtml(uniqueMaterialValues(catalog, "main_group", filters), item?.main_group, "گروه اصلی")}</select>`;
}
function renderItemRows(items: any[], catalog: any, editable: boolean, reviewable: boolean, projectCode: unknown, stateKey: string): string {
  const rows = asArray(items).length ? asArray(items) : [{}];
  return rows.map((item, index) => {
    const rowId = item?.id || "";
    const result = upper(item?.review_result_code);
    const rowScope = String(rowId || `new-${index + 1}`);
    const needById = `mr-need-by-${safeDomId(stateKey)}-${safeDomId(rowScope)}`;
    const unitValue = item?.unit || materialByCode(catalog, item?.material_code)?.unit || "";
    return `
      <tr data-mr-item-row data-item-id="${esc(rowId)}">
        <td class="mr-row-num">${index + 1}</td>
        <td>${materialCategorySelectHtml(catalog, item, editable)}</td>
        <td>${materialMainGroupSelectHtml(catalog, item, editable)}</td>
        <td class="mr-material-cell">${materialComboHtml(catalog, item, editable, rowScope)}</td>
        <td class="mr-spec-cell"><textarea class="form-control mr-spec-textarea" rows="2" data-mr-item-field="technical_specs" ${editable ? "" : "readonly"}>${esc(item?.technical_specs)}</textarea>${item?.estimate_warning?.message ? `<small class="mr-estimate-warning"><span class="material-icons-round">warning</span>${esc(item.estimate_warning.message)}</small>` : item?.estimate_reference ? `<small class="mr-estimate-reference">Ø¨Ø±Ø¢ÙˆØ±Ø¯: ${esc(item.estimate_reference.approved_estimate_quantity ?? "-")} Â· Ù…Ø§Ù†Ø¯Ù‡: ${esc(item.estimate_reference.estimated_remaining_quantity ?? "-")}</small>` : ""}</td>
        <td class="mr-unit-cell"><input class="form-control mr-unit-input" data-mr-item-field="unit" value="${esc(unitValue)}" readonly></td>
        <td class="mr-qty-cell"><input class="form-control mr-qty-input" type="number" step="0.001" data-mr-item-field="requested_quantity" value="${esc(item?.requested_quantity)}" ${editable ? "" : "readonly"}></td>
        <td class="mr-date-cell"><input id="${esc(needById)}" class="form-control" type="date" data-mr-item-field="need_by_date" value="${esc(String(item?.need_by_date || "").slice(0, 10))}" ${editable ? "" : "readonly"}></td>
        <td>${projectBlockSelectHtml(catalog, projectCode, item?.usage_block, editable)}</td>
        <td>${projectLocationSelectHtml(catalog, projectCode, item?.usage_location, editable)}</td>
        <td>${projectFloorSelectHtml(catalog, projectCode, item?.work_package, editable)}</td>
        <td>
          ${reviewable ? `
            <select class="form-control" data-mr-review-field="review_result_code">
              <option value="">نتیجه...</option>
              ${asArray(catalog.review_results).map((row) => `<option value="${esc(row.code)}"${upper(row.code) === result ? " selected" : ""}>${esc(row.label || REVIEW_LABELS[upper(row.code)] || row.code)}</option>`).join("")}
            </select>
          ` : `<span class="mr-status-badge ${statusClass(result)}">${esc(REVIEW_LABELS[result] || item?.review_result_label || "-")}</span>`}
        </td>
        <td class="mr-qty-cell"><input class="form-control mr-qty-input" type="number" step="0.001" data-mr-review-field="approved_quantity" value="${esc(item?.approved_quantity)}" ${reviewable ? "" : "readonly"}></td>
        <td class="mr-review-note-cell"><textarea class="form-control mr-review-note-textarea" rows="2" data-mr-review-field="review_note" ${reviewable ? "" : "readonly"}>${esc(item?.review_note)}</textarea></td>
        <td>${editable ? `<button type="button" class="mr-icon-btn is-danger" data-mr-action="delete-item" title="حذف ردیف"><span class="material-icons-round">delete</span></button>` : ""}</td>
      </tr>
    `;
  }).join("");
}
function defaultEstimate(moduleKey: string, deps: MaterialRequestsUiDeps): any {
  const catalog = state[keyOf(moduleKey, "material-requests")]?.catalog || {};
  const userOrgId = getUserOrgId(deps);
  const organization = asArray(catalog.organizations).find((row) => Number(row?.id || 0) === userOrgId) || asArray(catalog.organizations)[0] || {};
  const approver = asArray(catalog.approver_organizations)[0] || {};
  return {
    status_code: "DRAFT",
    priority: "NORMAL",
    project_code: asArray(catalog.projects)[0]?.code || "",
    organization_id: organization?.id || userOrgId || "",
    approver_org_id: approver?.approver_org_id || approver?.organization_id || "",
    items: [{ sort_order: 0, estimated_quantity: 0 }],
  };
}
function renderEstimateItemRows(items: any[], catalog: any, editable: boolean, reviewable: boolean, projectCode: unknown, stateKey: string): string {
  const rows = asArray(items).length ? asArray(items) : [{}];
  return rows.map((item, index) => {
    const rowId = item?.id || "";
    const rowScope = String(rowId || `estimate-new-${index + 1}`);
    const needById = `me-need-by-${safeDomId(stateKey)}-${safeDomId(rowScope)}`;
    const unitValue = item?.unit || materialByCode(catalog, item?.material_code)?.unit || "";
    return `
      <tr data-me-item-row data-mr-item-row data-item-id="${esc(rowId)}">
        <td class="mr-row-num">${index + 1}</td>
        <td>${materialCategorySelectHtml(catalog, item, editable)}</td>
        <td>${materialMainGroupSelectHtml(catalog, item, editable)}</td>
        <td class="mr-material-cell">${materialComboHtml(catalog, item, editable, rowScope)}</td>
        <td class="mr-spec-cell"><textarea class="form-control mr-spec-textarea" rows="2" data-mr-item-field="technical_specs" ${editable ? "" : "readonly"}>${esc(item?.technical_specs)}</textarea></td>
        <td class="mr-unit-cell"><input class="form-control mr-unit-input" data-mr-item-field="unit" value="${esc(unitValue)}" readonly></td>
        <td class="mr-qty-cell"><input class="form-control mr-qty-input" type="number" step="0.001" data-me-item-field="estimated_quantity" value="${esc(item?.estimated_quantity)}" ${editable ? "" : "readonly"}></td>
        <td class="mr-date-cell"><input id="${esc(needById)}" class="form-control" type="date" data-mr-item-field="need_by_date" value="${esc(String(item?.need_by_date || "").slice(0, 10))}" ${editable ? "" : "readonly"}></td>
        <td>${projectBlockSelectHtml(catalog, projectCode, item?.usage_block, editable)}</td>
        <td>${projectLocationSelectHtml(catalog, projectCode, item?.usage_location, editable)}</td>
        <td>${projectFloorSelectHtml(catalog, projectCode, item?.work_package, editable)}</td>
        <td class="mr-qty-cell"><input class="form-control mr-qty-input" type="number" step="0.001" data-me-review-field="approved_quantity" value="${esc(item?.approved_quantity ?? item?.estimated_quantity ?? "")}" ${reviewable ? "" : "readonly"}></td>
        <td class="mr-review-note-cell"><textarea class="form-control mr-review-note-textarea" rows="2" data-me-review-field="review_note" ${reviewable ? "" : "readonly"}>${esc(item?.review_note)}</textarea></td>
        <td>${editable ? `<button type="button" class="mr-icon-btn is-danger" data-me-action="delete-item" title="Ø­Ø°Ù Ø±Ø¯ÛŒÙ"><span class="material-icons-round">delete</span></button>` : ""}</td>
      </tr>
    `;
  }).join("");
}
function estimateDrawerActions(mode: string, moduleKey: string, status: string, editable: boolean, reviewable: boolean, hasId: boolean): string {
  const normalizedMode = normalize(mode) || "detail";
  const canContractorEdit = hasId && normalizedMode === "detail" && isContractor(moduleKey) && ["DRAFT", "RETURNED"].includes(status);
  const canConsultantReview = hasId && normalizedMode === "detail" && isConsultant(moduleKey) && status === "SUBMITTED";
  if (normalizedMode === "detail") {
    return `
      ${hasId ? `<button type="button" class="btn" data-me-action="print"><span class="material-icons-round">print</span> چاپ</button>` : ""}
      ${canContractorEdit ? `<button type="button" class="btn btn-primary" data-me-action="edit"><span class="material-icons-round">edit</span> ÙˆÛŒØ±Ø§ÛŒØ´</button>` : ""}
      ${canConsultantReview ? `<button type="button" class="btn btn-primary" data-me-action="review"><span class="material-icons-round">rate_review</span> Ø¨Ø±Ø±Ø³ÛŒ / ØªØ§ÛŒÛŒØ¯</button>` : ""}
    `;
  }
  return `
    ${hasId ? `<button type="button" class="btn" data-me-action="print"><span class="material-icons-round">print</span> چاپ</button>` : ""}
    ${editable ? `<button type="button" class="btn btn-primary" data-me-action="save"><span class="material-icons-round">save</span> Ø°Ø®ÛŒØ±Ù‡</button>` : ""}
    ${editable ? `<button type="button" class="btn btn-primary" data-me-action="submit"><span class="material-icons-round">send</span> Ø§Ø±Ø³Ø§Ù„</button>` : ""}
    ${reviewable ? `<button type="button" class="btn" data-me-action="return"><span class="material-icons-round">reply</span> Ø¨Ø±Ú¯Ø´Øª</button>` : ""}
    ${reviewable ? `<button type="button" class="btn btn-primary" data-me-action="approve"><span class="material-icons-round">verified</span> ØªØ§ÛŒÛŒØ¯</button>` : ""}
  `;
}
function renderEstimateReadonly(catalog: any, data: any): string {
  const rows = asArray(data?.items);
  return `
    <div class="mr-detail-view" data-me-readonly-detail>
      <section class="mr-detail-summary">
        <div>
          <span class="mr-kind-badge">Ø¨Ø±Ø¢ÙˆØ±Ø¯ Ú©Ù„ÛŒ Ù…ØµØ§Ù„Ø­</span>
          <h4>${esc(data?.estimate_no || "Ø¨Ø±Ø¢ÙˆØ±Ø¯ Ú©Ù„ÛŒ")}</h4>
          <p>${esc(ESTIMATE_STATUS_LABELS[upper(data?.status_code)] || data?.status_code || "-")} Â· ${esc(data?.project_code || "-")}</p>
        </div>
        <div class="mr-detail-summary-meta">
          <span><b>${esc(data?.organization_name || "-")}</b> Ù¾ÛŒÙ…Ø§Ù†Ú©Ø§Ø±</span>
          <span><b>${esc(formatDay(data?.estimate_date))}</b> ØªØ§Ø±ÛŒØ®</span>
          <span><b>${esc(rows.length)}</b> Ø¢ÛŒØªÙ…</span>
        </div>
      </section>
      ${detailNoteHtml("ØªÙˆØ¶ÛŒØ­Ø§Øª Ù¾ÛŒÙ…Ø§Ù†Ú©Ø§Ø±", data?.contractor_note)}
      ${detailNoteHtml("ØªÙˆØ¶ÛŒØ­Ø§Øª Ù…Ø´Ø§ÙˆØ±", data?.reviewer_note)}
      <section class="mr-form-section is-wide">
        <div class="mr-section-head"><strong>Ø¢ÛŒØªÙ…â€ŒÙ‡Ø§ÛŒ Ø¨Ø±Ø¢ÙˆØ±Ø¯</strong></div>
        <div class="mr-detail-items">
          <table>
            <thead><tr><th>#</th><th>Ø±Ø´ØªÙ‡</th><th>Ú¯Ø±ÙˆÙ‡ Ø§ØµÙ„ÛŒ</th><th>Ù…ØµØ§Ù„Ø­</th><th>Ù…Ø´Ø®ØµØ§Øª</th><th>ÙˆØ§Ø­Ø¯</th><th>Ù…Ù‚Ø¯Ø§Ø± Ø¨Ø±Ø¢ÙˆØ±Ø¯ÛŒ</th><th>Ù…Ù‚Ø¯Ø§Ø± ØªØ§ÛŒÛŒØ¯ÛŒ</th><th>Ù…Ø­Ù„ Ù…ØµØ±Ù</th><th>Ù†Ø¸Ø±</th></tr></thead>
            <tbody>
              ${rows.map((item, index) => `
                <tr>
                  <td class="mr-row-num">${index + 1}</td>
                  <td>${esc(displayValue(item?.category))}</td>
                  <td>${esc(displayValue(item?.main_group))}</td>
                  <td><strong>${esc(detailMaterialLabel(catalog, item))}</strong><small>${esc(displayValue(item?.material_code, ""))}</small></td>
                  <td>${esc(displayValue(item?.technical_specs))}</td>
                  <td>${esc(displayValue(item?.unit))}</td>
                  <td>${esc(displayValue(item?.estimated_quantity))}</td>
                  <td>${esc(displayValue(item?.approved_quantity))}</td>
                  <td>${esc([item?.usage_block, item?.usage_location, item?.work_package].map((part) => displayValue(part, "")).filter(Boolean).join(" / ") || "-")}</td>
                  <td>${esc(displayValue(item?.review_note))}</td>
                </tr>
              `).join("") || `<tr><td colspan="10"><div class="mr-state-row is-empty">Ø¢ÛŒØªÙ…ÛŒ Ø«Ø¨Øª Ù†Ø´Ø¯Ù‡ Ø§Ø³Øª.</div></td></tr>`}
            </tbody>
          </table>
        </div>
      </section>
      <section class="mr-form-section is-wide">
        <div class="mr-section-head"><strong>Ú¯Ø±Ø¯Ø´ Ùˆ Ù†Ø¸Ø±Ø§Øª</strong></div>
        <div class="mr-timeline-grid">
          <div data-me-timeline class="mr-list-state">Ø¯Ø± Ø­Ø§Ù„ Ø¨Ø§Ø±Ú¯Ø°Ø§Ø±ÛŒ Ú¯Ø±Ø¯Ø´...</div>
          <div data-me-comments class="mr-list-state">Ø¯Ø± Ø­Ø§Ù„ Ø¨Ø§Ø±Ú¯Ø°Ø§Ø±ÛŒ Ú©Ø§Ù…Ù†Øªâ€ŒÙ‡Ø§...</div>
        </div>
      </section>
    </div>
  `;
}
function renderEstimateForm(catalog: any, data: any, editable: boolean, reviewable: boolean, deps: MaterialRequestsUiDeps, key: string): string {
  const organizationId = data?.organization_id || getUserOrgId(deps) || "";
  return `
    <section class="mr-form-section is-wide">
      <div class="mr-section-head"><strong>Ù…Ø´Ø®ØµØ§Øª Ø¨Ø±Ø¢ÙˆØ±Ø¯</strong></div>
      <div class="mr-field-grid">
        <label class="mr-field">Ø§ÙˆÙ„ÙˆÛŒØª<select class="form-control" data-me-field="priority" ${editable ? "" : "disabled"}>${["LOW", "NORMAL", "HIGH", "URGENT"].map((code) => `<option value="${code}"${upper(data?.priority || "NORMAL") === code ? " selected" : ""}>${esc(PRIORITY_LABELS[code])}</option>`).join("")}</select></label>
        <label class="mr-field">Ù¾Ø±ÙˆÚ˜Ù‡<select class="form-control" data-me-field="project_code" ${editable ? "" : "disabled"}>${optionHtml(catalog.projects, "code", "name", data?.project_code)}</select></label>
        <label class="mr-field">Ù¾ÛŒÙ…Ø§Ù†Ú©Ø§Ø±<select class="form-control" data-me-field="organization_id" ${editable ? "" : "disabled"}>${optionHtml(catalog.organizations, "id", "name", organizationId)}</select></label>
        <label class="mr-field">Ù‚Ø±Ø§Ø±Ø¯Ø§Ø¯<select class="form-control" data-me-field="organization_contract_id" ${editable ? "" : "disabled"}>${contractOptionHtml(catalog.contracts, data?.organization_contract_id, organizationId)}</select></label>
        <label class="mr-field">Ù…Ø´Ø§ÙˆØ± ØªØ§ÛŒÛŒØ¯Ú©Ù†Ù†Ø¯Ù‡<select class="form-control" data-me-field="approver_org_id" ${editable ? "" : "disabled"}>${optionHtml(catalog.approver_organizations, "approver_org_id", "name", data?.approver_org_id, "Ù…Ø³ÛŒØ± ØªØ§ÛŒÛŒØ¯...")}</select></label>
      </div>
    </section>
    <section class="mr-form-section is-wide">
      <div class="mr-section-head"><strong>ØªÙˆØ¶ÛŒØ­Ø§Øª Ù¾ÛŒÙ…Ø§Ù†Ú©Ø§Ø±</strong></div>
      <textarea class="form-control" rows="3" data-me-field="contractor_note" ${editable ? "" : "readonly"}>${esc(data?.contractor_note)}</textarea>
    </section>
    <section class="mr-form-section is-wide">
      <div class="mr-section-head"><strong>Ø¢ÛŒØªÙ…â€ŒÙ‡Ø§ÛŒ Ø¨Ø±Ø¢ÙˆØ±Ø¯</strong>${editable ? `<button type="button" class="btn" data-me-action="add-item"><span class="material-icons-round">add</span> Ø§ÙØ²ÙˆØ¯Ù† Ø±Ø¯ÛŒÙ</button>` : ""}</div>
      <div class="mr-items-scroll">
        <table class="mr-items-table">
          <thead><tr><th>#</th><th>Ø±Ø´ØªÙ‡</th><th>Ú¯Ø±ÙˆÙ‡ Ø§ØµÙ„ÛŒ</th><th>Ù…ØµØ§Ù„Ø­</th><th>Ù…Ø´Ø®ØµØ§Øª</th><th>ÙˆØ§Ø­Ø¯</th><th>Ù…Ù‚Ø¯Ø§Ø± Ø¨Ø±Ø¢ÙˆØ±Ø¯ÛŒ</th><th>ØªØ§Ø±ÛŒØ® Ù†ÛŒØ§Ø²</th><th>Ø¨Ù„ÙˆÚ©</th><th>Ù…Ø­Ù„</th><th>Ø·Ø¨Ù‚Ù‡</th><th>Ù…Ù‚Ø¯Ø§Ø± ØªØ§ÛŒÛŒØ¯ÛŒ</th><th>Ù†Ø¸Ø± Ù…Ø´Ø§ÙˆØ±</th><th></th></tr></thead>
          <tbody data-me-items>${renderEstimateItemRows(data?.items, catalog, editable, reviewable, data?.project_code, key)}</tbody>
        </table>
      </div>
    </section>
    ${reviewable ? `<section class="mr-form-section is-wide"><div class="mr-section-head"><strong>ØªÙˆØ¶ÛŒØ­Ø§Øª Ù…Ø´Ø§ÙˆØ±</strong></div><textarea class="form-control" rows="3" data-me-reviewer-note>${esc(data?.reviewer_note)}</textarea><textarea class="form-control" rows="2" data-me-return-note placeholder="ÛŒØ§Ø¯Ø¯Ø§Ø´Øª Ø¨Ø±Ú¯Ø´Øª"></textarea></section>` : ""}
  `;
}
function renderEstimateDrawer(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps, mode: string, data: any): void {
  const catalog = state[key]?.catalog || {};
  const drawer = q(root, "[data-mr-drawer]");
  if (!drawer) return;
  state[key].estimateCurrent = data || {};
  state[key].estimateMode = mode;
  const drawerMode = normalize(mode) || "detail";
  const status = upper(data?.status_code || "DRAFT");
  const editable = isContractor(moduleKey) && ["new", "edit"].includes(drawerMode) && ["DRAFT", "RETURNED"].includes(status);
  const reviewable = isConsultant(moduleKey) && drawerMode === "review" && status === "SUBMITTED";
  drawer.innerHTML = `
    <aside class="mr-drawer is-open is-${esc(drawerMode)}" role="dialog" aria-modal="true" aria-label="Ø¨Ø±Ø¢ÙˆØ±Ø¯ Ú©Ù„ÛŒ Ù…ØµØ§Ù„Ø­">
      <div class="mr-drawer-backdrop" data-mr-action="close"></div>
      <section class="mr-drawer-panel">
        <header class="mr-drawer-header">
          <button type="button" class="mr-icon-btn" data-mr-action="close" title="Ø¨Ø³ØªÙ†"><span class="material-icons-round">close</span></button>
          <div class="mr-drawer-title">
            <span class="mr-kind-badge">Ø¨Ø±Ø¢ÙˆØ±Ø¯</span>
            <div><h3>${esc(data?.estimate_no || "Ø¨Ø±Ø¢ÙˆØ±Ø¯ Ú©Ù„ÛŒ Ù…ØµØ§Ù„Ø­")}</h3><p>${esc(ESTIMATE_STATUS_LABELS[status] || status)} Â· ${esc(data?.project_code || "Ø¨Ø¯ÙˆÙ† Ù¾Ø±ÙˆÚ˜Ù‡")}</p></div>
          </div>
          <div class="mr-drawer-header-actions">${estimateDrawerActions(drawerMode, moduleKey, status, editable, reviewable, Boolean(data?.id))}</div>
        </header>
        <div class="mr-drawer-body">
          ${drawerMode === "detail" ? renderEstimateReadonly(catalog, data) : renderEstimateForm(catalog, data, editable, reviewable, deps, key)}
        </div>
        <footer class="mr-drawer-footer">
          <div class="mr-footer-meta">${esc(data?.estimate_no || "Ø¨Ø±Ø¢ÙˆØ±Ø¯ Ø°Ø®ÛŒØ±Ù‡ Ù†Ø´Ø¯Ù‡")} Â· Ø¨Ø±Ø¢ÙˆØ±Ø¯ Ú©Ù„ÛŒ Ù…ØµØ§Ù„Ø­</div>
          <div class="mr-footer-actions">${estimateDrawerActions(drawerMode, moduleKey, status, editable, reviewable, Boolean(data?.id))}</div>
        </footer>
      </section>
    </aside>
  `;
  document.body.classList.add("mr-drawer-open");
  if (drawerMode !== "detail") {
    syncProjectScopedItemFields(root, key);
    ensureDrawerShamsiInputs(root, key);
  }
  if (data?.id) void loadEstimateExtras(root, key, deps, Number(data.id));
}
function drawerActions(mode: string, moduleKey: string, status: string, editable: boolean, reviewable: boolean, hasId: boolean, kind = "", reviewResult = ""): string {
  const normalizedMode = normalize(mode) || "detail";
  const canContractorEdit = hasId && normalizedMode === "detail" && isContractor(moduleKey) && ["DRAFT", "RETURNED"].includes(status);
  const canConsultantReview = hasId && normalizedMode === "detail" && isConsultant(moduleKey) && status === "SUBMITTED";
  const canContractorReceipt = hasId && normalizedMode === "detail" && isContractor(moduleKey) && upper(kind) === "ISSUE_TO_CONTRACTOR" && ["RESPONDED", "RECEIPT_RETURNED"].includes(status) && upper(reviewResult) !== "REJECTED";
  const canConsultantReceiptReview = hasId && normalizedMode === "detail" && isConsultant(moduleKey) && upper(kind) === "ISSUE_TO_CONTRACTOR" && status === "RECEIPT_SUBMITTED";
  if (normalizedMode === "detail") {
    return `
      ${hasId ? `<button type="button" class="btn" data-mr-action="print"><span class="material-icons-round">print</span> چاپ</button>` : ""}
      ${canContractorEdit ? `<button type="button" class="btn btn-primary" data-mr-action="edit"><span class="material-icons-round">edit</span> ویرایش</button>` : ""}
      ${canConsultantReview ? `<button type="button" class="btn btn-primary" data-mr-action="review"><span class="material-icons-round">rate_review</span> بررسی / پاسخ</button>` : ""}
      ${canContractorReceipt ? `<button type="button" class="btn btn-primary" data-mr-action="receipt"><span class="material-icons-round">inventory</span> ثبت مقدار دریافتی</button>` : ""}
      ${canConsultantReceiptReview ? `<button type="button" class="btn btn-primary" data-mr-action="receipt-review"><span class="material-icons-round">fact_check</span> تایید دریافت نهایی</button>` : ""}
      ${status === "RESPONDED" && !canContractorReceipt ? `<span class="mr-readonly-note"><span class="material-icons-round">lock</span> پاسخ داده شده و فقط خواندنی است</span>` : ""}
      ${status === "RECEIPT_CONFIRMED" ? `<span class="mr-readonly-note"><span class="material-icons-round">lock</span> دریافت نهایی تایید شده است</span>` : ""}
    `;
  }
  if (normalizedMode === "receipt") {
    const canEditReceipt = isContractor(moduleKey) && upper(kind) === "ISSUE_TO_CONTRACTOR" && ["RESPONDED", "RECEIPT_RETURNED"].includes(status) && upper(reviewResult) !== "REJECTED";
    return `
      ${hasId ? `<button type="button" class="btn" data-mr-action="print"><span class="material-icons-round">print</span> چاپ</button>` : ""}
      ${canEditReceipt ? `<button type="button" class="btn btn-primary" data-mr-action="receipt-save"><span class="material-icons-round">save</span> ذخیره دریافتی</button>` : ""}
      ${canEditReceipt ? `<button type="button" class="btn btn-primary" data-mr-action="receipt-submit"><span class="material-icons-round">send</span> ارسال دریافتی</button>` : ""}
      ${!canEditReceipt ? `<span class="mr-readonly-note"><span class="material-icons-round">lock</span> دریافت فقط خواندنی است</span>` : ""}
    `;
  }
  if (normalizedMode === "receipt-review") {
    const canReviewReceipt = isConsultant(moduleKey) && upper(kind) === "ISSUE_TO_CONTRACTOR" && status === "RECEIPT_SUBMITTED";
    return `
      ${hasId ? `<button type="button" class="btn" data-mr-action="print"><span class="material-icons-round">print</span> چاپ</button>` : ""}
      ${canReviewReceipt ? `<button type="button" class="btn" data-mr-action="receipt-return"><span class="material-icons-round">assignment_return</span> برگشت اصلاح دریافت</button>` : ""}
      ${canReviewReceipt ? `<button type="button" class="btn btn-primary" data-mr-action="receipt-confirm"><span class="material-icons-round">verified</span> تایید دریافت نهایی</button>` : ""}
      ${!canReviewReceipt ? `<span class="mr-readonly-note"><span class="material-icons-round">lock</span> بررسی دریافت فقط در وضعیت ارسال دریافت فعال است</span>` : ""}
    `;
  }
  return `
    ${hasId ? `<button type="button" class="btn" data-mr-action="print"><span class="material-icons-round">print</span> چاپ</button>` : ""}
    ${editable ? `<button type="button" class="btn btn-primary" data-mr-action="save"><span class="material-icons-round">save</span> ذخیره</button>` : ""}
    ${editable ? `<button type="button" class="btn btn-primary" data-mr-action="submit"><span class="material-icons-round">send</span> ارسال</button>` : ""}
    ${reviewable ? `<button type="button" class="btn" data-mr-action="return"><span class="material-icons-round">assignment_return</span> برگشت</button>` : ""}
    ${reviewable ? `<button type="button" class="btn btn-primary" data-mr-action="respond"><span class="material-icons-round">done_all</span> پاسخ نهایی</button>` : ""}
    ${status === "RESPONDED" ? `<span class="mr-readonly-note"><span class="material-icons-round">lock</span> پاسخ داده شده و فقط خواندنی است</span>` : ""}
  `;
}
function renderDrawerTabs(activeTab: string): string {
  return DRAWER_TABS.map(([code, label, icon]) => `
    <button type="button" class="mr-drawer-tab ${code === activeTab ? "is-active" : ""}" data-mr-tab="${esc(code)}">
      <span class="material-icons-round">${esc(icon)}</span>${esc(label)}
    </button>
  `).join("");
}
function renderHeaderTab(catalog: any, data: any, editable: boolean, organizationId: unknown, kind: string): string {
  return `
    <div class="mr-section-grid">
      <section class="mr-form-section is-wide">
        <div class="mr-section-head"><strong>نوع درخواست</strong><small>سناریوی خروج مصالح یا ورود به انبار را برای گردش درخواست مشخص می‌کند.</small></div>
        <div class="mr-segmented" data-mr-request-kind>
          <label class="${kind === "ISSUE_TO_CONTRACTOR" ? "is-active" : ""}">
            <input type="radio" name="mr-request-kind" value="ISSUE_TO_CONTRACTOR" ${kind === "ISSUE_TO_CONTRACTOR" ? "checked" : ""} ${editable ? "" : "disabled"} data-mr-kind-radio>
            <span class="material-icons-round">outbox</span><b>خروج مصالح</b><small>تحویل مصالح به پیمانکار</small>
          </label>
          <label class="${kind === "CONTRACTOR_DELIVERY_TO_WAREHOUSE" ? "is-active" : ""}">
            <input type="radio" name="mr-request-kind" value="CONTRACTOR_DELIVERY_TO_WAREHOUSE" ${kind === "CONTRACTOR_DELIVERY_TO_WAREHOUSE" ? "checked" : ""} ${editable ? "" : "disabled"} data-mr-kind-radio>
            <span class="material-icons-round">warehouse</span><b>ورود به انبار</b><small>مصالح پیمانکار برای تایید ورود</small>
          </label>
        </div>
        <input type="hidden" data-mr-field="request_kind" value="${esc(kind)}">
        <input type="hidden" data-mr-field="discipline_code" value="${esc(data?.discipline_code || "")}">
      </section>
      <section class="mr-form-section is-wide">
        <div class="mr-section-head"><strong>مشخصات پایه</strong></div>
        <div class="mr-field-grid">
          <label class="mr-field">اولویت<select class="form-control" data-mr-field="priority" ${editable ? "" : "disabled"}>${["LOW", "NORMAL", "HIGH", "URGENT"].map((code) => `<option value="${code}"${upper(data?.priority || "NORMAL") === code ? " selected" : ""}>${esc(PRIORITY_LABELS[code])}</option>`).join("")}</select></label>
          <label class="mr-field">پروژه<select class="form-control" data-mr-field="project_code" ${editable ? "" : "disabled"}>${optionHtml(catalog.projects, "code", "name", data?.project_code)}</select></label>
          <label class="mr-field">پیمانکار<select class="form-control" data-mr-field="organization_id" ${editable ? "" : "disabled"}>${optionHtml(catalog.organizations, "id", "name", organizationId)}</select></label>
          <label class="mr-field">قرارداد<select class="form-control" data-mr-field="organization_contract_id" ${editable ? "" : "disabled"}>${contractOptionHtml(catalog.contracts, data?.organization_contract_id, organizationId)}</select></label>
          <label class="mr-field">مشاور تاییدکننده<select class="form-control" data-mr-field="approver_org_id" ${editable ? "" : "disabled"}>${optionHtml(catalog.approver_organizations, "approver_org_id", "name", data?.approver_org_id, "مسیر تایید...")}</select></label>
        </div>
      </section>
      <section class="mr-form-section is-wide">
        <div class="mr-section-head"><strong>توضیحات پیمانکار</strong></div>
        <div class="mr-field-grid">
          <label class="mr-field is-wide">توضیحات پیمانکار<textarea class="form-control" rows="3" data-mr-field="contractor_note" ${editable ? "" : "readonly"}>${esc(data?.contractor_note)}</textarea></label>
        </div>
        ${data?.reviewer_note ? `<div class="mr-inline-note"><strong>توضیحات مشاور:</strong> ${esc(data.reviewer_note)}</div>` : ""}
      </section>
    </div>
  `;
}
function renderItemsTab(catalog: any, data: any, editable: boolean, reviewable: boolean): string {
  return `
    <section class="mr-form-section is-wide">
      <div class="mr-section-head">
        <div><strong>جدول آیتم‌ها</strong><small>ابتدا رشته، بعد گروه اصلی و سپس مصالح را از کاتالوگ تنظیمات گزارش کارگاهی انتخاب کنید.</small></div>
        ${editable ? `<button type="button" class="btn btn-sm" data-mr-action="add-item"><span class="material-icons-round">add</span> افزودن ردیف</button>` : ""}
      </div>
      <div class="mr-items-scroll">
        <table class="mr-items-table">
          <thead><tr><th>#</th><th>رشته</th><th>گروه اصلی</th><th>مصالح</th><th>مشخصات</th><th>واحد</th><th>مقدار درخواستی</th><th>تاریخ نیاز</th><th>بلوک مصرف</th><th>محل مصرف</th><th>طبقه مصرف</th><th>نتیجه</th><th>مقدار تاییدی</th><th>نظر ردیف</th><th></th></tr></thead>
          <tbody data-mr-items>${renderItemRows(data?.items, catalog, editable, reviewable, data?.project_code, String(data?.id || "draft"))}</tbody>
        </table>
      </div>
    </section>
  `;
}
function isReceiptEligible(item: any): boolean {
  return ["APPROVED", "APPROVED_AS_NOTED"].includes(upper(item?.review_result_code));
}
function receiptDeltaValue(item: any): number | null {
  const received = maybeNumber(item?.received_quantity);
  const approved = maybeNumber(item?.approved_quantity);
  if (received === null || approved === null) return null;
  const delta = received - approved;
  return Math.abs(delta) < 0.0000001 ? 0 : delta;
}
function receiptDeltaHtml(item: any): string {
  const warning = item?.receipt_warning?.message;
  const delta = item?.receipt_delta_quantity ?? receiptDeltaValue(item);
  const text = delta === null || delta === undefined ? "-" : String(delta);
  const tone = Number(delta || 0) > 0 ? "is-warning" : Number(delta || 0) < 0 ? "is-muted" : "is-ok";
  return `
    <span class="mr-receipt-delta ${tone}">${esc(text)}</span>
    ${warning ? `<small class="mr-estimate-warning"><span class="material-icons-round">warning</span>${esc(warning)}</small>` : ""}
  `;
}
function renderReceiptRows(catalog: any, data: any, editable: boolean): string {
  const rows = asArray(data?.items);
  if (!rows.length) {
    return `<tr><td colspan="10"><div class="mr-state-row is-empty"><span class="material-icons-round">inventory_2</span>آیتمی ثبت نشده است.</div></td></tr>`;
  }
  return rows.map((item, index) => {
    const eligible = isReceiptEligible(item);
    return `
      <tr data-mr-receipt-row data-item-id="${esc(item?.id || "")}" class="${eligible ? "" : "is-disabled"}">
        <td class="mr-row-num">${index + 1}</td>
        <td><strong>${esc(detailMaterialLabel(catalog, item))}</strong><small>${esc(displayValue(item?.material_code, ""))}</small></td>
        <td>${esc(displayValue(item?.technical_specs))}</td>
        <td>${esc(displayValue(item?.unit))}</td>
        <td>${esc(displayValue(item?.requested_quantity))}</td>
        <td>${esc(displayValue(item?.approved_quantity))}</td>
        <td><span class="mr-status-badge ${statusClass(item?.review_result_code)}">${esc(REVIEW_LABELS[upper(item?.review_result_code)] || item?.review_result_label || "-")}</span></td>
        <td>
          ${eligible ? `<input class="form-control mr-qty-input" type="number" step="0.001" data-mr-receipt-field="received_quantity" value="${esc(item?.received_quantity)}" ${editable ? "" : "readonly"}>` : `<span class="mr-muted">رد شده</span>`}
        </td>
        <td>${receiptDeltaHtml(item)}</td>
        <td>
          ${eligible ? `<textarea class="form-control mr-review-note-textarea" rows="2" data-mr-receipt-field="received_note" ${editable ? "" : "readonly"}>${esc(item?.received_note)}</textarea>` : `<span class="mr-muted">-</span>`}
        </td>
      </tr>
    `;
  }).join("");
}
function renderReceiptForm(catalog: any, data: any, editable: boolean, reviewMode = false): string {
  return `
    <div class="mr-section-grid mr-receipt-form" data-mr-receipt-form>
      <section class="mr-form-section is-wide">
        <div class="mr-section-head">
          <div><strong>${reviewMode ? "بررسی دریافت از انبار" : "ثبت مقدار دریافتی از انبار"}</strong><small>مقدار دریافتی واقعی می‌تواند کمتر یا بیشتر از مقدار تایید شده باشد؛ اختلاف در گزارش ثبت می‌شود.</small></div>
        </div>
        <div class="mr-items-scroll">
          <table class="mr-items-table mr-receipt-table">
            <thead><tr><th>#</th><th>مصالح</th><th>مشخصات</th><th>واحد</th><th>درخواستی</th><th>تاییدی</th><th>نتیجه</th><th>دریافتی واقعی</th><th>اختلاف</th><th>توضیح دریافتی</th></tr></thead>
            <tbody>${renderReceiptRows(catalog, data, editable)}</tbody>
          </table>
        </div>
      </section>
      <section class="mr-form-section is-wide">
        <div class="mr-section-head"><strong>توضیحات دریافت</strong></div>
        <textarea class="form-control" rows="3" data-mr-receipt-note ${editable ? "" : "readonly"}>${esc(data?.receipt_note)}</textarea>
        ${data?.receipt_review_note ? `<div class="mr-inline-note"><strong>نظر مشاور درباره دریافت:</strong> ${esc(data.receipt_review_note)}</div>` : ""}
        ${reviewMode ? `<textarea class="form-control" rows="2" data-mr-receipt-review-note placeholder="یادداشت تایید یا برگشت دریافت"></textarea>` : ""}
      </section>
    </div>
  `;
}
function displayValue(value: unknown, fallback = "-"): string {
  const text = String(value ?? "").trim();
  return text || fallback;
}
function contractSummary(data: any): string {
  return [data?.contract_number, data?.contract_subject, data?.contract_block].map(displayValue).filter((part) => part !== "-").join(" - ") || "-";
}
function detailFieldHtml(label: string, value: unknown, icon = "info"): string {
  return `
    <div class="mr-detail-field">
      <span class="material-icons-round">${esc(icon)}</span>
      <small>${esc(label)}</small>
      <strong>${esc(displayValue(value))}</strong>
    </div>
  `;
}
function detailNoteHtml(title: string, value: unknown): string {
  const text = displayValue(value, "");
  return `
    <section class="mr-form-section is-wide mr-detail-note ${text ? "" : "is-empty"}">
      <div class="mr-section-head"><strong>${esc(title)}</strong></div>
      <p>${esc(text || "موردی ثبت نشده است.")}</p>
    </section>
  `;
}
function detailMaterialLabel(catalog: any, item: any): string {
  return materialDisplayValue(catalog, item) || displayValue(item?.material_code);
}
function renderReadonlyItems(catalog: any, data: any): string {
  const rows = asArray(data?.items);
  if (!rows.length) {
    return `<div class="mr-state-row is-empty"><span class="material-icons-round">inventory_2</span>آیتمی ثبت نشده است.</div>`;
  }
  return `
    <div class="mr-detail-items">
      <table>
        <thead>
          <tr><th>#</th><th>رشته</th><th>گروه اصلی</th><th>مصالح</th><th>مشخصات</th><th>واحد</th><th>مقدار درخواستی</th><th>مقدار تاییدی</th><th>مقدار دریافتی</th><th>اختلاف</th><th>تاریخ نیاز</th><th>بلوک / محل / طبقه مصرف</th><th>نتیجه</th><th>نظر ردیف</th></tr>
        </thead>
        <tbody>
          ${rows.map((item, index) => {
            const result = upper(item?.review_result_code);
            const location = [item?.usage_block, item?.usage_location, item?.work_package].map((part) => displayValue(part, "")).filter(Boolean).join(" / ") || "-";
            return `
              <tr>
                <td class="mr-row-num">${index + 1}</td>
                <td>${esc(displayValue(item?.category))}</td>
                <td>${esc(displayValue(item?.main_group))}</td>
                <td><strong>${esc(detailMaterialLabel(catalog, item))}</strong><small>${esc(displayValue(item?.material_code, ""))}</small></td>
                <td>${esc(displayValue(item?.technical_specs))}${item?.estimate_warning?.message ? `<small class="mr-estimate-warning"><span class="material-icons-round">warning</span>${esc(item.estimate_warning.message)}</small>` : item?.estimate_reference ? `<small class="mr-estimate-reference">Ø¨Ø±Ø¢ÙˆØ±Ø¯: ${esc(item.estimate_reference.approved_estimate_quantity ?? "-")} Â· Ù…Ø§Ù†Ø¯Ù‡: ${esc(item.estimate_reference.estimated_remaining_quantity ?? "-")}</small>` : ""}</td>
                <td>${esc(displayValue(item?.unit))}</td>
                <td>${esc(displayValue(item?.requested_quantity))}</td>
                <td>${esc(displayValue(item?.approved_quantity))}</td>
                <td>${esc(displayValue(item?.received_quantity))}</td>
                <td>${receiptDeltaHtml(item)}</td>
                <td>${esc(formatDay(item?.need_by_date))}</td>
                <td>${esc(location)}</td>
                <td><span class="mr-status-badge ${statusClass(result)}">${esc(REVIEW_LABELS[result] || item?.review_result_label || "-")}</span></td>
                <td>${esc(displayValue(item?.review_note || item?.received_note))}</td>
              </tr>
            `;
          }).join("")}
        </tbody>
      </table>
    </div>
  `;
}
function renderReadonlyDetail(catalog: any, data: any, moduleKey: string): string {
  const kind = upper(data?.request_kind || "ISSUE_TO_CONTRACTOR");
  const status = upper(data?.status_code || "DRAFT");
  return `
    <div class="mr-detail-view" data-mr-readonly-detail data-module="${esc(normalize(moduleKey))}">
      <section class="mr-detail-summary">
        <div>
          <span class="mr-kind-badge ${kindClass(kind)}">${esc(REQUEST_KIND_SHORT[kind] || kind)}</span>
          <h4>${esc(data?.request_no || "درخواست مصالح")}</h4>
          <p>${esc(REQUEST_KIND_LABELS[kind] || kind)} · ${esc(labelFrom(catalog.statuses, status, STATUS_LABELS))}</p>
        </div>
        <div class="mr-detail-summary-meta">
          <span><b>${esc(displayValue(data?.project_code))}</b> پروژه</span>
          <span><b>${esc(formatDay(data?.request_date))}</b> تاریخ درخواست</span>
          <span><b>${esc(displayValue(data?.item_count || asArray(data?.items).length || 0))}</b> آیتم</span>
        </div>
      </section>

      <section class="mr-form-section is-wide">
        <div class="mr-section-head"><strong>خلاصه مشخصات</strong></div>
        <div class="mr-detail-grid">
          ${detailFieldHtml("وضعیت", labelFrom(catalog.statuses, status, STATUS_LABELS), "verified")}
          ${detailFieldHtml("اولویت", PRIORITY_LABELS[upper(data?.priority || "NORMAL")] || data?.priority, "flag")}
          ${detailFieldHtml("پروژه", data?.project_code, "business")}
          ${detailFieldHtml("پیمانکار", data?.organization_name, "engineering")}
          ${detailFieldHtml("قرارداد", contractSummary(data), "description")}
          ${detailFieldHtml("مشاور تاییدکننده", data?.approver_org_name, "how_to_reg")}
        </div>
      </section>

      ${detailNoteHtml("توضیحات پیمانکار", data?.contractor_note)}
      ${detailNoteHtml("توضیحات مشاور", data?.reviewer_note)}
      ${data?.receipt_note || data?.receipt_review_note || ["RECEIPT_SUBMITTED", "RECEIPT_RETURNED", "RECEIPT_CONFIRMED"].includes(status) ? `
        ${detailNoteHtml("توضیحات دریافت از انبار", data?.receipt_note)}
        ${detailNoteHtml("نظر مشاور درباره دریافت", data?.receipt_review_note)}
      ` : ""}

      <section class="mr-form-section is-wide">
        <div class="mr-section-head"><strong>آیتم‌ها</strong><small>نمای خواندنی بدون کنترل‌های فرم</small></div>
        ${renderReadonlyItems(catalog, data)}
      </section>

      <section class="mr-form-section is-wide">
        <div class="mr-section-head"><strong>چک لیست پیوست‌ها</strong></div>
        <div class="mr-check-grid mr-detail-checks">
          ${ATTACHMENT_CHECKS.map(([code, label]) => `<span class="${asArray(data?.attachment_checks).includes(code) ? "is-checked" : ""}"><i class="material-icons-round">${asArray(data?.attachment_checks).includes(code) ? "check_circle" : "radio_button_unchecked"}</i>${esc(label)}</span>`).join("")}
        </div>
      </section>

      <section class="mr-form-section is-wide">
        <div class="mr-section-head"><strong>پیوست‌ها</strong></div>
        <div data-mr-attachments class="mr-list-state">در حال بارگذاری فایل‌ها...</div>
      </section>

      <section class="mr-form-section is-wide">
        <div class="mr-section-head"><strong>گردش و نظرات</strong></div>
        <div class="mr-timeline-grid">
          <div data-mr-timeline class="mr-list-state">در حال بارگذاری گردش...</div>
          <div data-mr-comments class="mr-list-state">در حال بارگذاری کامنت‌ها...</div>
        </div>
      </section>
    </div>
  `;
}
function renderAttachmentsTab(data: any, editable: boolean, status: string): string {
  const uploadable = data?.id && status !== "RESPONDED";
  return `
    <section class="mr-form-section is-wide">
      <div class="mr-section-head"><strong>چک لیست پیوست‌ها</strong><small>این موارد در پیش‌نمایش چاپ هم نمایش داده می‌شوند.</small></div>
      <div class="mr-check-grid">
        ${ATTACHMENT_CHECKS.map(([code, label]) => `<label><input type="checkbox" value="${esc(code)}" data-mr-attachment-check ${asArray(data?.attachment_checks).includes(code) ? "checked" : ""} ${editable ? "" : "disabled"}> ${esc(label)}</label>`).join("")}
      </div>
    </section>
    ${data?.id ? `
      <section class="mr-form-section is-wide">
        <div class="mr-section-head"><strong>فایل‌ها</strong><small>پیوست‌ها در سطح کل درخواست نگهداری می‌شوند.</small></div>
        ${uploadable ? `
          <div class="mr-upload-bar">
            <input type="file" class="form-control" data-mr-file>
            <select class="form-control" data-mr-file-kind><option value="attachment">پیوست</option><option value="pdf">PDF</option><option value="native">Native</option></select>
            <input class="form-control" data-mr-file-note placeholder="توضیح فایل">
            <button type="button" class="btn" data-mr-action="upload"><span class="material-icons-round">upload</span> آپلود</button>
          </div>
        ` : ""}
        <div data-mr-attachments class="mr-list-state">در حال بارگذاری فایل‌ها...</div>
      </section>
    ` : `<div class="mr-state-row is-empty"><span class="material-icons-round">save</span>برای بارگذاری فایل، ابتدا درخواست را ذخیره کنید.</div>`}
  `;
}
function renderTimelineTab(data: any, reviewable: boolean, status: string): string {
  return data?.id ? `
    <section class="mr-form-section is-wide">
      <div class="mr-section-head"><strong>کامنت و گردش وضعیت</strong><small>یادداشت برگشت و پاسخ مشاور از همین بخش ثبت می‌شود.</small></div>
      ${status !== "RESPONDED" ? `
        <div class="mr-comment-bar">
          <input class="form-control" data-mr-comment-text placeholder="ثبت کامنت">
          <button type="button" class="btn" data-mr-action="comment"><span class="material-icons-round">chat</span> ثبت</button>
        </div>
      ` : ""}
      ${reviewable ? `<textarea class="form-control" rows="2" data-mr-return-note placeholder="یادداشت اجباری برگشت"></textarea>` : ""}
      ${reviewable ? `<textarea class="form-control" rows="2" data-mr-reviewer-note placeholder="توضیحات پاسخ نهایی مشاور"></textarea>` : ""}
      <div class="mr-timeline-grid">
        <div data-mr-timeline class="mr-list-state">در حال بارگذاری گردش...</div>
        <div data-mr-comments class="mr-list-state">در حال بارگذاری کامنت‌ها...</div>
      </div>
    </section>
  ` : `<div class="mr-state-row is-empty"><span class="material-icons-round">save</span>برای ثبت کامنت یا مشاهده گردش، ابتدا درخواست را ذخیره کنید.</div>`;
}
function renderDrawer(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps, mode: string, data: any): void {
  const catalog = state[key]?.catalog || {};
  const drawer = q(root, "[data-mr-drawer]");
  if (!drawer) return;
  state.currentKey = key;
  state[key].current = data || {};
  state[key].drawerMode = mode;
  const drawerMode = normalize(mode) || "detail";
  state[key].activeDrawerTab = drawerMode === "review" ? (state[key].activeDrawerTab || "items") : (state[key].activeDrawerTab || "header");
  const activeTab = state[key].activeDrawerTab;
  const status = upper(data?.status_code || "DRAFT");
  const kind = upper(data?.request_kind || "ISSUE_TO_CONTRACTOR");
  const reviewResult = upper(data?.review_result_code);
  const editable = isContractor(moduleKey) && ["new", "edit"].includes(mode) && ["DRAFT", "RETURNED"].includes(status);
  const reviewable = isConsultant(moduleKey) && drawerMode === "review" && status === "SUBMITTED";
  const receiptEditable = isContractor(moduleKey) && drawerMode === "receipt" && kind === "ISSUE_TO_CONTRACTOR" && ["RESPONDED", "RECEIPT_RETURNED"].includes(status) && reviewResult !== "REJECTED";
  const receiptReviewable = isConsultant(moduleKey) && drawerMode === "receipt-review" && kind === "ISSUE_TO_CONTRACTOR" && status === "RECEIPT_SUBMITTED";
  const organizationId = data?.organization_id || getUserOrgId(deps) || "";
  drawer.innerHTML = `
    <aside class="mr-drawer is-open is-${esc(drawerMode)}" role="dialog" aria-modal="true" aria-label="فرم درخواست مصالح">
      <div class="mr-drawer-backdrop" data-mr-action="close"></div>
      <section class="mr-drawer-panel">
        <header class="mr-drawer-header">
          <button type="button" class="mr-icon-btn" data-mr-action="close" title="بستن"><span class="material-icons-round">close</span></button>
          <div class="mr-drawer-title">
            <span class="mr-kind-badge ${kindClass(kind)}">${esc(REQUEST_KIND_SHORT[kind] || kind)}</span>
            <div><h3>${esc(data?.request_no || "درخواست مصالح جدید")}</h3><p>${esc(labelFrom(catalog.statuses, status, STATUS_LABELS))} · ${esc(data?.project_code || "بدون پروژه")}</p></div>
          </div>
          <div class="mr-drawer-header-actions">${drawerActions(drawerMode, moduleKey, status, editable, reviewable, Boolean(data?.id), kind, reviewResult)}</div>
        </header>
        ${["detail", "receipt", "receipt-review"].includes(drawerMode) ? "" : `<nav class="mr-drawer-tabs">${renderDrawerTabs(activeTab)}</nav>`}
        <div class="mr-drawer-body">
          ${drawerMode === "detail" ? renderReadonlyDetail(catalog, data, moduleKey) : drawerMode === "receipt" ? renderReceiptForm(catalog, data, receiptEditable, false) : drawerMode === "receipt-review" ? renderReceiptForm(catalog, data, false, true) : `
            <div class="mr-tab-panel ${activeTab === "header" ? "is-active" : ""}" data-mr-tab-panel="header">${renderHeaderTab(catalog, data, editable, organizationId, kind)}</div>
            <div class="mr-tab-panel ${activeTab === "items" ? "is-active" : ""}" data-mr-tab-panel="items">${renderItemsTab(catalog, data, editable, reviewable)}</div>
            <div class="mr-tab-panel ${activeTab === "attachments" ? "is-active" : ""}" data-mr-tab-panel="attachments">${renderAttachmentsTab(data, editable, status)}</div>
            <div class="mr-tab-panel ${activeTab === "timeline" ? "is-active" : ""}" data-mr-tab-panel="timeline">${renderTimelineTab(data, reviewable, status)}</div>
          `}
        </div>
        <footer class="mr-drawer-footer">
          <div class="mr-footer-meta">${esc(data?.request_no || "درخواست ذخیره نشده")} · ${esc(REQUEST_KIND_LABELS[kind] || kind)}</div>
          <div class="mr-footer-actions">${drawerActions(drawerMode, moduleKey, status, editable, reviewable, Boolean(data?.id), kind, reviewResult)}</div>
        </footer>
      </section>
    </aside>
  `;
  document.body.classList.add("mr-drawer-open");
  if (!["detail", "receipt", "receipt-review"].includes(drawerMode)) {
    updateKindHints(root);
    syncProjectScopedItemFields(root, key);
    ensureDrawerShamsiInputs(root, key);
  }
  if (data?.id) void loadDetailExtras(root, key, deps, Number(data.id));
}
function closeDrawer(root: HTMLElement): void {
  const drawer = q(root, "[data-mr-drawer]");
  if (drawer) drawer.innerHTML = "";
  document.body.classList.remove("mr-drawer-open");
}
function updateKindHints(root: HTMLElement): void {
  const kind = upper(value(root, "[data-mr-field='request_kind']"));
  qa(root, "[data-mr-request-kind] label").forEach((label) => {
    const input = label.querySelector("input") as HTMLInputElement | null;
    label.classList.toggle("is-active", upper(input?.value) === kind);
  });
  const site = q(root, "[data-mr-kind-label='site']");
  const warehouse = q(root, "[data-mr-kind-label='warehouse']");
  if (site) {
    site.classList.toggle("is-required", kind === "ISSUE_TO_CONTRACTOR");
    const small = site.querySelector("small");
    if (small) small.textContent = kind === "ISSUE_TO_CONTRACTOR" ? "برای خروج مصالح الزامی است" : "اختیاری برای ورود به انبار";
  }
  if (warehouse) {
    warehouse.classList.toggle("is-required", kind === "CONTRACTOR_DELIVERY_TO_WAREHOUSE");
    const small = warehouse.querySelector("small");
    if (small) small.textContent = kind === "CONTRACTOR_DELIVERY_TO_WAREHOUSE" ? "برای ورود به انبار الزامی است" : "اختیاری";
  }
}
function collectItems(root: HTMLElement): any[] {
  return qa(root, "[data-mr-item-row]").map((row, index) => {
    const item = {
      id: maybeNumber(row.dataset.itemId),
      material_code: value(row, "[data-mr-item-field='material_code']"),
      category: value(row, "[data-mr-item-field='category']"),
      main_group: value(row, "[data-mr-item-field='main_group']"),
      technical_specs: value(row, "[data-mr-item-field='technical_specs']"),
      unit: value(row, "[data-mr-item-field='unit']"),
      requested_quantity: maybeNumber(value(row, "[data-mr-item-field='requested_quantity']")),
      need_by_date: toDateTime(value(row, "[data-mr-item-field='need_by_date']")),
      usage_block: value(row, "[data-mr-item-field='usage_block']"),
      usage_location: value(row, "[data-mr-item-field='usage_location']"),
      work_package: value(row, "[data-mr-item-field='work_package']"),
      sort_order: index,
    };
    return item;
  }).filter((item) => (
    item.material_code ||
    item.category ||
    item.main_group ||
    item.technical_specs ||
    item.unit ||
    Number(item.requested_quantity || 0) > 0 ||
    item.need_by_date ||
    item.usage_block ||
    item.usage_location ||
    item.work_package
  ));
}
function collectPayload(root: HTMLElement, deps: MaterialRequestsUiDeps): any {
  const organizationId = maybeNumber(value(root, "[data-mr-field='organization_id']")) || getUserOrgId(deps);
  return {
    request_kind: upper(value(root, "[data-mr-field='request_kind']")) || "ISSUE_TO_CONTRACTOR",
    priority: upper(value(root, "[data-mr-field='priority']")) || "NORMAL",
    project_code: value(root, "[data-mr-field='project_code']"),
    discipline_code: value(root, "[data-mr-field='discipline_code']") || null,
    organization_id: organizationId,
    organization_contract_id: maybeNumber(value(root, "[data-mr-field='organization_contract_id']")),
    approver_org_id: maybeNumber(value(root, "[data-mr-field='approver_org_id']")),
    recipient_org_id: maybeNumber(value(root, "[data-mr-field='recipient_org_id']")),
    warehouse_name: value(root, "[data-mr-field='warehouse_name']"),
    site_block: value(root, "[data-mr-field='site_block']"),
    contractor_note: value(root, "[data-mr-field='contractor_note']"),
    attachment_checks: checkedValues(root, "[data-mr-attachment-check]"),
    signatures: {},
    items: collectItems(root),
  };
}
function collectReviewItems(root: HTMLElement): any[] {
  return qa(root, "[data-mr-item-row]").map((row, index) => ({
    id: maybeNumber(row.dataset.itemId),
    sort_order: index,
    review_result_code: upper(value(row, "[data-mr-review-field='review_result_code']")),
    approved_quantity: maybeNumber(value(row, "[data-mr-review-field='approved_quantity']")),
    review_note: value(row, "[data-mr-review-field='review_note']"),
  }));
}
function collectReceiptItems(root: HTMLElement): any[] {
  return qa(root, "[data-mr-receipt-row]").map((row, index) => ({
    id: maybeNumber(row.dataset.itemId),
    sort_order: index,
    received_quantity: maybeNumber(value(row, "[data-mr-receipt-field='received_quantity']")),
    received_note: value(row, "[data-mr-receipt-field='received_note']"),
  }));
}
function collectReceiptPayload(root: HTMLElement): any {
  return {
    receipt_note: value(root, "[data-mr-receipt-note]"),
    items: collectReceiptItems(root),
  };
}
function collectEstimateItems(root: HTMLElement): any[] {
  return qa(root, "[data-me-item-row]").map((row, index) => ({
    id: maybeNumber(row.dataset.itemId),
    material_code: value(row, "[data-mr-item-field='material_code']"),
    category: value(row, "[data-mr-item-field='category']"),
    main_group: value(row, "[data-mr-item-field='main_group']"),
    technical_specs: value(row, "[data-mr-item-field='technical_specs']"),
    unit: value(row, "[data-mr-item-field='unit']"),
    estimated_quantity: maybeNumber(value(row, "[data-me-item-field='estimated_quantity']")),
    need_by_date: toDateTime(value(row, "[data-mr-item-field='need_by_date']")),
    usage_block: value(row, "[data-mr-item-field='usage_block']"),
    usage_location: value(row, "[data-mr-item-field='usage_location']"),
    work_package: value(row, "[data-mr-item-field='work_package']"),
    sort_order: index,
  })).filter((item) => (
    item.material_code ||
    item.category ||
    item.main_group ||
    item.technical_specs ||
    item.unit ||
    Number(item.estimated_quantity || 0) > 0 ||
    item.need_by_date ||
    item.usage_block ||
    item.usage_location ||
    item.work_package
  ));
}
function collectEstimatePayload(root: HTMLElement, deps: MaterialRequestsUiDeps): any {
  const organizationId = maybeNumber(value(root, "[data-me-field='organization_id']")) || getUserOrgId(deps);
  return {
    priority: upper(value(root, "[data-me-field='priority']")) || "NORMAL",
    project_code: value(root, "[data-me-field='project_code']"),
    organization_id: organizationId,
    organization_contract_id: maybeNumber(value(root, "[data-me-field='organization_contract_id']")),
    approver_org_id: maybeNumber(value(root, "[data-me-field='approver_org_id']")),
    contractor_note: value(root, "[data-me-field='contractor_note']"),
    items: collectEstimateItems(root),
  };
}
function collectEstimateReviewItems(root: HTMLElement): any[] {
  return qa(root, "[data-me-item-row]").map((row, index) => ({
    id: maybeNumber(row.dataset.itemId),
    sort_order: index,
    approved_quantity: maybeNumber(value(row, "[data-me-review-field='approved_quantity']")),
    review_note: value(row, "[data-me-review-field='review_note']"),
  }));
}
async function openEstimateDrawer(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps, mode: string, id?: number): Promise<void> {
  await ensureCatalog(key, moduleKey, deps);
  let data = defaultEstimate(moduleKey, deps);
  if (id) {
    const body = await fetchJson(deps, `/api/v1/material-estimates/${id}`);
    data = body.data || {};
  }
  renderEstimateDrawer(root, key, moduleKey, deps, mode, data);
}
async function saveEstimateCurrent(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps): Promise<any> {
  if (!validateMaterialSelections(root, key, deps)) return null;
  const current = state[key]?.estimateCurrent || {};
  const payload = collectEstimatePayload(root, deps);
  const id = Number(current?.id || 0);
  const url = id ? `/api/v1/material-estimates/${id}` : "/api/v1/material-estimates/create";
  const method = id ? "PUT" : "POST";
  const body = await fetchJson(deps, url, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  state[key].estimateCurrent = body.data || {};
  deps.showToast("Ø¨Ø±Ø¢ÙˆØ±Ø¯ Ú©Ù„ÛŒ Ù…ØµØ§Ù„Ø­ Ø°Ø®ÛŒØ±Ù‡ Ø´Ø¯.", "success");
  await loadEstimateRows(root, key, moduleKey, deps);
  renderEstimateDrawer(root, key, moduleKey, deps, "edit", state[key].estimateCurrent);
  return state[key].estimateCurrent;
}
async function submitEstimateCurrent(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps, id?: number): Promise<void> {
  let targetId = Number(id || state[key]?.estimateCurrent?.id || 0);
  if (!targetId) {
    const saved = await saveEstimateCurrent(root, key, moduleKey, deps);
    targetId = Number(saved?.id || 0);
  }
  if (!targetId) return;
  await fetchJson(deps, `/api/v1/material-estimates/${targetId}/submit`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ note: "" }),
  });
  deps.showToast("Ø¨Ø±Ø¢ÙˆØ±Ø¯ Ø¨Ø±Ø§ÛŒ Ù…Ø´Ø§ÙˆØ± Ø§Ø±Ø³Ø§Ù„ Ø´Ø¯.", "success");
  await loadEstimateRows(root, key, moduleKey, deps);
  await openEstimateDrawer(root, key, moduleKey, deps, "detail", targetId);
}
async function approveEstimateCurrent(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps): Promise<void> {
  const id = Number(state[key]?.estimateCurrent?.id || 0);
  if (!id) return;
  await fetchJson(deps, `/api/v1/material-estimates/${id}/approve`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reviewer_note: value(root, "[data-me-reviewer-note]"), items: collectEstimateReviewItems(root) }),
  });
  deps.showToast("Ø¨Ø±Ø¢ÙˆØ±Ø¯ ØªØ§ÛŒÛŒØ¯ Ø´Ø¯.", "success");
  await loadEstimateRows(root, key, moduleKey, deps);
  await openEstimateDrawer(root, key, moduleKey, deps, "detail", id);
}
async function returnEstimateCurrent(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps): Promise<void> {
  const id = Number(state[key]?.estimateCurrent?.id || 0);
  if (!id) return;
  const note = value(root, "[data-me-return-note]") || window.prompt("ÛŒØ§Ø¯Ø¯Ø§Ø´Øª Ø¨Ø±Ú¯Ø´Øª Ø±Ø§ ÙˆØ§Ø±Ø¯ Ú©Ù†ÛŒØ¯:") || "";
  if (!note.trim()) {
    deps.showToast("ÛŒØ§Ø¯Ø¯Ø§Ø´Øª Ø¨Ø±Ú¯Ø´Øª Ø§Ù„Ø²Ø§Ù…ÛŒ Ø§Ø³Øª.", "error");
    return;
  }
  await fetchJson(deps, `/api/v1/material-estimates/${id}/return`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ note }),
  });
  deps.showToast("Ø¨Ø±Ø¢ÙˆØ±Ø¯ Ø¨Ù‡ Ù¾ÛŒÙ…Ø§Ù†Ú©Ø§Ø± Ø¨Ø±Ú¯Ø´Øª Ø´Ø¯.", "success");
  await loadEstimateRows(root, key, moduleKey, deps);
  await openEstimateDrawer(root, key, moduleKey, deps, "detail", id);
}
async function openDrawer(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps, mode: string, id?: number): Promise<void> {
  await ensureCatalog(key, moduleKey, deps);
  let data = defaultRequest(moduleKey, deps);
  if (id) {
    const body = await fetchJson(deps, `/api/v1/material-requests/${id}`);
    data = body.data || {};
  }
  state[key].activeDrawerTab = normalize(mode) === "review" ? "items" : "header";
  renderDrawer(root, key, moduleKey, deps, mode, data);
}
async function saveCurrent(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps): Promise<any> {
  if (!validateMaterialSelections(root, key, deps)) return null;
  const current = state[key]?.current || {};
  const payload = collectPayload(root, deps);
  const id = Number(current?.id || 0);
  const url = id ? `/api/v1/material-requests/${id}` : "/api/v1/material-requests/create";
  const method = id ? "PUT" : "POST";
  const body = await fetchJson(deps, url, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  state[key].current = body.data || {};
  deps.showToast("درخواست مصالح ذخیره شد.", "success");
  await loadRows(root, key, moduleKey, deps);
  renderDrawer(root, key, moduleKey, deps, "edit", state[key].current);
  return state[key].current;
}
async function submitCurrent(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps, id?: number): Promise<void> {
  let targetId = Number(id || state[key]?.current?.id || 0);
  if (!targetId) {
    const saved = await saveCurrent(root, key, moduleKey, deps);
    targetId = Number(saved?.id || 0);
  }
  if (!targetId) return;
  await fetchJson(deps, `/api/v1/material-requests/${targetId}/submit`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ note: "" }),
  });
  deps.showToast("درخواست برای مشاور ارسال شد.", "success");
  await loadRows(root, key, moduleKey, deps);
  await openDrawer(root, key, moduleKey, deps, "detail", targetId);
}
async function respondCurrent(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps): Promise<void> {
  const id = Number(state[key]?.current?.id || 0);
  if (!id) return;
  const reviewerNote = value(root, "[data-mr-reviewer-note]");
  await fetchJson(deps, `/api/v1/material-requests/${id}/respond`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reviewer_note: reviewerNote, items: collectReviewItems(root) }),
  });
  deps.showToast("پاسخ مشاور ثبت شد.", "success");
  await loadRows(root, key, moduleKey, deps);
  await openDrawer(root, key, moduleKey, deps, "detail", id);
}
async function returnCurrent(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps): Promise<void> {
  const id = Number(state[key]?.current?.id || 0);
  if (!id) return;
  const note = value(root, "[data-mr-return-note]") || window.prompt("یادداشت برگشت را وارد کنید:") || "";
  if (!note.trim()) {
    deps.showToast("یادداشت برگشت الزامی است.", "error");
    return;
  }
  await fetchJson(deps, `/api/v1/material-requests/${id}/return`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ note }),
  });
  deps.showToast("درخواست به پیمانکار برگشت شد.", "success");
  await loadRows(root, key, moduleKey, deps);
  await openDrawer(root, key, moduleKey, deps, "detail", id);
}
async function saveReceiptCurrent(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps): Promise<any> {
  const id = Number(state[key]?.current?.id || 0);
  if (!id) return null;
  const body = await fetchJson(deps, `/api/v1/material-requests/${id}/receipt/save`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(collectReceiptPayload(root)),
  });
  state[key].current = body.data || {};
  deps.showToast("مقدارهای دریافتی ذخیره شد.", "success");
  await loadRows(root, key, moduleKey, deps);
  renderDrawer(root, key, moduleKey, deps, "receipt", state[key].current);
  return state[key].current;
}
async function submitReceiptCurrent(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps): Promise<void> {
  const id = Number(state[key]?.current?.id || 0);
  if (!id) return;
  await fetchJson(deps, `/api/v1/material-requests/${id}/receipt/submit`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(collectReceiptPayload(root)),
  });
  deps.showToast("دریافت مصالح برای تایید نهایی ارسال شد.", "success");
  await loadRows(root, key, moduleKey, deps);
  await openDrawer(root, key, moduleKey, deps, "detail", id);
}
async function returnReceiptCurrent(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps): Promise<void> {
  const id = Number(state[key]?.current?.id || 0);
  if (!id) return;
  const note = value(root, "[data-mr-receipt-review-note]") || window.prompt("یادداشت برگشت اصلاح دریافت را وارد کنید:") || "";
  if (!note.trim()) {
    deps.showToast("یادداشت برگشت اصلاح دریافت الزامی است.", "error");
    return;
  }
  await fetchJson(deps, `/api/v1/material-requests/${id}/receipt/return`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ note }),
  });
  deps.showToast("دریافت برای اصلاح به پیمانکار برگشت شد.", "success");
  await loadRows(root, key, moduleKey, deps);
  await openDrawer(root, key, moduleKey, deps, "detail", id);
}
async function confirmReceiptCurrent(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps): Promise<void> {
  const id = Number(state[key]?.current?.id || 0);
  if (!id) return;
  await fetchJson(deps, `/api/v1/material-requests/${id}/receipt/confirm`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ note: value(root, "[data-mr-receipt-review-note]") }),
  });
  deps.showToast("دریافت نهایی مصالح تایید شد.", "success");
  await loadRows(root, key, moduleKey, deps);
  await openDrawer(root, key, moduleKey, deps, "detail", id);
}
async function openPrintPreview(deps: MaterialRequestsUiDeps, id: number): Promise<void> {
  if (!id) return;
  const popup = window.open("", "_blank", "width=1100,height=900");
  if (!popup) {
    deps.showToast("مرورگر اجازه باز کردن پنجره چاپ را نداد.", "error");
    return;
  }
  popup.document.open();
  popup.document.write("<!doctype html><html lang=\"fa\" dir=\"rtl\"><head><meta charset=\"utf-8\"><title>پیش‌نمایش چاپ</title></head><body style=\"font-family:Tahoma,Arial,sans-serif;padding:24px\">در حال بارگذاری پیش‌نمایش چاپ...</body></html>");
  popup.document.close();
  const response = await deps.fetch(`/api/v1/material-requests/${id}/print-preview`);
  const html = await response.text();
  if (!response.ok) {
    popup.document.open();
    popup.document.write(`<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8"><title>خطا در چاپ</title></head><body style="font-family:Tahoma,Arial,sans-serif;padding:24px"><pre style="white-space:pre-wrap">${esc(html || "خطا در بارگذاری پیش‌نمایش چاپ")}</pre></body></html>`);
    popup.document.close();
    throw new Error("پیش‌نمایش چاپ بارگذاری نشد.");
  }
  popup.document.open();
  popup.document.write(html);
  popup.document.close();
  popup.focus();
}
async function openEstimatePrintPreview(deps: MaterialRequestsUiDeps, id: number): Promise<void> {
  if (!id) return;
  const popup = window.open("", "_blank", "width=1100,height=900");
  if (!popup) {
    deps.showToast("مرورگر اجازه باز کردن پنجره چاپ را نداد.", "error");
    return;
  }
  popup.document.open();
  popup.document.write("<!doctype html><html lang=\"fa\" dir=\"rtl\"><head><meta charset=\"utf-8\"><title>پیش‌نمایش چاپ برآورد</title></head><body style=\"font-family:Tahoma,Arial,sans-serif;padding:24px\">در حال بارگذاری پیش‌نمایش چاپ برآورد...</body></html>");
  popup.document.close();
  const response = await deps.fetch(`/api/v1/material-estimates/${id}/print-preview`);
  const html = await response.text();
  if (!response.ok) {
    popup.document.open();
    popup.document.write(`<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8"><title>خطا در چاپ برآورد</title></head><body style="font-family:Tahoma,Arial,sans-serif;padding:24px"><pre style="white-space:pre-wrap">${esc(html || "خطا در بارگذاری پیش‌نمایش چاپ برآورد")}</pre></body></html>`);
    popup.document.close();
    throw new Error("پیش‌نمایش چاپ برآورد بارگذاری نشد.");
  }
  popup.document.open();
  popup.document.write(html);
  popup.document.close();
  popup.focus();
}
async function openEstimateBatchPrintPreview(deps: MaterialRequestsUiDeps, ids: number[]): Promise<void> {
  const cleanIds = Array.from(new Set(ids.map((id) => Number(id || 0)).filter((id) => id > 0)));
  if (!cleanIds.length) {
    deps.showToast("حداقل یک برآورد را برای چاپ انتخاب کنید.", "error");
    return;
  }
  const popup = window.open("", "_blank", "width=1100,height=900");
  if (!popup) {
    deps.showToast("مرورگر اجازه باز کردن پنجره چاپ را نداد.", "error");
    return;
  }
  popup.document.open();
  popup.document.write("<!doctype html><html lang=\"fa\" dir=\"rtl\"><head><meta charset=\"utf-8\"><title>چاپ گروهی برآورد مصالح</title></head><body style=\"font-family:Tahoma,Arial,sans-serif;padding:24px\">در حال بارگذاری چاپ گروهی برآوردها...</body></html>");
  popup.document.close();
  const params = new URLSearchParams();
  params.set("ids", cleanIds.join(","));
  const response = await deps.fetch(`/api/v1/material-estimates/print-preview?${params.toString()}`);
  const html = await response.text();
  if (!response.ok) {
    popup.document.open();
    popup.document.write(`<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8"><title>خطا در چاپ گروهی برآورد</title></head><body style="font-family:Tahoma,Arial,sans-serif;padding:24px"><pre style="white-space:pre-wrap">${esc(html || "خطا در بارگذاری چاپ گروهی برآورد")}</pre></body></html>`);
    popup.document.close();
    throw new Error("چاپ گروهی برآورد بارگذاری نشد.");
  }
  popup.document.open();
  popup.document.write(html);
  popup.document.close();
  popup.focus();
}
async function loadDetailExtras(root: HTMLElement, key: string, deps: MaterialRequestsUiDeps, id: number): Promise<void> {
  const [timeline, comments, attachments] = await Promise.all([
    fetchJson(deps, `/api/v1/material-requests/${id}/timeline`).catch(() => ({ data: [] })),
    fetchJson(deps, `/api/v1/material-requests/${id}/comments`).catch(() => ({ data: [] })),
    fetchJson(deps, `/api/v1/material-requests/${id}/attachments`).catch(() => ({ data: [] })),
  ]);
  const timelineHost = q(root, "[data-mr-timeline]");
  if (timelineHost) {
    timelineHost.innerHTML = asArray(timeline.data).map((row) => `
      <div class="mr-list-row-soft"><strong>${esc(labelFrom([], row.to_status, STATUS_LABELS))}</strong><span>${esc(formatDay(row.changed_at))}</span><p>${esc(row.note || "")}</p></div>
    `).join("") || `<div class="mr-list-state">گردشی ثبت نشده است.</div>`;
  }
  const commentsHost = q(root, "[data-mr-comments]");
  if (commentsHost) {
    commentsHost.innerHTML = asArray(comments.data).map((row) => `
      <div class="mr-list-row-soft"><strong>${esc(row.created_by_name || "کاربر")}</strong><span>${esc(formatDay(row.created_at))}</span><p>${esc(row.comment_text || "")}</p></div>
    `).join("") || `<div class="mr-list-state">کامنتی ثبت نشده است.</div>`;
  }
  const attachmentsHost = q(root, "[data-mr-attachments]");
  if (attachmentsHost) {
    const canDelete = normalize(state[key]?.drawerMode) !== "detail" && upper(state[key]?.current?.status_code) !== "RESPONDED";
    attachmentsHost.innerHTML = asArray(attachments.data).map((row) => `
      <div class="mr-list-row-soft">
        <strong>${esc(row.file_name)}</strong>
        <span>${esc(row.file_kind || "attachment")} · ${esc(row.size_bytes || 0)} bytes</span>
        <div class="mr-row-inline-actions">
          <a class="btn btn-sm" href="${esc(row.download_url)}" target="_blank" rel="noopener"><span class="material-icons-round">download</span></a>
          <a class="btn btn-sm" href="${esc(row.preview_url)}" target="_blank" rel="noopener"><span class="material-icons-round">visibility</span></a>
          ${canDelete ? `<button type="button" class="btn btn-sm" data-mr-action="delete-attachment" data-attachment-id="${esc(row.id)}"><span class="material-icons-round">delete</span></button>` : ""}
        </div>
      </div>
    `).join("") || `<div class="mr-list-state">فایلی بارگذاری نشده است.</div>`;
  }
}
async function loadEstimateExtras(root: HTMLElement, key: string, deps: MaterialRequestsUiDeps, id: number): Promise<void> {
  const [timeline, comments] = await Promise.all([
    fetchJson(deps, `/api/v1/material-estimates/${id}/timeline`).catch(() => ({ data: [] })),
    fetchJson(deps, `/api/v1/material-estimates/${id}/comments`).catch(() => ({ data: [] })),
  ]);
  const timelineHost = q(root, "[data-me-timeline]");
  if (timelineHost) {
    timelineHost.innerHTML = asArray(timeline.data).map((row) => `
      <div class="mr-list-row-soft"><strong>${esc(ESTIMATE_STATUS_LABELS[upper(row.to_status)] || row.to_status || "-")}</strong><span>${esc(formatDay(row.changed_at))}</span><p>${esc(row.note || "")}</p></div>
    `).join("") || `<div class="mr-list-state">Ú¯Ø±Ø¯Ø´ÛŒ Ø«Ø¨Øª Ù†Ø´Ø¯Ù‡ Ø§Ø³Øª.</div>`;
  }
  const commentsHost = q(root, "[data-me-comments]");
  if (commentsHost) {
    commentsHost.innerHTML = asArray(comments.data).map((row) => `
      <div class="mr-list-row-soft"><strong>${esc(row.created_by_name || "Ú©Ø§Ø±Ø¨Ø±")}</strong><span>${esc(formatDay(row.created_at))}</span><p>${esc(row.comment_text || "")}</p></div>
    `).join("") || `<div class="mr-list-state">Ú©Ø§Ù…Ù†ØªÛŒ Ø«Ø¨Øª Ù†Ø´Ø¯Ù‡ Ø§Ø³Øª.</div>`;
  }
}
async function uploadAttachment(root: HTMLElement, key: string, deps: MaterialRequestsUiDeps): Promise<void> {
  const id = Number(state[key]?.current?.id || 0);
  const fileInput = q(root, "[data-mr-file]") as HTMLInputElement | null;
  if (!id || !fileInput?.files?.length) {
    deps.showToast("ابتدا فایل را انتخاب کنید.", "error");
    return;
  }
  const form = new FormData();
  form.append("file", fileInput.files[0]);
  form.append("file_kind", value(root, "[data-mr-file-kind]") || "attachment");
  form.append("note", value(root, "[data-mr-file-note]"));
  await fetchJson(deps, `/api/v1/material-requests/${id}/attachments`, { method: "POST", body: form });
  deps.showToast("فایل بارگذاری شد.", "success");
  await loadDetailExtras(root, key, deps, id);
}
async function addComment(root: HTMLElement, key: string, deps: MaterialRequestsUiDeps): Promise<void> {
  const id = Number(state[key]?.current?.id || 0);
  const text = value(root, "[data-mr-comment-text]");
  if (!id || !text) return;
  await fetchJson(deps, `/api/v1/material-requests/${id}/comments`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ comment_text: text }),
  });
  const input = q(root, "[data-mr-comment-text]") as HTMLInputElement | null;
  if (input) input.value = "";
  await loadDetailExtras(root, key, deps, id);
}
async function deleteAttachment(root: HTMLElement, key: string, deps: MaterialRequestsUiDeps, attachmentId: number): Promise<void> {
  const id = Number(state[key]?.current?.id || 0);
  if (!id || !attachmentId) return;
  await fetchJson(deps, `/api/v1/material-requests/${id}/attachments?attachment_id=${attachmentId}`, { method: "DELETE" });
  deps.showToast("فایل حذف شد.", "success");
  await loadDetailExtras(root, key, deps, id);
}
function addItemRow(root: HTMLElement, key: string): void {
  const catalog = state[key]?.catalog || {};
  const tbody = q(root, "[data-mr-items]");
  if (!tbody) return;
  const currentRows = collectItems(root);
  currentRows.push({ sort_order: currentRows.length, requested_quantity: 0 });
  tbody.innerHTML = renderItemRows(currentRows, catalog, true, false, value(root, "[data-mr-field='project_code']"), key);
  ensureDrawerShamsiInputs(root, key);
}
function addEstimateItemRow(root: HTMLElement, key: string): void {
  const catalog = state[key]?.catalog || {};
  const tbody = q(root, "[data-me-items]");
  if (!tbody) return;
  const currentRows = collectEstimateItems(root);
  currentRows.push({ sort_order: currentRows.length, estimated_quantity: 0 });
  tbody.innerHTML = renderEstimateItemRows(currentRows, catalog, true, false, value(root, "[data-me-field='project_code']"), key);
  ensureDrawerShamsiInputs(root, key);
}
function materialRowsForItem(catalog: any, itemRow: HTMLElement | null): any[] {
  return materialRowsForFilters(
    catalog,
    itemRow ? value(itemRow, "[data-mr-item-field='category']") : "",
    itemRow ? value(itemRow, "[data-mr-item-field='main_group']") : "",
  );
}
function materialMatchesInput(row: any, raw: string, exactOnly = false): number {
  const target = normalize(raw);
  if (!target) return 999;
  const candidates = [
    String(row?.code || "").trim(),
    materialLabel(row),
    materialOptionValue(row),
    `${String(row?.code || "").trim()} ${materialLabel(row)}`.trim(),
    `${materialLabel(row)} ${String(row?.code || "").trim()}`.trim(),
  ].filter(Boolean);
  let rank = 999;
  candidates.forEach((candidate) => {
    const needle = normalize(candidate);
    if (!needle) return;
    if (needle === target) rank = Math.min(rank, 0);
    else if (!exactOnly && needle.startsWith(target)) rank = Math.min(rank, 1);
    else if (!exactOnly && needle.includes(target)) rank = Math.min(rank, 2);
  });
  return rank;
}
function materialMatchForInput(root: HTMLElement, key: string, input: HTMLInputElement, exactOnly = false): any | null {
  const itemRow = input.closest("[data-mr-item-row]") as HTMLElement | null;
  const catalog = state[key]?.catalog || {};
  return materialRowsForItem(catalog, itemRow)
    .map((row) => ({ row, rank: materialMatchesInput(row, input.value, exactOnly) }))
    .filter((item) => item.rank < 999)
    .sort((a, b) => a.rank - b.rank)[0]?.row || null;
}
function clearItemMaterialFields(row: HTMLElement): void {
  const selectors = [
    "[data-mr-item-field='material_code']",
    "[data-mr-item-field='unit']",
  ];
  selectors.forEach((selector) => {
    const el = q(row, selector) as HTMLInputElement | null;
    if (el) el.value = "";
  });
  const titleInput = q(row, "[data-mr-material-title]") as HTMLInputElement | null;
  if (titleInput) {
    titleInput.value = "";
    titleInput.title = "";
  }
}
function itemRowHasMeaningfulInput(row: HTMLElement): boolean {
  const selectors = [
    "[data-mr-item-field='material_code']",
    "[data-mr-material-title]",
    "[data-mr-item-field='category']",
    "[data-mr-item-field='main_group']",
    "[data-mr-item-field='technical_specs']",
    "[data-mr-item-field='unit']",
    "[data-mr-item-field='need_by_date']",
    "[data-mr-item-field='usage_block']",
    "[data-mr-item-field='usage_location']",
    "[data-mr-item-field='work_package']",
  ];
  return selectors.some((selector) => Boolean(value(row, selector))) || Number(value(row, "[data-mr-item-field='requested_quantity']") || 0) > 0;
}
function applyMaterialTypeaheadValue(root: HTMLElement, key: string, input: HTMLInputElement, commit = false, deps?: MaterialRequestsUiDeps): boolean {
  const row = input.closest("[data-mr-item-row]") as HTMLElement | null;
  if (!row) return true;
  if (!String(input.value || "").trim()) {
    clearItemMaterialFields(row);
    input.classList.remove("is-invalid");
    return true;
  }
  const material = materialMatchForInput(root, key, input, !commit);
  if (!material) {
    const hidden = q(row, "[data-mr-item-field='material_code']") as HTMLInputElement | null;
    if (!commit) {
      if (hidden) hidden.value = "";
      input.title = "";
      return false;
    }
    clearItemMaterialFields(row);
    input.classList.add("is-invalid");
    input.title = "مقدار باید از کاتالوگ انتخاب شود.";
    deps?.showToast("مصالح باید از لیست کاتالوگ و مطابق رشته/گروه اصلی انتخاب شود.", "error");
    return false;
  }
  input.classList.remove("is-invalid");
  updateMaterialFromCatalog(root, key, input, material);
  return true;
}
function validateMaterialSelections(root: HTMLElement, key: string, deps: MaterialRequestsUiDeps): boolean {
  const invalidRows = qa(root, "[data-mr-item-row]").filter((row) => {
    if (!itemRowHasMeaningfulInput(row)) return false;
    const input = q(row, "[data-mr-material-title]") as HTMLInputElement | null;
    return !input || !String(input.value || "").trim() || !applyMaterialTypeaheadValue(root, key, input, true);
  });
  invalidRows.forEach((row) => {
    const input = q(row, "[data-mr-material-title]") as HTMLInputElement | null;
    input?.classList.add("is-invalid");
  });
  if (invalidRows.length) {
    deps.showToast("برای هر ردیف، مصالح را از کاتالوگ فعال و مطابق رشته/گروه اصلی انتخاب کنید.", "error");
    return false;
  }
  return true;
}
function syncItemUnitFromCatalog(catalog: any, row: HTMLElement, selectedMaterial?: any): void {
  const unitInput = q(row, "[data-mr-item-field='unit']") as HTMLInputElement | null;
  if (!unitInput) return;
  const code = value(row, "[data-mr-item-field='material_code']");
  const material = selectedMaterial || materialByCode(catalog, code);
  unitInput.value = String(material?.unit || "");
}
function syncMaterialTitleDatalist(root: HTMLElement, key: string, row: HTMLElement): void {
  const catalog = state[key]?.catalog || {};
  const titleInput = q(row, "[data-mr-material-title]") as HTMLInputElement | null;
  const listId = String(titleInput?.getAttribute("list") || "");
  const datalist = listId ? document.getElementById(listId) : null;
  if (datalist instanceof HTMLDataListElement) {
    datalist.innerHTML = materialDatalistOptions(materialRowsForItem(catalog, row));
  }
  syncItemUnitFromCatalog(catalog, row);
}
function ensureDrawerShamsiInputs(root: HTMLElement, key: string): void {
  const ids = qa(root, "[data-mr-item-field='need_by_date']")
    .map((el) => String((el as HTMLInputElement | null)?.id || "").trim())
    .filter(Boolean);
  if (!ids.length) return;
  state[key].shamsiRegistry = initShamsiDateInputs(ids);
  state[key].shamsiRegistry?.syncAll?.();
}
function syncProjectScopedItemFields(root: HTMLElement, key: string): void {
  const catalog = state[key]?.catalog || {};
  const projectCode = value(root, "[data-mr-field='project_code']");
  qa(root, "[data-mr-item-row]").forEach((row) => {
    const blockSelect = q(row, "[data-mr-item-field='usage_block']") as HTMLSelectElement | null;
    if (blockSelect) {
      const current = blockSelect.value;
      blockSelect.innerHTML = projectBlockSelectHtml(catalog, projectCode, current, !blockSelect.disabled)
        .replace(/^<select[^>]*>/, "")
        .replace(/<\/select>$/, "");
      if (current && !Array.from(blockSelect.options).some((option) => option.value === current)) blockSelect.value = "";
    }
    const locationSelect = q(row, "[data-mr-item-field='usage_location']") as HTMLSelectElement | null;
    if (locationSelect) {
      const current = locationSelect.value;
      locationSelect.innerHTML = projectLocationSelectHtml(catalog, projectCode, current, !locationSelect.disabled)
        .replace(/^<select[^>]*>/, "")
        .replace(/<\/select>$/, "");
      if (current && !Array.from(locationSelect.options).some((option) => option.value === current)) locationSelect.value = "";
    }
    const floorSelect = q(row, "[data-mr-item-field='work_package']") as HTMLSelectElement | null;
    if (floorSelect) {
      const current = floorSelect.value;
      floorSelect.innerHTML = projectFloorSelectHtml(catalog, projectCode, current, !floorSelect.disabled)
        .replace(/^<select[^>]*>/, "")
        .replace(/<\/select>$/, "");
      if (current && !Array.from(floorSelect.options).some((option) => option.value === current)) floorSelect.value = "";
    }
  });
}
function updateItemMainGroupOptions(root: HTMLElement, key: string, row: HTMLElement): void {
  const catalog = state[key]?.catalog || {};
  const select = q(row, "[data-mr-item-field='main_group']") as HTMLSelectElement | null;
  if (!select) return;
  const current = select.value;
  const category = value(row, "[data-mr-item-field='category']");
  select.innerHTML = simpleOptionHtml(uniqueMaterialValues(catalog, "main_group", category ? { category } : {}), current, "گروه اصلی");
  if (current && !Array.from(select.options).some((option) => option.value === current)) select.value = "";
  syncMaterialTitleDatalist(root, key, row);
}
function updateMaterialFromCatalog(root: HTMLElement, key: string, input: HTMLInputElement, selectedMaterial?: any): void {
  const material = selectedMaterial || materialMatchForInput(root, key, input, false);
  if (!material) return;
  const catalog = state[key]?.catalog || {};
  const row = input.closest("[data-mr-item-row]") as HTMLElement | null;
  if (!row) return;
  const materialCode = q(row, "[data-mr-item-field='material_code']") as HTMLInputElement | null;
  if (materialCode) materialCode.value = String(material.code || "");
  input.value = materialLabel(material);
  input.title = [material.code, materialLabel(material)].filter(Boolean).join(" - ");
  const category = q(row, "[data-mr-item-field='category']") as HTMLInputElement | null;
  const mainGroup = q(row, "[data-mr-item-field='main_group']") as HTMLInputElement | null;
  syncItemUnitFromCatalog(catalog, row, material);
  if (category && material.category) category.value = String(material.category || "");
  updateItemMainGroupOptions(root, key, row);
  if (mainGroup && material.main_group) mainGroup.value = String(material.main_group || "");
  syncMaterialTitleDatalist(root, key, row);
  syncItemUnitFromCatalog(catalog, row, material);
}
function clearFilters(root: HTMLElement): void {
  qa(root, "[data-mr-filter]").forEach((el) => {
    if (el instanceof HTMLInputElement || el instanceof HTMLSelectElement) el.value = "";
  });
}
function bindRoot(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps): void {
  if (root.dataset.mrBound === "1") return;
  root.dataset.mrBound = "1";
  root.addEventListener("click", (event) => {
    const target = event.target as HTMLElement;
    const mainTab = target?.closest?.("[data-mr-main-tab]") as HTMLElement | null;
    if (mainTab) {
      event.preventDefault();
      const tab = String(mainTab.dataset.mrMainTab || "requests");
      qa(root, "[data-mr-main-tab]").forEach((node) => node.classList.toggle("is-active", node === mainTab));
      qa(root, "[data-mr-main-panel]").forEach((node) => node.classList.toggle("is-active", String(node.getAttribute("data-mr-main-panel") || "") === tab));
      return;
    }
    const row = target?.closest?.("[data-me-row]") as HTMLElement | null;
    const actionEl = target?.closest?.("[data-me-action]") as HTMLElement | null;
    const selectAll = target?.closest?.("[data-me-select-all]") as HTMLInputElement | null;
    if (selectAll) {
      qa(root, "[data-me-select]").forEach((node) => {
        if (node instanceof HTMLInputElement) node.checked = selectAll.checked;
      });
      return;
    }
    if (target?.closest?.("[data-me-select]")) return;
    if (!actionEl && row?.dataset.id) {
      void openEstimateDrawer(root, key, moduleKey, deps, "detail", Number(row.dataset.id));
      return;
    }
    if (!actionEl) return;
    const action = String(actionEl.dataset.meAction || "");
    const id = maybeNumber(actionEl.dataset.id);
    event.preventDefault();
    Promise.resolve().then(async () => {
      if (action === "toggle-row-menu") {
        const menu = actionEl.closest("[data-me-row-menu]");
        if (menu) {
          const open = !menu.classList.contains("is-open");
          qa(root, "[data-me-row-menu]").forEach((node) => node.classList.remove("is-open"));
          menu.classList.toggle("is-open", open);
          actionEl.setAttribute("aria-expanded", open ? "true" : "false");
        }
        return null;
      }
      if (action === "new") return openEstimateDrawer(root, key, moduleKey, deps, "new");
      if (action === "detail") return openEstimateDrawer(root, key, moduleKey, deps, "detail", id || undefined);
      if (action === "edit") return openEstimateDrawer(root, key, moduleKey, deps, "edit", id || Number(state[key]?.estimateCurrent?.id || 0) || undefined);
      if (action === "review") return openEstimateDrawer(root, key, moduleKey, deps, "review", id || Number(state[key]?.estimateCurrent?.id || 0) || undefined);
      if (action === "print") {
        const targetId = Number(id || state[key]?.estimateCurrent?.id || 0);
        if (targetId) return openEstimatePrintPreview(deps, targetId);
        return null;
      }
      if (action === "print-selected") {
        const ids = qa(root, "[data-me-select]")
          .filter((node) => node instanceof HTMLInputElement && node.checked)
          .map((node) => Number((node as HTMLInputElement).value || 0))
          .filter((value) => value > 0);
        return openEstimateBatchPrintPreview(deps, ids);
      }
      if (action === "save") return saveEstimateCurrent(root, key, moduleKey, deps);
      if (action === "submit") return submitEstimateCurrent(root, key, moduleKey, deps);
      if (action === "submit-row") return submitEstimateCurrent(root, key, moduleKey, deps, id || undefined);
      if (action === "approve") return approveEstimateCurrent(root, key, moduleKey, deps);
      if (action === "return") return returnEstimateCurrent(root, key, moduleKey, deps);
      if (action === "add-item") return addEstimateItemRow(root, key);
      if (action === "delete-item") {
        actionEl.closest("[data-me-item-row]")?.remove();
        return null;
      }
      return null;
    }).catch((error) => deps.showToast(error?.message || "Ø®Ø·Ø§ Ø¯Ø± Ø¹Ù…Ù„ÛŒØ§Øª Ø¨Ø±Ø¢ÙˆØ±Ø¯ Ù…ØµØ§Ù„Ø­", "error"));
  });
  root.addEventListener("click", (event) => {
    const target = event.target as HTMLElement;
    const row = target?.closest?.("[data-mr-row]") as HTMLElement | null;
    const actionEl = target?.closest?.("[data-mr-action]") as HTMLElement | null;
    if (!actionEl && row?.dataset.id) {
      void openDrawer(root, key, moduleKey, deps, "detail", Number(row.dataset.id));
      return;
    }
    if (!actionEl) return;
    const action = String(actionEl.dataset.mrAction || "");
    const id = maybeNumber(actionEl.dataset.id);
    event.preventDefault();
    Promise.resolve().then(async () => {
      if (action === "toggle-row-menu") {
        const menu = actionEl.closest("[data-mr-row-menu]");
        if (menu) {
          const open = !menu.classList.contains("is-open");
          qa(root, "[data-mr-row-menu]").forEach((node) => node.classList.remove("is-open"));
          menu.classList.toggle("is-open", open);
          actionEl.setAttribute("aria-expanded", open ? "true" : "false");
        }
        return null;
      }
      if (action === "toggle-advanced") {
        const advanced = q(root, "[data-mr-advanced]");
        const willOpen = Boolean(advanced?.hasAttribute("hidden"));
        if (advanced) advanced.toggleAttribute("hidden", !willOpen);
        actionEl.setAttribute("aria-expanded", willOpen ? "true" : "false");
        actionEl.classList.toggle("is-active", willOpen);
        return null;
      }
      if (action === "clear-filters") {
        clearFilters(root);
        return loadRows(root, key, moduleKey, deps);
      }
      if (action === "new") return openDrawer(root, key, moduleKey, deps, "new");
      if (action === "detail") return openDrawer(root, key, moduleKey, deps, "detail", id || undefined);
      if (action === "edit") return openDrawer(root, key, moduleKey, deps, "edit", id || Number(state[key]?.current?.id || 0) || undefined);
      if (action === "review") return openDrawer(root, key, moduleKey, deps, "review", id || Number(state[key]?.current?.id || 0) || undefined);
      if (action === "receipt") return openDrawer(root, key, moduleKey, deps, "receipt", id || Number(state[key]?.current?.id || 0) || undefined);
      if (action === "receipt-review") return openDrawer(root, key, moduleKey, deps, "receipt-review", id || Number(state[key]?.current?.id || 0) || undefined);
      if (action === "reload" || action === "run") {
        await loadRows(root, key, moduleKey, deps);
        await loadEstimateRows(root, key, moduleKey, deps);
        return null;
      }
      if (action === "close") return closeDrawer(root);
      if (action === "save") return saveCurrent(root, key, moduleKey, deps);
      if (action === "submit") return submitCurrent(root, key, moduleKey, deps);
      if (action === "submit-row") return submitCurrent(root, key, moduleKey, deps, id || undefined);
      if (action === "respond") return respondCurrent(root, key, moduleKey, deps);
      if (action === "return") return returnCurrent(root, key, moduleKey, deps);
      if (action === "receipt-save") return saveReceiptCurrent(root, key, moduleKey, deps);
      if (action === "receipt-submit") return submitReceiptCurrent(root, key, moduleKey, deps);
      if (action === "receipt-return") return returnReceiptCurrent(root, key, moduleKey, deps);
      if (action === "receipt-confirm") return confirmReceiptCurrent(root, key, moduleKey, deps);
      if (action === "print") {
        const targetId = Number(id || state[key]?.current?.id || 0);
        if (targetId) return openPrintPreview(deps, targetId);
        return null;
      }
      if (action === "add-item") return addItemRow(root, key);
      if (action === "delete-item") {
        actionEl.closest("[data-mr-item-row]")?.remove();
        return null;
      }
      if (action === "upload") return uploadAttachment(root, key, deps);
      if (action === "comment") return addComment(root, key, deps);
      if (action === "delete-attachment") return deleteAttachment(root, key, deps, Number(actionEl.dataset.attachmentId || 0));
      return null;
    }).catch((error) => deps.showToast(error?.message || "خطا در عملیات درخواست مصالح", "error"));
  });
  root.addEventListener("click", (event) => {
    const tabEl = (event.target as HTMLElement)?.closest?.("[data-mr-tab]") as HTMLElement | null;
    if (!tabEl) return;
    event.preventDefault();
    state[key].activeDrawerTab = tabEl.dataset.mrTab || "header";
    renderDrawer(root, key, moduleKey, deps, state[key].drawerMode || "detail", state[key].current || {});
  });
  root.addEventListener("change", (event) => {
    const target = event.target as HTMLElement;
    if (target?.matches?.("[data-mr-filter]")) {
      window.clearTimeout(filterTimers[key]);
      filterTimers[key] = window.setTimeout(() => {
        loadRows(root, key, moduleKey, deps).catch((error) => deps.showToast(error?.message || "خطا در بارگذاری لیست", "error"));
      }, 200);
    }
    if (target?.matches?.("[data-mr-kind-radio]")) {
      const radio = target as HTMLInputElement;
      const hidden = q(root, "[data-mr-field='request_kind']") as HTMLInputElement | null;
      if (hidden) hidden.value = radio.value;
      updateKindHints(root);
    }
    if (target?.matches?.("[data-mr-field='organization_id']")) {
      const catalog = state[key]?.catalog || {};
      const select = q(root, "[data-mr-field='organization_contract_id']") as HTMLSelectElement | null;
      if (select) select.innerHTML = contractOptionHtml(catalog.contracts, "", value(root, "[data-mr-field='organization_id']"));
    }
    if (target?.matches?.("[data-me-field='organization_id']")) {
      const catalog = state[key]?.catalog || {};
      const select = q(root, "[data-me-field='organization_contract_id']") as HTMLSelectElement | null;
      if (select) select.innerHTML = contractOptionHtml(catalog.contracts, "", value(root, "[data-me-field='organization_id']"));
    }
    if (target?.matches?.("[data-mr-field='project_code']")) {
      syncProjectScopedItemFields(root, key);
    }
    if (target?.matches?.("[data-me-field='project_code']")) {
      syncProjectScopedItemFields(root, key);
    }
    if (target?.matches?.("[data-mr-item-field='category']")) {
      const row = target.closest("[data-mr-item-row]") as HTMLElement | null;
      if (row) updateItemMainGroupOptions(root, key, row);
    }
    if (target?.matches?.("[data-mr-item-field='category'], [data-mr-item-field='main_group']")) {
      const row = target.closest("[data-mr-item-row]") as HTMLElement | null;
      const input = row?.querySelector("[data-mr-material-title]") as HTMLInputElement | null;
      if (row) syncMaterialTitleDatalist(root, key, row);
      if (row && input?.value && !materialMatchForInput(root, key, input, true)) {
        clearItemMaterialFields(row);
        deps.showToast("با تغییر رشته/گروه، مصالح قبلی دیگر معتبر نبود و پاک شد.", "info");
      }
    }
    if (target instanceof HTMLInputElement && target.matches("[data-mr-material-title]")) {
      applyMaterialTypeaheadValue(root, key, target, true, deps);
    }
  });
  root.addEventListener("input", (event) => {
    const target = event.target as HTMLElement;
    if (target?.matches?.("[data-mr-filter='q']")) {
      window.clearTimeout(filterTimers[key]);
      filterTimers[key] = window.setTimeout(() => {
        loadRows(root, key, moduleKey, deps).catch((error) => deps.showToast(error?.message || "خطا در بارگذاری لیست", "error"));
      }, 350);
      return;
    }
    if (target instanceof HTMLInputElement && target.matches("[data-mr-material-title]")) {
      target.classList.remove("is-invalid");
      applyMaterialTypeaheadValue(root, key, target, false, deps);
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && q(root, ".mr-drawer.is-open")) closeDrawer(root);
  });
  document.addEventListener("click", (event) => {
    if (!(event.target as HTMLElement)?.closest?.("[data-mr-row-menu]")) qa(root, "[data-mr-row-menu]").forEach((node) => node.classList.remove("is-open"));
  });
}
async function mount(moduleKey: string, tabKey: string, deps: MaterialRequestsUiDeps): Promise<boolean> {
  const root = rootFor(moduleKey, tabKey || "material-requests");
  if (!root) return false;
  const key = keyOf(moduleKey, tabKey || "material-requests");
  state[key] ||= {};
  const catalog = await ensureCatalog(key, moduleKey, deps);
  renderShell(root, key, moduleKey, deps, catalog);
  bindRoot(root, key, moduleKey, deps);
  await Promise.all([
    loadRows(root, key, moduleKey, deps),
    loadEstimateRows(root, key, moduleKey, deps),
  ]);
  return true;
}

export function createMaterialRequestsUiBridge(): MaterialRequestsUiBridge {
  return {
    async onTabOpened(moduleKey: string, tabKey: string, deps: MaterialRequestsUiDeps): Promise<boolean> {
      return mount(moduleKey, tabKey || "material-requests", deps);
    },
    async initModule(moduleKey: string, deps: MaterialRequestsUiDeps): Promise<boolean> {
      const roots = Array.from(document.querySelectorAll(`.material-requests-root[data-module="${normalize(moduleKey)}"]`)) as HTMLElement[];
      const results = await Promise.all(roots.map((root) => mount(moduleKey, root.dataset.tab || "material-requests", deps)));
      return results.some(Boolean);
    },
  };
}
