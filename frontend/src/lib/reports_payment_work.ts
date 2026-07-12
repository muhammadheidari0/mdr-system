import { formatShamsiDateForFileName } from "./persian_datetime";
import { downloadBlobFromUrl, ensureXlsx, fetchWithAuth, readJsonResponse } from "./reports_api";
import {
  asArray,
  asRecord,
  buildSearchParams,
  esc,
  formatCell,
  formatNumber,
  isAbortError,
  selectedValue,
  setSelectOptions,
  setText,
  toast,
} from "./reports_dom";
import { loadSiteLogCatalog } from "./reports_site_log";
import { siteLogReportState, type ReportColumn, type ReportPagination, type ReportRow } from "./reports_state";

interface PaymentWorkReportState {
  columns: ReportColumn[];
  rows: ReportRow[];
  summary: ReportRow;
  pagination: ReportPagination;
  visibleColumns: Set<string>;
  loaded: boolean;
  dirty: boolean;
  requestSeq: number;
  abortController: AbortController | null;
}

const PAYMENT_COLUMN_LABELS: Record<string, string> = {
  project_code: "پروژه",
  discipline_code: "دیسپلین",
  organization_name: "سازمان",
  contract_number: "قرارداد",
  contract_subject: "موضوع قرارداد",
  activity_code: "کد فعالیت",
  activity_title: "فعالیت",
  payment_item_code: "کد BOQ",
  payment_item_title: "آیتم BOQ",
  payment_unit: "واحد BOQ",
  supervisor_unit: "واحد تاییدی",
  contract_quantity: "مقدار پیمان",
  verified_quantity: "کارکرد تا امروز",
  item_verified_quantity: "مقدار تجمعی آیتم",
  remaining_quantity: "مانده پیمان",
  progress_pct: "درصد کارکرد",
  unit_rate: "نرخ",
  gross_amount: "مبلغ ناخالص",
  measurement_status: "وضعیت کنترل پروژه",
  activity_count: "فعالیت تاییدشده",
  source_log_count: "گزارش منبع",
  warning_count: "تعداد هشدار",
  warnings: "هشدار",
};

const PAYMENT_NUMERIC_COLUMNS = new Set([
  "contract_quantity",
  "verified_quantity",
  "item_verified_quantity",
  "remaining_quantity",
  "progress_pct",
  "unit_rate",
  "gross_amount",
  "activity_count",
  "source_log_count",
  "warning_count",
]);

const PAYMENT_DEFAULT_COLUMNS = [
  "project_code",
  "contract_number",
  "payment_item_code",
  "payment_item_title",
  "payment_unit",
  "contract_quantity",
  "verified_quantity",
  "remaining_quantity",
  "progress_pct",
  "unit_rate",
  "gross_amount",
  "activity_count",
  "warnings",
];

const WARNING_LABELS: Record<string, string> = {
  UNIT_MISMATCH: "اختلاف واحد",
  MISSING_RATE: "نرخ ثبت نشده",
  MISSING_VERIFIED_QUANTITY: "مقدار تاییدی ندارد",
  MISSING_BOQ_ITEM: "بدون BOQ",
  UNVERIFIED_ACTIVITY: "تایید نشده",
  INACTIVE_BOQ_ITEM: "BOQ غیرفعال",
  OVER_CONTRACT_QUANTITY: "عبور از مقدار پیمان",
};

const paymentWorkReportState: PaymentWorkReportState = {
  columns: [],
  rows: [],
  summary: {},
  pagination: { page: 1, page_size: 50, total: 0, pages: 1 },
  visibleColumns: new Set<string>(),
  loaded: false,
  dirty: false,
  requestSeq: 0,
  abortController: null,
};

function normalizeColumns(columns: ReportColumn[]): ReportColumn[] {
  return columns.map((column) => ({
    ...column,
    label: PAYMENT_COLUMN_LABELS[column.key] || column.label || column.key,
    type: PAYMENT_NUMERIC_COLUMNS.has(column.key) ? "number" : column.type || "text",
  }));
}

function pageSize(): number {
  const parsed = Number(selectedValue("rpt-payment-page-size") || paymentWorkReportState.pagination.page_size || 50);
  return Number.isFinite(parsed) && parsed > 0 ? Math.min(parsed, 5000) : 50;
}

