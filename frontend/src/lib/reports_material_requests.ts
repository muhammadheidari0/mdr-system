import { formatShamsiDate, formatShamsiDateForFileName } from "./persian_datetime";
import { downloadBlobFromUrl, ensureXlsx, fetchWithAuth, readJsonResponse } from "./reports_api";
import { asArray, asRecord, buildSearchParams, esc, formatNumber, selectedValue, setSelectOptions, setText, toast } from "./reports_dom";
import type { ReportRow } from "./reports_state";

interface MaterialRequestState {
  mode: "requests" | "estimate-summary" | "balance";
  rows: ReportRow[];
  total: number;
  page: number;
  pageSize: number;
  loaded: boolean;
  dirty: boolean;
  requestSeq: number;
  abortController: AbortController | null;
}

interface ReportsMaterialWindow {
  CACHE?: {
    projects?: ReportRow[];
    organizations?: ReportRow[];
  };
  authManager?: {
    user?: ReportRow & {
      organization?: ReportRow;
    };
  };
}

const REQUEST_KIND_LABELS: Record<string, string> = {
  ISSUE_TO_CONTRACTOR: "خروج مصالح به پیمانکار",
  CONTRACTOR_DELIVERY_TO_WAREHOUSE: "ورود مصالح پیمانکار به انبار کارفرما",
};

const STATUS_LABELS: Record<string, string> = {
  DRAFT: "پیش نویس",
  SUBMITTED: "ارسال شده",
  RETURNED: "برگشت شده",
  RESPONDED: "پاسخ داده شده",
};

const ESTIMATE_STATUS_LABELS: Record<string, string> = {
  DRAFT: "پیش نویس",
  SUBMITTED: "ارسال شده",
  RETURNED: "برگشت شده",
  APPROVED: "تایید شده",
};

const materialRequestReportState: MaterialRequestState = {
  mode: "requests",
  rows: [],
  total: 0,
  page: 1,
  pageSize: 50,
  loaded: false,
  dirty: false,
  requestSeq: 0,
  abortController: null,
};

const MATERIAL_REQUEST_ITEM_TABLE_COLSPAN = 21;
const MATERIAL_ESTIMATE_SUMMARY_TABLE_COLSPAN = 18;
const MATERIAL_BALANCE_TABLE_COLSPAN = 20;

function runtimeWindow(): ReportsMaterialWindow {
  return window as unknown as ReportsMaterialWindow;
}

function upper(value: unknown): string {
  return String(value || "").trim().toUpperCase();
}

function lower(value: unknown): string {
  return String(value || "").trim().toLowerCase();
}

function moduleKeyForCurrentUser(): string {
  const user = runtimeWindow().authManager?.user || {};
  const category = lower(user.permission_category || user.organization_type || user.org_type || asRecord(user.organization).org_type);
  if (category === "consultant" || category === "employer" || category === "dcc") return "consultant";
  return "contractor";
}

function dateTimeStart(value: string): string | undefined {
  return value ? `${value}T00:00:00` : undefined;
}

function dateTimeEnd(value: string): string | undefined {
  return value ? `${value}T23:59:59` : undefined;
}

function pageSize(): number {
  const parsed = Number(selectedValue("rpt-mr-page-size") || materialRequestReportState.pageSize || 50);
  return Number.isFinite(parsed) && parsed > 0 ? Math.min(parsed, 500) : 50;
}

function isEstimateSummaryMode(): boolean {
  return materialRequestReportState.mode === "estimate-summary";
}

function isBalanceMode(): boolean {
  return materialRequestReportState.mode === "balance";
}

function currentTableColspan(): number {
  if (isEstimateSummaryMode()) return MATERIAL_ESTIMATE_SUMMARY_TABLE_COLSPAN;
  if (isBalanceMode()) return MATERIAL_BALANCE_TABLE_COLSPAN;
  return MATERIAL_REQUEST_ITEM_TABLE_COLSPAN;
}

function setStatusOptionsForMode(): void {
  const select = document.getElementById("rpt-mr-status");
  if (!(select instanceof HTMLSelectElement)) return;
  const labels = isEstimateSummaryMode() ? ESTIMATE_STATUS_LABELS : STATUS_LABELS;
  const current = String(select.value || "");
  const fallback = isEstimateSummaryMode() ? "APPROVED" : "";
  select.innerHTML = [
    `<option value="">همه وضعیت‌ها</option>`,
    ...Object.entries(labels).map(([code, label]) => `<option value="${esc(code)}">${esc(label)}</option>`),
  ].join("");
  select.value = current && Object.prototype.hasOwnProperty.call(labels, current) ? current : fallback;
}

function updateMaterialReportModeUi(): void {
  const root = document.getElementById("view-reports");
  root?.querySelectorAll("[data-report-mr-mode]").forEach((button) => {
    button.classList.toggle("active", button.getAttribute("data-report-mr-mode") === materialRequestReportState.mode);
  });
  const kindWrap = document.getElementById("rpt-mr-kind-wrap");
  if (kindWrap instanceof HTMLElement) kindWrap.hidden = isEstimateSummaryMode() || isBalanceMode();
  const title = document.getElementById("rpt-mr-title");
  if (title) {
    title.textContent = isEstimateSummaryMode()
      ? "گزارش تجمیعی برآورد مصالح"
      : (isBalanceMode() ? "گزارش بالانس مصالح" : "گزارش درخواست مصالح");
  }
  setStatusOptionsForMode();
}

