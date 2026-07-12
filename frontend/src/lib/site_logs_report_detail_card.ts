import { formatShamsiDate, formatShamsiDateTime } from "./persian_datetime";
import { formatNumber, logTypeLabelFa, statusLabelFa, textValue, workStatusLabelFa } from "./site_logs_display";
import type { SiteLogReportDetailSections } from "./site_logs_report_detail_sections";
import { sumRows, summaryBlockText } from "./site_logs_report_helpers";
import type { SiteLogReportRenderers } from "./site_logs_report_renderers";

type DetailRow = Record<string, unknown>;
type Escaper = (value: unknown) => string;
type LabelResolver = (value: unknown) => string;
type StatusClassResolver = (value: unknown) => string;

export type SiteLogReportDetailCardRenderers = {
  renderNarrativeSummaryBoxes(row: DetailRow, printable?: boolean): string;
  renderDetailCardHtml(row: DetailRow): string;
};

type SiteLogReportDetailCardDeps = {
  esc: Escaper;
  projectName: LabelResolver;
  statusClass: StatusClassResolver;
  renderDetailPill: SiteLogReportRenderers["renderDetailPill"];
  renderMetaItem: SiteLogReportRenderers["renderMetaItem"];
  renderCompareMetric: SiteLogReportRenderers["renderCompareMetric"];
  renderApprovalFlow: SiteLogReportDetailSections["renderApprovalFlow"];
  renderManpowerDetail: SiteLogReportDetailSections["renderManpowerDetail"];
  renderEquipmentDetail: SiteLogReportDetailSections["renderEquipmentDetail"];
  renderActivityDetail: SiteLogReportDetailSections["renderActivityDetail"];
  renderMaterialDetail: SiteLogReportDetailSections["renderMaterialDetail"];
  renderIssueDetail: SiteLogReportDetailSections["renderIssueDetail"];
  renderReportAttachmentDetail: SiteLogReportDetailSections["renderReportAttachmentDetail"];
  renderQcDetail: SiteLogReportDetailSections["renderQcDetail"];
};

function asDetailRows(value: unknown): DetailRow[] {
  return Array.isArray(value) ? (value as DetailRow[]) : [];
}

