import { formatShamsiDate, formatShamsiDateTime } from "./persian_datetime";
import { escHtml, formatNumber, logTypeLabelFa, statusLabelFa, textValue, toNumber, workStatusLabelFa } from "./site_logs_display";
import { printRows, sumRows } from "./site_logs_report_helpers";

type PrintRow = Record<string, unknown>;
type ProjectNameResolver = (value: unknown) => string;
type NarrativeSummaryRenderer = (row: PrintRow, printable?: boolean) => string;

export type SiteLogPrintMode = "summary" | "full";

export type SiteLogReportPrintRenderer = {
  buildSiteLogPrintHtml(row: PrintRow, mode?: SiteLogPrintMode): string;
};

type SiteLogReportPrintDeps = {
  projectName: ProjectNameResolver;
  renderNarrativeSummaryBoxes: NarrativeSummaryRenderer;
};

function asPrintRows(value: unknown): PrintRow[] {
  return Array.isArray(value) ? (value as PrintRow[]) : [];
}

function buildPrintMetricsHtml(row: PrintRow): string {
  const manpowerRows = asPrintRows(row.manpower_rows);
  const equipmentRows = asPrintRows(row.equipment_rows);
  const activityRows = asPrintRows(row.activity_rows);
  const blockedActivities = activityRows.filter((item) => String(item.stop_reason ?? "").trim()).length;
  return `
    <section class="summary-grid">
      <div class="summary-card">
        <span>تعداد نفرات</span>
        <strong>${escHtml(formatNumber(sumRows(manpowerRows, "claimed_count"), 0, " نفر"))}</strong>
        <em>تاییدی: ${escHtml(formatNumber(sumRows(manpowerRows, "verified_count"), 0, " نفر"))}</em>
      </div>
      <div class="summary-card">
        <span>ساعات نفرات</span>
        <strong>${escHtml(formatNumber(sumRows(manpowerRows, "claimed_hours"), 1, " ساعت"))}</strong>
        <em>تاییدی: ${escHtml(formatNumber(sumRows(manpowerRows, "verified_hours"), 1, " ساعت"))}</em>
      </div>
      <div class="summary-card">
        <span>تعداد تجهیزات</span>
        <strong>${escHtml(formatNumber(sumRows(equipmentRows, "claimed_count"), 0, " دستگاه"))}</strong>
        <em>تاییدی: ${escHtml(formatNumber(sumRows(equipmentRows, "verified_count"), 0, " دستگاه"))}</em>
      </div>
      <div class="summary-card">
        <span>ساعات تجهیزات</span>
        <strong>${escHtml(formatNumber(sumRows(equipmentRows, "claimed_hours"), 1, " ساعت"))}</strong>
        <em>تاییدی: ${escHtml(formatNumber(sumRows(equipmentRows, "verified_hours"), 1, " ساعت"))}</em>
      </div>
      <div class="summary-card">
        <span>فعالیت‌های اجرایی</span>
        <strong>${escHtml(formatNumber(activityRows.length || 0, 0, " ردیف"))}</strong>
        <em>متوقف: ${escHtml(formatNumber(blockedActivities, 0, " ردیف"))}</em>
      </div>
    </section>
  `;
}

function buildPrintTableHtml(
  title: string,
  subtitle: string,
  headers: string[],
  rowsHtml: string,
  emptyMessage: string
): string {
  const body = rowsHtml || `<tr><td colspan="${headers.length}" class="empty-row">${escHtml(emptyMessage)}</td></tr>`;
  return `
    <section class="print-section">
      <div class="print-section-head">
        <div>
          <h3>${escHtml(title)}</h3>
          <p>${escHtml(subtitle)}</p>
        </div>
      </div>
      <table>
        <thead>
          <tr>${headers.map((header) => `<th>${escHtml(header)}</th>`).join("")}</tr>
        </thead>
        <tbody>${body}</tbody>
      </table>
    </section>
  `;
}

function printOmittedRow(totalRows: number, maxRows: number, colSpan: number): string {
  const omitted = totalRows - maxRows;
  if (omitted <= 0) return "";
  return `<tr class="omitted-row"><td colspan="${colSpan}">ادامه ${escHtml(formatNumber(omitted, 0))} ردیف دیگر در سامانه ثبت شده است.</td></tr>`;
}

