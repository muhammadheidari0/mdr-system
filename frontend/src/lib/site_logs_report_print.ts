import { formatShamsiDate, formatShamsiDateTime } from "./persian_datetime";
import { escHtml, formatNumber, logTypeLabelFa, statusLabelFa, textValue, toNumber, workStatusLabelFa } from "./site_logs_display";
import { sumRows } from "./site_logs_report_helpers";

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

const CONSULTANT_REVIEW_PRINT_STATUS = "رویت و ثبت توسط مشاور";
const SITE_LOG_APPROVAL_SCOPE_NOTE =
  "توضیح دامنه تأیید: مقادیر فعالیت‌های اجرایی، مصالح مصرفی، مقادیر تجمیعی، نفرات و تجهیزات بر اساس اعلام پیمانکار و مستندات پیوست همان روز ثبت شده است. رؤیت یا امضای مشاور/ناظر در این گزارش صرفاً به منزله ثبت و بررسی اولیه گزارش روزانه است و تأیید نهایی مقدار کار، مصرف واقعی مصالح، کیفیت اجرا، مالکیت یا تحویل قطعی مصالح یا قابلیت پرداخت در صورت‌وضعیت نیست؛ رسیدگی نهایی حسب مورد در متره، صورت‌جلسه، کنترل کیفیت، اسناد انبار، بالانس مصالح، صورت‌وضعیت و مفاد قرارداد انجام می‌شود.";

