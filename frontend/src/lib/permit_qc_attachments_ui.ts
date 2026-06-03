export type PermitQcAttachmentsRenderInput = {
  moduleKey: string;
  rows: Record<string, unknown>[];
  host: HTMLElement | null;
  keyOf: (moduleKey: string) => string;
  esc: (value: unknown) => string;
  isContractorModule: (moduleKey: string) => boolean;
};

export function renderPermitAttachments(input: PermitQcAttachmentsRenderInput): void {
  const { host, rows } = input;
  if (!(host instanceof HTMLElement)) return;
  if (!rows.length) {
    host.innerHTML = `<div class="permit-qc-empty">پیوستی ثبت نشده است.</div>`;
    return;
  }

  const module = input.keyOf(input.moduleKey);
  host.innerHTML = rows
    .map((row) => {
      const id = Number(row.id || 0);
      const deleteButton = input.isContractorModule(input.moduleKey)
        ? `<button type="button" class="btn-archive-icon" data-pqc-action="delete-attachment" data-pqc-module="${module}" data-pqc-attachment-id="${id}">حذف</button>`
        : "";
      return `
        <div class="permit-qc-attachment-row">
          <a href="/api/v1/permit-qc/attachments/${id}/download?module_key=${module}" target="_blank" rel="noopener">${input.esc(row.file_name || "-")}</a>
          ${deleteButton}
        </div>
      `;
    })
    .join("");
}
