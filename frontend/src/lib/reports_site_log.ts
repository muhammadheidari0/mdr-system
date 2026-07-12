import { formatShamsiDate, formatShamsiDateForFileName } from "./persian_datetime";
import { downloadBlobFromUrl, ensureXlsx, fetchWithAuth, getJson, readJsonResponse } from "./reports_api";
import {
  asArray,
  asRecord,
  buildSearchParams,
  csvEscape,
  downloadTextFile,
  esc,
  formatCell,
  formatNumber,
  isAbortError,
  selectedValue,
  setSelectOptions,
  setText,
  toast,
} from "./reports_dom";
import {
  normalizeReportSection,
  resetSiteLogSection,
  SITE_LOG_DEFAULT_COLUMNS_BY_SECTION,
  SITE_LOG_REPORT_SECTION_LABELS,
  siteLogReportState,
  type ReportColumn,
  type ReportRow,
} from "./reports_state";

interface CacheWindow {
  CACHE?: {
    projects?: ReportRow[];
    disciplines?: ReportRow[];
  };
}

const STATUS_LABELS: Record<string, string> = {
  DRAFT: "پیش‌نویس",
  SUBMITTED: "ارسال‌شده",
  RETURNED: "برگشت‌شده",
  VERIFIED: "تاییدشده",
};

const LOG_TYPE_LABELS: Record<string, string> = {
  DAILY: "روزانه",
  WEEKLY: "هفتگی",
  SAFETY_INCIDENT: "حادثه ایمنی",
};

const KPI_LABELS: Record<string, Record<string, string>> = {
  general: {
    title: "گزارش عمومی کارگاهی",
    total: "کل گزارش‌ها",
    manpower: "نفرات تاییدی",
    equipment: "تجهیزات تاییدی",
    progress: "میانگین پیشرفت تاییدی",
    delta: "اختلاف تایید با اعلام",
  },
  manpower: {
    title: "گزارش نفرات کارگاهی",
    total: "ردیف نفرات",
    manpower: "تعداد تاییدی",
    equipment: "ساعت تاییدی",
    progress: "تعداد اعلامی",
    delta: "اختلاف تعداد",
  },
  equipment: {
    title: "گزارش تجهیزات کارگاهی",
    total: "ردیف تجهیزات",
    manpower: "تعداد تاییدی",
    equipment: "ساعت تاییدی",
    progress: "تعداد اعلامی",
    delta: "اختلاف تعداد",
  },
  material: {
    title: "گزارش مصالح کارگاهی",
    total: "ردیف مصالح",
    manpower: "مصرفی",
    equipment: "تجمعی",
    progress: "پیوست ردیف‌ها",
    delta: "کنترل انبار",
  },
  activity: {
    title: "گزارش فعالیت‌های کارگاهی",
    total: "ردیف فعالیت",
    manpower: "تعداد نفرات",
    equipment: "میانگین پیشرفت تاییدی",
    progress: "پیشرفت اعلامی",
    delta: "اختلاف پیشرفت",
  },
  issue: {
    title: "گزارش موانع / ریسک‌های کارگاهی",
    total: "ردیف موانع",
    manpower: "دارای نظر مشاور",
    equipment: "پیوست ردیف‌ها",
    progress: "باز",
    delta: "بدون نظر مشاور",
  },
};

function cacheRows(key: "projects" | "disciplines"): ReportRow[] {
  const cache = (window as unknown as CacheWindow).CACHE || {};
  return asArray<ReportRow>(cache[key]);
}

export function fillProjectAndDisciplineSelects(): void {
  const projects = cacheRows("projects");
  const disciplines = cacheRows("disciplines");
  ["rpt-project", "rpt-site-project"].forEach((id) => {
    const select = document.getElementById(id);
    if (!(select instanceof HTMLSelectElement) || select.options.length > 1) return;
    setSelectOptions(
      select,
      projects,
      id === "rpt-project" ? "همه" : "همه پروژه‌ها",
      (row) => row.code || row.project_code,
      (row) => {
        const code = String(row.code || row.project_code || "").trim();
        const name = String(row.project_name || row.name_e || row.name_p || row.name || code).trim();
        return `${code} - ${name}`;
      },
    );
  });
  ["rpt-discipline", "rpt-site-discipline"].forEach((id) => {
    const select = document.getElementById(id);
    if (!(select instanceof HTMLSelectElement) || select.options.length > 1) return;
    setSelectOptions(
      select,
      disciplines,
      id === "rpt-discipline" ? "همه" : "همه دیسیپلین‌ها",
      (row) => row.code || row.discipline_code,
      (row) => {
        const code = String(row.code || row.discipline_code || "").trim();
        const name = String(row.name_e || row.name_p || row.name || code).trim();
        return `${code} - ${name}`;
      },
    );
  });
}