function cssStringValue(value: string): string {
  return value.replace(/\\/g, "\\\\").replace(/"/g, '\\"').replace(/\r?\n/g, " ");
}

function asPrintRows(value: unknown): PrintRow[] {
  return Array.isArray(value) ? (value as PrintRow[]) : [];
}

function printStatusLabel(value: unknown): string {
  const status = String(value ?? "").trim().toUpperCase();
  return status === "VERIFIED" ? CONSULTANT_REVIEW_PRINT_STATUS : statusLabelFa(value);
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
  emptyMessage: string,
  className = ""
): string {
  const body = rowsHtml || `<tr><td colspan="${headers.length}" class="empty-row">${escHtml(emptyMessage)}</td></tr>`;
  return `
    <section class="print-section${className ? ` ${className}` : ""}">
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
          <td><span>وضعیت</span><strong>${escHtml(printStatusLabel(row.status_code))}</strong></td>
          <td><span>وضعیت کارگاه</span><strong>${escHtml(workStatusLabelFa(row.work_status))}</strong></td>
          <td><span>شیفت</span><strong>${escHtml(textValue(row.shift_label || row.shift))}</strong></td>
        </tr>
        <tr>
          <td><span>پروژه</span><strong>${escHtml(projectName(row.project_code))}</strong></td>
          <td><span>سازمان</span><strong>${escHtml(textValue(row.organization_name))}</strong></td>
          <td><span>موضوع قرارداد</span><strong>${escHtml(textValue(row.contract_subject))}</strong></td>
          <td><span>شماره قرارداد</span><strong>${escHtml(textValue(row.contract_number))}</strong></td>
          <td><span>بلوک</span><strong>${escHtml(textValue(row.contract_block))}</strong></td>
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
    const compactActivityRows = activityRows;
    const compactManpowerRows = manpowerRows;
    const compactEquipmentRows = equipmentRows;
    const compactMaterialRows = materialRows;
    const compactIssueRows = issueRows;
    const repeatedPageHeader = cssStringValue(
      [
        "ادامه گزارش کارگاهی",
        `شماره: ${textValue(row.log_no)}`,
        `تاریخ: ${formatShamsiDate(row.log_date)}`,
        `پروژه: ${projectTitle}`,
        `سازمان: ${organizationTitle}`,
      ].join(" | ")
    );

    const manpowerTable = buildPrintTableHtml(
      "نفرات",
      "اعلام پیمانکار و تایید مشاور",
      ["#", "عنوان", "واحد کاری", "بلوک", "طبقه", "محل", "تعداد اعلامی", "تعداد تاییدی", "توضیحات"],
      compactManpowerRows
        .map(
          (item, index) => `
          <tr>
            <td>${index + 1}</td>
            <td>${escHtml(textValue(item.role_label))}</td>
            <td>${escHtml(textValue(item.work_section_label))}</td>
            <td>${escHtml(textValue(item.work_block))}</td>
            <td>${escHtml(textValue(item.work_floor))}</td>
            <td>${escHtml(textValue(item.work_location))}</td>
            <td>${escHtml(formatNumber(toNumber(item.claimed_count), 0))}</td>
            <td>${escHtml(formatNumber(toNumber(item.verified_count), 0))}</td>
            <td>${escHtml(textValue(item.note))}</td>
          </tr>
        `
        )
        .join(""),
      "ردیف نفرات برای این گزارش ثبت نشده است.",
      "manpower-print-section"
    );

    const equipmentTable = buildPrintTableHtml(
      "تجهیزات",
      "تعداد، وضعیت و ساعات تجهیز",
      ["#", "عنوان", "بلوک کارکرد", "طبقه کارکرد", "محل کارکرد", "تعداد اعلامی", "وضعیت اعلامی", "تعداد تاییدی", "وضعیت تاییدی", "توضیحات"],
      compactEquipmentRows
        .map(
          (item, index) => `
          <tr>
            <td>${index + 1}</td>
            <td>${escHtml(textValue(item.equipment_label))}</td>
            <td>${escHtml(textValue(item.work_block))}</td>
            <td>${escHtml(textValue(item.work_floor))}</td>
            <td>${escHtml(textValue(item.work_location))}</td>
            <td>${escHtml(formatNumber(toNumber(item.claimed_count), 0))}</td>
            <td>${escHtml(textValue(item.claimed_status))}</td>
            <td>${escHtml(formatNumber(toNumber(item.verified_count), 0))}</td>
            <td>${escHtml(textValue(item.verified_status))}</td>
            <td>${escHtml(textValue(item.note))}</td>
          </tr>
        `
        )
        .join(""),
      "ردیف تجهیز برای این گزارش ثبت نشده است."
    );

    const activityTable = buildPrintTableHtml(
      "فعالیت‌های اجرایی",
      "فعالیت‌های روز و مقدار تجمیعی",
      ["#", "بلوک", "طبقه", "کد", "عنوان فعالیت", "مرحله PMS", "واحد", "نفرات", "امروز", "تجمیعی", "وضعیت", "علت توقف", "توضیح"],
      compactActivityRows
        .map(
          (item, index) => `
          <tr>
            <td>${index + 1}</td>
            <td>${escHtml(textValue(item.block))}</td>
            <td>${escHtml(textValue(item.floor))}</td>
            <td>${escHtml(textValue(item.activity_code))}</td>
            <td>${escHtml(textValue(item.activity_title))}</td>
            <td>${escHtml([textValue(item.pms_step_title), item.pms_step_weight_pct ? formatNumber(toNumber(item.pms_step_weight_pct), 0, "%") : ""].filter(Boolean).join(" - ") || "-")}</td>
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
        .join(""),
      "ردیف فعالیت برای این گزارش ثبت نشده است."
    );

    const materialTable = buildPrintTableHtml(
      "مصالح",
      "مصرف و مقدار تجمیعی",
      ["#", "عنوان", "بلوک مصرف", "طبقه مصرف", "محل مصرف", "واحد", "مصرف", "تجمیعی", "توضیح"],
      compactMaterialRows
        .map(
          (item, index) => `
          <tr>
            <td>${index + 1}</td>
            <td>${escHtml(textValue(item.title))}</td>
            <td>${escHtml(textValue(item.consumption_block))}</td>
            <td>${escHtml(textValue(item.consumption_floor))}</td>
            <td>${escHtml(textValue(item.consumption_location))}</td>
            <td>${escHtml(textValue(item.unit))}</td>
            <td>${escHtml(formatNumber(toNumber(item.consumed_quantity), 2))}</td>
            <td>${escHtml(formatNumber(toNumber(item.cumulative_quantity), 2))}</td>
            <td>${escHtml(textValue(item.note))}</td>
          </tr>
        `
        )
        .join(""),
      "ردیف مصالح برای این گزارش ثبت نشده است."
    );

    const issueTable = buildPrintTableHtml(
      "موانع / ریسک‌ها",
      "مشکلات، کمبودها، پیگیری‌ها و نظر مشاور",
      ["#", "نوع", "شرح", "مسئول", "موعد", "وضعیت", "نظر مشاور"],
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
            <td>${escHtml(textValue(item.review_note))}</td>
          </tr>
        `
        )
        .join(""),
      "موردی برای موانع / ریسک‌ها ثبت نشده است.",
      "issue-print-section"
    );

    const summarySection = `
    <section class="print-section print-summary-section">
      <div class="print-section-head">
        <h3>خلاصه مدیریت</h3>
        <p>کارهای روز و نظر مشاور</p>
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
    @page {
      size: A4;
      margin: 10mm 5mm 5mm;
      @top-center {
        content: "${repeatedPageHeader}";
        direction: rtl;
        font-family: Tahoma, "Segoe UI", Arial, sans-serif;
        font-size: 7px;
        font-weight: 700;
        color: #0b3a7a;
        border-bottom: 1px solid #cbd5e1;
        padding-bottom: 1.2mm;
      }
    }
    @page:first {
      margin: 5mm;
      @top-center {
        content: "";
        border-bottom: 0;
        padding-bottom: 0;
      }
    }
    * { box-sizing: border-box; }
    body { margin: 0; padding-bottom: 34mm; font-family: Tahoma, "Segoe UI", Arial, sans-serif; font-size: 8.4px; color: #0f172a; background: #ffffff; }
    .sheet {
      position: relative;
      border-top: 2px solid #1d4ed8;
      padding: 2px 0 34mm;
    }
    .letterhead {
      display: grid;
      grid-template-columns: 26px 1fr 106px;
      gap: 3px;
      align-items: center;
      border: 1px solid #c7d2fe;
      border-radius: 6px;
      background: linear-gradient(180deg, #eff6ff 0%, #ffffff 100%);
      padding: 2px 4px;
      margin-bottom: 2px;
    }
    .brand-mark {
      width: 22px;
      height: 22px;
      border-radius: 5px;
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
      padding: 1px 12px;
      border-radius: 999px;
      background: #dbeafe;
      color: #0b3a7a;
      font-size: 14px;
      font-weight: 900;
      line-height: 1.08;
      box-shadow: inset 0 0 0 1px #bfdbfe;
    }
    .letterhead-title p { display: none; }
    .letterhead-meta {
      border-right: 1px solid #cbd5e1;
      padding-right: 4px;
      font-size: 7.2px;
      line-height: 1.18;
    }
    .info-table {
      width: 100%;
      border-collapse: collapse;
      margin-bottom: 2px;
    }
    .info-table td {
      border: 1px solid #c7d2fe;
      border-radius: 5px;
      padding: 1px 3px;
      vertical-align: top;
      text-align: right;
    }
    .info-table span, .summary-card span { display: block; font-size: 6.9px; color: #475569; margin-bottom: 0; }
    .info-table strong, .summary-card strong { display: block; font-size: 7.8px; line-height: 1.12; }
    .summary-card {
      border: 1px solid #d2dcf5;
      border-radius: 5px;
      background: #f8fbff;
      padding: 1px 3px;
      min-height: 0;
    }
    .summary-card em { display: block; margin-top: 0; font-size: 7.2px; color: #166534; font-style: normal; }
    .summary-grid {
      display: grid;
      grid-template-columns: repeat(5, minmax(0, 1fr));
      gap: 2px;
      margin-bottom: 2px;
    }
    .sl-report-summary-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 2px;
    }
    .sl-report-summary-box {
      border: 1px solid #cbd5e1;
      border-radius: 5px;
      background: #f8fbff;
      padding: 1px 4px;
      min-height: 0;
    }
    .sl-report-summary-box-title {
      font-size: 7.3px;
      font-weight: 800;
      color: #1d4ed8;
      margin-bottom: 1px;
    }
    .sl-report-summary-box-text {
      font-size: 7.7px;
      line-height: 1.22;
      white-space: normal;
      word-break: break-word;
    }
    .print-summary-section .sl-report-summary-grid {
      border: 1px solid #c8d7f1;
      border-top: 0;
      border-radius: 0 0 5px 5px;
      padding: 2px;
      margin-bottom: 0;
    }
    .section-box {
      border: 1px solid #c8d7f1;
      border-radius: 5px;
      margin-bottom: 2px;
    }
    .section-title {
      background: #edf4ff;
      padding: 1px 5px;
      font-weight: 800;
      font-size: 9.2px;
      color: #0b3a7a;
      border-bottom: 1px solid #c8d7f1;
    }
    .section-content {
      padding: 2px 4px;
      line-height: 1.28;
      font-size: 7.7px;
      white-space: pre-wrap;
      word-break: break-word;
    }
    .print-section { margin-bottom: 2px; }
    .print-summary-section,
    .qc-print-section { break-inside: avoid; }
    .print-section-head {
      display: flex;
      justify-content: space-between;
      align-items: flex-end;
      background: #edf4ff;
      border: 1px solid #c8d7f1;
      border-bottom: 0;
      border-radius: 5px 5px 0 0;
      padding: 1px 4px;
    }
    .print-section-head h3 { margin: 0; font-size: 9.6px; font-weight: 900; color: #0b3a7a; }
    .print-section-head p { margin: 0; font-size: 6.9px; color: #475569; }
    table { width: 100%; border-collapse: collapse; font-size: 7.45px; }
    thead { display: table-header-group; }
    tr { page-break-inside: avoid; break-inside: avoid; }
    th, td { border: 1px solid #cfd9ea; padding: 1.1px 2px; vertical-align: top; text-align: right; line-height: 1.12; }
    thead th { background: #f0f6ff; font-weight: 900; color: #0b3a7a; }
    .manpower-print-section table { table-layout: fixed; }
    .manpower-print-section th:nth-child(1), .manpower-print-section td:nth-child(1) { width: 4%; }
    .manpower-print-section th:nth-child(2), .manpower-print-section td:nth-child(2) { width: 26%; }
    .manpower-print-section th:nth-child(3), .manpower-print-section td:nth-child(3) { width: 12%; }
    .manpower-print-section th:nth-child(4), .manpower-print-section td:nth-child(4) { width: 6%; }
    .manpower-print-section th:nth-child(5), .manpower-print-section td:nth-child(5) { width: 12%; }
    .manpower-print-section th:nth-child(6), .manpower-print-section td:nth-child(6) { width: 7%; }
    .manpower-print-section th:nth-child(7), .manpower-print-section td:nth-child(7),
    .manpower-print-section th:nth-child(8), .manpower-print-section td:nth-child(8) { width: 8%; }
    .manpower-print-section th:nth-child(9), .manpower-print-section td:nth-child(9) { width: 17%; }
    .issue-print-section table { table-layout: fixed; }
    .issue-print-section th:nth-child(1), .issue-print-section td:nth-child(1) { width: 4%; }
    .issue-print-section th:nth-child(2), .issue-print-section td:nth-child(2) { width: 8%; }
    .issue-print-section th:nth-child(3), .issue-print-section td:nth-child(3) { width: 52%; }
    .issue-print-section th:nth-child(4), .issue-print-section td:nth-child(4) { width: 8%; }
    .issue-print-section th:nth-child(5), .issue-print-section td:nth-child(5) { width: 6%; }
    .issue-print-section th:nth-child(6), .issue-print-section td:nth-child(6) { width: 7%; }
    .issue-print-section th:nth-child(7), .issue-print-section td:nth-child(7) { width: 15%; }
    .empty-row { text-align: center; color: #64748b; padding: 1.5px; }
    .two-column-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 3px;
      align-items: start;
      margin-bottom: 2px;
    }
    .two-column-grid .qc-print-section .summary-grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 2px;
    }
    .qc-print-section .section-box { margin-bottom: 0; }
    .signature-grid {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 3px;
      margin-top: 2px;
    }
    .signature-card {
      border: 1px solid #cbd5e1;
      border-radius: 5px;
      min-height: 30px;
      padding: 2px 4px;
      break-inside: avoid;
    }
    .signature-card h4 { margin: 0; font-size: 7.8px; }
    .signature-card .name { font-weight: 700; min-height: 7px; line-height: 1.1; font-size: 7.4px; }
    .signature-card .date { color: #475569; margin-top: 0; font-size: 6.5px; }
    .signature-card .line { margin-top: 2px; border-top: 1px dashed #64748b; padding-top: 0; font-size: 6.4px; color: #64748b; }
    .print-footer {
      position: fixed;
      left: 0;
      right: 0;
      bottom: 0;
      display: block;
      font-size: 6.6px;
      color: #475569;
      border-top: 1px solid #cbd5e1;
      padding-top: 1px;
      background: #ffffff;
    }
    .print-footer .signature-grid { margin: 0 0 1px; }
    .print-footer .signature-card { min-height: 18px; padding: 1px 4px; }
    .print-footer .signature-card h4 { font-size: 7.2px; }
    .print-footer .signature-card .name { min-height: 6px; font-size: 6.8px; }
    .print-footer .signature-card .date { font-size: 6.2px; }
    .print-footer .signature-card .line { margin-top: 1px; }
    .approval-scope-note {
      border: 1px solid #bfdbfe;
      border-radius: 4px;
      background: #eff6ff;
      color: #1e3a8a;
      padding: 1px 4px;
      margin: 1px 0;
      font-size: 5.8px;
      line-height: 1.28;
      text-align: right;
    }
    .print-footer-meta {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 6px;
      border-top: 1px solid #e2e8f0;
      padding-top: 1px;
    }
    .print-footer-meta span { min-width: 0; }
    .print-footer-meta span:first-child {
      max-width: 48%;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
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
        <div><strong>وضعیت:</strong> ${escHtml(printStatusLabel(row.status_code))}</div>
        <div><strong>وضعیت کارگاه:</strong> ${escHtml(workStatusLabelFa(row.work_status))}</div>
      </div>
    </header>

    ${buildSiteLogPrintInfoTableHtml(row)}

    ${buildPrintMetricsHtml(row)}

    ${summarySection}

    ${issueTable}
    ${activityTable}
    ${mode === "full" ? `<div class="two-column-grid">${manpowerTable}${equipmentTable}</div>` : ""}
    <div class="two-column-grid">${materialTable}${qcSection}</div>

  </div>

  <div class="print-footer">
    <div class="signature-grid">
      <div class="signature-card">
        <h4>ارسال پیمانکار</h4>
        <div class="name">${escHtml(textValue(row.submitted_by_name, "ثبت نشده"))}</div>
        <div class="date">تاریخ: ${escHtml(formatShamsiDateTime(row.submitted_at))}</div>
        <div class="line">مهر / امضا</div>
      </div>
      <div class="signature-card">
        <h4>رویت و ثبت مشاور</h4>
        <div class="name">${escHtml(textValue(row.verified_by_name, "ثبت نشده"))}</div>
        <div class="date">تاریخ: ${escHtml(formatShamsiDateTime(row.verified_at))}</div>
        <div class="line">مهر / امضا</div>
      </div>
      <div class="signature-card">
        <h4>کارفرما</h4>
        <div class="name">نام / سمت</div>
        <div class="date">تاریخ:</div>
        <div class="line">مهر / امضا</div>
      </div>
    </div>
    <div class="approval-scope-note">${escHtml(SITE_LOG_APPROVAL_SCOPE_NOTE)}</div>
    <div class="print-footer-meta">
      <span>گزارش کارگاهی: ${escHtml(textValue(row.log_no))} | ${escHtml(projectTitle)}</span>
      <span>تاریخ چاپ: ${escHtml(printTime)}</span>
      <span>صفحه <span class="print-page-number"></span></span>
    </div>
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