function materialRequestQueryParams(limit = pageSize(), skip?: number): Record<string, unknown> {
  return {
    module_key: moduleKeyForCurrentUser(),
    q: selectedValue("rpt-mr-search") || undefined,
    status_code: selectedValue("rpt-mr-status") || undefined,
    request_kind: selectedValue("rpt-mr-kind") || undefined,
    project_code: selectedValue("rpt-mr-project") || undefined,
    organization_id: selectedValue("rpt-mr-organization") || undefined,
    date_from: dateTimeStart(selectedValue("rpt-mr-date-from")),
    date_to: dateTimeEnd(selectedValue("rpt-mr-date-to")),
    skip: skip ?? Math.max(0, (materialRequestReportState.page - 1) * limit),
    limit,
  };
}

function materialEstimateSummaryQueryParams(limit = pageSize(), skip?: number): Record<string, unknown> {
  return {
    module_key: moduleKeyForCurrentUser(),
    q: selectedValue("rpt-mr-search") || undefined,
    status_code: selectedValue("rpt-mr-status") || "APPROVED",
    project_code: selectedValue("rpt-mr-project") || undefined,
    organization_id: selectedValue("rpt-mr-organization") || undefined,
    date_from: dateTimeStart(selectedValue("rpt-mr-date-from")),
    date_to: dateTimeEnd(selectedValue("rpt-mr-date-to")),
    skip: skip ?? Math.max(0, (materialRequestReportState.page - 1) * limit),
    limit,
  };
}

function materialBalanceQueryParams(limit = pageSize(), skip?: number): Record<string, unknown> {
  return {
    module_key: moduleKeyForCurrentUser(),
    q: selectedValue("rpt-mr-search") || undefined,
    status_code: selectedValue("rpt-mr-status") || undefined,
    project_code: selectedValue("rpt-mr-project") || undefined,
    organization_id: selectedValue("rpt-mr-organization") || undefined,
    date_from: dateTimeStart(selectedValue("rpt-mr-date-from")),
    date_to: dateTimeEnd(selectedValue("rpt-mr-date-to")),
    skip: skip ?? Math.max(0, (materialRequestReportState.page - 1) * limit),
    limit,
  };
}

function materialRequestListUrl(params: Record<string, unknown>): string {
  const query = buildSearchParams(params);
  return `/api/v1/material-requests/list-items${query ? `?${query}` : ""}`;
}

function materialEstimateSummaryUrl(params: Record<string, unknown>): string {
  const query = buildSearchParams(params);
  return `/api/v1/material-estimates/reports/summary${query ? `?${query}` : ""}`;
}

function materialBalanceUrl(params: Record<string, unknown>): string {
  const query = buildSearchParams(params);
  return `/api/v1/material-requests/reports/balance${query ? `?${query}` : ""}`;
}

function materialRequestCsvUrl(): string {
  const params = materialRequestQueryParams(5000, 0);
  delete params.skip;
  const query = buildSearchParams(params);
  return `/api/v1/material-requests/reports/items.csv${query ? `?${query}` : ""}`;
}

function materialBalanceCsvUrl(): string {
  const params = materialBalanceQueryParams(5000, 0);
  delete params.skip;
  const query = buildSearchParams(params);
  return `/api/v1/material-requests/reports/balance.csv${query ? `?${query}` : ""}`;
}

function materialEstimateSummaryCsvUrl(): string {
  const params = materialEstimateSummaryQueryParams(5000, 0);
  delete params.skip;
  const query = buildSearchParams(params);
  return `/api/v1/material-estimates/reports/summary.csv${query ? `?${query}` : ""}`;
}

function organizationLabel(row: ReportRow): string {
  const code = String(row.code || row.organization_code || "").trim();
  const name = String(row.name || row.organization_name || "").trim();
  return code && name ? `${code} - ${name}` : (name || code || String(row.id || ""));
}

function fillOrganizationOptions(rows: ReportRow[]): void {
  setSelectOptions(
    document.getElementById("rpt-mr-organization"),
    rows,
    "همه سازمان‌ها",
    (row) => row.id || row.organization_id,
    organizationLabel,
  );
}

async function loadMaterialRequestReportCatalogs(): Promise<void> {
  try {
    const body = await readJsonResponse(
      await fetchWithAuth(`/api/v1/material-requests/catalog?module_key=${encodeURIComponent(moduleKeyForCurrentUser())}`),
      "بارگذاری کاتالوگ گزارش مصالح ناموفق بود",
    );
    fillOrganizationOptions(asArray<ReportRow>(body.organizations));
  } catch (error) {
    console.warn("Material report catalog load failed", error);
  }
}