function queryParams(includePagination = true): Record<string, unknown> {
  const params: Record<string, unknown> = {
    group_by: "boq_item",
    project_code: selectedValue("rpt-payment-project") || undefined,
    discipline_code: selectedValue("rpt-payment-discipline") || undefined,
    organization_id: selectedValue("rpt-payment-organization") || undefined,
    organization_contract_id: selectedValue("rpt-payment-contract") || undefined,
    measurement_status: selectedValue("rpt-payment-measurement-status") || undefined,
    date_from: selectedValue("rpt-payment-date-from") || undefined,
    date_to: selectedValue("rpt-payment-date-to") || undefined,
    search: selectedValue("rpt-payment-search") || undefined,
  };
  if (includePagination) {
    params.page = paymentWorkReportState.pagination.page || 1;
    params.page_size = pageSize();
  }
  return params;
}

function reportUrl(format: "json" | "csv" = "json", includePagination = true): string {
  const path =
    format === "csv" ? "/api/v1/project-control/payment-work-report.csv" : "/api/v1/project-control/payment-work-report";
  const query = buildSearchParams(queryParams(includePagination));
  return `${path}${query ? `?${query}` : ""}`;
}

function warningText(value: unknown): string {
  const codes = String(value || "")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  if (!codes.length) return "-";
  return codes.map((code) => WARNING_LABELS[code] || code).join("، ");
}

function paymentCell(column: ReportColumn, row: ReportRow): string {
  if (column.key === "warnings") return warningText(row[column.key]);
  return formatCell(column, row);
}

function initializeVisibleColumns(): void {
  if (paymentWorkReportState.visibleColumns.size) return;
  const available = new Set(paymentWorkReportState.columns.map((column) => column.key));
  PAYMENT_DEFAULT_COLUMNS.filter((key) => available.has(key)).forEach((key) => paymentWorkReportState.visibleColumns.add(key));
  if (!paymentWorkReportState.visibleColumns.size) {
    paymentWorkReportState.columns.slice(0, 10).forEach((column) => paymentWorkReportState.visibleColumns.add(column.key));
  }
}

function visibleColumns(): ReportColumn[] {
  initializeVisibleColumns();
  return paymentWorkReportState.columns.filter((column) => paymentWorkReportState.visibleColumns.has(column.key));
}

function renderColumnMenu(): void {
  const menu = document.getElementById("rpt-payment-column-menu");
  if (!menu) return;
  initializeVisibleColumns();
  menu.innerHTML = paymentWorkReportState.columns
    .map((column) => {
      const checked = paymentWorkReportState.visibleColumns.has(column.key) ? "checked" : "";
      return `<label><input type="checkbox" ${checked} data-report-action="payment-toggle-column" data-column-key="${esc(column.key)}"> ${esc(column.label || column.key)}</label>`;
    })
    .join("");
}

function renderKpis(summary: ReportRow = {}): void {
  setText("rpt-payment-kpi-total", formatNumber(summary.total || 0));
  setText("rpt-payment-kpi-source", formatNumber(summary.activity_line_count || 0));
  setText("rpt-payment-kpi-boq", formatNumber(summary.boq_item_count || 0));
  setText("rpt-payment-kpi-quantity", formatNumber(summary.verified_quantity || 0));
  setText("rpt-payment-kpi-amount", formatNumber(summary.gross_amount || 0));
  setText("rpt-payment-kpi-warnings", formatNumber(summary.warning_count || 0));
  setText("rpt-payment-kpi-missing-boq", formatNumber(summary.missing_boq_count || 0));
  setText("rpt-payment-kpi-unit-mismatch", formatNumber(summary.unit_mismatch_count || 0));
}

function renderPagination(): void {
  const pagination = paymentWorkReportState.pagination;
  setText("rpt-payment-page-label", `صفحه ${formatNumber(pagination.page || 1)} از ${formatNumber(pagination.pages || 1)}`);
  setText("rpt-payment-result-meta", `${formatNumber(pagination.total || 0)} ردیف`);
}

function renderPending(message = "برای بارگذاری جدول کارکرد، گزارش را اجرا کنید."): void {
  const head = document.getElementById("rpt-payment-table-head");
  const body = document.getElementById("rpt-payment-table-body");
  if (head) head.innerHTML = "<tr><th>آماده اجرا</th></tr>";
  if (body) {
    body.innerHTML = `<tr><td class="center-text" style="padding:24px;color:#64748b;">${esc(message)}</td></tr>`;
  }
  setText("rpt-payment-result-meta", "آماده اجرا");
  setText("rpt-payment-page-label", "صفحه 1 از 1");
}

function renderLoading(): void {
  const body = document.getElementById("rpt-payment-table-body");
  if (body) body.innerHTML = '<tr><td class="center-text" style="padding:24px;color:#64748b;">در حال بارگذاری...</td></tr>';
}

