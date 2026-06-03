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
    const value = String(row?.code || "");
    const label = String(row?.label || row?.code || "").trim() || value;
    return `<option value="${esc(value)}"${value === current ? " selected" : ""}>${esc(label)}</option>`;
  });
  if (current && !options.some((option) => option.includes(`value="${esc(current)}"`))) {
    options.unshift(`<option value="${esc(current)}" selected>${esc(current)}</option>`);
  }
  return `<select class="form-control" data-mr-item-field="usage_location" ${editable ? "" : "disabled"}><option value="">بلوک مصرف</option>${options.join("")}</select>`;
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
  const canContractorEdit = isContractor(moduleKey) && ["DRAFT", "RETURNED"].includes(status);
  return `
    <div class="mr-row-actions" data-mr-row-menu>
      <button type="button" class="mr-icon-btn" data-mr-action="toggle-row-menu" aria-expanded="false" title="عملیات">
        <span class="material-icons-round">more_horiz</span>
      </button>
      <div class="mr-action-menu">
        <button type="button" data-mr-action="detail" data-id="${id}"><span class="material-icons-round">visibility</span>مشاهده</button>
        ${canContractorEdit ? `<button type="button" data-mr-action="edit" data-id="${id}"><span class="material-icons-round">edit</span>ویرایش</button>` : ""}
        ${canContractorEdit ? `<button type="button" data-mr-action="submit-row" data-id="${id}"><span class="material-icons-round">send</span>ارسال</button>` : ""}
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
function renderShell(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps, catalog: any): void {
  if (root.dataset.mrReady === "1") return;
  root.dataset.mrReady = "1";
  const canCreate = isContractor(moduleKey) && deps.canEdit();
  root.innerHTML = `
    <div class="mr-shell">
      <section class="mr-hero">
        <div class="mr-hero-copy">
          <span class="mr-eyebrow">گردش مصالح پیمانکار</span>
          <h3><span class="material-icons-round">inventory_2</span> درخواست مصالح</h3>
          <p>ثبت درخواست خروج مصالح به پیمانکار یا تایید ورود مصالح پیمانکار به انبار کارفرما.</p>
        </div>
        <div class="mr-hero-actions">
          ${canCreate ? `<button type="button" class="btn btn-primary" data-mr-action="new"><span class="material-icons-round">add</span> درخواست جدید</button>` : ""}
          <button type="button" class="btn" data-mr-action="reload"><span class="material-icons-round">refresh</span> به روزرسانی</button>
        </div>
      </section>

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
  const row = asArray(catalog.material_catalog).find((material) => upper(material?.code) === code);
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
    return `
      <tr data-mr-item-row data-item-id="${esc(rowId)}">
        <td class="mr-row-num">${index + 1}</td>
        <td>${materialCategorySelectHtml(catalog, item, editable)}</td>
        <td>${materialMainGroupSelectHtml(catalog, item, editable)}</td>
        <td class="mr-material-cell">${materialComboHtml(catalog, item, editable, rowScope)}</td>
        <td class="mr-spec-cell"><textarea class="form-control mr-spec-textarea" rows="2" data-mr-item-field="technical_specs" ${editable ? "" : "readonly"}>${esc(item?.technical_specs)}</textarea></td>
        <td><input class="form-control" data-mr-item-field="unit" value="${esc(item?.unit)}" readonly></td>
        <td class="mr-qty-cell"><input class="form-control mr-qty-input" type="number" step="0.001" data-mr-item-field="requested_quantity" value="${esc(item?.requested_quantity)}" ${editable ? "" : "readonly"}></td>
        <td class="mr-date-cell"><input id="${esc(needById)}" class="form-control" type="date" data-mr-item-field="need_by_date" value="${esc(String(item?.need_by_date || "").slice(0, 10))}" ${editable ? "" : "readonly"}></td>
        <td>${projectBlockSelectHtml(catalog, projectCode, item?.usage_location, editable)}</td>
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
function drawerActions(status: string, editable: boolean, reviewable: boolean, hasId: boolean): string {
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
      </section>
      <section class="mr-form-section is-wide">
        <div class="mr-section-head"><strong>مشخصات پایه</strong></div>
        <div class="mr-field-grid">
          <label class="mr-field">اولویت<select class="form-control" data-mr-field="priority" ${editable ? "" : "disabled"}>${["LOW", "NORMAL", "HIGH", "URGENT"].map((code) => `<option value="${code}"${upper(data?.priority || "NORMAL") === code ? " selected" : ""}>${esc(PRIORITY_LABELS[code])}</option>`).join("")}</select></label>
          <label class="mr-field">پروژه<select class="form-control" data-mr-field="project_code" ${editable ? "" : "disabled"}>${optionHtml(catalog.projects, "code", "name", data?.project_code)}</select></label>
          <label class="mr-field">دیسپلین<select class="form-control" data-mr-field="discipline_code" ${editable ? "" : "disabled"}>${optionHtml(catalog.disciplines, "code", "name", data?.discipline_code, "بدون دیسپلین")}</select></label>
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
          <thead><tr><th>#</th><th>رشته</th><th>گروه اصلی</th><th>مصالح</th><th>مشخصات</th><th>واحد</th><th>مقدار درخواستی</th><th>تاریخ نیاز</th><th>بلوک مصرف</th><th>طبقه مصرف</th><th>نتیجه</th><th>مقدار تاییدی</th><th>نظر ردیف</th><th></th></tr></thead>
          <tbody data-mr-items>${renderItemRows(data?.items, catalog, editable, reviewable, data?.project_code, String(data?.id || "draft"))}</tbody>
        </table>
      </div>
    </section>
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
  state[key].activeDrawerTab = state[key].activeDrawerTab || "header";
  const activeTab = state[key].activeDrawerTab;
  const status = upper(data?.status_code || "DRAFT");
  const kind = upper(data?.request_kind || "ISSUE_TO_CONTRACTOR");
  const editable = isContractor(moduleKey) && ["new", "edit"].includes(mode) && ["DRAFT", "RETURNED"].includes(status);
  const reviewable = isConsultant(moduleKey) && status === "SUBMITTED";
  const organizationId = data?.organization_id || getUserOrgId(deps) || "";
  drawer.innerHTML = `
    <aside class="mr-drawer is-open" role="dialog" aria-modal="true" aria-label="فرم درخواست مصالح">
      <div class="mr-drawer-backdrop" data-mr-action="close"></div>
      <section class="mr-drawer-panel">
        <header class="mr-drawer-header">
          <button type="button" class="mr-icon-btn" data-mr-action="close" title="بستن"><span class="material-icons-round">close</span></button>
          <div class="mr-drawer-title">
            <span class="mr-kind-badge ${kindClass(kind)}">${esc(REQUEST_KIND_SHORT[kind] || kind)}</span>
            <div><h3>${esc(data?.request_no || "درخواست مصالح جدید")}</h3><p>${esc(labelFrom(catalog.statuses, status, STATUS_LABELS))} · ${esc(data?.project_code || "بدون پروژه")}</p></div>
          </div>
          <div class="mr-drawer-header-actions">${drawerActions(status, editable, reviewable, Boolean(data?.id))}</div>
        </header>
        <nav class="mr-drawer-tabs">${renderDrawerTabs(activeTab)}</nav>
        <div class="mr-drawer-body">
          <div class="mr-tab-panel ${activeTab === "header" ? "is-active" : ""}" data-mr-tab-panel="header">${renderHeaderTab(catalog, data, editable, organizationId, kind)}</div>
          <div class="mr-tab-panel ${activeTab === "items" ? "is-active" : ""}" data-mr-tab-panel="items">${renderItemsTab(catalog, data, editable, reviewable)}</div>
          <div class="mr-tab-panel ${activeTab === "attachments" ? "is-active" : ""}" data-mr-tab-panel="attachments">${renderAttachmentsTab(data, editable, status)}</div>
          <div class="mr-tab-panel ${activeTab === "timeline" ? "is-active" : ""}" data-mr-tab-panel="timeline">${renderTimelineTab(data, reviewable, status)}</div>
        </div>
        <footer class="mr-drawer-footer">
          <div class="mr-footer-meta">${esc(data?.request_no || "درخواست ذخیره نشده")} · ${esc(REQUEST_KIND_LABELS[kind] || kind)}</div>
          <div class="mr-footer-actions">${drawerActions(status, editable, reviewable, Boolean(data?.id))}</div>
        </footer>
      </section>
    </aside>
  `;
  document.body.classList.add("mr-drawer-open");
  updateKindHints(root);
  syncProjectScopedItemFields(root, key);
  ensureDrawerShamsiInputs(root, key);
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
async function openDrawer(root: HTMLElement, key: string, moduleKey: string, deps: MaterialRequestsUiDeps, mode: string, id?: number): Promise<void> {
  await ensureCatalog(key, moduleKey, deps);
  let data = defaultRequest(moduleKey, deps);
  if (id) {
    const body = await fetchJson(deps, `/api/v1/material-requests/${id}`);
    data = body.data || {};
  }
  if (mode === "detail" && isContractor(moduleKey) && ["DRAFT", "RETURNED"].includes(upper(data.status_code))) mode = "edit";
  state[key].activeDrawerTab = "header";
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
    attachmentsHost.innerHTML = asArray(attachments.data).map((row) => `
      <div class="mr-list-row-soft">
        <strong>${esc(row.file_name)}</strong>
        <span>${esc(row.file_kind || "attachment")} · ${esc(row.size_bytes || 0)} bytes</span>
        <div class="mr-row-inline-actions">
          <a class="btn btn-sm" href="${esc(row.download_url)}" target="_blank" rel="noopener"><span class="material-icons-round">download</span></a>
          <a class="btn btn-sm" href="${esc(row.preview_url)}" target="_blank" rel="noopener"><span class="material-icons-round">visibility</span></a>
          ${upper(state[key]?.current?.status_code) !== "RESPONDED" ? `<button type="button" class="btn btn-sm" data-mr-action="delete-attachment" data-attachment-id="${esc(row.id)}"><span class="material-icons-round">delete</span></button>` : ""}
        </div>
      </div>
    `).join("") || `<div class="mr-list-state">فایلی بارگذاری نشده است.</div>`;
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
function syncMaterialTitleDatalist(root: HTMLElement, key: string, row: HTMLElement): void {
  const titleInput = q(row, "[data-mr-material-title]") as HTMLInputElement | null;
  const listId = String(titleInput?.getAttribute("list") || "");
  const datalist = listId ? document.getElementById(listId) : null;
  if (datalist instanceof HTMLDataListElement) {
    datalist.innerHTML = materialDatalistOptions(materialRowsForItem(state[key]?.catalog || {}, row));
  }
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
    const blockSelect = q(row, "[data-mr-item-field='usage_location']") as HTMLSelectElement | null;
    if (blockSelect) {
      const current = blockSelect.value;
      blockSelect.innerHTML = projectBlockSelectHtml(catalog, projectCode, current, !blockSelect.disabled)
        .replace(/^<select[^>]*>/, "")
        .replace(/<\/select>$/, "");
      if (current && !Array.from(blockSelect.options).some((option) => option.value === current)) blockSelect.value = "";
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
  const row = input.closest("[data-mr-item-row]") as HTMLElement | null;
  if (!row) return;
  const materialCode = q(row, "[data-mr-item-field='material_code']") as HTMLInputElement | null;
  if (materialCode) materialCode.value = String(material.code || "");
  input.value = materialLabel(material);
  input.title = [material.code, materialLabel(material)].filter(Boolean).join(" - ");
  const unit = q(row, "[data-mr-item-field='unit']") as HTMLInputElement | null;
  const category = q(row, "[data-mr-item-field='category']") as HTMLInputElement | null;
  const mainGroup = q(row, "[data-mr-item-field='main_group']") as HTMLInputElement | null;
  if (unit) unit.value = String(material.unit || "");
  if (category && material.category) category.value = String(material.category || "");
  updateItemMainGroupOptions(root, key, row);
  if (mainGroup && material.main_group) mainGroup.value = String(material.main_group || "");
  syncMaterialTitleDatalist(root, key, row);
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
      if (action === "edit") return openDrawer(root, key, moduleKey, deps, "edit", id || undefined);
      if (action === "reload" || action === "run") return loadRows(root, key, moduleKey, deps);
      if (action === "close") return closeDrawer(root);
      if (action === "save") return saveCurrent(root, key, moduleKey, deps);
      if (action === "submit") return submitCurrent(root, key, moduleKey, deps);
      if (action === "submit-row") return submitCurrent(root, key, moduleKey, deps, id || undefined);
      if (action === "respond") return respondCurrent(root, key, moduleKey, deps);
      if (action === "return") return returnCurrent(root, key, moduleKey, deps);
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
    if (target?.matches?.("[data-mr-field='project_code']")) {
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
  await loadRows(root, key, moduleKey, deps);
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