export function createSiteLogReportDetailCard(deps: SiteLogReportDetailCardDeps): SiteLogReportDetailCardRenderers {
  const {
    esc,
    projectName,
    statusClass,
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
  } = deps;

  function renderNarrativeSummaryBoxes(row: DetailRow, printable = false): string {
    const currentText = summaryBlockText(row, "current_work_summary");
    const secondBoxTitle = printable ? "نظر مشاور / ناظر" : "برنامه بعدی";
    const secondBoxText = printable ? String(row.consultant_review_note ?? "").trim() : summaryBlockText(row, "next_plan_summary");
    const emptyText = printable ? "—" : "ثبت نشده";
    return `
    <div class="sl-report-summary-grid">
      <article class="sl-report-summary-box">
        <div class="sl-report-summary-box-title">کارهای در حال انجام</div>
        <div class="sl-report-summary-box-text">${esc(currentText || emptyText)}</div>
      </article>
      <article class="sl-report-summary-box">
        <div class="sl-report-summary-box-title">${esc(secondBoxTitle)}</div>
        <div class="sl-report-summary-box-text">${esc(secondBoxText || emptyText)}</div>
      </article>
    </div>
  `;
  }

  function renderDetailActions(): string {
    return `
      <div class="sl-report-print-actions">
        <button type="button" class="btn btn-secondary" data-sl-action="download-detail-pdf">
          <span class="material-icons-round">picture_as_pdf</span>
          دانلود PDF
        </button>
        <button type="button" class="btn btn-secondary" data-sl-action="print-detail-full">
          <span class="material-icons-round">print</span>
          چاپ کامل
        </button>
      </div>
    `;
  }

  function renderDetailHero(row: DetailRow): string {
    return `
      <section class="sl-report-hero">
        <div class="sl-report-hero-main">
          <div class="sl-report-kicker">گزارش کارگاهی</div>
          <h3 class="sl-report-no">${esc(textValue(row.log_no))}</h3>
          <div class="sl-report-pills">
            <span class="module-crud-status is-${statusClass(row.status_code)}">${esc(statusLabelFa(row.status_code))}</span>
            ${renderDetailPill("نوع", logTypeLabelFa(row.log_type))}
            ${renderDetailPill("وضعیت کارگاه", workStatusLabelFa(row.work_status))}
            ${renderDetailPill("تاریخ", formatShamsiDate(row.log_date))}
            ${renderDetailPill("شیفت", textValue(row.shift_label || row.shift))}
            ${renderDetailPill("موضوع قرارداد", textValue(row.contract_subject))}
            ${renderDetailPill("شماره قرارداد", textValue(row.contract_number))}
            ${renderDetailPill("وضعیت جوی", textValue(row.weather_label || row.weather))}
            ${renderDetailPill("نام پروژه", projectName(row.project_code))}
          </div>
        </div>
        <div class="sl-report-hero-side">
          ${renderMetaItem("کد پروژه", row.project_code)}
          ${renderMetaItem("پروژه", projectName(row.project_code))}
          ${renderMetaItem("سازمان", row.organization_name)}
          ${renderMetaItem("موضوع قرارداد", row.contract_subject)}
          ${renderMetaItem("شماره قرارداد", row.contract_number)}
          ${renderMetaItem("بلوک", row.contract_block)}
          ${renderMetaItem("شیفت", row.shift_label || row.shift)}
          ${renderMetaItem("ثبت‌کننده", row.created_by_name)}
        </div>
      </section>
    `;
  }

  function renderBaseInfoSection(row: DetailRow): string {
    return `
      <section class="sl-report-section">
        <div class="sl-report-section-head">
          <div>
            <h4 class="sl-report-section-title">اطلاعات پایه گزارش</h4>
            <p class="sl-report-section-subtitle">شناسه‌ها، وضعیت گردش‌کار و اطلاعات ثبت و تایید گزارش.</p>
          </div>
        </div>
        <div class="sl-report-meta-grid">
          ${renderMetaItem("شناسه گزارش", row.id)}
          ${renderMetaItem("تاریخ گزارش", formatShamsiDate(row.log_date))}
          ${renderMetaItem("وضعیت", statusLabelFa(row.status_code))}
          ${renderMetaItem("وضعیت کارگاه", workStatusLabelFa(row.work_status))}
          ${renderMetaItem("نوع گزارش", logTypeLabelFa(row.log_type))}
          ${renderMetaItem("موضوع قرارداد", row.contract_subject)}
          ${renderMetaItem("شماره قرارداد", row.contract_number)}
          ${renderMetaItem("بلوک", row.contract_block)}
          ${renderMetaItem("شیفت", row.shift_label || row.shift)}
          ${renderMetaItem("تاریخ ایجاد", formatShamsiDateTime(row.created_at))}
          ${renderMetaItem("آخرین بروزرسانی", formatShamsiDateTime(row.updated_at))}
          ${renderMetaItem("ارسال‌شده توسط", row.submitted_by_name)}
          ${renderMetaItem("تاریخ ارسال", formatShamsiDateTime(row.submitted_at))}
          ${renderMetaItem("تاییدشده توسط", row.verified_by_name)}
          ${renderMetaItem("تاریخ تایید", formatShamsiDateTime(row.verified_at))}
        </div>
      </section>
    `;
  }

  function renderManagementSummarySection(row: DetailRow): string {
    return `
      <section class="sl-report-summary-card">
        <div class="sl-report-summary-head">
          <span class="material-icons-round">notes</span>
          <strong>خلاصه مدیریت</strong>
        </div>
        ${renderNarrativeSummaryBoxes(row)}
      </section>
    `;
  }

  function renderMetricsSection(manpowerRows: DetailRow[], equipmentRows: DetailRow[], activityRows: DetailRow[]): string {
    const claimedManpowerCount = formatNumber(sumRows(manpowerRows, "claimed_count"), 0, " نفر");
    const verifiedManpowerCount = formatNumber(sumRows(manpowerRows, "verified_count"), 0, " نفر");
    const claimedManpowerHours = formatNumber(sumRows(manpowerRows, "claimed_hours"), 1, " ساعت");
    const verifiedManpowerHours = formatNumber(sumRows(manpowerRows, "verified_hours"), 1, " ساعت");
    const claimedEquipmentCount = formatNumber(sumRows(equipmentRows, "claimed_count"), 0, " دستگاه");
    const verifiedEquipmentCount = formatNumber(sumRows(equipmentRows, "verified_count"), 0, " دستگاه");
    const claimedEquipmentHours = formatNumber(sumRows(equipmentRows, "claimed_hours"), 1, " ساعت");
    const verifiedEquipmentHours = formatNumber(sumRows(equipmentRows, "verified_hours"), 1, " ساعت");
    const activityCount = formatNumber(activityRows.length || 0, 0, " ردیف");
    const blockedActivities = formatNumber(
      activityRows.filter((row) => String(row.stop_reason ?? "").trim()).length,
      0,
      " ردیف"
    );

    return `
      <section class="sl-report-section">
        <div class="sl-report-section-head">
          <div>
            <h4 class="sl-report-section-title">خلاصه اعلامی و تاییدی</h4>
            <p class="sl-report-section-subtitle">مرور سریع خروجی پیمانکار در کنار مقدار تاییدشده توسط مشاور.</p>
          </div>
        </div>
        <div class="sl-report-metrics-grid">
          ${renderCompareMetric("تعداد نفرات", "groups", claimedManpowerCount, verifiedManpowerCount, "جمع تعداد نیروهای ثبت‌شده در این گزارش")}
          ${renderCompareMetric("ساعات نفرات", "schedule", claimedManpowerHours, verifiedManpowerHours, "جمع ساعات کارکرد ثبت‌شده برای نفرات")}
          ${renderCompareMetric("تعداد تجهیزات", "construction", claimedEquipmentCount, verifiedEquipmentCount, "جمع تعداد تجهیزات ثبت‌شده در این گزارش")}
          ${renderCompareMetric("ساعات تجهیزات", "precision_manufacturing", claimedEquipmentHours, verifiedEquipmentHours, "جمع ساعات کارکرد تجهیزات")}
          ${renderCompareMetric("فعالیت‌های اجرایی", "insights", activityCount, blockedActivities, "تعداد کل فعالیت‌ها در کنار تعداد ردیف‌های متوقف", "کل ردیف‌ها", "دارای توقف")}
        </div>
      </section>
    `;
  }

  function renderConsultantReviewNoteSection(row: DetailRow): string {
    const note = String(row.consultant_review_note ?? "").trim();
    return `
      <section class="sl-report-section">
        <div class="sl-report-section-head">
          <div>
            <h4 class="sl-report-section-title">نظر مشاور / ناظر</h4>
            <p class="sl-report-section-subtitle">آخرین نظر ثبت‌شده مشاور درباره این گزارش.</p>
          </div>
        </div>
        <div class="sl-report-summary-box-text">${esc(note || "ثبت نشده است.")}</div>
      </section>
    `;
  }

  function renderDetailCardHtml(row: DetailRow): string {
    const manpowerRows = asDetailRows(row.manpower_rows);
    const equipmentRows = asDetailRows(row.equipment_rows);
    const activityRows = asDetailRows(row.activity_rows);
    const materialRows = asDetailRows(row.material_rows);
    const issueRows = asDetailRows(row.issue_rows);
    const attachmentRows = asDetailRows(row.attachment_rows);

    return `
    <article class="sl-report-detail">
      ${renderDetailActions()}
      ${renderDetailHero(row)}
      ${renderBaseInfoSection(row)}
      ${renderManagementSummarySection(row)}
      ${renderMetricsSection(manpowerRows, equipmentRows, activityRows)}
      ${renderManpowerDetail(manpowerRows)}
      ${renderEquipmentDetail(equipmentRows)}
      ${renderActivityDetail(activityRows)}
      ${renderMaterialDetail(materialRows)}
      ${renderIssueDetail(issueRows)}
      ${renderReportAttachmentDetail(attachmentRows)}
      ${renderQcDetail(row)}
      ${renderConsultantReviewNoteSection(row)}
      ${renderApprovalFlow(row)}
    </article>
  `;
  }

  return {
    renderNarrativeSummaryBoxes,
    renderDetailCardHtml,
  };
}
