export type PermitTemplateTableInput = {
  rows: Record<string, unknown>[];
  topics: Record<string, unknown>[];
  selectedTemplateId: number;
  advanced: boolean;
  esc: (value: unknown) => string;
  asRows: (value: unknown) => Record<string, unknown>[];
  topicRowByCode: (rows: Record<string, unknown>[], topicCode: unknown) => Record<string, unknown> | null;
  topicCategoryLabel: (row: Record<string, unknown> | null | undefined) => string;
  topicLabel: (row: Record<string, unknown>) => string;
  templateScopeSummary: (templateId: number) => string;
  templateTopPriority: (templateId: number) => number | null;
  priorityBadge: (priority: number | null) => string;
  assignmentCount: (templateId: number) => number;
  rowStatusBadge: (isActive: unknown) => string;
};

export function renderPermitTemplateTable(input: PermitTemplateTableInput): string {
  if (!input.rows.length) {
    return `<div class="permit-qc-empty">Template با این فیلترها یافت نشد.</div>`;
  }

  return `
    <div class="module-crud-table-wrap permit-qc-settings-table-wrap">
      <table class="module-crud-table permit-qc-settings-table">
        <thead>
          <tr>
            <th>نام Template</th>
            <th>رسته</th>
            <th>موضوع</th>
            <th>محدوده کاربرد</th>
            <th>اولویت</th>
            <th>قوانین</th>
            <th>ایستگاه‌ها</th>
            <th>کنترل‌ها</th>
            <th>وضعیت</th>
            <th>عملیات</th>
          </tr>
        </thead>
        <tbody>
          ${input.rows
            .map((row) => {
              const id = Number(row.id || 0);
              const selected = id > 0 && id === Number(input.selectedTemplateId || 0);
              const topic = input.topicRowByCode(input.topics, row.topic_code);
              return `
                <tr class="${selected ? "is-selected" : ""}">
                  <td>
                    <button type="button" class="permit-qc-table-title" data-pqc-template-action="view-template" data-pqc-template-id="${id}">
                      <strong>${input.esc(row.name || row.code || "-")}</strong>
                      ${input.advanced ? `<small>${input.esc(row.code || "-")}</small>` : ""}
                    </button>
                  </td>
                  <td>${input.esc(input.topicCategoryLabel(topic))}</td>
                  <td>${input.esc((topic ? input.topicLabel(topic) : "") || row.topic_label || row.topic_code || "-")}</td>
                  <td><span class="permit-qc-scope-summary">${input.esc(input.templateScopeSummary(id))}</span></td>
                  <td>${input.priorityBadge(input.templateTopPriority(id))}</td>
                  <td>${input.assignmentCount(id)}</td>
                  <td>${Number(row.station_count || input.asRows(row.stations).length || 0)}</td>
                  <td>${Number(row.check_count || 0)}</td>
                  <td>${input.rowStatusBadge(row.is_active)}</td>
                  <td>
                    <div class="permit-qc-table-actions">
                      <button type="button" class="btn-archive-icon" data-pqc-template-action="view-template" data-pqc-template-id="${id}">مشاهده</button>
                      <button type="button" class="btn-archive-icon" data-pqc-template-action="edit-template-row" data-pqc-template-id="${id}">ویرایش</button>
                      <button type="button" class="btn-archive-icon" data-pqc-template-action="copy-template" data-pqc-template-id="${id}">کپی</button>
                      <button type="button" class="btn-archive-icon" data-pqc-template-action="open-template-assignment-row" data-pqc-template-id="${id}">انتساب</button>
                      <button type="button" class="btn-archive-icon" data-pqc-template-action="open-template-stations" data-pqc-template-id="${id}">ایستگاه‌ها</button>
                      <button type="button" class="btn-archive-icon" data-pqc-template-action="toggle-template-active-row" data-pqc-template-id="${id}">${row.is_active === false ? "فعال" : "غیرفعال"}</button>
                    </div>
                  </td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    </div>
  `;
}

export type PermitStationTableInput = {
  rows: Record<string, unknown>[];
  advanced: boolean;
  esc: (value: unknown) => string;
  asRows: (value: unknown) => Record<string, unknown>[];
  rowStatusBadge: (isActive: unknown) => string;
};

export function renderPermitStationTable(input: PermitStationTableInput): string {
  if (!input.rows.length) {
    return `
      <div class="permit-qc-empty">
        ایستگاهی با این فیلترها یافت نشد.
        <div class="module-crud-form-actions"><button type="button" class="btn btn-primary" data-pqc-template-action="new-station">+ ایستگاه جدید</button></div>
      </div>
    `;
  }

  return `
    <div class="module-crud-table-wrap permit-qc-settings-table-wrap">
      <table class="module-crud-table permit-qc-settings-table">
        <thead>
          <tr>
            <th>ردیف</th>
            ${input.advanced ? "<th>کد ایستگاه</th>" : ""}
            <th>نام ایستگاه</th>
            <th>Template</th>
            <th>آیتم‌ها</th>
            <th>ترتیب</th>
            <th>اجباری</th>
            <th>وضعیت</th>
            <th>عملیات</th>
          </tr>
        </thead>
        <tbody>
          ${input.rows
            .map((station, index) => {
              const templateId = Number(station.template_id || 0);
              const stationId = Number(station.id || 0);
              const activeChecks = input.asRows(station.checks).filter((check) => check.is_active !== false).length;
              return `
                <tr>
                  <td>${index + 1}</td>
                  ${input.advanced ? `<td><span class="permit-qc-code-chip">${input.esc(station.station_key || "-")}</span></td>` : ""}
                  <td><strong>${input.esc(station.station_label || station.station_key || "-")}</strong></td>
                  <td>${input.esc(station.template_name || station.template_code || "-")}</td>
                  <td>${activeChecks}</td>
                  <td>${Number(station.sort_order || 0)}</td>
                  <td>${station.is_required ? "اجباری" : "اختیاری"}</td>
                  <td>${input.rowStatusBadge(station.is_active)}</td>
                  <td>
                    <div class="permit-qc-table-actions">
                      <button type="button" class="btn-archive-icon" data-pqc-template-action="edit-station" data-pqc-template-id="${templateId}" data-pqc-template-station-id="${stationId}">ویرایش</button>
                      <button type="button" class="btn-archive-icon" data-pqc-template-action="open-check-drawer" data-pqc-template-id="${templateId}" data-pqc-template-station-id="${stationId}">آیتم‌های کنترلی</button>
                      ${
                        station.is_active !== false
                          ? `<button type="button" class="btn-archive-icon" data-pqc-template-action="deactivate-station" data-pqc-template-id="${templateId}" data-pqc-template-station-id="${stationId}">غیرفعال</button>`
                          : ""
                      }
                    </div>
                  </td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    </div>
  `;
}

export type PermitControlItemTableInput = {
  rows: Record<string, unknown>[];
  topics: Record<string, unknown>[];
  advanced: boolean;
  esc: (value: unknown) => string;
  topicRowByCode: (rows: Record<string, unknown>[], topicCode: unknown) => Record<string, unknown> | null;
  topicCategoryLabel: (row: Record<string, unknown> | null | undefined) => string;
  topicLabel: (row: Record<string, unknown>) => string;
  checkTypeLabel: (value: unknown) => string;
  rowStatusBadge: (isActive: unknown) => string;
};

export function renderPermitControlItemTable(input: PermitControlItemTableInput): string {
  if (!input.rows.length) {
    return `<div class="permit-qc-empty">آیتم کنترلی با این فیلترها یافت نشد.</div>`;
  }

  return `
    <div class="module-crud-table-wrap permit-qc-settings-table-wrap">
      <table class="module-crud-table permit-qc-settings-table">
        <thead>
          <tr>
            ${input.advanced ? "<th>کد</th>" : ""}
            <th>عنوان</th>
            <th>رسته</th>
            <th>موضوع</th>
            <th>نوع پاسخ</th>
            <th>اجباری</th>
            <th>ترتیب</th>
            <th>وضعیت</th>
            <th>عملیات</th>
          </tr>
        </thead>
        <tbody>
          ${input.rows
            .map((row) => {
              const id = Number(row.id || 0);
              const topic = input.topicRowByCode(input.topics, row.topic_code);
              return `
                <tr>
                  ${input.advanced ? `<td><span class="permit-qc-code-chip">${input.esc(row.code || "-")}</span></td>` : ""}
                  <td><strong>${input.esc(row.label || "-")}</strong><small>${input.esc(row.description || "")}</small></td>
                  <td>${input.esc(input.topicCategoryLabel(topic))}</td>
                  <td>${input.esc((topic ? input.topicLabel(topic) : "") || row.topic_code || "-")}</td>
                  <td>${input.esc(input.checkTypeLabel(row.check_type))}</td>
                  <td>${row.is_required ? "اجباری" : "اختیاری"}</td>
                  <td>${Number(row.sort_order || 0)}</td>
                  <td>${input.rowStatusBadge(row.is_active)}</td>
                  <td>
                    <div class="permit-qc-table-actions">
                      <button type="button" class="btn-archive-icon" data-pqc-control-item-select="${id}">ویرایش</button>
                      ${
                        row.is_active !== false
                          ? `<button type="button" class="btn-archive-icon" data-pqc-template-action="deactivate-control-item" data-pqc-control-item-id="${id}">غیرفعال</button>`
                          : ""
                      }
                    </div>
                  </td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    </div>
  `;
}