export function createSiteLogReportPrintRenderer(deps: SiteLogReportPrintDeps): SiteLogReportPrintRenderer {
  const { projectName, renderNarrativeSummaryBoxes } = deps;

  function buildSiteLogPrintInfoTableHtml(row: PrintRow): string {
    return `
    <table class="info-table">
      <tbody>
        <tr>
          <td><span>شماره گزارش</span><strong>${escHtml(textValue(row.log_no))}</strong></td>
          <td><span>تاریخ گزارش</span><strong>${escHtml(formatShamsiDate(row.log_date))}</strong></td>
          <td><span>نوع گزارش</span><strong>${escHtml(logTypeLabelFa(row.log_type))}</strong></td>
          <td><span>وضعیت</span><strong>${escHtml(statusLabelFa(row.status_code))}</strong></td>
          <td><span>وضعیت کارگاه</span><strong>${escHtml(workStatusLabelFa(row.work_status))}</strong></td>
          <td><span>شیفت</span><strong>${escHtml(textValue(row.shift_label || row.shift))}</strong></td>
        </tr>
        <tr>
          <td><span>پروژه</span><strong>${escHtml(projectName(row.project_code))}</strong></td>
          <td><span>سازمان</span><strong>${escHtml(textValue(row.organization_name))}</strong></td>
          <td><span>موضوع قرارداد</span><strong>${escHtml(textValue(row.contract_subject))}</strong></td>
          <td><span>شماره قرارداد</span><strong>${escHtml(textValue(row.contract_number))}</strong></td>
          <td><span>بلوک قرارداد</span><strong>${escHtml(textValue(row.contract_block))}</strong></td>
          <td><span>وضعیت جوی</span><strong>${escHtml(textValue(row.weather_label || row.weather))}</strong></td>
        </tr>
      </tbody>
    </table>
  `;
  }

  function buildSiteLogPrintHtml(row: PrintRow, mode: SiteLogPrintMode = "full"): string {
    const projectTitle = projectName(row.project_code);
    const organizationTitle = textValue(row.organization_name);
    const manpowerRows = asPrintRows(row.manpower_rows);
    const equipmentRows = asPrintRows(row.equipment_rows);
    const activityRows = asPrintRows(row.activity_rows);
    const materialRows = asPrintRows(row.material_rows);
    const issueRows = asPrintRows(row.issue_rows);
    const printTime = formatShamsiDateTime(new Date().toISOString());
    const compactActivityRows = printRows(activityRows, 4);
    const compactManpowerRows = printRows(manpowerRows, 3);
    const compactEquipmentRows = printRows(equipmentRows, 3);
    const compactMaterialRows = printRows(materialRows, 2);
    const compactIssueRows = printRows(issueRows, 3);

    const manpowerTable = buildPrintTableHtml(
      "نفرات",
      "اعلام پیمانکار و تایید مشاور",
      ["#", "کد", "عنوان", "واحد کاری", "محل", "طبقه", "تعداد اعلامی", "ساعت اعلامی", "تعداد تاییدی", "ساعت تاییدی", "توضیحات"],
      compactManpowerRows
        .map(
          (item, index) => `
          <tr>
            <td>${index + 1}</td>
            <td>${escHtml(textValue(item.role_code))}</td>
            <td>${escHtml(textValue(item.role_label))}</td>
            <td>${escHtml(textValue(item.work_section_label))}</td>
            <td>${escHtml(textValue(item.work_location))}</td>
            <td>${escHtml(textValue(item.work_floor))}</td>
            <td>${escHtml(formatNumber(toNumber(item.claimed_count), 0))}</td>
            <td>${escHtml(formatNumber(toNumber(item.claimed_hours), 1))}</td>
            <td>${escHtml(formatNumber(toNumber(item.verified_count), 0))}</td>
            <td>${escHtml(formatNumber(toNumber(item.verified_hours), 1))}</td>
            <td>${escHtml(textValue(item.note))}</td>
          </tr>
        `
        )
        .join("") + printOmittedRow(manpowerRows.length, compactManpowerRows.length, 11),
      "ردیف نفرات برای این گزارش ثبت نشده است."
    );

    const equipmentTable = buildPrintTableHtml(
      "تجهیزات",
      "تعداد، وضعیت و ساعات تجهیز",
      ["#", "کد", "عنوان", "محل کارکرد", "طبقه کارکرد", "تعداد اعلامی", "وضعیت اعلامی", "ساعت اعلامی", "تعداد تاییدی", "وضعیت تاییدی", "ساعت تاییدی", "توضیحات"],
      compactEquipmentRows
        .map(
          (item, index) => `
          <tr>
            <td>${index + 1}</td>
            <td>${escHtml(textValue(item.equipment_code))}</td>
            <td>${escHtml(textValue(item.equipment_label))}</td>
            <td>${escHtml(textValue(item.work_location))}</td>
            <td>${escHtml(textValue(item.work_floor))}</td>
            <td>${escHtml(formatNumber(toNumber(item.claimed_count), 0))}</td>
            <td>${escHtml(textValue(item.claimed_status))}</td>
            <td>${escHtml(formatNumber(toNumber(item.claimed_hours), 1))}</td>
            <td>${escHtml(formatNumber(toNumber(item.verified_count), 0))}</td>
            <td>${escHtml(textValue(item.verified_status))}</td>
            <td>${escHtml(formatNumber(toNumber(item.verified_hours), 1))}</td>
            <td>${escHtml(textValue(item.note))}</td>
          </tr>
        `
        )
        .join("") + printOmittedRow(equipmentRows.length, compactEquipmentRows.length, 12),
      "ردیف تجهیز برای این گزارش ثبت نشده است."
    );

    const activityTable = buildPrintTableHtml(
      "فعالیت‌های اجرایی",
      "فعالیت‌های روز و مقدار تجمیعی",
      ["#", "کد", "عنوان فعالیت", "مرحله PMS", "محل", "طبقه", "واحد", "نفرات", "امروز", "تجمیعی", "وضعیت", "علت توقف", "توضیح"],
      compactActivityRows
        .map(
          (item, index) => `
          <tr>
            <td>${index + 1}</td>
            <td>${escHtml(textValue(item.activity_code))}</td>
            <td>${escHtml(textValue(item.activity_title))}</td>
            <td>${escHtml([textValue(item.pms_step_title), item.pms_step_weight_pct ? formatNumber(toNumber(item.pms_step_weight_pct), 0, "%") : ""].filter(Boolean).join(" - ") || "-")}</td>
            <td>${escHtml(textValue(item.location))}</td>
            <td>${escHtml(textValue(item.floor))}</td>
            <td>${escHtml(textValue(item.unit))}</td>
            <td>${escHtml(formatNumber(toNumber(item.personnel_count), 0))}</td>
            <td>${escHtml(formatNumber(toNumber(item.today_quantity), 2))}</td>
            <td>${escHtml(formatNumber(toNumber(item.cumulative_quantity), 2))}</td>
            <td>${escHtml(textValue(item.activity_status))}</td>
            <td>${escHtml(textValue(item.stop_reason))}</td>
            <td>${escHtml(textValue(item.note))}</td>
          </tr>
        `
        )
        .join("") + printOmittedRow(activityRows.length, compactActivityRows.length, 13),
      "ردیف فعالیت برای این گزارش ثبت نشده است."
    );

    const materialTable = buildPrintTableHtml(
      "مصالح",
      "ورودی، مصرف و مقدار تجمیعی",
      ["#", "کد", "عنوان", "محل مصرف", "طبقه مصرف", "واحد", "ورودی", "مصرف", "تجمیعی", "توضیح"],
      compactMaterialRows
        .map(
          (item, index) => `
          <tr>
            <td>${index + 1}</td>
            <td>${escHtml(textValue(item.material_code))}</td>
            <td>${escHtml(textValue(item.title))}</td>
            <td>${escHtml(textValue(item.consumption_location))}</td>
            <td>${escHtml(textValue(item.consumption_floor))}</td>
            <td>${escHtml(textValue(item.unit))}</td>
            <td>${escHtml(formatNumber(toNumber(item.incoming_quantity), 2))}</td>
            <td>${escHtml(formatNumber(toNumber(item.consumed_quantity), 2))}</td>
            <td>${escHtml(formatNumber(toNumber(item.cumulative_quantity), 2))}</td>
            <td>${escHtml(textValue(item.note))}</td>
          </tr>
        `
        )
        .join("") + printOmittedRow(materialRows.length, compactMaterialRows.length, 10),
      "ردیف مصالح برای این گزارش ثبت نشده است."
    );

    const issueTable = buildPrintTableHtml(
      "موانع / ریسک‌ها",
      "مشکلات، کمبودها، پیگیری‌ها و نظر مشاور",
      ["#", "نوع", "شرح", "مسئول", "موعد", "وضعیت", "توضیح پیمانکار", "نظر مشاور"],
      compactIssueRows
        .map(
          (item, index) => `
          <tr>
            <td>${index + 1}</td>
            <td>${escHtml(textValue(item.issue_type_label || item.issue_type))}</td>
            <td>${escHtml(textValue(item.description))}</td>
            <td>${escHtml(textValue(item.responsible_party))}</td>
            <td>${escHtml(formatShamsiDate(item.due_date))}</td>
            <td>${escHtml(textValue(item.status))}</td>
            <td>${escHtml(textValue(item.note))}</td>
            <td>${escHtml(textValue(item.review_note))}</td>
          </tr>
        `
        )
        .join("") + printOmittedRow(issueRows.length, compactIssueRows.length, 8),
      "موردی برای موانع / ریسک‌ها ثبت نشده است."
    );

    const summarySection = `
    <section class="print-section print-summary-section">
      <div class="print-section-head">
        <h3>خلاصه مدیریت</h3>
        <p>کارهای روز و برنامه بعدی</p>
      </div>
      ${renderNarrativeSummaryBoxes(row, true)}
    </section>
  `;

    const qcSection = `
    <section class="print-section qc-print-section">
      <div class="print-section-head">
        <h3>کنترل کیفیت</h3>
        <p>خلاصه تست‌ها، بازرسی‌ها و موارد اصلاحی</p>
      </div>
      <section class="summary-grid">
        <div class="summary-card"><span>تست</span><strong>${escHtml(String(Number(row.qc_test_count || 0)))}</strong></div>
        <div class="summary-card"><span>بازرسی</span><strong>${escHtml(String(Number(row.qc_inspection_count || 0)))}</strong></div>
        <div class="summary-card"><span>موارد پانچ باز</span><strong>${escHtml(String(Number(row.qc_open_punch_count || 0)))}</strong></div>
        <div class="summary-card"><span>عدم انطباق باز</span><strong>${escHtml(String(Number(row.qc_open_ncr_count || 0)))}</strong></div>
      </section>
      <section class="section-box">
        <div class="section-title">شرح کیفیت / اقدام اصلاحی</div>
        <div class="section-content">${escHtml(textValue(row.qc_summary_note))}</div>
      </section>
    </section>
  `;

    return `
<!doctype html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="utf-8">
  <title>چاپ گزارش کارگاهی - ${escHtml(textValue(row.log_no))}</title>
  <style>
    @page { size: A4; margin: 6mm; }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: Tahoma, "Segoe UI", Arial, sans-serif; font-size: 8.4px; color: #0f172a; background: #ffffff; }
    .sheet {
      position: relative;
      max-height: 282mm;
      overflow: hidden;
      border-top: 3px solid #1d4ed8;
      padding: 3px 0 7mm;
    }
    .letterhead {
      display: grid;
      grid-template-columns: 34px 1fr 120px;
      gap: 5px;
      align-items: center;
      border: 1px solid #c7d2fe;
      border-radius: 9px;
      background: linear-gradient(180deg, #eff6ff 0%, #ffffff 100%);
      padding: 4px 6px;
      margin-bottom: 4px;
    }
    .brand-mark {
      width: 28px;
      height: 28px;
      border-radius: 8px;
      border: 1px solid #1d4ed8;
      color: #1d4ed8;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 7.4px;
      font-weight: 900;
      background: linear-gradient(180deg, #eff6ff 0%, #ffffff 100%);
    }
    .letterhead-title { text-align: center; }
    .letterhead-title h1 {
      display: inline-block;
      margin: 0;
      padding: 2px 18px;
      border-radius: 999px;
      background: #dbeafe;
      color: #0b3a7a;
      font-size: 14px;
      font-weight: 900;
      line-height: 1.08;
      box-shadow: inset 0 0 0 1px #bfdbfe;
    }
    .letterhead-title p { margin: 1px 0 0; font-size: 7.3px; color: #475569; }
    .letterhead-meta {
      border-right: 1px solid #cbd5e1;
      padding-right: 5px;
      font-size: 7.2px;
      line-height: 1.28;
    }
    .info-table {
      width: 100%;
      border-collapse: collapse;
      margin-bottom: 4px;
    }
    .info-table td {
      border: 1px solid #c7d2fe;
      border-radius: 8px;
      padding: 2px 4px;
      vertical-align: top;
      text-align: right;
    }
    .info-table span, .summary-card span { display: block; font-size: 6.9px; color: #475569; margin-bottom: 1px; }
    .info-table strong, .summary-card strong { display: block; font-size: 7.8px; line-height: 1.18; }
    .summary-card {
      border: 1px solid #d2dcf5;
      border-radius: 8px;
      background: #f8fbff;
      padding: 3px 4px;
      min-height: 0;
    }
    .summary-card em { display: block; margin-top: 1px; font-size: 7.2px; color: #166534; font-style: normal; }
    .summary-grid {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 3px;
      margin-bottom: 4px;
    }
    .sl-report-summary-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 3px;
    }
    .sl-report-summary-box {
      border: 1px solid #cbd5e1;
      border-radius: 7px;
      background: #f8fbff;
      padding: 2px 5px;
      min-height: 0;
      max-height: 38px;
      overflow: hidden;
    }
    .sl-report-summary-box-title {
      font-size: 7.3px;
      font-weight: 800;
      color: #1d4ed8;
      margin-bottom: 2px;
    }
    .sl-report-summary-box-text {
      font-size: 7.7px;
      line-height: 1.24;
      white-space: normal;
      word-break: break-word;
    }
    .print-summary-section .sl-report-summary-grid {
      border: 1px solid #c8d7f1;
      border-top: 0;
      border-radius: 0 0 8px 8px;
      padding: 3px;
      margin-bottom: 0;
    }
    .section-box {
      border: 1px solid #c8d7f1;
      border-radius: 8px;
      overflow: hidden;
      margin-bottom: 4px;
    }
    .section-title {
      background: #edf4ff;
      padding: 2px 7px;
      font-weight: 800;
      font-size: 9.2px;
      color: #0b3a7a;
      border-bottom: 1px solid #c8d7f1;
    }
    .section-content {
      padding: 3px 5px;
      line-height: 1.3;
      font-size: 7.7px;
      white-space: pre-wrap;
      word-break: break-word;
    }
    .print-section { margin-bottom: 4px; break-inside: avoid; }
    .print-section-head {
      display: flex;
      justify-content: space-between;
      align-items: flex-end;
      background: #edf4ff;
      border: 1px solid #c8d7f1;
      border-bottom: 0;
      border-radius: 8px 8px 0 0;
      padding: 2px 5px;
    }
    .print-section-head h3 { margin: 0; font-size: 9.6px; font-weight: 900; color: #0b3a7a; }
    .print-section-head p { margin: 0; font-size: 6.9px; color: #475569; }
    table { width: 100%; border-collapse: collapse; font-size: 7.25px; }
    thead { display: table-header-group; }
    tr { page-break-inside: avoid; }
    th, td { border: 1px solid #cfd9ea; padding: 1.4px 2.4px; vertical-align: top; text-align: right; line-height: 1.13; }
    thead th { background: #f0f6ff; font-weight: 900; color: #0b3a7a; }
    .empty-row, .omitted-row td { text-align: center; color: #64748b; padding: 3px; }
    .two-column-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 5px;
      align-items: start;
      margin-bottom: 4px;
    }
    .two-column-grid .qc-print-section .summary-grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 3px;
    }
    .qc-print-section .section-box { margin-bottom: 0; }
    .qc-print-section .section-content {
      max-height: 24px;
      overflow: hidden;
    }
    .signature-grid {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 4px;
      margin-top: 3px;
    }
    .signature-card {
      border: 1px solid #cbd5e1;
      border-radius: 8px;
      min-height: 42px;
      padding: 3px 5px;
      break-inside: avoid;
    }
    .signature-card h4 { margin: 0 0 1px; font-size: 7.8px; }
    .signature-card .name { font-weight: 700; min-height: 9px; line-height: 1.15; font-size: 7.4px; }
    .signature-card .date { color: #475569; margin-top: 1px; font-size: 6.5px; }
    .signature-card .line { margin-top: 5px; border-top: 1px dashed #64748b; padding-top: 1px; font-size: 6.4px; color: #64748b; }
    .print-footer {
      position: fixed;
      left: 0;
      right: 0;
      bottom: 0;
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 6.9px;
      color: #475569;
      border-top: 1px solid #cbd5e1;
      padding-top: 2px;
      background: #ffffff;
    }
    .print-page-number::after { content: counter(page); }
  </style>
</head>
<body>
  <div class="sheet">
    <header class="letterhead">
      <div class="brand-mark">لوگو</div>
      <div class="letterhead-title">
        <h1>گزارش کارگاهی</h1>
        <p>فرم فشرده روزانه برای بایگانی، بررسی و امضا</p>
      </div>
      <div class="letterhead-meta">
        <div><strong>شماره گزارش:</strong> ${escHtml(textValue(row.log_no))}</div>
        <div><strong>تاریخ گزارش:</strong> ${escHtml(formatShamsiDate(row.log_date))}</div>
        <div><strong>پروژه:</strong> ${escHtml(projectTitle)}</div>
        <div><strong>سازمان:</strong> ${escHtml(organizationTitle)}</div>
        <div><strong>وضعیت:</strong> ${escHtml(statusLabelFa(row.status_code))}</div>
        <div><strong>وضعیت کارگاه:</strong> ${escHtml(workStatusLabelFa(row.work_status))}</div>
      </div>
    </header>

    ${buildSiteLogPrintInfoTableHtml(row)}

    ${buildPrintMetricsHtml(row)}

    ${summarySection}

    ${activityTable}
    ${mode === "full" ? `<div class="two-column-grid">${manpowerTable}${equipmentTable}</div>` : ""}
    <div class="two-column-grid">${materialTable}${qcSection}</div>
    ${issueTable}

    <section class="print-section">
      <div class="print-section-head">
        <h3>نظرات و تاییدات</h3>
        <p>جای امضا برای نسخه بایگانی</p>
      </div>
      <div class="signature-grid">
        <div class="signature-card">
          <h4>ثبت</h4>
          <div class="name">${escHtml(textValue(row.created_by_name, "ثبت نشده"))}</div>
          <div class="date">تاریخ: ${escHtml(formatShamsiDateTime(row.created_at))}</div>
          <div class="line">مهر / امضا</div>
        </div>
        <div class="signature-card">
          <h4>ارسال</h4>
          <div class="name">${escHtml(textValue(row.submitted_by_name, "ثبت نشده"))}</div>
          <div class="date">تاریخ: ${escHtml(formatShamsiDateTime(row.submitted_at))}</div>
          <div class="line">مهر / امضا</div>
        </div>
        <div class="signature-card">
          <h4>تایید</h4>
          <div class="name">${escHtml(textValue(row.verified_by_name, "ثبت نشده"))}</div>
          <div class="date">تاریخ: ${escHtml(formatShamsiDateTime(row.verified_at))}</div>
          <div class="line">مهر / امضا</div>
        </div>
      </div>
    </section>
  </div>

  <div class="print-footer">
    <span>گزارش کارگاهی</span>
    <span>تاریخ چاپ: ${escHtml(printTime)}</span>
    <span>صفحه <span class="print-page-number"></span></span>
  </div>

  <script>
    window.addEventListener('load', function () {
      setTimeout(function () { window.print(); }, 250);
    });
  </script>
</body>
</html>
`;
  }

  return { buildSiteLogPrintHtml };
}