export function fillMaterialRequestReportCatalogs(): void {
  const projects = asArray<ReportRow>(runtimeWindow().CACHE?.projects);
  const organizations = asArray<ReportRow>(runtimeWindow().CACHE?.organizations);
  setSelectOptions(
    document.getElementById("rpt-mr-project"),
    projects,
    "همه پروژه‌ها",
    (row) => row.code || row.project_code,
    (row) => {
      const code = String(row.code || row.project_code || "").trim();
      const name = String(row.project_name || row.name_e || row.name_p || row.name || code).trim();
      return `${code} - ${name}`;
    },
  );
  fillOrganizationOptions(organizations);
  void loadMaterialRequestReportCatalogs();
  updateMaterialReportModeUi();
  updateKpiLabels();
  renderTableHead();
}

function renderLoading(): void {
  renderTableHead();
  const body = document.getElementById("rpt-mr-table-body");
  const colspan = currentTableColspan();
  if (body) body.innerHTML = `<tr><td colspan="${colspan}" class="center-text" style="padding:24px;color:#64748b;">در حال بارگذاری...</td></tr>`;
}

function renderPending(message = "برای بارگذاری جدول، گزارش را اجرا کنید."): void {
  renderTableHead();
  const body = document.getElementById("rpt-mr-table-body");
  const colspan = currentTableColspan();
  if (body) {
    body.innerHTML = `<tr><td colspan="${colspan}" class="center-text" style="padding:24px;color:#64748b;">${esc(message)}</td></tr>`;
  }
  setText("rpt-mr-result-meta", "آماده اجرا");
  setText("rpt-mr-page-label", "صفحه 1 از 1");
}

function renderTableHead(): void {
  const head = document.getElementById("rpt-mr-table-head");
  if (!head) return;
  if (isEstimateSummaryMode()) {
    head.innerHTML = `
      <tr>
        <th>#</th>
        <th>کد مصالح</th>
        <th>مصالح</th>
        <th>رشته</th>
        <th>گروه اصلی</th>
        <th>مشخصات</th>
        <th>واحد</th>
        <th>جمع برآورد پیمانکار</th>
        <th>جمع تایید مشاور</th>
        <th>درخواست‌شده قبلی</th>
        <th>مانده تقریبی</th>
        <th>اسناد برآورد</th>
        <th>تعداد سند</th>
        <th>پروژه</th>
        <th>پیمانکار</th>
        <th>قرارداد</th>
        <th>مشاور</th>
        <th>آیتم</th>
      </tr>`;
    return;
  }
  if (isBalanceMode()) {
    head.innerHTML = `
      <tr>
        <th>#</th>
        <th>کد مصالح</th>
        <th>مصالح</th>
        <th>پروژه</th>
        <th>بلوک مصرف</th>
        <th>طبقه مصرف</th>
        <th>واحد</th>
        <th>مقدار درخواستی</th>
        <th>مقدار تاییدی</th>
        <th>مصرف‌شده</th>
        <th>اختلاف درخواستی - مصرفی</th>
        <th>اختلاف تاییدی - مصرفی</th>
        <th>ورودی کارگاهی</th>
        <th>وضعیت مغایرت</th>
        <th>تعداد آیتم درخواست</th>
        <th>تعداد ردیف مصرف</th>
        <th>درخواست‌ها</th>
        <th>گزارش‌های کارگاهی</th>
        <th>پیمانکار</th>
        <th>مشاور</th>
      </tr>`;
    return;
  }
  head.innerHTML = `
    <tr>
      <th>#</th>
      <th>کد مصالح</th>
      <th>مصالح</th>
      <th>رشته</th>
      <th>گروه اصلی</th>
      <th>مشخصات</th>
      <th>واحد</th>
      <th>مقدار درخواستی</th>
      <th>مقدار تاییدی</th>
      <th>بلوک مصرف</th>
      <th>طبقه مصرف</th>
      <th>نتیجه ردیف</th>
      <th>شماره درخواست</th>
      <th>تاریخ</th>
      <th>نوع</th>
      <th>پروژه</th>
      <th>پیمانکار</th>
      <th>قرارداد</th>
      <th>وضعیت</th>
      <th>مشاور</th>
      <th>عملیات</th>
    </tr>`;
}

function renderKpis(rows: ReportRow[], total: number): void {
  if (isEstimateSummaryMode()) {
    const sum = (key: string): number => rows.reduce((acc, row) => acc + Number(row[key] || 0), 0);
    setText("rpt-mr-kpi-total", formatNumber(total || rows.length));
    setText("rpt-mr-kpi-draft", formatNumber(sum("estimated_quantity_total")));
    setText("rpt-mr-kpi-submitted", formatNumber(sum("approved_quantity_total")));
    setText("rpt-mr-kpi-returned", formatNumber(sum("request_approved_quantity_total")));
    setText("rpt-mr-kpi-responded", formatNumber(sum("remaining_quantity")));
    setText("rpt-mr-kpi-items", formatNumber(sum("estimate_count")));
    return;
  }
  if (isBalanceMode()) {
    const sum = (key: string): number => rows.reduce((acc, row) => acc + Number(row[key] || 0), 0);
    const overConsumed = rows.filter((row) => String(row.variance_type || "") === "OVER_CONSUMED").length;
    setText("rpt-mr-kpi-total", formatNumber(total || rows.length));
    setText("rpt-mr-kpi-draft", formatNumber(sum("requested_quantity_total")));
    setText("rpt-mr-kpi-submitted", formatNumber(sum("approved_quantity_total")));
    setText("rpt-mr-kpi-returned", formatNumber(sum("consumed_quantity_total")));
    setText("rpt-mr-kpi-responded", formatNumber(sum("requested_consumed_delta")));
    setText("rpt-mr-kpi-items", formatNumber(overConsumed));
    return;
  }
  const sum = (key: string): number => rows.filter((row) => upper(row.status_code) === key).length;
  setText("rpt-mr-kpi-total", formatNumber(total || rows.length));
  setText("rpt-mr-kpi-draft", formatNumber(sum("DRAFT")));
  setText("rpt-mr-kpi-submitted", formatNumber(sum("SUBMITTED")));
  setText("rpt-mr-kpi-returned", formatNumber(sum("RETURNED")));
  setText("rpt-mr-kpi-responded", formatNumber(sum("RESPONDED")));
  setText("rpt-mr-kpi-items", formatNumber(rows.length));
}