function renderTable(): void {
  const head = document.getElementById("rpt-payment-table-head");
  const body = document.getElementById("rpt-payment-table-body");
  if (!head || !body) return;
  const columns = visibleColumns();
  head.innerHTML = `<tr>${columns.map((column) => `<th>${esc(column.label || column.key)}</th>`).join("")}</tr>`;
  if (!paymentWorkReportState.rows.length) {
    const unverifiedCount = Number(paymentWorkReportState.summary.unverified_source_count || 0);
    const message = unverifiedCount > 0
      ? "برای محاسبه کارکرد قابل پرداخت، ردیف‌های آماده را در رسیدگی کارکرد BOQ تایید نهایی کنید. برای بررسی مقادیر ثبت‌شده، فیلتر وضعیت اندازه‌گیری را روی «اندازه‌گیری شده» بگذارید."
      : "کارکرد قابل محاسبه‌ای برای فیلترهای فعلی وجود ندارد.";
    body.innerHTML = `<tr><td colspan="${Math.max(columns.length, 1)}" class="center-text" style="padding:24px;color:#64748b;">${esc(message)}</td></tr>`;
    return;
  }
  body.innerHTML = paymentWorkReportState.rows
    .map(
      (row) => `
        <tr>
          ${columns
            .map((column) => {
              const className =
                column.key === "activity_title" || column.key === "payment_item_title" || column.key === "contract_subject"
                  ? ' class="reports-payment-text-cell"'
                  : "";
              return `<td${className}>${esc(paymentCell(column, row))}</td>`;
            })
            .join("")}
        </tr>`,
    )
    .join("");
}

function setCatalogOptionsFromSiteLogCatalog(): void {
  const catalog = siteLogReportState.catalog || {};
  setSelectOptions(
    document.getElementById("rpt-payment-project"),
    asArray<ReportRow>(catalog.projects),
    "همه پروژه‌ها",
    (row) => row.code,
    (row) => `${row.code || ""} - ${row.name || row.code || ""}`,
  );
  setSelectOptions(
    document.getElementById("rpt-payment-discipline"),
    asArray<ReportRow>(catalog.disciplines),
    "همه دیسیپلین‌ها",
    (row) => row.code,
    (row) => `${row.code || ""} - ${row.name || row.code || ""}`,
  );
  setSelectOptions(
    document.getElementById("rpt-payment-organization"),
    asArray<ReportRow>(catalog.organizations),
    "همه سازمان‌ها",
    (row) => row.id,
    (row) => row.name || row.id,
  );
  refreshPaymentWorkContractOptions();
}

export async function fillPaymentWorkReportCatalogs(): Promise<void> {
  await loadSiteLogCatalog();
  setCatalogOptionsFromSiteLogCatalog();
}

export function refreshPaymentWorkContractOptions(): void {
  const catalog = siteLogReportState.catalog || {};
  const selectedOrg = selectedValue("rpt-payment-organization");
  const organizations = asArray<ReportRow & { contracts?: ReportRow[] }>(catalog.organizations);
  const contracts = selectedOrg
    ? asArray<ReportRow>(organizations.find((row) => String(row.id || "") === selectedOrg)?.contracts)
    : organizations.flatMap((row) =>
        asArray<ReportRow>(row.contracts).map((contract) => ({ ...contract, organization_name: row.name })),
      );
  setSelectOptions(
    document.getElementById("rpt-payment-contract"),
    contracts,
    "همه قراردادها",
    (row) => row.id,
    (row) => {
      const number = String(row.contract_number || row.id || "").trim();
      const subject = String(row.subject || "").trim();
      const org = String(row.organization_name || "").trim();
      return [number, subject, org].filter(Boolean).join(" - ");
    },
  );
}

