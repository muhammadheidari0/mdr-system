export type PermitQcAttachmentsRenderInput = {
  moduleKey: string;
  rows: Record<string, unknown>[];
  host: HTMLElement | null;
  keyOf: (moduleKey: string) => string;
  esc: (value: unknown) => string;
  isContractorModule: (moduleKey: string) => boolean;
};

function attachmentScope(row: Record<string, unknown>): string {
  const scope = String(row.scope || "").trim().toLowerCase();
  if (scope) return scope;
  if (Number(row.station_id || 0) && Number(row.station_document_id || 0)) return "document-level";
  if (Number(row.station_id || 0)) return "station-level";
  return "permit-level";
}

function scopeMeta(input: PermitQcAttachmentsRenderInput, row: Record<string, unknown>): string {
  const scope = attachmentScope(row);
  if (scope === "document-level") {
    return [
      row.station_label ? `ایستگاه: ${input.esc(row.station_label)}` : "",
      row.station_document_label ? `مدرک QC: ${input.esc(row.station_document_label)}` : "",
    ]
      .filter(Boolean)
      .join(" | ");
  }
  if (scope === "station-level") {
    return row.station_label ? `ایستگاه: ${input.esc(row.station_label)}` : "پیوست ایستگاه";
  }
  return "پیوست عمومی پرمیت";
}

function renderAttachmentSection(
  input: PermitQcAttachmentsRenderInput,
  title: string,
  hint: string,
  rows: Record<string, unknown>[],
): string {
  if (!rows.length) {
    return `
      <div class="permit-qc-attachment-group">
        <div class="permit-qc-station-documents-head">
          <strong>${input.esc(title)}</strong>
          <span>${input.esc(hint)}</span>
        </div>
        <div class="permit-qc-empty">فایلی ثبت نشده است.</div>
      </div>
    `;
  }

  const module = input.keyOf(input.moduleKey);
  return `
    <div class="permit-qc-attachment-group">
      <div class="permit-qc-station-documents-head">
        <strong>${input.esc(title)}</strong>
        <span>${input.esc(hint)}</span>
      </div>
      ${rows
        .map((row) => {
          const id = Number(row.id || 0);
          const deleteButton = input.isContractorModule(input.moduleKey)
            ? `<button type="button" class="btn-archive-icon" data-pqc-action="delete-attachment" data-pqc-module="${module}" data-pqc-attachment-id="${id}">حذف</button>`
            : "";
          return `
            <div class="permit-qc-attachment-row">
              <div>
                <button type="button" class="permit-qc-attachment-download" data-pqc-action="download-attachment" data-pqc-module="${module}" data-pqc-attachment-id="${id}">
                  ${input.esc(row.file_name || "-")}
                </button>
                <small>${scopeMeta(input, row)}</small>
              </div>
              ${deleteButton}
            </div>
          `;
        })
        .join("")}
    </div>
  `;
}

export function renderPermitAttachments(input: PermitQcAttachmentsRenderInput): void {
  const { host, rows } = input;
  if (!(host instanceof HTMLElement)) return;
  if (!rows.length) {
    host.innerHTML = `<div class="permit-qc-empty">پیوستی ثبت نشده است.</div>`;
    return;
  }

  const permitRows = rows.filter((row) => attachmentScope(row) === "permit-level");
  const stationRows = rows.filter((row) => attachmentScope(row) === "station-level");
  const documentRows = rows.filter((row) => attachmentScope(row) === "document-level");
  host.innerHTML = [
    renderAttachmentSection(input, "پیوست‌های عمومی پرمیت", `${permitRows.length} فایل`, permitRows),
    renderAttachmentSection(input, "پیوست‌های ایستگاهی", `${stationRows.length} فایل`, stationRows),
    renderAttachmentSection(input, "مدارک QC ایستگاه‌ها", `${documentRows.length} فایل`, documentRows),
  ].join("");
}