function updateKpiLabels(): void {
  const labels = isEstimateSummaryMode()
    ? ["ردیف‌های مصالح", "جمع برآورد", "جمع تایید", "درخواست تاییدشده", "مانده تقریبی", "اسناد منبع"]
    : (isBalanceMode()
      ? ["ردیف‌های بالانس", "درخواستی", "تاییدی", "مصرفی", "اختلاف درخواست/مصرف", "مصرف بیشتر"]
      : ["کل ردیف‌های آیتم", "پیش نویس", "ارسال شده", "برگشت شده", "پاسخ داده شده", "آیتم‌های صفحه"]);
  ["total", "draft", "submitted", "returned", "responded", "items"].forEach((key, index) => {
    const label = document.getElementById(`rpt-mr-kpi-${key}-label`);
    if (label) label.textContent = labels[index] || "";
  });
}

function renderPagination(): void {
  const pages = Math.max(1, Math.ceil((materialRequestReportState.total || 0) / (materialRequestReportState.pageSize || 50)));
  setText("rpt-mr-page-label", `صفحه ${formatNumber(materialRequestReportState.page)} از ${formatNumber(pages)}`);
  const unit = isEstimateSummaryMode() ? "ردیف مصالح برآوردی" : (isBalanceMode() ? "ردیف بالانس" : "ردیف آیتم");
  setText("rpt-mr-result-meta", `${formatNumber(materialRequestReportState.total)} ${unit}`);
}

function statusLabel(value: unknown): string {
  const code = upper(value);
  return STATUS_LABELS[code] || String(value || "-");
}

function requestKindLabel(value: unknown): string {
  const code = upper(value);
  return REQUEST_KIND_LABELS[code] || String(value || "-");
}

function materialFlowLabel(row: ReportRow): string {
  return upper(row.request_kind) === "CONTRACTOR_DELIVERY_TO_WAREHOUSE" ? "ورود" : "خروج";
}

function materialFlowQuantityLabel(row: ReportRow): string {
  return upper(row.request_kind) === "CONTRACTOR_DELIVERY_TO_WAREHOUSE" ? "اعلام ورود" : "درخواست خروج";
}

function materialItemSummaryText(row: ReportRow): string {
  const direct = String(row.item_summary || "").trim();
  if (direct) return direct;
  const count = Number(row.item_count || 0);
  return count ? `${formatNumber(count)} آیتم مصالح` : "-";
}

function materialTitle(row: ReportRow): string {
  return String(row.material_title || row.standard_description || row.technical_specs || row.material_code || "-").trim() || "-";
}

function materialSpecs(row: ReportRow): string {
  const specs = String(row.technical_specs || "").trim();
  if (specs && specs !== materialTitle(row)) return specs;
  return String(row.main_group || row.category || row.subgroup || "-").trim() || "-";
}

function materialLocation(row: ReportRow): string {
  const direct = String(row.location || "").trim();
  if (direct) return direct;
  const parts = [row.usage_block, row.usage_location, row.work_package].map((value) => String(value || "").trim()).filter(Boolean);
  return parts.length ? parts.join(" / ") : "-";
}

function quantityText(row: ReportRow, valueKey: string, textKey: string): string {
  const direct = String(row[textKey] || "").trim();
  if (direct && direct !== "-") return direct;
  const quantity = row[valueKey];
  const unit = String(row.unit || "").trim();
  if (quantity === null || quantity === undefined || quantity === "") return "-";
  return `${formatNumber(quantity)}${unit ? ` ${unit}` : ""}`;
}

