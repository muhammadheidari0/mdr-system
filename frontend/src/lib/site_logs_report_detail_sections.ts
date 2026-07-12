import { formatShamsiDate } from "./persian_datetime";
import { formatNumber, textValue, toNumber } from "./site_logs_display";
import type { SiteLogReportRenderers } from "./site_logs_report_renderers";

type Escaper = (value: unknown) => string;
type DetailRow = Record<string, unknown>;
type AttachmentFilesRenderer = (row: DetailRow) => string;

export type SiteLogReportDetailSections = {
  renderApprovalFlow(row: DetailRow): string;
  renderManpowerDetail(rows: DetailRow[]): string;
  renderEquipmentDetail(rows: DetailRow[]): string;
  renderActivityDetail(rows: DetailRow[]): string;
  renderMaterialDetail(rows: DetailRow[]): string;
  renderIssueDetail(rows: DetailRow[]): string;
  renderReportAttachmentDetail(rows: DetailRow[]): string;
  renderQcDetail(row: DetailRow): string;
};

type SiteLogReportDetailSectionDeps = {
  esc: Escaper;
  renderSectionCard: SiteLogReportRenderers["renderSectionCard"];
  renderEmptySection: SiteLogReportRenderers["renderEmptySection"];
  renderSignatureStage: SiteLogReportRenderers["renderSignatureStage"];
  rowAttachmentFilesDetailHtml: AttachmentFilesRenderer;
  reportAttachmentFilesDetailHtml: AttachmentFilesRenderer;
};

