import { formatShamsiDate, formatShamsiDateForFileName } from "./persian_datetime";
import { downloadBlobFromUrl, ensureXlsx, fetchWithAuth, readJsonResponse } from "./reports_api";
import { asArray, asRecord, buildSearchParams, esc, selectedValue, setText, toast } from "./reports_dom";
import type { ReportRow } from "./reports_state";

let commRequestSeq = 0;
let commAbortController: AbortController | null = null;

function commQueryParams(): Record<string, unknown> {
  const projectCode = selectedValue("rpt-project");
  const disciplineCode = selectedValue("rpt-discipline");
  const statusCode = selectedValue("rpt-status");
  const dateStart = selectedValue("rpt-date-start");
  const dateEnd = selectedValue("rpt-date-end");
  return {
    project_code: projectCode || undefined,
    discipline_code: disciplineCode || undefined,
    status: statusCode || undefined,
    status_code: statusCode || undefined,
    date_from: dateStart || undefined,
    date_to: dateEnd || undefined,
    date_start: dateStart || undefined,
    date_end: dateEnd || undefined,
  };
}

function commCsvUrl(): string {
  const query = buildSearchParams({ ...commQueryParams(), limit: 5000 });
  return `/api/v1/correspondence/reports/table.csv${query ? `?${query}` : ""}`;
}

function setTableLoading(id: string, colSpan: number): void {
  const body = document.getElementById(id);
  if (body) body.innerHTML = `<tr><td colspan="${colSpan}" class="center-text" style="padding:20px;color:#64748b;">در حال بارگذاری...</td></tr>`;
}

function setKpi(id: string, value: unknown): void {
  setText(id, value ?? 0);
}

function correspondenceDirectionLabel(value: unknown): string {
  const normalized = String(value || "").trim().toUpperCase();
  if (["I", "IN", "INBOUND"].includes(normalized)) return "وارده";
  if (["O", "OUT", "OUTBOUND"].includes(normalized)) return "صادره";
  return String(value || "-");
}

function renderAgingTable(rows: ReportRow[]): void {
  const body = document.getElementById("rpt-aging-tbody");
  if (!body) return;
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="7" class="center-text" style="padding:20px;color:#64748b;">داده‌ای برای Aging وجود ندارد.</td></tr>';
    return;
  }
  body.innerHTML = rows
    .map(
      (row, idx) => `
      <tr>
        <td>${idx + 1}</td>
        <td style="font-family:monospace;">${esc(row.item_no || "-")}</td>
        <td>${esc(row.item_type || "-")}</td>
        <td>${esc(row.title || "-")}</td>
        <td>${esc(row.status_code || "-")}</td>
        <td>${esc(formatShamsiDate(row.response_due_date))}</td>
        <td>${Number(row.aging_days || 0) > 0 ? Number(row.aging_days || 0) : "-"}</td>
      </tr>`,
    )
    .join("");
}

function renderCorrespondenceTable(rows: ReportRow[]): void {
  const body = document.getElementById("rpt-correspondence-tbody");
  if (!body) return;
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="15" class="center-text" style="padding:20px;color:#64748b;">مکاتبه‌ای برای فیلترهای فعلی پیدا نشد.</td></tr>';
    return;
  }
  body.innerHTML = rows
    .map(
      (row, idx) => `
      <tr>
        <td>${idx + 1}</td>
        <td style="font-family:monospace;">${esc(row.reference_no || "-")}</td>
        <td>${esc(formatShamsiDate(row.corr_date))}</td>
        <td>${esc(row.project_code || "-")}</td>
        <td>${esc(row.discipline_code || "-")}</td>
        <td>${esc(row.category_name || row.category_code || row.doc_type || "-")}</td>
        <td>${esc(correspondenceDirectionLabel(row.direction))}</td>
        <td>${esc(row.subject || "-")}</td>
        <td>${esc(row.sender || "-")}</td>
        <td>${esc(row.recipient || "-")}</td>
        <td>${esc(row.status || "-")}</td>
        <td>${esc(formatShamsiDate(row.due_date))}</td>
        <td>${row.is_overdue ? Number(row.aging_days || 0) : "-"}</td>
        <td>${Number(row.open_actions_count || 0)}</td>
        <td>${Number(row.attachments_count || 0)}</td>
      </tr>`,
    )
    .join("");
}

function renderImpactTable(rows: ReportRow[]): void {
  const body = document.getElementById("rpt-impact-tbody");
  if (!body) return;
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="7" class="center-text" style="padding:20px;color:#64748b;">سیگنال اثری پیدا نشد.</td></tr>';
    return;
  }
  body.innerHTML = rows
    .map(
      (row, idx) => `
      <tr>
        <td>${idx + 1}</td>
        <td style="font-family:monospace;">${esc(row.item_no || "-")}</td>
        <td>${esc(row.item_type || "-")}</td>
        <td>${esc(row.title || "-")}</td>
        <td>${esc(row.status_code || "-")}</td>
        <td>${row.is_overdue ? "بله" : "خیر"}</td>
        <td>${row.potential_impact_time || row.potential_impact_cost || row.potential_impact_quality || row.potential_impact_safety ? "بله" : "خیر"}</td>
      </tr>`,
    )
    .join("");
}