function renderMaterialItemsCell(row: ReportRow): string {
  const items = asArray<ReportRow>(row.item_summary_rows);
  const count = Number(row.item_count || 0);
  const omitted = Math.max(0, count - items.length);
  if (!items.length) {
    return `<div class="reports-mr-items-cell"><span class="reports-mr-item-empty">${esc(materialItemSummaryText(row))}</span></div>`;
  }
  return `
    <div class="reports-mr-items-cell">
      <div class="reports-mr-items-head">
        <span class="reports-mr-flow-badge">${esc(materialFlowLabel(row))}</span>
        <span>${esc(formatNumber(count))} آیتم مصالح</span>
      </div>
      ${items
        .map((item) => {
          const title = String(item.title || item.standard_description || item.material_code || "مصالح").trim();
          const code = String(item.material_code || "").trim();
          const requested = String(item.requested_quantity_text || "").trim();
          const approved = String(item.approved_quantity_text || "").trim();
          const review = String(item.review_result_label || "").trim();
          const location = String(item.location || "").trim();
          return `
            <div class="reports-mr-item-line">
              <strong>${esc(title)}</strong>
              ${code ? `<span class="reports-mr-item-code">${esc(code)}</span>` : ""}
              <small>${esc(materialFlowQuantityLabel(row))}: ${esc(requested || "-")}</small>
              <small>تایید: ${esc(approved || "-")}</small>
              ${review ? `<small>${esc(review)}</small>` : ""}
              ${location ? `<small>${esc(location)}</small>` : ""}
            </div>
          `;
        })
        .join("")}
      ${omitted > 0 ? `<div class="reports-mr-more">+ ${esc(formatNumber(omitted))} آیتم دیگر</div>` : ""}
    </div>
  `;
}

function rowToExport(row: ReportRow, index: number): ReportRow {
  return {
    "#": index + 1,
    "کد مصالح": row.material_code || "-",
    "مصالح": materialTitle(row),
    "مشخصات": row.technical_specs || "-",
    "رشته": row.category || "-",
    "گروه اصلی": row.main_group || "-",
    "زیرگروه": row.subgroup || "-",
    "واحد": row.unit || "-",
    "مقدار درخواستی": row.requested_quantity ?? "-",
    "مقدار تاییدی": row.approved_quantity ?? "-",
    "تاریخ نیاز": formatShamsiDate(row.need_by_date) || "-",
    "بلوک مصرف": row.usage_block || "-",
    "محل مصرف": row.usage_location || "-",
    "طبقه / پکیج مصرف": row.work_package || "-",
    "نتیجه ردیف": row.item_review_result_label || "-",
    "نظر ردیف": row.review_note || "-",
    "شماره درخواست": row.request_no || "-",
    "تاریخ": formatShamsiDate(row.request_date) || "-",
    "نوع": row.request_kind_label || requestKindLabel(row.request_kind),
    "پروژه": row.project_code || "-",
    "دیسپلین": row.discipline_code || "-",
    "پیمانکار": row.organization_name || "-",
    "قرارداد": row.contract_number || "-",
    "مشاور": row.approver_org_name || "-",
    "گیرنده": row.recipient_org_name || row.warehouse_name || "-",
    "وضعیت": row.status_label || statusLabel(row.status_code),
    "نتیجه بررسی": row.review_result_label || "-",
    "تعداد پیوست": Number(row.attachment_count || 0),
  };
}

function estimateSummarySourcesCell(row: ReportRow): string {
  const sources = asArray<ReportRow>(row.source_estimates);
  if (!sources.length) return esc(row.source_estimate_numbers || "-");
  return `
    <div class="reports-mr-items-cell reports-me-source-cell">
      ${sources.slice(0, 4).map((source) => `
        <div class="reports-mr-item-line">
          <strong class="mono">${esc(source.estimate_no || "-")}</strong>
          <small>${esc(formatShamsiDate(source.estimate_date) || "-")}</small>
          <small>برآورد: ${esc(formatNumber(source.estimated_quantity || 0))}</small>
          <small>تایید: ${esc(formatNumber(source.approved_quantity || 0))}</small>
        </div>
      `).join("")}
      ${sources.length > 4 ? `<div class="reports-mr-more">+ ${esc(formatNumber(sources.length - 4))} سند دیگر</div>` : ""}
    </div>
  `;
}

function estimateSummarySpecs(row: ReportRow): string {
  const specs = String(row.technical_specs || "").trim();
  const title = String(row.material_title || "").trim();
  if (!specs || specs === title) return "-";
  return specs;
}

function estimateSummaryRowToExport(row: ReportRow, index: number): ReportRow {
  return {
    "#": index + 1,
    "کد مصالح": row.material_code || "-",
    "مصالح": row.material_title || "-",
    "رشته": row.category || "-",
    "گروه اصلی": row.main_group || "-",
    "مشخصات": estimateSummarySpecs(row),
    "واحد": row.unit || "-",
    "جمع برآورد پیمانکار": row.estimated_quantity_total ?? "-",
    "جمع تایید مشاور": row.approved_quantity_total ?? "-",
    "درخواست‌شده قبلی": row.request_approved_quantity_total ?? row.requested_quantity_total ?? "-",
    "تاییدشده در درخواست‌ها": row.request_approved_quantity_total ?? "-",
    "مانده تقریبی": row.remaining_quantity ?? "-",
    "تعداد سند برآورد": row.estimate_count ?? "-",
    "تعداد آیتم": row.item_count ?? "-",
    "اسناد برآورد": row.source_estimate_numbers || "-",
    "پروژه": row.project_code || "-",
    "پیمانکار": row.organization_name || "-",
    "قرارداد": row.contract_number || "-",
    "مشاور": row.approver_org_name || "-",
  };
}

function balanceVarianceLabel(row: ReportRow): string {
  const code = String(row.variance_type || "");
  if (code === "OVER_CONSUMED") return "مصرف بیشتر از درخواست";
  if (code === "HAS_REMAINING") return "مانده درخواست";
  return "بالانس";
}

