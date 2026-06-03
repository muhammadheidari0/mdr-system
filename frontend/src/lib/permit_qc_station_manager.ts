export type StationManagerStationTableInput = {
  templateId: number;
  stations: Record<string, unknown>[];
  selectedStationId: number;
  advanced: boolean;
  esc: (value: unknown) => string;
  asRows: (value: unknown) => Record<string, unknown>[];
  rowStatusBadge: (isActive: unknown) => string;
};

export type StationManagerCheckTableInput = {
  templateId: number;
  station: Record<string, unknown> | null;
  checks: Record<string, unknown>[];
  advanced: boolean;
  esc: (value: unknown) => string;
  checkTypeLabel: (value: unknown) => string;
  rowStatusBadge: (isActive: unknown) => string;
};

export function stationManagerTemplateSummary(input: {
  templateLabel: string;
  categoryLabel: string;
  topicLabel: string;
}): string {
  return `${input.templateLabel} | رسته: ${input.categoryLabel || "عمومی"} | موضوع: ${input.topicLabel || "همه"}`;
}

export function stationManagerCheckSummary(station: Record<string, unknown> | null): string {
  if (!station) return "ابتدا یک ایستگاه از جدول بالا انتخاب کنید.";
  return `${station.station_label || station.station_key || "ایستگاه"} | آیتم‌ها فقط زیر همین ایستگاه ذخیره می‌شوند.`;
}

export function renderStationManagerStationTable(input: StationManagerStationTableInput): string {
  if (!input.stations.length) {
    return `<div class="permit-qc-empty">برای این Template هنوز ایستگاهی تعریف نشده است.</div>`;
  }

  return `
    <div class="module-crud-table-wrap permit-qc-settings-table-wrap">
      <table class="module-crud-table permit-qc-settings-table permit-qc-compact-table">
        <thead>
          <tr>
            <th>ردیف</th>
            ${input.advanced ? "<th>کد</th>" : ""}
            <th>نام ایستگاه</th>
            <th>آیتم‌ها</th>
            <th>ترتیب</th>
            <th>اجباری</th>
            <th>وضعیت</th>
            <th>عملیات</th>
          </tr>
        </thead>
        <tbody>
          ${input.stations
            .map((station, index) => {
              const stationId = Number(station.id || 0);
              const isSelected = stationId > 0 && stationId === Number(input.selectedStationId || 0);
              const activeChecks = input.asRows(station.checks).filter((check) => check.is_active !== false).length;
              return `
                <tr class="${isSelected ? "is-selected" : ""}">
                  <td>${index + 1}</td>
                  ${input.advanced ? `<td><span class="permit-qc-code-chip">${input.esc(station.station_key || "-")}</span></td>` : ""}
                  <td><strong>${input.esc(station.station_label || station.station_key || "-")}</strong></td>
                  <td>${activeChecks}</td>
                  <td>${Number(station.sort_order || 0)}</td>
                  <td>${station.is_required ? "اجباری" : "اختیاری"}</td>
                  <td>${input.rowStatusBadge(station.is_active)}</td>
                  <td>
                    <div class="permit-qc-table-actions">
                      <button type="button" class="btn-archive-icon" data-pqc-template-action="select-station-checks" data-pqc-template-id="${input.templateId}" data-pqc-template-station-id="${stationId}">${isSelected ? "انتخاب‌شده" : "انتخاب"}</button>
                      <button type="button" class="btn-archive-icon" data-pqc-template-action="edit-station" data-pqc-template-id="${input.templateId}" data-pqc-template-station-id="${stationId}">ویرایش</button>
                      ${
                        station.is_active !== false
                          ? `<button type="button" class="btn-archive-icon" data-pqc-template-action="deactivate-station" data-pqc-template-id="${input.templateId}" data-pqc-template-station-id="${stationId}">غیرفعال</button>`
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

export function renderStationManagerCheckTable(input: StationManagerCheckTableInput): string {
  if (!input.station) {
    return `<div class="permit-qc-empty">برای افزودن آیتم کنترلی، ابتدا یک ایستگاه را انتخاب کنید.</div>`;
  }

  if (!input.checks.length) {
    return `<div class="permit-qc-empty">برای این ایستگاه هنوز آیتم کنترلی تعریف نشده است.</div>`;
  }

  const stationId = Number(input.station.id || 0);
  return `
    <div class="module-crud-table-wrap permit-qc-settings-table-wrap">
      <table class="module-crud-table permit-qc-settings-table permit-qc-compact-table">
        <thead>
          <tr>
            ${input.advanced ? "<th>کد</th>" : ""}
            <th>عنوان آیتم</th>
            <th>نوع پاسخ</th>
            <th>اجباری</th>
            <th>ترتیب</th>
            <th>وضعیت</th>
            <th>عملیات</th>
          </tr>
        </thead>
        <tbody>
          ${input.checks
            .map((check) => {
              const checkId = Number(check.id || 0);
              const key = `${stationId}:${String(check.check_code || checkId)}`;
              return `
                <tr data-pqc-template-check-key="${input.esc(key)}">
                  ${input.advanced ? `<td><span class="permit-qc-code-chip">${input.esc(check.check_code || "-")}</span></td>` : ""}
                  <td><strong>${input.esc(check.check_label || check.check_code || "-")}</strong></td>
                  <td>${input.esc(input.checkTypeLabel(check.check_type))}</td>
                  <td>${check.is_required ? "اجباری" : "اختیاری"}</td>
                  <td>${Number(check.sort_order || 0)}</td>
                  <td>${input.rowStatusBadge(check.is_active)}</td>
                  <td>
                    <div class="permit-qc-table-actions">
                      <button type="button" class="btn-archive-icon" data-pqc-template-action="edit-station-check" data-pqc-template-id="${input.templateId}" data-pqc-template-station-id="${stationId}" data-pqc-template-check-id="${checkId}">ویرایش</button>
                      ${
                        check.is_active !== false
                          ? `<button type="button" class="btn-archive-icon" data-pqc-template-action="deactivate-check" data-pqc-template-id="${input.templateId}" data-pqc-template-station-id="${stationId}" data-pqc-template-check-id="${checkId}">غیرفعال</button>`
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