export function fillCatalogSelects(): void {
  fillProjectAndDisciplineSelects();
}

function statusLabel(code: unknown): string {
  const key = String(code || "").trim().toUpperCase();
  return STATUS_LABELS[key] || String(code || "-");
}

function logTypeLabel(code: unknown): string {
  const key = String(code || "").trim().toUpperCase();
  return LOG_TYPE_LABELS[key] || String(code || "-");
}

export async function loadSiteLogCatalog(): Promise<ReportRow> {
  if (siteLogReportState.catalog) return siteLogReportState.catalog as ReportRow;
  const body = await getJson("/api/v1/site-logs/catalog", "بارگذاری کاتالوگ گزارش کارگاهی ناموفق بود");
  siteLogReportState.catalog = body;
  fillSiteLogCatalogSelects();
  return body;
}

export function fillSiteLogCatalogSelects(): void {
  const catalog = siteLogReportState.catalog || {};
  if (asArray<ReportRow>(catalog.projects).length) {
    setSelectOptions(
      document.getElementById("rpt-site-project"),
      asArray<ReportRow>(catalog.projects),
      "همه پروژه‌ها",
      (row) => row.code,
      (row) => `${row.code || ""} - ${row.name || row.code || ""}`,
    );
  }
  if (asArray<ReportRow>(catalog.disciplines).length) {
    setSelectOptions(
      document.getElementById("rpt-site-discipline"),
      asArray<ReportRow>(catalog.disciplines),
      "همه دیسیپلین‌ها",
      (row) => row.code,
      (row) => `${row.code || ""} - ${row.name || row.code || ""}`,
    );
  }
  setSelectOptions(
    document.getElementById("rpt-site-organization"),
    asArray<ReportRow>(catalog.organizations),
    "همه سازمان‌ها",
    (row) => row.id,
    (row) => row.name || row.id,
  );
  refreshSiteLogContractOptions();
}