function balanceRowToExport(row: ReportRow, index: number): ReportRow {
  return {
    "#": index + 1,
    "کد مصالح": row.material_code || "-",
    "مصالح": row.material_title || "-",
    "پروژه": row.project_code || "-",
    "بلوک مصرف": row.usage_block || "-",
    "طبقه مصرف": row.work_package || "-",
    "واحد": row.unit || "-",
    "مقدار درخواستی": row.requested_quantity_total ?? 0,
    "مقدار تاییدی": row.approved_quantity_total ?? 0,
    "مصرف‌شده": row.consumed_quantity_total ?? 0,
    "اختلاف درخواستی - مصرفی": row.requested_consumed_delta ?? 0,
    "اختلاف تاییدی - مصرفی": row.approved_consumed_delta ?? 0,
    "ورودی کارگاهی": row.incoming_quantity_total ?? 0,
    "وضعیت مغایرت": balanceVarianceLabel(row),
    "تعداد آیتم درخواست": row.request_item_count ?? 0,
    "تعداد ردیف مصرف": row.site_log_row_count ?? 0,
    "درخواست‌ها": row.request_numbers || "-",
    "گزارش‌های کارگاهی": row.site_log_numbers || "-",
    "پیمانکار": row.organization_names || "-",
    "مشاور": row.approver_org_names || "-",
  };
}

function renderBalanceRows(rows: ReportRow[]): void {
  const body = document.getElementById("rpt-mr-table-body");
  if (!body) return;
  if (!rows.length) {
    body.innerHTML = `<tr><td colspan="${MATERIAL_BALANCE_TABLE_COLSPAN}" class="center-text" style="padding:24px;color:#64748b;">ردیف بالانسی برای فیلترهای فعلی پیدا نشد.</td></tr>`;
    return;
  }
  const offset = Math.max(0, (materialRequestReportState.page - 1) * materialRequestReportState.pageSize);
  body.innerHTML = rows
    .map((row, idx) => `
      <tr>
        <td>${formatNumber(offset + idx + 1)}</td>
        <td><span class="reports-mr-item-code">${esc(row.material_code || "-")}</span></td>
        <td class="reports-mr-material-title"><strong>${esc(row.material_title || row.material_code || "-")}</strong></td>
        <td>${esc(row.project_code || "-")}</td>
        <td>${esc(row.usage_block || "-")}</td>
        <td>${esc(row.work_package || "-")}</td>
        <td>${esc(row.unit || "-")}</td>
        <td>${esc(formatNumber(row.requested_quantity_total || 0))}</td>
        <td>${esc(formatNumber(row.approved_quantity_total || 0))}</td>
        <td>${esc(formatNumber(row.consumed_quantity_total || 0))}</td>
        <td class="${Number(row.requested_consumed_delta || 0) < 0 ? "reports-negative-cell" : ""}">${esc(formatNumber(row.requested_consumed_delta || 0))}</td>
        <td class="${Number(row.approved_consumed_delta || 0) < 0 ? "reports-negative-cell" : ""}">${esc(formatNumber(row.approved_consumed_delta || 0))}</td>
        <td>${esc(formatNumber(row.incoming_quantity_total || 0))}</td>
        <td><span class="reports-status-pill">${esc(balanceVarianceLabel(row))}</span></td>
        <td>${esc(formatNumber(row.request_item_count || 0))}</td>
        <td>${esc(formatNumber(row.site_log_row_count || 0))}</td>
        <td class="reports-mr-spec-text">${esc(row.request_numbers || "-")}</td>
        <td class="reports-mr-spec-text">${esc(row.site_log_numbers || "-")}</td>
        <td>${esc(row.organization_names || "-")}</td>
        <td>${esc(row.approver_org_names || "-")}</td>
      </tr>
    `)
    .join("");
}

function renderEstimateSummaryRows(rows: ReportRow[]): void {
  const body = document.getElementById("rpt-mr-table-body");
  if (!body) return;
  if (!rows.length) {
    body.innerHTML = `<tr><td colspan="${MATERIAL_ESTIMATE_SUMMARY_TABLE_COLSPAN}" class="center-text" style="padding:24px;color:#64748b;">برآورد تاییدشده‌ای برای فیلترهای فعلی پیدا نشد.</td></tr>`;
    return;
  }
  const offset = Math.max(0, (materialRequestReportState.page - 1) * materialRequestReportState.pageSize);
  body.innerHTML = rows
    .map((row, idx) => `
      <tr>
        <td>${formatNumber(offset + idx + 1)}</td>
        <td><span class="reports-mr-item-code">${esc(row.material_code || "-")}</span></td>
        <td class="reports-mr-material-title"><strong>${esc(row.material_title || row.material_code || "-")}</strong></td>
        <td>${esc(row.category || "-")}</td>
        <td>${esc(row.main_group || "-")}</td>
        <td class="reports-mr-spec-text">${esc(estimateSummarySpecs(row))}</td>
        <td>${esc(row.unit || "-")}</td>
        <td>${esc(formatNumber(row.estimated_quantity_total || 0))}</td>
        <td>${esc(formatNumber(row.approved_quantity_total || 0))}</td>
        <td>${esc(formatNumber(row.request_approved_quantity_total || row.requested_quantity_total || 0))}</td>
        <td>${esc(formatNumber(row.remaining_quantity || 0))}</td>
        <td class="reports-mr-items-col">${estimateSummarySourcesCell(row)}</td>
        <td>${esc(formatNumber(row.estimate_count || 0))}</td>
        <td>${esc(row.project_code || "-")}</td>
        <td>${esc(row.organization_name || "-")}</td>
        <td>${esc(row.contract_number || "-")}</td>
        <td>${esc(row.approver_org_name || "-")}</td>
        <td>${esc(formatNumber(row.item_count || 0))}</td>
      </tr>
    `)
    .join("");
}