export async function loadPaymentWorkReport(): Promise<void> {
  const requestSeq = ++paymentWorkReportState.requestSeq;
  paymentWorkReportState.abortController?.abort();
  const controller = new AbortController();
  paymentWorkReportState.abortController = controller;
  paymentWorkReportState.pagination.page_size = pageSize();
  await fillPaymentWorkReportCatalogs().catch((error: unknown) => console.warn(error));
  if (requestSeq !== paymentWorkReportState.requestSeq) return;
  renderLoading();
  try {
    const body = await readJsonResponse(
      await fetchWithAuth(reportUrl("json", true), { signal: controller.signal }),
      "اجرای گزارش کارکرد ناموفق بود",
    );
    if (requestSeq !== paymentWorkReportState.requestSeq) return;
    paymentWorkReportState.columns = normalizeColumns(asArray<ReportColumn>(body.columns));
    paymentWorkReportState.rows = asArray<ReportRow>(body.data);
    paymentWorkReportState.summary = asRecord(body.summary);
    paymentWorkReportState.pagination = {
      ...paymentWorkReportState.pagination,
      ...asRecord(body.pagination),
    };
    paymentWorkReportState.loaded = true;
    paymentWorkReportState.dirty = false;
    renderKpis(paymentWorkReportState.summary);
    renderColumnMenu();
    renderTable();
    renderPagination();
  } catch (error) {
    if (isAbortError(error) || requestSeq !== paymentWorkReportState.requestSeq) return;
    console.error(error);
    toast(error instanceof Error ? error.message : "اجرای گزارش کارکرد ناموفق بود.", "error");
    const body = document.getElementById("rpt-payment-table-body");
    if (body) {
      body.innerHTML =
        '<tr><td class="center-text" style="padding:24px;color:#b91c1c;">بارگذاری گزارش کارکرد ناموفق بود.</td></tr>';
    }
  } finally {
    if (paymentWorkReportState.abortController === controller) paymentWorkReportState.abortController = null;
  }
}

export function markPaymentWorkReportPending(message = "فیلترهای گزارش کارکرد تغییر کرده‌اند؛ برای نمایش جدول، اجرای گزارش را بزنید."): void {
  paymentWorkReportState.abortController?.abort();
  paymentWorkReportState.abortController = null;
  paymentWorkReportState.requestSeq += 1;
  paymentWorkReportState.rows = [];
  paymentWorkReportState.summary = {};
  paymentWorkReportState.pagination = { ...paymentWorkReportState.pagination, page: 1, total: 0, pages: 1 };
  paymentWorkReportState.loaded = false;
  paymentWorkReportState.dirty = true;
  renderKpis({});
  renderPending(message);
}

export function resetPaymentWorkReportPage(): void {
  paymentWorkReportState.pagination.page = 1;
}

export function isPaymentWorkReportLoaded(): boolean {
  return paymentWorkReportState.loaded && !paymentWorkReportState.dirty;
}

export function movePaymentWorkReportPage(direction: "prev" | "next"): boolean {
  const current = paymentWorkReportState.pagination.page || 1;
  const pages = paymentWorkReportState.pagination.pages || 1;
  if (direction === "prev" && current > 1) {
    paymentWorkReportState.pagination.page = current - 1;
    return true;
  }
  if (direction === "next" && current < pages) {
    paymentWorkReportState.pagination.page = current + 1;
    return true;
  }
  return false;
}

export function togglePaymentWorkColumn(key: string, checked: boolean): void {
  if (!key) return;
  if (checked) paymentWorkReportState.visibleColumns.add(key);
  else paymentWorkReportState.visibleColumns.delete(key);
  renderTable();
}

export async function exportPaymentWorkReportCsv(): Promise<void> {
  await downloadBlobFromUrl(reportUrl("csv", false), `Payment_Work_Report_${formatShamsiDateForFileName(new Date())}.csv`);
}

export async function exportPaymentWorkReportXlsx(): Promise<void> {
  try {
    const xlsx = await ensureXlsx();
    const params = { ...queryParams(true), page: 1, page_size: 5000 };
    const response = await fetchWithAuth(`/api/v1/project-control/payment-work-report?${buildSearchParams(params)}`);
    const body = await readJsonResponse(response, "بارگذاری داده Excel کارکرد ناموفق بود");
    const columns = normalizeColumns(asArray<ReportColumn>(body.columns));
    const rows = asArray<ReportRow>(body.data).map((row) => {
      const output: ReportRow = {};
      columns.forEach((column) => {
        output[column.label || column.key] = paymentCell(column, row);
      });
      return output;
    });
    const workbook = xlsx.utils.book_new();
    xlsx.utils.book_append_sheet(workbook, xlsx.utils.json_to_sheet(rows), "PaymentWork");
    xlsx.writeFile(workbook, `Payment_Work_Report_${formatShamsiDateForFileName(new Date())}.xlsx`);
    const pagination = asRecord(body.pagination);
    if (Number(pagination.total || 0) > rows.length) {
      toast("برای Excel حداکثر ۵۰۰۰ ردیف اول صادر شد؛ خروجی CSV شامل همه ردیف‌های فیلترشده است.", "warning");
    }
  } catch (error) {
    console.error(error);
    toast(error instanceof Error ? error.message : "خروجی Excel کارکرد ناموفق بود.", "error");
  }
}