export function createSiteLogReportDetailSections(deps: SiteLogReportDetailSectionDeps): SiteLogReportDetailSections {
  const {
    esc,
    renderSectionCard,
    renderEmptySection,
    renderSignatureStage,
    rowAttachmentFilesDetailHtml,
    reportAttachmentFilesDetailHtml,
  } = deps;

  function renderApprovalFlow(row: DetailRow): string {
    const body = `
    <div class="sl-report-signature-grid">
      ${renderSignatureStage("ثبت اولیه", row.created_by_name, row.created_at, "created")}
      ${renderSignatureStage("ارسال پیمانکار", row.submitted_by_name, row.submitted_at, "submitted")}
      ${renderSignatureStage("تایید مشاور", row.verified_by_name, row.verified_at, "verified")}
    </div>
  `;
    return renderSectionCard("گردش ثبت و تایید", "این بخش برای نسخه‌ی چاپی و بایگانی گزارش قابل استفاده است.", body, 3);
  }

  function renderManpowerDetail(rows: DetailRow[]): string {
    if (!rows.length) {
      return renderSectionCard("نفرات", "نمایش مقایسه تعداد و ساعات اعلامی با تاییدی.", renderEmptySection("برای این گزارش ردیف نفرات ثبت نشده است."), 0);
    }
    const body = `
    <div class="sl-report-table-wrap">
      <table class="module-crud-table sl-report-table">
        <thead>
          <tr>
            <th rowspan="2">#</th>
            <th rowspan="2">کد نقش</th>
            <th rowspan="2">عنوان نقش</th>
            <th rowspan="2">واحد / بخش کاری</th>
            <th rowspan="2">بلوک</th>
            <th rowspan="2">طبقه</th>
            <th rowspan="2">محل</th>
            <th colspan="2">اعلامی پیمانکار</th>
            <th colspan="2">تایید مشاور</th>
            <th rowspan="2">فایل‌ها</th>
            <th rowspan="2">توضیحات</th>
          </tr>
          <tr>
            <th>تعداد</th>
            <th>ساعت</th>
            <th>تعداد</th>
            <th>ساعت</th>
          </tr>
        </thead>
        <tbody>
          ${rows
            .map((row, index) => {
              return `
                <tr>
                  <td>${index + 1}</td>
                  <td class="sl-report-code-cell">${esc(textValue(row.role_code))}</td>
                  <td>${esc(textValue(row.role_label))}</td>
                  <td>${esc(textValue(row.work_section_label))}</td>
                  <td>${esc(textValue(row.work_block))}</td>
                  <td>${esc(textValue(row.work_floor))}</td>
                  <td>${esc(textValue(row.work_location))}</td>
                  <td>${esc(formatNumber(toNumber(row.claimed_count), 0))}</td>
                  <td>${esc(formatNumber(toNumber(row.claimed_hours), 1))}</td>
                  <td>${esc(formatNumber(toNumber(row.verified_count), 0))}</td>
                  <td>${esc(formatNumber(toNumber(row.verified_hours), 1))}</td>
                  <td>${rowAttachmentFilesDetailHtml(row)}</td>
                  <td class="sl-report-note-cell">${esc(textValue(row.note))}</td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    </div>
  `;
    return renderSectionCard("نفرات", "نمایش مقایسه تعداد و ساعات اعلامی با تاییدی.", body, rows.length);
  }

  function renderEquipmentDetail(rows: DetailRow[]): string {
    if (!rows.length) {
      return renderSectionCard("تجهیزات", "تعداد، وضعیت و ساعات تجهیز در دو ستون اعلامی و تاییدی.", renderEmptySection("برای این گزارش ردیف تجهیز ثبت نشده است."), 0);
    }
    const body = `
    <div class="sl-report-table-wrap">
      <table class="module-crud-table sl-report-table">
        <thead>
          <tr>
            <th rowspan="2">#</th>
            <th rowspan="2">کد تجهیز</th>
            <th rowspan="2">عنوان تجهیز</th>
            <th rowspan="2">بلوک کارکرد</th>
            <th rowspan="2">طبقه کارکرد</th>
            <th rowspan="2">محل کارکرد</th>
            <th colspan="3">اعلامی پیمانکار</th>
            <th colspan="3">تایید مشاور</th>
            <th rowspan="2">فایل‌ها</th>
            <th rowspan="2">توضیحات</th>
          </tr>
          <tr>
            <th>تعداد</th>
            <th>وضعیت</th>
            <th>ساعت</th>
            <th>تعداد</th>
            <th>وضعیت</th>
            <th>ساعت</th>
          </tr>
        </thead>
        <tbody>
          ${rows
            .map((row, index) => {
              return `
                <tr>
                  <td>${index + 1}</td>
                  <td class="sl-report-code-cell">${esc(textValue(row.equipment_code))}</td>
                  <td>${esc(textValue(row.equipment_label))}</td>
                  <td>${esc(textValue(row.work_block))}</td>
                  <td>${esc(textValue(row.work_floor))}</td>
                  <td>${esc(textValue(row.work_location))}</td>
                  <td>${esc(formatNumber(toNumber(row.claimed_count), 0))}</td>
                  <td>${esc(textValue(row.claimed_status))}</td>
                  <td>${esc(formatNumber(toNumber(row.claimed_hours), 1))}</td>
                  <td>${esc(formatNumber(toNumber(row.verified_count), 0))}</td>
                  <td>${esc(textValue(row.verified_status))}</td>
                  <td>${esc(formatNumber(toNumber(row.verified_hours), 1))}</td>
                  <td>${rowAttachmentFilesDetailHtml(row)}</td>
                  <td class="sl-report-note-cell">${esc(textValue(row.note))}</td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    </div>
  `;
    return renderSectionCard("تجهیزات", "تعداد، وضعیت و ساعات تجهیز در دو ستون اعلامی و تاییدی.", body, rows.length);
  }

  function renderActivityDetail(rows: DetailRow[]): string {
    if (!rows.length) {
      return renderSectionCard("فعالیت‌های اجرایی", "نمایش جزئیات روزانه و تجمیعی فعالیت‌های ثبت‌شده.", renderEmptySection("برای این گزارش فعالیتی ثبت نشده است."), 0);
    }
    const body = `
    <div class="sl-report-table-wrap">
      <table class="module-crud-table sl-report-table">
        <thead>
          <tr>
            <th>ردیف</th>
            <th>بلوک</th>
            <th>طبقه</th>
            <th>کد</th>
            <th>عنوان فعالیت</th>
            <th>مرحله PMS</th>
            <th>واحد</th>
            <th>نفرات</th>
            <th>امروز</th>
            <th>تجمیعی</th>
            <th>وضعیت</th>
            <th>علت توقف</th>
            <th>فایل‌ها</th>
            <th>توضیح</th>
          </tr>
        </thead>
        <tbody>
          ${rows
            .map((row, index) => {
              return `
                <tr>
                  <td>${index + 1}</td>
                  <td>${esc(textValue(row.block))}</td>
                  <td>${esc(textValue(row.floor))}</td>
                  <td class="sl-report-code-cell">${esc(textValue(row.activity_code))}</td>
                  <td>${esc(textValue(row.activity_title))}</td>
                  <td>${esc([textValue(row.pms_step_title), row.pms_step_weight_pct ? formatNumber(toNumber(row.pms_step_weight_pct), 0, "%") : ""].filter(Boolean).join(" - ") || "-")}</td>
                  <td>${esc(textValue(row.unit))}</td>
                  <td>${esc(formatNumber(toNumber(row.personnel_count), 0))}</td>
                  <td>${esc(formatNumber(toNumber(row.today_quantity), 2))}</td>
                  <td>${esc(formatNumber(toNumber(row.cumulative_quantity), 2))}</td>
                  <td>${esc(textValue(row.activity_status))}</td>
                  <td>${esc(textValue(row.stop_reason))}</td>
                  <td>${rowAttachmentFilesDetailHtml(row)}</td>
                  <td class="sl-report-note-cell">${esc(textValue(row.note))}</td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    </div>
  `;
    return renderSectionCard("فعالیت‌های اجرایی", "نمایش جزئیات روزانه و تجمیعی فعالیت‌های ثبت‌شده.", body, rows.length);
  }

  function renderMaterialDetail(rows: DetailRow[]): string {
    if (!rows.length) {
      return renderSectionCard("مصالح", "مصرف و مقدار تجمیعی مصالح در این گزارش.", renderEmptySection("برای این گزارش ردیف مصالح ثبت نشده است."), 0);
    }
    const body = `
    <div class="sl-report-table-wrap">
      <table class="module-crud-table sl-report-table">
        <thead>
          <tr>
            <th>ردیف</th>
            <th>کد</th>
            <th>عنوان</th>
            <th>بلوک مصرف</th>
            <th>طبقه مصرف</th>
            <th>محل مصرف</th>
            <th>واحد</th>
            <th>مصرف</th>
            <th>تجمیعی</th>
            <th>فایل‌ها</th>
            <th>توضیح</th>
          </tr>
        </thead>
        <tbody>
          ${rows
            .map(
              (row, index) => `
                <tr>
                  <td>${index + 1}</td>
                  <td class="sl-report-code-cell">${esc(textValue(row.material_code))}</td>
                  <td>${esc(textValue(row.title))}</td>
                  <td>${esc(textValue(row.consumption_block))}</td>
                  <td>${esc(textValue(row.consumption_floor))}</td>
                  <td>${esc(textValue(row.consumption_location))}</td>
                  <td>${esc(textValue(row.unit))}</td>
                  <td>${esc(formatNumber(toNumber(row.consumed_quantity), 2))}</td>
                  <td>${esc(formatNumber(toNumber(row.cumulative_quantity), 2))}</td>
                  <td>${rowAttachmentFilesDetailHtml(row)}</td>
                  <td class="sl-report-note-cell">${esc(textValue(row.note))}</td>
                </tr>
              `
            )
            .join("")}
        </tbody>
      </table>
    </div>
  `;
    return renderSectionCard("مصالح", "مصرف و مقدار تجمیعی مصالح در این گزارش.", body, rows.length);
  }

  function renderIssueDetail(rows: DetailRow[]): string {
    if (!rows.length) {
      return renderSectionCard("موانع / ریسک‌ها", "ثبت مشکلات، کمبودها و موارد نیازمند پیگیری.", renderEmptySection("برای این گزارش موردی در بخش موانع / ریسک‌ها ثبت نشده است."), 0);
    }
    const body = `
    <div class="sl-report-table-wrap">
      <table class="module-crud-table sl-report-table">
        <thead>
          <tr>
            <th>ردیف</th>
            <th>نوع</th>
            <th>شرح</th>
            <th>مسئول</th>
            <th>موعد</th>
            <th>وضعیت</th>
            <th>فایل‌ها</th>
            <th>توضیح</th>
            <th>نظر مشاور</th>
          </tr>
        </thead>
        <tbody>
          ${rows
            .map(
              (row, index) => `
                <tr>
                  <td>${index + 1}</td>
                  <td>${esc(textValue(row.issue_type_label || row.issue_type))}</td>
                  <td>${esc(textValue(row.description))}</td>
                  <td>${esc(textValue(row.responsible_party))}</td>
                  <td>${esc(formatShamsiDate(row.due_date))}</td>
                  <td>${esc(textValue(row.status))}</td>
                  <td>${rowAttachmentFilesDetailHtml(row)}</td>
                  <td class="sl-report-note-cell">${esc(textValue(row.note))}</td>
                  <td class="sl-report-note-cell">${esc(textValue(row.review_note))}</td>
                </tr>
              `
            )
            .join("")}
        </tbody>
      </table>
    </div>
  `;
    return renderSectionCard("موانع / ریسک‌ها", "ثبت مشکلات، کمبودها و موارد نیازمند پیگیری.", body, rows.length);
  }

  function renderReportAttachmentDetail(rows: DetailRow[]): string {
    if (!rows.length) {
      return renderSectionCard("پیوست‌ها", "ثبت ساختاریافته‌ی پیوست‌ها و ارجاع به فایل‌های گزارش.", renderEmptySection("برای این گزارش ردیف پیوست ساختاریافته ثبت نشده است."), 0);
    }
    const body = `
    <div class="sl-report-table-wrap">
      <table class="module-crud-table sl-report-table">
        <thead>
          <tr>
            <th>ردیف</th>
            <th>نوع</th>
            <th>عنوان</th>
            <th>مرجع</th>
            <th>توضیح</th>
            <th>فایل</th>
          </tr>
        </thead>
        <tbody>
          ${rows
            .map(
              (row, index) => `
                <tr>
                  <td>${index + 1}</td>
                  <td>${esc(textValue(row.attachment_type))}</td>
                  <td>${esc(textValue(row.title))}</td>
                  <td>${esc(textValue(row.reference_no))}</td>
                  <td class="sl-report-note-cell">${esc(textValue(row.note))}</td>
                  <td>${reportAttachmentFilesDetailHtml(row)}</td>
                </tr>
              `
            )
            .join("")}
        </tbody>
      </table>
    </div>
  `;
    return renderSectionCard("پیوست‌ها", "ثبت ساختاریافته‌ی پیوست‌ها و ارجاع به فایل‌های گزارش.", body, rows.length);
  }

  function renderQcDetail(row: DetailRow): string {
    const cards = `
    <div class="sl-qc-grid sl-qc-grid-detail">
      <article class="sl-qc-card"><span>تست</span><strong>${esc(String(Number(row.qc_test_count || 0)))}</strong></article>
      <article class="sl-qc-card"><span>بازرسی</span><strong>${esc(String(Number(row.qc_inspection_count || 0)))}</strong></article>
      <article class="sl-qc-card"><span>Punch باز</span><strong>${esc(String(Number(row.qc_open_punch_count || 0)))}</strong></article>
      <article class="sl-qc-card"><span>NCR باز</span><strong>${esc(String(Number(row.qc_open_ncr_count || 0)))}</strong></article>
    </div>
  `;
    const note = `
    <div class="sl-report-summary-box">
      <div class="sl-report-summary-box-title">شرح کیفیت / اقدام اصلاحی</div>
      <div class="sl-report-summary-box-text">${esc(textValue(row.qc_summary_note))}</div>
    </div>
  `;
    return renderSectionCard("QC", "خلاصه تست‌ها، بازرسی‌ها، NCR و موارد اصلاحی این گزارش.", cards + note, 4);
  }

  return {
    renderApprovalFlow,
    renderManpowerDetail,
    renderEquipmentDetail,
    renderActivityDetail,
    renderMaterialDetail,
    renderIssueDetail,
    renderReportAttachmentDetail,
    renderQcDetail,
  };
}