export function refreshSiteLogContractOptions(): void {
  const catalog = siteLogReportState.catalog || {};
  const selectedOrg = selectedValue("rpt-site-organization");
  const organizations = asArray<ReportRow & { contracts?: ReportRow[] }>(catalog.organizations);
  const contracts = selectedOrg
    ? asArray<ReportRow>(organizations.find((row) => String(row.id || "") === selectedOrg)?.contracts)
    : organizations.flatMap((row) =>
        asArray<ReportRow>(row.contracts).map((contract) => ({ ...contract, organization_name: row.name })),
      );
  setSelectOptions(
    document.getElementById("rpt-site-contract"),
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

function siteLogFilters(): Record<string, unknown> {
  return {
    project_code: selectedValue("rpt-site-project") || undefined,
    discipline_code: selectedValue("rpt-site-discipline") || undefined,
    organization_id: selectedValue("rpt-site-organization") || undefined,
    organization_contract_id: selectedValue("rpt-site-contract") || undefined,
    log_type: selectedValue("rpt-site-log-type") || undefined,
    status_code: selectedValue("rpt-site-status") || undefined,
    log_date_from: selectedValue("rpt-site-date-from") || undefined,
    log_date_to: selectedValue("rpt-site-date-to") || undefined,
    search: selectedValue("rpt-site-search") || undefined,
  };
}

function siteLogPageSize(): number {
  const parsed = Number(selectedValue("rpt-site-page-size") || siteLogReportState.pagination.page_size || 50);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 50;
}

function siteLogTableParams(includePagination = true): Record<string, unknown> {
  const params: Record<string, unknown> = {
    ...siteLogFilters(),
    report_section: siteLogReportState.section || "general",
    sort_by: siteLogReportState.sortBy,
    sort_dir: siteLogReportState.sortDir,
  };
  if (includePagination) {
    params.page = siteLogReportState.pagination.page || 1;
    params.page_size = siteLogPageSize();
  }
  return params;
}

function siteLogTableUrl(format: "json" | "csv" = "json", includePagination = true, absolute = false): string {
  const path = format === "csv" ? "/api/v1/site-logs/reports/table.csv" : "/api/v1/site-logs/reports/table";
  const query = buildSearchParams(siteLogTableParams(includePagination));
  const url = `${path}${query ? `?${query}` : ""}`;
  return absolute ? new URL(url, window.location.origin).toString() : url;
}

function summaryValue(summary: ReportRow, key: string): unknown {
  return summary[key];
}

export function renderSiteLogKpis(summary: ReportRow = {}): void {
  const section = siteLogReportState.section || "general";
  const labels = KPI_LABELS[section] || KPI_LABELS.general;
  setText("rpt-site-section-title", labels.title);
  setText("rpt-site-kpi-total-label", labels.total);
  setText("rpt-site-kpi-draft-label", "پیش‌نویس");
  setText("rpt-site-kpi-submitted-label", "ارسال‌شده");
  setText("rpt-site-kpi-verified-label", "تاییدشده");
  setText("rpt-site-kpi-manpower-label", labels.manpower);
  setText("rpt-site-kpi-equipment-label", labels.equipment);
  setText("rpt-site-kpi-progress-label", labels.progress);
  setText("rpt-site-kpi-delta-label", labels.delta);

  setText("rpt-site-kpi-total", formatNumber(summaryValue(summary, "total") || 0));
  setText("rpt-site-kpi-draft", formatNumber(summaryValue(summary, "draft") || 0));
  setText("rpt-site-kpi-submitted", formatNumber(summaryValue(summary, "submitted") || 0));
  setText("rpt-site-kpi-verified", formatNumber(summaryValue(summary, "verified") || 0));
  if (section === "manpower" || section === "equipment") {
    setText("rpt-site-kpi-manpower", formatNumber(summaryValue(summary, "verified_count") || 0));
    setText("rpt-site-kpi-equipment", formatNumber(summaryValue(summary, "verified_hours") || 0));
    setText("rpt-site-kpi-progress", formatNumber(summaryValue(summary, "claimed_count") || 0));
    setText("rpt-site-kpi-delta", formatNumber(summaryValue(summary, "count_delta") || 0));
    return;
  }
  if (section === "material") {
    setText("rpt-site-kpi-manpower", formatNumber(summaryValue(summary, "consumed_quantity") || 0));
    setText("rpt-site-kpi-equipment", formatNumber(summaryValue(summary, "cumulative_quantity") || 0));
    setText("rpt-site-kpi-progress", formatNumber(summaryValue(summary, "row_attachment_count") || 0));
    setText("rpt-site-kpi-delta", "درخواست مصالح");
    return;
  }
  if (section === "activity") {
    setText("rpt-site-kpi-manpower", formatNumber(summaryValue(summary, "personnel_count") || 0));
    setText(
      "rpt-site-kpi-equipment",
      summaryValue(summary, "verified_avg_progress_pct") == null
        ? "-"
        : `${formatNumber(summaryValue(summary, "verified_avg_progress_pct"))}%`,
    );
    setText(
      "rpt-site-kpi-progress",
      summaryValue(summary, "claimed_avg_progress_pct") == null
        ? "-"
        : `${formatNumber(summaryValue(summary, "claimed_avg_progress_pct"))}%`,
    );
    setText(
      "rpt-site-kpi-delta",
      summaryValue(summary, "progress_delta_pct") == null
        ? "-"
        : `${formatNumber(summaryValue(summary, "progress_delta_pct"))}%`,
    );
    return;
  }
  if (section === "issue") {
    setText("rpt-site-kpi-manpower", formatNumber(summaryValue(summary, "issue_reviewed_count") || 0));
    setText("rpt-site-kpi-equipment", formatNumber(summaryValue(summary, "row_attachment_count") || 0));
    setText("rpt-site-kpi-progress", formatNumber(summaryValue(summary, "issue_open_count") || 0));
    setText("rpt-site-kpi-delta", formatNumber(summaryValue(summary, "issue_without_review_count") || 0));
    return;
  }
  setText(
    "rpt-site-kpi-manpower",
    formatNumber(summaryValue(summary, "verified_manpower_count") ?? summaryValue(summary, "claimed_manpower_count") ?? 0),
  );
  setText(
    "rpt-site-kpi-equipment",
    formatNumber(
      summaryValue(summary, "verified_equipment_count") ?? summaryValue(summary, "claimed_equipment_count") ?? 0,
    ),
  );
  setText(
    "rpt-site-kpi-progress",
    summaryValue(summary, "verified_avg_progress_pct") == null
      ? "-"
      : `${formatNumber(summaryValue(summary, "verified_avg_progress_pct"))}%`,
  );
  setText(
    "rpt-site-kpi-delta",
    summaryValue(summary, "progress_delta_pct") == null
      ? "-"
      : `${formatNumber(summaryValue(summary, "progress_delta_pct"))}%`,
  );
}

function initializeVisibleColumns(): void {
  if (siteLogReportState.visibleColumns.size) return;
  const available = new Set(siteLogReportState.columns.map((column) => column.key));
  const defaults = SITE_LOG_DEFAULT_COLUMNS_BY_SECTION[siteLogReportState.section] || SITE_LOG_DEFAULT_COLUMNS_BY_SECTION.general;
  defaults.filter((key) => available.has(key)).forEach((key) => siteLogReportState.visibleColumns.add(key));
}

export function renderSiteLogColumnMenu(): void {
  const menu = document.getElementById("rpt-site-column-menu");
  if (!menu) return;
  initializeVisibleColumns();
  menu.innerHTML = siteLogReportState.columns
    .filter((column) => column.key !== "log_id")
    .map((column) => {
      const checked = siteLogReportState.visibleColumns.has(column.key) ? "checked" : "";
      return `<label><input type="checkbox" ${checked} data-report-action="site-log-toggle-column" data-column-key="${esc(column.key)}"> ${esc(column.label || column.key)}</label>`;
    })
    .join("");
}

function sortIconFor(key: string): string {
  if (siteLogReportState.sortBy !== key) return "unfold_more";
  return siteLogReportState.sortDir === "asc" ? "arrow_upward" : "arrow_downward";
}

function visibleColumns(): ReportColumn[] {
  initializeVisibleColumns();
  return siteLogReportState.columns.filter((column) => siteLogReportState.visibleColumns.has(column.key));
}

export function renderSiteLogTable(): void {
  const head = document.getElementById("rpt-site-table-head");
  const body = document.getElementById("rpt-site-table-body");
  if (!head || !body) return;
  const columns = visibleColumns();
  head.innerHTML = `
    <tr>
      ${columns
        .map(
          (column) => `
            <th>
              <button class="reports-sort-btn" type="button" data-report-action="site-log-sort" data-sort-key="${esc(column.key)}">
                ${esc(column.label || column.key)}
                <span class="material-icons-round" style="font-size:16px;">${sortIconFor(column.key)}</span>
              </button>
            </th>`,
        )
        .join("")}
      <th>عملیات</th>
    </tr>`;

  if (!siteLogReportState.data.length) {
    body.innerHTML = `<tr><td colspan="${columns.length + 1}" class="center-text" style="padding:24px;color:#64748b;">ردیفی برای فیلترهای فعلی پیدا نشد.</td></tr>`;
    return;
  }

  body.innerHTML = siteLogReportState.data
    .map((row, rowIndex) => {
      const id = Number(row.log_id || row.id || 0);
      return `
        <tr>
          ${columns.map((column) => `<td>${esc(formatCell(column, row))}</td>`).join("")}
          <td>
            <div class="reports-row-actions">
              <button class="reports-mini-btn" type="button" data-report-action="site-log-open" data-log-id="${id}" data-row-index="${rowIndex}" title="مشاهده">
                <span class="material-icons-round">visibility</span>
              </button>
              <button class="reports-mini-btn" type="button" data-report-action="site-log-pdf" data-log-id="${id}" data-row-index="${rowIndex}" title="PDF">
                <span class="material-icons-round">picture_as_pdf</span>
              </button>
              <button class="reports-mini-btn" type="button" data-report-action="site-log-row-csv" data-log-id="${id}" data-row-index="${rowIndex}" title="CSV ردیف">
                <span class="material-icons-round">download</span>
              </button>
            </div>
          </td>
        </tr>`;
    })
    .join("");
}

function renderSiteLogPagination(): void {
  const page = siteLogReportState.pagination.page || 1;
  const pages = siteLogReportState.pagination.pages || 1;
  const total = siteLogReportState.pagination.total || 0;
  setText("rpt-site-page-label", `صفحه ${formatNumber(page)} از ${formatNumber(pages)}`);
  setText("rpt-site-result-meta", `${formatNumber(total)} ردیف`);
}

function renderSiteLogPending(message = "برای بارگذاری جدول، گزارش را اجرا کنید."): void {
  const head = document.getElementById("rpt-site-table-head");
  const body = document.getElementById("rpt-site-table-body");
  if (head) head.innerHTML = "<tr><th>آماده اجرا</th></tr>";
  if (body) {
    body.innerHTML = `<tr><td class="center-text" style="padding:24px;color:#64748b;">${esc(message)}</td></tr>`;
  }
  setText("rpt-site-result-meta", "آماده اجرا");
  setText("rpt-site-page-label", "صفحه 1 از 1");
}

function renderTableLoading(): void {
  const body = document.getElementById("rpt-site-table-body");
  if (body) body.innerHTML = '<tr><td class="center-text" style="padding:24px;color:#64748b;">در حال بارگذاری...</td></tr>';
}

export async function loadSiteLogReport(): Promise<void> {
  const requestSeq = ++siteLogReportState.requestSeq;
  siteLogReportState.abortController?.abort();
  const controller = new AbortController();
  siteLogReportState.abortController = controller;
  await loadSiteLogCatalog().catch((error: unknown) => console.warn(error));
  if (requestSeq !== siteLogReportState.requestSeq) return;
  renderTableLoading();
  try {
    const data = await getJson(siteLogTableUrl("json", true), "اجرای گزارش کارگاهی ناموفق بود", {
      signal: controller.signal,
    });
    if (requestSeq !== siteLogReportState.requestSeq) return;
    siteLogReportState.columns = asArray<ReportColumn>(data.columns);
    siteLogReportState.data = asArray<ReportRow>(data.data);
    siteLogReportState.summary = asRecord(data.summary);
    siteLogReportState.pagination = {
      ...siteLogReportState.pagination,
      ...asRecord(data.pagination),
    };
    const sort = asRecord(data.sort);
    siteLogReportState.sortBy = String(sort.sort_by || siteLogReportState.sortBy);
    siteLogReportState.sortDir = String(sort.sort_dir || siteLogReportState.sortDir).toLowerCase() === "asc" ? "asc" : "desc";
    siteLogReportState.section = normalizeReportSection(data.report_section || siteLogReportState.section);
    siteLogReportState.loaded = true;
    siteLogReportState.dirty = false;
    renderSiteLogKpis(siteLogReportState.summary);
    renderSiteLogColumnMenu();
    renderSiteLogTable();
    renderSiteLogPagination();
  } catch (error) {
    if (isAbortError(error) || requestSeq !== siteLogReportState.requestSeq) return;
    console.error(error);
    toast(error instanceof Error ? error.message : "اجرای گزارش ناموفق بود.", "error");
    const body = document.getElementById("rpt-site-table-body");
    if (body) body.innerHTML = '<tr><td class="center-text" style="padding:24px;color:#b91c1c;">بارگذاری گزارش ناموفق بود.</td></tr>';
  } finally {
    if (siteLogReportState.abortController === controller) siteLogReportState.abortController = null;
  }
}

export function markSiteLogReportPending(message = "فیلترها تغییر کرده‌اند؛ برای نمایش نتیجه، اجرای گزارش را بزنید."): void {
  if (siteLogReportState.searchTimer) {
    window.clearTimeout(siteLogReportState.searchTimer);
    siteLogReportState.searchTimer = null;
  }
  siteLogReportState.abortController?.abort();
  siteLogReportState.requestSeq += 1;
  siteLogReportState.loaded = false;
  siteLogReportState.dirty = true;
  siteLogReportState.data = [];
  siteLogReportState.summary = {};
  siteLogReportState.pagination = {
    ...siteLogReportState.pagination,
    page: 1,
    total: 0,
    pages: 1,
  };
  renderSiteLogKpis({});
  renderSiteLogPending(message);
}

export async function exportSiteLogReportCsv(): Promise<void> {
  const section = siteLogReportState.section || "general";
  await downloadBlobFromUrl(siteLogTableUrl("csv", false), `SiteLog_${section}_Report_${formatShamsiDateForFileName(new Date())}.csv`);
}

export async function exportSiteLogReportXlsx(): Promise<void> {
  try {
    const xlsx = await ensureXlsx();
    const params = { ...siteLogTableParams(true), page: 1, page_size: 5000 };
    const response = await fetchWithAuth(`/api/v1/site-logs/reports/table?${buildSearchParams(params)}`);
    const body = await readJsonResponse(response, "بارگذاری داده Excel ناموفق بود");
    const columns = asArray<ReportColumn>(body.columns);
    const rows = asArray<ReportRow>(body.data).map((row) => {
      const output: ReportRow = {};
      columns.forEach((column) => {
        output[column.label || column.key] = formatCell(column, row);
      });
      return output;
    });
    const workbook = xlsx.utils.book_new();
    const worksheet = xlsx.utils.json_to_sheet(rows);
    const section = siteLogReportState.section || "general";
    xlsx.utils.book_append_sheet(workbook, worksheet, `SiteLog_${section}`.slice(0, 31));
    xlsx.writeFile(workbook, `SiteLog_${section}_Report_${formatShamsiDateForFileName(new Date())}.xlsx`);
    const pagination = asRecord(body.pagination);
    if (Number(pagination.total || 0) > rows.length) {
      toast("برای Excel حداکثر ۵۰۰۰ ردیف اول صادر شد؛ خروجی CSV شامل همه ردیف‌های فیلترشده است.", "warning");
    }
  } catch (error) {
    console.error(error);
    toast(error instanceof Error ? error.message : "خروجی Excel ناموفق بود.", "error");
  }
}

export function exportSiteLogRowCsv(logId: number, rowIndex = -1): void {
  const row =
    rowIndex >= 0
      ? siteLogReportState.data[rowIndex]
      : siteLogReportState.data.find((item) => Number(item.log_id || item.id || 0) === Number(logId));
  if (!row) {
    toast("ردیف انتخاب‌شده پیدا نشد.", "error");
    return;
  }
  const headers = siteLogReportState.columns.map((column) => column.key);
  const line = headers.map((key) => csvEscape(row[key])).join(",");
  downloadTextFile(`\ufeff${headers.join(",")}\r\n${line}\r\n`, `${row.log_no || "site-log-row"}.csv`);
}

export async function downloadSiteLogPdf(logId: number): Promise<void> {
  await downloadBlobFromUrl(`/api/v1/site-logs/${Number(logId)}/pdf`, `site-log-${Number(logId)}.pdf`);
}

function renderSiteLogDetail(data: unknown): void {
  const body = document.getElementById("rpt-site-detail-body");
  const title = document.getElementById("rpt-site-detail-title");
  const subtitle = document.getElementById("rpt-site-detail-subtitle");
  const row = asRecord(data);
  if (title) title.textContent = String(row.log_no || "جزئیات گزارش کارگاهی");
  if (subtitle) subtitle.textContent = `${logTypeLabel(row.log_type)} | ${statusLabel(row.status_code)} | ${formatShamsiDate(row.log_date) || "-"}`;
  if (!body) return;
  const stats: Array<[string, unknown]> = [
    ["پروژه", row.project_code],
    ["دیسیپلین", row.discipline_code],
    ["سازمان", row.organization_name],
    ["قرارداد", row.contract_number],
    ["موضوع قرارداد", row.contract_subject],
    ["شیفت", row.shift_label || row.shift],
    ["نفرات", row.manpower_count],
    ["تجهیزات", row.equipment_count],
    ["فعالیت‌ها", row.activity_count],
    ["موانع", row.issue_count],
    ["پیوست‌ها", asArray(row.attachments).length || row.attachment_row_count || 0],
    ["آخرین بروزرسانی", formatShamsiDate(row.updated_at)],
  ];
  body.innerHTML = `
    <div class="reports-detail-grid">
      ${stats
        .map(
          ([label, value]) => `
            <div class="reports-detail-item">
              <label>${esc(label)}</label>
              <strong>${esc(value ?? "-")}</strong>
            </div>`,
        )
        .join("")}
    </div>
    <div class="reports-muted-panel">
      <strong>خلاصه کارهای در حال انجام</strong>
      <div style="margin-top:8px;white-space:pre-wrap;color:#475569;">${esc(row.current_work_summary || row.summary || "-")}</div>
    </div>
    <div class="reports-muted-panel">
      <strong>برنامه بعدی</strong>
      <div style="margin-top:8px;white-space:pre-wrap;color:#475569;">${esc(row.next_plan_summary || "-")}</div>
    </div>
    <div class="reports-row-actions">
      <button class="btn-archive-primary" type="button" data-report-action="site-log-pdf" data-log-id="${Number(row.id || 0)}">
        <span class="material-icons-round">picture_as_pdf</span>
        دانلود PDF
      </button>
    </div>
  `;
}

export async function openSiteLogDetail(logId: number): Promise<void> {
  const modal = document.getElementById("rpt-site-detail-modal");
  const body = document.getElementById("rpt-site-detail-body");
  if (body) body.innerHTML = '<div style="padding:20px;color:#64748b;">در حال بارگذاری...</div>';
  if (modal instanceof HTMLElement) modal.hidden = false;
  try {
    const response = await fetchWithAuth(`/api/v1/site-logs/${Number(logId)}`);
    const payload = await readJsonResponse(response, "باز کردن جزئیات گزارش ناموفق بود");
    renderSiteLogDetail(payload.data || {});
  } catch (error) {
    console.error(error);
    toast(error instanceof Error ? error.message : "باز کردن جزئیات ناموفق بود.", "error");
    if (body) body.innerHTML = '<div style="padding:20px;color:#b91c1c;">جزئیات گزارش بارگذاری نشد.</div>';
  }
}

export function closeSiteLogDetail(): void {
  const modal = document.getElementById("rpt-site-detail-modal");
  if (modal instanceof HTMLElement) modal.hidden = true;
}

export function selectSiteLogSection(root: HTMLElement, sectionValue: unknown): void {
  resetSiteLogSection(sectionValue);
  root.querySelectorAll("[data-report-section]").forEach((button) => {
    button.classList.toggle("active", button.getAttribute("data-report-section") === siteLogReportState.section);
  });
  markSiteLogReportPending("نوع گزارش تغییر کرده است؛ برای نمایش جدول، اجرای گزارش را بزنید.");
}

export function setSiteLogSort(key: string): void {
  if (!key) return;
  if (siteLogReportState.sortBy === key) {
    siteLogReportState.sortDir = siteLogReportState.sortDir === "asc" ? "desc" : "asc";
  } else {
    siteLogReportState.sortBy = key;
    siteLogReportState.sortDir = "asc";
  }
  siteLogReportState.pagination.page = 1;
}

export function toggleSiteLogColumn(key: string, checked: boolean): void {
  if (!key) return;
  if (checked) siteLogReportState.visibleColumns.add(key);
  else siteLogReportState.visibleColumns.delete(key);
  renderSiteLogTable();
}

export function moveSiteLogPage(direction: "prev" | "next"): boolean {
  const current = siteLogReportState.pagination.page || 1;
  const pages = siteLogReportState.pagination.pages || 1;
  if (direction === "prev" && current > 1) {
    siteLogReportState.pagination.page = current - 1;
    return true;
  }
  if (direction === "next" && current < pages) {
    siteLogReportState.pagination.page = current + 1;
    return true;
  }
  return false;
}

export function onSiteLogFilterChanged(target: EventTarget | null): void {
  if (!(target instanceof HTMLElement)) return;
  if (target.id === "rpt-site-organization") refreshSiteLogContractOptions();
  if (!target.id.startsWith("rpt-site-")) return;
  siteLogReportState.pagination.page = 1;
  markSiteLogReportPending("فیلترها تغییر کرده‌اند؛ برای نمایش جدول، اجرای گزارش را بزنید.");
}

export { SITE_LOG_REPORT_SECTION_LABELS };