function renderRows(rows: ReportRow[]): void {
  renderTableHead();
  if (isEstimateSummaryMode()) {
    renderEstimateSummaryRows(rows);
    return;
  }
  if (isBalanceMode()) {
    renderBalanceRows(rows);
    return;
  }
  const body = document.getElementById("rpt-mr-table-body");
  if (!body) return;
  if (!rows.length) {
    body.innerHTML = `<tr><td colspan="${MATERIAL_REQUEST_ITEM_TABLE_COLSPAN}" class="center-text" style="padding:24px;color:#64748b;">درخواستی برای فیلترهای فعلی پیدا نشد.</td></tr>`;
    return;
  }
  const offset = Math.max(0, (materialRequestReportState.page - 1) * materialRequestReportState.pageSize);
  body.innerHTML = rows
    .map((row, idx) => {
      const requestId = Number(row.request_id || 0);
      return `
        <tr>
          <td>${formatNumber(offset + idx + 1)}</td>
          <td><span class="reports-mr-item-code">${esc(row.material_code || "-")}</span></td>
          <td class="reports-mr-material-title"><strong>${esc(materialTitle(row))}</strong></td>
          <td>${esc(row.category || "-")}</td>
          <td>${esc(row.main_group || "-")}</td>
          <td class="reports-mr-spec-text">${esc(materialSpecs(row))}</td>
          <td>${esc(row.unit || "-")}</td>
          <td>${esc(quantityText(row, "requested_quantity", "requested_quantity_text"))}</td>
          <td>${esc(quantityText(row, "approved_quantity", "approved_quantity_text"))}</td>
          <td class="reports-mr-location-text">${esc(row.usage_block || "-")}</td>
          <td class="reports-mr-location-text">${esc(row.work_package || "-")}</td>
          <td>${esc(row.item_review_result_label || "-")}</td>
          <td style="font-family:monospace;">${esc(row.request_no || "-")}</td>
          <td>${esc(formatShamsiDate(row.request_date) || "-")}</td>
          <td>${esc(row.request_kind_label || requestKindLabel(row.request_kind))}</td>
          <td>${esc(row.project_code || "-")}</td>
          <td>${esc(row.organization_name || "-")}</td>
          <td>${esc(row.contract_number || "-")}</td>
          <td><span class="reports-status-pill">${esc(row.status_label || statusLabel(row.status_code))}</span></td>
          <td>${esc(row.approver_org_name || "-")}</td>
          <td>
            <button class="reports-mini-btn" type="button" data-report-action="mr-open" data-request-id="${requestId}" title="مشاهده / چاپ">
              <span class="material-icons-round">open_in_new</span>
            </button>
          </td>
        </tr>`;
    })
    .join("");
}

export async function loadMaterialRequestReport(): Promise<void> {
  const requestSeq = ++materialRequestReportState.requestSeq;
  materialRequestReportState.abortController?.abort();
  const controller = new AbortController();
  materialRequestReportState.abortController = controller;
  materialRequestReportState.pageSize = pageSize();
  renderLoading();
  try {
    const url = isEstimateSummaryMode()
      ? materialEstimateSummaryUrl(materialEstimateSummaryQueryParams())
      : (isBalanceMode() ? materialBalanceUrl(materialBalanceQueryParams()) : materialRequestListUrl(materialRequestQueryParams()));
    const body = await readJsonResponse(
      await fetchWithAuth(url, { signal: controller.signal }),
      isEstimateSummaryMode() ? "اجرای گزارش برآورد مصالح ناموفق بود" : "اجرای گزارش درخواست مصالح ناموفق بود",
    );
    if (requestSeq !== materialRequestReportState.requestSeq) return;
    materialRequestReportState.rows = asArray<ReportRow>(body.data);
    materialRequestReportState.total = Number(body.total || materialRequestReportState.rows.length || 0);
    materialRequestReportState.loaded = true;
    materialRequestReportState.dirty = false;
    updateKpiLabels();
    renderKpis(materialRequestReportState.rows, materialRequestReportState.total);
    renderRows(materialRequestReportState.rows);
    renderPagination();
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") return;
    console.error(error);
    toast(error instanceof Error ? error.message : "اجرای گزارش مصالح ناموفق بود.", "error");
    const body = document.getElementById("rpt-mr-table-body");
    const colspan = currentTableColspan();
    if (body) body.innerHTML = `<tr><td colspan="${colspan}" class="center-text" style="padding:24px;color:#b91c1c;">بارگذاری گزارش مصالح ناموفق بود.</td></tr>`;
  } finally {
    if (materialRequestReportState.abortController === controller) materialRequestReportState.abortController = null;
  }
}

