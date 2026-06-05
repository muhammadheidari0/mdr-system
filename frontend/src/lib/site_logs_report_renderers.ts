import { formatShamsiDateTime } from "./persian_datetime";
import { textValue } from "./site_logs_display";

type Escaper = (value: unknown) => string;

export type SiteLogReportRenderers = {
  renderDetailPill(label: string, value: string, tone?: string): string;
  renderMetaItem(label: string, value: unknown, extraClass?: string): string;
  renderCompareMetric(
    title: string,
    icon: string,
    claimedValue: string,
    verifiedValue: string,
    note: string,
    claimedLabel?: string,
    verifiedLabel?: string
  ): string;
  renderSectionCard(title: string, subtitle: string, body: string, count?: number): string;
  renderEmptySection(message: string): string;
  renderSignatureStage(title: string, person: unknown, dateValue: unknown, tone?: string): string;
};

export function createSiteLogReportRenderers(esc: Escaper): SiteLogReportRenderers {
  function renderDetailPill(label: string, value: string, tone = "muted"): string {
    return `
    <div class="sl-report-pill ${tone ? `is-${tone}` : ""}">
      <span class="sl-report-pill-label">${esc(label)}</span>
      <strong class="sl-report-pill-value">${esc(value)}</strong>
    </div>
  `;
  }

  function renderMetaItem(label: string, value: unknown, extraClass = ""): string {
    return `
    <div class="sl-report-meta-item ${extraClass}">
      <span class="sl-report-meta-label">${esc(label)}</span>
      <strong class="sl-report-meta-value">${esc(textValue(value))}</strong>
    </div>
  `;
  }

  function renderCompareMetric(
    title: string,
    icon: string,
    claimedValue: string,
    verifiedValue: string,
    note: string,
    claimedLabel = "اعلامی پیمانکار",
    verifiedLabel = "تایید مشاور"
  ): string {
    return `
    <article class="sl-report-metric">
      <div class="sl-report-metric-head">
        <span class="material-icons-round">${esc(icon)}</span>
        <strong>${esc(title)}</strong>
      </div>
      <div class="sl-report-metric-values">
        <div class="sl-report-metric-side is-claimed">
          <span>${esc(claimedLabel)}</span>
          <strong>${esc(claimedValue)}</strong>
        </div>
        <div class="sl-report-metric-side is-verified">
          <span>${esc(verifiedLabel)}</span>
          <strong>${esc(verifiedValue)}</strong>
        </div>
      </div>
      <div class="sl-report-metric-note">${esc(note)}</div>
    </article>
  `;
  }

  function renderSectionCard(title: string, subtitle: string, body: string, count = 0): string {
    return `
    <section class="sl-report-section">
      <div class="sl-report-section-head">
        <div>
          <h4 class="sl-report-section-title">${esc(title)}</h4>
          <p class="sl-report-section-subtitle">${esc(subtitle)}</p>
        </div>
        <span class="doc-muted-pill">${count} ردیف</span>
      </div>
      ${body}
    </section>
  `;
  }

  function renderEmptySection(message: string): string {
    return `<div class="sl-report-empty">${esc(message)}</div>`;
  }

  function renderSignatureStage(title: string, person: unknown, dateValue: unknown, tone = "default"): string {
    const personText = textValue(person, "ثبت نشده");
    const dateText = personText === "ثبت نشده" ? "—" : formatShamsiDateTime(dateValue);
    return `
    <article class="sl-report-signature-card is-${tone}">
      <div class="sl-report-signature-title">${esc(title)}</div>
      <div class="sl-report-signature-name">${esc(personText)}</div>
      <div class="sl-report-signature-date">${esc(dateText)}</div>
      <div class="sl-report-signature-line">مهر / امضا</div>
    </article>
  `;
  }

  return {
    renderDetailPill,
    renderMetaItem,
    renderCompareMetric,
    renderSectionCard,
    renderEmptySection,
    renderSignatureStage,
  };
}