function renderCycleSummary(cyclePayload: ReportRow): void {
  const wrap = document.getElementById("rpt-cycle-summary");
  if (!wrap) return;
  const rfi = asRecord(cyclePayload.rfi_answered);
  const ncr = asRecord(cyclePayload.ncr_closed);
  const tech = asRecord(cyclePayload.tech_submittal_reviewed);
  wrap.innerHTML = `
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;">
      <div><strong>RFI</strong><div>تعداد: ${Number(rfi.count || 0)}</div><div>میانگین روز: ${rfi.avg_days ?? "-"}</div></div>
      <div><strong>NCR</strong><div>تعداد: ${Number(ncr.count || 0)}</div><div>میانگین روز: ${ncr.avg_days ?? "-"}</div></div>
      <div><strong>TECH Submittal</strong><div>تعداد: ${Number(tech.count || 0)}</div><div>میانگین روز: ${tech.avg_days ?? "-"}</div></div>
    </div>
  `;
  setKpi("rpt-cycle-rfi", rfi.avg_days ?? 0);
}

export async function generateCommReport(): Promise<void> {
  const requestSeq = ++commRequestSeq;
  commAbortController?.abort();
  const controller = new AbortController();
  commAbortController = controller;
  const params = commQueryParams();
  const shared = {
    project_code: params.project_code,
    discipline_code: params.discipline_code,
  };

  setTableLoading("rpt-aging-tbody", 7);
  setTableLoading("rpt-impact-tbody", 7);
  setTableLoading("rpt-correspondence-tbody", 15);

  try {
    const [correspondenceRes, agingRes, cycleRes, impactRes] = await Promise.all([
      fetchWithAuth(`/api/v1/correspondence/reports/table?${buildSearchParams({ ...params, limit: 1000 })}`, {
        signal: controller.signal,
      }),
      fetchWithAuth(`/api/v1/comm-items/reports/aging?${buildSearchParams({ ...shared, only_overdue: false })}`, {
        signal: controller.signal,
      }),
      fetchWithAuth(`/api/v1/comm-items/reports/cycle-time?${buildSearchParams(shared)}`, {
        signal: controller.signal,
      }),
      fetchWithAuth(`/api/v1/comm-items/reports/impact-signals?${buildSearchParams(shared)}`, {
        signal: controller.signal,
      }),
    ]);
    const [correspondence, aging, cycle, impact] = await Promise.all([
      readJsonResponse(correspondenceRes, "Correspondence report failed"),
      readJsonResponse(agingRes, "Aging report failed"),
      readJsonResponse(cycleRes, "Cycle-time report failed"),
      readJsonResponse(impactRes, "Impact signals report failed"),
    ]);
    if (requestSeq !== commRequestSeq) return;
    const correspondenceRows = asArray<ReportRow>(correspondence.data);
    const agingRows = asArray<ReportRow>(aging.data);
    const impactRows = asArray<ReportRow>(impact.data);

    renderCorrespondenceTable(correspondenceRows);
    renderAgingTable(agingRows);
    renderCycleSummary(cycle);
    renderImpactTable(impactRows);

    setKpi("rpt-correspondence-total", Number(asRecord(correspondence.summary).total || correspondence.total || 0));
    setKpi("rpt-aging-overdue", Number(asRecord(aging.summary).overdue || 0));
    setKpi("rpt-impact-count", Number(impact.count || 0));
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") return;
    console.error(error);
    toast(error instanceof Error ? error.message : "Report generation failed", "error");
  } finally {
    if (commAbortController === controller) commAbortController = null;
  }
}

export async function exportCommReportToExcel(): Promise<void> {
  const tableCorrespondence = document.getElementById("rpt-correspondence-table");
  const tableAging = document.getElementById("rpt-aging-table");
  const tableImpact = document.getElementById("rpt-impact-table");
  if (!(tableCorrespondence instanceof HTMLElement) || !(tableAging instanceof HTMLElement) || !(tableImpact instanceof HTMLElement)) return;

  try {
    const xlsx = await ensureXlsx();
    const workbook = xlsx.utils.book_new();
    xlsx.utils.book_append_sheet(workbook, xlsx.utils.table_to_sheet(tableCorrespondence), "Correspondence");
    xlsx.utils.book_append_sheet(workbook, xlsx.utils.table_to_sheet(tableAging), "Aging");
    xlsx.utils.book_append_sheet(workbook, xlsx.utils.table_to_sheet(tableImpact), "ImpactSignals");
    xlsx.writeFile(workbook, `CommItems_Reports_${formatShamsiDateForFileName(new Date())}.xlsx`);
  } catch (error) {
    console.error(error);
    toast("Export failed", "error");
  }
}

export async function exportCommReportCsv(): Promise<void> {
  try {
    await downloadBlobFromUrl(commCsvUrl(), `Correspondence_Report_${formatShamsiDateForFileName(new Date())}.csv`);
  } catch (error) {
    console.error(error);
    toast(error instanceof Error ? error.message : "خروجی CSV مکاتبات ناموفق بود.", "error");
  }
}