export function markMaterialRequestReportPending(
  message = "فیلترها تغییر کرده‌اند؛ برای نمایش جدول، اجرای گزارش را بزنید.",
): void {
  materialRequestReportState.abortController?.abort();
  materialRequestReportState.abortController = null;
  materialRequestReportState.requestSeq += 1;
  materialRequestReportState.rows = [];
  materialRequestReportState.total = 0;
  materialRequestReportState.page = 1;
  materialRequestReportState.pageSize = pageSize();
  materialRequestReportState.loaded = false;
  materialRequestReportState.dirty = true;
  updateMaterialReportModeUi();
  updateKpiLabels();
  renderKpis([], 0);
  renderPending(message);
}

export function resetMaterialRequestReportPage(): void {
  materialRequestReportState.page = 1;
}

export function setMaterialRequestReportMode(mode: string): void {
  const normalized = mode === "estimate-summary" ? "estimate-summary" : (mode === "balance" ? "balance" : "requests");
  if (materialRequestReportState.mode === normalized) return;
  materialRequestReportState.mode = normalized;
  resetMaterialRequestReportPage();
  markMaterialRequestReportPending(
    normalized === "estimate-summary"
      ? "زیرگزارش برآورد تجمیعی انتخاب شد؛ برای نمایش جدول، اجرای گزارش را بزنید."
      : (normalized === "balance"
        ? "زیرگزارش بالانس مصالح انتخاب شد؛ برای نمایش اختلاف مصرف و درخواست، اجرای گزارش را بزنید."
        : "زیرگزارش درخواست مصالح انتخاب شد؛ برای نمایش جدول، اجرای گزارش را بزنید."),
  );
}

export function isMaterialRequestReportLoaded(): boolean {
  return materialRequestReportState.loaded && !materialRequestReportState.dirty;
}

export function moveMaterialRequestReportPage(direction: "prev" | "next"): boolean {
  const pages = Math.max(1, Math.ceil((materialRequestReportState.total || 0) / (materialRequestReportState.pageSize || 50)));
  if (direction === "prev" && materialRequestReportState.page > 1) {
    materialRequestReportState.page -= 1;
    return true;
  }
  if (direction === "next" && materialRequestReportState.page < pages) {
    materialRequestReportState.page += 1;
    return true;
  }
  return false;
}

export async function exportMaterialRequestReportXlsx(): Promise<void> {
  try {
    const xlsx = await ensureXlsx();
    const exportLimit = 500;
    const allRows: ReportRow[] = [];
    let total = 0;
    for (let skip = 0; ; skip += exportLimit) {
      const response = await fetchWithAuth(
        isEstimateSummaryMode()
          ? materialEstimateSummaryUrl(materialEstimateSummaryQueryParams(exportLimit, skip))
          : (isBalanceMode() ? materialBalanceUrl(materialBalanceQueryParams(exportLimit, skip)) : materialRequestListUrl(materialRequestQueryParams(exportLimit, skip))),
      );
      const body = await readJsonResponse(response, "بارگذاری داده Excel مصالح ناموفق بود");
      const pageRows = asArray<ReportRow>(body.data);
      allRows.push(...pageRows);
      total = Number(body.total || allRows.length || 0);
      if (!pageRows.length || allRows.length >= total) break;
    }
    const rows = isEstimateSummaryMode()
      ? allRows.map(estimateSummaryRowToExport)
      : (isBalanceMode() ? allRows.map(balanceRowToExport) : allRows.map(rowToExport));
    const workbook = xlsx.utils.book_new();
    xlsx.utils.book_append_sheet(workbook, xlsx.utils.json_to_sheet(rows), isEstimateSummaryMode() ? "MaterialEstimates" : (isBalanceMode() ? "MaterialBalance" : "MaterialRequests"));
    const filePrefix = isEstimateSummaryMode() ? "MaterialEstimates_Summary" : (isBalanceMode() ? "MaterialBalance_Report" : "MaterialRequests_Report");
    xlsx.writeFile(workbook, `${filePrefix}_${formatShamsiDateForFileName(new Date())}.xlsx`);
  } catch (error) {
    console.error(error);
    toast(error instanceof Error ? error.message : "خروجی Excel مصالح ناموفق بود.", "error");
  }
}

export async function exportMaterialRequestReportCsv(): Promise<void> {
  try {
    const filePrefix = isEstimateSummaryMode() ? "MaterialEstimates_Summary" : (isBalanceMode() ? "MaterialBalance_Report" : "MaterialRequests_Report");
    await downloadBlobFromUrl(
      isEstimateSummaryMode() ? materialEstimateSummaryCsvUrl() : (isBalanceMode() ? materialBalanceCsvUrl() : materialRequestCsvUrl()),
      `${filePrefix}_${formatShamsiDateForFileName(new Date())}.csv`,
    );
  } catch (error) {
    console.error(error);
    toast(error instanceof Error ? error.message : "خروجی CSV مصالح ناموفق بود.", "error");
  }
}

export function openMaterialRequestPrintPreview(requestId: number): void {
  if (!requestId) return;
  window.open(`/api/v1/material-requests/${Number(requestId)}/print-preview`, "_blank", "noopener,noreferrer");
}
