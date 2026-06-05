import { upper } from "./site_logs_display";
import { SECTION_ATTACHMENT_CODES, type SectionKind } from "./site_logs_sections";

type AttachmentRow = Record<string, unknown>;
type Escaper = (value: unknown) => string;

export type SiteLogPreviewType = "pdf" | "image" | "";

function asRows(value: unknown): AttachmentRow[] {
  return Array.isArray(value) ? (value as AttachmentRow[]) : [];
}

function uniqueByPositiveId(files: AttachmentRow[]): AttachmentRow[] {
  const seen = new Set<number>();
  return files.filter((item) => {
    const id = Number(item.id || 0);
    if (id <= 0) return true;
    if (seen.has(id)) return false;
    seen.add(id);
    return true;
  });
}

export function attachmentDownloadUrl(row: AttachmentRow): string {
  const id = Number(row.id || 0);
  return id > 0 ? `/api/v1/site-logs/attachments/${id}/download` : "";
}

export function attachmentPreviewUrl(row: AttachmentRow): string {
  const id = Number(row.id || 0);
  return id > 0 ? `/api/v1/site-logs/attachments/${id}/preview` : "";
}

export function attachmentSectionCodeForRowSection(section: SectionKind): string {
  return SECTION_ATTACHMENT_CODES[section] || "GENERAL";
}

export function rowAttachmentFilesForRow(
  attachmentOptions: AttachmentRow[],
  section: SectionKind,
  row: AttachmentRow,
  index: number
): AttachmentRow[] {
  const sectionCode = attachmentSectionCodeForRowSection(section);
  const rowId = index + 1;
  const uploaded = attachmentOptions.filter(
    (item) => upper(item.section_code) === sectionCode && Number(item.row_id || 0) === rowId
  );
  const embedded = asRows(row.attachment_files);
  const legacyId = Number(row.linked_attachment_id || 0);
  const legacyName = String(row.linked_attachment_file_name || "").trim();
  const legacyUrl = String(row.linked_attachment_download_url || "").trim();
  const merged = [...embedded, ...uploaded];
  if (section === "report_attachment" && legacyId > 0 && legacyName && !merged.some((item) => Number(item.id || 0) === legacyId)) {
    merged.unshift({
      id: legacyId,
      file_name: legacyName,
      file_kind: row.linked_attachment_file_kind,
      download_url: legacyUrl,
      preview_url: attachmentPreviewUrl({ id: legacyId }),
    });
  }
  return uniqueByPositiveId(merged);
}

export function reportAttachmentFilesForRow(attachmentOptions: AttachmentRow[], row: AttachmentRow, index: number): AttachmentRow[] {
  return rowAttachmentFilesForRow(attachmentOptions, "report_attachment", row, index);
}

export function reportAttachmentFilesText(row: AttachmentRow): string {
  const files = asRows(row.attachment_files);
  if (files.length) return files.map((item) => String(item.file_name || "").trim()).filter(Boolean).join("، ");
  return String(row.linked_attachment_file_name || "").trim();
}

export function rowAttachmentFilesText(row: AttachmentRow): string {
  const files = asRows(row.attachment_files);
  if (!files.length) return "";
  return files.map((item) => String(item.file_name || "").trim()).filter(Boolean).join("، ");
}

export function attachmentFilesFromPayload(row: AttachmentRow, includeLegacyReportFile = false): AttachmentRow[] {
  const files = [...asRows(row.attachment_files)];
  if (includeLegacyReportFile) {
    const legacyId = Number(row.linked_attachment_id || 0);
    const legacyName = String(row.linked_attachment_file_name || "").trim();
    if (legacyId > 0 && legacyName && !files.some((item) => Number(item.id || 0) === legacyId)) {
      files.unshift({
        id: legacyId,
        file_name: legacyName,
        file_kind: row.linked_attachment_file_kind,
        download_url: row.linked_attachment_download_url,
        preview_url: attachmentPreviewUrl({ id: legacyId }),
      });
    }
  }
  return uniqueByPositiveId(files);
}

export function attachmentFileLinksHtml(files: AttachmentRow[], esc: Escaper): string {
  if (!files.length) return `<span class="sl-report-file-empty">-</span>`;
  return `
    <div class="sl-report-file-list">
      ${files
        .map((item) => {
          const name = String(item.file_name || "").trim() || "file";
          const previewUrl = String(item.preview_url || "").trim() || attachmentPreviewUrl(item);
          const downloadUrl = String(item.download_url || "").trim() || attachmentDownloadUrl(item);
          const id = Number(item.id || 0);
          const preview = previewUrl
            ? `<a class="sl-report-file-link" href="${esc(previewUrl)}" data-sl-action="preview-attachment" data-sl-attachment-id="${id}" data-sl-file-name="${esc(name)}">${esc(name)}</a>`
            : `<span class="sl-report-file-name">${esc(name)}</span>`;
          const download = downloadUrl
            ? `<a class="sl-report-file-action" href="${esc(downloadUrl)}" download>دانلود</a>`
            : "";
          return `<span class="sl-report-file-item">${preview}${download}</span>`;
        })
        .join("")}
    </div>
  `;
}

export function rowAttachmentFilesDetailHtml(row: AttachmentRow, esc: Escaper): string {
  return attachmentFileLinksHtml(attachmentFilesFromPayload(row), esc);
}

export function reportAttachmentFilesDetailHtml(row: AttachmentRow, esc: Escaper): string {
  return attachmentFileLinksHtml(attachmentFilesFromPayload(row, true), esc);
}

export function siteLogPreviewUnsupportedMessage(): string {
  return "پیش‌نمایش فقط برای فایل‌های PDF و تصویری پشتیبانی می‌شود. برای این فایل از دانلود استفاده کنید.";
}

export function siteLogPreviewType(contentType: string, fileName: string): SiteLogPreviewType {
  const type = String(contentType || "").split(";", 1)[0].trim().toLowerCase();
  const name = String(fileName || "").toLowerCase();
  if (type === "application/pdf" || type === "application/x-pdf") return "pdf";
  if (type.startsWith("image/")) return "image";
  if (name.endsWith(".pdf")) return "pdf";
  if (/\.(png|jpe?g|gif|webp|bmp)$/i.test(name)) return "image";
  return "";
}

export function siteLogPreviewBodyHtml(previewType: SiteLogPreviewType, url: string, fileName: string, esc: Escaper): string {
  return previewType === "pdf"
    ? `<iframe class="sl-preview-frame" src="${url}" title="${esc(fileName)}"></iframe>`
    : `<img class="sl-preview-image" src="${url}" alt="${esc(fileName)}">`;
}
